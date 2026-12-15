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
"""
from __future__ import annotations

import os
import posixpath
import re
from typing import TYPE_CHECKING, Any, NamedTuple, TypeVar

from brainfilter._associated import (
    DATASET_DESCRIPTION,
    _is_entity_directory,
    _is_pipeline,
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


def search_locate(path: _P, reference: str, base: str = "dataset") -> _Search:
    """Find the path a reference names (see `TreeMixin.locate`)."""
    if base not in BASES:
        raise ValueError(f"base must be one of {BASES}, not {base!r}")
    if not isinstance(reference, str):
        raise TypeError(f"a reference is a string, not {type(reference).__name__}")
    uri = parse_bids_uri(reference)
    needs_dataset = uri is not None or base != "file"
    dataset = (yield from search_dataset(path)) if needs_dataset else None
    if uri is not None:
        name, rel = uri
        if dataset is None:
            raise ValueError(
                f"cannot locate {reference!r}: {str(path)!r} is in no "
                "dataset (no folder above it holds a dataset_description.json)"
            )
        if not name:
            return _join(dataset.root, rel)
        links = yield from _links(dataset)
        if name not in links:
            known = ", ".join(map(repr, sorted(links))) or "none"
            raise ValueError(
                f"cannot locate {reference!r}: the DatasetLinks of "
                f"{str(dataset.root)!r} do not name {name!r} (they name "
                f"{known})"
            )
        return _join(_link_target(path, dataset, links[name]), rel)

    rel = _relative(reference)
    if rel is None or rel == ".":
        raise ValueError(
            f"cannot locate {reference!r}: a reference that is not a BIDS "
            f"URI is a path relative to the {base} folder, and stays inside it"
        )
    if base == "file":
        return _join(path.parent, rel)  # type: ignore[attr-defined]
    if dataset is None:
        raise ValueError(
            f"cannot locate {reference!r} from the {base} folder: "
            f"{str(path)!r} is in no dataset"
        )
    if base == "dataset":
        return _join(dataset.root, rel)
    subject = _subject(path, dataset)
    if subject is None:
        raise ValueError(
            f"cannot locate {reference!r} from the subject folder: no "
            f"sub-<label> folder is above {str(path)!r} in its dataset"
        )
    return _join(subject, rel)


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
