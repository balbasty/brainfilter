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
the same class as a local one.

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
from brainfilter._tree import (
    AsyncJSONContentMixin,
    AsyncTreeMixin,
    AsyncTSVContentMixin,
    JSONContentMixin,
    Table,
    TreeMixin,
    TSVContentMixin,
)

if TYPE_CHECKING:
    from collections.abc import Awaitable, Mapping

    from typing_extensions import Self

    from brainfilter.filter import BidsFilter

__all__ = [
    "DATATYPES",
    "METADATA_EXTENSIONS",
    "AsyncBidsAslFile",
    "AsyncBidsBoldFile",
    "AsyncBidsCodeDirectory",
    "AsyncBidsDatasetDescriptionFile",
    "AsyncBidsDirectory",
    "AsyncBidsDwiFile",
    "AsyncBidsFile",
    "AsyncBidsJSONFile",
    "AsyncBidsParticipantsFile",
    "AsyncBidsParticipantsSidecarFile",
    "AsyncBidsPath",
    "AsyncBidsPhenotypeFile",
    "AsyncBidsPhenotypeSidecarFile",
    "AsyncBidsSamplesFile",
    "AsyncBidsSamplesSidecarFile",
    "AsyncBidsScansFile",
    "AsyncBidsScansSidecarFile",
    "AsyncBidsSessionsFile",
    "AsyncBidsSessionsSidecarFile",
    "AsyncBidsSidecarFile",
    "AsyncBidsTSVFile",
    "AsyncBidsTableSidecarFile",
    "BidsAslFile",
    "BidsBoldFile",
    "BidsCodeDirectory",
    "BidsDatasetDescriptionFile",
    "BidsDirectory",
    "BidsDwiFile",
    "BidsEntities",
    "BidsFile",
    "BidsJSONFile",
    "BidsNameError",
    "BidsParticipantsFile",
    "BidsParticipantsSidecarFile",
    "BidsPath",
    "BidsPathMixin",
    "BidsPhenotypeFile",
    "BidsPhenotypeSidecarFile",
    "BidsSamplesFile",
    "BidsSamplesSidecarFile",
    "BidsScansFile",
    "BidsScansSidecarFile",
    "BidsSessionsFile",
    "BidsSessionsSidecarFile",
    "BidsSidecarFile",
    "BidsTSVFile",
    "BidsTableSidecarFile",
    "FilteredOutError",
    "PureBidsAslFile",
    "PureBidsBoldFile",
    "PureBidsCodeDirectory",
    "PureBidsDatasetDescriptionFile",
    "PureBidsDirectory",
    "PureBidsDwiFile",
    "PureBidsFile",
    "PureBidsJSONFile",
    "PureBidsParticipantsFile",
    "PureBidsParticipantsSidecarFile",
    "PureBidsPath",
    "PureBidsPhenotypeFile",
    "PureBidsPhenotypeSidecarFile",
    "PureBidsSamplesFile",
    "PureBidsSamplesSidecarFile",
    "PureBidsScansFile",
    "PureBidsScansSidecarFile",
    "PureBidsSessionsFile",
    "PureBidsSessionsSidecarFile",
    "PureBidsSidecarFile",
    "PureBidsTSVFile",
    "PureBidsTableSidecarFile",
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

    # Set on each family root by `_seal`: the root, the classes defined in
    # this module (which dispatch on their name), and the class of each role.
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
        this module is never swapped for another class.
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
        this module keeps its own type.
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
        keep_existing: bool = False,
        sort: bool | None = None,
        **extra_entities: object,
    ) -> Self:
        """Return a path whose name has the given entities.

        Parameters
        ----------
        entities
            Entities to set, `key -> label`. A label of `None` removes the
            entity.
        keep_existing
            Keep the name's other entities. By default they are replaced.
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

        Some suffixes (`events`, `physio`, `channels`, ...) belong to several
        datatypes. Name the datatype in front of the file name
        (`dataset // "func/sub-01_task-rest_events.tsv"`), or start from a
        datatype directory (`dataset / "sub-01" / "func" // name`).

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
            if allowed is None:
                raise BidsNameError(
                    f"cannot place {name!r}: BIDS defines no datatype for "
                    f"the suffix {suffix!r}; {hint}"
                )
            if given is not None and here is not None and given != here:
                raise BidsNameError(
                    f"cannot place {text!r} in {str(self)!r}: it is already "
                    f"in the {here!r} directory; write `path // {name!r}`"
                )
            chosen = given or here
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


def _seal(root: type) -> None:
    """Record a family's classes and the class of each role on its root."""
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


class BidsFile(BidsPath):
    """A BIDS file."""

    __slots__ = ()


class BidsDirectory(BidsPath):
    """A BIDS directory."""

    __slots__ = ()


class BidsCodeDirectory(BidsDirectory):
    """A BIDS `code/` directory."""

    __slots__ = ()
    _role = "code"


class BidsJSONFile(JSONContentMixin, BidsFile):
    """A BIDS JSON file."""

    __slots__ = ()


class BidsDatasetDescriptionFile(BidsJSONFile):
    """A BIDS `dataset_description.json` file."""

    __slots__ = ()
    _role = "dataset_description"


class BidsSidecarFile(BidsJSONFile):
    """A BIDS JSON sidecar."""

    __slots__ = ()
    _role = "sidecar"


class BidsTableSidecarFile(BidsSidecarFile):
    """A BIDS JSON sidecar describing a TSV table's columns."""

    __slots__ = ()


class BidsTSVFile(TSVContentMixin, BidsFile):
    """A BIDS TSV table."""

    __slots__ = ()
    _role = "table"


class BidsParticipantsFile(BidsTSVFile):
    """A BIDS `participants.tsv` file."""

    __slots__ = ()
    _role = "participants"


class BidsParticipantsSidecarFile(BidsTableSidecarFile):
    """A BIDS `participants.json` file."""

    __slots__ = ()
    _role = "participants_sidecar"


class BidsSessionsFile(BidsTSVFile):
    """A BIDS `[sub-<label>_]sessions.tsv` file."""

    __slots__ = ()
    _role = "sessions"


class BidsSessionsSidecarFile(BidsTableSidecarFile):
    """A BIDS `[sub-<label>_]sessions.json` file."""

    __slots__ = ()
    _role = "sessions_sidecar"


class BidsSamplesFile(BidsTSVFile):
    """A BIDS `samples.tsv` file."""

    __slots__ = ()
    _role = "samples"


class BidsSamplesSidecarFile(BidsTableSidecarFile):
    """A BIDS `samples.json` file."""

    __slots__ = ()
    _role = "samples_sidecar"


class BidsScansFile(BidsTSVFile):
    """A BIDS `[sub-<label>[_ses-<label>]_]scans.tsv` file."""

    __slots__ = ()
    _role = "scans"


class BidsScansSidecarFile(BidsTableSidecarFile):
    """A BIDS `[sub-<label>[_ses-<label>]_]scans.json` file."""

    __slots__ = ()
    _role = "scans_sidecar"


class BidsPhenotypeFile(BidsTSVFile):
    """A BIDS `phenotype/<measurement>.tsv` file."""

    __slots__ = ()
    _role = "phenotype"


class BidsPhenotypeSidecarFile(BidsTableSidecarFile):
    """A BIDS `phenotype/<measurement>.json` file."""

    __slots__ = ()
    _role = "phenotype_sidecar"


class BidsDwiFile(BidsFile):
    """A BIDS diffusion image (`*_dwi.nii.gz`).

    Its gradient tables and its single-band reference are a property away:
    `dwi.bval`, `dwi.bvec` and `dwi.sbref` (see `companion`).
    """

    __slots__ = ()
    _role = "dwi"

    @property
    def bval(self) -> Self | None:
        """The `.bval` file that applies to this image, or `None`.

        The same file as `companion("bval")`: the nearest one, so a
        `.bval` shared from higher up is found too.
        """
        return self.companion("bval")

    @property
    def bvec(self) -> Self | None:
        """The `.bvec` file that applies to this image, or `None`.

        The same file as `companion("bvec")`.
        """
        return self.companion("bvec")

    @property
    def sbref(self) -> Self | None:
        """The single-band reference image of this image, or `None`.

        The same file as `companion("sbref")`: the `_sbref` image in this
        directory with the same entities.
        """
        return self.companion("sbref")


class BidsBoldFile(BidsFile):
    """A BIDS functional image (`*_bold.nii.gz`).

    Its events and its single-band reference are a property away:
    `bold.events` and `bold.sbref` (see `companion`).
    """

    __slots__ = ()
    _role = "bold"

    @property
    def events(self) -> Self | None:
        """The `events.tsv` file that applies to this run, or `None`.

        The same file as `companion("events")`: the nearest one, so the
        events of a task shared from higher up are found too.
        """
        return self.companion("events")

    @property
    def sbref(self) -> Self | None:
        """The single-band reference image of this run, or `None`.

        The same file as `companion("sbref")`: the `_sbref` image in this
        directory with the same entities.
        """
        return self.companion("sbref")


class BidsAslFile(BidsFile):
    """A BIDS arterial spin labelling series (`*_asl.nii.gz`).

    Its volume types and its M0 scan are a property away:
    `asl.aslcontext` and `asl.m0scan` (see `companion`).
    """

    __slots__ = ()
    _role = "asl"

    @property
    def aslcontext(self) -> Self | None:
        """The `aslcontext.tsv` file that applies to this series, or `None`.

        The same file as `companion("aslcontext")`.
        """
        return self.companion("aslcontext")

    @property
    def m0scan(self) -> Self | None:
        """The M0 scan of this series, or `None`.

        The same file as `companion("m0scan")`: the `_m0scan` image in this
        directory with the same entities.
        """
        return self.companion("m0scan")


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


class PureBidsFile(PureBidsPath):
    """A BIDS file name."""

    __slots__ = ()


class PureBidsDirectory(PureBidsPath):
    """A BIDS directory name."""

    __slots__ = ()


class PureBidsCodeDirectory(PureBidsDirectory):
    """A BIDS `code/` directory name."""

    __slots__ = ()
    _role = "code"


class PureBidsJSONFile(PureBidsFile):
    """A BIDS JSON file name."""

    __slots__ = ()


class PureBidsDatasetDescriptionFile(PureBidsJSONFile):
    """A BIDS `dataset_description.json` name."""

    __slots__ = ()
    _role = "dataset_description"


class PureBidsSidecarFile(PureBidsJSONFile):
    """A BIDS JSON sidecar name."""

    __slots__ = ()
    _role = "sidecar"


class PureBidsTableSidecarFile(PureBidsSidecarFile):
    """A BIDS JSON sidecar name for a TSV table."""

    __slots__ = ()


class PureBidsTSVFile(PureBidsFile):
    """A BIDS TSV table name."""

    __slots__ = ()
    _role = "table"


class PureBidsParticipantsFile(PureBidsTSVFile):
    """A BIDS `participants.tsv` name."""

    __slots__ = ()
    _role = "participants"


class PureBidsParticipantsSidecarFile(PureBidsTableSidecarFile):
    """A BIDS `participants.json` name."""

    __slots__ = ()
    _role = "participants_sidecar"


class PureBidsSessionsFile(PureBidsTSVFile):
    """A BIDS `[sub-<label>_]sessions.tsv` name."""

    __slots__ = ()
    _role = "sessions"


class PureBidsSessionsSidecarFile(PureBidsTableSidecarFile):
    """A BIDS `[sub-<label>_]sessions.json` name."""

    __slots__ = ()
    _role = "sessions_sidecar"


class PureBidsSamplesFile(PureBidsTSVFile):
    """A BIDS `samples.tsv` name."""

    __slots__ = ()
    _role = "samples"


class PureBidsSamplesSidecarFile(PureBidsTableSidecarFile):
    """A BIDS `samples.json` name."""

    __slots__ = ()
    _role = "samples_sidecar"


class PureBidsScansFile(PureBidsTSVFile):
    """A BIDS `[sub-<label>[_ses-<label>]_]scans.tsv` name."""

    __slots__ = ()
    _role = "scans"


class PureBidsScansSidecarFile(PureBidsTableSidecarFile):
    """A BIDS `[sub-<label>[_ses-<label>]_]scans.json` name."""

    __slots__ = ()
    _role = "scans_sidecar"


class PureBidsPhenotypeFile(PureBidsTSVFile):
    """A BIDS `phenotype/<measurement>.tsv` name."""

    __slots__ = ()
    _role = "phenotype"


class PureBidsPhenotypeSidecarFile(PureBidsTableSidecarFile):
    """A BIDS `phenotype/<measurement>.json` name."""

    __slots__ = ()
    _role = "phenotype_sidecar"


class PureBidsDwiFile(PureBidsFile):
    """A BIDS diffusion image name (`*_dwi.nii.gz`)."""

    __slots__ = ()
    _role = "dwi"


class PureBidsBoldFile(PureBidsFile):
    """A BIDS functional image name (`*_bold.nii.gz`)."""

    __slots__ = ()
    _role = "bold"


class PureBidsAslFile(PureBidsFile):
    """A BIDS arterial spin labelling series name (`*_asl.nii.gz`)."""

    __slots__ = ()
    _role = "asl"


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


class AsyncBidsFile(AsyncBidsPath):
    """A BIDS file, with coroutine I/O."""

    __slots__ = ()


class AsyncBidsDirectory(AsyncBidsPath):
    """A BIDS directory, with coroutine I/O."""

    __slots__ = ()


class AsyncBidsCodeDirectory(AsyncBidsDirectory):
    """A BIDS `code/` directory, with coroutine I/O."""

    __slots__ = ()
    _role = "code"


class AsyncBidsJSONFile(AsyncJSONContentMixin, AsyncBidsFile):
    """A BIDS JSON file, with coroutine I/O."""

    __slots__ = ()


class AsyncBidsDatasetDescriptionFile(AsyncBidsJSONFile):
    """A BIDS `dataset_description.json` file, with coroutine I/O."""

    __slots__ = ()
    _role = "dataset_description"


class AsyncBidsSidecarFile(AsyncBidsJSONFile):
    """A BIDS JSON sidecar, with coroutine I/O."""

    __slots__ = ()
    _role = "sidecar"


class AsyncBidsTableSidecarFile(AsyncBidsSidecarFile):
    """A BIDS JSON sidecar describing a TSV table, with coroutine I/O."""

    __slots__ = ()


class AsyncBidsTSVFile(AsyncTSVContentMixin, AsyncBidsFile):
    """A BIDS TSV table, with coroutine I/O."""

    __slots__ = ()
    _role = "table"


class AsyncBidsParticipantsFile(AsyncBidsTSVFile):
    """A BIDS `participants.tsv` file, with coroutine I/O."""

    __slots__ = ()
    _role = "participants"


class AsyncBidsParticipantsSidecarFile(AsyncBidsTableSidecarFile):
    """A BIDS `participants.json` file, with coroutine I/O."""

    __slots__ = ()
    _role = "participants_sidecar"


class AsyncBidsSessionsFile(AsyncBidsTSVFile):
    """A BIDS `[sub-<label>_]sessions.tsv` file, with coroutine I/O."""

    __slots__ = ()
    _role = "sessions"


class AsyncBidsSessionsSidecarFile(AsyncBidsTableSidecarFile):
    """A BIDS `[sub-<label>_]sessions.json` file, with coroutine I/O."""

    __slots__ = ()
    _role = "sessions_sidecar"


class AsyncBidsSamplesFile(AsyncBidsTSVFile):
    """A BIDS `samples.tsv` file, with coroutine I/O."""

    __slots__ = ()
    _role = "samples"


class AsyncBidsSamplesSidecarFile(AsyncBidsTableSidecarFile):
    """A BIDS `samples.json` file, with coroutine I/O."""

    __slots__ = ()
    _role = "samples_sidecar"


class AsyncBidsScansFile(AsyncBidsTSVFile):
    """A BIDS `[sub-<label>[_ses-<label>]_]scans.tsv` file, with coroutine I/O."""

    __slots__ = ()
    _role = "scans"


class AsyncBidsScansSidecarFile(AsyncBidsTableSidecarFile):
    """A BIDS `[sub-<label>[_ses-<label>]_]scans.json` file, with coroutine I/O."""

    __slots__ = ()
    _role = "scans_sidecar"


class AsyncBidsPhenotypeFile(AsyncBidsTSVFile):
    """A BIDS `phenotype/<measurement>.tsv` file, with coroutine I/O."""

    __slots__ = ()
    _role = "phenotype"


class AsyncBidsPhenotypeSidecarFile(AsyncBidsTableSidecarFile):
    """A BIDS `phenotype/<measurement>.json` file, with coroutine I/O."""

    __slots__ = ()
    _role = "phenotype_sidecar"


class AsyncBidsDwiFile(AsyncBidsFile):
    """A BIDS diffusion image (`*_dwi.nii.gz`), with coroutine I/O.

    `await dwi.bval`, `await dwi.bvec` and `await dwi.sbref`, as on
    `BidsDwiFile`.
    """

    __slots__ = ()
    _role = "dwi"

    @property
    def bval(self) -> Awaitable[Self | None]:
        """The `.bval` file that applies to this image, or `None`.

        Awaitable: `await dwi.bval`, as `await dwi.companion("bval")`.
        """
        return self.companion("bval")

    @property
    def bvec(self) -> Awaitable[Self | None]:
        """The `.bvec` file that applies to this image, or `None`.

        Awaitable: `await dwi.bvec`, as `await dwi.companion("bvec")`.
        """
        return self.companion("bvec")

    @property
    def sbref(self) -> Awaitable[Self | None]:
        """The single-band reference image of this image, or `None`.

        Awaitable: `await dwi.sbref`, as `await dwi.companion("sbref")`.
        """
        return self.companion("sbref")


class AsyncBidsBoldFile(AsyncBidsFile):
    """A BIDS functional image (`*_bold.nii.gz`), with coroutine I/O.

    `await bold.events` and `await bold.sbref`, as on `BidsBoldFile`.
    """

    __slots__ = ()
    _role = "bold"

    @property
    def events(self) -> Awaitable[Self | None]:
        """The `events.tsv` file that applies to this run, or `None`.

        Awaitable: `await bold.events`, as `await bold.companion("events")`.
        """
        return self.companion("events")

    @property
    def sbref(self) -> Awaitable[Self | None]:
        """The single-band reference image of this run, or `None`.

        Awaitable: `await bold.sbref`, as `await bold.companion("sbref")`.
        """
        return self.companion("sbref")


class AsyncBidsAslFile(AsyncBidsFile):
    """A BIDS arterial spin labelling series (`*_asl.nii.gz`), with coroutine I/O.

    `await asl.aslcontext` and `await asl.m0scan`, as on `BidsAslFile`.
    """

    __slots__ = ()
    _role = "asl"

    @property
    def aslcontext(self) -> Awaitable[Self | None]:
        """The `aslcontext.tsv` file that applies to this series, or `None`.

        Awaitable: `await asl.aslcontext`, as
        `await asl.companion("aslcontext")`.
        """
        return self.companion("aslcontext")

    @property
    def m0scan(self) -> Awaitable[Self | None]:
        """The M0 scan of this series, or `None`.

        Awaitable: `await asl.m0scan`, as `await asl.companion("m0scan")`.
        """
        return self.companion("m0scan")


_seal(AsyncBidsPath)
