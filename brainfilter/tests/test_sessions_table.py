"""The subject and session tables come along with any kept data file (#72)."""
import pytest

from brainfilter.bidspath import BidsPath
from brainfilter.filter import BidsFilter
from brainfilter.tests.test_filter import _make

TABLES = [
    "dataset_description.json",
    "sub-01/sub-01_sessions.tsv",
    "sub-01/sub-01_sessions.json",
    "sub-01/ses-1/sub-01_ses-1_scans.tsv",
    "sub-01/ses-1/sub-01_ses-1_scans.json",
    "sub-01/ses-1/func/sub-01_ses-1_task-a_bold.nii.gz",
    "sub-01/ses-1/func/sub-01_ses-1_task-a_events.tsv",
    "sub-01/ses-1/func/sub-01_ses-1_task-a_events.json",
    "sub-01/ses-1/anat/sub-01_ses-1_T1w.nii.gz",
    "sub-01/ses-1/eeg/sub-01_ses-1_photo.jpg",
    "sub-01/ses-1/pet/sub-01_ses-1_pet.nii.gz",
    "sub-01/ses-1/pet/sub-01_ses-1_recording-auto_blood.tsv",
    "sub-02/sub-02_sessions.tsv",
    "sub-02/ses-1/sub-02_ses-1_scans.tsv",
    "sub-02/ses-1/anat/sub-02_ses-1_T1w.nii.gz",
]
SESSIONS = {"sub-01/sub-01_sessions.tsv", "sub-01/sub-01_sessions.json"}
SCANS = {"sub-01/ses-1/sub-01_ses-1_scans.tsv",
         "sub-01/ses-1/sub-01_ses-1_scans.json"}


def _kept_tables(f):
    return {p for p in f.select(TABLES) if "_sessions." in p or "_scans." in p}


def test_a_companion_keeps_the_sessions_table_not_the_scans_table():
    f = BidsFilter(sub="01", suffix="events")
    assert _kept_tables(f) == SESSIONS
    assert "sub-01/ses-1/func/sub-01_ses-1_task-a_events.tsv" in f.select(TABLES)


def test_the_scans_table_keeps_the_sessions_table():
    assert _kept_tables(BidsFilter(sub="01", suffix="scans")) == SESSIONS | SCANS


@pytest.mark.parametrize("suffix", ["bold", "T1w", "blood", "pet"])
def test_a_recording_keeps_both_tables(suffix):
    assert _kept_tables(BidsFilter(sub="01", suffix=suffix)) == SESSIONS | SCANS


def test_a_companion_file_keeps_the_sessions_table():
    assert _kept_tables(BidsFilter(suffix="photo")) == SESSIONS


def test_the_sessions_table_alone():
    assert _kept_tables(BidsFilter(sub="01", suffix="sessions")) == SESSIONS


def test_a_subject_with_no_kept_file_keeps_no_table():
    f = BidsFilter(suffix="events")
    assert "sub-02/sub-02_sessions.tsv" not in f.select(TABLES)
    assert _kept_tables(BidsFilter(sub="03")) == set()


def test_exclude_still_removes_the_sessions_table():
    f = BidsFilter(suffix="events", exclude="*_sessions.*")
    assert _kept_tables(f) == set()


def test_walk_keeps_the_tables_as_select_does(tmp_path):
    _make(tmp_path, TABLES)
    root = BidsPath(str(tmp_path))
    for f in (BidsFilter(suffix="events"), BidsFilter(suffix="scans"),
              BidsFilter(suffix="photo", ses="1"), BidsFilter(sub="01", ses="2"),
              BidsFilter(suffix="events") | BidsFilter(sub="02", suffix="T1w")):
        kept = [p.relative_to(root).as_posix() for p in f.walk(root)]
        assert kept == f.select(TABLES)
