"""`BidsFilter` is a pattern on names: `matches`, `could_match`, `select` (#85)."""

import copy
import json
import pickle
import random
import re
import typing

import pytest

from brainfilter import BidsFilter, BidsPath, Glob, Missing, Not, Present, PureBidsPath
from brainfilter._names import (
    KINDS,
    OPTIONAL_FOLDERS,
    data_directory,
    datatype_index,
    parse_name,
)
from brainfilter.tests.conftest import awalk, walk
from brainfilter.tests.test_associated import _random_dataset

LISTING = [
    "CHANGES",
    "README",
    "dataset_description.json",
    "participants.json",
    "participants.tsv",
    "task-rest_bold.json",
    "T1w.json",
    "phenotype/NEO_FFI.tsv",
    "sub-01/sub-01_sessions.tsv",
    "sub-01/ses-1/sub-01_ses-1_scans.tsv",
    "sub-01/ses-1/sub-01_ses-1_scans.json",
    "sub-01/ses-1/anat/sub-01_ses-1_T1w.nii.gz",
    "sub-01/ses-1/anat/sub-01_ses-1_T1w.json",
    "sub-01/ses-1/func/sub-01_ses-1_task-rest_bold.nii.gz",
    "sub-01/ses-1/func/sub-01_ses-1_task-rest_bold.json",
    "sub-01/ses-1/func/sub-01_ses-1_task-rest_events.tsv",
    "sub-01/ses-1/func/sub-01_ses-1_task-rest_events.json",
    "sub-01/ses-1/func/sub-01_ses-1_task-rest_sbref.nii.gz",
    "sub-01/ses-1/dwi/sub-01_ses-1_dwi.nii.gz",
    "sub-01/ses-1/dwi/sub-01_ses-1_dwi.bval",
    "sub-01/ses-1/dwi/sub-01_ses-1_dwi.bvec",
    "sub-02/meg/sub-02_task-rest_meg.ds/sub-02_task-rest_meg.meg4",
    "sub-02/meg/sub-02_task-rest_meg.ds/sub-02_task-rest_meg.res4",
    "sub-02/meg/sub-02_task-rest_meg.json",
    "sub-02/meg/sub-02_task-rest_channels.tsv",
]
FUNC = "sub-01/ses-1/func/sub-01_ses-1_task-rest_"
DS = "sub-02/meg/sub-02_task-rest_meg.ds"


# -- the table of the spec ----------------------------------------------------------


@pytest.mark.parametrize(
    "kwargs, expected",
    [
        # the sidecars, whatever they describe; and dataset_description.json
        (
            {"extension": ".json"},
            [
                "T1w.json",
                "dataset_description.json",
                "participants.json",
                "sub-01/ses-1/anat/sub-01_ses-1_T1w.json",
                f"{FUNC}bold.json",
                f"{FUNC}events.json",
                "sub-01/ses-1/sub-01_ses-1_scans.json",
                "sub-02/meg/sub-02_task-rest_meg.json",
                "task-rest_bold.json",
            ],
        ),
        # the image and the sidecars with its suffix, at every level
        (
            {"suffix": "bold"},
            [
                f"{FUNC}bold.json",
                f"{FUNC}bold.nii.gz",
                "task-rest_bold.json",
            ],
        ),
        (
            {"suffix": "bold", "extension": ".json"},
            [
                f"{FUNC}bold.json",
                "task-rest_bold.json",
            ],
        ),
        # an entity the name lacks fails
        (
            {"task": "rest", "datatype": "func"},
            [
                f"{FUNC}bold.json",
                f"{FUNC}bold.nii.gz",
                f"{FUNC}events.json",
                f"{FUNC}events.tsv",
                f"{FUNC}sbref.nii.gz",
            ],
        ),
        (
            {"ses": "1", "datatype": Missing},
            [
                "sub-01/ses-1/sub-01_ses-1_scans.json",
                "sub-01/ses-1/sub-01_ses-1_scans.tsv",
            ],
        ),
        # kind alone
        (
            {"kind": "data"},
            [
                "sub-01/ses-1/anat/sub-01_ses-1_T1w.nii.gz",
                "sub-01/ses-1/dwi/sub-01_ses-1_dwi.nii.gz",
                f"{FUNC}bold.nii.gz",
                f"{FUNC}sbref.nii.gz",
                f"{DS}/sub-02_task-rest_meg.meg4",
                f"{DS}/sub-02_task-rest_meg.res4",
            ],
        ),
        (
            {"kind": "companion"},
            [
                "sub-01/ses-1/dwi/sub-01_ses-1_dwi.bval",
                "sub-01/ses-1/dwi/sub-01_ses-1_dwi.bvec",
                f"{FUNC}events.tsv",
                "sub-02/meg/sub-02_task-rest_channels.tsv",
            ],
        ),
        (
            {"kind": {"table", "dataset"}},
            [
                "CHANGES",
                "README",
                "dataset_description.json",
                "participants.tsv",
                "phenotype/NEO_FFI.tsv",
                "sub-01/ses-1/sub-01_ses-1_scans.tsv",
                "sub-01/sub-01_sessions.tsv",
            ],
        ),
        # kind combined with other conditions
        (
            {"kind": "sidecar", "sub": "01"},
            [
                "sub-01/ses-1/anat/sub-01_ses-1_T1w.json",
                f"{FUNC}bold.json",
                f"{FUNC}events.json",
                "sub-01/ses-1/sub-01_ses-1_scans.json",
            ],
        ),
        (
            {"kind": Not({"data", "sidecar", "companion"}), "sub": Present},
            [
                "sub-01/ses-1/sub-01_ses-1_scans.tsv",
                "sub-01/sub-01_sessions.tsv",
            ],
        ),
        (
            {"kind": {"data", "companion"}, "datatype": "dwi"},
            [
                "sub-01/ses-1/dwi/sub-01_ses-1_dwi.bval",
                "sub-01/ses-1/dwi/sub-01_ses-1_dwi.bvec",
                "sub-01/ses-1/dwi/sub-01_ses-1_dwi.nii.gz",
            ],
        ),
    ],
)
def test_select_returns_exactly_the_matches(kwargs, expected):
    f = BidsFilter(**kwargs)
    assert f.select(LISTING) == sorted(expected)
    assert [p for p in sorted(LISTING) if f.matches(p)] == sorted(expected)


def test_an_empty_filter_returns_everything():
    assert BidsFilter().select(LISTING) == sorted(LISTING)
    assert all(BidsFilter().matches(p) is True for p in LISTING)
    assert BidsFilter().could_match("sub-01")


def test_kind_in_combinations():
    data, sidecars = BidsFilter(kind="data"), BidsFilter(kind="sidecar")
    both = (data | sidecars).select(LISTING)
    assert both == BidsFilter(kind={"data", "sidecar"}).select(LISTING)
    assert (data & BidsFilter(sub="02")).select(LISTING) == [
        f"{DS}/sub-02_task-rest_meg.meg4",
        f"{DS}/sub-02_task-rest_meg.res4",
    ]
    assert (~sidecars).select(LISTING) == (
        BidsFilter(kind=Not("sidecar")).select(LISTING)
    )
    assert BidsFilter(kind=Missing).select(LISTING) == []  # every file has one


def test_kind_is_checked():
    with pytest.raises(ValueError, match="kind='datum'"):
        BidsFilter(kind="datum")
    with pytest.raises(ValueError, match="kind='x'"):
        BidsFilter(kind=Not({"data", "x"}))
    BidsFilter(kind=Glob("d*"))  # a pattern is not checked
    with pytest.raises(TypeError, match="kind="):
        BidsFilter(Kind="data")


@pytest.mark.parametrize("seed", range(10))
def test_kind_agrees_with_pure_paths(seed):
    for path in _random_dataset(random.Random(seed)):
        kind = PureBidsPath(path).kind
        for k in KINDS:
            assert BidsFilter(kind=k).matches(path) is (k == kind), (path, k)


# -- matches --------------------------------------------------------------------------


def test_matches_takes_strings_and_paths():
    f = BidsFilter(suffix="bold", sub="01")
    for name in (f"{FUNC}bold.json", PureBidsPath(f"{FUNC}bold.json")):
        assert f.matches(name) is True
    assert f.matches("sub-01/ses-1/anat/sub-01_ses-1_T1w.nii.gz") is False
    # a name's subject is that of its folder when it lacks one
    assert BidsFilter(sub="01").matches("sub-01/notes.txt") is True


def test_matches_is_none_only_for_content_conditions():
    t1w = "sub-01/ses-1/anat/sub-01_ses-1_T1w.nii.gz"
    assert BidsFilter(RepetitionTime=2).matches(t1w) is None
    assert BidsFilter(participants={"age": 3}).matches(t1w) is None
    # three-valued in combinations
    assert (BidsFilter(RepetitionTime=2) & BidsFilter(sub="02")).matches(t1w) is False
    assert (BidsFilter(RepetitionTime=2) | BidsFilter(sub="01")).matches(t1w) is True
    assert (~BidsFilter(RepetitionTime=2)).matches(t1w) is None
    assert (~(BidsFilter(RepetitionTime=2) & BidsFilter(sub="02"))).matches(t1w)
    # the other conditions decide first
    assert BidsFilter(RepetitionTime=2, sub="02").matches(t1w) is False


def test_the_derivatives_folders_are_dataset_roots():
    derived = "derivatives/prep/sub-01/anat/sub-01_desc-x_T1w.nii.gz"
    f = BidsFilter(sub="01", kind="data", datatype="anat")
    assert f.matches(derived) is True
    # the name's subject is that of its folder below the derivative root
    assert BidsFilter(sub="01").matches("derivatives/prep/sub-01/notes.txt")
    assert BidsFilter(kind="dataset").matches("derivatives/prep/README")
    # select considers them with `folders`
    listing = [*LISTING, derived, "derivatives/prep/dataset_description.json"]
    assert derived not in f.select(listing)
    assert derived in f.select(listing, folders="derivatives")


# -- could_match ----------------------------------------------------------------------


@pytest.mark.parametrize(
    "f, prefix, could",
    [
        (BidsFilter(sub="01"), "sub-01", True),
        (BidsFilter(sub="01"), "sub-02", False),
        (BidsFilter(sub="01"), "sub-02/ses-1/anat", False),
        (BidsFilter(sub="01"), "sub-02/ses-1/anat/sub-02_ses-1_acq-x", False),
        (BidsFilter(ses="1"), "sub-02/ses-2", False),
        (BidsFilter(ses="1"), "sub-02", True),
        (BidsFilter(ses=Missing), "sub-02/ses-2", False),
        (BidsFilter(ses=Missing), "sub-02/anat", True),
        # a datatype folder of a subject without sessions: no name has a session
        (BidsFilter(ses="1"), "sub-02/anat", False),
        (BidsFilter(ses="1"), "sub-02/anat/sub-02_ses-1_", False),
        (BidsFilter(ses=Present), "derivatives/x/sub-02/func", False),
        (BidsFilter(ses=Not("1")), "sub-02/anat", True),
        (BidsFilter(ses="1"), "sub-02/extra", True),
        # every file below a datatype folder has its datatype, in a folder of
        # another datatype name nested in it too (`anat/func/...`)
        (BidsFilter(datatype="anat"), "sub-01/ses-1/func", False),
        (BidsFilter(datatype="func"), "sub-01/anat", False),
        (BidsFilter(datatype="func"), "sub-01/anat/func", False),
        (BidsFilter(datatype="anat"), "sub-01/anat/func", True),
        (BidsFilter(datatype="anat"), "sub-01/ses-1/func/sub-01_ses-1_", False),
        (BidsFilter(datatype="anat"), "sub-01/ses-1/anat", True),
        (BidsFilter(datatype=Missing), "sub-01/ses-1/anat", False),
        (BidsFilter(datatype=Missing), "sub-01/ses-1/anat/sub-01_ses-1", False),
        (BidsFilter(datatype="anat"), "derivatives/x/sub-01/func", False),
        (BidsFilter(datatype="anat"), "derivatives/x/sub-01/ses-1", True),
        # a datatype folder is at the subject or session depth only
        (BidsFilter(datatype=Missing), "sub-01/extra/anat", True),
        (BidsFilter(datatype="anat"), "sub-01/extra", False),
        (BidsFilter(datatype="anat"), "code/sub-01/anat", False),
        (BidsFilter(datatype="anat"), "sub-01/ses-1", True),
        (BidsFilter(datatype="anat"), "derivatives", True),
        # a partial name: whole key-label pairs
        (BidsFilter(acq="b"), "sub-01/anat/sub-01_acq-a", False),
        (BidsFilter(acq="b"), "sub-01/anat/sub-01_acq-b", True),
        (BidsFilter(acq="b"), "sub-01/anat/sub-01_acq-b_", True),
        (BidsFilter(run=1), "sub-01/func/sub-01_task-x_run-01", True),
        # a name that is not BIDS (`sub-01_task-x_run-01_notes.txt`) has no run
        (BidsFilter(run=Missing), "sub-01/func/sub-01_task-x_run-01", True),
        (BidsFilter(acq=Missing), "sub-01/anat/sub-01_acq-x", True),
        (~BidsFilter(acq="x"), "sub-01/anat/sub-01_acq-x", True),
        (BidsFilter(acq=Present), "sub-01/anat/sub-01_acq-x", True),
        (BidsFilter(sub="02"), "sub-01/anat/sub-01_acq-x", False),
        # a name ending in a suffix is a folder, not a known recording
        (BidsFilter(extension=".nii.gz"), "sub-01/anat/sub-01_T1w", True),
        (BidsFilter(suffix="bold"), "sub-01/anat/sub-01_T1w", True),
        # several pairs outside a datatype folder are a folder, unless `_` follows
        (BidsFilter(ses="2"), "sourcedata/sub-01_ses-1", True),
        (BidsFilter(datatype=Present), "sub-01/sub-01_ses-1_", False),
        (BidsFilter(task="x"), "sub-01/func/sub-01", True),
        # optional folders hold files of kind "other" (and dataset files)
        (BidsFilter(kind="sidecar"), "code", False),
        (BidsFilter(kind="other"), "code", True),
        (BidsFilter(kind="sidecar"), "derivatives", True),
        (BidsFilter(sub="02"), "derivatives/prep/sub-01", False),
        (BidsFilter(sub="01"), "derivatives/prep/sub-01/anat", True),
        # a directory recording: every file inside is judged as the recording
        (BidsFilter(extension=".ds"), DS, True),
        (BidsFilter(extension=".meg4"), DS, False),
        (BidsFilter(exclude="*_meg.ds"), DS, False),
        (BidsFilter(include="*_meg.ds"), DS, True),
        (BidsFilter(kind="data"), DS, True),
        # what the name alone cannot say
        (BidsFilter(RepetitionTime=2), "sub-01", True),
        (BidsFilter(participants={"age": 3}), "sub-01", True),
        (BidsFilter(include="sub-02/*"), "sub-01", True),
        # combinations: three-valued, folded at the end
        (~BidsFilter(sub="01"), "sub-01", False),
        (~BidsFilter(sub="01"), "sub-01/ses-1/anat", False),
        (~BidsFilter(sub="01", datatype="anat"), "sub-01", True),
        (~BidsFilter(sub="01", datatype="anat"), "sub-01/ses-1/anat", False),
        (~BidsFilter(sub="01", datatype="anat"), "sub-01/ses-1/anat/sub-01_", False),
        (~BidsFilter(sub="01", datatype="anat"), "sub-01/ses-1/func", True),
        # a single pair is a folder, whatever its place
        (BidsFilter(sub=Missing), "sourcedata/sub-01", True),
        (BidsFilter(sub=Missing), "sourcedata/sub-01_", True),
        (BidsFilter(sub="02"), "sourcedata/sub-01_", False),
        (BidsFilter(sub="02"), "sub-01_", False),
        # other top-level folders hold files of kind "other" (and dataset files)
        (BidsFilter(kind="sidecar"), "models", False),
        (BidsFilter(kind="other"), "models", True),
        (BidsFilter(acq="b"), "sub-01/anat/acq-a", True),
        (~BidsFilter(sub=Not("01")), "sub-02", False),
        (~BidsFilter(RepetitionTime=2), "sub-01", True),
        (~(BidsFilter(sub="01") | BidsFilter(sub="02")), "sub-02", False),
        (BidsFilter(sub="01") | BidsFilter(ses="1"), "sub-02/ses-1", True),
        (BidsFilter(sub="01") | BidsFilter(ses="1"), "sub-02/ses-2", False),
        (BidsFilter(sub="01") & ~BidsFilter(ses="1"), "sub-01/ses-1", False),
        (BidsFilter(sub=Not(set())), "sub-01", False),
        (BidsFilter(sub=set()), "sub-01", True),
    ],
)
def test_could_match(f, prefix, could):
    assert f.could_match(prefix) is could


# -- properties on random listings and filters ------------------------------------

# Besides `_random_dataset`: directory recordings, derivatives, optional, hidden
# and unknown folders, names that are not BIDS but share a name's first pairs,
# folders below a datatype folder, and JSON files that are no sidecars.
EXTRA = [
    "sub-01/meg/sub-01_task-rest_meg.ds/sub-01_task-rest_meg.meg4",
    "sub-01/meg/sub-01_task-rest_meg.ds/sub-01_task-rest_meg.res4",
    "sub-01/meg/sub-01_task-x_meg/config",
    "sub-02/micr/sub-02_sample-A_BF.ome.zarr/.zattrs",
    "sub-02/micr/sub-02_sample-A_BF.ome.zarr/0/0.0",
    "sub-02/micr/sub-02_sample-A_BF.json",
    "derivatives/prep/dataset_description.json",
    "derivatives/prep/sub-01/anat/sub-01_desc-x_T1w.nii.gz",
    "derivatives/prep/sub-01/anat/sub-01_desc-x_T1w.json",
    "derivatives/prep/sub-02/ses-1/func/sub-02_ses-1_task-rest_desc-x_bold.nii.gz",
    "code/run.py",
    "code/config.json",
    "stimuli/list.json",
    "sourcedata/sub-01/raw.zip",
    "phenotype/scores.tsv",
    "phenotype/tools/a.tsv",
    "sub-01/anat/sub-01_acq-x_T1w.nii.gz",
    "sub-01/anat/sub-01_acq-x_foo_bar.txt",
    "sub-01/anat/sub-01_acq-x_acq-y_T1w.nii.gz",
    "sub-01/anat/sub-01_acq-x__T1w.nii.gz",
    "sub-01/anat/func/sub-01_task-rest_bold.nii.gz",
    "sub-01/anat/extra/notes.txt",
    "sub-01/anat/extra/sub-01_acq-x_T1w.json",
    "sub-01_notes.txt",
    ".git/config",
    ".hidden.json",
    "sub-02/.cache/x.json",
    "models/x.json",
    "models/sub-01/sub-01_T1w.nii.gz",
]

VALUES = {
    "sub": [
        "01",
        "02",
        "1",
        1,
        Not("02"),
        {"01", "1"},
        Missing,
        Present,
        Glob("0*"),
        Not(set()),
        "0*",
        "?1",
        Not("0*"),
        {"1*", "02"},
    ],
    "ses": ["1", "2", Missing, Not("1"), {"2", Missing}, "[12]", Not("1*")],
    "task": ["rest", "x", Missing, Not("rest")],
    "run": [1, 2, Missing, Not(1), "1*", "0?", {"2*", 1}],
    "acq": [
        "a",
        "b",
        "x",
        Missing,
        Present,
        "calibration",
        Not({"a", Missing}),
        "[ab]",
        "cal*",
        {"x*", Missing},
    ],
    "space": ["CapTrak", Missing],
    "datatype": [
        "func",
        "anat",
        "meg",
        Missing,
        {"dwi", "perf"},
        Not("func"),
        "[af]*",
        Not("*n*"),
    ],
    "suffix": [
        "bold",
        "events",
        "meg",
        "physio",
        Not("bold"),
        {"T1w", "dwi"},
        "BF",
        "T*w",
        Not("*s"),
        {"bo?d", "events"},
    ],
    "extension": [
        ".json",
        ".tsv",
        "nii.gz",
        Not(".json"),
        ".ds",
        ".ome.zarr",
        ".nii*",
        "*.json",
        Not(".t*"),
    ],
    "kind": [
        *KINDS,
        {"data", "companion"},
        Not("sidecar"),
        Not({"data"}),
        "d*",
        {"s*", "table"},
    ],
    "include": ["sub-01/*", "*.json", re.compile("ses-1"), "*_meg.ds", Not("*.tsv")],
    "exclude": ["sub-02/*", "*.tsv", re.compile(r"\.zarr$"), "*.meg4", Not(["sub-*"])],
}
# Conditions on content: sidecar values and participants.tsv.
CONTENT = {
    "RepetitionTime": [
        2,
        1.5,
        {2, Missing},
        Not(2),
        Present,
        lambda t: t > 1.7,
        Not(set()),
    ],
    "EchoTime": [Present, Missing, 0.03],
    "participants": [
        {"group": "a"},
        {"group": Missing},
        {"age": Not({None})},
        {"group": Not("a"), "age": lambda a: a > 20},
    ],
}


def _random_filter(rng, depth=0, content=False):
    if depth < 2 and rng.random() < 0.4:
        op = rng.choice("&|~")
        if op == "~":
            return ~_random_filter(rng, depth + 1, content)
        a = _random_filter(rng, depth + 1, content)
        b = _random_filter(rng, depth + 1, content)
        return a & b if op == "&" else a | b
    kwargs = {
        key: rng.choice(values) for key, values in VALUES.items() if rng.random() < 0.25
    }
    if content:
        kwargs.update(
            {
                key: rng.choice(values)
                for key, values in CONTENT.items()
                if rng.random() < 0.3
            }
        )
    return BidsFilter(**kwargs)


def _random_listing(seed):
    rng = random.Random(seed)
    return sorted({*_random_dataset(rng), *rng.sample(EXTRA, 18)})


def _random_folders(rng):
    return rng.choice([None, (), OPTIONAL_FOLDERS, ("derivatives",), "code"])


def _is_recording(parts):
    """Whether the last of `parts` is a directory recording."""
    return data_directory((*parts, "x")) == len(parts) - 1


def _prefixes(listing):
    """Every folder of the listing, and the starts of the names in them.

    A start is `(folder, start)`: a start ending in `_`, or one of several
    pairs without it in a datatype folder.
    """
    folders, starts = {""}, set()
    for path in listing:
        parts = path.split("/")
        for i in range(len(parts)):
            folder = "/".join(parts[:i])
            if i:
                folders.add(folder)
            if any(_is_recording(parts[:j]) for j in range(1, i + 1)):
                continue
            entities = parse_name(parts[i].split(".")[0]).entities
            pairs = [f"{k}-{v}" for k, v in entities.items()]
            for n in range(1, len(pairs) + 1):
                starts.add((folder, "_".join(pairs[:n]) + "_"))
                if n > 1 and i and datatype_index((*parts[:i], "_")) == i - 1:
                    starts.add((folder, "_".join(pairs[:n])))
    return folders - {""}, starts


def _below_start(path, folder, start):
    """Whether `path` is a file of `folder` whose name begins with `start`,
    or a file of a directory recording there whose name does."""
    head = folder + "/" if folder else ""
    if not path.startswith(head):
        return False
    rest = path[len(head) :]
    if not rest.startswith(start.rstrip("_") + "_"):
        return False
    first, _, more = rest.partition("/")
    return not more or _is_recording((*head.split("/")[:-1], first))


@pytest.mark.parametrize("seed", range(40))
def test_select_is_matches_on_random_listings(seed):
    # select(L) == [p for p in sorted(L) if not f._ignores(p) and f.matches(p)]
    rng = random.Random(seed)
    listing = _random_listing(seed)
    for _ in range(25):
        f = _random_filter(rng)
        folders = _random_folders(rng)
        expected = [
            p for p in listing if not f._ignores(p, folders=folders) and f.matches(p)
        ]
        assert f.select(listing, folders=folders) == expected, (f, folders)
        # path objects, as strings
        pure = [PureBidsPath(p) for p in listing]
        assert [p.as_posix() for p in f.select(pure, folders=folders)] == expected
    # an absolute path needs the root it is under
    for absolute in ("/data/ds/README", "s3://bucket/ds/README"):
        with pytest.raises(ValueError, match="root="):
            f.select([*listing, absolute])


@pytest.mark.parametrize("seed", range(40))
def test_could_match_false_means_no_match_below(seed):
    rng = random.Random(seed)
    listing = _random_listing(seed)
    folders, starts = _prefixes(listing)
    for _ in range(25):
        f = _random_filter(rng, content=rng.random() < 0.5)
        # what may match: content conditions answer None from the name
        maybe = [p for p in listing if f.matches(p) is not False]
        for prefix in folders:
            if not f.could_match(prefix):
                below = [p for p in maybe if p.startswith(prefix + "/")]
                assert not below, (f, prefix, below)
        for folder, start in starts:
            prefix = f"{folder}/{start}" if folder else start
            if not f.could_match(prefix):
                below = [p for p in maybe if _below_start(p, folder, start)]
                assert not below, (f, prefix, below)


@pytest.fixture
def memory_store():
    pytest.importorskip("upath")
    from fsspec.implementations.memory import MemoryFileSystem

    MemoryFileSystem.store.clear()
    MemoryFileSystem.pseudo_dirs[:] = [""]
    yield
    MemoryFileSystem.store.clear()
    MemoryFileSystem.pseudo_dirs[:] = [""]


IGNORES = [
    "",
    "tools/\n",
    "*_events.tsv\n",
    "sub-02/\n",
    "extra/\n",
    "models/\n*.json\n!sub-01/**\n",
]


def _write_dataset(root, listing, rng):
    """Write `listing` with content: sidecars hold random values, the JSON
    files that are no sidecars hold a list, and `participants.tsv` a group
    and an age for some of the subjects."""
    root = root.with_mode("w")
    for rel in listing:
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        if rel == "participants.tsv":
            text = "participant_id\tgroup\tage\nsub-01\ta\t30\nsub-02\tb\tn/a\n"
        elif rel == ".bidsignore":
            text = rng.choice(IGNORES)
        elif rel.endswith(".json"):
            kind = PureBidsPath(rel).kind
            if kind in ("sidecar", "companion") and not rel.startswith("."):
                value = {}
                if rng.random() < 0.6:
                    value["RepetitionTime"] = rng.choice([1.5, 2])
                if rng.random() < 0.3:
                    value["EchoTime"] = 0.03
                text = json.dumps(value)
            elif kind == "dataset":
                text = "{}"
            else:
                text = "[1, 2]"  # read as a sidecar, this would raise
        else:
            text = "x"
        path.write_text(text)


@pytest.mark.parametrize("seed", range(40))
def test_a_walk_is_select_of_the_listing(memory_store, seed):
    rng = random.Random(seed)
    listing = _random_listing(seed)
    if rng.random() < 0.7:
        listing = sorted({*listing, ".bidsignore"})
    root = BidsPath(f"memory://walk{seed}")
    _write_dataset(root, listing, rng)
    files = [p for p in root.rglob("*") if p.is_file()]
    everything = {
        o: set(BidsFilter().select(files, root=root, folders=o))
        for o in (None, OPTIONAL_FOLDERS)
    }
    for _ in range(3):
        f = _random_filter(rng, content=True)
        for folders in (None, OPTIONAL_FOLDERS):
            options = {} if folders is None else {"folders": folders}
            walked = walk(f, root, **options)
            selected = f.select(files, root=root, **options)
            assert walked == selected, f
            # between what the names alone keep and what they may keep
            names = {
                p: f.matches(p.relative_to(root).as_posix())
                for p in everything[folders]
            }
            assert {p for p, v in names.items() if v} <= set(selected)
            assert set(selected) <= {p for p, v in names.items() if v is not False}


@pytest.mark.anyio
@pytest.mark.parametrize("seed", range(3))
async def test_an_async_walk_is_select_of_the_listing(memory_store, seed):
    rng = random.Random(seed)
    listing = sorted({*_random_listing(seed), ".bidsignore"})
    root = BidsPath(f"memory://awalk{seed}")
    _write_dataset(root, listing, rng)
    files = [p for p in root.rglob("*") if p.is_file()]
    for _ in range(10):
        f = _random_filter(rng, content=True)
        walked = await awalk(f, str(root))
        expected = f.select(files, root=root)
        assert [p.as_posix() for p in walked] == [p.as_posix() for p in expected]


@pytest.fixture
def no_pruning(monkeypatch):
    """Call to make every walk list every folder, one level at a time."""
    import brainfilter.filter as filter_module

    def disable():
        monkeypatch.setattr(BidsFilter, "_could_match", lambda self, *a: True)
        monkeypatch.setattr(filter_module, "_lists_whole", lambda *a: False)

    return disable


@pytest.mark.parametrize("store", ["memory", "local"])
@pytest.mark.parametrize("seed", range(40))
def test_pruning_changes_no_result(memory_store, tmp_path, no_pruning, store, seed):
    # The walk that prunes at every level, and lists a folder recursively
    # once nothing below it can be ruled out, keeps what a walk of every
    # folder keeps, folders nested in a datatype folder included.
    rng = random.Random(seed)
    listing = _random_listing(seed)
    if rng.random() < 0.7:
        listing = sorted({*listing, ".bidsignore"})
    root = BidsPath(f"memory://pruned{seed}" if store == "memory" else str(tmp_path))
    _write_dataset(root, listing, rng)
    cases = [
        (_random_filter(rng, content=True), rng.choice([None, OPTIONAL_FOLDERS]))
        for _ in range(4)
    ]
    pruned = [walk(f, root, **_folders(o)) for f, o in cases]
    no_pruning()
    for (f, folders), kept in zip(cases, pruned):
        assert kept == walk(f, root, **_folders(folders)), (f, folders)


def _folders(folders):
    return {} if folders is None else {"folders": folders}


# `acq`-tagged files above session folders, which a walk may prune, and
# recordings in those folders with the same `acq` label or another.
TAGGED = [
    "sub-01/sub-01_acq-a_headshape.pos",
    "sub-01/sub-01_acq-a_photo.jpg",
    "sub-01/sub-01_acq-a_photo.json",
    "sub-02/sub-02_acq-b_headshape.pos",
    "sub-1/sub-1_acq-a_markers.mrk",
    "acq-a_headshape.pos",
    "sub-01/ses-1/meg/sub-01_ses-1_task-rest_acq-a_meg.fif",
    "sub-01/ses-2/meg/sub-01_ses-2_task-rest_acq-b_meg.fif",
    "sub-01/ses-2/meg/sub-01_ses-2_task-x_meg.fif",
    "sub-02/ses-1/meg/sub-02_ses-1_task-rest_meg.fif",
    "sub-02/ses-2/meg/sub-02_ses-2_task-rest_acq-b_meg.fif",
    "sub-1/ses-1/meg/sub-1_ses-1_task-x_acq-a_meg.fif",
    "sub-1/ses-2/meg/sub-1_ses-2_task-x_meg.fif",
]


def _random_associated(rng):
    return rng.choice(
        [
            True,
            True,
            {"companion"},
            {"sidecar", "table"},
            {"data", "dataset"},
        ]
    )


@pytest.mark.parametrize("seed", range(40))
def test_a_walk_with_association_is_select_of_the_listing(memory_store, seed):
    rng = random.Random(seed)
    listing = sorted({*_random_listing(seed), *rng.sample(TAGGED, 8)})
    if rng.random() < 0.7:
        listing = sorted({*listing, ".bidsignore"})
    root = BidsPath(f"memory://assoc{seed}")
    _write_dataset(root, listing, rng)
    files = [p for p in root.rglob("*") if p.is_file()]
    for _ in range(4):
        f = _random_filter(rng, content=rng.random() < 0.5)
        options = {"associated": _random_associated(rng)}
        if rng.random() < 0.5:
            options["folders"] = OPTIONAL_FOLDERS
        walked = walk(f, root, **options)
        assert walked == f.select(files, root=root, **options), (f, options)
        matched = f.select(files, root=root, folders=options.get("folders"))
        assert set(matched) <= set(walked)


@pytest.mark.anyio
@pytest.mark.parametrize("seed", range(3))
async def test_an_async_walk_with_association_is_select_of_the_listing(
    memory_store,
    seed,
):
    rng = random.Random(seed)
    listing = sorted({*_random_listing(seed), *TAGGED, ".bidsignore"})
    root = BidsPath(f"memory://aassoc{seed}")
    _write_dataset(root, listing, rng)
    files = [p for p in root.rglob("*") if p.is_file()]
    for _ in range(8):
        f = _random_filter(rng, content=True)
        walked = await awalk(f, str(root), associated=True)
        expected = f.select(files, root=root, associated=True)
        assert [p.as_posix() for p in walked] == [p.as_posix() for p in expected]


# -- directory recordings (PR #80) --------------------------------------------------

ZARR = "sub-01/micr/sub-01_sample-A_BF.ome.zarr"
MEG_DS = "sub-01/meg/sub-01_task-rest_meg.ds"
DIRECTORIES = [
    "dataset_description.json",
    f"{MEG_DS}/sub-01_task-rest_meg.meg4",
    f"{MEG_DS}/sub-01_task-rest_meg.res4",
    "sub-01/meg/sub-01_task-rest_meg.json",
    f"{ZARR}/.zattrs",
    f"{ZARR}/0/0.0",
    "sub-01/micr/sub-01_sample-A_BF.json",
]


def _members(kept, item):
    return {p for p in kept if p.startswith(item + "/")}


@pytest.mark.parametrize(
    "pattern", ["*.meg4", "*.res4", "*/0/*", re.compile(r"\.zattrs$")]
)
def test_exclude_does_not_cut_into_a_directory_recording(pattern):
    kept = BidsFilter(exclude=pattern).select(DIRECTORIES)
    assert len(_members(kept, MEG_DS)) == 2
    assert len(_members(kept, ZARR)) == 2


@pytest.mark.parametrize(
    "pattern, removed",
    [
        ("*_meg.ds", MEG_DS),
        ("*.ome.zarr", ZARR),
        (re.compile(r"_meg\.ds$"), MEG_DS),
        ("sub-01/micr/*", ZARR),
    ],
)
def test_exclude_removes_a_directory_recording_whole(pattern, removed):
    kept = BidsFilter(exclude=pattern).select(DIRECTORIES)
    assert _members(kept, removed) == set()
    other = ZARR if removed == MEG_DS else MEG_DS
    assert len(_members(kept, other)) == 2
    # and ~ turns it around: the recording alone, whole
    kept = (~BidsFilter(exclude=pattern)).select(DIRECTORIES)
    assert len(_members(kept, removed)) == 2
    assert _members(kept, other) == set()


def test_exclude_on_a_directory_recording_keeps_its_sidecar():
    kept = BidsFilter(exclude="*_meg.ds").select(DIRECTORIES)
    assert "sub-01/meg/sub-01_task-rest_meg.json" in kept
    kept = BidsFilter(exclude=["*_meg.ds", "*_meg.json"]).select(DIRECTORIES)
    assert "sub-01/meg/sub-01_task-rest_meg.json" not in kept


def test_include_and_exclude_agree_on_a_directory_recording():
    included = BidsFilter(include="*_meg.ds").select(DIRECTORIES)
    assert included == sorted(_members(DIRECTORIES, MEG_DS))
    assert BidsFilter(include="*_meg.ds", exclude="*_meg.ds").select(DIRECTORIES) == []
    # include is matched on the recording, not on a file inside it
    assert BidsFilter(include="*.meg4").select(DIRECTORIES) == []


def test_exclude_in_a_combination_sees_a_directory_recording_whole():
    f = BidsFilter(datatype="meg", exclude="*.meg4") | BidsFilter(datatype="micr")
    assert len(_members(f.select(DIRECTORIES), MEG_DS)) == 2
    f = BidsFilter(datatype="meg", exclude="*_meg.ds") | BidsFilter(sub="02")
    assert _members(f.select(DIRECTORIES), MEG_DS) == set()


def test_a_walk_excludes_a_directory_recording_as_select_does(tmp_path):
    for rel in DIRECTORIES:
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text("x")
    root = BidsPath(str(tmp_path))
    for f in (
        BidsFilter(exclude="*.meg4"),
        BidsFilter(exclude="*_meg.ds"),
        BidsFilter(exclude="*/.zattrs"),
        ~BidsFilter(exclude="*_meg.ds"),
    ):
        kept = [p.relative_to(root).as_posix() for p in walk(f, root)]
        assert kept == f.select(DIRECTORIES)


# -- options ------------------------------------------------------------------------


def test_associated_takes_kinds():
    f = BidsFilter(sub="01", associated=False)
    assert repr(f) == "BidsFilter(sub='01', associated=False)"
    assert (
        f.select(LISTING)
        == f.select(LISTING, associated=None)
        == (BidsFilter(sub="01").select(LISTING, associated=False))
        == BidsFilter(sub="01").select(LISTING, associated=set())
    )
    every = BidsFilter(sub="01").select(LISTING, associated=True)
    assert every == BidsFilter(sub="01").select(
        LISTING, associated=["data", "companion", "sidecar", "table", "dataset"]
    )
    assert BidsFilter(sub="01", associated="dataset").select(LISTING) == (
        BidsFilter(sub="01").select(LISTING, associated={"dataset"})
    )
    # the call overrides the filter's default
    assert BidsFilter(sub="01", associated=True).select(
        LISTING, associated=False
    ) == f.select(LISTING)
    for value in ("other", {"data", "other"}, {"sidecars"}, {1}):
        with pytest.raises(ValueError, match="kind"):
            BidsFilter(associated=value)
        with pytest.raises(ValueError, match="kind"):
            BidsFilter().select(LISTING, associated=value)
    for value in (1, Not("data"), Missing):
        with pytest.raises(TypeError, match="associated="):
            BidsFilter(associated=value)
    # a combination agrees on it, as on the other options
    assert (BidsFilter(sub="01", associated=True) | BidsFilter(ses="1"))._options[
        "associated"
    ] == frozenset(KINDS) - {"other"}
    with pytest.raises(ValueError, match="associated="):
        BidsFilter(associated=True) & BidsFilter(associated={"table"})


def test_the_options_are_attributes():
    f = BidsFilter(associated=True, folders="code", bidsignore=False)
    assert f.associated == frozenset(KINDS) - {"other"}
    assert f.folders == {"code"} and f.bidsignore is False
    assert BidsFilter().associated == frozenset()
    assert BidsFilter(associated="table").associated == {"table"}
    assert (BidsFilter(associated="data") | BidsFilter()).associated == {"data"}
    with pytest.raises(AttributeError):
        f.associated = False


def test_relative_strings_take_any_root(tmp_path):
    # a relative string is relative to the root, whatever its store
    pytest.importorskip("upath")
    for root in (BidsPath("memory://anywhere"), BidsPath(str(tmp_path))):
        assert BidsFilter().select(["README"], root=root) == ["README"]
        assert BidsFilter().select(
            ["sub-01/anat/sub-01_T1w.nii.gz"], root=root, associated=True
        ) == ["sub-01/anat/sub-01_T1w.nii.gz"]
    with pytest.raises(ValueError, match="root"):
        BidsFilter().select(["/data/README"], root=BidsPath("memory://anywhere"))


def test_select_overrides_the_options():
    listing = [
        *LISTING,
        "derivatives/prep/sub-01/anat/sub-01_T1w.nii.gz",
        "code/run.py",
    ]
    f = BidsFilter(folders="code")
    assert "code/run.py" in f.select(listing)
    assert "code/run.py" not in f.select(listing, folders=[])
    kept = f.select(listing, folders=["derivatives"])
    assert "code/run.py" not in kept
    assert "derivatives/prep/sub-01/anat/sub-01_T1w.nii.gz" in kept
    with pytest.raises(ValueError, match="models"):
        f.select(listing, folders="models")
    # a combination's options are the defaults too
    g = BidsFilter(sub="01", folders="code") | BidsFilter(kind="other")
    assert "code/run.py" in g.select(listing)
    assert "code/run.py" not in g.select(listing, folders=())


def test_select_overrides_bidsignore(tmp_path):
    files = {
        ".bidsignore": "*.tsv\n",
        "dataset_description.json": "{}",
        "sub-01/func/sub-01_task-x_events.tsv": "onset\n",
    }
    for rel, text in files.items():
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text(text)
    root = BidsPath(str(tmp_path))
    listing = [root / rel for rel in files]
    events = root / "sub-01/func/sub-01_task-x_events.tsv"
    assert events not in BidsFilter().select(listing, root)
    assert events in BidsFilter().select(listing, root, bidsignore=False)
    assert events not in BidsFilter(bidsignore=False).select(
        listing, root, bidsignore=True
    )


def test_the_removed_methods_are_gone():
    f = BidsFilter()
    for name in ("walk", "awalk", "keep_data", "keep_subject"):
        assert not hasattr(f, name)
    assert not callable(f)


# -- sidecar values through inheritance ----------------------------------------------


def test_a_sidecar_does_not_apply_across_a_derivative_root(tmp_path):
    files = {
        "dataset_description.json": {},
        "T1w.json": {"Level": "raw"},
        "sub-01/anat/sub-01_T1w.nii.gz": "x",
        "derivatives/prep/dataset_description.json": {},
        "derivatives/prep/sub-01/anat/sub-01_T1w.nii.gz": "x",
    }
    for rel, content in files.items():
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text(
            content if isinstance(content, str) else json.dumps(content)
        )
    root = BidsPath(str(tmp_path))
    kept = BidsFilter(Level="raw", suffix="T1w").select(
        [root / rel for rel in files], root=root, folders="derivatives"
    )
    assert [p.relative_to(root).as_posix() for p in kept] == [
        "T1w.json",
        "sub-01/anat/sub-01_T1w.nii.gz",
    ]


def test_select_reads_sidecars_of_strings_under_a_root(tmp_path):
    (tmp_path / "sub-01/func").mkdir(parents=True)
    (tmp_path / "sub-01/func/sub-01_task-x_bold.json").write_text(
        '{"RepetitionTime": 2}'
    )
    (tmp_path / "sub-01/func/sub-01_task-x_bold.nii.gz").write_text("x")
    listing = [
        "sub-01/func/sub-01_task-x_bold.json",
        "sub-01/func/sub-01_task-x_bold.nii.gz",
    ]
    f = BidsFilter(RepetitionTime=2)
    assert f.select(listing, root=str(tmp_path)) == listing
    assert BidsFilter(RepetitionTime=3).select(listing, root=str(tmp_path)) == []
    with pytest.raises(TypeError, match="root="):
        f.select(listing)
    # a filter whose names decide alone reads nothing
    assert (f & BidsFilter(sub="02")).select(listing) == []


# -- pickle and copy ------------------------------------------------------------------

FILTERS = [
    BidsFilter(),
    BidsFilter(sub="01", ses=Not("2"), run={1, Missing}),
    BidsFilter(kind={"data", "companion"}, datatype=Not("func")),
    BidsFilter(kind=Not(set())),
    BidsFilter(include=["sub-01/*", re.compile("x")], exclude="*.tsv"),
    BidsFilter(suffix=Glob("T*"), extension=".json", acq=Present),
    BidsFilter(RepetitionTime={2, Missing}, participants={"age": Not({None})}),
    BidsFilter(folders="derivatives", bidsignore=False, associated=False),
    BidsFilter(sub="01", associated={"table", "data", "sidecar"}),
    ~BidsFilter(exclude="*.json") | BidsFilter(kind="sidecar") & BidsFilter(sub=1),
]


@pytest.mark.parametrize("f", FILTERS, ids=repr)
@pytest.mark.parametrize(
    "clone",
    [
        lambda f: pickle.loads(pickle.dumps(f)),
        copy.deepcopy,
        copy.copy,
    ],
    ids=["pickle", "deepcopy", "copy"],
)
def test_filters_pickle_and_copy(f, clone):
    g = clone(f)
    assert repr(g) == repr(f)
    for name in LISTING:
        assert g.matches(name) == f.matches(name)
    for prefix in ("sub-01", "sub-02/meg", "code", DS):
        assert g.could_match(prefix) == f.could_match(prefix)
    if not f._reads_participants:
        assert g.select(LISTING) == f.select(LISTING)


def test_typing_markers_are_presence():
    assert BidsFilter(acq=typing.Any).select(LISTING) == []
    assert BidsFilter(sub=typing.Any, kind="table").select(LISTING) == [
        "sub-01/ses-1/sub-01_ses-1_scans.tsv",
        "sub-01/sub-01_sessions.tsv",
    ]


# -- what a listing ignores, and edge cases --------------------------------------------


@pytest.mark.parametrize(
    "name, ignored",
    [
        (".git/config", True),
        (".bidsignore", False),
        ("sub-01/.cache/x.json", True),
        ("sub-01/micr/sub-01_BF.ome.zarr/.zattrs", False),  # part of a recording
        ("code/run.py", True),
        ("derivatives/prep/sub-01/anat/sub-01_T1w.nii.gz", True),
        ("models/x.json", False),  # unknown: considered
        ("phenotype/scores.tsv", False),
        ("sub-01/anat", True),  # a BIDS directory
        ("README", False),
    ],
)
def test_ignores(name, ignored):
    assert BidsFilter()._ignores(name) is ignored
    # a listing applies it first, whatever the filter matches
    assert BidsFilter().matches(name) is True
    assert BidsFilter().select([name]) == ([] if ignored else [name])


def test_ignores_follows_folders():
    f = BidsFilter(folders="code")
    assert not f._ignores("code/run.py")
    assert f._ignores("code/run.py", folders=())
    assert not BidsFilter()._ignores("derivatives/x/a.txt", folders="derivatives")


def test_absolute_paths_need_a_root(tmp_path):
    f = BidsFilter()
    for item in (
        "/data/ds/README",
        "s3://bucket/ds/README",
        "C:/ds/README",
        BidsPath(str(tmp_path / "README")),
    ):
        with pytest.raises(ValueError, match="root="):
            f.select([item])
        with pytest.raises(ValueError, match="relative"):
            f.matches(item)
    (tmp_path / "README").write_text("x")
    assert f.select([BidsPath(str(tmp_path / "README"))], root=str(tmp_path)) == [
        BidsPath(str(tmp_path / "README"))
    ]


def test_a_json_that_is_no_sidecar_is_never_read(tmp_path):
    files = {
        "dataset_description.json": "{}",
        "stimuli/list.json": "[1, 2]",
        "code/config.json": "not JSON",
        "models/x.json": "[3]",
        "sub-01/func/sub-01_task-x_bold.json": '{"RepetitionTime": 2}',
        "sub-01/func/sub-01_task-x_bold.nii.gz": "x",
    }
    for rel, text in files.items():
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text(text)
    root = BidsPath(str(tmp_path))
    listing = [root / rel for rel in files]
    for options in ({}, {"folders": ["stimuli", "code"]}):
        kept = BidsFilter(RepetitionTime=2).select(listing, root, **options)
        assert [p.name for p in kept] == [
            "sub-01_task-x_bold.json",
            "sub-01_task-x_bold.nii.gz",
        ]
        kept = BidsFilter(RepetitionTime=Missing).select(listing, root, **options)
        assert "x.json" in [p.name for p in kept]
        assert ("list.json" in [p.name for p in kept]) is bool(options)
        assert walk(BidsFilter(RepetitionTime=Missing), root, **options) == kept


def test_a_walk_and_select_agree_on_an_ignored_folder_in_phenotype(tmp_path):
    files = {
        ".bidsignore": "tools/\n",
        "dataset_description.json": "{}",
        "phenotype/tools/a.tsv": "x",
        "sub-01/tools/b.txt": "x",
        "sub-01/anat/sub-01_T1w.nii.gz": "x",
    }
    for rel, text in files.items():
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text(text)
    root = BidsPath(str(tmp_path))
    selected = BidsFilter().select([root / rel for rel in files], root)
    assert root / "phenotype/tools/a.tsv" in selected
    assert root / "sub-01/tools/b.txt" not in selected
    assert walk(BidsFilter(), root) == selected


@pytest.mark.parametrize(
    "kwargs, expected",
    [
        ({"include": Not("*.json")}, ["sub-01/anat/sub-01_T1w.nii.gz"]),
        ({"include": Not(["*.json", "*.tsv"])}, ["sub-01/anat/sub-01_T1w.nii.gz"]),
        ({"exclude": Not("*.json")}, ["sub-01/anat/sub-01_T1w.json"]),
        ({"include": Not([])}, []),
        (
            {"exclude": Not(set())},
            ["sub-01/anat/sub-01_T1w.json", "sub-01/anat/sub-01_T1w.nii.gz"],
        ),
    ],
)
def test_include_and_exclude_take_not(kwargs, expected):
    listing = ["sub-01/anat/sub-01_T1w.json", "sub-01/anat/sub-01_T1w.nii.gz"]
    f = BidsFilter(**kwargs)
    assert f.select(listing) == expected
    assert repr(pickle.loads(pickle.dumps(f))) == repr(f)
    assert pickle.loads(pickle.dumps(f)).select(listing) == expected


@pytest.mark.parametrize("value", [Missing, Present, None, ["*.json", Missing]])
def test_include_and_exclude_refuse_markers(value):
    for keyword in ("include", "exclude"):
        if value is None:
            assert BidsFilter(**{keyword: value}).matches("x") is True
            with pytest.raises(TypeError, match="Not\\(None\\)"):
                BidsFilter(**{keyword: Not(value)})
            continue
        with pytest.raises(TypeError, match=f"{keyword}= takes path patterns"):
            BidsFilter(**{keyword: value})


def test_not_of_an_empty_collection_on_content_matches_no_name():
    for f in (
        BidsFilter(RepetitionTime=Not(set())),
        BidsFilter(participants={"group": Not(set())}),
    ):
        assert f.matches("sub-01/anat/sub-01_T1w.nii.gz") is False
        assert f.matches("README") is False
        assert f.could_match("sub-01") is False
        assert (~f).matches("README") is True
