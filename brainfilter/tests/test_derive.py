"""`path.derive(...)`: the path of a file derived from another."""

from __future__ import annotations

import pytest

from brainfilter import AsyncBidsPath, BidsPath, PureBidsPath
from brainfilter import filetypes as T
from brainfilter.bidspath import BidsNameError

T1W = "ds/sub-01/ses-1/anat/sub-01_ses-1_acq-mprage_T1w.nii.gz"
BOLD = "ds/sub-01/func/sub-01_task-rest_bold.nii.gz"


@pytest.mark.parametrize(
    "source, args, kwargs, expected",
    [
        # In another dataset, in the same subject, session and datatype folders.
        (
            T1W,
            ("ds/derivatives/seg",),
            {"desc": "brain", "suffix": "dseg"},
            "ds/derivatives/seg/sub-01/ses-1/anat/"
            "sub-01_ses-1_acq-mprage_desc-brain_dseg.nii.gz",
        ),
        # In the same dataset by default.
        (
            T1W,
            (),
            {"desc": "brain", "suffix": "mask"},
            "ds/sub-01/ses-1/anat/sub-01_ses-1_acq-mprage_desc-brain_mask.nii.gz",
        ),
        # Entities set, removed, in canonical order; the subject moves.
        (
            T1W,
            (),
            {"acq": None, "run": 2, "sub": "02"},
            "ds/sub-02/ses-1/anat/sub-02_ses-1_run-2_T1w.nii.gz",
        ),
        (
            BOLD,
            ("fmriprep",),
            {"desc": "preproc", "space": "MNI152NLin2009cAsym"},
            "fmriprep/sub-01/func/"
            "sub-01_task-rest_space-MNI152NLin2009cAsym_desc-preproc_bold.nii.gz",
        ),
        # Suffix and extension.
        (
            BOLD,
            ("fmriprep",),
            {
                "desc": "confounds",
                "suffix": "timeseries",
                "extension": ".tsv",
            },
            "fmriprep/sub-01/func/sub-01_task-rest_desc-confounds_timeseries.tsv",
        ),
        (
            BOLD,
            ("fmriprep",),
            {
                "from": "boldref",
                "to": "T1w",
                "mode": "image",
                "suffix": "xfm",
                "extension": ".txt",
            },
            "fmriprep/sub-01/func/"
            "sub-01_task-rest_from-boldref_to-T1w_mode-image_xfm.txt",
        ),
        # A suffix brainfilter does not know stays in the datatype folder.
        (
            T1W,
            (),
            {"suffix": "foo"},
            "ds/sub-01/ses-1/anat/sub-01_ses-1_acq-mprage_foo.nii.gz",
        ),
        # ... unless another one is given.
        (
            T1W,
            ("out",),
            {"suffix": "foo", "datatype": "func"},
            "out/sub-01/ses-1/func/sub-01_ses-1_acq-mprage_foo.nii.gz",
        ),
        # A suffix of another datatype goes to its folder; a table to its level.
        (
            T1W,
            (),
            {"suffix": "bold", "task": "rest", "acq": None},
            "ds/sub-01/ses-1/func/sub-01_ses-1_task-rest_bold.nii.gz",
        ),
        (
            T1W,
            (),
            {"suffix": "scans", "extension": ".tsv", "acq": None},
            "ds/sub-01/ses-1/sub-01_ses-1_scans.tsv",
        ),
        # A file at the top of the dataset stays there.
        (
            "ds/task-rest_bold.json",
            ("out",),
            {"desc": "x"},
            "out/task-rest_desc-x_bold.json",
        ),
        # Nothing to change: the same file, in another dataset.
        (
            T1W,
            ("copy",),
            {},
            "copy/sub-01/ses-1/anat/sub-01_ses-1_acq-mprage_T1w.nii.gz",
        ),
    ],
)
def test_derive(source, args, kwargs, expected):
    derived = PureBidsPath(source).derive(*args, **kwargs)
    assert derived.as_posix() == expected
    assert type(derived) is type(PureBidsPath(expected))


def test_derive_gets_the_class_of_its_name():
    t1w = PureBidsPath(T1W)
    assert type(t1w.derive(suffix="dwi", acq=None)) is T.PureBidsDwiFile
    assert type(t1w.derive(extension=".json")) is T.PureBidsSidecarFile
    assert type(t1w.derive(suffix="foo")) is PureBidsPath


def test_derive_keeps_the_family_mode_and_filter(memory_store):
    t1w = BidsPath("memory://ds/sub-01/anat/sub-01_T1w.nii.gz", mode="w")
    t1w = t1w.with_filter(sub="01")
    derived = t1w.derive(desc="brain", suffix="mask")
    assert derived.mode == "w"
    assert derived.filter == t1w.filter
    assert str(derived) == "memory://ds/sub-01/anat/sub-01_desc-brain_mask.nii.gz"
    # A string is opened in the family, with the mode, without the filter.
    other = t1w.derive("memory://seg", desc="brain", suffix="mask")
    assert isinstance(other, BidsPath)
    assert other.mode == "w"
    assert other.filter is None
    assert str(other) == "memory://seg/sub-01/anat/sub-01_desc-brain_mask.nii.gz"
    # A path is used as it is.
    seg = BidsPath("memory://seg", mode="r")
    assert t1w.derive(seg, suffix="mask").mode == "r"
    # The async family too.
    aderived = AsyncBidsPath(t1w).derive(desc="brain", suffix="mask")
    assert isinstance(aderived, AsyncBidsPath)
    assert str(aderived) == str(derived)


@pytest.fixture
def memory_store():
    pytest.importorskip("upath")
    from fsspec.implementations.memory import MemoryFileSystem

    MemoryFileSystem.store.clear()
    MemoryFileSystem.pseudo_dirs[:] = [""]


@pytest.mark.parametrize(
    "source, kwargs, message",
    [
        ("ds/README", {}, "not the BIDS name of a file"),
        ("ds/sub-01/anat", {}, "not the BIDS name of a file"),
        ("ds/sub-01", {}, "not the BIDS name of a file"),
        (T1W, {"datatype": "func", "suffix": "T2w"}, "belongs in anat"),
        (T1W, {"datatype": "nope"}, "datatype directory"),
    ],
)
def test_derive_refuses(source, kwargs, message):
    with pytest.raises(BidsNameError, match=message):
        PureBidsPath(source).derive(**kwargs)


@pytest.mark.parametrize(
    "kwargs",
    [
        {"suffix": "a_b"},
        {"extension": "json"},
        {"acq": "a_b"},
    ],
)
def test_derive_refuses_invalid_parts(kwargs):
    with pytest.raises(ValueError, match="invalid"):
        PureBidsPath(T1W).derive(**kwargs)
