"""Select files of a BIDS dataset by their names.

A [`BidsFilter`][brainfilter.BidsFilter] is a pattern on names relative to
the dataset root, as a glob is, so it applies to any listing (OpenNeuro,
S3, a local directory, ...) before anything is downloaded::

    >>> f = BidsFilter(sub="01", datatype="anat", acq="mprage")
    >>> f.matches("sub-01/anat/sub-01_acq-mprage_T1w.json")   # one name
    True
    >>> f.could_match("sub-02")             # may anything below match?
    False
    >>> f.select(listing)                   # the paths of a listing that match
    >>> f.select(listing, associated=True)  # ... with the files they need
    >>> ds.with_filter(f).rglob("*")        # a dataset, filtered

Rules
-----
1. *A filter tests one name.* Each condition (an entity, the datatype,
   suffix, extension or kind, `include`, `exclude`, a sidecar value, a
   `participants.tsv` column) is a test on the name, and a name matches a
   filter when it passes every condition. Filters combine with `&`, `|` and
   `~` on what each says about the name.
2. *A filter ranges over every kind of file:* data, companions, sidecars,
   tables, dataset files and other files (see `PureBidsPath.kind`), as a
   glob does. `suffix="bold"` matches the image and every `*_bold.json`;
   `extension=".json"` the sidecars; `BidsFilter()` every file. The `kind`
   condition selects on the kind: `kind="data"`, `kind={"data",
   "companion"}`, `kind=Not("sidecar")`.
3. *What a name has.* The entities, suffix, extension and datatype of a name
   are those of its recording: a file inside a directory recording
   (`*_meg.ds/`, `*.ome.zarr/`) has those of the recording, and is matched
   on the recording's path by `include` and `exclude`, so the recording is
   selected whole or not at all. A name's subject and session are those it
   gives, else those of its `sub-<label>/` and `ses-<label>/` folders. Each
   `derivatives/<pipeline>/` folder is the root of the names below it.
4. *A condition on what a name lacks fails,* unless its value admits
   absence: `task="rest"` does not match `sub-01_T1w.nii.gz`, while
   `task={"rest", Missing}` and `task=Not("x")` do. A name that no sidecar
   describes has no sidecar field, and a name without a subject has no row
   in `participants.tsv`.
5. *Sidecar values and participants.* A sidecar filter tests the merged
   sidecar of the file: the JSON sidecars that apply to it, nearest first,
   a JSON sidecar (or JSON companion, `coordsystem.json`) being its own
   nearest one. Another JSON file (in `code/`, say) holds no sidecar
   values, and is never read. A participants filter tests
   the row of the file's subject. A name alone cannot answer them, so
   `matches` returns `None` for them (three-valued through `&`, `|`, `~`),
   and `select` reads the sidecars of its listing, within each dataset
   root (the listing root, each folder with a `dataset_description.json`,
   each `derivatives/<pipeline>/` folder), and `participants.tsv` under
   `root`.
6. *Which files a listing considers.* `matches` is a test of the name
   alone. A listing (`select`, a filtered path's) first ignores hidden files
   and folders (but inside a directory recording), `derivatives/`,
   `sourcedata/`, `code/` and `stimuli/` unless `folders` requests them,
   and the directories BIDS names; other top-level folders are listed like
   any. With `bidsignore`, it also skips the files the dataset's
   `.bidsignore` names, but the dataset-level files (those at the root and
   in `phenotype/`). An ignored sidecar still gives its values to the
   files it describes. These options are defaults of the filter, which
   `select` may override.
7. *Exactly the matches, sorted.* Without sidecar and participants
   filters, without a `.bidsignore` to read, and without `associated`,
   `f.select(L) == [p for p in sorted(L) if not f._ignores(p) and
   f.matches(p)]`. `associated` adds the files that go with the matches
   (see below); it never removes one.
8. *Pruning.* `could_match(prefix)` is `False` when no name below a
   folder, or no file of a folder whose name begins with a given start
   made of whole `key-label` pairs, can match; a filtered path does not list
   the subject and session folders for which it is `False` (with
   `participants.tsv` read). The labels of the `sub-<label>/` and
   `ses-<label>/` folders are those of every file below them, as BIDS
   requires.

Association
-----------
`associated=` adds, to the files a listing matches, the files that go with
them, and the files that go with those, until nothing more is added. It
takes `False` (the default: none), `True` (every kind but `"other"`), or the
kinds of file to add (`"data"`, `"companion"`, `"sidecar"`, `"table"`,
`"dataset"`; see `PureBidsPath.kind`): only files of those kinds are added,
and a file that is not added brings nothing. It reads no file: the names
decide.

- Any file but a sidecar brings its JSON sidecars, at every level up to its
  dataset root, as `path.sidecars` finds them.
- A data file brings the companions of its recording, as
  `path.companions` finds them (a file inside a directory recording, those
  of the recording); the images of its group (a `bold`, `cbv`, `phase` or
  `dwi` image its `sbref`, an `asl` its `m0scan`, an `svs` or `mrsi` its
  `mrsref`, a `phasediff` its `magnitude1` and `magnitude2`), with its
  entities, in its folder; the other parts of its recording (the same name
  with another extension, of kind `data`: the `.vmrk` and `.eeg` of a
  BrainVision `.vhdr`); the `scans.tsv` of its session, the `sessions.tsv`
  of its subject (in its dataset), and `participants.tsv`.
- A companion, or a table but `participants.tsv`, brings the
  `sessions.tsv` of its subject (not a `scans.tsv`).
- Any file brings the dataset files (`dataset_description.json`, `README`,
  `CHANGES`, ...).

`participants.tsv` and the dataset files are those of the file's dataset
root and of each root above it, up to the listing root: a file of
`derivatives/<pipeline>/` brings those of its pipeline and those of the
raw dataset. A file is added only if the listing considers it: a hidden
file, a file of a folder not in `folders` and a file `.bidsignore` names
never come along. An ignored sidecar still gives its values to a sidecar
filter, but is not returned; `bidsignore=False` returns it. Likewise, only
the recordings the listing considers tell whether an `acq`-tagged photo,
head shape or markers file needs its label (see `path.companions`), so
on a dataset whose `.bidsignore` names recordings, the companions that
come along may differ from `path.companions`. Association does not apply
`exclude`: it can bring back a file `exclude` dropped (to keep the sidecars
out, leave `"sidecar"` out of `associated`). Fieldmaps (`IntendedFor`,
`B0FieldIdentifier`) do not come along (#90).

Matching values
---------------
*Globs for names, literal for values.* On a name (an entity label,
`datatype`, `suffix`, `extension`, `kind`), a plain string with `*`, `?` or
`[` is a glob, matched on the whole label, case-sensitively
(`fnmatch.fnmatchcase`): `sub="0*"` keeps `sub-01` and `sub-02`,
`suffix="T*w"` keeps `T1w` and `T2w`. BIDS labels are alphanumeric, so no
valid label holds these characters, and a string without them matches as
below. On a sidecar field or a `participants.tsv` column, a string is
always literal text, as values may hold these characters (a Siemens
`SequenceName` starts with `*`; a `SeriesDescription` may hold `[ND]`):
there, ask for a pattern with [`Glob`][brainfilter.Glob] or
[`Regex`][brainfilter.Regex].

Each label filter takes a plain value (matched exactly, or as a glob), several values
(any of them) in any iterable but a string -- a list, a tuple, a set, a
`range`, the keys of a dict, a generator (read once) -- a glob
([`Glob`][brainfilter.Glob]), a regex
(a `re.Pattern` or [`Regex`][brainfilter.Regex], which must match the
whole label: `re.compile("1")` matches `sub-1` but not `sub-10`; a
`Regex(..., full=False)` is found anywhere in it instead), a function of
the label that says whether it matches, or a marker of presence:
[`Missing`][brainfilter.Missing] matches a file that does not have the
entity, and [`Present`][brainfilter.Present] one that has it, whatever its
label (`typing.Never` and `typing.Required` are the same markers). A list
or a set may mix all of these: `acq={Missing, "mprage"}`. On `datatype`,
`suffix` and `extension` too: `datatype=Missing` keeps the files outside a
datatype folder. `None`, the default of every keyword, is no filter, so it
is never a value among others: write "absent" as `Missing`
(`acq={Missing, "x"}`, not `acq={None, "x"}`).
[`Not`][brainfilter.Not] keeps what a value does not: `sub=Not("02")`
keeps every subject but `02`. A file without the entity passes `Not(x)`
unless `x` keeps such a file, so `Not(Missing)` is `Present`. `Not` goes around
the whole value (`Not({"01", "02"})`), and works on sidecar and
participants filters too.
An empty collection (`sub=[]`, `sub=set()`) is no filter, as `None` is, so
an empty set computed elsewhere keeps every subject; `Not` of one
(`sub=Not(set())`) matches no name. On a sidecar or participants filter,
where a list is one value, an empty set is no filter.
Plain labels and glob strings may keep their `<key>-` prefix (`"sub-01"`
is `"01"`, `"sub-0*"` is `"0*"`); a pattern is matched against the bare
label.

Index entities (`run`, `echo`, `flip`, `inv`, `split`, `chunk`) compare
plain values by number: `run=1`, `run="1"` and `run="01"` all match
`run-1` and `run-01`. A glob (a glob string too, `run="1*"`) or a regex on
an index entity matches its label as written in the file name.
Other entities compare strings as exact text, but an `int` by number on any
entity: `sub=1` matches `sub-1`, `sub-01` and `sub-001` (never `sub-1a`)
where `sub="1"` matches `sub-1` only.

A filter on a sidecar field or a `participants.tsv` column takes the same
forms, on the value the JSON or the table holds, with three differences. A
plain value is compared with `==` (`2` matches `2.0`, a string is exact
text even with `*`, `?` or `[`, and `True` is not `1`). A list is one
value, compared whole (`SliceTiming=[0.0, 0.5]`), so several values to
choose from go in a set. And `None` inside a set is a value, the JSON
`null` (`n/a` in the table):
`IntendedFor={None}` keeps the files whose sidecar holds `null`, while
`IntendedFor=None` on its own is no filter. `Missing`
matches a file whose sidecars lack the field (a table without the column),
`Present` one that has it, `null` included. A glob or a regex matches text
only, and a function that raises `TypeError`, `ValueError` or
`AttributeError` on a value (a number compared with a string, say) does
not match it.

The `kind` filter takes the kinds of `PureBidsPath.kind` (`"data"`,
`"companion"`, `"sidecar"`, `"table"`, `"dataset"`, `"other"`) and globs
of them (`kind="d*"`); another plain value is an error.

The `include`/`exclude` patterns are matched against the relative path
instead, and a regex there is found anywhere in it (`re.search`) unless
anchored.
"""

from __future__ import annotations

import asyncio
import copy
import fnmatch
import itertools
import json
import os
import pathlib
import re
import typing
from collections.abc import Awaitable, Callable, Iterable, Iterator, Mapping
from pathlib import PurePosixPath
from typing import NamedTuple, TypeVar

import typing_extensions
from bagof.paths import AsyncPath, Path, PurePath

from brainfilter._family import in_family
from brainfilter._names import (
    COMPANION_SUFFIXES,
    DATASET_FILES,
    DATATYPES,
    DIRECTORY_EXTENSIONS,
    ENTITY_LONG_NAMES,
    IMAGE_EXTENSIONS,
    INDEX_ENTITIES,
    KINDS,
    OPTIONAL_FOLDERS,
    PAIRED_IMAGES,
    SORTED_ENTITIES,
    TOP_LEVEL_FILES,
    ParsedPath,
    acq_required,
    applies_by_name,
    data_directory,
    datatype_index,
    datatype_of,
    index_value,
    is_acq_tagged,
    is_companion_file,
    is_companion_recording,
    is_metadata,
    parse_name,
    parse_path,
    path_kind,
    same_label,
)
from brainfilter.bidspath import AsyncBidsPath, BidsPath
from brainfilter.conditions import Condition, Not, Or, Regex, _stable_repr, default_full

if typing.TYPE_CHECKING:
    from brainfilter._filtered import _Filtered

__all__ = ["BidsFilter"]

T = TypeVar("T")
R = TypeVar("R")

# Never ignored by `.bidsignore`.
_NEVER_IGNORED = frozenset({"dataset_description.json", ".bidsignore"})

# BidsFilter keywords that are entity filters under another name.
# The keywords that were renamed before release, and what to write instead.
_RENAMED = {
    "subjects": "sub=",
    "sessions": "ses=",
    "tasks": "task=",
    "datatypes": "datatype=",
    "suffixes": "suffix=",
    "extensions": "extension=",
    "exclude_subjects": "sub=Not(...)",
}


_PARTICIPANTS = "participants.tsv"
_BIDSIGNORE = ".bidsignore"
_DESCRIPTION = "dataset_description.json"

# The markers of presence, from `typing` and `typing_extensions` (distinct
# objects on older Pythons), compared by identity.
_ABSENT_MARKERS = tuple(
    {
        id(m): m
        for m in (
            typing.NoReturn,
            getattr(typing, "Never", None),
            typing_extensions.Never,
            typing_extensions.NoReturn,
        )
        if m is not None
    }.values()
)
_PRESENT_MARKERS = tuple(
    {
        id(m): m
        for m in (
            typing.Any,
            getattr(typing, "Required", None),
            typing_extensions.Any,
            typing_extensions.Required,
        )
        if m is not None
    }.values()
)

# The exceptions that make a test fail on a value instead of raising: what
# a test of the wrong type of value raises (`None < 0.03`, `(2).lower()`).
_WRONG_VALUE = (TypeError, ValueError, AttributeError)


class _Absent:
    """The value of a sidecar field or a table column that is not there."""

    def __repr__(self) -> str:
        return "<absent>"


_ABSENT: object = _Absent()


def _is_marker(value: object, markers: tuple) -> bool:
    return any(value is marker for marker in markers)


def _is_many(value: object) -> bool:
    """Whether a label filter value is several values (any of them).

    Every iterable is, but a string, bytes and a condition (a glob or a
    regex, which is one pattern).
    """
    if isinstance(value, (str, bytes, bytearray, Condition, re.Pattern, Not)):
        return False
    if _is_marker(value, _ABSENT_MARKERS) or _is_marker(value, _PRESENT_MARKERS):
        return False
    # A `typing` marker has `__getitem__`, which `iter()` takes for a
    # sequence (or an `__iter__` that raises), so ask for it after them.
    try:
        iter(value)  # type: ignore[call-overload]
    except TypeError:
        return False
    return True


def _is_test(value: object) -> bool:
    """Whether a value is a function to call on a label or a value."""
    return callable(value) and not isinstance(value, type)


def _guarded(test: Callable[[object], object], value: object) -> bool:
    """Call a test; one that raises on a value of the wrong type fails."""
    try:
        return bool(test(value))
    except _WRONG_VALUE:
        return False


_GLOB_CHARS = frozenset("*?[")


def _is_glob(text: str) -> bool:
    """Whether a plain string of a name filter is a glob.

    BIDS labels, suffixes, datatypes and extensions are alphanumeric (with
    dots for an extension), so `*`, `?` and `[` never appear in one.
    """
    return not _GLOB_CHARS.isdisjoint(text)


class _LabelGlob:
    """A plain string with glob characters, on a name: `fnmatchcase`."""

    def __init__(self, pattern: str) -> None:
        self.pattern = pattern

    def __call__(self, label: object) -> bool:
        return fnmatch.fnmatchcase(str(label), self.pattern)

    def __repr__(self) -> str:
        return f"_LabelGlob({self.pattern!r})"


def _as_condition(value: object) -> Condition | None:
    """Return a filter value as a pattern condition; `None` for another value.

    A regex that did not choose (`full=None`) must match the whole value.
    """
    if isinstance(value, Condition):
        return default_full(value, True)
    if isinstance(value, re.Pattern):
        return Regex(value, full=True)
    return None


class _LabelMatch:
    """`label -> bool` for a label filter; a label of `None` is absent.

    A plain value loses its `<key>-` prefix (when `key` is given). An `int`
    (not a `bool`) matches any all-digit label equal to it as a number, on
    any entity. With `index`, a plain string and the label compare by number
    too; otherwise a string compares as exact text. A string with `*`, `?`
    or `[` is a glob (`fnmatchcase`) on the whole label as written. Conditions
    and tests see the label as written; a regex must match all of it.

    `None` among the values is refused: "absent" is `Never`.
    """

    def __init__(self, values: list, key: str | None, index: bool) -> None:
        self.absent = False  # `Never`: no such entity
        self.present = False  # `Any` / `Required`: any label
        self.exact: set[object] = set()
        self.numbers: set[int] = set()
        self.tests: list[Callable[[object], bool]] = []
        self.index = index
        for item in values:
            _refuse_nested_not(item)
            if item is None:
                raise TypeError(
                    "BidsFilter got None among the values of a filter: None "
                    'means no filter; use Missing (typing.Never) for "absent"'
                )
            if _is_marker(item, _ABSENT_MARKERS):
                self.absent = True
                continue
            if _is_marker(item, _PRESENT_MARKERS):
                self.present = True
                continue
            cond = _as_condition(item)
            if cond is not None:
                self.tests.append(cond)
                continue
            if _is_test(item):
                self.tests.append(item)  # type: ignore[arg-type]
                continue
            if isinstance(item, int) and not isinstance(item, bool):
                self.numbers.add(item)
                continue
            item = str(item)
            if key and item.startswith(key + "-"):
                item = item[len(key) + 1 :]
            if _is_glob(item):
                self.tests.append(_LabelGlob(item))
                continue
            self.exact.add(index_value(item) if index else item)

    def __call__(self, label: object) -> bool:
        if label is None:
            return self.absent
        if self.present:
            return True
        text = str(label)
        number = index_value(text)
        if isinstance(number, int) and number in self.numbers:
            return True
        value = number if self.index else label
        if value in self.exact:
            return True
        return any(_guarded(test, label) for test in self.tests)


class _NotMatch:
    """The opposite of a label or value test (`Not(...)`).

    A file without the entity or the field passes unless the inner test
    keeps such a file. An inner filter that keeps everything (`None`, for
    an empty set) makes one that keeps nothing.
    """

    def __init__(self, inner: Callable[[object], bool] | None) -> None:
        self.inner = inner

    def __call__(self, value: object) -> bool:
        return self.inner is not None and not self.inner(value)


def _refuse_not_none(value: object) -> None:
    if isinstance(value, Not) and value.value is None:
        raise TypeError(
            "BidsFilter got Not(None): None means no filter, so it has no "
            'opposite; use Present for "present" or Missing for "absent"'
        )


def _refuse_nested_not(item: object) -> None:
    if isinstance(item, Not):
        raise TypeError(
            f"BidsFilter got {item!r} among several values: Not goes around "
            "the whole value, as in Not({'a', 'b'})"
        )


def _matcher(
    value: object,
    key: str | None,
    index: bool = False,
) -> _LabelMatch | _NotMatch | None:
    """Build the test of a label filter; `None` or an empty set keeps all."""
    _refuse_not_none(value)
    if value is None:
        return None
    if isinstance(value, Not):
        return _NotMatch(_matcher(value.value, key, index))
    values = list(value) if _is_many(value) else [value]
    if not values:
        return None
    return _LabelMatch(values, key, index)


def _dotted(value: object) -> object:
    """Give each plain extension of a filter value its leading dot."""
    if isinstance(value, Not):
        return Not(_dotted(value.value))
    if _is_many(value):
        return [_dotted(v) for v in value]  # a generator is read once
    if isinstance(value, str) and not value.startswith("."):
        return "." + value
    return value


def _equal(value: object, expected: object) -> bool:
    """Whether a JSON or table value is a plain filter value.

    `==`, but a `bool` is never a number, and a list (or tuple) is compared
    item by item, the same way.
    """
    if isinstance(value, bool) or isinstance(expected, bool):
        return (
            isinstance(value, bool) and isinstance(expected, bool) and value == expected
        )
    if isinstance(expected, (list, tuple)):
        return (
            isinstance(value, (list, tuple))
            and len(value) == len(expected)
            and all(map(_equal, value, expected))
        )
    if isinstance(expected, Mapping):
        return (
            isinstance(value, Mapping)
            and set(value) == set(expected)
            and all(_equal(value[k], expected[k]) for k in expected)
        )
    try:
        return bool(value == expected)
    except Exception:
        return False


class _ValueTest:
    """`value -> bool` for one value of a sidecar or table filter.

    `kind` says how `item` is compared; a class, not a closure, so that a
    filter pickles.
    """

    def __init__(self, kind: str, item: object = None) -> None:
        self.kind = kind
        self.item = item

    def __call__(self, value: object) -> bool:
        kind, item = self.kind, self.item
        if kind == "absent":
            return value is _ABSENT
        if kind == "present":
            return value is not _ABSENT
        if kind == "null":
            return value is None
        if kind == "pattern":
            return isinstance(value, str) and bool(item(value))  # type: ignore
        if value is _ABSENT:
            return False
        if kind == "test":
            return _guarded(item, value)  # type: ignore[arg-type]
        return _equal(value, item)


def _value_test(item: object) -> Callable[[object], bool]:
    """Build `value -> bool` for one value of a sidecar or table filter."""
    _refuse_nested_not(item)
    if _is_marker(item, _ABSENT_MARKERS):
        return _ValueTest("absent")
    if _is_marker(item, _PRESENT_MARKERS):
        return _ValueTest("present")
    if item is None:
        return _ValueTest("null")
    cond = _as_condition(item)
    if cond is not None:
        return _ValueTest("pattern", cond)
    if _is_test(item):
        return _ValueTest("test", item)
    return _ValueTest("equal", item)


class _ValueMatch:
    """`value -> bool` for a sidecar or table filter; `_ABSENT` if not there.

    A set (or frozenset) is any of its members; anything else, a list
    included, is one value.
    """

    def __init__(self, value: object) -> None:
        items = list(value) if isinstance(value, (set, frozenset)) else [value]
        self.tests = [_value_test(item) for item in items]

    def __call__(self, value: object) -> bool:
        return any(test(value) for test in self.tests)


def _value_matcher(value: object) -> _ValueMatch | _NotMatch | None:
    """Build the test of a sidecar or table filter; `None` keeps everything.

    `None` inside a set is the JSON `null` (the table's `n/a`).
    """
    _refuse_not_none(value)
    if value is None:
        return None
    if isinstance(value, Not):
        return _NotMatch(_value_matcher(value.value))
    if isinstance(value, (set, frozenset)) and not value:
        return None
    return _ValueMatch(value)


def _value_matchers(
    given: Mapping,
    what: str,
) -> dict[str, _ValueMatch | _NotMatch]:
    tests = {}
    for key, value in given.items():
        if not isinstance(key, str):
            raise TypeError(
                f"BidsFilter got a {what} filter on {key!r}: a name must be a string"
            )
        match = _value_matcher(value)
        if match is not None:
            tests[key] = match
    return tests


class _NotPattern:
    """The opposite of a path pattern (`include=Not(...)`).

    `inner` is `None` for `Not` of an empty collection, which matches no
    path. A class, not a closure, so that a filter pickles.
    """

    def __init__(self, inner: Callable[[str], bool] | None) -> None:
        self.inner = inner

    def __call__(self, path: str) -> bool:
        return self.inner is not None and not self.inner(path)

    def __repr__(self) -> str:
        return f"Not({self.inner!r})"


def _patterns(value: object, keyword: str = "include") -> object:
    """Coerce include/exclude patterns to one any-of condition.

    A string is a glob, a `re.Pattern` a regex, and `Not(...)` the
    opposite of the patterns it holds. `None` for no filter.
    """
    _refuse_not_none(value)
    if value is None:
        return None
    if isinstance(value, Not):
        return _NotPattern(_patterns(value.value, keyword))
    values = list(value) if _is_many(value) else [value]
    if not values:
        return None
    for item in values:
        _refuse_nested_not(item)
        if (
            item is None
            or _is_marker(item, _ABSENT_MARKERS)
            or _is_marker(item, _PRESENT_MARKERS)
        ):
            raise TypeError(
                f"BidsFilter got {keyword}={value!r}: {keyword}= takes path "
                "patterns (a glob string, a regex, or a list of them), and "
                "Not(...) of them; every file has a path, so Missing and "
                "Present have no meaning there"
            )
    return Or(*values)


# The keywords of `BidsFilter` itself, beside the entities.
_KEYWORDS = (
    "datatype",
    "suffix",
    "extension",
    "kind",
    "include",
    "exclude",
    "associated",
    "folders",
    "entities",
    "sidecar",
    "participants",
    "bidsignore",
)


def _meant_keyword(name: str) -> str | None:
    """Return the keyword a capitalised keyword misspells, or `None`.

    `Suffix` is `suffix`, `Acq` is `acq`, and a plural or singular form of
    a keyword or an entity, or an entity's long name (`Runs`, `Folder`,
    `Subjects`), names it too.
    """
    low = name.lower()
    for word in (low, low[:-1] if low.endswith("s") else None):
        if word in _KEYWORDS or word in SORTED_ENTITIES:
            return word
        if word in ENTITY_LONG_NAMES:
            return ENTITY_LONG_NAMES[word]
    for keyword in _KEYWORDS:
        if low in (keyword[:-1], keyword[:-2]) and keyword.endswith("s"):
            return keyword
    if low.endswith("es") and low[:-2] in _KEYWORDS:  # Suffixes
        return low[:-2]
    return None


def _entity_key(name: str) -> str:
    """Return the key of an entity given by its key or long name (`session`)."""
    return ENTITY_LONG_NAMES.get(name, name)


def _refuse_capitalised_keywords(fields: Mapping[str, object]) -> None:
    """Refuse a sidecar keyword that is a `BidsFilter` keyword with a capital."""
    for name in fields:
        meant = _meant_keyword(name)
        if meant is not None:
            raise TypeError(
                f"BidsFilter got {name}=, which looks like {meant}= with a "
                f"capital letter: write {meant}=, or, to filter on a sidecar "
                f"field named {name!r}, sidecar={{{name!r}: ...}}"
            )


class BidsFilter:
    """A pattern on the names of a BIDS dataset. An empty filter matches all.

    A filter is a test on one name, relative to the dataset root, as a glob
    is: it reads no file to test a name, and ranges over every kind of file
    (data, companions, sidecars, tables, dataset files, other files).
    `f.matches(name)` tests a name, `f.could_match(folder)` tells whether
    anything below a folder can match, and `f.select(paths)` keeps the
    paths of a listing that match.

    Label filters (the entities `sub`, `ses`, `task`, ..., the datatype,
    suffix, extension and kind) match the bare label of each name. An `int`
    matches by number on any entity: `sub=1` matches `sub-1`, `sub-01` and
    `sub-001`, `acq=3` matches `acq-003`, and a label such as `1a` never
    matches it. A string matches exactly (`sub="01"` does not match
    `sub-1`), but on an index entity (`run`, `echo`, ...) by number, so
    `run="1"` matches `run-01`. A string with `*`, `?` or `[` is a glob on
    the whole label (`fnmatch.fnmatchcase`): `sub="0*"`, `suffix="T*w"`,
    `extension=".nii*"`. BIDS labels are alphanumeric, so this never
    changes how a valid label matches. A regex must match the whole label
    (`re.fullmatch`): `sub=re.compile("1")` matches `sub-1`, not `sub-10`;
    a `Regex(..., full=False)` is found anywhere in the label. A glob or
    regex on an index entity sees the label as written. Any iterable but a
    string (a list, a tuple, a set, a `range`, a generator) is any of its
    values, and a function of the label is a test.

    A name that lacks the entity (or has no datatype, suffix or extension)
    does not match a filter on it, unless the filter admits absence:
    `task="rest"` does not match `sub-01_T1w.nii.gz`. `Missing` (or
    `typing.Never`) matches the names without the entity, and `Present`
    (or `typing.Required`) those with it: `acq={Missing, "mprage"}` matches
    the names with no `acq` entity and those with `acq-mprage`. `None` (the
    default) is no filter, and is refused among other values: "absent" is
    `Missing` (`datatype=Missing`). `Not(value)` matches what `value` does
    not (`sub=Not("02")`); a name without the entity matches it unless
    `value` matches such a name. An empty collection (`sub=set()`) is no
    filter either, so it matches every subject, while `Not` of one matches
    no name: write "no subject" as `sub=Not(set())`. A name's subject and
    session are those it gives, else those of its `sub-<label>/` and
    `ses-<label>/` folders.

    Sidecar filters, given as keywords that start with a capital letter
    (`RepetitionTime=2.0`), match a value of the merged sidecar of a file:
    the JSON sidecars that apply to it by inheritance, nearest first (a
    JSON sidecar is its own nearest one; a JSON file of another kind, in
    `code/` say, has no sidecar values). The `participants` filters match a
    value of the row of the file's subject in `participants.tsv`; a file
    without a subject sees every column as missing. A plain
    value is compared with `==` (`2` matches `2.0`; `True` is not `1`), and
    a list or a tuple is one value, compared whole, so several values go in
    a set (or a frozenset): `PhaseEncodingDirection={"j", "j-"}`. A
    function of the value is a test (`EchoTime=lambda t: t < 0.03`), and
    one that raises `TypeError`, `ValueError` or `AttributeError` on a
    value does not match it. `None` alone is no filter; inside a set it is
    the JSON `null` or the table's `n/a` (`IntendedFor={None}`). `Missing`
    matches a field (or column) that is not there, and `Present` one that
    is. A string is literal text there, even with `*`, `?` or `[` (a
    Siemens `SequenceName` starts with `*`): a glob is asked with `Glob`,
    and a glob or a regex matches text only. These are the only filters
    a name alone cannot answer: `matches` returns `None` for them, and
    `select` reads the sidecars or the table.

    Path filters match the path relative to the dataset root: a name must
    match `include` and must not match `exclude`. A glob must match the
    whole path (`fnmatch`); a regex is found anywhere in it (`re.search`)
    unless anchored; `Not(...)` turns the patterns around
    (`include=Not("*.json")`). A file inside a directory recording
    (`*_meg.ds/`, `*.ome.zarr/`) is matched on the recording's path, so the
    recording is selected whole or not at all. No file is protected:
    `exclude="*.json"` excludes `dataset_description.json` too. These are
    conditions on what matches: the files `associated` adds are not
    matched, so they may be files `exclude` names (leave `"sidecar"` out of
    `associated` to keep the sidecars out).

    Filters combine with `|` (or), `&` (and) and `~` (not) into a filter
    of their own: `BidsFilter(acq={"a", "b"}) & (BidsFilter(run=1) |
    BidsFilter(ses=2))`, `BidsFilter(datatype="func") &
    ~BidsFilter(task="rest")`. A name matches the combination when the
    expression of what each filter says about it holds. `~~f` is `f`, and a
    combination prints as it is written.

    The options `associated`, `folders` and `bidsignore` say which files of
    a listing `select` considers, and which it adds to the matches, not
    what a name matches. They are the defaults of `select`, which may
    override them. A combination takes the value its filters give; two
    different values are an error.

    Parameters
    ----------
    datatype, suffix, extension
        Match the names whose datatype directory, BIDS suffix or extension
        (`.nii.gz`; the leading dot may be left out) match. `None` (the
        default) is no filter; `Missing` matches the names that have none
        (`datatype=Missing`: the files outside a datatype folder).
    kind
        Match the names of a kind of file (see `PureBidsPath.kind`):
        `"data"`, `"companion"`, `"sidecar"`, `"table"`, `"dataset"` or
        `"other"`. `kind={"data", "companion"}`, `kind=Not("sidecar")`,
        `kind="d*"`.
    include, exclude
        Patterns matched against the path relative to the dataset root (a
        string is a glob, a `re.Pattern` a regex; a list is any-of; `Not`
        of them is the opposite). A name must match `include` and must not
        match `exclude`; association may add a file `exclude` names.
    associated
        The kinds of file `select` adds by association to the matched
        files: `False` (or `None`, the default) none, `True` every kind
        but `"other"`, or a kind or a collection of kinds among `"data"`,
        `"companion"`, `"sidecar"`, `"table"` and `"dataset"`. See the
        module documentation for what comes along with what.
    folders
        Optional top-level folders that a listing considers, among
        `derivatives`, `sourcedata`, `code` and `stimuli` (other top-level
        folders are always considered). `None` (the default) considers
        none, or, in a combination, those another of its
        filters gives.
    entities
        Filters on any other entity, `{key: value}`.
    sidecar
        Filters on the merged sidecar of each file, `{field: value}`, for
        the fields whose name is not a keyword (or to give them all in one
        mapping).
    participants
        Filters on the columns of `participants.tsv`, `{column: value}`:
        match the files of the subjects whose row matches every one. A
        subject without a row does not match; a file without a subject
        matches when each filter matches a missing column (`Missing`). A
        dataset without `participants.tsv` is an error.
    bidsignore
        Whether `select` honours the dataset's `.bidsignore`: the files it
        names are not considered, but the dataset-level files. It never
        changes which sidecars apply to a file, nor the values `select`
        reads. `None` (the default) honours it, or, in a combination,
        follows another of its filters.
    **kwargs
        Filters on a known BIDS entity by its key (`sub=1`, `ses="pre"`,
        `task="rest"`, `acq="mprage"`, `run={1, 2}`, ...), and on a sidecar
        field for a keyword that starts with a capital letter
        (`RepetitionTime=2.0`). A capitalised keyword that is a keyword of
        `BidsFilter` or an entity (`Suffix=`, `Acq=`) is refused as a
        misspelling; give such a field in `sidecar`.

    Notes
    -----
    The filtering tutorial walks through the rules and the values a filter
    takes. A file's sidecars are found within its dataset: the listing root
    is a dataset root, and so is each folder of the listing that holds a
    `dataset_description.json`, and each `derivatives/<pipeline>/` folder.
    """

    def __init__(
        self,
        *,
        datatype: object = None,
        suffix: object = None,
        extension: object = None,
        kind: object = None,
        include: object = None,
        exclude: object = None,
        associated: object = None,
        folders: Iterable[str] | None = None,
        entities: Mapping | None = None,
        sidecar: Mapping | None = None,
        participants: Mapping | None = None,
        bidsignore: bool | None = None,
        **kwargs: object,
    ) -> None:
        # A generator is read once: read it here, for the filter and its repr.
        datatype, suffix, extension, kind, include, exclude = map(
            _read_once, (datatype, suffix, extension, kind, include, exclude)
        )
        kwargs = {k: _read_once(v) for k, v in kwargs.items()}
        if entities is not None:
            entities = {k: _read_once(v) for k, v in entities.items()}
        if folders is not None and not isinstance(folders, str):
            folders = list(folders)
        self._args = [
            *((k, v) for k, v in kwargs.items() if not k[:1].isupper()),
            *(
                (k, v)
                for k, v in (
                    ("datatype", datatype),
                    ("suffix", suffix),
                    ("extension", extension),
                    ("kind", kind),
                )
                if v is not None
            ),
            *((k, v) for k, v in kwargs.items() if k[:1].isupper()),
            *(
                (k, v)
                for k, v in (
                    ("include", include),
                    ("exclude", exclude),
                    ("entities", entities),
                    ("sidecar", sidecar),
                    ("participants", participants),
                    ("associated", associated),
                    ("folders", folders),
                    ("bidsignore", bidsignore),
                )
                if v is not None
            ),
        ]
        fields = {k: v for k, v in kwargs.items() if k[:1].isupper()}
        kwargs = {k: v for k, v in kwargs.items() if k not in fields}
        _refuse_capitalised_keywords(fields)
        unknown = set(kwargs) - set(SORTED_ENTITIES) - set(ENTITY_LONG_NAMES)
        if unknown:
            hints = "".join(
                f"; use {_RENAMED[k]} instead of {k}="
                for k in sorted(unknown)
                if k in _RENAMED
            )
            raise TypeError(
                f"BidsFilter got unknown keywords {', '.join(sorted(unknown))}"
                f"{hints}; filter on another entity with entities={{key: "
                "value}, and on a sidecar field with a keyword that starts "
                "with a capital letter or with sidecar={field: value}"
            )
        given: dict[str, object] = {}
        spelt: dict[str, str] = {}  # entity key -> the name it was given by
        for name, value in [*(entities or {}).items(), *kwargs.items()]:
            key = _entity_key(str(name))
            if key in given:
                if spelt[key] != name:
                    raise TypeError(
                        f"BidsFilter got two filters for entity {key!r}, as "
                        f"{spelt[key]} and as {name}"
                    )
                raise TypeError(f"BidsFilter got two filters for entity {key!r}")
            given[key] = value
            spelt[key] = str(name)
        on_sidecar = dict(sidecar or {})
        for name, value in fields.items():
            if name in on_sidecar:
                raise TypeError(
                    f"BidsFilter got two filters for sidecar field {name!r}"
                )
            on_sidecar[name] = value

        self.entities: dict[str, _LabelMatch | _NotMatch] = {}
        for key, value in given.items():
            match = _matcher(value, key, key in INDEX_ENTITIES)
            if match is not None:
                self.entities[key] = match
        _check_kinds(kind)
        self.parts: dict[str, _LabelMatch | _NotMatch] = {}
        for part, value in (
            ("datatype", datatype),
            ("suffix", suffix),
            ("extension", _dotted(extension)),
            ("kind", kind),
        ):
            match = _matcher(value, None)
            if match is not None:
                self.parts[part] = match
        self.include = _patterns(include, "include")
        self.exclude = _patterns(exclude, "exclude")
        self.sidecar = _value_matchers(on_sidecar, "sidecar")
        self.participants = _value_matchers(participants or {}, "participants")
        # `Not` of an empty collection on a sidecar field or a column
        # matches no name, which the name alone tells.
        self._matches_nothing = any(
            isinstance(test, _NotMatch) and test.inner is None
            for test in (*self.sidecar.values(), *self.participants.values())
        )
        # The options on how a listing is read, as given (see `_Combined`).
        self._options: dict[str, object] = {}
        if associated is not None:
            self._options["associated"] = _associated_option(associated)
        if bidsignore is not None:
            self._options["bidsignore"] = bool(bidsignore)
        if folders is not None:
            self._options["folders"] = _folders_option(folders)
        self.bidsignore = self._options.get("bidsignore", True)
        self.folders = self._options.get("folders", frozenset())
        # The expression a selection evaluates: this filter alone.
        self._leaves: tuple[BidsFilter, ...] = (self,)
        self._node: object = 0

    def __repr__(self) -> str:
        args = ", ".join(f"{k}={_stable_repr(v)}" for k, v in self._args)
        return f"BidsFilter({args})"

    @property
    def associated(self) -> frozenset[str]:
        """The kinds of file `select` adds by association, by default.

        Empty when it adds none (`associated=False`, the default); every
        kind but `"other"` for `associated=True`. A combination has the
        value its filters give.
        """
        return self._options.get("associated", frozenset())  # type: ignore

    # -- combinations --------------------------------------------------------
    def __and__(self, other: object) -> BidsFilter:
        if not isinstance(other, BidsFilter):
            return NotImplemented
        return _Combined("&", (self, other))

    def __or__(self, other: object) -> BidsFilter:
        if not isinstance(other, BidsFilter):
            return NotImplemented
        return _Combined("|", (self, other))

    def __invert__(self) -> BidsFilter:
        return _Combined("~", (self,))

    def _with_options(
        self,
        *,
        associated: object = None,
        folders: object = None,
        bidsignore: object = None,
    ) -> BidsFilter:
        """Return this filter with other options (`None` keeps an option).

        Each filter of a combination is given them, so every one agrees,
        and the combination keeps its expression and its repr. The filter
        itself is unchanged when no option is given.
        """
        given = {
            key: value
            for key, value in (
                ("associated", associated),
                ("folders", folders),
                ("bidsignore", bidsignore),
            )
            if value is not None
        }
        if not given:
            return self
        return self._rebuilt(given, {})

    def _rebuilt(
        self, given: dict[str, object], done: dict[int, BidsFilter]
    ) -> BidsFilter:
        """`_with_options` of one filter of an expression, shared ones once."""
        if id(self) not in done:
            done[id(self)] = BidsFilter(**{**dict(self._args), **given})
        return done[id(self)]

    @property
    def _reads_participants(self) -> bool:
        return any(leaf.participants for leaf in self._leaves)

    @property
    def _reads_sidecars(self) -> bool:
        return any(leaf.sidecar for leaf in self._leaves)

    def _subject_sets(self, rows: list[Mapping]) -> list[set[str] | None]:
        """Return, for each filter of the expression, the subjects it keeps.

        `None` for a filter without participants filters.
        """
        return [
            leaf._subjects_from(rows) if leaf.participants else None
            for leaf in self._leaves
        ]

    def _settings(
        self,
        associated: object = None,
        folders: object = None,
        bidsignore: object = None,
    ) -> _Settings:
        """Return the options of one selection: the call's, else the filter's."""
        options = dict(self._options)
        if associated is not None:
            options["associated"] = _associated_option(associated)
        if folders is not None:
            options["folders"] = _folders_option(folders)
        if bidsignore is not None:
            options["bidsignore"] = bool(bidsignore)
        return _Settings(
            options.get("associated", frozenset()),  # type: ignore[arg-type]
            options.get("folders", frozenset()),  # type: ignore[arg-type]
            bool(options.get("bidsignore", True)),
        )

    # -- one filter of an expression -----------------------------------------
    def _judge(
        self,
        name: _Name,
        subjects: set[str] | None = None,
    ) -> bool | None:
        """Whether this filter matches a name: `True`, `False` or `None`.

        `None` when a sidecar filter, or a participants filter without
        `subjects` (the subjects whose row matches), decides.
        """
        if self._matches_nothing:
            return False
        entities = name.entities
        for key, match in self.entities.items():
            if not match(entities.get(key)):
                return False
        for part, match in self.parts.items():
            if not match(getattr(name, part) or None):
                return False
        if self.include is not None and not self.include(name.item):
            return False
        if self.exclude is not None and self.exclude(name.item):
            return False
        answer: bool | None = True
        if self.participants:
            sub = entities.get("sub")
            if sub is None:
                if not all(test(_ABSENT) for test in self.participants.values()):
                    return False
            elif subjects is None:
                answer = None
            elif sub not in subjects:
                return False
        if self.sidecar:
            answer = None
        return answer

    def _judge_below(
        self,
        below: _Name | _Below,
        subjects: set[str] | None = None,
    ) -> bool | None:
        """Whether this filter matches the names below a prefix.

        `True` when it matches every one, `False` when it matches none, and
        `None` when that depends on the name. `below` is what every name
        below the prefix has (see `_below`).
        """
        if isinstance(below, _Name):
            return self._judge(below, subjects)
        if self._matches_nothing:
            return False
        answer: bool | None = True
        for key, match in self.entities.items():
            value = _over(match, below.entities.get(key))
            if value is False:
                return False
            if value is None:
                answer = None
        for part, match in self.parts.items():
            # a suffix or an extension may be any below a folder
            known = {"datatype": below.datatype, "kind": below.kind}.get(part)
            value = _over(match, known)
            if value is False:
                return False
            if value is None:
                answer = None
        if self.include is not None or self.exclude is not None:
            answer = None
        if self.participants:
            labels = below.entities.get("sub")
            if subjects is None or labels is None or None in labels:
                answer = None
            elif not any(label in subjects for label in labels):
                return False
            elif not all(label in subjects for label in labels):
                answer = None
        if self.sidecar:
            answer = None
        return answer

    def _outcomes_below(
        self,
        below: _Name | _Below,
        subjects: set[str] | None,
        told: frozenset[str],
    ) -> frozenset:
        """Return the answers `_judge_below` may give for a folder below a prefix.

        `below` is what every name below the prefix has, and `told` what a
        folder below it whose listing costs a request may tell more (see
        `_told_below`): `sub` (with `participants`), `ses`, `datatype`, and
        the `kind` of the top-level folders of a dataset. An answer `True`
        or `False` holds below the prefix too. An unknown one (`None`) can
        turn `False` below only through a condition on what such a folder
        tells, and `True` only if no other condition leaves it open: a
        condition on the file names (suffix, extension, other entities,
        `include`, `exclude`), on the sidecar values, or that a directory
        recording alone could tell, never saves a listing.
        """
        answer = self._judge_below(below, subjects)
        if answer is not None or isinstance(below, _Name):
            return frozenset({answer})
        known = {"datatype": below.datatype, "kind": below.kind}
        labels = below.entities.get("sub")
        open_labels = bool(self.participants) and (
            subjects is None or labels is None or None in labels
        )
        undecided = (
            [
                key
                for key, match in self.entities.items()
                if _over(match, below.entities.get(key)) is None
            ]
            + [
                part
                for part, match in self.parts.items()
                if _over(match, known.get(part)) is None
            ]
            + (["sub"] if open_labels else [])
        )
        tellable = all(key in told for key in undecided) and not (
            self.include is not None or self.exclude is not None or self.sidecar
        )
        outcomes = {None}
        if any(key in told for key in undecided):
            outcomes.add(False)
            if tellable:
                outcomes.add(True)
        return frozenset(outcomes)

    # -- names ---------------------------------------------------------------
    def matches(self, name: object) -> bool | None:
        """Whether a name matches the filter: `True`, `False` or `None`.

        `name` is a path relative to the dataset root, as a `/`-separated
        string or a path object. Each `derivatives/<pipeline>/` folder is
        the root of the derivative dataset below it, as for
        `PureBidsPath.kind`. No file is read: `None` means that a sidecar
        filter, or a participants filter on a file with a subject, decides,
        and that `select` would read them to tell. Combinations are
        three-valued: `None & False` is `False`, `None | True` is `True`
        and `~None` is `None`.

        It is a test of the name alone: the options (`folders`,
        `bidsignore`) and the hidden-file rule do not apply here. A listing
        (`select`, a filtered path's) applies them first, and ignores a hidden
        file or a file of `code/` whatever it matches.

        Examples
        --------
        >>> f = BidsFilter(suffix="bold")
        >>> f.matches("sub-01/func/sub-01_task-rest_bold.json")
        True
        >>> BidsFilter(task="rest").matches("sub-01/anat/sub-01_T1w.nii.gz")
        False
        >>> BidsFilter(RepetitionTime=2).matches("sub-01/anat/sub-01_T1w.nii.gz")
        """
        named = _name(_relative(name, None))
        return _evaluate(self._node, [leaf._judge(named) for leaf in self._leaves])

    def could_match(self, prefix: object) -> bool:
        """Whether a name below `prefix` may match the filter.

        `prefix` is a folder relative to the dataset root, at any level
        (`sub-01`, `sub-01/ses-1`, `sub-01/ses-1/anat`, `derivatives/x`,
        `code`, a directory recording), optionally followed by the start of
        a file name made of whole `key-label` pairs: a last part that ends
        with `_` (`sub-01/sub-01_ses-1_`), or that has several pairs and is
        in a datatype folder (`sub-01/anat/sub-01_acq-mprage` is the start
        of `sub-01_acq-mprage_T1w.nii.gz`, not of
        `sub-01_acq-mprage2_T1w.nii.gz`). Below such a start are the files
        of the folder whose names begin with it, and the files of a
        directory recording there; a name that begins with it but is not
        BIDS (`sub-01_acq-mprage_notes.txt`) has none of its entities. A
        single pair alone (`sourcedata/sub-01`) is a folder. `False` means
        that no name below the prefix matches; `True` means that one may. No
        file is read, so a sidecar or participants condition never rules a
        folder out on its own (but `Not` of an empty collection, which
        matches nothing). Every file below a datatype folder (the one BIDS
        defines, at `sub-<label>/` or `sub-<label>/ses-<label>/` depth; see
        `PureBidsPath.datatype`) has its datatype, in a folder of another
        datatype name nested in it too, so a datatype filter rules out the
        folder.

        The labels of the `sub-<label>/` and `ses-<label>/` folders are
        those of every file below them, as BIDS requires, and the files of
        a datatype folder directly in a subject folder (a subject without
        sessions) have no session: a name that contradicts its folders
        (`sub-01/anat/sub-02_T1w.nii.gz`, `sub-01/anat/sub-01_ses-1_T1w.nii.gz`)
        is not valid BIDS, and may match below a folder for which this is
        `False`.

        Examples
        --------
        >>> f = BidsFilter(sub="01", datatype="anat")
        >>> f.could_match("sub-02")
        False
        >>> f.could_match("sub-01/ses-1/func/sub-01_ses-1_")
        False
        >>> f.could_match("sub-01/ses-1")
        True
        """
        below = _below(_relative(prefix, None))
        return (
            _evaluate(self._node, [leaf._judge_below(below) for leaf in self._leaves])
            is not False
        )

    def _ignores(self, name: object, *, folders: object = None) -> bool:
        """Whether a listing ignores a name, whatever it matches.

        `name` is relative to the dataset root. A hidden file or folder
        (but inside a directory recording), a file in an optional
        top-level folder (`derivatives`, `sourcedata`, `code`, `stimuli`)
        that `folders` (by default, the filter's) does not request, and a
        directory BIDS names (`sub-01`, `sub-01/anat`, ...). Other
        top-level folders are not ignored. `.bidsignore` is not asked here:
        it needs the file's contents. `select` and filtered paths apply this
        before `matches`.
        """
        settings = self._settings(None, folders, None)
        return _ignored(_relative(name, None), settings.folders)

    def _could_match(
        self,
        prefix: str,
        subjects: list[set[str] | None] | None,
    ) -> bool:
        """`could_match`, with the subjects of each participants filter."""
        below = _below(prefix)
        values = [
            leaf._judge_below(below, None if subjects is None else subjects[i])
            for i, leaf in enumerate(self._leaves)
        ]
        return _evaluate(self._node, values) is not False

    # -- listings ------------------------------------------------------------
    def select(
        self,
        paths: Iterable[T],
        root: object = None,
        *,
        associated: object = None,
        folders: Iterable[str] | None = None,
        bidsignore: bool | None = None,
    ) -> list[T]:
        """Return the paths of a listing that match, sorted by relative path.

        A path is kept when the listing considers it and the filter
        matches its name (see `matches`), and, with `associated`, when it
        goes with a kept path (see the module documentation), whatever its
        name: association only adds paths. The listing first ignores hidden
        files and folders, the optional top-level folders not in `folders`
        and the directories BIDS names (`f._ignores`), and, with
        `bidsignore`, the files `.bidsignore` names. A hidden name inside a
        directory recording (`.zattrs` in `*.ome.zarr/`) is part of the
        recording. Other top-level folders are considered.

        The paths should be files, as a listing gives them. A directory
        cannot always be told from a file by its name: the directories BIDS
        names (`sub-01`, `sub-01/ses-1`, `sub-01/anat`, `phenotype`,
        `derivatives`, ...) are skipped, but any other one (a folder inside
        `derivatives/`, say) is treated as a file. So list the files of
        `root` with `root.rglob("*", type="file")`.

        Without sidecar and participants filters, without a `.bidsignore`
        to read, and without `associated`, `f.select(L) == [p for p in
        sorted(L) if not f._ignores(p) and f.matches(p)]`. Association reads
        no file. The others do:

        - the sidecar filters read the JSON sidecars (and JSON companions)
          of the listing that apply to the files they must decide, each
          once, and never another JSON file: from the path
          object given for it or, for a string, under `root`. A sidecar
          applies to the files of its folder and below, up to their
          dataset root: the listing root, each folder of the listing that
          holds a `dataset_description.json`, and each
          `derivatives/<pipeline>/` folder;
        - the participants filters read `participants.tsv` under `root`,
          which they need;
        - a `.bidsignore` in the listing is read and honoured, from the
          path object given for it or, for a string, under `root`; with
          neither, it is not read.

        Parameters
        ----------
        paths
            Paths relative to the dataset root (`/`-separated strings), or
            path objects (`BidsPath`, `PureBidsPath`, ...). With `root`,
            path objects are made relative to it first.
        root
            The dataset root the paths are under.
        associated, folders, bidsignore
            Override the filter's options (see `BidsFilter`) for this call.

        Returns
        -------
        list
            The kept items of `paths`, as given, without duplicates.

        Raises
        ------
        TypeError
            With sidecar filters, if a sidecar to read is a string and
            `root` is not given, and with participants filters, without
            `root`.
        ValueError
            Without `root`, if a path is absolute (`/data/...`,
            `s3://...`): the paths are relative to the dataset root. With
            an unknown kind in `associated`.
        FileNotFoundError
            With participants filters, if the dataset has no
            `participants.tsv`.
        """
        settings = self._settings(associated, folders, bidsignore)
        items: dict[str, T] = {}
        for path in paths:
            items.setdefault(_relative(path, root), path)
        base = None
        if isinstance(root, str) or _readable(root):
            base = in_family(root, BidsPath)
        if self._reads_participants and base is None:
            raise TypeError(
                "a participants filter reads participants.tsv: pass the "
                "dataset root= to select(), as a path that can be read, or "
                "list the dataset filtered (ds.with_filter(f).rglob('*'))"
            )
        ignore = None
        if settings.bidsignore and _BIDSIGNORE in items:
            given = items[_BIDSIGNORE]
            source = (
                in_family(given, BidsPath)
                if _readable(given)
                else None
                if base is None
                else base / _BIDSIGNORE
            )
            if source is not None:
                try:
                    text = source.read_text(encoding="utf-8")
                except FileNotFoundError:
                    text = ""
                ignore = _BidsIgnore.parse(text)
        subjects = None
        if self._reads_participants:
            assert base is not None
            subjects = self._subject_sets(self._participants(base, None))
        selection = _Selection(
            self,
            items,
            settings.folders,
            ignore,
            subjects,
            settings.associated,
        )
        sources = {}
        for rel in selection.reads:
            given = items[rel]
            if _readable(given):
                sources[rel] = given
            elif base is not None:
                sources[rel] = base / rel
            else:
                raise TypeError(
                    "a sidecar filter reads the sidecars of the listing: pass "
                    "path objects that can be read to select(), or the "
                    "dataset root=, or list the dataset filtered "
                    "(ds.with_filter(f).rglob('*'))"
                )
        contents = {rel: _read_json(source) for rel, source in sources.items()}
        return [items[rel] for rel in selection.finish(contents)]

    # -- engine --------------------------------------------------------------
    def _participants(self, root: BidsPath, listed: bool | None) -> list[dict]:
        """Read the rows of `participants.tsv` for the participants filters.

        `listed` says whether the listing has the table; `None` when it is
        not known, and the table is read if it is there. A table that
        `.bidsignore` names is read all the same.
        """
        if listed is False:
            raise _no_participants(root)
        try:
            return _read_rows(root / _PARTICIPANTS)
        except FileNotFoundError:
            if listed:
                raise
            raise _no_participants(root) from None

    def _subjects_from(self, rows: Iterable[Mapping]) -> set[str]:
        """Return the labels of the subjects whose row passes the filters."""
        subjects: set[str] = set()
        for row in rows:
            if "participant_id" not in row:
                raise ValueError(
                    "participants.tsv has no participant_id column, so a "
                    "participants filter cannot tell its subjects apart"
                )
            pid = row["participant_id"]
            if not isinstance(pid, str):
                continue
            if all(
                test(row.get(column, _ABSENT))
                for column, test in self.participants.items()
            ):
                subjects.add(pid[4:] if pid.startswith("sub-") else pid)
        return subjects


_OPERATORS = {"&": "and", "|": "or", "~": "not"}
_PRECEDENCE = {"|": 1, "&": 2, "~": 3}


class _Combined(BidsFilter):
    """Filters combined with `&`, `|` and `~`: a `BidsFilter` of its own.

    It keeps the operands, for its repr, and compiles them into the
    expression a selection evaluates: `_leaves`, the distinct plain filters
    in it, and `_node`, an index into `_leaves` or `(operator, children)`.
    `f & g & h` is one `&` of three operands, and `~~f` is `f`.
    """

    def __init__(self, op: str, operands: tuple[BidsFilter, ...]) -> None:
        if op != "~":
            operands = tuple(
                inner
                for operand in operands
                for inner in (
                    operand._operands
                    if isinstance(operand, _Combined) and operand._op == op
                    else (operand,)
                )
            )
        self._op = op
        self._operands = operands
        leaves: list[BidsFilter] = []
        self._node = _compile(self, leaves, {})
        self._leaves = tuple(leaves)
        self._options = _agreed_options(self._leaves)
        self.bidsignore = self._options.get("bidsignore", True)
        self.folders = self._options.get("folders", frozenset())

    def __invert__(self) -> BidsFilter:
        if self._op == "~":
            return self._operands[0]
        return super().__invert__()

    def __reduce__(self) -> tuple:
        return _combined, (self._op, self._operands)

    def _rebuilt(
        self, given: dict[str, object], done: dict[int, BidsFilter]
    ) -> BidsFilter:
        if id(self) not in done:
            done[id(self)] = _combined(
                self._op,
                tuple(operand._rebuilt(given, done) for operand in self._operands),
            )
        return done[id(self)]

    def __repr__(self) -> str:
        def shown(operand: BidsFilter) -> str:
            text = repr(operand)
            if (
                isinstance(operand, _Combined)
                and _PRECEDENCE[operand._op] < _PRECEDENCE[self._op]
            ):
                return f"({text})"
            return text

        if self._op == "~":
            return "~" + shown(self._operands[0])
        return f" {self._op} ".join(map(shown, self._operands))


# A combination is a `BidsFilter` to the user, in messages too.
_Combined.__name__ = _Combined.__qualname__ = "BidsFilter"


def _combined(op: str, operands: tuple[BidsFilter, ...]) -> _Combined:
    """Build a combination again (for pickle, which finds it by this name)."""
    return _Combined(op, operands)


def _compile(
    f: BidsFilter,
    leaves: list[BidsFilter],
    index: dict[int, int],
) -> object:
    """Return the node of `f`, adding the plain filters in it to `leaves`."""
    if isinstance(f, _Combined):
        children = tuple(_compile(o, leaves, index) for o in f._operands)
        return (_OPERATORS[f._op], children)
    if id(f) not in index:
        index[id(f)] = len(leaves)
        leaves.append(f)
    return index[id(f)]


def _as_filter(value: object, what: str = "filter=") -> BidsFilter | None:
    """Read a filter given as a `BidsFilter`, a mapping of its keywords, or None.

    A mapping is `BidsFilter(**mapping)`: its option keys (`associated`,
    `folders`, `bidsignore`) are set explicitly, as on a `BidsFilter`, and
    a key `BidsFilter` does not take raises what it raises. `what` names
    the argument in the `TypeError` another value raises.
    """
    if value is None or isinstance(value, BidsFilter):
        return value
    if isinstance(value, Mapping):
        return BidsFilter(**value)
    raise TypeError(
        f"{what} takes a BidsFilter, a mapping of its keywords or None, "
        f"not {type(value).__name__}"
    )


def _agreed_options(leaves: Iterable[BidsFilter]) -> dict[str, object]:
    """Return the options on how the dataset is read that the filters give.

    A filter that leaves one out takes the value the others give; two
    filters that give different values are an error.
    """
    options: dict[str, object] = {}
    for leaf in leaves:
        for key, value in leaf._options.items():
            if key in options and options[key] != value:
                given = sorted(map(_shown_option, (options[key], value)))
                raise ValueError(
                    f"BidsFilter got {key}={given[0]} and {key}={given[1]} "
                    f"in one combination: {key}= applies to the whole "
                    "dataset, so give it on one filter, or the same on each"
                )
            options[key] = value
    return options


def _shown_option(value: object) -> str:
    if isinstance(value, frozenset):
        return repr(sorted(value))
    return repr(value)


def _evaluate(
    node: object,
    values: list[bool | None],
    negation: bool | None = None,
) -> bool | None:
    """Evaluate an expression of `_Combined` on the answers of its filters.

    `values[i]` answers for `_leaves[i]`, `None` when it is not known yet;
    the result is `None` when it depends on one of those. With `negation`,
    every `~` answers that, whatever its operand.
    """
    if isinstance(node, int):
        return values[node]
    op, children = node  # type: ignore[misc]
    if op == "not":
        if negation is not None:
            return negation
        value = _evaluate(children[0], values)
        return None if value is None else not value
    stop = op == "or"  # the answer that decides an `or` (an `and`)
    result: bool | None = not stop
    for child in children:
        value = _evaluate(child, values, negation)
        if value is stop:
            return stop
        if value is None:
            result = None
    return result


def _read_once(value: object) -> object:
    """Read a filter value that can be read once (a generator) into a list."""
    if isinstance(value, Not):
        inner = _read_once(value.value)
        return value if inner is value.value else Not(inner)
    if _is_many(value) and iter(value) is value:  # type: ignore[call-overload]
        return list(value)  # type: ignore[call-overload]
    return value


class _Settings(NamedTuple):
    """The options of one selection (see `BidsFilter._settings`).

    `associated` is the kinds of file association adds (empty: none).
    """

    associated: frozenset[str]
    folders: frozenset[str]
    bidsignore: bool


# The kinds of file `associated=True` adds: every kind but `other`, which no
# relation brings.
_ASSOCIATED_KINDS = tuple(kind for kind in KINDS if kind != "other")


def _associated_option(value: object) -> frozenset[str]:
    """Check a value of `associated=`: the kinds of file to add.

    `False` adds none, `True` every kind but `"other"`; a kind or a
    collection of kinds adds those (an empty one none).
    """
    if value is False:
        return frozenset()
    if value is True:
        return frozenset(_ASSOCIATED_KINDS)
    if isinstance(value, str):
        value = [value]
    elif isinstance(value, Not) or not _is_many(value):
        raise TypeError(
            f"BidsFilter got associated={value!r}: associated= takes True, "
            "False, or the kinds of file to add (a kind or a collection of "
            f"them, among {', '.join(map(repr, _ASSOCIATED_KINDS))})"
        )
    kinds = frozenset(value)  # type: ignore[arg-type]
    for kind in kinds:
        if kind not in _ASSOCIATED_KINDS:
            raise ValueError(
                f"BidsFilter got {kind!r} in associated=: the kinds of file "
                f"it adds are {', '.join(map(repr, _ASSOCIATED_KINDS))} (no "
                "file of kind 'other' is associated with another)"
            )
    return kinds


def _folders_option(value: object) -> frozenset[str]:
    """Check a value of `folders=`: some of `OPTIONAL_FOLDERS`."""
    if isinstance(value, str):
        value = [value]
    folders = frozenset(value)  # type: ignore[arg-type]
    unknown = folders - set(OPTIONAL_FOLDERS)
    if unknown:
        raise ValueError(
            f"Unknown optional folders: {', '.join(sorted(unknown))}; "
            f"expected some of {', '.join(OPTIONAL_FOLDERS)}"
        )
    return folders


def _check_kinds(value: object) -> None:
    """Refuse a plain value of `kind=` that is not a kind of file."""
    if isinstance(value, Not):
        _check_kinds(value.value)
        return
    if value is None:
        return
    for item in value if _is_many(value) else [value]:  # type: ignore
        if isinstance(item, str) and item not in KINDS and not _is_glob(item):
            raise ValueError(
                f"BidsFilter got kind={item!r}: a kind of file is one of "
                f"{', '.join(map(repr, KINDS))}"
            )


def _root_depth(parts: tuple[str, ...], folder: bool = False) -> int:
    """Return how many leading parts are `derivatives/<pipeline>/` folders.

    Each such folder is the root of a derivative dataset, as for
    `PureBidsPath.kind`: the name of a file below it is judged from the
    innermost one. With `folder`, `parts` is a folder, whose files are
    one level deeper.
    """
    depth, extra = 0, 1 if folder else 0
    while len(parts) + extra - depth > 2 and parts[depth] == "derivatives":
        depth += 2
    return depth


class _Name:
    """What a filter tests of a name (see `_name`).

    The entities, suffix, extension and datatype of the recording the path
    lies in (`item`, see `ParsedPath`), with the subject and session of
    the `sub-<label>/` and `ses-<label>/` folders when its name lacks them,
    the directory of its item (`folder`, `""` at the root), and its kind
    (worked out when it is asked for).
    """

    __slots__ = (
        "path",
        "parts",
        "parsed",
        "item",
        "folder",
        "entities",
        "suffix",
        "extension",
        "datatype",
        "_kind",
    )

    def __init__(
        self,
        path: str,
        parts: tuple[str, ...],
        parsed: ParsedPath,
        entities: dict,
    ) -> None:
        self.path = path
        self.parts = parts
        self.parsed = parsed
        self.item = parsed.item
        self.folder = _folder(parsed)
        self.entities = entities
        self.suffix = parsed.suffix
        self.extension = parsed.extension
        self.datatype = parsed.datatype
        self._kind: str | None = None

    @property
    def kind(self) -> str:
        if self._kind is None:
            self._kind = path_kind(self.parts)
        return self._kind


def _name(path: str) -> _Name:
    """Read a `/`-separated path relative to the dataset root for a filter."""
    parsed = parse_path(path)
    parts = tuple(path.split("/"))
    entities = parsed.entities
    if "sub" not in entities or "ses" not in entities:
        folders = parts[_root_depth(parts) : -1]
        if folders and _is_entity_directory(folders[0], "sub"):
            entities = dict(entities)
            entities.setdefault("sub", parse_name(folders[0]).entities["sub"])
            if len(folders) > 1 and _is_entity_directory(folders[1], "ses"):
                entities.setdefault("ses", parse_name(folders[1]).entities["ses"])
    return _Name(path, parts, parsed, entities)


class _Below(NamedTuple):
    """What every name below a prefix has (see `_below`).

    `entities` maps an entity to the labels it may have (`None` for
    absent); an entity left out may have any. `datatype` and `kind` are
    the values they may have, `None` when any. A suffix or an extension may
    be any.
    """

    entities: dict[str, frozenset]
    datatype: frozenset | None
    kind: frozenset | None


# The top-level folders whose files are all of kind "other" (but a
# `dataset_description.json`, and a directory recording).
_OTHER_FOLDERS = frozenset(OPTIONAL_FOLDERS) - {"derivatives"}


def _below(prefix: str) -> _Name | _Below:
    """Read a prefix for `could_match`: what every name below it has.

    `prefix` is a folder relative to the dataset root, optionally followed
    by the start of a file name made of whole `key-label` pairs: a last
    part that ends with `_`, or that has several pairs and is in a datatype
    folder (see `datatype_index`, whose datatype every name below it has).
    The names below the start of a file name are those of the
    files in its folder whose names begin with it (and of the files of a
    directory recording there): a name that is not BIDS (`sub-01_acq-x_
    notes.txt`) has none of its entities. Below a directory recording (or at
    one, known as such by its extension), every name has what the recording
    has: the `_Name` of a file inside it is returned.
    """
    parts = tuple(p for p in prefix.split("/") if p and p != ".")
    i = data_directory((*parts, "_")) if parts else None
    if i is not None and (
        i < len(parts) - 1 or parse_name(parts[i]).extension in DIRECTORY_EXTENSIONS
    ):
        return _name("/".join((*parts, "_")))
    rel = parts[_root_depth(parts, folder=True) :]
    folders, start = rel, None
    if rel:
        last = parse_name(rel[-1].rstrip("_"))
        if (
            last.entities
            and last.suffix is None
            and not last.extension
            and (
                rel[-1].endswith("_")
                or (
                    len(last.entities) > 1
                    and datatype_index((*parts[:-1], "_")) == len(parts) - 2
                )
            )
        ):
            folders, start = rel[:-1], last.entities
    entities: dict[str, frozenset] = {}
    datatype = kind = None
    if folders and _is_entity_directory(folders[0], "sub"):
        entities["sub"] = frozenset({parse_name(folders[0]).entities["sub"]})
        if len(folders) > 1 and _is_entity_directory(folders[1], "ses"):
            entities["ses"] = frozenset({parse_name(folders[1]).entities["ses"]})
        elif len(folders) > 1 and folders[1] in DATATYPES:
            # a datatype folder of a subject without sessions: in valid
            # BIDS, no name below it has a session
            entities["ses"] = frozenset({None})
    elif folders and (
        folders[0].startswith(".")
        or folders[0] in _OTHER_FOLDERS
        or not (
            folders[0].startswith("sub-") or folders[0] in ("phenotype", "derivatives")
        )
    ):
        # optional, hidden and unknown top-level folders
        kind = frozenset({"other", "dataset", "data"})
    # The datatype: that of the datatype folder the folder is in or below,
    # if any (see `datatype_index`); else none, unless a datatype folder may
    # come below it (in a subject or session folder, or above the subjects
    # of a dataset).
    folder = parts if start is None else parts[:-1]
    found = datatype_of((*folder, "_"))
    if (
        found is not None
        or start is not None
        or not (
            folders in ((), ("derivatives",))
            or (
                _is_entity_directory(folders[0], "sub")
                and (
                    len(folders) == 1
                    or len(folders) == 2
                    and _is_entity_directory(folders[1], "ses")
                )
            )
        )
    ):
        datatype = frozenset({found})
    if start is not None:
        for key, label in start.items():
            # A name that is not BIDS has no entity.
            entities.setdefault(key, frozenset({label, None}))
    return _Below(entities, datatype, kind)


def _over(match: Callable[[object], bool], values: frozenset | None) -> bool | None:
    """Whether `match` holds for all of `values` (`True`), none, or some.

    `None` when `values` is `None` (any value), but for `Not` of an empty
    collection, which holds for none.
    """
    if values is None:
        if isinstance(match, _NotMatch) and match.inner is None:
            return False
        return None
    answers = {bool(match(value)) for value in values}
    return answers.pop() if len(answers) == 1 else None


def _ignored(path: str, folders: frozenset[str]) -> bool:
    """Whether a listing ignores a path, from the path alone.

    A hidden file or folder (but inside a directory recording), a file in
    an optional top-level folder (`derivatives`, `sourcedata`, `code`,
    `stimuli`) not among `folders`, and a directory BIDS names (`sub-01`,
    `sub-01/anat`, `phenotype`, ...), which a listing of files does not
    hold. `.bidsignore` is not asked: it needs the file's contents.
    """
    if path in TOP_LEVEL_FILES:
        return False
    if not path or path == ".":
        return True
    parts = path.split("/")
    boundary = data_directory(parts)
    named = parts if boundary is None else parts[: boundary + 1]
    if any(p.startswith(".") for p in named) or _is_bids_directory(tuple(parts)):
        return True
    return len(parts) > 1 and parts[0] in OPTIONAL_FOLDERS and (parts[0] not in folders)


def _considered(
    path: str,
    folders: frozenset[str],
    ignore: _BidsIgnore | None,
) -> bool:
    """Whether a selection considers a file of its listing.

    Neither ignored (`_ignored`) nor, but at the dataset level (the root
    and `phenotype/`), named by `.bidsignore`.
    """
    if _ignored(path, folders):
        return False
    return ignore is None or _dataset_level(path) or not ignore.ignores(path)


def _judged(
    leaves: tuple[BidsFilter, ...],
    node: object,
    path: str,
    subjects: list[set[str] | None],
) -> tuple[_Name, list[bool | None], bool | None]:
    """Judge a relative path: its name, each filter's answer, and the verdict.

    `subjects` holds, per filter of the expression, the subjects its
    participants filters keep (`None` for one without them, or before
    `participants.tsv` is read).
    """
    name = _name(path)
    answers = [leaf._judge(name, s) for leaf, s in zip(leaves, subjects)]
    return name, answers, _evaluate(node, answers)


def _verdict(
    f: BidsFilter,
    settings: _Settings,
    rel: str,
    state: _Walk,
) -> bool | None:
    """Whether a listing keeps the file at `rel`, by its name alone.

    `rel` is relative to the dataset root. `False` for a file the listing
    does not consider (see `_considered`, with the `.bidsignore` of
    `state`), else the filter's verdict (see `matches`), with the subjects
    `participants.tsv` keeps (`state.subjects`): `None` when a sidecar
    filter decides (or a participants filter, before the table is read).
    It does not say whether association adds the file.
    """
    if not _considered(rel, settings.folders, state.ignore):
        return False
    subjects = state.subjects or [None] * len(f._leaves)
    return _judged(f._leaves, f._node, rel, subjects)[2]


# The kinds of JSON file that hold sidecar values.
_VALUE_KINDS = frozenset({"sidecar", "companion"})


def _supplies_values(parts: tuple[str, ...]) -> bool:
    """Whether a JSON file holds sidecar values: a sidecar or a companion."""
    return path_kind(parts) in _VALUE_KINDS


class _RuledOut:
    """Whether `select` can leave a path out without parsing its name.

    A path is ruled out when it lies in a subject folder of the listing
    root, or a session folder in one, below which the filter cannot match
    (`could_match`, asked once per folder), and its name agrees with the
    folder's labels, as far as a quick look at its text tells (see
    `_labels`): it does not match, then. A name that contradicts its
    folder (`sub-01/anat/sub-02_T1w.nii.gz`, not valid BIDS) is judged as
    any other, so that `select` stays exact.
    """

    def __init__(
        self,
        f: BidsFilter,
        subjects: list[set[str] | None],
        enabled: bool = True,
    ) -> None:
        self.f = f
        self.subjects = subjects
        # (subject folder, next part) -> the labels a name below must agree
        # with to be ruled out; None when the folders rule nothing out
        self.folders: dict[
            tuple[str, str], list[tuple[str, tuple[str, ...]]] | None
        ] = {}
        self.verdicts: dict[str, bool] = {}  # folder -> may match below
        # Only a filter on the labels (or on participants.tsv) rules a
        # folder out, in practice: the others are not asked (a guess, which
        # only saves time).
        leaves = f._leaves
        self.by_ses = enabled and any("ses" in leaf.entities for leaf in leaves)
        self.by_sub = enabled and (
            self.by_ses
            or any(
                "sub" in leaf.entities or leaf.participants or leaf._matches_nothing
                for leaf in leaves
            )
        )

    def __call__(self, path: str) -> bool:
        if not self.by_sub or not path.startswith("sub-"):
            return False
        parts = path.split("/", 2)
        if len(parts) < 2:
            return False
        key = (parts[0], parts[1] if len(parts) > 2 else "")
        if key not in self.folders:
            self.folders[key] = self._labels(*key)
        labels = self.folders[key]
        if labels is None:
            return False
        for entity, agreeing in labels:
            # each `sub-` (`ses-`) is followed by the folder's label and the
            # end of the pair (which may answer no for a name that agrees)
            if path.count(entity) != sum(map(path.count, agreeing)) + (
                path.endswith(agreeing[0][:-1])
            ):
                return False
        return True

    def _labels(
        self,
        sub: str,
        ses: str,
    ) -> list[tuple[str, tuple[str, ...]]] | None:
        """Return the labels a name below `sub/ses` must agree with.

        Each `sub-` (and `ses-`, for a session folder ruled out) in the
        path must be followed by the folder's label and the end of the
        pair (`_`, `/`, `.` or the end of the path): a name may otherwise
        have another label than its folder. As `(entity, agreeing
        spellings)`; `None` when the folders rule nothing out.
        """
        if not _is_entity_directory(sub, "sub"):
            return None
        folders = [sub]
        if self._may_match(sub):
            if not (self.by_ses and ses and _is_entity_directory(ses, "ses")):
                return None
            if self._may_match(f"{sub}/{ses}"):
                return None
            folders.append(ses)
        return [
            (folder[:4], tuple(folder + end for end in "_/.")) for folder in folders
        ]

    def _may_match(self, folder: str) -> bool:
        verdict = self.verdicts.get(folder)
        if verdict is None:
            verdict = self.verdicts[folder] = self.f._could_match(folder, self.subjects)
        return verdict


class _Selection:
    """One selection among relative path strings.

    Built from the listing, it judges every name it considers (see
    `_considered`) and keeps those the filter matches. `reads` is then the
    sidecars to read for the names a sidecar filter decides, and `finish`
    takes their contents and returns the kept paths, sorted, with the
    files associated with them, of the kinds in `associated` (see
    `_Association`), among those it considers. `subjects` holds, per filter
    of the expression, the subjects its participants filters keep (`None`
    for a filter without them); it is needed when the filter has some.
    After `finish`, `unsure` is the association's (see `_Association`).
    """

    def __init__(
        self,
        f: BidsFilter,
        paths: Iterable[str],
        folders: frozenset[str],
        ignore: _BidsIgnore | None = None,
        subjects: list[set[str] | None] | None = None,
        associated: frozenset[str] = frozenset(),
    ) -> None:
        self.leaves = f._leaves
        self.node = f._node
        if subjects is None:
            assert not f._reads_participants
            subjects = [None] * len(self.leaves)
        listed = list(paths)
        self.scopes = _Scopes(rooted=True)
        for path in listed:
            self.scopes.note(path)
        self.kept: list[str] = []
        self.folders = folders
        self.ignore = ignore
        self.associated = associated
        self.unsure: set[str] = set()
        # The names considered, for the association.
        self.names = _Names()
        # The names that only their sidecars decide, with each filter's
        # answer, `None` where its sidecar filters must tell.
        self.open: dict[str, tuple[_Name, list[bool | None]]] = {}
        # The association needs every name considered (a recording of a
        # folder ruled out may decide whether an `acq`-tagged file comes
        # along), so no folder is ruled out with it.
        ruled_out = _RuledOut(f, subjects, enabled=not associated)
        leaves, node = self.leaves, self.node
        for path in listed:
            if ruled_out(path) or not _considered(path, folders, ignore):
                continue
            name, answers, verdict = _judged(leaves, node, path, subjects)
            if associated:
                self.names.add(path)
            if verdict:
                self.kept.append(path)
                if associated:
                    self.names.add(path, name)
            elif verdict is None:
                self.open[path] = (name, answers)
                if associated:
                    self.names.add(path, name)
        self.chains: dict[str, tuple[str, ...]] = {}
        if self.open:
            # Every JSON sidecar of the listing (or JSON companion), one
            # `.bidsignore` names included; not a hidden one, nor another
            # JSON (in `code/`, say), which is never read as a sidecar.
            candidates = [
                parse_path(p)
                for p in listed
                if p.endswith(".json")
                and not any(part.startswith(".") for part in p.split("/"))
                and _supplies_values(tuple(p.split("/")))
            ]
            by_item = _sidecar_chains(
                [name.parsed for name, _ in self.open.values()],
                candidates,
                self.scopes,
            )
            for path, (name, _) in self.open.items():
                chain = by_item[name.item]
                if (
                    name.item == path
                    and name.extension == ".json"
                    and name.suffix is not None
                    and name.kind in _VALUE_KINDS
                ):
                    chain = (path, *chain)  # a sidecar is its own first
                self.chains[path] = chain
        self.reads = {rel for chain in self.chains.values() for rel in chain}

    def finish(self, contents: Mapping[str, object]) -> list[str]:
        """Return the kept paths, sorted, given the sidecars in `reads`."""
        kept = list(self.kept)
        for path, (_, answers) in self.open.items():
            chain = [contents[r] for r in self.chains[path]]
            answers = [
                _sidecar_passes(leaf, chain) if answer is None else answer
                for leaf, answer in zip(self.leaves, answers)
            ]
            if _evaluate(self.node, answers):
                kept.append(path)
        if self.associated:
            association = _Association(self.names, self.scopes, self.associated)
            result = association.run(kept)
            self.unsure = association.unsure
            return sorted(result)
        return sorted(kept)


# -- selections: the cache of a filtered path -------------------------------------


class _Cache:
    """One selection under a dataset root, kept on a filtered path's `_Filtered`.

    `found` holds every file the walk listed, by its path relative to the
    root, and `kept` those the selection keeps (with what association
    adds). `dirs` holds the folders a listing shows, by parts: every one a
    walk lists (`_descend`) and those above a kept file, with the path the
    listing gave where there is one (`None` otherwise); `tree` the folders
    and kept files of each, sorted (see `_index`). `contents` holds the
    sidecars read, and `state` what the walk learnt (see `_Walk`).
    `missing`: the root could not be listed; `stale`: the store changed in
    a way only a new walk tells. An installed cache is not changed: the
    files written since are applied to a copy (see `_Filtered.view`), and
    `links` holds the paths that are symbolic links: a folder one is shown,
    never walked; a file one is asked what it leads to by `type="file"`.
    """

    __slots__ = (
        "contents",
        "dirs",
        "found",
        "kept",
        "links",
        "missing",
        "stale",
        "state",
        "tree",
    )

    def __init__(self, state: _Walk) -> None:
        self.found: dict[str, typing.Any] = {}
        self.dirs: dict[tuple[str, ...], typing.Any] = {(): None}
        self.kept: set[str] = set()
        self.contents: dict[str, typing.Any] = {}
        self.state = state
        self.tree: dict[tuple[str, ...], tuple[list[str], list[str]]] = {}
        self.links: set[tuple[str, ...]] = set()
        self.missing = self.stale = False

    def copy(self) -> _Cache:
        """Return a copy to make a selection again on, the paths shared."""
        state = copy.copy(self.state)
        state.pruned = list(self.state.pruned)
        state.relisted = set(self.state.relisted)
        new = _Cache(state)
        new.found = dict(self.found)
        new.dirs = dict(self.dirs)
        new.kept = set(self.kept)
        new.contents = dict(self.contents)
        new.tree = self.tree
        new.links = set(self.links)
        new.missing = self.missing
        return new


def _selected(filt: _Filtered, known: Mapping | None = None) -> _Cache:
    """List the dataset of a filtered path once, and make its selection.

    The walk of the root (`filt.root`, bare) prunes as `_descend` says, at
    every level, and lists a folder below which nothing more can be pruned
    in one recursive listing (`_listed_whole`) on a store that is not
    local, one directory at a time; then the selection is made (see
    `_settle`). It returns what `f.select` returns of the whole listing,
    with the filter's options, and lists no folder `select` would not
    consider. So a name that contradicts its folders
    (`sub-01/anat/sub-02_T1w.nii.gz`, or a session in a subject without
    sessions), which is not valid BIDS, may be missed. A listing in
    `known`, by parts, is used instead of listing again. The store is
    listed as it is: a block's files are added on top (see `_overlay`).
    """
    f, settings, root = filt.filter, filt.settings, filt.root
    cache = _Cache(filt.facts_state())
    state, found, dirs = cache.state, cache.found, cache.dirs
    recursive = not root.is_local()
    level: list[tuple[tuple[str, ...], BidsPath]] = [((), root)]
    while level:
        below = []
        for parts, directory in level:
            try:
                children = (
                    known[parts]
                    if known is not None and parts in known
                    else _list(directory)
                )
            except OSError:
                cache.missing = cache.missing or not parts
                continue
            for child, is_dir, is_link in children:
                here = (*parts, child.name)
                if not is_dir:
                    found["/".join(here)] = child
                    if is_link:
                        cache.links.add(here)
                elif is_link:
                    _add_link(f, settings, cache, parts, child)
                elif _descend(f, settings, parts, child.name, state):
                    dirs[here] = child
                    if recursive and _lists_whole(f, parts, child.name, state):
                        _add_whole(filt, cache, here, child, _listed_whole(child))
                    else:
                        below.append((here, child))
        level = below
    return _settle(filt, cache)


async def _aselected(filt: _Filtered, known: Mapping | None = None) -> _Cache:
    """List the dataset of a filtered path once, as a coroutine (see `_selected`).

    The listing goes one level at a time, every directory of a level at
    once (with the recursive listings of the folders listed whole), and
    lists no folder `_selected` would not; the sidecars a sidecar filter
    reads are read at once too (see `_asettle`).
    """
    cache = _Cache(filt.facts_state())
    await _awalk_levels(filt, cache, [((), filt.root)], True, None, known)
    return await _asettle(filt, cache)


def _add_link(
    f: BidsFilter,
    settings: _Settings,
    cache: _Cache,
    parts: tuple[str, ...],
    child: object,
) -> None:
    """Show a symbolic link to a folder as a walk would show the folder.

    It is never walked into, and nothing below it is listed.
    """
    name = child.name  # type: ignore[attr-defined]
    if _descend(f, settings, parts, name, cache.state, record=False):
        cache.dirs[(*parts, name)] = child
        cache.links.add((*parts, name))


def _add_whole(
    filt: _Filtered,
    cache: _Cache,
    parts: tuple[str, ...],
    folder: object,
    entries: list,
) -> None:
    """Add to a selection's listing what is below a folder listed whole.

    `entries` are `(path, is_dir)` (see `_listed_whole`): the files go to
    the listing, and a folder is shown if a walk would list it
    (`_descend`).
    """
    for below, path, is_dir, shown in _whole(filt, cache.state, parts, folder, entries):
        if not is_dir:
            cache.found["/".join((*parts, *below))] = path
        elif shown:
            cache.dirs[(*parts, *below)] = path


def _whole(
    filt: _Filtered,
    state: _Walk,
    parts: tuple[str, ...],
    folder: object,
    entries: list,
) -> Iterator[tuple[tuple[str, ...], typing.Any, bool, bool]]:
    """Read what is below a folder listed whole, at `parts` below the root.

    Yield `(below, path, is_dir, shown)`, `below` the parts of `path` below
    `folder`: each folder once, before what it holds, `shown` when a walk
    would list it (`_descend`, and every folder above it); and each file,
    `shown` when every folder above it is. A folder is the path its listing
    gave, or one made from its name when only its files were listed.
    """
    f, settings = filt.filter, filt.settings
    shown: dict[tuple[str, ...], bool] = {(): True}
    listed = {}
    read = []
    for path, is_dir in entries:
        below = tuple(PurePosixPath(path.relative_to(folder).as_posix()).parts)
        read.append((below, path, is_dir))
        if is_dir:
            listed[below] = path

    def chain(
        below: tuple[str, ...],
    ) -> Iterator[tuple[tuple[str, ...], typing.Any, bool, bool]]:
        for depth in range(1, len(below) + 1):
            here = below[:depth]
            if here not in shown:
                shown[here] = shown[below[: depth - 1]] and _descend(
                    f,
                    settings,
                    (*parts, *below[: depth - 1]),
                    here[-1],
                    state,
                )
                path = listed.get(here)
                if path is None:
                    path = folder.joinpath(*here)  # type: ignore[attr-defined]
                yield here, path, True, shown[here]

    for below, path, is_dir in read:
        if is_dir:
            yield from chain(below)
        else:
            yield from chain(below[:-1])
            yield below, path, False, shown[below[:-1]]


async def _awalk_levels(
    filt: _Filtered,
    cache: _Cache,
    level: list[tuple[tuple[str, ...], AsyncBidsPath]],
    prune: bool,
    unsure: _Unsure | None,
    known: Mapping | None = None,
    pending: Mapping | None = None,
) -> None:
    """Walk folders of a selection's dataset a level at a time (async).

    Every directory of a level is listed at once, `_CONCURRENCY` at a time
    (with the recursive listings of the folders listed whole). With
    `prune`, the first walk: a folder `_descend` keeps is shown, and one
    below which nothing more can be pruned is listed whole on a store that
    is not local. Without it, the folders a walk left out are listed
    after all (see `_relisted`), until `unsure` is settled.
    """
    f, settings, state = filt.filter, filt.settings, cache.state
    found, dirs = cache.found, cache.dirs
    recursive = not filt.root.is_local()
    pending = pending or {}

    async def listing(item: tuple[tuple[str, ...], AsyncBidsPath]) -> list:
        parts, directory = item
        if known is not None and parts in known:
            return known[parts]
        try:
            return await _alist(directory, pending.get(parts))
        except OSError:
            cache.missing = cache.missing or not parts
            return []

    async def whole_of(item: tuple[tuple[str, ...], AsyncBidsPath]) -> list:
        return await _alisted_whole(item[1])

    whole: list[tuple[tuple[str, ...], AsyncBidsPath]] = []
    while level or whole:
        listings, trees = await asyncio.gather(
            _gather(listing, level),
            _gather(whole_of, whole),
        )
        for (parts, folder), tree in zip(whole, trees):
            _add_whole(filt, cache, parts, folder, tree)
        below: list[tuple[tuple[str, ...], AsyncBidsPath]] = []
        whole = []
        files: list[str] = []
        for (parts, _), children in zip(level, listings):
            for child, is_dir, is_link in children:
                here = (*parts, child.name)
                if not is_dir:
                    rel = "/".join(here)
                    found[rel] = child
                    files.append(rel)
                    if is_link:
                        cache.links.add(here)
                elif is_link:
                    if prune:
                        _add_link(f, settings, cache, parts, child)
                elif _descend(
                    f,
                    settings,
                    parts,
                    child.name,
                    state,
                    prune=prune,
                ):
                    if not prune:
                        below.append((here, child))
                        continue
                    dirs[here] = child
                    if recursive and _lists_whole(f, parts, child.name, state):
                        whole.append((here, child))
                    else:
                        below.append((here, child))
        if unsure is not None and unsure.settle(files):
            return
        level = below


def _reselected(
    filt: _Filtered,
    cache: _Cache,
    changed: Iterable[str] | None,
) -> bool:
    """Make the selection of a cache's listing again from the paths changed.

    `cache.kept` must hold the selection of the listing as it was before
    the paths in `changed` were written or removed (in `cache.found`).
    Unless a file's selection may depend on other files of the listing (a
    sidecar filter reads the sidecars it inherits from, and the association
    looks at the files around it), each path is judged on its own, as
    `_Selection` judges it: then only the changed paths are judged again,
    and the cost of a write does not grow with the dataset. Returns whether
    it did: otherwise the selection must be made again from the whole
    listing (see `_settle`), and the cache is left as it was.
    """
    f, settings, state = filt.filter, filt.settings, cache.state
    if changed is None or settings.associated or f._reads_sidecars:
        return False
    subjects = state.subjects
    if subjects is None:
        if f._reads_participants:
            return False
        subjects = [None] * len(f._leaves)
    kept, found = set(cache.kept), cache.found
    for rel in changed:
        kept.discard(rel)
        if rel not in found or not _considered(
            rel,
            settings.folders,
            state.ignore,
        ):
            continue
        verdict = _judged(f._leaves, f._node, rel, subjects)[2]
        if verdict is None:  # not decided by the name: see `_Selection`
            return False
        if verdict:
            kept.add(rel)
    cache.kept = kept
    _index(cache)
    return True


def _settle(
    filt: _Filtered,
    cache: _Cache,
    pending: Mapping | None = None,
    changed: Iterable[str] | None = None,
) -> _Cache:
    """Make the selection of a cache's listing; return the cache.

    The sidecars the selection reads that are not in `cache.contents` are
    read (as a block open here holds them). With `associated`, a subject or
    session folder the walk left out is listed after all when the
    association depends on it (see `_relisted`), a directory at a time,
    with the files of the blocks in `pending` (see `_Walk.pending`), until
    the files that depend on it are settled. When `cache.kept` holds the
    selection of the listing but for the paths in `changed`, only those may
    be judged again (see `_reselected`).
    """
    if _reselected(filt, cache, changed):
        return cache
    f, settings, root, state = filt.filter, filt.settings, filt.root, cache.state
    found, contents = cache.found, cache.contents
    pending = pending or {}
    while True:
        selection = _Selection(
            f,
            found,
            settings.folders,
            state.ignore,
            state.subjects,
            settings.associated,
        )
        for rel in sorted(selection.reads - contents.keys()):
            contents[rel] = _read_json(found[rel])
        kept = selection.finish(contents)
        folders_left = _relisted(selection, state)
        if not folders_left:
            break
        unsure = _Unsure(selection)
        for folder in folders_left:
            # Top-down, a directory at a time, until the files are settled.
            stack = [(tuple(folder.split("/")), root / folder)]
            while stack:
                parts, directory = stack.pop()
                try:
                    children = _list(directory, pending.get(parts))
                except OSError:
                    children = []
                names, below = [], []
                for child, is_dir, is_link in children:
                    if not is_dir:
                        names.append(child.name)
                        found["/".join((*parts, child.name))] = child
                        if is_link:
                            cache.links.add((*parts, child.name))
                    elif not is_link and _descend(
                        f, settings, parts, child.name, state, prune=False
                    ):
                        below.append(((*parts, child.name), child))
                stack.extend(reversed(below))
                if unsure.settle("/".join((*parts, name)) for name in names):
                    break
            if not unsure.left:
                # Settled: the folders not listed through may be asked again.
                state.relisted.difference_update(folders_left)
                break
    cache.kept = set(kept)
    _index(cache)
    return cache


async def _asettle(
    filt: _Filtered,
    cache: _Cache,
    pending: Mapping | None = None,
    changed: Iterable[str] | None = None,
) -> _Cache:
    """Make the selection of a cache's listing, as a coroutine (see `_settle`).

    The folders left out are listed a level at a time, every folder of a
    level at once.
    """
    if _reselected(filt, cache, changed):
        return cache
    f, settings, root, state = filt.filter, filt.settings, filt.root, cache.state
    found, contents = cache.found, cache.contents
    while True:
        selection = _Selection(
            f,
            found,
            settings.folders,
            state.ignore,
            state.subjects,
            settings.associated,
        )
        reads = sorted(selection.reads - contents.keys())
        contents.update(
            zip(reads, await _gather(_aread_json, [found[r] for r in reads]))
        )
        kept = selection.finish(contents)
        folders_left = _relisted(selection, state)
        if not folders_left:
            break
        unsure = _Unsure(selection)
        await _awalk_levels(
            filt,
            cache,
            [(tuple(folder.split("/")), root / folder) for folder in folders_left],
            False,
            unsure,
            pending=pending,
        )
        if not unsure.left:
            # Settled: the folders not listed through may be asked again.
            state.relisted.difference_update(folders_left)
    cache.kept = set(kept)
    _index(cache)
    return cache


def _index(cache: _Cache) -> None:
    """Index the folders and kept files of a cache by folder (`cache.tree`)."""
    dirs = cache.dirs
    for rel in cache.kept:
        parts = tuple(rel.split("/"))[:-1]
        for depth in range(1, len(parts) + 1):
            dirs.setdefault(parts[:depth], None)
    tree: dict[tuple[str, ...], tuple[list[str], list[str]]] = {}
    for parts in dirs:
        if parts:
            tree.setdefault(parts[:-1], ([], []))[0].append(parts[-1])
    for rel in cache.kept:
        folder, _, name = rel.rpartition("/")
        parts = tuple(folder.split("/")) if folder else ()
        tree.setdefault(parts, ([], []))[1].append(name)
    for dirnames, filenames in tree.values():
        dirnames.sort()
        filenames.sort()
    cache.tree = tree
    cache.stale = False


def _overlay(filt: _Filtered, cache: _Cache, state: _Walk) -> _Cache:
    """Return a cache's selection with the files of the blocks open here.

    The files a block holds (`state.pending`) are added to the listing,
    their contents read as the block holds them, and the selection made
    again on a copy (see `_settle`): what a block holds is never kept in
    the cache.
    """
    changed = _pending_files(cache, state)
    return _settle(
        filt,
        _with_pending(filt, cache, state),
        state.pending,
        changed,
    )


async def _aoverlay(filt: _Filtered, cache: _Cache, state: _Walk) -> _Cache:
    """Return a cache's selection with the files of the blocks open here (async)."""
    changed = _pending_files(cache, state)
    return await _asettle(
        filt,
        _with_pending(filt, cache, state),
        state.pending,
        changed,
    )


def _pending_files(cache: _Cache, state: _Walk) -> list[str] | None:
    """Return the files the blocks open here add to a cache's listing.

    By their paths relative to the root; `None` when the blocks read
    another `participants.tsv` than the cache did, which may change the
    verdict of any file (see `_reselected`).
    """
    if state.subjects != cache.state.subjects:
        return None
    return [
        "/".join((*parts, name))
        for parts, names in state.pending.items()
        for name, is_dir in names.items()
        if not is_dir
    ]


def _with_pending(filt: _Filtered, cache: _Cache, state: _Walk) -> _Cache:
    """Return a copy of a cache, with the files the blocks open here hold."""
    new = cache.copy()
    new.state.subjects = state.subjects
    root = filt.root
    for parts, names in state.pending.items():
        for name, is_dir in names.items():
            here = (*parts, name)
            if is_dir:
                if here not in new.dirs and filt.visible(here, state):
                    new.dirs[here] = None
                continue
            rel = "/".join(here)
            if rel not in new.found:
                new.found[rel] = root.joinpath(*here)
            new.contents.pop(rel, None)
    if state.pending:
        new.missing = False
    return new


def _would_keep(
    filt: _Filtered,
    view: _Cache,
    rel: str,
    state: _Walk,
) -> bool:
    """Whether the selection of `view` would keep the file at `rel`, were it there.

    The selection is made again with the file in the listing (a new JSON
    file with no content), the sidecars it reads that the view has not
    read being read.
    """
    found, contents = _with_file(filt, view, rel)
    selection = _Selection(
        filt.filter,
        found,
        filt.settings.folders,
        state.ignore,
        state.subjects,
        filt.settings.associated,
    )
    for read in sorted(selection.reads - contents.keys()):
        contents[read] = _read_json(found[read])
    return rel in selection.finish(contents)


async def _awould_keep(
    filt: _Filtered,
    view: _Cache,
    rel: str,
    state: _Walk,
) -> bool:
    """Whether the selection of `view` would keep a file (see `_would_keep`)."""
    found, contents = _with_file(filt, view, rel)
    selection = _Selection(
        filt.filter,
        found,
        filt.settings.folders,
        state.ignore,
        state.subjects,
        filt.settings.associated,
    )
    reads = sorted(selection.reads - contents.keys())
    contents.update(zip(reads, await _gather(_aread_json, [found[r] for r in reads])))
    return rel in selection.finish(contents)


def _with_file(
    filt: _Filtered,
    view: _Cache,
    rel: str,
) -> tuple[dict, dict]:
    """Return a view's listing and contents, with the file at `rel`."""
    found, contents = dict(view.found), dict(view.contents)
    if rel not in found:
        found[rel] = filt.root.joinpath(*rel.split("/"))
        if rel.endswith(".json"):
            contents[rel] = {}
    return found, contents


def _from_view(
    filt: _Filtered,
    directory: object,
    at: tuple[str, ...],
    view: _Cache,
) -> list[tuple]:
    """List a folder of a selection from its cache, sorted: no request is made.

    A folder the cache does not show is empty, or raises
    `FileNotFoundError` in virtual mode (or the root, when it could not be
    listed); a file raises `NotADirectoryError`, as listing it does.
    Outside virtual mode, a folder the cache does not know of is asked
    whether it is there.
    """
    names = view.tree.get(at)
    if names is None:
        if "/".join(at) in view.found:
            raise _not_a_directory(directory)
        if (not at and view.missing) or (filt.virtual and at not in view.dirs):
            raise _not_found(directory)
        if at not in view.dirs and not directory.is_dir():  # type: ignore[attr-defined]
            if directory.exists():  # type: ignore[attr-defined]
                raise _not_a_directory(directory)
            raise _not_found(directory)
        return []
    dirnames, filenames = names
    children = []
    for name in dirnames:
        here = (*at, name)
        path = view.dirs.get(here)
        if path is None:
            path = view.dirs[here] = directory / name  # type: ignore[operator]
        children.append((path, True, here in view.links))
    for name in filenames:
        here = (*at, name)
        children.append((view.found["/".join(here)], False, here in view.links))
    return sorted(children, key=lambda child: child[0].name)


def _relisted(selection: _Selection, state: _Walk) -> list[str]:
    """Return the folders a walk left out that it must list after all.

    The subject and session folders it pruned (see `_descend`) below the
    directory of a file that the association added for want of a recording
    with its `acq` label (`selection.unsure`): a recording of such a folder
    may have that label, and then the file does not come along. They are
    returned in the order they were pruned, and recorded in
    `state.relisted`, so that a folder listed through is not asked again.

    This ends: each round of a walk lists every folder returned, or stops
    when each unsure file has a recording with its label. Then that file
    needs its label for good, since a listing only grows. A file whose label
    no recording has makes the walk list every folder it pruned below it,
    to tell: the cost of counting the recordings of the listing alone.
    """
    if not selection.unsure:
        return []
    above = {path.rpartition("/")[0] for path in selection.unsure}
    folders = [
        folder
        for folder in state.pruned
        if folder not in state.relisted
        and any(directory in above for directory in _ancestors(folder))
    ]
    state.relisted.update(folders)
    return folders


def _ancestors(path: str) -> Iterator[str]:
    """Yield the folders above a relative path, nearest first, `""` last."""
    while path:
        path = path.rpartition("/")[0]
        yield path


class _Unsure:
    """The files of `selection.unsure` that no recording listed settles yet.

    `settle(paths)` takes the files of one more directory a walk lists
    (below every directory listed before), and returns whether none is
    left: a recording with the `acq` label of an unsure file, which that
    file applies to but for the label, settles it (see `acq_required`).
    `left` holds the unsure files by directory, so that a recording is
    compared with those of the folders above it alone.
    """

    def __init__(self, selection: _Selection) -> None:
        self.scopes = selection.scopes
        self.folders = selection.folders
        self.ignore = selection.ignore
        self.left: dict[str, list[ParsedPath]] = {}
        for path in selection.unsure:
            m = selection.names[path].parsed
            self.left.setdefault(_folder(m), []).append(m)

    def settle(self, paths: Iterable[str]) -> bool:
        paths = list(paths)
        for path in paths:
            self.scopes.note(path)
        for path in paths:
            if not self.left:
                break
            if not _considered(path, self.folders, self.ignore):
                continue
            if path_kind(path.split("/")) != "data":
                continue
            d = parse_path(path)
            for directory in _ancestors(path):
                unsure = self.left.get(directory)
                if not unsure:
                    continue
                unsure = [m for m in unsure if not _settles(m, d, self.scopes)]
                if unsure:
                    self.left[directory] = unsure
                else:
                    del self.left[directory]
        return not self.left


def _read_root(
    f: BidsFilter,
    settings: _Settings,
    root: BidsPath,
    children: list[tuple],
    state: _Walk,
) -> None:
    """Read `.bidsignore` and `participants.tsv` from the root listing."""
    names = {child.name for child, is_dir, _ in children if not is_dir}
    if settings.bidsignore and _BIDSIGNORE in names:
        state.ignore = _BidsIgnore.parse(
            (root / _BIDSIGNORE).read_text(encoding="utf-8")
        )
    if f._reads_participants:
        state.subjects = f._subject_sets(f._participants(root, _PARTICIPANTS in names))


async def _aread_root(
    f: BidsFilter,
    settings: _Settings,
    root: AsyncBidsPath,
    children: list[tuple],
    state: _Walk,
) -> None:
    """Read `.bidsignore` and `participants.tsv` from the root listing."""
    names = {child.name for child, is_dir, _ in children if not is_dir}
    read_ignore = settings.bidsignore and _BIDSIGNORE in names
    read_rows = f._reads_participants and _PARTICIPANTS in names
    text, rows = await asyncio.gather(
        (root / _BIDSIGNORE).read_text(encoding="utf-8") if read_ignore else _nothing(),
        (root / _PARTICIPANTS).as_list() if read_rows else _nothing(),
    )
    if read_ignore:
        state.ignore = _BidsIgnore.parse(text)
    if f._reads_participants:
        if not read_rows:
            raise _no_participants(root)
        state.subjects = f._subject_sets(rows)


def _descend(
    f: BidsFilter,
    settings: _Settings,
    parts: tuple[str, ...],
    name: str,
    state: _Walk,
    prune: bool = True,
    record: bool = True,
) -> bool:
    """Whether a walk lists directory `name` of the directory `parts`.

    The one place a walk decides what it prunes. `parts` is the relative
    path of the directory being listed (`()` at the root). A folder
    `select` would consider no file of is left out: a hidden folder, an
    optional top-level folder not in `settings.folders` (see `_ignored`),
    and a folder `.bidsignore` names (but in `phenotype/`, whose files are
    dataset-level files). So is a folder below which the filter cannot
    match (`could_match`), at every level: subject, session, datatype,
    directory recording, and the folders of the optional and unknown
    top-level folders, unless `prune` is false. BIDS names every file under
    `sub-<label>/` with that label, and with no session in a subject
    without sessions, so a name that contradicts its folders is not valid
    BIDS, and may be missed. The decision does not depend on
    `associated`. Those folders are recorded in `state.pruned`. Nothing the
    selection adds by association is in them, since a file brings files of
    its own folders and above; but whether an `acq`-tagged file comes along
    may depend on their recordings (see `_relisted`); but not with
    `record` false (a symbolic link, which is never walked into).
    """
    if parts and data_directory((*parts, name)) is not None:
        return True  # inside a data directory, every file is kept with it
    if name.startswith("."):
        return False
    if not parts and name in OPTIONAL_FOLDERS and name not in settings.folders:
        return False
    rel = "/".join((*parts, name))
    if prune and not f._could_match(rel, state.subjects):
        if record:
            state.pruned.append(rel)
        return False
    ignore = state.ignore
    return (
        ignore is None
        or (parts[:1] or (name,))[0] == "phenotype"
        or (not ignore.ignores(rel, True))
    )


def _lists_whole(
    f: BidsFilter,
    parts: tuple[str, ...],
    name: str,
    state: _Walk,
) -> bool:
    """Whether a walk lists folder `name` of `parts` in one recursive call.

    When `_descend` lists it, and nothing below it can be pruned any more
    (see `_prunes_below`), and no block open here holds a file below it
    (those are merged one directory at a time). The store must also offer
    a recursive listing (see `_listed_whole`).
    """
    here = (*parts, name)
    if any(held[: len(here)] == here for held in state.pending):
        return False
    return not _prunes_below(f, "/".join(here), state.subjects)


def _prunes_below(
    f: BidsFilter,
    prefix: str,
    subjects: list[set[str] | None] | None,
) -> bool:
    """Whether a walk may prune a folder below `prefix` (see `_descend`).

    Only the folders whose listing costs a request count: a subject, a
    session or a datatype folder, and the top-level folders of a
    (derivative) dataset. `False` when `could_match` may say `False` of
    none of them: below the deepest of those levels a filter can still
    rule out, a recursive listing costs one request where the levels
    below would cost one each. A directory recording, which a condition on
    its name could rule out, comes with the recursive listing.
    """
    told = _told_below(prefix)
    if not told:
        return False
    below = _below(prefix)
    outcomes = [
        leaf._outcomes_below(below, None if subjects is None else subjects[i], told)
        for i, leaf in enumerate(f._leaves)
    ]
    return False in _possible(f._node, outcomes)


def _told_below(prefix: str) -> frozenset[str]:
    """Return what a folder below `prefix` costing a request may tell.

    Above the subjects of a dataset (its root, `derivatives` or a
    `derivatives/<pipeline>` folder): the subject, the session, the
    datatype, and the kind of its top-level folders. Below a subject
    folder, the session and the datatype; below a session folder, the
    datatype. Nothing elsewhere.
    """
    parts = tuple(p for p in prefix.split("/") if p)
    rel = parts[_root_depth(parts, folder=True) :]
    if rel in ((), ("derivatives",)):
        return frozenset({"sub", "ses", "datatype", "kind"})
    if _is_entity_directory(rel[0], "sub"):
        if len(rel) == 1:
            return frozenset({"ses", "datatype"})
        if len(rel) == 2 and _is_entity_directory(rel[1], "ses"):
            return frozenset({"datatype"})
    return frozenset()


def _possible(node: object, outcomes: list[frozenset]) -> set:
    """Return the answers `_evaluate` may give, from those of each filter.

    `outcomes[i]` is the set of answers `_leaves[i]` may give. Filters are
    taken as independent, so the result may hold more than can happen.
    """
    if isinstance(node, int):
        return set(outcomes[node])
    op, children = node  # type: ignore[misc]
    if op == "not":
        return {None if v is None else not v for v in _possible(children[0], outcomes)}
    results: set = set()
    for child in children:
        found = _possible(child, outcomes)
        results = (
            found
            if not results
            else {_evaluate((op, (0, 1)), [a, b]) for a in results for b in found}
        )
    return results


def _listed_whole(folder: BidsPath) -> list[tuple[BidsPath, bool]]:
    """Return what is below `folder`, in one recursive listing: `(path, is_dir)`.

    bagof-paths' `rglob` makes it one request where the store has one (one
    fsspec `find` on an object store, one walk on cloudpathlib), and lists
    one directory at a time elsewhere. A symbolic link to a directory is
    not followed, as in a walk. Each path holds what the listing said of
    it, so telling the files from the folders asks the store nothing.
    """
    return [(p, p.pathinfo.is_dir()) for p in folder.rglob("*")]


async def _alisted_whole(
    folder: AsyncBidsPath,
) -> list[tuple[AsyncBidsPath, bool]]:
    """Return what is below `folder`, in one recursive listing: `(path, is_dir)`.

    The coroutine counterpart of `_listed_whole`: one `_find` on a natively
    async fsspec store, the synchronous view's listing in a worker thread
    on another.
    """
    return [(p, await p.pathinfo.is_dir()) async for p in folder.rglob("*")]


class _Walk:
    """What a walk learns from the root listing, for the levels below it."""

    def __init__(self) -> None:
        self.started = False
        self.ignore: _BidsIgnore | None = None
        # per filter of the expression, the subjects `participants.tsv` keeps
        self.subjects: list[set[str] | None] | None = None
        self.pruned: list[str] = []  # the folders left out by label
        self.relisted: set[str] = set()  # ... and listed after all
        # The files the blocks open in this context hold below the root,
        # by directory (see `transaction.pending_tree`): listed with the
        # store's own files.
        self.pending: dict[tuple[str, ...], dict[str, bool]] = {}
        # The participants filters found no `participants.tsv` to read.
        self.unread = False


# -- filtered paths: the engine of their listings ---------------------------------
#
# A filtered path (see `_filtered`) hands its `_Filtered` (`filt`: the
# filter, its `settings`, the dataset `root`, the `facts` read there) and a
# bare path (one without a filter) to these. They never list a filtered
# path: bagof-paths would call its filtered `iterdir` again.


def _read_facts(
    f: BidsFilter,
    settings: _Settings,
    root: BidsPath,
    state: _Walk,
) -> None:
    """Read `.bidsignore` and `participants.tsv` under `root`, without a listing.

    The twin of `_read_root` when the root was not listed: each file is
    read if it is there.
    """
    if settings.bidsignore:
        try:
            text = (root / _BIDSIGNORE).read_text(encoding="utf-8")
        except (FileNotFoundError, NotADirectoryError):
            text = None
        if text is not None:
            state.ignore = _BidsIgnore.parse(text)
    if f._reads_participants:
        state.subjects = f._subject_sets(f._participants(root, None))


async def _aread_facts(
    f: BidsFilter,
    settings: _Settings,
    root: AsyncBidsPath,
    state: _Walk,
) -> None:
    """Read `.bidsignore` and `participants.tsv` under `root`, as a coroutine."""
    if settings.bidsignore:
        try:
            text = await (root / _BIDSIGNORE).read_text(encoding="utf-8")
        except (FileNotFoundError, NotADirectoryError):
            text = None
        if text is not None:
            state.ignore = _BidsIgnore.parse(text)
    if f._reads_participants:
        try:
            rows = await (root / _PARTICIPANTS).as_list()
        except FileNotFoundError:
            raise _no_participants(root) from None
        state.subjects = f._subject_sets(rows)


def _kept_children(
    filt: _Filtered,
    parts: tuple[str, ...],
    children: list[tuple],
    state: _Walk,
) -> list[tuple]:
    """Keep the children of the directory `parts` that a filtered listing shows.

    `parts` is relative to the dataset root, and `children` the
    directory's listing (see `_list`). A folder is kept when a walk lists
    it (`_descend`: the cheap rule of `could_match`), a file when its name
    is kept (`_verdict`).
    """
    f, settings = filt.filter, filt.settings
    kept = []
    for child, is_dir, is_link in children:
        if is_dir:
            if _descend(f, settings, parts, child.name, state):
                kept.append((child, is_dir, is_link))
        elif _verdict(f, settings, "/".join((*parts, child.name)), state) is True:
            kept.append((child, is_dir, is_link))
    return kept


def _not_found(path: object) -> FileNotFoundError:
    return FileNotFoundError(2, "No such file or directory", str(path))


def _not_a_directory(path: object) -> NotADirectoryError:
    return NotADirectoryError(20, "Not a directory", str(path))


def _children(
    filt: _Filtered,
    directory: BidsPath,
    where: str,
    at: object,
    state: _Walk,
    known: Mapping | None = None,
    view: _Cache | None = None,
) -> list[tuple]:
    """List one directory of a filtered path: `(child, is_dir, is_symlink)`.

    `directory` is bare. `where` and `at` say where it is (see
    `_Filtered.locator`): `"in"` the dataset root's tree, at the parts
    `at`, where the filter applies, and the files a block open here holds
    are listed too; `"above"` the root, on the way to it (`at` the next
    name), where a virtual path shows that name alone; `"out"` of it, where
    a virtual path has nothing. A listing given in `known`, by parts, is
    used instead of listing again. With the `view` of a selection (see
    `_Cache`), the root's tree is listed from it.
    """
    if where == "in" and view is not None:
        return _from_view(filt, directory, at, view)  # type: ignore[arg-type]
    if where == "in":
        pending = state.pending.get(at)  # type: ignore[call-overload]
        if known is not None and at in known:
            children = _with_held(directory, known[at], pending)
        else:
            children = _list(directory, pending)
            if not children and directory.is_file():
                # a driver that lists a file as empty
                raise _not_a_directory(directory)
        return _kept_children(filt, at, children, state)  # type: ignore[arg-type]
    if filt.virtual:
        if where == "above":
            return [(directory / at, True, False)]
        raise _not_found(directory)
    return _list(directory)


async def _achildren(
    filt: _Filtered,
    directory: AsyncBidsPath,
    where: str,
    at: object,
    state: _Walk,
    known: Mapping | None = None,
    view: _Cache | None = None,
) -> list[tuple]:
    """List one directory of a filtered path, as a coroutine (see `_children`)."""
    if where == "in" and view is not None:
        return _from_view(filt, directory, at, view)  # type: ignore[arg-type]
    if where == "in":
        pending = state.pending.get(at)  # type: ignore[call-overload]
        if known is not None and at in known:
            children = _with_held(directory, known[at], pending)
        else:
            children = await _alist(directory, pending)
            if not children and await directory.is_file():
                # a driver that lists a file as empty
                raise _not_a_directory(directory)
        return _kept_children(filt, at, children, state)  # type: ignore[arg-type]
    if filt.virtual:
        if where == "above":
            return [(directory / at, True, False)]
        raise _not_found(directory)
    return await _alist(directory)


def _below_whole(
    filt: _Filtered,
    rel: tuple[str, ...],
    parts: tuple[str, ...],
    folder: object,
    entries: list,
    state: _Walk,
) -> Iterator[tuple[tuple[str, ...], object, bool, bool]]:
    """Yield what a filtered listing shows of a folder listed whole.

    `folder` is at `rel` below the top of the listing and at `parts` below
    the dataset root, and `entries` what is below it (see
    `_listed_whole`). A folder is shown once, before what it holds, if a
    walk would list it (`_descend`), and a file below one it would not is
    not shown.
    """
    f, settings = filt.filter, filt.settings
    for below, path, is_dir, shown in _whole(filt, state, parts, folder, entries):
        if not shown:
            continue
        if is_dir or _verdict(f, settings, "/".join((*parts, *below)), state) is True:
            yield (*rel, *below), path, is_dir, False


def _stream(
    filt: _Filtered,
    top: BidsPath,
    *,
    known: Mapping | None = None,
    descend: Callable[[tuple[str, ...]], bool | None] | None = None,
) -> Iterator[tuple[tuple[str, ...], BidsPath, bool, bool]]:
    """Walk a filtered path top-down: `(rel, path, is_dir, is_link)`.

    `top` is bare, `rel` is the path's parts below it, and `is_link` says
    that the listing gave a symbolic link (where it can tell). The folders a
    walk lists (`_descend`) are shown, and the files whose names are kept
    (`_verdict`), a level at a time, in listing order, a folder before
    what it holds, and `top` itself first (`rel == ()`), once it is
    listed; nothing below a folder of the root's tree that a walk does not
    list. A folder is walked into when `descend(rel)` (by default, always)
    is not `False`; `None` says that anything below it may be asked for,
    and then a folder below which the filter can prune nothing more
    (`_lists_whole`) is listed in one recursive listing (`_listed_whole`)
    on a store that is not local. When the filter needs a selection
    (`filt.cached`), the root's tree is listed from its cache instead,
    sorted, with no request. A directory that cannot be listed is
    skipped, as `glob` skips it. `known` holds listings made already, by
    parts below the dataset root.
    """
    locate = filt.locator(top)
    state = filt.state()
    view = filt.view(state, known) if filt.cached else None
    where, at = locate(())
    if where == "in" and not filt.visible(at, state):  # type: ignore[arg-type]
        return
    walker = _Streamer(filt, top, state, view, descend)
    level: list[tuple[tuple[str, ...], BidsPath]] = [((), top)]
    while level:
        for rel, directory in level:
            where, at = locate(rel)
            try:
                children = _children(filt, directory, where, at, state, known, view)
            except OSError:
                continue
            for item in walker.shown(rel, where, at, children):
                yield item
            for here, parts, folder in walker.whole:
                yield from _below_whole(
                    filt,
                    here,
                    parts,
                    folder,
                    _listed_whole(folder),
                    state,
                )
            walker.whole = []
        level, walker.below = walker.below, []


async def _astream(
    filt: _Filtered,
    top: AsyncBidsPath,
    *,
    known: Mapping | None = None,
    descend: Callable[[tuple[str, ...]], bool | None] | None = None,
) -> typing.AsyncIterator[tuple[tuple[str, ...], AsyncBidsPath, bool, bool]]:
    """Walk a filtered path top-down, as a coroutine (see `_stream`).

    Every directory of a level is listed at once, `_CONCURRENCY` at a
    time, with the recursive listings of the folders listed whole.
    """
    locate = filt.locator(top)
    state = await filt.astate()
    view = await filt.aview(state, known) if filt.cached else None
    where, at = locate(())
    if where == "in" and not filt.visible(at, state):  # type: ignore[arg-type]
        return
    walker = _Streamer(filt, top, state, view, descend)

    async def listing(item: tuple[tuple[str, ...], AsyncBidsPath]) -> object:
        where, at = locate(item[0])
        try:
            return await _achildren(filt, item[1], where, at, state, known, view)
        except OSError:
            return None

    async def whole_of(item: tuple) -> list:
        return await _alisted_whole(item[2])

    level: list[tuple[tuple[str, ...], AsyncBidsPath]] = [((), top)]
    whole: list[tuple] = []
    while level or whole:
        listings, trees = await asyncio.gather(
            _gather(listing, level),
            _gather(whole_of, whole),
        )
        for (here, parts, folder), entries in zip(whole, trees):
            for item in _below_whole(filt, here, parts, folder, entries, state):
                yield item
        for (rel, _), children in zip(level, listings):
            if children is None:
                continue
            where, at = locate(rel)
            for item in walker.shown(rel, where, at, children):  # type: ignore[arg-type]
                yield item
        level, walker.below = walker.below, []
        whole, walker.whole = walker.whole, []


class _Streamer:
    """What `_stream` shows of one listing, and where it goes next.

    `shown` yields what a listing of the folder at `rel` shows, and puts
    the folders to walk into in `below`, and those to list whole in
    `whole` (`(rel, parts below the root, bare folder)`). The caller gives
    what is yielded the filter, so the folders are walked on copies.
    """

    def __init__(
        self,
        filt: _Filtered,
        top: object,
        state: _Walk,
        view: _Cache | None,
        descend: Callable[[tuple[str, ...]], bool | None] | None,
    ) -> None:
        self.filt, self.top, self.state = filt, top, state
        self.view, self.descend = view, descend
        self.recursive = not top.is_local()  # type: ignore[attr-defined]
        self.below: list[tuple[tuple[str, ...], typing.Any]] = []
        self.whole: list[tuple] = []

    def shown(
        self,
        rel: tuple[str, ...],
        where: str,
        at: tuple[str, ...],
        children: list[tuple],
    ) -> Iterator[tuple[tuple[str, ...], typing.Any, bool, bool]]:
        if not rel:
            yield rel, self.top, True, False
        for child, is_dir, is_link in children:
            here = (*rel, child.name)
            folder = copy.copy(child) if is_dir and not is_link else None
            yield here, child, is_dir, is_link
            if folder is None:
                continue
            go = None if self.descend is None else self.descend(here)
            if go is False:
                continue
            if (
                go is None
                and where == "in"
                and self.view is None
                and (
                    self.recursive
                    and _lists_whole(self.filt.filter, at, child.name, self.state)
                )
            ):
                self.whole.append((here, (*at, child.name), folder))
            else:
                self.below.append((here, folder))


class _GlobPattern:
    """A `glob` pattern, matched against the parts of paths below its top.

    The matches of `pathlib.Path.glob` (Python 3.14's, as bagof-paths
    gives them on every version): each segment is matched with `fnmatch`
    (`*` matches a hidden name too), `**` stands for zero or more folders
    (at the end, for files and folders), and a trailing `/` matches
    folders only. The pattern is read as a small automaton over the
    segments, so a folder is walked into only if a path below it may
    match (`descend`).
    """

    def __init__(self, pattern: object, case_sensitive: bool) -> None:
        text = _pattern_text(pattern)
        if text.startswith("/"):
            raise NotImplementedError("Non-relative patterns are unsupported")
        segments = [part for part in text.split("/") if part and part != "."]
        if not segments:
            raise ValueError(f"Unacceptable pattern: {text!r}")
        if ".." in segments:
            raise NotImplementedError(
                f"cannot glob {text!r} on a filtered path: '..' would leave "
                "the folder it lists; glob from that folder instead"
            )
        self.dir_only = text.endswith("/")
        self.segments = segments
        flags = 0 if case_sensitive else re.IGNORECASE
        self.matchers = [
            None
            if segment == "**"
            else re.compile(fnmatch.translate(segment), flags).match
            for segment in segments
        ]
        self.states: dict[tuple[str, ...], frozenset[int]] = {(): self._closure({0})}

    def _closure(self, states: Iterable[int]) -> frozenset[int]:
        """Add the states a `**` reaches by standing for no folder."""
        found = set(states)
        stack = list(found)
        while stack:
            j = stack.pop()
            if j < len(self.segments) and self.matchers[j] is None:
                if j + 1 not in found:
                    found.add(j + 1)
                    stack.append(j + 1)
        return frozenset(found)

    def _at(self, parts: tuple[str, ...]) -> frozenset[int]:
        """Return the segments that may come next after `parts`."""
        states = self.states.get(parts)
        if states is None:
            before = self._at(parts[:-1])
            name = parts[-1]
            following = set()
            for j in before:
                if j == len(self.segments):
                    continue
                match = self.matchers[j]
                if match is None:
                    following.add(j)
                elif match(name):
                    following.add(j + 1)
            states = self.states[parts] = self._closure(following)
        return states

    def match(self, parts: tuple[str, ...], is_dir: bool) -> bool:
        """Whether the path at `parts` below the top matches."""
        if self.dir_only and not is_dir:
            return False
        return len(self.segments) in self._at(parts)

    def descend(self, parts: tuple[str, ...]) -> bool | None:
        """Whether a path below the folder at `parts` may match.

        `None` when any path below it may (a `**` is still to come).
        """
        states = [j for j in self._at(parts) if j < len(self.segments)]
        if any(None in self.matchers[j:] for j in states):
            return None
        return bool(states)


def _pattern_text(pattern: object) -> str:
    """Return a `glob` pattern as a string, from a `str` or an `os.PathLike`."""
    if isinstance(pattern, str):
        return pattern
    if isinstance(pattern, os.PathLike):
        text = os.fspath(pattern)
        if isinstance(text, str):
            return text
    raise TypeError(
        "a glob pattern must be a str or an os.PathLike returning str, not "
        f"{type(pattern).__name__}"
    )


# -- association: `associated=` ------------------------------------------------------


def _groups() -> dict[str, frozenset[str]]:
    """Return, for a recording's suffix, the suffixes of the images of its group.

    The images acquired with a recording and named after it (see
    `PAIRED_IMAGES`): `bold` (and `cbv`, `phase`, `dwi`) brings its `sbref`,
    `asl` its `m0scan`, `svs` and `mrsi` their `mrsref`; and a
    phase-difference fieldmap its magnitude images.
    """
    groups: dict[str, set[str]] = {"phasediff": {"magnitude1", "magnitude2"}}
    for image, suffixes in PAIRED_IMAGES.items():
        for suffix in suffixes:
            groups.setdefault(suffix, set()).add(image)
    return {suffix: frozenset(images) for suffix, images in groups.items()}


_GROUPS = _groups()


def _in(directory: str, name: str) -> str:
    """Return the relative path of file `name` of `directory` (`""`: the root)."""
    return f"{directory}/{name}" if directory else name


def _subject_folders(path: str, root: str) -> tuple[str | None, str | None]:
    """Return the subject and session folders a file is in, or `None`.

    The `sub-<label>/` folder at the top of the file's dataset (`root`, its
    nearest dataset root), and the `ses-<label>/` folder directly in it, as
    relative paths: those that hold its `sessions.tsv` and `scans.tsv`. A
    file of a dataset rooted below its subject folder has none.
    """
    below = path[len(root) + 1 :] if root else path
    folders = below.split("/")[:-1]
    if not folders or not _is_entity_directory(folders[0], "sub"):
        return None, None
    subject = _in(root, folders[0])
    if len(folders) > 1 and _is_entity_directory(folders[1], "ses"):
        return subject, f"{subject}/{folders[1]}"
    return subject, None


def _sessions_table(subject: str) -> str:
    """Return the `sessions.tsv` of a subject folder."""
    return f"{subject}/{subject.rpartition('/')[2]}_sessions.tsv"


def _scans_table(subject: str, session: str | None) -> str:
    """Return the `scans.tsv` of a session folder, or of a subject without."""
    label = subject.rpartition("/")[2]
    if session is None:
        return f"{subject}/{label}_scans.tsv"
    return f"{session}/{label}_{session.rpartition('/')[2]}_scans.tsv"


# The entities that may be on a file that applies to another without being
# on that one: the `space` and `recording` of a companion, and an `acq` that
# is not compared (see `applies_to`). They are left out of `_key`.
_LOOSE_ENTITIES = frozenset({"space", "recording", "acq"})

# The most files that may be added a directory holds for `_Association` to
# compare them all with a file, without indexing them.
_FEW = 32


def _key(entities: Mapping[str, str]) -> frozenset:
    """Return the entities a file applying to another must share with it.

    As `(key, label)` pairs, an index entity's label as a number (see
    `same_label`), but those of `_LOOSE_ENTITIES`. A file `m` applies to a
    file `d` (`applies_to`) only if `_key(m)` is a subset of `_key(d)`.
    """
    return frozenset(
        (k, index_value(v) if k in INDEX_ENTITIES else v)
        for k, v in entities.items()
        if k not in _LOOSE_ENTITIES
    )


class _Names:
    """The names a selection considers, by relative path, read when asked for.

    A mapping of the paths given with `add` to their `_Name`; one given
    without its name is read (`_name`) the first time it is asked for, so a
    large listing keeps the names association needs alone.
    """

    def __init__(self) -> None:
        self._names: dict[str, _Name | None] = {}

    def add(self, path: str, name: _Name | None = None) -> None:
        self._names[path] = name

    def __getitem__(self, path: str) -> _Name:
        name = self._names[path]
        if name is None:
            name = self._names[path] = _name(path)
        return name

    def get(self, path: str) -> _Name | None:
        return self[path] if path in self._names else None

    def __iter__(self) -> Iterator[str]:
        return iter(self._names)

    def __len__(self) -> int:
        return len(self._names)

    def __contains__(self, path: object) -> bool:
        return path in self._names


class _Association:
    """The files associated with the matched ones (`associated=`).

    `names` holds the files of the listing that a selection considers (see
    `_considered`), by relative path, and `scopes` its dataset roots;
    `kinds` are the kinds of file to add. `run(matched)` returns the
    matched paths with the files they bring, and the files those bring, until
    nothing more is added:

    - a file of any kind but `sidecar` brings its JSON sidecars: the JSON
      sidecars and JSON companions (`coordsystem.json`) that apply to it,
      at every level up to its dataset root (`path.sidecars`);
    - a `data` file brings its companions, as `path.companions` finds them
      (a `scans.tsv` or `sessions.tsv` that applies to it among them), the
      images of its group (see `_GROUPS`), the other parts of a recording
      in several files (the same name with another extension, of kind
      `data`: the `.vmrk` and `.eeg` of a `.vhdr`), the `scans.tsv` of its
      session and the `sessions.tsv` of its subject (see
      `_subject_folders`), and the `participants.tsv` of its datasets;
    - a `companion`, or a `table` but a `participants.tsv`, brings the
      `sessions.tsv` of its subject, not a `scans.tsv`;
    - a file of any kind brings the `dataset` files of its datasets.

    A file inside a directory recording brings what the recording brings.
    The datasets of a file are its dataset root and each root above it, up
    to the listing root. A file is added when its kind is one of `kinds`; a
    file that is not added brings nothing. Nothing is read: the names
    decide.

    The files that may be added are indexed by directory and, in a crowded
    directory, by `_key` (see `_candidates`), so that a file is compared
    with those that may apply to it alone, and an added file leaves the index:
    the time grows with the number of files, not with its square in a
    crowded directory. A file inside a directory
    recording is never added (nothing is associated with it), so it is not
    indexed.

    `unsure` is then the `acq`-tagged files (a `photo`, `headshape` or
    `markers`) that came along with a recording without its `acq` label
    because no recording they may apply to has that label (see
    `acq_required`). A recording in a folder a walk did not list may have
    it, and then they would not come along.
    """

    def __init__(
        self,
        names: _Names,
        scopes: _Scopes,
        kinds: frozenset[str],
    ) -> None:
        self.names = names
        self.scopes = scopes
        self.kinds = kinds
        self.unsure: set[str] = set()
        # directory -> the files that may still be added, by path; for a
        # crowded directory once a file looked into it, directory -> `_key`
        # -> those files, by path (see `_candidates`)
        self._unkeyed: dict[str, dict[str, None]] = {}
        self._index: dict[str, dict[frozenset, dict[str, _Name]]] = {}
        self._keys: dict[str, frozenset] = {}
        self._asked: set[str] = set()  # see `_named`
        # directory -> its subject and session folders (`_subject_folders`)
        self._folders: dict[str, tuple[str | None, str | None]] = {}
        self._required: dict[str, bool] = {}
        self._recordings: dict[str, list[ParsedPath]] | None = None
        self._datasets: dict[str, list[_Name]] | None = None

    def run(self, matched: Iterable[str]) -> set[str]:
        """Return the matched paths and the files associated with them."""
        result = set(matched)
        pending = 0
        for path in self.names:
            if path not in result:
                self._unkeyed.setdefault(path.rpartition("/")[0], {})[path] = None
                pending += 1
        queue = sorted(result, reverse=True)
        done: set[str] = set()
        while queue and pending:
            x = self.names[queue.pop()]
            if x.item in done:
                continue  # another file of the same directory recording
            done.add(x.item)
            for m, unsure in self._related(x):
                if not self._drop(m):
                    continue  # added, or never to be
                pending -= 1
                if m.kind in self.kinds:
                    result.add(m.path)
                    queue.append(m.path)
                    if unsure:
                        self.unsure.add(m.path)
        return result

    def _drop(self, m: _Name) -> bool:
        """Take a file out of the index, to be added or never; whether it was in.

        A file is out of the index when it is matched, added already, of a
        kind not asked for, or inside a directory recording.
        """
        unkeyed = self._unkeyed.get(m.folder)
        if unkeyed is not None:
            if m.path not in unkeyed:
                return False
            del unkeyed[m.path]
            return True
        key = self._keys.get(m.path)
        if key is None:
            return False
        bucket = self._index[m.folder][key]
        return bucket.pop(m.path, None) is not None

    def _candidates(self, directory: str, d: ParsedPath) -> list[_Name]:
        """Return the files of `directory` that may apply to `d`.

        Those whose `_key` is a subset of that of `d`. A directory with a few
        files that may be added gives them all, untested; a crowded one is
        indexed by `_key` the first time it is looked into, and gives the
        files of each subset of `d`'s key, or of each of its keys that is
        one, whichever are fewer. So the directories no file looks into, and
        those with few files, cost nothing more.
        """
        unkeyed = self._unkeyed.get(directory)
        names = self.names
        if unkeyed is not None:
            if len(unkeyed) <= _FEW:
                return [m for m in map(names.__getitem__, unkeyed) if m.path == m.item]
            del self._unkeyed[directory]
            keyed = self._index[directory] = {}
            for path in unkeyed:
                m = names[path]
                if m.path == m.item:  # not a file of a directory recording
                    key = self._keys[path] = _key(m.parsed.entities)
                    keyed.setdefault(key, {})[path] = m
        keys = self._index.get(directory)
        if not keys:
            return []
        key = _key(d.entities)
        if len(keys) <= 1 << len(key):
            subsets = [k for k in keys if k <= key]
        else:
            items = list(key)
            subsets = [
                frozenset(chosen)
                for n in range(len(items) + 1)
                for chosen in itertools.combinations(items, n)
            ]
        return [m for subset in subsets for m in keys.get(subset, {}).values()]

    def _related(self, x: _Name) -> Iterator[tuple[_Name, bool]]:
        """Yield the files `x` brings, with whether `acq_required` decided it.

        Some may have been added already.
        """
        d = x.parsed
        kind = x.kind
        scopes = self.scopes
        dirs, root = scopes.scope(x.folder)
        companions = kind == "data" and d.has_companions
        # the files of the directories inheritance reaches that may apply
        candidates = (
            [m for directory in dirs for m in self._candidates(directory, d)]
            if kind != "sidecar"
            else []
        )
        for m in candidates:
            mp = m.parsed
            if (
                mp.suffix == d.suffix
                and mp.extension == ".json"
                and mp.suffix is not None
                and mp.item != d.item
                and scopes.applies_to(mp, d, companions=False)
                and m.kind in _VALUE_KINDS
            ):
                yield m, False
        if companions:
            yield from self._companions(d, candidates)
        if kind == "data" and x.path == d.item:
            yield from self._group(x)
        if kind in ("data", "companion") or (
            kind == "table" and x.parts[-1] != _PARTICIPANTS
        ):
            folders = self._folders.get(x.folder)
            if folders is None:
                folders = self._folders[x.folder] = _subject_folders(
                    x.item,
                    root or "",
                )
            subject, session = folders
            if subject is not None:
                if kind == "data":
                    yield from self._named(_scans_table(subject, session))
                yield from self._named(_sessions_table(subject))
        roots = scopes.roots_of(x.folder)
        if kind == "data":
            for root in roots:
                yield from self._named(_in(root, _PARTICIPANTS))
        if "dataset" in self.kinds:
            datasets = self._dataset_files()
            for root in roots:
                # once yielded, a file is added or never will be
                for m in datasets.pop(root, ()):
                    yield m, False

    def _named(self, path: str) -> Iterator[tuple[_Name, bool]]:
        """Yield the file of the listing at `path`, if any, the first time.

        Once yielded, it is added or never will be.
        """
        if path not in self._asked:
            self._asked.add(path)
            m = self.names.get(path)
            if m is not None:
                yield m, False

    def _companions(
        self,
        d: ParsedPath,
        candidates: list[_Name],
    ) -> Iterator[tuple[_Name, bool]]:
        """Yield the companions of recording `d`, as `path.companions` finds them.

        The files of the directories inheritance reaches (`candidates`, the
        files of those directories whose `_key` may apply) that apply to it
        (`applies_to`, companions included) and are metadata that is not one
        of its JSON sidecars, companion recordings or companion files. An
        `acq`-tagged one that applies to it but for its `acq` label does when
        `acq_required` says the label is not needed.
        """
        scopes = self.scopes
        for m in candidates:
            mp = m.parsed
            suffix, extension = mp.suffix, mp.extension
            if (
                suffix is None
                or mp.item == d.item
                or (suffix != d.suffix and suffix not in COMPANION_SUFFIXES)
            ):
                continue
            if is_metadata(suffix, extension):
                if extension == ".json" and suffix == d.suffix:
                    continue  # a sidecar
            elif not (
                is_companion_recording(suffix, extension)
                or is_companion_file(suffix, extension, mp.entities)
            ):
                continue
            if scopes.applies_to(mp, d):
                yield m, False
            elif (
                is_acq_tagged(mp)
                and scopes.applies_to(mp, d, acq=False)
                and not self._acq_required(mp)
            ):
                yield m, True

    def _group(self, x: _Name) -> Iterator[tuple[_Name, bool]]:
        """Yield the other data files of the recording or group of `x`.

        The files of its directory with the same entities (index entities
        compared by number): the images of its group (see `_GROUPS`), as
        `path.companion("sbref")` finds them, and the other parts of a
        recording in several files, with its name and another extension,
        of kind `data`.
        """
        d = x.parsed
        images = _GROUPS.get(d.suffix, ())  # type: ignore[arg-type]
        own = d.entities
        for m in self._candidates(x.folder, d):
            mp = m.parsed
            if mp.entities.keys() != own.keys() or not all(
                same_label(k, v, own[k]) for k, v in mp.entities.items()
            ):
                continue
            if mp.suffix in images and mp.extension in IMAGE_EXTENSIONS:
                yield m, False
            elif (
                mp.suffix == d.suffix
                and mp.extension != d.extension
                and m.kind == "data"
            ):
                yield m, False

    def _acq_required(self, m: ParsedPath) -> bool:
        """Whether `acq`-tagged `m` applies only to recordings with its `acq`.

        See `acq_required`; the recordings it may apply to are the data
        files of the listing below its directory, in its dataset.
        """
        if m.path not in self._required:
            if self._recordings is None:
                # one file of each recording, a directory recording included
                names = map(self.names.__getitem__, self.names)
                recordings = {
                    name.item: name.parsed
                    for name in names
                    if name.parsed.has_companions and name.kind == "data"
                }
                self._recordings = self.scopes.index(recordings.values())
            self._required[m.path] = acq_required(
                m,
                self._recordings.get(_folder(m), ()),
                self.scopes.applies_to,
            )
        return self._required[m.path]

    def _dataset_files(self) -> dict[str, list[_Name]]:
        """Return the files of kind `dataset`, by directory."""
        if self._datasets is None:
            self._datasets = {}
            for path in self.names:
                last = path.rpartition("/")[2]
                if last in DATASET_FILES or last.startswith("README"):
                    name = self.names[path]
                    if name.kind == "dataset":
                        self._datasets.setdefault(name.folder, []).append(name)
        return self._datasets


def _settles(m: ParsedPath, d: ParsedPath, scopes: _Scopes) -> bool:
    """Whether recording `d` makes `acq`-tagged `m` need its `acq` (see `unsure`).

    `d` has the `acq` label of `m`, which applies to it but for that label.
    """
    return d.has_companions and _same_acq(m, d) and scopes.applies_to(m, d, acq=False)


def _same_acq(x: ParsedPath, d: ParsedPath) -> bool:
    """Whether `d` has the `acq` label of `x`."""
    label, other = x.entities.get("acq"), d.entities.get("acq")
    return None not in (label, other) and same_label("acq", label, other)


def _dataset_level(path: str) -> bool:
    """Whether a file is a dataset-level file, which `.bidsignore` never names.

    A file at the root, or in `phenotype/`.
    """
    return "/" not in path or path.startswith("phenotype/")


def _folder(name: ParsedPath) -> str:
    """Return the directory of a name's item, `/`-separated (`""` at the root)."""
    return name.item.rpartition("/")[0]


class _Scopes:
    """Where BIDS inheritance reaches, from the `dataset_description.json`s.

    A metadata file applies to a data file only from the data file's own
    directory up to its dataset root: the nearest of those directories that
    holds a `dataset_description.json`, or that is a
    `derivatives/<pipeline>/` folder. Without one, only the data file's own
    directory counts. This is the search `path.sidecars` makes, on the
    listing instead of the store. With `rooted`, the listing root is a
    dataset root too, as for `BidsFilter.select`. Directories are
    `/`-separated strings relative to the listing root, `""` for the root
    itself.
    """

    def __init__(self, rooted: bool = False) -> None:
        self.roots: set[str] = {""} if rooted else set()
        self._cache: dict[str, tuple[tuple[str, ...], str | None]] = {}
        self._rerooted: dict[tuple[str, str], ParsedPath] = {}

    def note(self, path: str) -> None:
        """Record a listed file, if it is in or is the file of a dataset root."""
        directory, _, last = path.rpartition("/")
        if last == _DESCRIPTION and directory not in self.roots:
            self.roots.add(directory)
            self._cache.clear()
        if path.startswith("derivatives/"):
            parts = path.split("/")
            depth = _root_depth(tuple(parts))
            if depth and "/".join(parts[:depth]) not in self.roots:
                self.roots.update("/".join(parts[:i]) for i in range(2, depth + 1, 2))
                self._cache.clear()

    def scope(self, directory: str) -> tuple[tuple[str, ...], str | None]:
        """Return the directories inheritance reaches from `directory`.

        Nearest first, with the dataset root they end at (`None` without
        one).
        """
        if directory not in self._cache:
            reached = []
            found = None
            parent = directory
            while True:
                reached.append(parent)
                if parent in self.roots:
                    found = parent
                    break
                if not parent:
                    break
                parent = parent.rpartition("/")[0]
            self._cache[directory] = (
                (tuple(reached), found) if found is not None else ((directory,), None)
            )
        return self._cache[directory]

    def applies_to(
        self,
        meta: ParsedPath,
        data: ParsedPath,
        companions: bool = True,
        acq: bool = True,
    ) -> bool:
        """Whether `meta` applies to `data` within the data file's dataset."""
        dirs, root = self.scope(_folder(data))
        if _folder(meta) not in dirs:
            return False
        if root:
            # Judged relative to the dataset root, as `path.sidecars` does.
            meta, data = self.rerooted(meta, root), self.rerooted(data, root)
        # `meta` is in the data file's directory or above: compare names.
        return applies_by_name(meta, data, companions, acq)

    def rerooted(self, name: ParsedPath, root: str) -> ParsedPath:
        """Parse a path again, relative to a dataset root below the listing's.

        Once per path and root.
        """
        key = (name.path, root)
        parsed = self._rerooted.get(key)
        if parsed is None:
            parsed = self._rerooted[key] = parse_path(name.path[len(root) + 1 :])
        return parsed

    def roots_of(self, directory: str) -> list[str]:
        """Return the dataset roots `directory` is in, nearest first.

        Its dataset root (see `scope`), and each root above that one.
        """
        roots = []
        root = self.scope(directory)[1]
        while root is not None:
            roots.append(root)
            if not root:
                break
            root = self.scope(root.rpartition("/")[0])[1]
        return roots

    def index(self, data: Iterable[ParsedPath]) -> dict[str, list[ParsedPath]]:
        """Index data items by every directory inheritance reaches them from."""
        by_dir: dict[str, list[ParsedPath]] = {}
        for d in data:
            for parent in self.scope(_folder(d))[0]:
                by_dir.setdefault(parent, []).append(d)
        return by_dir


def _sidecar_chains(
    data: Iterable[ParsedPath], meta: Iterable[ParsedPath], scopes: _Scopes
) -> dict[str, tuple[str, ...]]:
    """Return the JSON sidecars of each data item, nearest first.

    The sidecars that apply to it (a `.json` with its suffix and a subset
    of its entities, in its directory or above, up to its dataset root, but
    the data item itself), as `path.sidecars` finds them: nearer
    directories first, and within one directory the sidecars with more
    entities. `meta` may hold data items too: a `coordsystem.json` is the
    sidecar of the one below it.
    """
    by_dir: dict[str, list[ParsedPath]] = {}
    for m in meta:
        if m.extension == ".json" and m.suffix is not None:
            by_dir.setdefault(_folder(m), []).append(m)
    for sidecars in by_dir.values():
        sidecars.sort(key=lambda m: (-len(m.entities), m.path.rpartition("/")[2]))
    chains = {}
    for d in data:
        chain = []
        for directory in scopes.scope(_folder(d))[0]:
            chain.extend(
                m.path
                for m in by_dir.get(directory, ())
                if m.item != d.item and scopes.applies_to(m, d, companions=False)
            )
        chains[d.item] = tuple(chain)
    return chains


def _sidecar_passes(f: BidsFilter, contents: list[Mapping]) -> bool:
    """Whether the merged content of a chain of sidecars passes `f`."""
    for key, test in f.sidecar.items():
        value = _ABSENT
        for content in contents:
            if key in content:
                value = content[key]
                break
        if not test(value):
            return False
    return True


def _read_json(path: object) -> dict:
    """Read a JSON sidecar of a listing (inside a transaction, as it holds it).

    One that is not a JSON object raises `TypeError`, and one that is not
    valid JSON `json.JSONDecodeError`, both naming the file.
    """
    path = in_family(path, BidsPath)._bare()
    try:
        return path.as_dict()
    except json.JSONDecodeError as e:
        raise _not_json(path, e) from e


async def _aread_json(path: object) -> dict:
    """Read a JSON sidecar of a listing, as a coroutine."""
    path = in_family(path, AsyncBidsPath)._bare()
    try:
        return await path.as_dict()
    except json.JSONDecodeError as e:
        raise _not_json(path, e) from e


def _not_json(path: object, error: json.JSONDecodeError) -> json.JSONDecodeError:
    return json.JSONDecodeError(
        f"the sidecar {path} that a sidecar filter reads is not valid JSON "
        f"({error.msg})",
        error.doc,
        error.pos,
    )


def _read_rows(path: BidsPath) -> list[dict]:
    """Read the typed rows of a table."""
    return path.as_list()  # type: ignore[attr-defined]


def _no_participants(root: object) -> FileNotFoundError:
    return FileNotFoundError(
        f"a participants filter reads participants.tsv, and the dataset {root} has none"
    )


def _readable(path: object) -> bool:
    """Whether a listing item is a path whose file can be read.

    A string, and a pure path (`PureBidsPath`, `pathlib.PurePath`), cannot.
    """
    if path is None or isinstance(path, (str, bytes)):
        return False
    if isinstance(path, (Path, AsyncPath, pathlib.Path)):
        return True
    return not isinstance(path, (PurePath, pathlib.PurePath))


async def _nothing() -> None:
    return None


# The most reads (or listings) an asynchronous walk has under way at once.
_CONCURRENCY = 32


async def _gather(call: Callable[[T], Awaitable[R]], items: Iterable[T]) -> list[R]:
    """`await call(item)` for every item, `_CONCURRENCY` at a time at most.

    The results are in the order of `items`.
    """
    semaphore = asyncio.Semaphore(_CONCURRENCY)

    async def one(item: T) -> R:
        async with semaphore:
            return await call(item)

    return list(await asyncio.gather(*map(one, items)))


def _is_entity_directory(name: str, key: str) -> bool:
    """Whether `name` is a `<key>-<label>` directory (`sub-01`, `ses-1`).

    A name that `parse_name` reads as that one entity alone: no `_`, no
    `.`, and a label after `<key>-`.
    """
    return (
        name.startswith(key)
        and name[len(key) : len(key) + 1] == "-"
        and len(name) > len(key) + 1
        and "_" not in name
        and "." not in name
    )


def _is_bids_directory(parts: tuple[str, ...]) -> bool:
    """Whether a relative path names a directory BIDS defines, not a file.

    These are the top-level `sub-<label>`, `phenotype` and optional folders,
    and `sub-<label>/ses-<label>` and the datatype directories below them.
    """
    subject = _is_entity_directory(parts[0], "sub")
    if len(parts) == 1:
        return subject or parts[0] == "phenotype" or parts[0] in OPTIONAL_FOLDERS
    if not subject or len(parts) > 3:
        return False
    session = _is_entity_directory(parts[1], "ses")
    if len(parts) == 2:
        return session or parts[1] in DATATYPES
    return session and parts[2] in DATATYPES


# -- .bidsignore -----------------------------------------------------------------


class _BidsIgnore:
    r"""The patterns of a `.bidsignore`, with the rules of `.gitignore`.

    One pattern per line; blank lines and lines starting with `#` are
    skipped, trailing spaces are dropped unless escaped with a backslash
    (`trail\ `), and a backslash makes the next character part of the
    pattern (`\#`, `\!`, `\*`). `!` re-includes what an earlier pattern
    ignored, and the last pattern that matches a path decides; a file
    inside an ignored directory cannot be re-included. A pattern ending in
    `/` matches directories only. A pattern with a `/` at its start or in
    its middle is matched against the path from the dataset root; any other
    against a name at any depth. `*` and `?` match within one name, and
    `**` matches any number of directories (`**/x`, `a/**/x`, `a/**`).
    `[...]` is a class of characters as in git: ranges, `!` or `^` to
    negate it, a backslash to escape, and the POSIX classes
    (`[[:digit:]]`); it never matches `/`. As in git, a reversed range
    (`[z-a]`) matches its first character only, and a pattern git cannot
    match (an unterminated class, an unknown POSIX class, a trailing
    backslash) matches nothing.
    """

    def __init__(self, rules: list[tuple[re.Pattern, bool, bool]]) -> None:
        self.rules = rules  # (regex, negated, directories only)
        self._dirs: dict[str, bool] = {}

    @classmethod
    def parse(cls, text: str) -> _BidsIgnore | None:
        """Parse the text of a `.bidsignore`; `None` when it has no pattern."""
        rules = []
        for line in text.splitlines():
            if line.startswith("#"):
                continue
            line = _trim_trailing_spaces(line)
            negated = line.startswith("!")
            if negated:
                line = line[1:]
            dir_only = line.endswith("/")
            if dir_only:
                line = line[:-1]
            if not line:
                continue
            anchored = "/" in line
            regex = _ignore_regex(line.lstrip("/"), anchored)
            if regex is not None:
                rules.append((regex, negated, dir_only))
        return cls(rules) if rules else None

    def _decide(self, rel: str, is_dir: bool) -> bool:
        ignored = False
        for regex, negated, dir_only in self.rules:
            if dir_only and not is_dir:
                continue
            if regex.match(rel):
                ignored = not negated
        return ignored

    def ignores(self, rel: str, is_dir: bool = False) -> bool:
        """Whether the path `rel` (relative to the root) is ignored.

        It is when the patterns ignore it or one of its directories.
        """
        if rel in _NEVER_IGNORED:
            return False
        parts = rel.split("/")
        for i in range(1, len(parts)):
            directory = "/".join(parts[:i])
            if directory not in self._dirs:
                self._dirs[directory] = self._decide(directory, True)
            if self._dirs[directory]:
                return True
        return self._decide(rel, is_dir)


def _trim_trailing_spaces(line: str) -> str:
    """Drop the trailing spaces of a line, but those escaped (as git does)."""
    end = len(line)
    while end and line[end - 1] == " ":
        backslashes = len(line[: end - 1]) - len(line[: end - 1].rstrip("\\"))
        if backslashes % 2:
            break
        end -= 1
    return line[:end]


def _ignore_regex(pattern: str, anchored: bool) -> re.Pattern | None:
    """Translate one `.gitignore` pattern (no `!`, no trailing `/`).

    `None` for a pattern that git can never match.
    """
    segments = _ignore_segments(pattern)
    if segments is None:
        return None
    out = ["" if anchored else "(?:.*/)?"]
    for i, segment in enumerate(segments):
        last = i == len(segments) - 1
        if segment == "**":
            out.append(".*" if last else "(?:.*/)?")
            continue
        translated = _ignore_segment(segment)
        if translated is None:
            return None
        out.append(translated + ("" if last else "/"))
    return re.compile("".join(out) + r"\Z")


def _ignore_segments(pattern: str) -> list[str] | None:
    """Split a pattern on the `/` that are not in a class or escaped.

    `None` for a pattern git can never match.
    """
    segments, start, i, n = [], 0, 0, len(pattern)
    while i < n:
        c = pattern[i]
        if c == "\\":
            i += 2
            continue
        if c == "[":
            translated, i = _ignore_class(pattern, i)
            if translated is None:
                return None
            continue
        if c == "/":
            segments.append(pattern[start:i])
            start = i + 1
        i += 1
    segments.append(pattern[start:])
    return segments


def _ignore_segment(segment: str) -> str | None:
    """Translate the glob of one path segment to a regex.

    `None` for a segment git can never match.
    """
    out = []
    i, n = 0, len(segment)
    while i < n:
        c = segment[i]
        if c == "\\":
            if i + 1 == n:
                return None  # a trailing backslash escapes nothing
            out.append(re.escape(segment[i + 1]))
            i += 2
            continue
        if c == "[":
            translated, i = _ignore_class(segment, i)
            if translated is None:
                return None
            out.append(translated)
            continue
        if c == "*":
            out.append("[^/]*")
        elif c == "?":
            out.append("[^/]")
        else:
            out.append(re.escape(c))
        i += 1
    return "".join(out)


# The POSIX classes git knows, `[[:name:]]`, in ASCII.
_POSIX_CLASSES = {
    "alnum": "a-zA-Z0-9",
    "alpha": "a-zA-Z",
    "blank": " \\t",
    "cntrl": "\\x00-\\x1f\\x7f",
    "digit": "0-9",
    "graph": "\\x21-\\x7e",
    "lower": "a-z",
    "print": "\\x20-\\x7e",
    "punct": "!-/:-@\\[-`{-~",
    "space": " \\t\\n\\r\\f\\v",
    "upper": "A-Z",
    "xdigit": "0-9A-Fa-f",
}


def _ignore_class(segment: str, i: int) -> tuple[str | None, int]:
    """Translate the class that starts at `segment[i]` (a `[`), as git does.

    Return the regex and the index after the class; the regex is `None`
    when git can never match the pattern (an unterminated class, an unknown
    POSIX class). A `]` first in the class is a character of it, a
    backslash escapes the next character, a reversed range matches no
    character, and a negated class never matches `/`.
    """
    n = len(segment)
    j = i + 1
    negated = j < n and segment[j] in "!^"
    if negated:
        j += 1
    items: list[str] = []
    previous: str | None = None  # the character a `-` starts a range from
    first = True
    while True:
        if j >= n:
            return None, n
        c = segment[j]
        if c == "]" and not first:
            break
        first = False
        if c == "\\":
            j += 1
            if j >= n:
                return None, n
            previous = segment[j]
            items.append(re.escape(previous))
        elif c == "-" and previous is not None and j + 1 < n and segment[j + 1] != "]":
            j += 1
            high = segment[j]
            if high == "\\":
                j += 1
                if j >= n:
                    return None, n
                high = segment[j]
            if previous <= high:
                items[-1] = re.escape(previous) + "-" + re.escape(high)
            # else git matches the start of a reversed range, and no more
            previous = None
        elif c == "[" and segment[j + 1 : j + 2] == ":":
            end = segment.find("]", j + 2)
            if end == -1:
                return None, n
            if end == j + 2 or segment[end - 1] != ":":
                previous = "["  # not a POSIX class: `[` is a character
                items.append(re.escape(previous))
            else:
                posix = _POSIX_CLASSES.get(segment[j + 2 : end - 1])
                if posix is None:
                    return None, n
                items.append(posix)
                previous = None
                j = end
        else:
            previous = c
            items.append(re.escape(c))
        j += 1
    body = "".join(items)
    if negated:
        return "[^" + body + "/]", j + 1
    if re.fullmatch("[" + body + "]", "/"):
        return "(?!/)[" + body + "]", j + 1  # a class never matches `/`
    return "[" + body + "]", j + 1


async def _alist(
    directory: AsyncBidsPath, pending: Mapping[str, bool] | None = None
) -> list[tuple]:
    """List a directory: `(child, is_dir, is_symlink)` for each child.

    Both answers come from the listing; a symbolic link to a directory is
    not descended into, as in `walk`. `pending` is what a block open here
    holds in it, `{name: is_dir}` (see `transaction.pending_tree`): those
    the store does not have yet are listed too, and a directory the store
    does not have at all lists them alone.
    """
    children = []
    try:
        async for child in directory.iterdir():
            is_link = await child.pathinfo.is_symlink()
            children.append((child, await child.pathinfo.is_dir(), is_link))
    except OSError:
        if not pending:
            raise
        children = []
    return _with_held(directory, children, pending)


def _list(
    directory: BidsPath, pending: Mapping[str, bool] | None = None
) -> list[tuple]:
    """List a directory: `(child, is_dir, is_symlink)` for each child.

    The synchronous twin of `_alist`, the one listing a walk makes of a
    directory in either family: both answers come from the listing (its
    `pathinfo`), so the directory costs one request, and a symbolic link
    to a directory is not descended into, as in `walk`. `pending` is what a
    block open here holds in it, `{name: is_dir}` (see
    `transaction.pending_tree`): those the store does not have yet are
    listed too, and a directory the store does not have at all lists them
    alone.
    """
    children = []
    try:
        for child in directory.iterdir():
            info = child.pathinfo
            is_link = info.is_symlink()
            children.append((child, info.is_dir(), is_link))
    except OSError:
        if not pending:
            raise
        children = []
    return _with_held(directory, children, pending)


def _with_held(
    directory: object,
    children: list[tuple],
    pending: Mapping[str, bool] | None,
) -> list[tuple]:
    """Add to a listing the children only a block holds (see `_list`)."""
    if pending:
        names = {child.name for child, _, _ in children}
        children = [
            *children,
            *(
                (directory / name, is_dir, False)  # type: ignore[operator]
                for name, is_dir in sorted(pending.items())
                if name not in names
            ),
        ]
    return children


def _relative(path: object, root: object) -> str:
    """Return `path` relative to `root` (if given), `/`-separated.

    A string that is not under `root` and is not absolute (no `/` first, no
    `://`) is taken as relative to it already.
    """
    if isinstance(path, str) and root is None:
        if path and not (
            path.startswith(("./", "/"))
            or path.endswith("/")
            or "//" in path
            or "/./" in path
            or path == "."
            or ":" in path
        ):
            return path  # already in its `/` form
        return PurePosixPath(_relative_text(path, path)).as_posix()
    if root is not None:
        if isinstance(root, str):
            root = BidsPath(root)
        if isinstance(path, str):
            text = path
            try:
                path = BidsPath(text).relative_to(root)  # type: ignore
            except (ValueError, TypeError) as error:
                # not under `root`, or on another store than it (a local
                # string and a `memory://` root)
                if text.startswith("/") or "://" in text:
                    # pathlib raises TypeError (< 3.14) or ValueError
                    # (3.14) with its own message: give ours in both cases
                    raise ValueError(
                        f"{text!r} is not under the dataset root {root}"
                    ) from error
                return PurePosixPath(text).as_posix()
        else:
            path = path.relative_to(root)  # type: ignore[attr-defined]
    as_posix = getattr(path, "as_posix", None)
    text = as_posix() if as_posix else str(path)
    if root is None:
        _relative_text(text, path)
    return PurePosixPath(text).as_posix()


_ABSOLUTE = re.compile(r"^(?:/|[A-Za-z][\w+.-]*://|[A-Za-z]:[/\\])")


def _relative_text(text: str, given: object) -> str:
    """Refuse a path that is not relative (given without `root=`)."""
    if _ABSOLUTE.match(text):
        raise ValueError(
            f"{given!r} is not relative to the dataset root: give the paths "
            "relative to it, or the dataset root= they are under"
        )
    return text
