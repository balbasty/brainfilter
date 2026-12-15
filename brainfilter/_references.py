"""References between files: a path's dataset, BIDS URIs and `DatasetLinks`.

A sidecar names another file with a BIDS URI, `bids:<dataset-name>:<path>`:
an empty name (`bids::sub-01/anat/sub-01_T1w.nii.gz`) is the dataset the
sidecar is in, and any other is a key of the `DatasetLinks` of that
dataset's `dataset_description.json`, which maps it to a location, local
or remote. Before BIDS URIs, references were paths relative to the dataset
root, the subject folder or the referring file's folder (see `BASES`): BIDS
has deprecated them, but they are still valid, and still common.

The searches here follow the protocol of `_associated`: each is a
generator that yields what it needs (`("probe", directory)`, `("read",
file)`) and is sent the answer, so that one search serves the sync and the
async families (see `TreeMixin.locate` and `AsyncTreeMixin.locate`).

- `search_dataset`: the root of a path's dataset.
- `search_locate`: the path a reference names.
- `search_bids_uri`: the BIDS URI that names a path.
- `search_references`: the files a path's metadata names (`FIELDS`).
- `search_referenced_by`: the files whose metadata names a path.

Besides the requests of `_associated`, `search_referenced_by` may ask
`("list-filtered", directory)`: the names of the children of a filtered
directory that its filter keeps (`directory.iterdir()`).
"""
from __future__ import annotations

import os
import posixpath
import re
from typing import TYPE_CHECKING, Any, NamedTuple, TypeVar

from brainfilter._associated import (
    DATASET_DESCRIPTION,
    _is_data_file,
    _is_entity_directory,
    _is_pipeline,
    _merged_sidecar,
    _probe,
    _relative,
)

if TYPE_CHECKING:
    from collections.abc import Generator

    # A search: yields `(kind, target)` requests, is sent their answers.
    _Search = Generator[tuple[str, Any], Any, Any]

# A path of either family (sync or async).
_P = TypeVar("_P")

# What the legacy form of a reference is relative to: the dataset root
# (`dataset_relative` in the BIDS schema), the subject folder above the
# referring file (`participant_relative`), or that file's own folder
# (`file_relative`).
BASES = ("dataset", "subject", "file")

# The metadata fields that name other files, and what the legacy form of
# each is relative to (see `BASES`), from the BIDS 1.11.2 schema. `None`:
# a BIDS URI only. `"raw"`: the raw dataset of a derivative one (see
# `_raw_root`).
FIELDS: dict[str, str | None] = {
    # Fieldmaps, ASL m0scan, microscopy photo, EEG/MEG/NIRS coordsystem
    # (an iEEG coordsystem: relative to the dataset; see `_base`).
    "IntendedFor": "subject",
    # Derivatives.
    "Sources": "dataset",
    "RawSources": "raw",          # deprecated for `Sources`
    "BasedOn": "subject",         # deprecated for `Sources`
    "SpatialReference": "dataset",  # also a URI, or an object of them
    # MEG.
    "AssociatedEmptyRoom": "dataset",
    "DigitizedHeadPoints": "file",  # in coordsystem.json; a flag elsewhere
    # MRS.
    "AnatomicalImage": None,
    "ReferenceSignal": None,
}

# What `sources` reads: `Sources`, and the fields it deprecates.
SOURCE_FIELDS = ("Sources", "RawSources", "BasedOn")

# A URI scheme, as in `DatasetLinks` values (`file://`, `s3://`, `https:`).
# Two characters at least, so that a Windows drive (`C:`) is not one.
_SCHEME = re.compile(r"[A-Za-z][A-Za-z0-9+.-]+:")


class Dataset(NamedTuple):
    """Where a path's dataset is."""

    root: Any
    """The root folder of the dataset."""
    described: bool
    """Whether `root` holds a `dataset_description.json`."""
    below: tuple[str, ...]
    """The names from `root` down to the path."""


def parse_bids_uri(text: str) -> tuple[str, str] | None:
    """Read a BIDS URI: `bids:<name>:<path>` gives `(name, path)`.

    `None` for a string that is not a BIDS URI (it does not start with
    `bids:`). A BIDS URI whose path is missing, absolute or leaves its
    dataset (`..`) raises `ValueError`, as does one without the second
    colon.
    """
    if not text.startswith("bids:"):
        return None
    name, colon, path = text[len("bids:"):].partition(":")
    if not colon:
        raise ValueError(
            f"invalid BIDS URI {text!r}: it must be bids:<dataset-name>:<path> "
            "(bids::<path> for the dataset of the file that holds it)"
        )
    normal = _relative(path)
    if normal is None or normal == ".":
        raise ValueError(
            f"invalid BIDS URI {text!r}: its path must be relative to the "
            "dataset root, and stay inside it"
        )
    return name, normal


def search_dataset(path: _P) -> _Search:
    """Find the dataset of `path` (see `TreeMixin.dataset`).

    Its root is the nearest folder, `path` itself included, that holds a
    `dataset_description.json` or is a `derivatives/<pipeline>/` folder,
    as for sidecar inheritance. Returns a `Dataset`, or `None` when no
    folder up to the top of the store is one. Each folder is asked once.
    """
    below: list[str] = []
    candidates = [path, *path.parents]  # type: ignore[attr-defined]
    if path.name == DATASET_DESCRIPTION:  # type: ignore[attr-defined]
        below.append(path.name)  # type: ignore[attr-defined]
        candidates = candidates[1:]
    for directory in candidates:
        described = yield from _probe(directory)
        if described or _is_pipeline(directory):
            return Dataset(directory, described, tuple(reversed(below)))
        below.append(directory.name)
    return None


def _join(base: _P, rel: str) -> _P:
    """Join a normal relative `/` path to `base`, part by part."""
    for part in rel.split("/"):
        if part and part != ".":
            base = base / part  # type: ignore[operator]
    return base


def _walk(base: _P, rel: str) -> _P:
    """Join a relative `/` path that may go up (`..`) to `base`."""
    for part in rel.split("/"):
        if part == "..":
            base = base.parent  # type: ignore[attr-defined]
        elif part and part != ".":
            base = base / part  # type: ignore[operator]
    return base


def _open(path: Any, location: str) -> Any:  # noqa: ANN401
    """Open a location of another store as a path of the family of `path`.

    It has the mode of `path` and no filter: a filter selects files of
    the dataset it was given for.
    """
    return type(path)._root(location, mode=path.mode)


def _link_target(path: _P, dataset: Dataset, link: object) -> _P:
    """Return the root of the dataset a `DatasetLinks` value names.

    A value with a scheme (`file:///data/raw`, `s3://bucket/ds`) or an
    absolute path is opened as it is; any other is relative to the root
    of the dataset that holds the link (`../raw`).
    """
    if not isinstance(link, str) or not link:
        raise ValueError(f"invalid DatasetLinks value {link!r}: not a location")
    if _SCHEME.match(link) or link.startswith("/") or os.path.isabs(link):
        return _open(path, link)
    return _walk(dataset.root, link)


def _links(dataset: Dataset) -> _Search:
    """Read the `DatasetLinks` of a dataset: `{}` when it has none."""
    if not dataset.described:
        return {}
    description = yield ("read", dataset.root / DATASET_DESCRIPTION)
    links = description.get("DatasetLinks")
    return links if isinstance(links, dict) else {}


def _subject(path: _P, dataset: Dataset | None) -> _P | None:
    """Return the nearest `sub-<label>` folder above `path`, in its dataset."""
    for directory in path.parents:  # type: ignore[attr-defined]
        if dataset is not None and _key(directory) == _key(dataset.root):
            return None
        if _is_entity_directory(directory.name, "sub"):
            return directory
    return None


def _key(path: Any) -> tuple[str, str]:  # noqa: ANN401
    """Return a key that is equal for two names of the same location."""
    protocol = path.protocol
    where = path.path
    if not protocol:
        where = os.path.normcase(os.path.normpath(os.path.abspath(where)))
    else:
        where = posixpath.normpath("/" + where.lstrip("/"))
    return protocol, where


_context_unset = object()


class _Context:
    """What locating references from one path needs: read once per search."""

    def __init__(self, path: Any) -> None:  # noqa: ANN401
        self.path = path
        self._dataset: Any = _context_unset
        self._links: dict | None = None

    def dataset(self) -> _Search:
        """Return the `Dataset` of the path, or `None`."""
        if self._dataset is _context_unset:
            self._dataset = yield from search_dataset(self.path)
        return self._dataset

    def links(self, dataset: Dataset) -> _Search:
        """Return the `DatasetLinks` of the path's dataset."""
        if self._links is None:
            self._links = yield from _links(dataset)
        return self._links


def search_locate(path: _P, reference: str, base: str = "dataset") -> _Search:
    """Find the path a reference names (see `TreeMixin.locate`)."""
    if base not in BASES:
        raise ValueError(f"base must be one of {BASES}, not {base!r}")
    return (yield from _locate(_Context(path), reference, base))


def _locate(context: _Context, reference: object, base: str | None) -> _Search:
    """Find the path a reference names, from `context.path`.

    `base` is one of `BASES`, `"raw"` or `None` (a BIDS URI only).
    """
    path = context.path
    if not isinstance(reference, str):
        raise TypeError(f"a reference is a string, not {type(reference).__name__}")
    uri = parse_bids_uri(reference)
    if uri is not None:
        name, rel = uri
        dataset = yield from context.dataset()
        if dataset is None:
            raise ValueError(
                f"cannot locate {reference!r}: {str(path)!r} is in no "
                "dataset (no folder above it holds a dataset_description.json)"
            )
        if not name:
            return _join(dataset.root, rel)
        links = yield from context.links(dataset)
        if name not in links:
            known = ", ".join(map(repr, sorted(links))) or "none"
            raise ValueError(
                f"cannot locate {reference!r}: the DatasetLinks of "
                f"{str(dataset.root)!r} do not name {name!r} (they name "
                f"{known})"
            )
        return _join(_link_target(path, dataset, links[name]), rel)

    if base is None:
        raise ValueError(
            f"cannot locate {reference!r}: this field holds BIDS URIs only"
        )
    if _SCHEME.match(reference):
        raise ValueError(
            f"cannot locate {reference!r}: a URI that is not a BIDS URI "
            "names no file of a dataset"
        )
    rel = _relative(reference)
    if rel is None or rel == ".":
        raise ValueError(
            f"cannot locate {reference!r}: a reference that is not a BIDS "
            f"URI is a path relative to the {base} folder, and stays inside it"
        )
    if base == "file":
        return _join(path.parent, rel)  # type: ignore[attr-defined]
    dataset = yield from context.dataset()
    if dataset is None:
        raise ValueError(
            f"cannot locate {reference!r} from the {base} folder: "
            f"{str(path)!r} is in no dataset"
        )
    if base == "dataset":
        return _join(dataset.root, rel)
    if base == "raw":
        return _join(_raw_root(dataset), rel)
    subject = _subject(path, dataset)
    if subject is None:
        raise ValueError(
            f"cannot locate {reference!r} from the subject folder: no "
            f"sub-<label> folder is above {str(path)!r} in its dataset"
        )
    return _join(subject, rel)


def _raw_root(dataset: Dataset) -> Any:  # noqa: ANN401
    """Return the raw dataset of a derivative one, for `RawSources`.

    `RawSources` are relative to the root of the raw dataset: the folder
    above `derivatives/` for a derivative dataset in one, else the dataset
    itself (a derivative dataset kept apart from its raw one).
    """
    root = dataset.root
    return root.parent.parent if _is_pipeline(root) else root


def search_bids_uri(path: _P, relative_to: _P | None = None) -> _Search:
    """Find the BIDS URI that names `path` (see `TreeMixin.as_bids_uri`)."""
    own = yield from search_dataset(path)
    if own is None:
        raise ValueError(
            f"{str(path)!r} has no BIDS URI: it is in no dataset (no folder "
            "above it holds a dataset_description.json)"
        )
    if not own.below:
        raise ValueError(
            f"{str(path)!r} has no BIDS URI: it is the root of its dataset, "
            "and a BIDS URI names a file within one"
        )
    rel = "/".join(own.below)
    if relative_to is None:
        return f"bids::{rel}"
    other = yield from search_dataset(relative_to)
    if other is None:
        raise ValueError(
            f"cannot name {str(path)!r} from {str(relative_to)!r}: that is "
            "in no dataset"
        )
    if _key(other.root) == _key(own.root):
        return f"bids::{rel}"
    links = yield from _links(other)
    for name in sorted(links):
        try:
            target = _link_target(relative_to, other, links[name])
        except ValueError:
            continue
        if _key(target) == _key(own.root):
            return f"bids:{name}:{rel}"
    raise ValueError(
        f"cannot name {str(path)!r} from {str(other.root)!r}: none of its "
        f"DatasetLinks points to {str(own.root)!r}; add one, as "
        '"DatasetLinks": {"<name>": "<location>"} in its '
        "dataset_description.json"
    )


# -- the references of a file -----------------------------------------------------

def _entries(field: str, value: object) -> list[str]:
    """Return the references of a metadata value, in order.

    A string, or a list of them; for `SpatialReference`, also an object of
    them, whose `"orig"` (the image's own space) names no file.
    """
    if field == "SpatialReference" and isinstance(value, dict):
        value = list(value.values())
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, list):
        return []
    entries = [item for item in value if isinstance(item, str) and item]
    if field == "SpatialReference":
        entries = [item for item in entries if item != "orig"]
    return entries


def _base(path: Any, field: str) -> str | None:  # noqa: ANN401
    """Return what the legacy form of `field` is relative to, in `path`."""
    if (
        field == "IntendedFor" and path.parent.name == "ieeg"
        and path.name.endswith("_coordsystem.json")
    ):
        return "dataset"
    return FIELDS[field]


def _metadata(path: Any) -> _Search:  # noqa: ANN401
    """Return the metadata of `path`, as a `dict`.

    A JSON file's own content (a `coordsystem.json`, a fieldmap's
    sidecar), else the merged content of the sidecars of `path`, as in
    `path.sidecar`.
    """
    if path.name.endswith(".json"):
        return (yield ("read", path))
    return (yield from _merged_sidecar(path, {}, {}))


def search_references(
    path: _P, fields: tuple[str, ...] | None = None
) -> _Search:
    """Find the files the metadata of `path` names (`TreeMixin.references`).

    Returns `{field: (path, ...)}` for each field of `fields` (all of
    `FIELDS` by default) whose value names a file that can be located,
    each path once, in the order of the metadata. An entry that cannot be
    located (a URI that is not a BIDS URI, a link `DatasetLinks` do not
    name, a path that leaves its base) is left out.
    """
    meta = yield from _metadata(path)
    return (yield from _resolve(_Context(path), meta, fields or tuple(FIELDS)))


def _resolve(context: _Context, meta: dict, fields: tuple[str, ...]) -> _Search:
    """Locate the references of the `fields` of `meta`, from `context.path`."""
    found: dict[str, tuple] = {}
    for field in fields:
        base = _base(context.path, field)
        targets: list = []
        keys: set = set()
        for entry in _entries(field, meta.get(field)):
            try:
                target = yield from _locate(context, entry, base)
            except ValueError:
                continue
            if _key(target) not in keys:
                keys.add(_key(target))
                targets.append(target)
        if targets:
            found[field] = tuple(targets)
    return found


# -- the files that refer to a file ------------------------------------------------

# Where the files that refer to another with each field are, by BIDS:
# `"subject"`, the subject folder of the file referred to (a fieldmap and
# the images it corrects, an MRS recording and its reference); `"dataset"`,
# its dataset (an MEG recording and the empty-room recording of another
# subject); `"derivatives"`, its dataset and the derivative datasets in
# its `derivatives/` folder (a derivative and its sources).
_SCOPES: dict[str, str] = {
    "IntendedFor": "subject",
    "DigitizedHeadPoints": "subject",
    "AnatomicalImage": "subject",
    "ReferenceSignal": "subject",
    "AssociatedEmptyRoom": "dataset",
    "Sources": "derivatives",
    "RawSources": "derivatives",
    "BasedOn": "derivatives",
    "SpatialReference": "derivatives",
}

# The folders a search for referring files does not go into: other
# datasets (`derivatives/`, searched as datasets of their own), and folders
# whose files BIDS does not describe.
_SKIPPED = frozenset({"derivatives", "sourcedata", "code"})


def fields_of(field: object) -> tuple[str, ...]:
    """Return the fields a `field` argument names: one, several, or all."""
    if field is None:
        return tuple(FIELDS)
    names = (field,) if isinstance(field, str) else tuple(field)  # type: ignore[arg-type]
    for name in names:
        if name not in FIELDS:
            known = ", ".join(FIELDS)
            raise ValueError(
                f"{name!r} is not a metadata field that names files; "
                f"one of {known}"
            )
    return names


class _Cache:
    """The listings and contents a search has asked for, each once."""

    def __init__(self) -> None:
        self.listings: dict[tuple[str, str], set[str]] = {}
        self.contents: dict[str, Any] = {}

    def run(self, search: _Search) -> _Search:
        """Run `search`, answering what was asked already from the cache.

        A `"probe"` of a directory listed already is answered from its
        listing.
        """
        try:
            kind, target = next(search)
            while True:
                if kind == "read":
                    key = str(target)
                    if key not in self.contents:
                        self.contents[key] = yield (kind, target)
                    answer = self.contents[key]
                elif kind == "probe":
                    names = self.listings.get(("list", str(target)))
                    answer = (
                        DATASET_DESCRIPTION in names if names is not None
                        else (yield (kind, target))
                    )
                else:
                    if kind == "list-sidecars":
                        kind = "list"
                    key = (kind, str(target))
                    if key not in self.listings:
                        self.listings[key] = yield (kind, target)
                    answer = self.listings[key]
                kind, target = search.send(answer)
        except StopIteration as done:
            return done.value


def _list_any(directory: Any) -> _Search:  # noqa: ANN401
    """Ask for the children of `directory`: those its filter keeps, if any."""
    kind = "list" if getattr(directory, "filter", None) is None else "list-filtered"
    return (yield (kind, directory))


def _candidates(directory: Any, top: bool = True) -> _Search:  # noqa: ANN401
    """Return the files below `directory` that may refer to others.

    The data files (whose sidecars hold the references) and the
    `coordsystem.json` files, sorted. Folders are the names without a
    dot; those of `_SKIPPED`, and hidden ones, are not gone into, but at
    the top (`directory` may be a `derivatives/` folder).
    """
    found = []
    for name in sorted((yield from _list_any(directory))):
        if name.startswith(".") or (not top and name in _SKIPPED):
            continue
        child = directory / name
        if "." not in name:
            found.extend((yield from _candidates(child, top=False)))
        elif name.endswith("_coordsystem.json") or _is_data_file(child):
            found.append(child)
    return found


def _scopes(path: Any, fields: tuple[str, ...]) -> _Search:  # noqa: ANN401
    """Return the folders where files that refer to `path` may be."""
    dataset = yield from search_dataset(path)
    if dataset is None:
        return []
    wanted = {_SCOPES[field] for field in fields}
    if wanted - {"subject"}:
        scopes = [dataset.root]
    else:
        subject = _subject(path, dataset)
        scopes = [] if subject is None else [subject]
    if "derivatives" in wanted:
        derivatives = dataset.root / "derivatives"
        for name in sorted((yield from _list_any(derivatives))):
            if not name.startswith(".") and "." not in name:
                scopes.append(derivatives / name)
    return scopes


def search_referenced_by(
    path: _P, fields: tuple[str, ...], within: list | None = None
) -> _Search:
    """Find the files whose metadata names `path` (`TreeMixin.referenced_by`).

    The candidates are the files of `_candidates` below the folders of
    `within`, or by default below those where BIDS puts the files that
    refer with `fields` (`_SCOPES`). One refers to `path` when one of
    `fields` of its metadata names `path`, as `search_references` reads it.
    Returns them sorted by path, each once. Each folder is listed, and
    each file read, once.
    """
    cache = _Cache()
    if within is None:
        within = yield from cache.run(_scopes(path, fields))
    own = _key(path)
    seen = {own}
    found = []
    for scope in within:
        for candidate in (yield from cache.run(_candidates(scope))):
            key = _key(candidate)
            if key in seen:
                continue
            seen.add(key)
            meta = yield from cache.run(_metadata(candidate))
            if not any(meta.get(field) for field in fields):
                continue
            refs = yield from cache.run(
                _resolve(_Context(candidate), meta, fields)
            )
            if any(_key(t) == own for targets in refs.values() for t in targets):
                found.append(candidate)
    return tuple(sorted(found, key=str))
