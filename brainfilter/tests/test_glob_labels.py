"""Plain strings with glob characters are globs on names, literal on values."""

import pytest

from brainfilter.bidspath import BidsPath
from brainfilter.conditions import Glob, Not, Regex
from brainfilter.filter import BidsFilter
from brainfilter.tests.test_filter_values import _all, _selects, _write

T1 = "sub-01/anat/sub-01_acq-mprage_run-12_T1w.nii.gz"
BOLD = "sub-10/ses-1/func/sub-10_ses-1_task-rest_run-2_bold.json"
EVENTS = "sub-02/func/sub-02_task-rest_events.tsv"
DESC = "dataset_description.json"
NAMES = [T1, BOLD, EVENTS, DESC]


@pytest.mark.parametrize(
    "kwargs, expected",
    [
        ({"sub": "0*"}, {T1, EVENTS}),
        ({"sub": "sub-0*"}, {T1, EVENTS}),
        ({"sub": "?0"}, {BOLD}),
        ({"sub": Not("0*")}, {BOLD, DESC}),
        ({"sub": {"1*", "02"}}, {BOLD, EVENTS}),
        ({"acq": "mp*"}, {T1}),
        ({"acq": {"mp*", "x"}}, {T1}),
        ({"run": "1*"}, {T1}),
        ({"run": {"1*", 2}}, {T1, BOLD}),
        ({"suffix": "T*w"}, {T1}),
        ({"suffix": "[be]*"}, {BOLD, EVENTS}),
        ({"extension": ".nii*"}, {T1}),
        ({"extension": "*s*"}, {BOLD, EVENTS, DESC}),
        ({"datatype": "[af]*"}, {T1, BOLD, EVENTS}),
        ({"datatype": Not("f*")}, {T1, DESC}),
        ({"kind": "d*"}, {T1, DESC}),
        ({"kind": {"s*", "table"}}, {BOLD}),
        ({"task": "r?st"}, {BOLD, EVENTS}),
        ({"ses": "[12]"}, {BOLD}),
        # matched case-sensitively, as BIDS names are
        ({"suffix": "t*w"}, set()),
    ],
)
def test_glob_labels(kwargs, expected):
    f = BidsFilter(**kwargs)
    assert {n for n in NAMES if f.matches(n)} == expected


@pytest.mark.parametrize(
    "kwargs, expected",
    [
        ({"sub": "sub-01"}, {T1}),
        ({"sub": "01"}, {T1}),
        ({"sub": "0"}, set()),
        ({"run": 12}, {T1}),
        ({"run": "012"}, {T1}),
        ({"run": "run-2"}, {BOLD}),
        ({"run": "1"}, set()),
    ],
)
def test_plain_labels_are_unchanged(kwargs, expected):
    f = BidsFilter(**kwargs)
    assert {n for n in NAMES if f.matches(n)} == expected


@pytest.mark.parametrize(
    "f, prefix, could",
    [
        (BidsFilter(sub="0*"), "sub-10", False),
        (BidsFilter(sub="0*"), "sub-01", True),
        (BidsFilter(sub=Not("0*")), "sub-01", False),
        (BidsFilter(sub=Not("0*")), "sub-10", True),
        (BidsFilter(ses="1*"), "sub-01/ses-2", False),
        (BidsFilter(acq="mp*"), "sub-01/anat/sub-01_acq-x_", False),
        (BidsFilter(acq="mp*"), "sub-01/anat/sub-01_acq-mpr_", True),
        (BidsFilter(acq=Not("mp*")), "sub-01/anat/sub-01_acq-mp_", True),
        (BidsFilter(ses=Not("1*")), "sub-01/ses-12", False),
        (BidsFilter(datatype="f*"), "sub-01/anat", False),
        (BidsFilter(datatype="f*"), "sub-01/func", True),
    ],
)
def test_could_match_with_glob_labels(f, prefix, could):
    assert f.could_match(prefix) is could


DATASET = {
    "dataset_description.json": {"Name": "g", "BIDSVersion": "1.10.0"},
    "participants.tsv": "participant_id\tgroup\nsub-01\t*a\nsub-02\tb\n",
    "sub-01/anat/sub-01_T1w.json": {
        "SequenceName": "*tfl3d1_16ns",
        "SeriesDescription": "T1 [ND]",
    },
    "sub-01/anat/sub-01_T1w.nii.gz": b"",
    "sub-02/anat/sub-02_T1w.json": {
        "SequenceName": "xtfl3d1_16ns",
        "SeriesDescription": "T1 N",
    },
    "sub-02/anat/sub-02_T1w.nii.gz": b"",
}


@pytest.fixture
def ds(tmp_path):
    root = BidsPath(str(tmp_path / "g"))
    _write(root, DATASET)
    return root


@pytest.mark.parametrize(
    "kwargs, subjects",
    [
        ({"SequenceName": "*tfl3d1_16ns"}, {"01"}),
        ({"SeriesDescription": "T1 [ND]"}, {"01"}),
        ({"SeriesDescription": "T1 N"}, {"02"}),
        ({"SequenceName": Glob("*tfl3d1_16ns")}, {"01", "02"}),
        ({"SeriesDescription": Glob("T1 [ND]")}, {"02"}),
        ({"SeriesDescription": Regex(r"T1 \[ND\]")}, {"01"}),
        ({"participants": {"group": "*a"}}, {"01"}),
        ({"participants": {"group": Glob("*")}}, {"01", "02"}),
    ],
)
def test_values_stay_literal(ds, kwargs, subjects):
    f = BidsFilter(suffix="T1w", extension=".nii.gz", **kwargs)
    kept = _selects(f, ds)
    assert {p.split("/")[0][4:] for p in kept} == subjects


def test_a_walk_prunes_glob_labels(ds):
    kept = _selects(BidsFilter(sub="0[2]", extension=".nii*"), ds)
    assert kept == ["sub-02/anat/sub-02_T1w.nii.gz"]
    assert _all(ds.with_filter(sub="*1", suffix="T?w").rglob("*.json"), ds) == [
        "sub-01/anat/sub-01_T1w.json"
    ]
