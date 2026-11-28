"""The public lexical API, `brainfilter.names`."""
import pickle
from pathlib import PurePosixPath, PureWindowsPath

import pytest

from brainfilter import PureBidsPath, names

MEG = "sub-01/meg/sub-01_task-a_meg.ds/x.res4"


def test_a_file_in_a_data_directory_parses_as_its_recording():
    p = names.parse_path(MEG)
    assert p.path == MEG
    assert p.entities == {"sub": "01", "task": "a"}
    assert p.suffix == "meg"
    assert p.extension == ".ds"
    assert p.datatype == "meg"
    assert p.item == "sub-01/meg/sub-01_task-a_meg.ds"
    assert p.directory == PurePosixPath("sub-01/meg")
    assert p.has_companions
    assert not p.is_metadata and not p.is_companion
    # a pure path parses its own name only
    assert PureBidsPath(MEG).entities == {}


@pytest.mark.parametrize("path, item", [
    ("sub-01/micr/sub-01_sample-A_BF.ome.zarr/.zattrs",
     "sub-01/micr/sub-01_sample-A_BF.ome.zarr"),
    ("sub-01/meg/sub-01_task-a_meg/c,rfDC", "sub-01/meg/sub-01_task-a_meg"),
    ("sub-01/anat/sub-01_T1w.nii.gz", "sub-01/anat/sub-01_T1w.nii.gz"),
    ("participants.tsv", "participants.tsv"),
])
def test_the_item_is_the_data_file_a_path_belongs_to(path, item):
    assert names.parse_path(path).item == item


@pytest.mark.parametrize("path, metadata, companion, recording", [
    ("sub-01/anat/sub-01_T1w.nii.gz", False, False, True),
    ("sub-01/anat/sub-01_T1w.json", True, False, False),
    ("sub-01/func/sub-01_task-a_events.tsv", True, True, False),
    ("sub-01/func/sub-01_task-a_events.json", True, False, False),
    ("sub-01/func/sub-01_task-a_physio.tsv.gz", False, True, True),
    ("sub-01/eeg/sub-01_photo.jpg", False, True, False),
    ("sub-01/beh/sub-01_task-a_beh.tsv", False, False, True),
    ("sub-01/eeg/sub-01_coordsystem.json", True, True, False),
    ("sub-01/dwi/sub-01_dwi.bval", True, False, False),
])
def test_the_kind_of_a_path(path, metadata, companion, recording):
    p = names.parse_path(path)
    assert (p.is_metadata, p.is_companion, p.has_companions) == (
        metadata, companion, recording
    )


def test_parse_path_takes_strings_and_path_objects():
    rel = "sub-01/anat/sub-01_T1w.nii.gz"
    assert names.parse_path(PurePosixPath(rel)) == names.parse_path(rel)
    assert names.parse_path(PureWindowsPath(rel)) == names.parse_path(rel)
    parsed = names.parse_path(rel)
    assert names.parse_path(parsed) is parsed
    assert pickle.loads(pickle.dumps(parsed)) == parsed


@pytest.mark.parametrize("meta, data, applies", [
    ("T1w.json", "sub-01/anat/sub-01_T1w.nii.gz", True),
    ("sub-01/sub-01_T1w.json", "sub-01/anat/sub-01_T1w.nii.gz", True),
    ("sub-01/anat/sub-01_acq-x_T1w.json", "sub-01/anat/sub-01_T1w.nii.gz",
     False),
    ("sub-02/sub-02_T1w.json", "sub-01/anat/sub-01_T1w.nii.gz", False),
    ("task-rest_events.tsv", "sub-01/func/sub-01_task-rest_bold.nii.gz", True),
    ("sub-01/anat/sub-01_T1w.json", "sub-01/sub-01_T1w.nii.gz", False),
    ("sub-01/func/sub-01_run-1_bold.json",
     "sub-01/func/sub-01_task-a_run-01_bold.nii.gz", True),
])
def test_applies_to_is_bids_inheritance(meta, data, applies):
    assert names.applies_to(meta, data) is applies


def test_a_companions_sidecar_does_not_apply_to_the_recording():
    events = "task-rest_events.json"
    bold = "sub-01/func/sub-01_task-rest_bold.nii.gz"
    assert names.applies_to(events, bold)
    assert not names.applies_to(events, bold, companions=False)


def test_the_constants():
    assert "anat" in names.DATATYPES and "phenotype" not in names.DATATYPES
    assert "run" in names.INDEX_ENTITIES and "sub" not in names.INDEX_ENTITIES
    assert names.OPTIONAL_FOLDERS == ("derivatives", "sourcedata", "code",
                                      "stimuli")
    assert "dataset_description.json" in names.TOP_LEVEL_FILES
