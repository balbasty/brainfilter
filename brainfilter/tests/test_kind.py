"""The lexical kind, recording and inheritance of `PureBidsPath` (#84)."""
import random

import pytest

from brainfilter import PureBidsPath
from brainfilter.filter import _classify
from brainfilter.tests.test_associated import _random_dataset

S = "sub-01/ses-1"
P = "sub-01_ses-1"

KINDS = [
    # data
    (f"{S}/anat/{P}_T1w.nii.gz", "data"),
    (f"{S}/func/{P}_task-x_bold.nii.gz", "data"),
    (f"{S}/func/{P}_task-x_sbref.nii.gz", "data"),
    (f"{S}/perf/{P}_m0scan.nii.gz", "data"),
    (f"{S}/fmap/{P}_magnitude1.nii.gz", "data"),
    (f"{S}/fmap/{P}_magnitude.nii.gz", "data"),
    (f"{S}/fmap/{P}_phasediff.nii.gz", "data"),
    (f"{S}/eeg/{P}_task-x_eeg.vhdr", "data"),
    (f"{S}/eeg/{P}_task-x_eeg.vmrk", "data"),
    (f"{S}/eeg/{P}_task-x_eeg.eeg", "data"),
    (f"{S}/beh/{P}_task-x_beh.tsv", "data"),
    (f"{S}/motion/{P}_task-x_motion.tsv", "data"),
    (f"{S}/pet/{P}_recording-manual_blood.tsv", "data"),
    (f"{S}/meg/{P}_task-x_meg.ds", "data"),
    (f"{S}/meg/{P}_task-x_meg.ds/x.res4", "data"),
    (f"{S}/meg/{P}_task-x_meg.ds/x.json", "data"),
    (f"{S}/micr/{P}_sample-A_BF.ome.zarr/.zattrs", "data"),
    (f"{S}/micr/{P}_sample-A_BF.ome.zarr/0/zarr.json", "data"),
    (f"{S}/meg/{P}_task-x_meg/c,rfDC", "data"),
    # companion
    (f"{S}/func/{P}_task-x_events.tsv", "companion"),
    (f"{S}/func/{P}_task-x_physio.tsv.gz", "companion"),
    (f"{S}/func/{P}_task-x_stim.tsv.gz", "companion"),
    (f"{S}/eeg/{P}_task-x_channels.tsv", "companion"),
    (f"{S}/eeg/{P}_electrodes.tsv", "companion"),
    (f"{S}/eeg/{P}_coordsystem.json", "companion"),
    (f"{S}/perf/{P}_aslcontext.tsv", "companion"),
    (f"{S}/dwi/{P}_dwi.bval", "companion"),
    (f"{S}/dwi/{P}_dwi.bvec", "companion"),
    (f"{S}/eeg/{P}_photo.jpg", "companion"),
    (f"{S}/meg/{P}_headshape.pos", "companion"),
    (f"{S}/meg/{P}_markers.mrk", "companion"),
    (f"{S}/meg/{P}_acq-crosstalk_meg.fif", "companion"),
    ("task-x_events.tsv", "companion"),
    ("dwi.bval", "companion"),
    # sidecar
    (f"{S}/anat/{P}_T1w.json", "sidecar"),
    (f"{S}/func/{P}_task-x_events.json", "sidecar"),
    (f"{S}/eeg/{P}_photo.json", "sidecar"),
    (f"sub-01/{P}_scans.json", "sidecar"),
    ("sub-01/sub-01_sessions.json", "sidecar"),
    ("participants.json", "sidecar"),
    ("samples.json", "sidecar"),
    ("events.json", "sidecar"),
    ("T1w.json", "sidecar"),
    ("task-rest_bold.json", "sidecar"),
    ("phenotype/moca.json", "sidecar"),
    # table
    ("participants.tsv", "table"),
    ("samples.tsv", "table"),
    ("sub-01/sub-01_sessions.tsv", "table"),
    (f"{S}/{P}_scans.tsv", "table"),
    ("phenotype/moca.tsv", "table"),
    # dataset
    ("dataset_description.json", "dataset"),
    ("README", "dataset"),
    ("README.md", "dataset"),
    ("CHANGES", "dataset"),
    ("LICENSE", "dataset"),
    ("CITATION.cff", "dataset"),
    ("sub-01/dataset_description.json", "dataset"),
    # other
    ("code/run.py", "other"),
    ("code/config.json", "other"),
    ("stimuli/movie.mp4", "other"),
    ("derivatives/notes.txt", "other"),
    ("derivatives/x", "other"),
    ("sourcedata/raw.zip", "other"),
    ("models/x_bold.json", "other"),
    (".bidsignore", "other"),
    ("genetic_info.json", "other"),
    ("sub-01_T1w.nii.gz", "other"),
    (f"{S}/anat/notes.txt", "other"),
    (f"{S}/anat/{P}_unknown.tsv", "other"),
    (f"{S}/anat/.DS_Store", "other"),
    ("", "other"),
    # derivative datasets
    ("derivatives/x/sub-01/anat/sub-01_T1w.nii.gz", "data"),
    ("derivatives/x/sub-01/anat/sub-01_desc-brain_mask.nii.gz", "data"),
    ("derivatives/x/sub-01/anat/sub-01_T1w.json", "sidecar"),
    ("derivatives/x/dataset_description.json", "dataset"),
    ("derivatives/x/README.md", "dataset"),
    ("derivatives/x/participants.tsv", "table"),
    ("derivatives/x/code/run.py", "other"),
    ("derivatives/a/derivatives/b/sub-01/anat/sub-01_T1w.nii.gz", "data"),
    ("derivatives/a/derivatives/b/participants.tsv", "table"),
    ("sourcedata/sub-01/anat/sub-01_T1w.nii.gz", "other"),
]


@pytest.mark.parametrize("path, kind", KINDS)
def test_kind(path, kind):
    p = PureBidsPath(path)
    assert p.kind == kind
    assert p.is_metadata == (kind in ("sidecar", "companion"))


def test_nested_dataset_from_its_own_root():
    # A pure path reads its kind relative to its anchor.
    for anchor in ("", "/"):
        root = PureBidsPath(anchor + "sub-01/anat/sub-01_T1w.nii.gz")
        assert root.kind == "data"
        assert PureBidsPath(anchor + "README.md").kind == "dataset"
    nested = PureBidsPath("derivatives/x/sub-01/anat/sub-01_T1w.nii.gz")
    assert nested.kind == "data"
    assert nested.datatype == "anat" and nested.subject == "01"
    # other nested datasets need their dataset_description.json (P4)
    assert PureBidsPath("ds/sub-01/anat/sub-01_T1w.nii.gz").kind == "other"
    desc = PureBidsPath("derivatives/x/dataset_description.json")
    assert desc.kind == "dataset"


@pytest.mark.parametrize("member", ["x.res4", "x.meg4", "sub/y.txt"])
def test_ds_member(member):
    rec = "sub-01/meg/sub-01_task-a_run-1_meg.ds"
    p = PureBidsPath(f"{rec}/{member}")
    assert p.entities == {"sub": "01", "task": "a", "run": "1"}
    assert p.suffix == "meg"
    assert p.datatype == "meg"
    assert p.recording == PureBidsPath(rec)
    assert isinstance(p.recording, PureBidsPath)
    assert p.kind == "data" and not p.is_metadata


@pytest.mark.parametrize("member", [".zattrs", "zarr.json", "0/0/.zarray"])
def test_ome_zarr_member(member):
    rec = "sub-01/micr/sub-01_sample-A_BF.ome.zarr"
    p = PureBidsPath(f"{rec}/{member}")
    assert p.entities == {"sub": "01", "sample": "A"}
    assert p.suffix == "BF"
    assert p.datatype == "micr"
    assert p.recording == PureBidsPath(rec)
    assert p.kind == "data" and not p.is_metadata


def test_recording_of_a_plain_file_is_itself():
    for path in ("sub-01/anat/sub-01_T1w.nii.gz", "README", "/a/b.json"):
        assert PureBidsPath(path).recording == PureBidsPath(path)
    rec = PureBidsPath("sub-01/meg/sub-01_meg.ds")
    assert rec.recording == rec


T1 = "sub-01/anat/sub-01_T1w.nii.gz"


@pytest.mark.parametrize("meta", [
    "T1w.json", "sub-01_T1w.json", "sub-01/sub-01_T1w.json",
    "sub-01/anat/sub-01_T1w.json", "sub-01/anat/T1w.json",
])
def test_applies_to(meta):
    assert PureBidsPath(meta).applies_to(T1)
    assert PureBidsPath(meta).applies_to(PureBidsPath(T1))


@pytest.mark.parametrize("meta", [
    "sub-02_T1w.json", "sub-02/anat/sub-02_T1w.json", "T2w.json",
    "sub-01/func/sub-01_T1w.json", "sub-01_acq-x_T1w.json",
    "sub-01/anat/x/sub-01_T1w.json",
])
def test_does_not_apply_to(meta):
    assert not PureBidsPath(meta).applies_to(T1)


def test_companion_applies_to():
    bold = "sub-01/func/sub-01_task-x_run-1_bold.nii.gz"
    assert PureBidsPath("task-x_events.tsv").applies_to(bold)
    assert PureBidsPath("sub-01/func/sub-01_task-x_events.tsv").applies_to(bold)
    assert not PureBidsPath("task-y_events.tsv").applies_to(bold)


# How the filter's internal classification (`_classify`) maps onto `kind`.
# The filter sorts paths for selection, not by what they are, so several
# kinds share a class; the differences are listed here, for P2.
AGREES = {
    ("data", "data"),
    ("meta", "sidecar"),
    ("keep", "dataset"),
    ("keep", "table"),          # participants.tsv
    ("skip", "other"),
}
DIFFERS = {
    # The filter selects a companion like a data file.
    ("data", "companion"),
    # The filter selects `*_scans.tsv` and `*_sessions.tsv` like data
    # files (companion suffixes).
    ("data", "table"),
    # `.bval`, `.bvec`, and top-level `events.tsv`, `electrodes.tsv` are
    # metadata to the filter.
    ("meta", "companion"),
    # A top-level companion recording (`task-rest_physio.tsv.gz`) is kept
    # whatever the filters.
    ("keep", "companion"),
    # A `dataset_description.json` below the root is a metadata file to
    # the filter.
    ("meta", "dataset"),
}


@pytest.mark.parametrize("seed", range(40))
def test_kind_agrees_with_the_filter(seed):
    for path in _random_dataset(random.Random(seed)):
        cls = _classify(path, frozenset())[0]
        pair = (cls, PureBidsPath(path).kind)
        assert pair in AGREES | DIFFERS, (path, pair)


ANCHORED = [
    ("/data/ds/sub-01/anat/sub-01_T1w.nii.gz", "data"),
    ("/data/ds/sub-01/anat/sub-01_T1w.json", "sidecar"),
    ("/data/ds/sub-01/sub-01_sessions.tsv", "table"),
    ("/data/ds/participants.tsv", "table"),
    ("/data/ds/participants.json", "sidecar"),
    ("/data/ds/dataset_description.json", "dataset"),
    ("/data/ds/README.md", "dataset"),
    ("/data/ds/task-rest_bold.json", "sidecar"),
    ("/data/ds/phenotype/moca.tsv", "table"),
    ("/data/ds/notes.txt", "other"),
    ("/data/ds/derivatives/x/sub-01/anat/sub-01_desc-brain_mask.nii.gz",
     "data"),
    ("/data/ds/derivatives/a/derivatives/b/sub-01/anat/sub-01_T1w.json",
     "sidecar"),
    ("memory://ds/sub-01/anat/sub-01_T1w.nii.gz", "data"),
    ("memory://ds/participants.tsv", "table"),
    ("s3://bucket/ds/sub-01/dwi/sub-01_dwi.bval", "companion"),
    ("s3://bucket/ds/participants.tsv", "table"),
]


@pytest.mark.parametrize("path, kind", ANCHORED)
def test_kind_guesses_the_root_of_anchored_paths(path, kind):
    assert PureBidsPath(path).kind == kind


def test_relative_paths_guess_no_root():
    assert PureBidsPath("sourcedata/sub-01/anat/sub-01_T1w.nii.gz").kind \
        == "other"
    assert PureBidsPath("ds/participants.tsv").kind == "other"


@pytest.mark.parametrize("prefix", ["/data/ds", "memory://ds"])
def test_anchored_directory_recording(prefix):
    rec = f"{prefix}/sub-01/meg/sub-01_task-a_meg.ds"
    p = PureBidsPath(f"{rec}/x.res4")
    assert p.kind == "data" and p.suffix == "meg" and p.datatype == "meg"
    assert p.entities == {"sub": "01", "task": "a"}
    assert p.recording == PureBidsPath(rec)


def test_concrete_path_on_a_dataset(tmp_path):
    from brainfilter import BidsPath

    (tmp_path / "dataset_description.json").write_text("{}")
    anat = tmp_path / "sub-01" / "anat"
    anat.mkdir(parents=True)
    (anat / "sub-01_T1w.nii.gz").write_bytes(b"")
    ds = BidsPath(tmp_path)
    assert (ds / "sub-01/anat/sub-01_T1w.nii.gz").kind == "data"
    assert (ds / "participants.tsv").kind == "table"
    assert (ds / "dataset_description.json").kind == "dataset"
    deriv = ds / "derivatives/x/sub-01/anat/sub-01_T1w.json"
    assert deriv.kind == "sidecar"
