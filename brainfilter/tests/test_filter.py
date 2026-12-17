import re
import typing

import pytest
import typing_extensions

from brainfilter._names import applies_to, parse_path
from brainfilter.bidspath import AsyncBidsPath, BidsPath, PureBidsPath
from brainfilter.conditions import And, Glob, Missing, Not, Or, Regex
from brainfilter.filter import BidsFilter
from brainfilter.tests.conftest import walk

# -- ported from brainspresso tests/test_bids_select.py ------------------------

# Layout modelled on ds000224 (top-level sidecars, sessions, scans)
LISTING = [
    ".bidsignore",
    ".datalad/config",
    ".gitattributes",
    "CHANGES",
    "README",
    "dataset_description.json",
    "participants.json",
    "participants.tsv",
    "T1w.json",
    "T2w.json",
    "magnitude1.json",
    "task-rest_bold.json",
    "task-motor_bold.json",
    "bold_group.html",
    "phenotype/NEO_FFI.tsv",
    "derivatives/surfaces/sub-01/x.gii",
    "sourcedata/raw.zip",
    "sub-01/sub-01_sessions.tsv",
    "sub-01/ses-1/sub-01_ses-1_scans.tsv",
    "sub-01/ses-1/anat/sub-01_ses-1_T1w.nii.gz",
    "sub-01/ses-1/anat/sub-01_ses-1_T2w.nii.gz",
    "sub-01/ses-1/anat/sub-01_ses-1_T2w.json",
    "sub-01/ses-1/fmap/sub-01_ses-1_magnitude1.nii.gz",
    "sub-01/ses-2/sub-01_ses-2_scans.tsv",
    "sub-01/ses-2/func/sub-01_ses-2_task-rest_bold.nii.gz",
    "sub-01/ses-2/func/sub-01_ses-2_task-motor_bold.nii.gz",
    "sub-01/ses-2/func/sub-01_ses-2_task-motor_events.tsv",
    "sub-02/sub-02_sessions.tsv",
    "sub-02/ses-1/anat/sub-02_ses-1_T1w.nii.gz",
    "sub-02/ses-1/dwi/sub-02_ses-1_dwi.nii.gz",
    "sub-02/ses-1/dwi/sub-02_ses-1_dwi.bval",
    "sub-02/ses-1/dwi/sub-02_ses-1_dwi.bvec",
]
ALWAYS = {
    ".bidsignore",
    "CHANGES",
    "README",
    "dataset_description.json",
    "participants.json",
    "participants.tsv",
    "bold_group.html",
    "phenotype/NEO_FFI.tsv",
}


def test_parse_name():
    name = parse_path("sub-01/ses-2/func/sub-01_ses-2_task-rest_bold.nii.gz")
    assert name.entities == {"sub": "01", "ses": "2", "task": "rest"}
    assert name.suffix == "bold"
    assert name.extension == ".nii.gz"
    assert name.datatype == "func"
    assert not name.is_metadata
    top = parse_path("T1w.json")
    assert top.entities == {} and top.suffix == "T1w" and top.is_metadata


def test_select_all_skips_hidden_and_optional_folders():
    kept = set(BidsFilter().select(LISTING))
    assert ".datalad/config" not in kept
    assert ".gitattributes" not in kept
    assert not any(p.startswith(("derivatives/", "sourcedata/")) for p in kept)
    assert ALWAYS <= kept
    # every sidecar applies to some data file
    assert {
        "T1w.json",
        "T2w.json",
        "magnitude1.json",
        "task-rest_bold.json",
        "task-motor_bold.json",
    } <= kept


def test_select_optional_folders():
    kept = set(BidsFilter(folders=["derivatives"]).select(LISTING))
    assert "derivatives/surfaces/sub-01/x.gii" in kept
    assert "sourcedata/raw.zip" not in kept


def test_select_suffix_matches_every_kind_of_file():
    # the images and the sidecar: exactly the names with that suffix
    kept = set(BidsFilter(suffix=["T1w"]).select(LISTING))
    assert kept == {
        "T1w.json",
        "sub-01/ses-1/anat/sub-01_ses-1_T1w.nii.gz",
        "sub-02/ses-1/anat/sub-02_ses-1_T1w.nii.gz",
    }


def test_select_task_includes_matching_sidecars_and_events():
    kept = set(BidsFilter(task=["motor"]).select(LISTING))
    assert "sub-01/ses-2/func/sub-01_ses-2_task-motor_bold.nii.gz" in kept
    assert "sub-01/ses-2/func/sub-01_ses-2_task-motor_events.tsv" in kept
    assert "task-motor_bold.json" in kept
    assert "task-rest_bold.json" not in kept
    assert "sub-01/ses-2/func/sub-01_ses-2_task-rest_bold.nii.gz" not in kept
    assert "T1w.json" not in kept
    assert "sub-01/ses-1/sub-01_ses-1_scans.tsv" not in kept


def test_select_subjects_sessions_datatypes():
    kept = set(BidsFilter(sub=["sub-02"], datatype=["dwi"]).select(LISTING))
    assert kept == {
        "sub-02/ses-1/dwi/sub-02_ses-1_dwi.nii.gz",
        "sub-02/ses-1/dwi/sub-02_ses-1_dwi.bval",
        "sub-02/ses-1/dwi/sub-02_ses-1_dwi.bvec",
    }

    kept = set(BidsFilter(sub=Not(["02"]), ses=["2"]).select(LISTING))
    data = {p for p in kept if p.endswith(".nii.gz")}
    assert data == {
        "sub-01/ses-2/func/sub-01_ses-2_task-rest_bold.nii.gz",
        "sub-01/ses-2/func/sub-01_ses-2_task-motor_bold.nii.gz",
    }


def test_select_globs():
    kept = set(
        BidsFilter(include=["sub-*/ses-1/anat/*"], exclude=["*.html", "README"]).select(
            LISTING
        )
    )
    data = {p for p in kept if p.endswith(".nii.gz")}
    assert data == {
        "sub-01/ses-1/anat/sub-01_ses-1_T1w.nii.gz",
        "sub-01/ses-1/anat/sub-01_ses-1_T2w.nii.gz",
        "sub-02/ses-1/anat/sub-02_ses-1_T1w.nii.gz",
    }
    assert "bold_group.html" not in kept and "README" not in kept
    # every name must match `include`: the sidecar in the folder does
    assert "dataset_description.json" not in kept
    assert "sub-01/ses-1/anat/sub-01_ses-1_T2w.json" in kept
    assert kept == data | {"sub-01/ses-1/anat/sub-01_ses-1_T2w.json"}


def test_unknown_folder():
    with pytest.raises(ValueError):
        BidsFilter(folders=["models"])


# -- brainfilter additions -----------------------------------------------------

NII = {p for p in LISTING if p.endswith(".nii.gz")}


def _data(kept):
    return {p for p in kept if p.endswith(".nii.gz")}


def test_select_is_sorted_and_deduplicated():
    kept = BidsFilter().select(LISTING + LISTING)
    assert kept == sorted(set(kept))


def test_could_match_a_subject():
    f = BidsFilter(sub=Not({"sub-02", "03"}))
    assert f.could_match("sub-01")
    assert not f.could_match("sub-02") and not f.could_match("sub-03")
    assert f.could_match("sub-04")
    assert BidsFilter().could_match("sub-03")


def test_entity_keywords():
    LIST = LISTING + [
        "sub-03/anat/sub-03_acq-mprage_run-1_T1w.nii.gz",
        "sub-03/anat/sub-03_acq-mprage_run-2_T1w.nii.gz",
        "sub-03/anat/sub-03_acq-space_run-1_T1w.nii.gz",
        "sub-03/anat/sub-03_acq-mprage_T1w.json",
    ]
    kept = set(BidsFilter(acq="mprage").select(LIST))
    assert _data(kept) == {
        "sub-03/anat/sub-03_acq-mprage_run-1_T1w.nii.gz",
        "sub-03/anat/sub-03_acq-mprage_run-2_T1w.nii.gz",
    }
    assert "sub-03/anat/sub-03_acq-mprage_T1w.json" in kept
    # a name without `acq` does not match
    assert "T1w.json" not in kept and "T2w.json" not in kept
    # numbers, prefixes, any-of
    kept = set(BidsFilter(acq="acq-mprage", run=[2]).select(LIST))
    assert _data(kept) == {"sub-03/anat/sub-03_acq-mprage_run-2_T1w.nii.gz"}
    # `sub=` is `sub=`; `entities=` takes any key
    assert BidsFilter(sub="02").select(LIST) == BidsFilter(sub="02").select(LIST)
    assert BidsFilter(entities={"acq": "space"}).select(LIST) == (
        BidsFilter(acq="space").select(LIST)
    )
    # a missing entity never matches
    assert not _data(BidsFilter(run="1").select(LISTING))


def test_patterns_as_values():
    kept = BidsFilter(sub=Glob("0*"), task=re.compile("mot.*")).select(LISTING)
    assert _data(kept) == {
        "sub-01/ses-2/func/sub-01_ses-2_task-motor_bold.nii.gz",
    }
    kept = BidsFilter(suffix=["dwi", Regex("T2.*")]).select(LISTING)
    assert _data(kept) == {
        "sub-01/ses-1/anat/sub-01_ses-1_T2w.nii.gz",
        "sub-02/ses-1/dwi/sub-02_ses-1_dwi.nii.gz",
    }
    # a regex must match the whole label, not a part of it
    assert not _data(BidsFilter(task=re.compile("^mot")).select(LISTING))
    assert not _data(BidsFilter(suffix=Regex("T2")).select(LISTING))
    kept = BidsFilter(sub=Not(Glob("*1"))).select(LISTING)
    assert not any(p.startswith("sub-01") for p in kept)


REGEX_LISTING = [
    "sub-1/anat/sub-1_T1w.nii.gz",
    "sub-10/anat/sub-10_T1w.nii.gz",
    "sub-1/ses-pre/func/sub-1_ses-pre_task-rest_bold.nii.gz",
    "sub-1/ses-post/func/sub-1_ses-post_task-restless_bold.nii.gz",
    "sub-1/dwi/sub-1_acq-b1000_dwi.nii.gz",
]


@pytest.mark.parametrize(
    "kwargs, expected",
    [
        ({"sub": re.compile("1")}, {0, 2, 3, 4}),
        ({"sub": Regex("1")}, {0, 2, 3, 4}),
        ({"sub": re.compile("1.*")}, {0, 1, 2, 3, 4}),
        ({"sub": Not(re.compile("1"))}, {1}),
        ({"ses": re.compile("p")}, set()),
        ({"ses": re.compile("p.*")}, {2, 3}),
        ({"task": re.compile("rest")}, {2}),
        ({"suffix": re.compile("T1")}, set()),
        ({"suffix": re.compile("T1w|dwi")}, {0, 1, 4}),
        ({"datatype": re.compile("an")}, set()),
        ({"datatype": re.compile("an.*")}, {0, 1}),
        ({"acq": re.compile("b1")}, set()),
        ({"acq": re.compile(r"b\d+")}, {4}),
        # in any-of conditions too
        ({"task": Or(Regex("rest"), Regex("x"))}, {2}),
        ({"task": And(Regex("rest.*"), Regex(".*less"))}, {3}),
    ],
)
def test_label_regex_is_fullmatch(kwargs, expected):
    kept = BidsFilter(**kwargs).select(REGEX_LISTING)
    assert _data(kept) == {REGEX_LISTING[i] for i in expected}


def test_path_regex_is_search():
    # include/exclude regexes are found anywhere in the relative path
    kept = BidsFilter(include=re.compile("sub-1/")).select(REGEX_LISTING)
    assert _data(kept) == set(REGEX_LISTING) - {REGEX_LISTING[1]}
    kept = BidsFilter(exclude=re.compile("T1w")).select(REGEX_LISTING)
    assert _data(kept) == set(REGEX_LISTING[2:])
    # a glob must still match the whole path
    assert not _data(BidsFilter(include="sub-1").select(REGEX_LISTING))


INDEX_LISTING = [
    "sub-01/anat/sub-01_run-1_T1w.nii.gz",
    "sub-01/anat/sub-01_run-01_T1w.nii.gz",
    "sub-01/anat/sub-01_run-2_T1w.nii.gz",
    "sub-01/anat/sub-01_run-10_T1w.nii.gz",
    "sub-01/func/sub-01_task-x_echo-001_bold.nii.gz",
    "sub-01/func/sub-01_task-x_echo-2_bold.nii.gz",
    "sub-01/func/sub-01_task-01_bold.nii.gz",
]


@pytest.mark.parametrize(
    "kwargs, expected",
    [
        ({"run": 1}, {0, 1}),
        ({"run": "1"}, {0, 1}),
        ({"run": "01"}, {0, 1}),
        ({"run": "run-001"}, {0, 1}),
        ({"run": [2, "10"]}, {2, 3}),
        ({"run": 3}, set()),
        ({"echo": 1}, {4}),
        ({"entities": {"echo": "02"}}, {5}),
        # globs and regexes see the label as written
        ({"run": Glob("0*")}, {1}),
        ({"run": re.compile("1")}, {0}),
        ({"run": re.compile("0?1")}, {0, 1}),
        ({"run": Glob("1*")}, {0, 3}),
        # label entities compare exact strings
        ({"task": "01"}, {6}),
        ({"task": "1"}, set()),
        # ... but an int matches by number on any entity (`task-01` is 1)
        ({"task": 1}, {6}),
        ({"sub": "1"}, set()),
    ],
)
def test_index_entities_compare_by_value(kwargs, expected):
    kept = BidsFilter(**kwargs).select(INDEX_LISTING)
    assert _data(kept) == {INDEX_LISTING[i] for i in expected}


def test_index_entities_from_schema():
    from brainfilter._names import INDEX_ENTITIES, SORTED_ENTITIES

    assert INDEX_ENTITIES == {"chunk", "echo", "flip", "inv", "run", "split"}
    assert INDEX_ENTITIES <= set(SORTED_ENTITIES)


def test_include_exclude_regex():
    kept = set(
        BidsFilter(
            include=re.compile(r"_T1w\."), exclude=[re.compile(r"\.html$"), "*"]
        ).select(LISTING)
    )
    # `exclude` is an ordinary condition: `"*"` removes every name
    assert kept == set()
    kept = set(BidsFilter(include=re.compile(r"_T1w\.")).select(LISTING))
    assert _data(kept) == {
        "sub-01/ses-1/anat/sub-01_ses-1_T1w.nii.gz",
        "sub-02/ses-1/anat/sub-02_ses-1_T1w.nii.gz",
    }


def test_unknown_keyword():
    with pytest.raises(TypeError, match="subs"):
        BidsFilter(subs=["01"])
    with pytest.raises(TypeError, match="as sub and as subject"):
        BidsFilter(sub="01", subject="01")
    with pytest.raises(TypeError, match="as session and as ses"):
        BidsFilter(ses="1", entities={"session": "1"})


def test_long_entity_names_are_aliases():
    assert BidsFilter(subject="01").select(LISTING) == BidsFilter(sub="01").select(
        LISTING
    )
    assert BidsFilter(entities={"acquisition": "x"}).select(LISTING) == (
        BidsFilter(acq="x").select(LISTING)
    )


def test_extension_filter():
    listing = ["sub-01/anat/sub-01_T1w.nii.gz", "sub-01/anat/sub-01_T2w.nii"]
    for value in ("nii.gz", ".nii.gz", {"nii.gz"}, Not("nii")):
        assert BidsFilter(extension=value).select(listing) == listing[:1]
    assert BidsFilter(extension=Glob(".nii*")).select(listing) == listing


def test_not():
    assert Not(Not("a")) == "a"
    assert BidsFilter(sub=Not("01")).could_match("sub-02")
    assert not BidsFilter(sub=Not(Glob("0*"))).could_match("sub-02")
    listing = ["sub-01/anat/sub-01_T1w.nii.gz", "sub-01/anat/sub-01_acq-x_T1w.nii.gz"]
    # a file without the entity passes Not(x) unless x keeps it
    assert BidsFilter(acq=Not("y")).select(listing) == listing
    assert BidsFilter(acq=Not("x")).select(listing) == listing[:1]
    assert BidsFilter(acq=Not(typing_extensions.Never)).select(listing) == listing[1:]
    with pytest.raises(TypeError, match="Not goes around"):
        BidsFilter(acq={Not("x"), "y"})


def test_other_top_level_folders_are_considered():
    # unknown top-level folders are files like any other; the optional ones
    # are ignored unless requested
    listing = ["models/x.json", "README", "./CHANGES", "code/run.py"]
    assert BidsFilter().select(listing) == ["./CHANGES", "README", "models/x.json"]
    assert BidsFilter(folders="code").select(listing) == [
        "./CHANGES",
        "README",
        "code/run.py",
        "models/x.json",
    ]


def test_select_path_objects():
    root = PureBidsPath("ds")
    paths = [root / p for p in LISTING]
    kept = BidsFilter(suffix="T1w").select(paths, root=root)
    assert kept == [root / p for p in BidsFilter(suffix="T1w").select(LISTING)]
    assert all(isinstance(p, PureBidsPath) for p in kept)
    # already relative
    rel = [PureBidsPath(p) for p in LISTING]
    assert [p.as_posix() for p in BidsFilter(task="rest").select(rel)] == (
        BidsFilter(task="rest").select(LISTING)
    )
    # strings under a root
    kept = BidsFilter(task="rest").select([f"ds/{p}" for p in LISTING], root="ds")
    assert kept == [f"ds/{p}" for p in BidsFilter(task="rest").select(LISTING)]


def _make(root, listing):
    if isinstance(root, BidsPath):
        root = root.with_mode("w")
    for rel in listing:
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"")


def test_walk_local(tmp_path):
    _make(tmp_path, LISTING)
    for f in (BidsFilter(), BidsFilter(sub="02"), BidsFilter(folders="derivatives")):
        kept = walk(f, str(tmp_path))
        assert all(isinstance(p, BidsPath) for p in kept)
        root = BidsPath(str(tmp_path))
        assert [p.relative_to(root).as_posix() for p in kept] == (f.select(LISTING))


def test_walk_memory():
    pytest.importorskip("upath")
    root = BidsPath("memory:///brainfilter-walk")
    _make(root, LISTING)
    try:
        f = BidsFilter(datatype="anat")
        kept = walk(f, root)
        assert [p.relative_to(root).as_posix() for p in kept] == (f.select(LISTING))
        assert walk(f, "memory:///brainfilter-walk") == kept
    finally:
        import fsspec

        fsspec.filesystem("memory").rm("/brainfilter-walk", recursive=True)


# -- applies_to ----------------------------------------------------------------


@pytest.mark.parametrize(
    "meta, data, expected",
    [
        ("T1w.json", "sub-01/anat/sub-01_T1w.nii.gz", True),
        ("sub-01/sub-01_T1w.json", "sub-01/anat/sub-01_T1w.nii.gz", True),
        ("sub-01/anat/sub-01_T1w.json", "sub-01/anat/sub-01_T1w.nii.gz", True),
        # not an ancestor directory
        ("sub-02/sub-01_T1w.json", "sub-01/anat/sub-01_T1w.nii.gz", False),
        ("sub-01/anat/x/sub-01_T1w.json", "sub-01/anat/sub-01_T1w.nii.gz", False),
        # entities must be a subset
        ("acq-a_T1w.json", "sub-01/anat/sub-01_acq-b_T1w.nii.gz", False),
        ("sub-01_run-1_T1w.json", "sub-01/anat/sub-01_T1w.nii.gz", False),
        # suffix: same, or a companion
        ("T2w.json", "sub-01/anat/sub-01_T1w.nii.gz", False),
        ("sub-01/sub-01_scans.tsv", "sub-01/anat/sub-01_T1w.nii.gz", True),
        ("task-x_events.tsv", "sub-01/func/sub-01_task-x_bold.nii.gz", True),
        # datatype
        ("sub-01/func/sub-01_T1w.json", "sub-01/anat/sub-01_T1w.nii.gz", False),
    ],
)
def test_applies_to(meta, data, expected):
    assert applies_to(meta, data) is expected
    assert applies_to(PureBidsPath(meta), PureBidsPath(data)) is expected


@pytest.mark.parametrize(
    "meta, data, expected",
    [
        # index entities compare by number, as the filters do
        (
            "sub-01/anat/sub-01_run-1_T1w.json",
            "sub-01/anat/sub-01_run-01_T1w.nii.gz",
            True,
        ),
        ("run-02_T1w.json", "sub-01/anat/sub-01_run-2_T1w.nii.gz", True),
        ("run-1_T1w.json", "sub-01/anat/sub-01_run-10_T1w.nii.gz", False),
        ("task-01_bold.json", "sub-01/func/sub-01_task-1_bold.nii.gz", False),
        # a companion's own space or recording is not on the data file
        (
            "sub-01/eeg/sub-01_space-CapTrak_electrodes.tsv",
            "sub-01/eeg/sub-01_task-x_eeg.edf",
            True,
        ),
        (
            "sub-01/eeg/sub-01_space-CapTrak_coordsystem.json",
            "sub-01/eeg/sub-01_task-x_eeg.edf",
            True,
        ),
        (
            "sub-01/func/sub-01_task-x_recording-cardiac_physio.tsv.gz",
            "sub-01/func/sub-01_task-x_bold.nii.gz",
            True,
        ),
        (
            "sub-01/nirs/sub-01_optodes.tsv",
            "sub-01/nirs/sub-01_task-x_nirs.snirf",
            True,
        ),
        # ... but must agree with one the data file has
        (
            "sub-01/emg/sub-01_recording-a_channels.tsv",
            "sub-01/emg/sub-01_task-x_recording-b_emg.edf",
            False,
        ),
        # ... and only a companion may lack it
        (
            "sub-01/eeg/sub-01_space-CapTrak_eeg.json",
            "sub-01/eeg/sub-01_task-x_eeg.edf",
            False,
        ),
        ("sub-01/anat/sub-01_space-x_T1w.json", "sub-01/anat/sub-01_T1w.nii.gz", False),
        # files inside a directory-shaped data file belong to it
        (
            "sub-01/meg/sub-01_task-x_meg.json",
            "sub-01/meg/sub-01_task-x_meg.ds/BadChannels",
            True,
        ),
        # a photo, a headshape, markers or a blood recording is a companion
        ("sub-01/eeg/sub-01_photo.jpg", "sub-01/eeg/sub-01_task-x_eeg.edf", True),
        (
            "sub-01/emg/sub-01_recording-a_photo.png",
            "sub-01/emg/sub-01_task-x_emg.edf",
            True,
        ),
        (
            "sub-01/eeg/sub-01_acq-NAS_photo.jpg",
            "sub-01/eeg/sub-01_task-x_eeg.edf",
            False,
        ),
        ("sub-01/meg/sub-01_headshape.pos", "sub-01/meg/sub-01_task-x_meg.fif", True),
        (
            "sub-01/meg/sub-01_task-x_space-CapTrak_markers.mrk",
            "sub-01/meg/sub-01_task-x_run-1_meg.fif",
            True,
        ),
        (
            "sub-01/meg/sub-01_task-y_markers.mrk",
            "sub-01/meg/sub-01_task-x_meg.fif",
            False,
        ),
        (
            "sub-01/pet/sub-01_recording-manual_blood.tsv",
            "sub-01/pet/sub-01_pet.nii.gz",
            True,
        ),
        (
            "sub-01/pet/sub-01_trc-a_recording-manual_blood.json",
            "sub-01/pet/sub-01_trc-b_pet.nii.gz",
            False,
        ),
        # a MEG system file, of every MEG recording, whatever its `acq`
        (
            "sub-01/meg/sub-01_acq-crosstalk_meg.fif",
            "sub-01/meg/sub-01_task-x_meg.fif",
            True,
        ),
        (
            "sub-01/meg/sub-01_acq-calibration_meg.dat",
            "sub-01/meg/sub-01_task-x_acq-a_meg.fif",
            True,
        ),
        (
            "sub-01/meg/sub-01_acq-calibration_meg.dat",
            "sub-01/meg/sub-01_task-x_meg.ds/BadChannels",
            True,
        ),
        (
            "sub-01/ses-1/meg/sub-01_ses-1_acq-crosstalk_meg.fif",
            "sub-01/ses-1/meg/sub-01_ses-1_task-x_meg.fif",
            True,
        ),
        (
            "sub-01/ses-1/meg/sub-01_ses-1_acq-crosstalk_meg.fif",
            "sub-01/ses-2/meg/sub-01_ses-2_task-x_meg.fif",
            False,
        ),
        (
            "sub-01/meg/sub-01_acq-crosstalk_meg.fif",
            "sub-02/meg/sub-02_task-x_meg.fif",
            False,
        ),
        (
            "sub-01/meg/sub-01_acq-crosstalk_meg.fif",
            "sub-01/meg/sub-01_task-x_physio.tsv.gz",
            False,
        ),
        (
            "sub-01/meg/sub-01_acq-crosstalk_meg.fif",
            "sub-01/meg/sub-01_acq-calibration_meg.dat",
            False,
        ),
        # ... with the extension the schema gives it, and no task
        (
            "sub-01/meg/sub-01_acq-crosstalk_meg.dat",
            "sub-01/meg/sub-01_task-x_meg.fif",
            False,
        ),
        (
            "sub-01/meg/sub-01_task-x_acq-crosstalk_meg.fif",
            "sub-01/meg/sub-01_task-x_meg.fif",
            False,
        ),
    ],
)
def test_applies_to_index_and_companion_entities(meta, data, expected):
    assert applies_to(meta, data) is expected


def test_closure_compares_index_entities_by_number():
    listing = [
        "dataset_description.json",
        "run-1_T1w.json",
        "sub-01/anat/sub-01_run-01_T1w.nii.gz",
        "sub-02/anat/sub-02_run-1_T1w.nii.gz",
        "sub-01/anat/sub-01_run-1_T1w.json",
    ]
    # `run-1_T1w.json` applies to sub-02 (dropped) and, by number, to sub-01
    assert BidsFilter(sub="01", associated=True).select(listing) == [
        "dataset_description.json",
        "run-1_T1w.json",
        "sub-01/anat/sub-01_run-01_T1w.nii.gz",
        "sub-01/anat/sub-01_run-1_T1w.json",
    ]


# Files from outside imaging: tables that are recordings, companions with
# entities their data lacks, continuous recordings and an events file alone.
OTHER_DATA = [
    "dataset_description.json",
    "sub-01/beh/sub-01_task-x_beh.tsv",
    "sub-01/beh/sub-01_task-x_beh.json",
    "sub-01/motion/sub-01_task-x_tracksys-imu_motion.tsv",
    "sub-01/motion/sub-01_task-x_tracksys-imu_motion.json",
    "sub-01/motion/sub-01_task-x_tracksys-imu_channels.tsv",
    "sub-01/pet/sub-01_pet.nii.gz",
    "sub-01/pet/sub-01_pet.json",
    "sub-01/pet/sub-01_recording-manual_blood.tsv",
    "sub-01/pet/sub-01_recording-manual_blood.json",
    "sub-01/nirs/sub-01_task-x_nirs.snirf",
    "sub-01/nirs/sub-01_optodes.tsv",
    "sub-01/nirs/sub-01_coordsystem.json",
    "sub-01/eeg/sub-01_task-x_eeg.edf",
    "sub-01/eeg/sub-01_task-x_eeg.json",
    "sub-01/eeg/sub-01_task-x_channels.tsv",
    "sub-01/eeg/sub-01_space-CapTrak_electrodes.tsv",
    "sub-01/eeg/sub-01_space-CapTrak_coordsystem.json",
    "sub-01/func/sub-01_task-x_bold.nii.gz",
    "sub-01/func/sub-01_task-x_recording-cardiac_physio.tsv.gz",
    "sub-01/func/sub-01_task-x_recording-cardiac_physio.json",
    "sub-02/beh/sub-02_task-y_events.tsv",
    "sub-02/beh/sub-02_task-y_events.json",
]


def _under(listing, *prefixes):
    return {p for p in listing if p.startswith(prefixes)}


def test_select_all_keeps_non_imaging_data():
    assert BidsFilter().select(OTHER_DATA) == sorted(OTHER_DATA)


@pytest.mark.parametrize(
    "kwargs, prefixes",
    [
        ({"datatype": "beh"}, ("sub-01/beh/", "sub-02/beh/")),
        ({"datatype": "motion"}, ("sub-01/motion/",)),
        ({"datatype": "pet"}, ("sub-01/pet/",)),
        ({"datatype": "nirs"}, ("sub-01/nirs/",)),
        ({"sub": "01", "datatype": "eeg"}, ("sub-01/eeg/",)),
        # electrodes and coordsystem have no `task`
        ({"task": "x", "datatype": "eeg"}, ("sub-01/eeg/sub-01_task-x",)),
        # a recording table is chosen by its own suffix
        ({"suffix": "blood"}, ("sub-01/pet/sub-01_recording-manual_blood",)),
        ({"suffix": "beh"}, ("sub-01/beh/",)),
        # the physio recording and its sidecar, not the bold run
        ({"suffix": "physio"}, ("sub-01/func/sub-01_task-x_recording",)),
        ({"suffix": "bold"}, ("sub-01/func/sub-01_task-x_bold",)),
        ({"recording": "cardiac"}, ("sub-01/func/sub-01_task-x_recording",)),
        # a companion and its JSON sidecar both have its suffix
        ({"suffix": "events"}, ("sub-02/beh/",)),
        (
            {"suffix": "channels"},
            (
                "sub-01/motion/sub-01_task-x_tracksys-imu_ch",
                "sub-01/eeg/sub-01_task-x_channels",
            ),
        ),
        (
            {"suffix": "coordsystem"},
            ("sub-01/nirs/sub-01_coordsystem", "sub-01/eeg/sub-01_space-CapTrak_coord"),
        ),
    ],
)
def test_select_non_imaging_data(kwargs, prefixes):
    assert set(BidsFilter(**kwargs).select(OTHER_DATA)) == (
        _under(OTHER_DATA, *prefixes)
    )


def test_a_companion_with_no_recording_is_matched_on_its_name():
    # `sub-02/beh/*_events.tsv` describes no recording of the listing
    events = _under(OTHER_DATA, "sub-02/")
    assert set(BidsFilter(sub="02").select(OTHER_DATA)) == events
    assert set(BidsFilter(task="y").select(OTHER_DATA)) == events
    assert set(BidsFilter(suffix="events").select(OTHER_DATA)) == events
    assert not set(BidsFilter(task="x").select(OTHER_DATA)) & events
    assert BidsFilter(suffix="T1w").select(OTHER_DATA) == []
    # an entity filter on an entity it lacks rejects it, as any name; its
    # directories name its subject; it needs no dataset root
    desc = ["dataset_description.json"]
    alone = ["sub-03/ses-1/beh/task-z_events.tsv"]
    assert BidsFilter(sub="03", ses="1").select(desc + alone) == alone
    assert BidsFilter(sub="03", run=2).select(desc + alone) == []
    assert BidsFilter(sub="01").select(desc + alone) == []
    assert BidsFilter(ses="2").select(desc + alone) == []
    assert BidsFilter(sub="03").select(alone) == alone


def test_a_sidecar_alone_is_matched_on_its_name():
    # a sidecar that describes no data file of the listing
    desc = ["dataset_description.json"]
    alone = ["sub-03/ses-1/beh/task-z_beh.json"]
    assert BidsFilter(sub="03", ses="1").select(desc + alone) == alone
    # a name without `run` does not match a filter on it
    assert BidsFilter(sub="03", ses="1", run=2).select(desc + alone) == []
    assert BidsFilter(sub="03", run={2, Missing}).select(alone) == alone
    assert BidsFilter(sub="01").select(desc + alone) == []
    assert BidsFilter(ses="2").select(desc + alone) == []
    assert BidsFilter(suffix="beh").select(desc + alone) == alone
    # with or without a dataset root
    assert BidsFilter(sub="03").select(alone) == alone


def test_recording_tables_are_data():
    for path in (
        "sub-01/beh/sub-01_task-x_beh.tsv",
        "sub-01/motion/sub-01_task-x_motion.tsv",
        "sub-01/pet/sub-01_recording-manual_blood.tsv",
    ):
        assert not parse_path(path).is_metadata
        assert not PureBidsPath(path).is_metadata
    for path in (
        "sub-01/beh/sub-01_task-x_beh.json",
        "sub-01/eeg/sub-01_task-x_channels.tsv",
        "sub-01/func/sub-01_task-x_events.tsv",
    ):
        assert parse_path(path).is_metadata
        assert PureBidsPath(path).is_metadata


def test_system_files_need_a_companion():
    meta = "sub-01/meg/sub-01_acq-crosstalk_meg.fif"
    data = "sub-01/meg/sub-01_task-x_meg.fif"
    assert applies_to(meta, data)
    assert not applies_to(meta, data, companions=False)  # not a sidecar


# The files of a MEG session's set-up, a PET image with its blood recordings,
# and a session holding set-up files alone.
SET_UP = [
    "dataset_description.json",
    "sub-01/ses-1/meg/sub-01_ses-1_task-rest_meg.fif",
    "sub-01/ses-1/meg/sub-01_ses-1_task-rest_meg.json",
    "sub-01/ses-1/meg/sub-01_ses-1_task-noise_acq-b_meg.fif",
    "sub-01/ses-1/meg/sub-01_ses-1_acq-calibration_meg.dat",
    "sub-01/ses-1/meg/sub-01_ses-1_acq-crosstalk_meg.fif",
    "sub-01/ses-1/meg/sub-01_ses-1_headshape.pos",
    "sub-01/ses-1/meg/sub-01_ses-1_photo.jpg",
    "sub-01/ses-1/meg/sub-01_ses-1_acq-NAS_photo.jpg",
    "sub-01/ses-1/meg/sub-01_ses-1_acq-b_headshape.pos",
    "sub-01/ses-1/meg/sub-01_ses-1_task-rest_markers.mrk",
    "sub-01/ses-1/meg/sub-01_ses-1_task-rest_channels.tsv",
    "sub-01/ses-2/meg/sub-01_ses-2_acq-crosstalk_meg.fif",
    "sub-01/ses-2/meg/sub-01_ses-2_headshape.pos",
    "sub-01/pet/sub-01_trc-FDG_pet.nii.gz",
    "sub-01/pet/sub-01_trc-FDG_recording-manual_blood.tsv",
    "sub-01/pet/sub-01_trc-FDG_recording-manual_blood.json",
    "sub-01/pet/sub-01_trc-FDG_recording-auto_blood.tsv",
    "sub-01/pet/sub-01_trc-other_recording-auto_blood.tsv",
]
MEG1 = "sub-01/ses-1/meg/sub-01_ses-1_"
MEG2 = "sub-01/ses-2/meg/sub-01_ses-2_"
PET = "sub-01/pet/sub-01_trc-"


def _named(*names):
    return {"dataset_description.json", *names}


SYSTEM = (
    f"{MEG1}acq-calibration_meg.dat",
    f"{MEG1}acq-crosstalk_meg.fif",
    f"{MEG1}headshape.pos",
    f"{MEG1}photo.jpg",
    f"{MEG1}acq-NAS_photo.jpg",
)  # no recording has acq-NAS
NOISE = f"{MEG1}task-noise_acq-b_meg.fif"
ACQ_B = f"{MEG1}acq-b_headshape.pos"  # the noise recording has acq-b
REST = (
    f"{MEG1}task-rest_meg.fif",
    f"{MEG1}task-rest_meg.json",
    f"{MEG1}task-rest_markers.mrk",
    f"{MEG1}task-rest_channels.tsv",
)


@pytest.mark.parametrize(
    "kwargs, expected",
    [
        # the set-up files come along with each recording of the session; the
        # markers and channels of its task too; a headshape whose `acq` one of
        # the recordings has, with that recording alone
        ({"task": "rest", "ses": "1"}, _named(*SYSTEM, *REST)),
        ({"task": "noise", "ses": "1"}, _named(*SYSTEM, NOISE, ACQ_B)),
        ({"suffix": "meg", "ses": "1"}, _named(*SYSTEM, *REST, NOISE, ACQ_B)),
        ({"acq": "b", "ses": "1"}, _named(*SYSTEM, NOISE, ACQ_B)),
        # a companion is a data file too: a filter that names it selects it,
        # and not the recordings it describes
        ({"acq": "calibration", "ses": "1"}, _named(SYSTEM[0])),
        ({"acq": "crosstalk", "ses": "1"}, _named(SYSTEM[1])),
        ({"acq": "NAS"}, _named(f"{MEG1}acq-NAS_photo.jpg")),
        (
            {"suffix": "photo", "ses": "1"},
            _named(
                f"{MEG1}photo.jpg",
                f"{MEG1}acq-NAS_photo.jpg",
            ),
        ),
        (
            {"suffix": "headshape"},
            _named(
                f"{MEG1}headshape.pos",
                ACQ_B,
                f"{MEG2}headshape.pos",
            ),
        ),
        ({"suffix": "markers"}, _named(f"{MEG1}task-rest_markers.mrk")),
        # a session with set-up files alone: judged as data files
        (
            {"ses": "2"},
            _named(
                f"{MEG2}acq-crosstalk_meg.fif",
                f"{MEG2}headshape.pos",
            ),
        ),
        ({"ses": "2", "suffix": "meg"}, _named(f"{MEG2}acq-crosstalk_meg.fif")),
        ({"ses": "2", "acq": "crosstalk"}, _named(f"{MEG2}acq-crosstalk_meg.fif")),
        ({"ses": "2", "acq": typing.Any}, _named(f"{MEG2}acq-crosstalk_meg.fif")),
        # nothing matches, so nothing comes along: not even the dataset's files
        ({"ses": "2", "task": "rest"}, set()),
        # blood recordings come along with their PET image, and are data too
        (
            {"suffix": "pet"},
            _named(
                f"{PET}FDG_pet.nii.gz",
                f"{PET}FDG_recording-manual_blood.tsv",
                f"{PET}FDG_recording-manual_blood.json",
                f"{PET}FDG_recording-auto_blood.tsv",
            ),
        ),
        (
            {"suffix": "blood", "recording": "auto"},
            _named(
                f"{PET}FDG_recording-auto_blood.tsv",
                f"{PET}other_recording-auto_blood.tsv",
            ),
        ),
        ({"trc": "other"}, _named(f"{PET}other_recording-auto_blood.tsv")),
        ({"sub": "02"}, set()),
    ],
)
def test_select_companion_files(kwargs, expected):
    assert set(BidsFilter(**kwargs, associated=True).select(SET_UP)) == expected


@pytest.mark.parametrize(
    "kwargs, expected",
    [
        # the names of the task alone: no set-up file has a `task`
        ({"task": "rest", "ses": "1"}, set(REST)),
        ({"task": "noise", "ses": "1"}, {NOISE}),
        # the system files have the `meg` suffix
        ({"suffix": "meg", "ses": "1"}, {*SYSTEM[:2], NOISE, *REST[:2]}),
        ({"acq": "b", "ses": "1"}, {NOISE, ACQ_B}),
        ({"acq": "calibration", "ses": "1"}, {SYSTEM[0]}),
        ({"acq": "NAS"}, {f"{MEG1}acq-NAS_photo.jpg"}),
        (
            {"suffix": "photo", "ses": "1"},
            {
                f"{MEG1}photo.jpg",
                f"{MEG1}acq-NAS_photo.jpg",
            },
        ),
        (
            {"suffix": "headshape"},
            {
                f"{MEG1}headshape.pos",
                ACQ_B,
                f"{MEG2}headshape.pos",
            },
        ),
        ({"ses": "2"}, {f"{MEG2}acq-crosstalk_meg.fif", f"{MEG2}headshape.pos"}),
        ({"ses": "2", "acq": typing.Any}, {f"{MEG2}acq-crosstalk_meg.fif"}),
        ({"suffix": "pet"}, {f"{PET}FDG_pet.nii.gz"}),
        (
            {"suffix": "blood", "recording": "auto"},
            {
                f"{PET}FDG_recording-auto_blood.tsv",
                f"{PET}other_recording-auto_blood.tsv",
            },
        ),
        ({"trc": "other"}, {f"{PET}other_recording-auto_blood.tsv"}),
        ({"sub": "02"}, set()),
        (
            {"kind": "companion", "ses": "1"},
            {
                *SYSTEM,
                ACQ_B,
                *REST[2:],
            },
        ),
    ],
)
def test_match_companion_files(kwargs, expected):
    assert set(BidsFilter(**kwargs).select(SET_UP)) == expected


def test_walk_companion_files(tmp_path):
    _make(tmp_path, SET_UP)
    root = BidsPath(str(tmp_path))
    for f in (
        BidsFilter(),
        BidsFilter(task="rest"),
        BidsFilter(ses="2"),
        BidsFilter(suffix="pet"),
        BidsFilter(acq="crosstalk"),
        BidsFilter(sub="02"),
        BidsFilter(suffix="photo"),
        BidsFilter(task="noise", ses="1"),
    ):
        kept = [p.relative_to(root).as_posix() for p in walk(f, root)]
        assert kept == f.select(SET_UP)


def test_ignored_companion_files_do_not_come_along(tmp_path):
    # association adds the files a listing considers: not an ignored one
    _make(tmp_path, SET_UP)
    (tmp_path / ".bidsignore").write_text("*_acq-crosstalk_meg.fif\n")
    root = BidsPath(str(tmp_path))
    paths = [root / p for p in [*SET_UP, ".bidsignore"]]
    for f in (
        BidsFilter(task="rest", ses={"1", "2"}, associated=True),
        BidsFilter(ses={"1", "2"}, associated=True),
    ):
        kept = [p.relative_to(root).as_posix() for p in walk(f, root)]
        assert f"{MEG1}acq-calibration_meg.dat" in kept  # with its recording
        assert f"{MEG1}acq-crosstalk_meg.fif" not in kept
        assert f"{MEG2}acq-crosstalk_meg.fif" not in kept
        assert kept == [p.relative_to(root).as_posix() for p in f.select(paths, root)]
    assert f"{MEG2}headshape.pos" in kept  # selected


def test_companion_files_parse_as_such():
    for path in (
        f"{MEG1}acq-crosstalk_meg.fif",
        f"{MEG1}acq-calibration_meg.dat",
        f"{MEG1}photo.jpg",
        f"{MEG1}headshape.pos",
        f"{MEG1}task-rest_markers.mrk",
        "sub-01/micr/sub-01_photo.tif",
    ):
        assert parse_path(path).is_companion_file
        assert not parse_path(path).is_metadata
    for path in (
        f"{MEG1}task-rest_meg.fif",
        f"{MEG1}acq-crosstalk_meg.dat",
        f"{MEG1}task-rest_acq-crosstalk_meg.fif",
        f"{PET}FDG_recording-auto_blood.tsv",
        "sub-01/micr/sub-01_photo.json",  # metadata
        "sub-01/meg/sub-01_task-x_meg.ds/sub-01_photo.jpg",
    ):
        assert not parse_path(path).is_companion_file


# Data files that are directories: CTF MEG, a MEG directory with no
# extension (BTi/4D), OME-Zarr microscopy (hidden-named metadata inside)
DIRECTORY_DATA = [
    "dataset_description.json",
    "sub-01/meg/sub-01_task-x_meg.ds/BadChannels",
    "sub-01/meg/sub-01_task-x_meg.ds/sub-01_task-x_meg.res4",
    "sub-01/meg/sub-01_task-x_meg.ds/sub-01_task-x_meg.meg4",
    "sub-01/meg/sub-01_task-x_meg.json",
    "sub-01/meg/sub-01_task-x_channels.tsv",
    "sub-01/meg/sub-01_coordsystem.json",
    "sub-01/micr/sub-01_sample-A_BF.ome.zarr/.zattrs",
    "sub-01/micr/sub-01_sample-A_BF.ome.zarr/.zgroup",
    "sub-01/micr/sub-01_sample-A_BF.ome.zarr/0/.zarray",
    "sub-01/micr/sub-01_sample-A_BF.ome.zarr/0/0.0",
    "sub-01/micr/sub-01_sample-A_BF.ome.zarr/zarr.json",
    "sub-01/micr/sub-01_sample-A_BF.json",
    "sub-02/meg/sub-02_task-y_meg/config",
    "sub-02/meg/sub-02_task-y_meg/c,rfDC",
    "sub-02/meg/sub-02_task-y_meg.json",
]


def test_select_directory_shaped_data():
    assert BidsFilter().select(DIRECTORY_DATA) == sorted(DIRECTORY_DATA)
    hidden = DIRECTORY_DATA + [
        "sub-01/meg/.cache/x",
        "sub-01/micr/.sub-01_BF.ome.zarr/.zattrs",
    ]
    assert BidsFilter().select(hidden) == sorted(DIRECTORY_DATA)
    assert set(BidsFilter(datatype="meg").select(DIRECTORY_DATA)) == (
        _under(DIRECTORY_DATA, "sub-01/meg/", "sub-02/meg/")
    )
    assert set(BidsFilter(sub="01").select(DIRECTORY_DATA)) == (
        _under(DIRECTORY_DATA, "sub-01/")
    )
    assert set(BidsFilter(task="y").select(DIRECTORY_DATA)) == (
        _under(DIRECTORY_DATA, "sub-02/")
    )
    assert set(BidsFilter(suffix="BF").select(DIRECTORY_DATA)) == (
        _under(DIRECTORY_DATA, "sub-01/micr/")
    )
    # the directory is one item: include matches it, not a file inside
    assert set(BidsFilter(include="*.ds").select(DIRECTORY_DATA)) == (
        _under(DIRECTORY_DATA, "sub-01/meg/sub-01_task-x_meg.ds/")
    )
    # ... and so does exclude: a recording is removed whole or not at all
    kept = BidsFilter(exclude="*.ome.zarr/.zattrs").select(DIRECTORY_DATA)
    assert "sub-01/micr/sub-01_sample-A_BF.ome.zarr/.zattrs" in kept
    kept = BidsFilter(exclude="*.ome.zarr").select(DIRECTORY_DATA)
    assert not _under(kept, "sub-01/micr/sub-01_sample-A_BF.ome.zarr/")


def test_directory_shaped_data_parses_as_the_directory():
    name = parse_path("sub-01/meg/sub-01_task-x_meg.ds/BadChannels")
    assert name.item == "sub-01/meg/sub-01_task-x_meg.ds"
    assert (name.entities, name.suffix, name.extension, name.datatype) == (
        {"sub": "01", "task": "x"},
        "meg",
        ".ds",
        "meg",
    )
    assert not name.is_metadata
    zarr = "sub-01/micr/sub-01_sample-A_BF.ome.zarr/0/.zarray"
    assert parse_path(zarr).datatype == "micr"
    assert not parse_path(zarr.replace("0/.zarray", "zarr.json")).is_metadata
    assert parse_path("sub-02/meg/sub-02_task-y_meg/config").suffix == "meg"
    # a directory with no extension is data only in a datatype directory
    assert parse_path("sub-02/sub-02_task-y_meg/config").item == (
        "sub-02/sub-02_task-y_meg/config"
    )
    p = PureBidsPath("/ds/sub-01/meg/sub-01_task-x_meg.ds/BadChannels")
    assert p.datatype == "meg" and not p.is_metadata
    assert PureBidsPath(f"/ds/{zarr}").datatype == "micr"
    assert PureBidsPath("/ds/sub-01/meg/sub-01_task-x_meg.ds").datatype == "meg"
    # a relative pure path is a name relative to its dataset root
    assert PureBidsPath("sub-01/meg/sub-01_task-x_meg.ds").datatype == "meg"
    assert PureBidsPath("ds/sub-01/meg/sub-01_task-x_meg.ds").datatype is None
    assert PureBidsPath(f"ds/{zarr}").kind == "data"
    # a concrete path is a location, read as its absolute form
    p = BidsPath("ds/sub-01/meg/sub-01_task-x_meg.ds/BadChannels")
    assert p.datatype == "meg" and p.kind == "data" and not p.is_metadata
    assert p.recording == BidsPath("ds/sub-01/meg/sub-01_task-x_meg.ds")
    assert BidsPath(f"ds/{zarr}").datatype == "micr"
    assert BidsPath("ds/sub-01/anat/sub-01_T1w.json").kind == "sidecar"
    assert PureBidsPath("ds/sub-01/anat/sub-01_T1w.json").kind == "other"
    assert AsyncBidsPath("ds/sub-01/anat/sub-01_T1w.json").datatype == "anat"


def test_walk_keeps_hidden_names_inside_data_directories(tmp_path):
    _make(tmp_path, DIRECTORY_DATA + [".git/HEAD", "sub-01/.cache/x"])
    for f in (BidsFilter(), BidsFilter(datatype="micr"), BidsFilter(sub="02")):
        kept = walk(f, str(tmp_path))
        root = BidsPath(str(tmp_path))
        assert [p.relative_to(root).as_posix() for p in kept] == (
            f.select(DIRECTORY_DATA)
        )
    names = {p.name for p in walk(BidsFilter(datatype="micr"), str(tmp_path))}
    assert {".zattrs", ".zgroup", ".zarray", "0.0", "zarr.json"} <= names


def _tree(tmp_path, listing):
    """Every path below `tmp_path` after making `listing`, dirs included."""
    _make(tmp_path, listing)
    return sorted(p.relative_to(tmp_path).as_posix() for p in tmp_path.rglob("*"))


@pytest.mark.parametrize(
    "f",
    [
        BidsFilter(),
        BidsFilter(sub="02"),
        BidsFilter(datatype="anat"),
        BidsFilter(ses="1"),
        BidsFilter(suffix="T1w"),
    ],
)
def test_select_skips_bids_directories(tmp_path, f):
    everything = _tree(tmp_path, LISTING)
    assert "derivatives" in everything and "sub-01/ses-1/anat" in everything
    assert f.select(everything) == f.select(LISTING)


def test_select_skips_top_level_directories():
    dirs = [
        "derivatives",
        "sourcedata",
        "code",
        "stimuli",
        "phenotype",
        "sub-01",
        "sub-02",
        "sub-01/ses-1",
        "sub-01/anat",
        "sub-01/ses-1/anat",
    ]
    assert BidsFilter().select(dirs + ["README"]) == ["README"]
    assert BidsFilter(sub="02").select(dirs) == []
    # a top-level file whose name starts like a subject is still a file
    desc = ["dataset_description.json"]
    assert BidsFilter().select(desc + ["sub-01_T1w.json"]) == desc + ["sub-01_T1w.json"]


def test_label_regex_honours_explicit_full():
    # a regex that does not choose must match the whole label ...
    assert _data(BidsFilter(sub=Regex("1")).select(REGEX_LISTING)) == {
        REGEX_LISTING[i] for i in (0, 2, 3, 4)
    }
    # ... but `full=False` is a search, as asked
    assert _data(BidsFilter(sub=Regex("1", full=False)).select(REGEX_LISTING)) == set(
        REGEX_LISTING
    )
    assert _data(
        BidsFilter(task=Or(Regex("rest", full=False))).select(REGEX_LISTING)
    ) == {REGEX_LISTING[2], REGEX_LISTING[3]}


def test_walk_any_family_root(tmp_path):
    from brainfilter.bidspath import AsyncBidsPath

    _make(tmp_path, LISTING)
    f = BidsFilter(sub="01")
    expected = walk(f, str(tmp_path))
    for root in (AsyncBidsPath(str(tmp_path)), PureBidsPath(str(tmp_path))):
        kept = walk(f, root)
        assert kept == expected
        assert all(isinstance(p, BidsPath) for p in kept)


INT_LISTING = [
    "sub-1/anat/sub-1_T1w.nii.gz",
    "sub-01/anat/sub-01_T1w.nii.gz",
    "sub-001/ses-02/anat/sub-001_ses-02_acq-003_T1w.nii.gz",
    "sub-1a/ses-2/anat/sub-1a_ses-2_acq-3_T1w.nii.gz",
    "sub-2/ses-2a/anat/sub-2_ses-2a_acq-3b_T1w.nii.gz",
]


@pytest.mark.parametrize(
    "kwargs, expected",
    [
        # an int matches any all-digit label equal to it, on any entity
        ({"sub": 1}, {0, 1, 2}),
        ({"sub": 1}, {0, 1, 2}),
        ({"ses": 2}, {2, 3}),
        ({"ses": 2}, {2, 3}),
        ({"acq": 3}, {2, 3}),
        ({"entities": {"acq": 3}}, {2, 3}),
        ({"sub": [1, 2]}, {0, 1, 2, 4}),
        ({"sub": Not(1)}, {3, 4}),
        # a string on a label entity is exact text
        ({"sub": "1"}, {0}),
        ({"sub": "01"}, {1}),
        ({"sub": "sub-001"}, {2}),
        ({"ses": "2"}, {3}),
        ({"acq": "3"}, {3}),
        ({"sub": ["1", 2]}, {0, 4}),
        # a bool is not a number
        ({"sub": True}, set()),
    ],
)
def test_int_values_match_by_number_on_any_entity(kwargs, expected):
    kept = BidsFilter(**kwargs).select(INT_LISTING)
    assert _data(kept) == {INT_LISTING[i] for i in expected}


def test_int_subject_in_could_match():
    assert BidsFilter(sub=1).could_match("sub-001")
    assert not BidsFilter(sub="1").could_match("sub-001")
    assert not BidsFilter(sub=1).could_match("sub-1a")


class _WindowsLikePath:
    """A path object whose `str` uses backslashes, as on Windows."""

    def __init__(self, posix):
        self.posix = posix

    def __str__(self):
        return self.posix.replace("/", "\\")

    def as_posix(self):
        return self.posix


def test_parse_path_reads_a_path_object_in_its_slash_form():
    parsed = parse_path(_WindowsLikePath("sub-01/anat/sub-01_T1w.nii.gz"))
    assert parsed.path == "sub-01/anat/sub-01_T1w.nii.gz"
    assert parsed.datatype == "anat"
    assert applies_to(
        _WindowsLikePath("sub-01/sub-01_T1w.json"),
        _WindowsLikePath("sub-01/anat/sub-01_T1w.nii.gz"),
    )
