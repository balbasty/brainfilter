"""`BidsFilter` is a pattern on names: `matches`, `could_match`, `select` (#85)."""
import copy
import json
import pickle
import random
import re
import typing

import pytest

from brainfilter import BidsFilter, BidsPath, Glob, Missing, Not, Present, PureBidsPath
from brainfilter._names import KINDS, OPTIONAL_FOLDERS, parse_name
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

@pytest.mark.parametrize("kwargs, expected", [
    # the sidecars, whatever they describe; and dataset_description.json
    ({"extension": ".json"}, [
        "T1w.json", "dataset_description.json", "participants.json",
        "sub-01/ses-1/anat/sub-01_ses-1_T1w.json",
        f"{FUNC}bold.json", f"{FUNC}events.json",
        "sub-01/ses-1/sub-01_ses-1_scans.json",
        "sub-02/meg/sub-02_task-rest_meg.json", "task-rest_bold.json",
    ]),
    # the image and the sidecars with its suffix, at every level
    ({"suffix": "bold"}, [
        f"{FUNC}bold.json", f"{FUNC}bold.nii.gz", "task-rest_bold.json",
    ]),
    ({"suffix": "bold", "extension": ".json"}, [
        f"{FUNC}bold.json", "task-rest_bold.json",
    ]),
    # an entity the name lacks fails
    ({"task": "rest", "datatype": "func"}, [
        f"{FUNC}bold.json", f"{FUNC}bold.nii.gz", f"{FUNC}events.json",
        f"{FUNC}events.tsv", f"{FUNC}sbref.nii.gz",
    ]),
    ({"ses": "1", "datatype": Missing}, [
        "sub-01/ses-1/sub-01_ses-1_scans.json",
        "sub-01/ses-1/sub-01_ses-1_scans.tsv",
    ]),
    # kind alone
    ({"kind": "data"}, [
        "sub-01/ses-1/anat/sub-01_ses-1_T1w.nii.gz",
        "sub-01/ses-1/dwi/sub-01_ses-1_dwi.nii.gz",
        f"{FUNC}bold.nii.gz", f"{FUNC}sbref.nii.gz",
        f"{DS}/sub-02_task-rest_meg.meg4", f"{DS}/sub-02_task-rest_meg.res4",
    ]),
    ({"kind": "companion"}, [
        "sub-01/ses-1/dwi/sub-01_ses-1_dwi.bval",
        "sub-01/ses-1/dwi/sub-01_ses-1_dwi.bvec",
        f"{FUNC}events.tsv", "sub-02/meg/sub-02_task-rest_channels.tsv",
    ]),
    ({"kind": {"table", "dataset"}}, [
        "CHANGES", "README", "dataset_description.json",
        "participants.tsv", "phenotype/NEO_FFI.tsv",
        "sub-01/ses-1/sub-01_ses-1_scans.tsv", "sub-01/sub-01_sessions.tsv",
    ]),
    # kind combined with other conditions
    ({"kind": "sidecar", "sub": "01"}, [
        "sub-01/ses-1/anat/sub-01_ses-1_T1w.json", f"{FUNC}bold.json",
        f"{FUNC}events.json", "sub-01/ses-1/sub-01_ses-1_scans.json",
    ]),
    ({"kind": Not({"data", "sidecar", "companion"}), "sub": Present}, [
        "sub-01/ses-1/sub-01_ses-1_scans.tsv", "sub-01/sub-01_sessions.tsv",
    ]),
    ({"kind": {"data", "companion"}, "datatype": "dwi"}, [
        "sub-01/ses-1/dwi/sub-01_ses-1_dwi.bval",
        "sub-01/ses-1/dwi/sub-01_ses-1_dwi.bvec",
        "sub-01/ses-1/dwi/sub-01_ses-1_dwi.nii.gz",
    ]),
])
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
        f"{DS}/sub-02_task-rest_meg.meg4", f"{DS}/sub-02_task-rest_meg.res4",
    ]
    assert (~sidecars).select(LISTING) == (
        BidsFilter(kind=Not("sidecar")).select(LISTING)
    )
    assert BidsFilter(kind=Missing).select(LISTING) == []   # every file has one


def test_kind_is_checked():
    with pytest.raises(ValueError, match="kind='datum'"):
        BidsFilter(kind="datum")
    with pytest.raises(ValueError, match="kind='x'"):
        BidsFilter(kind=Not({"data", "x"}))
    BidsFilter(kind=Glob("d*"))     # a pattern is not checked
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

@pytest.mark.parametrize("f, prefix, could", [
    (BidsFilter(sub="01"), "sub-01", True),
    (BidsFilter(sub="01"), "sub-02", False),
    (BidsFilter(sub="01"), "sub-02/ses-1/anat", False),
    (BidsFilter(sub="01"), "sub-02/ses-1/anat/sub-02_ses-1_acq-x", False),
    (BidsFilter(ses="1"), "sub-02/ses-2", False),
    (BidsFilter(ses="1"), "sub-02", True),
    (BidsFilter(ses=Missing), "sub-02/ses-2", False),
    (BidsFilter(ses=Missing), "sub-02/anat", True),
    (BidsFilter(datatype="anat"), "sub-01/ses-1/func", False),
    (BidsFilter(datatype="anat"), "sub-01/ses-1/anat", True),
    (BidsFilter(datatype=Missing), "sub-01/ses-1/anat/sub-01_ses-1", False),
    # a partial name: whole key-label pairs
    (BidsFilter(acq="b"), "sub-01/anat/sub-01_acq-a", False),
    (BidsFilter(acq="b"), "sub-01/anat/sub-01_acq-b", True),
    (BidsFilter(acq="b"), "sub-01/anat/sub-01_acq-b_", True),
    (BidsFilter(run=1), "sub-01/func/sub-01_task-x_run-01", True),
    (BidsFilter(run=Missing), "sub-01/func/sub-01_task-x_run-01", False),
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
    # (a folder inside a datatype folder has none)
    (~BidsFilter(sub="01", datatype="anat"), "sub-01/ses-1/anat", True),
    (~BidsFilter(sub="01", datatype="anat"), "sub-01/ses-1/anat/sub-01_", False),
    # a single pair is a folder, whatever its place
    (BidsFilter(sub=Missing), "sourcedata/sub-01", True),
    (BidsFilter(sub=Missing), "sourcedata/sub-01_", False),
    (BidsFilter(acq="b"), "sub-01/anat/acq-a", True),
    (~BidsFilter(sub=Not("01")), "sub-02", False),
    (~BidsFilter(RepetitionTime=2), "sub-01", True),
    (~(BidsFilter(sub="01") | BidsFilter(sub="02")), "sub-02", False),
    (BidsFilter(sub="01") | BidsFilter(ses="1"), "sub-02/ses-1", True),
    (BidsFilter(sub="01") | BidsFilter(ses="1"), "sub-02/ses-2", False),
    (BidsFilter(sub="01") & ~BidsFilter(ses="1"), "sub-01/ses-1", False),
    (BidsFilter(sub=Not(set())), "sub-01", False),
    (BidsFilter(sub=set()), "sub-01", True),
])
def test_could_match(f, prefix, could):
    assert f.could_match(prefix) is could


# -- properties on random listings and filters ------------------------------------

# Besides `_random_dataset`: directory recordings, derivatives, other folders.
EXTRA = [
    "sub-01/meg/sub-01_task-rest_meg.ds/sub-01_task-rest_meg.meg4",
    "sub-01/meg/sub-01_task-rest_meg.ds/sub-01_task-rest_meg.res4",
    "sub-02/micr/sub-02_sample-A_BF.ome.zarr/.zattrs",
    "sub-02/micr/sub-02_sample-A_BF.ome.zarr/0/0.0",
    "sub-02/micr/sub-02_sample-A_BF.json",
    "derivatives/prep/dataset_description.json",
    "derivatives/prep/sub-01/anat/sub-01_desc-x_T1w.nii.gz",
    "derivatives/prep/sub-01/anat/sub-01_desc-x_T1w.json",
    "derivatives/prep/sub-02/ses-1/func/sub-02_ses-1_task-rest_desc-x_bold.nii.gz",
    "code/run.py",
    "sourcedata/sub-01/raw.zip",
    "phenotype/scores.tsv",
]

VALUES = {
    "sub": ["01", "02", "1", 1, Not("02"), {"01", "1"}, Missing, Present,
            Glob("0*"), Not(set())],
    "ses": ["1", "2", Missing, Not("1"), {"2", Missing}],
    "task": ["rest", "x", Missing, Not("rest")],
    "run": [1, 2, Missing, Not(1)],
    "acq": ["a", "b", Missing, Present, "calibration", Not({"a", Missing})],
    "space": ["CapTrak", Missing],
    "datatype": ["func", "anat", "meg", Missing, {"dwi", "perf"}, Not("func")],
    "suffix": ["bold", "events", "meg", "physio", Not("bold"), {"T1w", "dwi"},
               "BF"],
    "extension": [".json", ".tsv", "nii.gz", Not(".json"), ".ds", ".ome.zarr"],
    "kind": [*KINDS, {"data", "companion"}, Not("sidecar"), Not({"data"})],
    "include": ["sub-01/*", "*.json", re.compile("ses-1"), "*_meg.ds"],
    "exclude": ["sub-02/*", "*.tsv", re.compile(r"\.zarr$"), "*.meg4"],
}


def _random_filter(rng, depth=0):
    if depth < 2 and rng.random() < .4:
        op = rng.choice("&|~")
        if op == "~":
            return ~_random_filter(rng, depth + 1)
        a, b = _random_filter(rng, depth + 1), _random_filter(rng, depth + 1)
        return a & b if op == "&" else a | b
    kwargs = {
        key: rng.choice(values) for key, values in VALUES.items()
        if rng.random() < .25
    }
    return BidsFilter(**kwargs)


def _random_listing(seed):
    rng = random.Random(seed)
    return sorted({*_random_dataset(rng), *rng.sample(EXTRA, 8)})


def _prefixes(listing):
    """Every folder of the listing, and the partial names of its files."""
    folders, partial = set(), set()
    for path in listing:
        parts = path.split("/")
        for i in range(1, len(parts)):
            folders.add("/".join(parts[:i]))
            entities = parse_name(parts[i].split(".")[0]).entities
            pairs = [f"{k}-{v}" for k, v in entities.items()]
            for n in range(1, len(pairs) + 1):
                # one pair is a folder unless `_` follows; several need none
                start = "_".join(pairs[:n]) + ("_" if n % 2 else "")
                partial.add("/".join([*parts[:i], start]))
    return folders, partial


@pytest.mark.parametrize("seed", range(40))
def test_select_is_matches_on_random_listings(seed):
    rng = random.Random(seed)
    listing = _random_listing(seed)
    for _ in range(25):
        f = _random_filter(rng)
        expected = [p for p in listing if f.matches(p)]
        assert f.select(listing, folders=OPTIONAL_FOLDERS) == expected, f
        # path objects, as strings
        pure = [PureBidsPath(p) for p in listing]
        assert [p.as_posix() for p in f.select(pure, folders=OPTIONAL_FOLDERS)] == (
            expected
        )


@pytest.mark.parametrize("seed", range(40))
def test_could_match_false_means_no_match_below(seed):
    rng = random.Random(seed)
    listing = _random_listing(seed)
    folders, partial = _prefixes(listing)
    for _ in range(25):
        f = _random_filter(rng)
        matched = [p for p in listing if f.matches(p)]
        for prefix in folders:
            if not f.could_match(prefix):
                below = [p for p in matched if p.startswith(prefix + "/")]
                assert not below, (f, prefix, below)
        for prefix in partial:
            if not f.could_match(prefix):
                below = [p for p in matched
                         if p.startswith(prefix.rstrip("_") + "_")]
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


def _write(root, files):
    root = root.with_mode("w")
    for rel in files:
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("{}" if rel.endswith(".json") else "x")


@pytest.mark.parametrize("seed", range(8))
def test_a_walk_is_select_of_the_listing(memory_store, seed):
    rng = random.Random(seed)
    listing = _random_listing(seed)
    root = BidsPath(f"memory://walk{seed}")
    _write(root, listing)
    files = [p for p in root.rglob("*") if p.is_file()]
    for _ in range(8):
        f = _random_filter(rng)
        for options in ({}, {"folders": OPTIONAL_FOLDERS}):
            walked = walk(f, root, **options)
            assert walked == f.select(files, root=root, **options), f


@pytest.mark.anyio
@pytest.mark.parametrize("seed", range(3))
async def test_an_async_walk_is_select_of_the_listing(memory_store, seed):
    rng = random.Random(seed)
    listing = _random_listing(seed)
    root = BidsPath(f"memory://awalk{seed}")
    _write(root, listing)
    files = [p for p in root.rglob("*") if p.is_file()]
    for _ in range(10):
        f = _random_filter(rng)
        walked = await awalk(f, str(root))
        expected = f.select(files, root=root)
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


@pytest.mark.parametrize("pattern", ["*.meg4", "*.res4", "*/0/*",
                                     re.compile(r"\.zattrs$")])
def test_exclude_does_not_cut_into_a_directory_recording(pattern):
    kept = BidsFilter(exclude=pattern).select(DIRECTORIES)
    assert len(_members(kept, MEG_DS)) == 2
    assert len(_members(kept, ZARR)) == 2


@pytest.mark.parametrize("pattern, removed", [
    ("*_meg.ds", MEG_DS), ("*.ome.zarr", ZARR), (re.compile(r"_meg\.ds$"), MEG_DS),
    ("sub-01/micr/*", ZARR),
])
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
    assert BidsFilter(include="*_meg.ds", exclude="*_meg.ds").select(
        DIRECTORIES
    ) == []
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
    for f in (BidsFilter(exclude="*.meg4"), BidsFilter(exclude="*_meg.ds"),
              BidsFilter(exclude="*/.zattrs"), ~BidsFilter(exclude="*_meg.ds")):
        kept = [p.relative_to(root).as_posix() for p in walk(f, root)]
        assert kept == f.select(DIRECTORIES)


# -- options ------------------------------------------------------------------------

def test_associated_comes_with_issue_86():
    for value in (True, {"sidecar"}, "data"):
        with pytest.raises(NotImplementedError, match="#86"):
            BidsFilter(associated=value)
        with pytest.raises(NotImplementedError, match="#86"):
            BidsFilter().select(LISTING, associated=value)
    f = BidsFilter(sub="01", associated=False)
    assert repr(f) == "BidsFilter(sub='01', associated=False)"
    assert f.select(LISTING) == f.select(LISTING, associated=None) == (
        BidsFilter(sub="01").select(LISTING, associated=False)
    )


def test_select_overrides_the_options():
    listing = [*LISTING, "derivatives/prep/sub-01/anat/sub-01_T1w.nii.gz",
               "code/run.py"]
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
    files = {".bidsignore": "*.tsv\n", "dataset_description.json": "{}",
             "sub-01/func/sub-01_task-x_events.tsv": "onset\n"}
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
        "T1w.json", "sub-01/anat/sub-01_T1w.nii.gz",
    ]


def test_select_reads_sidecars_of_strings_under_a_root(tmp_path):
    (tmp_path / "sub-01/func").mkdir(parents=True)
    (tmp_path / "sub-01/func/sub-01_task-x_bold.json").write_text(
        '{"RepetitionTime": 2}'
    )
    (tmp_path / "sub-01/func/sub-01_task-x_bold.nii.gz").write_text("x")
    listing = ["sub-01/func/sub-01_task-x_bold.json",
               "sub-01/func/sub-01_task-x_bold.nii.gz"]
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
    ~BidsFilter(exclude="*.json") | BidsFilter(kind="sidecar") & BidsFilter(sub=1),
]


@pytest.mark.parametrize("f", FILTERS, ids=repr)
@pytest.mark.parametrize("clone", [
    lambda f: pickle.loads(pickle.dumps(f)), copy.deepcopy, copy.copy,
], ids=["pickle", "deepcopy", "copy"])
def test_filters_pickle_and_copy(f, clone):
    g = clone(f)
    assert repr(g) == repr(f)
    for name in LISTING:
        assert g.matches(name) == f.matches(name)
    for prefix in ("sub-01", "sub-02/meg", "code", DS):
        assert g.could_match(prefix) == f.could_match(prefix)


def test_typing_markers_are_presence():
    assert BidsFilter(acq=typing.Any).select(LISTING) == []
    assert BidsFilter(sub=typing.Any, kind="table").select(LISTING) == [
        "sub-01/ses-1/sub-01_ses-1_scans.tsv", "sub-01/sub-01_sessions.tsv",
    ]
