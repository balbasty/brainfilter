"""BIDS paths: name parsing, entity editing and file-type dispatch.

A [`BidsPath`][brainfilter.BidsPath] is a `bagof.paths.Path` that also
reads its name as a BIDS name::

    >>> p = BidsPath("ds/sub-01/ses-1/anat/sub-01_ses-1_T1w.nii.gz")
    >>> p.entities, p.suffix, p.extension, p.datatype
    ({'sub': '01', 'ses': '1'}, 'T1w', '.nii.gz', 'anat')
    >>> p.with_subject("02")
    BidsPath('ds/sub-02/ses-1/anat/sub-02_ses-1_T1w.nii.gz')

A [`PureBidsPath`][brainfilter.PureBidsPath] has the same BIDS surface
over a `bagof.paths.PurePath`, with no I/O at all, and an
[`AsyncBidsPath`][brainfilter.AsyncBidsPath] over a
`bagof.paths.AsyncPath`, whose I/O members are coroutines (on a remote store
with a natively async fsspec backend, bagof-paths' native async driver).

Every BIDS component is computed from the name when asked for, never
stored, so a derived path (`/`, `parent`, `with_name`, ...) re-parses its
own name. The class of a path is picked from its name and its parent's name
as well (`participants.tsv` is a `BidsParticipantsFile`, a `.json` file a
`BidsSidecarFile`, a `_dwi.nii.gz` image a `BidsDwiFile`, ...), without
touching the filesystem, so a remote path or one that does not exist yet gets
the same class as a local one. These file and folder types are defined in
`brainfilter.filetypes`.

A path is read-only by default: a write to a file, and every `Path` member
that changes the filesystem (`write_text`, `mkdir`, `unlink`, ...), raise
[`ReadOnlyError`][brainfilter.ReadOnlyError]. `BidsPath(url, mode="w")` and
`path.with_mode("w")` give a writable path, and every path derived from it
(`/`, `parent`, `with_*`, the paths a listing yields, `sidecars`) is
writable too::

    >>> BidsPath("ds").mode
    'r'
    >>> (BidsPath("ds", mode="w") / "sub-01").mode
    'w'

The mode is a brainfilter rule, not a filesystem permission: the wrapped
driver object (`path.wrapped`) and the backend's own handles (`path.fs`,
`path.client`) reach the storage directly and do not check it.

Inside `with path:`, the same members also refuse, with `RuntimeError`, a
write to a JSON or TSV file the block covers, which its commit would
overwrite; see [`Transaction`][brainfilter.Transaction].

A concrete path can carry a [`BidsFilter`][brainfilter.BidsFilter], as it
carries its mode (`path.with_filter(f)`, `BidsPath(url, filter=f)`): its
listings keep what the filter selects, and every path derived from it
carries the filter too. In virtual mode (`virtual=True`), a file the filter
does not list does not exist; see `BidsPath.with_filter`.

!!! warning "`suffix` is the BIDS suffix"
    On these paths `suffix` is the BIDS suffix (`T1w`) and `with_suffix`
    replaces it. The file extension is `extension` (`.nii.gz`) and is
    replaced with `with_extension`.
"""
from __future__ import annotations

import copy
import os
from typing import TYPE_CHECKING, Any, ClassVar

from bagof.paths import AsyncPath, Path, PurePath

from brainfilter._filtered import (
    AsyncFilteredMixin,
    FilteredMixin,
    FilterStateMixin,
)
from brainfilter._mode import (
    FilteredOutError,
    ReadOnlyError,
    check_mode,
    guard_members,
)
from brainfilter._names import (
    DATATYPES,
    METADATA_EXTENSIONS,
    SORTED_ENTITIES,
    SUFFIX_DATATYPES,
    TABLE_LEVELS,
    ParsedName,
    check_entity,
    check_extension,
    check_suffix,
    datatype_of,
    format_name,
    guess_root,
    parse_name,
    path_kind,
    recording_index,
    role_of,
    same_label,
    sort_entities,
)
from brainfilter._names import (
    applies_to as _applies_to,
)
from brainfilter._tree import AsyncTreeMixin, Table, TreeMixin

if TYPE_CHECKING:
    from collections.abc import Mapping

    from typing_extensions import Self

    from brainfilter.filter import BidsFilter

__all__ = [
    "DATATYPES",
    "METADATA_EXTENSIONS",
    "AsyncBidsPath",
    "BidsEntities",
    "BidsNameError",
    "BidsPath",
    "BidsPathMixin",
    "FilteredOutError",
    "PureBidsPath",
    "ReadOnlyError",
    "Table",
]


class BidsNameError(ValueError):
    """An edit that needs a BIDS name was asked of a name that is not one."""


class BidsEntities(dict):
    """BIDS entities of a name, `key -> label`, in file-name order.

    The comparisons follow the BIDS inheritance principle: `a < b` when a
    file with entities `a` inherits (strictly) from a file with entities
    `b`, i.e. every entity of `b` is in `a` with the same label and `a` has
    more. Index entities (`run`, `echo`, ...) compare by number here, as
    in sidecar matching, so `run-1` inherits from `run-01`.
    `==` is the plain `dict` comparison and compares labels as written,
    so `BidsEntities(run="1") != BidsEntities(run="01")`, while both
    `<=` and `>=` hold between them.
    """

    SORTED_ENTITIES: ClassVar[tuple[str, ...]] = SORTED_ENTITIES
    """Entity keys in canonical file-name order."""

    def sorted(self) -> BidsEntities:
        """Return these entities in canonical order (unknown keys last)."""
        return BidsEntities(sort_entities(self))

    @staticmethod
    def _inherits(child: dict, parent: dict) -> bool:
        """Whether `child` has every entity of `parent`, with the same label."""
        return all(
            k in child and same_label(k, child[k], v) for k, v in parent.items()
        )

    def __lt__(self, other: object) -> bool:
        """Whether this file inherits (strictly) from the other file."""
        if not isinstance(other, dict):
            return NotImplemented
        return set(self) != set(other) and self._inherits(self, other)

    def __le__(self, other: object) -> bool:
        """Whether this file inherits from the other file."""
        if not isinstance(other, dict):
            return NotImplemented
        return self._inherits(self, other)

    def __gt__(self, other: object) -> bool:
        """Whether the other file inherits (strictly) from this file."""
        if not isinstance(other, dict):
            return NotImplemented
        return set(self) != set(other) and self._inherits(other, self)

    def __ge__(self, other: object) -> bool:
        """Whether the other file inherits from this file."""
        if not isinstance(other, dict):
            return NotImplemented
        return self._inherits(other, self)


def _view(path: object) -> PurePath | None:
    """Return a plain `PurePath` view of a path, or `None`.

    A plain view is used so that no BIDS class (and so no dispatch) is
    involved, and nothing is read from a filesystem. An async driver has no
    such view, so its spelling is read instead.
    """
    try:
        try:
            return PurePath(path)
        except TypeError:
            return PurePath(str(path))
    except (TypeError, ValueError):
        return None


def _names(path: object) -> tuple[str, str] | None:
    """Read the name of a path and of its parent lexically, or `None`."""
    view = _view(path)
    return None if view is None else (view.name, view.parent.name)


class BidsPathMixin:
    """The lexical BIDS surface shared by every BIDS path family.

    `BidsPath`, `PureBidsPath` and `AsyncBidsPath` all use it.

    It includes `path // name`, which puts a BIDS file name where BIDS
    says it belongs (`dataset // "sub-01_T1w.nii.gz"` is
    `dataset/sub-01/anat/sub-01_T1w.nii.gz`).
    """

    __slots__ = ()

    # Set on each family root by `_seal`: the root, the classes defined here
    # and in `filetypes` (which dispatch on their name), and the class of
    # each role.
    _root: ClassVar[type]
    _builtin: ClassVar[frozenset[type]] = frozenset()
    _by_role: ClassVar[dict[str, type]]
    # The role a class is dispatched for (see `_names.role_of`).
    _role: ClassVar[str | None] = None

    # These are defined by bagof's wrappers, which this mixin is used with,
    # and `_mode` by the root of each family.
    if TYPE_CHECKING:
        _mode: str
        _filt: Any
        name: str
        parent: Self
        parents: tuple[Self, ...]
        wrapped: Any

        def with_name(self, name: str) -> Self: ...  # noqa: D102
        def __truediv__(self, other: object) -> Self: ...  # noqa: D105

    # -- construction and mode -----------------------------------------------
    def __init__(
        self,
        path: object,
        *,
        mode: str | None = None,
        filter: BidsFilter | Mapping[str, object] | None = None,
        virtual: bool | None = None,
        **kwargs,
    ) -> None:
        """Wrap a path object, or build one from a path string or URL.

        Parameters
        ----------
        path
            A path string or URL, a path object, or another BIDS path.
        mode
            `"r"` (read-only) or `"w"` (writable). By default, the mode of
            `path` if it is a BIDS path, else `"r"`.
        filter
            A `BidsFilter` the path carries (`BidsPath`, `AsyncBidsPath`),
            or a mapping of its keywords (`{"sub": 1}`):
            `BidsPath(url, filter=f)` is `BidsPath(url).with_filter(f)`. A
            BIDS path given as `path` keeps its own filter, and `filter`
            is combined with it.
        virtual
            Whether the files the filter does not list do not exist (see
            `with_filter`).
        **kwargs
            `driver=` and `storage_options=`, as `bagof.paths.Path` takes
            them.
        """
        super().__init__(path, **kwargs)  # type: ignore[call-arg]
        if mode is None:
            mode = getattr(path, "mode", None)
            mode = "r" if mode not in ("r", "w") else mode
        self._mode = check_mode(mode)
        if not isinstance(self, FilterStateMixin):
            if filter is not None or virtual is not None:
                raise TypeError(
                    f"{type(self).__name__} takes no filter: a pure path "
                    "lists nothing; give it to a BidsPath or an AsyncBidsPath"
                )
            return
        filt = getattr(path, "_filt", None)
        if filt is not None:
            family = type(self)._root
            if not isinstance(filt.anchor, family):
                filt = filt.for_family(family)
        self._filt = filt
        if filter is not None or virtual is not None:
            from brainfilter.filter import _as_filter

            filter = _as_filter(filter)
            self._filt = self.with_filter(  # type: ignore[attr-defined]
                *(() if filter is None else (filter,)), virtual=virtual
            )._filt

    @property
    def mode(self) -> str:
        """`"r"` for a read-only path (the default), `"w"` for a writable one.

        Every path derived from this one (`/`, `parent`, `with_*`, the
        children a listing yields, `sidecars`) has the same mode. The mode
        is a brainfilter rule, not a filesystem permission: the wrapped
        driver object (`wrapped`) and the backend's own handles (`fs`,
        `client`) reach the storage directly and do not check it.
        """
        return getattr(self, "_mode", "r")

    def with_mode(self, mode: str) -> Self:
        """Return this path with another mode: `"r"` or `"w"`.

        ```python
        ds = BidsPath("ds").with_mode("w")   # writable, as every path below
        ```
        """
        new = copy.copy(self)
        new._mode = check_mode(mode)
        return new

    def __repr__(self) -> str:
        text = super().__repr__()
        if self.mode == "r":
            return text
        return f"{text[:-1]}, mode={self.mode!r})"

    # -- dispatch ------------------------------------------------------------
    def __new__(cls, *args: object, **kwargs: object) -> Self:
        """Pick the class a path's name calls for.

        Constructing a family root (`BidsPath("x/participants.tsv")`) gives
        the specialised class; constructing a specialised class gives it, or
        a subclass of it that the name calls for. A subclass defined outside
        brainfilter is never swapped for another class.
        """
        if args and cls in cls._builtin:
            names = _names(args[0])
            if names is not None:
                chosen = cls._class_for(*names)
                if issubclass(chosen, cls):
                    cls = chosen
        return object.__new__(cls)

    @classmethod
    def _class_for(cls, name: str, parent_name: str) -> type:
        """Pick the class, in this family, for a name in a parent directory."""
        return cls._by_role.get(role_of(name, parent_name), cls._root)

    def with_wrapped(self, wrapped: object) -> Self:
        """Return a path around `wrapped`, of the class its name calls for.

        Every derived path (`/`, `parent`, `with_name`, ...) is built here,
        so it is re-dispatched on its own name. A subclass defined outside
        brainfilter keeps its own type.
        """
        new = super().with_wrapped(wrapped)  # type: ignore[misc]
        if type(self) in self._builtin:
            names = _names(wrapped)
            if names is not None:
                cls = self._class_for(*names)
                if type(new) is not cls:
                    new.__class__ = cls
        return new

    # -- parsed components ---------------------------------------------------
    @property
    def basename(self) -> str:
        """The name without its extension (`sub-01_T1w`)."""
        return parse_name(self.name).basename

    @property
    def extension(self) -> str:
        """Everything from the first dot of the name (`.nii.gz`), or `""`."""
        return parse_name(self.name).extension

    # Whether the path is a location (a concrete path), rather than a name
    # relative to a dataset root (a pure path).
    _located: ClassVar[bool] = False

    def _bids_parts(self) -> tuple[str, ...] | None:
        """Return the parts of the path below its dataset root, or `None`.

        A relative pure path is relative to its dataset root. Under an
        anchor (an absolute or store path), the root is guessed
        (`guess_root`). A concrete path is a location: written relative to
        the working directory, it is read from there, as its absolute form
        (nothing is read but the working directory's name).
        """
        view = _view(self.wrapped)
        if view is None:
            return None
        parts = view.parts
        if not view.anchor:
            if not self._located:
                return parts
            try:
                here = _view(os.getcwd())
            except OSError:     # no working directory: the path alone
                here = None
            if here is not None and here.anchor:
                parts = (*here.parts[1:], *parts)
            return guess_root(parts)
        if parts and parts[0] == view.anchor:
            parts = parts[1:]
        return guess_root(parts)

    def _recording_name(self) -> ParsedName:
        """Parse the name of the recording the path lies in."""
        parts = self._bids_parts()
        if not parts:
            return parse_name(self.name)
        return parse_name(parts[recording_index(parts)])

    @property
    def entities(self) -> BidsEntities:
        """The BIDS entities of the name; empty for a non-BIDS name.

        A file inside a directory recording (`sub-01_meg.ds/x.res4`) has
        the entities of that recording.
        """
        return BidsEntities(self._recording_name().entities)

    @property
    def suffix(self) -> str | None:  # type: ignore[override]
        """The BIDS suffix (`T1w`, `bold`), or `None`.

        A file inside a directory recording has the suffix of that
        recording.

        !!! warning "This is not the file extension"
            See `extension` for `.nii.gz`.
        """
        return self._recording_name().suffix

    @property
    def datatype(self) -> str | None:
        """The datatype of the path (`anat`, `func`), or `None`.

        The name of the datatype folder BIDS defines, directly in a
        `sub-<label>/` or `sub-<label>/ses-<label>/` folder of the dataset
        root (or of a `derivatives/<pipeline>/` folder), that the path is
        below, at any depth: a file inside a data file that is a directory
        (a CTF MEG `sub-01_meg.ds/`, an OME-Zarr `sub-01_BF.ome.zarr/`) has
        it too. A folder of a datatype name elsewhere
        (`sub-01/anat/func/`) is not a datatype folder. The dataset root is
        found as for `kind`: a relative `PureBidsPath` is relative to it
        (`PureBidsPath("ds/sub-01/anat/x.nii.gz").datatype` is `None`),
        while a concrete path written relative to the working directory is
        read as its absolute form (`BidsPath("ds/sub-01/anat/x.nii.gz")`
        is `anat`).
        """
        parts = self._bids_parts()
        return None if parts is None else datatype_of(parts)

    @property
    def kind(self) -> str:
        """The kind of file the path is, from its name and place.

        One of:

        - `"data"`: a recording (`bold.nii.gz`, `blood.tsv`, `sbref`, `m0scan`,
          `magnitude1`, `phasediff`), and every file inside a directory
          recording (`sub-01_meg.ds/`, `sub-01_BF.ome.zarr/`);
        - `"companion"`: a file that describes recordings (`events.tsv`,
          `physio.tsv.gz`, `channels.tsv`, `coordsystem.json`,
          `photo.jpg`, `.bval`, `.bvec`, ...);
        - `"sidecar"`: a `.json` file that describes another file
          (`T1w.json`, `events.json`, `participants.json`,
          `scans.json`);
        - `"table"`: `participants.tsv`, `samples.tsv`, `*_sessions.tsv`,
          `*_scans.tsv`, `phenotype/*.tsv`;
        - `"dataset"`: `dataset_description.json`, `README*`, `CHANGES`,
          `LICENSE`, `CITATION.cff` at the root;
        - `"other"`: everything else (`code/`, `stimuli/`,
          `derivatives/`, unknown names).

        !!! note "Where the dataset starts"
            A relative `PureBidsPath` is a name relative to its dataset
            root (`sub-01/anat/sub-01_T1w.nii.gz`), and no root is guessed
            inside it (`sourcedata/sub-01/...` and `ds/sub-01/...` are
            `"other"`). For an absolute or store path (`/data/ds/...`,
            `memory://ds/...`), the root is guessed from the name alone,
            without reading anything: the parent of the first
            `sub-<label>` folder, or else the file's own folder
            (`phenotype/` included). A concrete path (`BidsPath`,
            `AsyncBidsPath`) is a location, so one written relative to the
            working directory (`BidsPath("ds/sub-01/anat/...")`) is read
            as its absolute form, and its root guessed. Each
            `derivatives/<pipeline>/` folder is taken as the root of a
            derivative dataset, nested ones included, and the path is
            classified from the innermost one. Other nested datasets,
            which only a `dataset_description.json` reveals, are not
            recognised. A `dataset_description.json` is `"dataset"`
            wherever it is.
        """
        parts = self._bids_parts()
        return "other" if parts is None else path_kind(parts)

    @property
    def recording(self) -> Self:
        """The directory recording the path lies in, or the path itself.

        `PureBidsPath("sub-01/meg/sub-01_meg.ds/x.res4").recording` is
        `PureBidsPath("sub-01/meg/sub-01_meg.ds")`.
        """
        parts = self._bids_parts()
        if not parts:
            return self
        up = len(parts) - 1 - recording_index(parts)
        return self if up == 0 else self.parents[up - 1]

    def applies_to(self, data: object) -> bool:
        """Whether this metadata file applies to a data file (inheritance).

        BIDS inheritance between the two names: the metadata file is in
        the data file's directory or above it, each of its entities is in
        the data file's name with the same label, and its suffix is the
        data file's or a companion suffix (`events`, `scans`, ...).
        Whether a file exists, or where the dataset root is, is not asked.

        Parameters
        ----------
        data : str or path
            The data file, relative to the same root as this path.

        Returns
        -------
        bool
            Whether this file applies to `data`.

        Examples
        --------
        >>> meta = PureBidsPath("T1w.json")
        >>> meta.applies_to("sub-01/anat/sub-01_T1w.nii.gz")
        True
        """
        return _applies_to(
            _view(self.wrapped) or self.as_posix(), _view(data) or data
        )

    @property
    def is_metadata(self) -> bool:
        """Whether the file describes another: a sidecar or a companion.

        `kind in {"sidecar", "companion"}`: `T1w.json`, `events.tsv`,
        `physio.tsv.gz`, `.bval`. A table (`participants.tsv`,
        `scans.tsv`), a recording (`beh.tsv`, every file inside
        `sub-01_meg.ds/`) and a dataset file are not.
        """
        return self.kind in ("sidecar", "companion")

    @property
    def subject(self) -> str | None:
        """The subject label.

        It is read from the name's `sub` entity, else from the nearest
        `sub-<label>` directory above the path.
        """
        return self._label("sub")

    @property
    def session(self) -> str | None:
        """The session label.

        It is read from the name's `ses` entity, else from the nearest
        `ses-<label>` directory above the path.
        """
        return self._label("ses")

    def _label(self, key: str) -> str | None:
        label = parse_name(self.name).entities.get(key)
        if label is not None:
            return label
        for parent in self.parents:
            parsed = parse_name(parent.name)
            if parsed.suffix is None and list(parsed.entities) == [key]:
                return parsed.entities[key]
        return None

    # -- editors -------------------------------------------------------------
    def _parsed_bids(self, edit: str) -> ParsedName:
        parsed = parse_name(self.name)
        if not parsed.is_bids:
            raise BidsNameError(
                f"cannot {edit} of {self.name!r}: it is not a BIDS name "
                "(<key>-<label>_..._<suffix><extension>)"
            )
        return parsed

    def with_entities(
        self,
        entities: dict | None = None,
        *,
        keep_existing: bool = True,
        sort: bool | None = None,
        **extra_entities: object,
    ) -> Self:
        """Return a path whose name has the given entities.

        ```python
        t1w = BidsPath("ds/sub-01/anat/sub-01_acq-mprage_T1w.nii.gz")
        t1w.with_entities(run=1)        # sub-01_acq-mprage_run-1_T1w.nii.gz
        t1w.with_entities(acq=None)     # sub-01_T1w.nii.gz
        t1w.with_entities(sub="02", keep_existing=False)   # sub-02_T1w.nii.gz
        ```

        Parameters
        ----------
        entities
            Entities to set, `key -> label`. A label of `None` removes the
            entity.
        keep_existing
            Keep the name's other entities (the default), as other BIDS
            tools do when an entity is set. `False` replaces them: the
            name has the given entities only.
        sort
            Put the entities in canonical BIDS order. By default, they are
            sorted when `keep_existing` is true; otherwise they keep the
            order they are given in.
        **extra_entities
            More entities to set, as keywords.

        Raises
        ------
        BidsNameError
            If the name is not a BIDS name, or an entity it does not have is
            added to a name that is not a BIDS file name: one with a suffix,
            and entities or an extension (`sub-01_T1w.nii.gz`, `T1w.json`).
            A directory (`anat`, `sub-01`) or a bare word (`README`) gets no
            new entity.
        ValueError
            If an entity would not parse back, or the name would be empty.
        """
        parsed = self._parsed_bids("set the entities")
        if sort is None:
            sort = keep_existing
        new = dict(parsed.entities) if keep_existing else {}
        for key, label in {**(entities or {}), **extra_entities}.items():
            if label is None:
                new.pop(str(key), None)
                continue
            key, label = check_entity(key, label)
            if key not in parsed.entities and not parsed.is_file_name:
                raise BidsNameError(
                    f"cannot add the entity {key}-{label} to {self.name!r}: "
                    "it is not a BIDS name of a file, which has a suffix and "
                    "entities or an extension (<key>-<label>_..._<suffix>"
                    "<extension>)"
                )
            new[key] = label
        if sort:
            new = sort_entities(new)
        name = format_name(new, parsed.suffix, parsed.extension)
        if not parse_name(name).is_bids:
            raise ValueError(
                f"removing every entity of {self.name!r} would leave no name"
            )
        return self.with_name(name)

    def with_subject(self, subject: object) -> Self:
        """Return the path of another subject.

        Every `sub-<label>` directory above the path that names the current
        subject is renamed, and so is the name's `sub` entity. A name that
        has no `sub` entity gets one only if no directory names a subject.

        Raises
        ------
        BidsNameError
            If there is no subject to replace and the name is not a BIDS
            file name (a directory such as `anat`, or `README`).
        """
        return self._with_label("sub", subject)

    def with_session(self, session: object) -> Self:
        """Return the path of another session.

        Every `ses-<label>` directory above the path that names the current
        session is renamed, and so is the name's `ses` entity. A name that
        has no `ses` entity gets one only if no directory names a session.

        Raises
        ------
        BidsNameError
            If there is no session to replace and the name is not a BIDS
            file name (a directory such as `anat` or `sub-01`, or `README`).
        """
        return self._with_label("ses", session)

    def _with_label(self, key: str, label: object) -> Self:
        key, label = check_entity(key, label)
        old = self._label(key)
        path = self if old is None else self._rename_dirs(key, old, label)
        if old is None or key in parse_name(path.name).entities:
            return path.with_entities(keep_existing=True, **{key: label})
        return path

    def _rename_dirs(self, key: str, old: str, new: str) -> Self:
        """Rename every `key-old` directory above this path to `key-new`."""
        chain = [self, *self.parents]
        target = f"{key}-{old}"
        hits = [i for i in range(1, len(chain)) if chain[i].name == target]
        if not hits:
            return self
        top = hits[-1]
        path = chain[top].with_name(f"{key}-{new}")
        for ancestor in reversed(chain[1:top]):
            name = ancestor.name
            path = path / (f"{key}-{new}" if name == target else name)
        return path / self.name

    # -- placement -------------------------------------------------------------
    def __floordiv__(self, other: object) -> Self:
        """Return the path where BIDS puts a file of this name.

        `dataset // "sub-01_ses-1_T1w.nii.gz"` is
        `dataset/sub-01/ses-1/anat/sub-01_ses-1_T1w.nii.gz`: the subject and
        session directories come from the name's `sub` and `ses` entities,
        and the datatype directory from its suffix. A name with no `sub`
        entity goes at the top of the dataset, a sessions table in the
        subject directory and a scans table in the session directory.

        Some suffixes (`events`, `physio`, `channels`, `dseg`, ...) belong
        to several datatypes. Name the datatype in front of the file name
        (`dataset // "func/sub-01_task-rest_events.tsv"`), or start from a
        datatype directory (`dataset / "sub-01" / "func" // name`). The
        suffixes known are those of raw and derivative datasets in the BIDS
        schema, and a few of BIDS Extension Proposals (`xfm`, `boldref`,
        surfaces; see `brainfilter._names.SUFFIX_DATATYPES`). A name with
        another suffix is placed in the datatype directory named, or the
        one the path on the left is in, and gets the family's root class.

        The path on the left is the dataset, or a directory on the way to
        the file's place (`sub-01`, `sub-01/ses-1`, `sub-01/ses-1/anat`);
        the directories it already ends with are reused. Nothing is read
        from storage. `/` joins a path as written.

        Raises
        ------
        BidsNameError
            If the right side is not a BIDS file name with at most a
            datatype directory in front of it, if its place cannot be told
            from the name, or if the path on the left is a file or a
            directory that does not lead to that place.
        """
        try:
            text = os.fspath(other)  # type: ignore[call-overload]
        except TypeError:
            return NotImplemented
        if not isinstance(text, str):
            return NotImplemented
        parts = [p for p in text.split("/") if p]
        hint = f"write `path / {text!r}` to join it as written"
        if text.startswith("/") or not 1 <= len(parts) <= 2 or (
            len(parts) == 2 and parts[0] not in DATATYPES
        ):
            raise BidsNameError(
                f"cannot place {text!r}: write a BIDS file name, optionally "
                "after its datatype directory (`path // \"func/sub-01_task-"
                f"rest_events.tsv\"`), or {hint}"
            )
        name = parts[-1]
        given = parts[0] if len(parts) == 2 else None
        parsed = parse_name(name)
        if not parsed.is_file_name or not parsed.extension:
            raise BidsNameError(
                f"cannot place {name!r}: it is not the BIDS name of a file "
                f"(<key>-<label>_..._<suffix><extension>); {hint}"
            )
        sub = parsed.entities.get("sub")
        ses = parsed.entities.get("ses")
        suffix = parsed.suffix
        if ses is not None and sub is None:
            raise BidsNameError(
                f"cannot place {name!r}: it has a session but no subject; "
                f"add a `sub-<label>` entity in front, or {hint}"
            )
        # Where the file goes, as the directories below the dataset.
        if sub is None:
            if given is not None:
                raise BidsNameError(
                    f"cannot place {text!r}: a name without a subject goes "
                    f"at the top of the dataset, not in a datatype directory; "
                    f"write `path // {name!r}`, or {hint}"
                )
            target: list[tuple[str, str]] = []
        else:
            target = [("sub", f"sub-{sub}")]
            if ses is not None:
                target.append(("ses", f"ses-{ses}"))
            level = TABLE_LEVELS.get(suffix)
            if level is not None:
                if given is not None:
                    raise BidsNameError(
                        f"cannot place {text!r}: a {suffix} table is in no "
                        f"datatype directory; write `path // {name!r}`"
                    )
                if level == "sub" and ses is not None:
                    raise BidsNameError(
                        f"cannot place {name!r}: a sessions table belongs to "
                        "a subject and has no session entity"
                    )
            else:
                target.append(("datatype", ""))
        # The directories the left path already ends with.
        chain = [self, *self.parents]
        if parse_name(self.name).is_file_name and (
            parse_name(self.name).extension
        ):
            raise BidsNameError(
                f"cannot place {name!r} in {self.name!r}: it is a file; "
                "start from the dataset or one of its directories"
            )
        have: list[tuple[str, str]] = []
        for path in chain:
            pname = path.name
            kind = (
                "datatype" if pname in DATATYPES and not have
                else "ses" if pname.startswith("ses-")
                and all(k == "datatype" for k, _ in have)
                else "sub" if pname.startswith("sub-")
                and all(k != "sub" for k, _ in have)
                else None
            )
            if kind is None:
                break
            have.insert(0, (kind, pname))
        if have and have[0][0] != "sub":
            raise BidsNameError(
                f"cannot place {name!r} in {str(self)!r}: a "
                f"{have[0][1]!r} directory is only meaningful inside a "
                "subject directory; start from the dataset"
            )
        if len(have) > len(target) or any(
            hk != tk or (tk != "datatype" and hv != tv)
            for (hk, hv), (tk, tv) in zip(have, target)
        ):
            known = SUFFIX_DATATYPES.get(suffix, ())
            datatype = given or (next(iter(known)) if len(known) == 1 else None)
            want = "/".join(
                v or datatype or "<datatype>" for _, v in target
            ) or "the top"
            raise BidsNameError(
                f"cannot place {name!r} in {str(self)!r}: it belongs in "
                f"{want} of the dataset; start from the dataset or a "
                f"directory on the way there, or {hint}"
            )
        # The datatype.
        if target and target[-1][0] == "datatype":
            here = have[-1][1] if len(have) == len(target) else None
            allowed = SUFFIX_DATATYPES.get(suffix)
            if given is not None and here is not None and given != here:
                raise BidsNameError(
                    f"cannot place {text!r} in {str(self)!r}: it is already "
                    f"in the {here!r} directory; write `path // {name!r}`"
                )
            chosen = given or here
            if allowed is None:
                # A suffix of no table: in the datatype directory given.
                if chosen is None:
                    raise BidsNameError(
                        f"cannot place {name!r}: the datatype directory of "
                        f"the suffix {suffix!r} is not known; name it in "
                        f"front (`path // \"<datatype>/{name}\"`), or {hint}"
                    )
                allowed = frozenset({chosen})
            if chosen is None:
                if len(allowed) > 1:
                    options = ", ".join(sorted(allowed))
                    raise BidsNameError(
                        f"cannot place {name!r}: a file with the suffix {suffix!r} may "
                        f"be in any of the datatype directories {options}; name "
                        f"one in front of it (`path // \"<datatype>/{name}"
                        "\"`)"
                    )
                (chosen,) = allowed
            elif chosen not in allowed:
                options = ", ".join(sorted(allowed))
                raise BidsNameError(
                    f"cannot place {name!r} in the {chosen!r} directory: a file "
                    f"with the suffix {suffix!r} belongs in "
                    + (f"one of {options}" if len(allowed) > 1 else options)
                )
            target[-1] = ("datatype", chosen)
        path = self
        for _, part in target[len(have):]:
            path = path / part
        return path / name

    def derive(
        self,
        root: object = None,
        /,
        *,
        datatype: str | None = None,
        suffix: str | None = None,
        extension: str | None = None,
        **entities: object,
    ) -> Self:
        """Return the path of a file derived from this one.

        ```python
        t1w = BidsPath("ds/sub-01/ses-1/anat/sub-01_ses-1_T1w.nii.gz")
        t1w.derive("ds/derivatives/seg", desc="brain", suffix="dseg")
        # ds/derivatives/seg/sub-01/ses-1/anat/sub-01_ses-1_desc-brain_dseg.nii.gz
        t1w.derive(desc="brain", suffix="mask")     # in the same dataset
        bold.derive(fmriprep, space="MNI152NLin2009cAsym", desc="preproc")
        bold.derive(fmriprep, desc="confounds", suffix="timeseries",
                    extension=".tsv")
        ```

        The name keeps this name's entities (as `with_entities` does), with
        `entities` set or, with `None`, removed, in canonical order; and its
        suffix and extension, unless given. The file is placed where BIDS
        puts it in the dataset `root`, as `root // name` does: in the
        subject and session folders of its `sub` and `ses` entities, and in
        the datatype folder this path is in (`anat/` for a T1w), unless
        `datatype` is given or the new suffix has another one
        (`table.derive(suffix="scans")` goes to the session folder). A
        suffix that brainfilter does not know is placed in that datatype
        folder too.

        Nothing is read or written: the derived file need not exist, and
        neither does `root`.

        Parameters
        ----------
        root
            The dataset to put the file in: a path, or a string opened with
            this path's family and mode (a derivative dataset,
            `"ds/derivatives/seg"`). By default, this path's own dataset:
            the folder above its `sub-<label>`, session and datatype
            folders.
        datatype
            The datatype folder of the derived file, when it is not this
            path's (`anat`, `func`, ...).
        suffix, extension
            The suffix (`dseg`) and extension (`.tsv`) of the derived file.
        **entities
            Entities to set (`desc="brain"`, `space="MNI152NLin2009cAsym"`),
            or to remove (`acq=None`).

        Raises
        ------
        BidsNameError
            If this name is not the BIDS name of a file, or the derived
            file has no place in a dataset (see `__floordiv__`).
        ValueError
            If an entity, the suffix or the extension is not valid.
        """
        parsed = self._parsed_bids("derive a file from it")
        if not parsed.is_file_name or not parsed.extension:
            raise BidsNameError(
                f"cannot derive a file from {self.name!r}: it is not the BIDS "
                "name of a file (<key>-<label>_..._<suffix><extension>)"
            )
        new = self.with_entities(entities) if entities else self
        if suffix is not None:
            new = new.with_suffix(suffix)
        if extension is not None:
            new = new.with_extension(extension)
        name = new.name

        # This path's dataset (above its subject, session and datatype
        # folders), and the datatype folder it is in.
        top, here = self.parent, None
        if top.name in DATATYPES:
            top, here = top.parent, top.name
        if _is_label_folder(top.name, "ses"):
            top = top.parent
        if _is_label_folder(top.name, "sub"):
            top = top.parent
        else:
            top, here = self.parent, None
        if root is None:
            root = top
        elif not isinstance(root, type(self)._root):  # type: ignore[attr-defined]
            root = type(self)._root(root, mode=self.mode)  # type: ignore[attr-defined]

        # The derived file stays in this datatype folder, if it may be in it.
        derived = parse_name(name)
        if (
            datatype is None and here is not None
            and "sub" in derived.entities
            and derived.suffix not in TABLE_LEVELS
            and here in SUFFIX_DATATYPES.get(derived.suffix, {here})
        ):
            datatype = here
        return root // (name if datatype is None else f"{datatype}/{name}")  # type: ignore[operator]

    def with_suffix(self, suffix: str) -> Self:  # type: ignore[override]
        """Return a path whose name has another BIDS suffix.

        !!! warning "This is not the file extension"
            See `with_extension` to replace `.nii.gz`.

        Raises
        ------
        BidsNameError
            If the name is not a BIDS name.
        ValueError
            If `suffix` is empty, starts with a dot, or contains `_`, `-`,
            `.` or `/`.
        """
        parsed = self._parsed_bids("set the suffix")
        name = format_name(parsed.entities, check_suffix(suffix), parsed.extension)
        return self.with_name(name)

    def with_extension(self, extension: str) -> Self:
        """Return a path whose name has another extension (`.nii.gz`).

        Any name has an extension, so this works on non-BIDS names too.
        """
        return self.with_name(self.basename + check_extension(extension))

    def with_basename(self, basename: str) -> Self:
        """Return a path whose name has another basename, same extension."""
        if not basename or "." in basename or "/" in basename:
            raise ValueError(
                f"invalid basename {basename!r}: it must be non-empty and "
                "contain no '.' or '/'"
            )
        return self.with_name(basename + self.extension)


def _is_label_folder(name: str, key: str) -> bool:
    """Whether `name` is a `<key>-<label>` folder (`sub-01`, `ses-1`)."""
    parsed = parse_name(name)
    return (
        parsed.suffix is None and not parsed.extension
        and list(parsed.entities) == [key]
    )


def _seal(root: type) -> None:
    """Record a family's classes and the class of each role on its root.

    Each root is sealed here, alone, and again by `brainfilter.filetypes`
    once its file and folder types are defined. A subclass defined after
    that, outside brainfilter, is not one of the family's own classes: it
    is never swapped for another, nor dispatched to.
    """
    classes = {root}
    stack = [root]
    while stack:
        for sub in stack.pop().__subclasses__():
            if sub not in classes:
                classes.add(sub)
                stack.append(sub)
    root._root = root
    root._builtin = frozenset(classes)
    root._by_role = {
        c.__dict__["_role"]: c for c in classes if c.__dict__.get("_role")
    }


# -- concrete paths ------------------------------------------------------------
@guard_members
class BidsPath(FilteredMixin, TreeMixin, BidsPathMixin, Path):
    """A BIDS file or directory, on any storage `bagof.paths.Path` supports.

    The class is picked from the name; see the module documentation.

    A directory is a mapping of its children (`dataset["sub-01"]["anat"]`,
    `keys()`, iteration), a JSON file a mapping of its content
    (`sidecar["RepetitionTime"]`, `as_dict()`), and a TSV file a mapping of
    its columns (`table["age"]`, `as_dict()`, `as_list()`,
    `as_dataframe()`). A file's `sidecars` are the JSON sidecars that apply
    to it, nearest first, and its `sidecar` their merged content. A data
    file's `companions` are the other files that come along with it
    (`events.tsv`, `physio.tsv.gz`, a `.bval`, ...), nearest first, and its
    `fieldmaps` the fieldmap images meant to correct it, named by their
    `IntendedFor` or matched by `B0FieldIdentifier`, sorted by path.
    `companion(name)` gives one companion by its suffix, or the image
    paired with this one (`dwi.companion("bval")`,
    `bold.companion("sbref")`), and a diffusion image, a functional run and
    an ASL series have shortcuts to theirs: `dwi.bval`, `dwi.bvec` and
    `dwi.sbref`; `bold.events` and `bold.sbref`; `asl.aslcontext` and
    `asl.m0scan`. Other files have none of these attributes.

    `dataset // "sub-01_ses-1_T1w.nii.gz"` is the path where BIDS puts a
    file of that name (`dataset/sub-01/ses-1/anat/...`), while `/` joins a
    path exactly as written; see `__floordiv__`.

    A path is read-only unless it is built with `mode="w"` (or returned by
    `with_mode("w")`), and every path derived from it has its mode. On a
    writable path, `sidecar[key] = value`, `del sidecar[key]`,
    `table[column] = values` and `del table[column]` write the file at
    once, in one atomic replace; inside `with dataset:` they are kept until
    the block ends. See `brainfilter.Transaction`.

    `dataset.with_filter(f)` (or `BidsPath(url, filter=f)`) is the dataset
    seen through a `BidsFilter`: `iterdir()`, `glob()`, `rglob()`,
    `walk()`, `subjects()`, `sessions()` and the mapping of children list
    what it selects, and every path derived from it carries it; with
    `virtual=True`, a file it does not list does not exist. See
    `with_filter`.
    """

    _located: ClassVar[bool] = True

    # `_sidecar_memo`: the sidecars a table found last time (see `_tree`);
    # `_filt`: the filter the path carries (see `_filtered`).
    __slots__ = ("_filt", "_mode", "_sidecar_memo")


_seal(BidsPath)


# -- pure paths ----------------------------------------------------------------
class PureBidsPath(BidsPathMixin, PurePath):
    """A BIDS file or directory name, for lexical operations only.

    The same BIDS surface as `BidsPath`, over a `bagof.paths.PurePath`: a
    local path or a remote URL is parsed with no backend and no I/O.

    A pure path has a mode too, although it does nothing with it, so that
    a `BidsPath` or an `AsyncBidsPath` built from it has the same mode:
    `BidsPath(PureBidsPath("ds", mode="w"))` is writable.
    """

    __slots__ = ("_mode",)


_seal(PureBidsPath)


# -- async paths ---------------------------------------------------------------
@guard_members
class AsyncBidsPath(AsyncFilteredMixin, AsyncTreeMixin, BidsPathMixin, AsyncPath):
    """A BIDS file or directory whose I/O members are coroutines.

    The same BIDS surface, class dispatch and mode as `BidsPath`, over a
    `bagof.paths.AsyncPath`. Python cannot await indexing, so the mappings
    have coroutine methods instead: `await dataset.child("sub-01")`,
    `await sidecar.get("RepetitionTime")`, `await sidecar.set(key, value)`,
    `await sidecar.delete(key)`, `await table.get("age")`,
    `await table.set(column, values)`, `await table.delete(column)`. The
    rest is awaited under its sync name (`await dataset.keys()`,
    `await sidecar.as_dict()`, `await table.as_list()`,
    `await data.sidecars`, `await data.sidecar`, `await data.companions`,
    `await data.fieldmaps`, `await data.companion("events")`, and the
    shortcuts `await dwi.bval`, `await bold.events`, `await asl.m0scan`,
    ...), and iteration is `async for`. Writes are kept until the end of
    `async with dataset:`. A filtered path (`with_filter`) lists, with
    `async for`, what its filter selects, as on `BidsPath`.
    """

    _located: ClassVar[bool] = True

    # `_sidecar_memo`: the sidecars a table found last time (see `_tree`);
    # `_filt`: the filter the path carries (see `_filtered`).
    __slots__ = ("_filt", "_mode", "_sidecar_memo")


_seal(AsyncBidsPath)
