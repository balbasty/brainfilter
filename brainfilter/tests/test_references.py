"""A path's dataset, and the references between files: BIDS URIs, DatasetLinks."""

from __future__ import annotations

import json

import pytest

from brainfilter import AsyncBidsPath, BidsFilter, BidsPath
from brainfilter._references import parse_bids_uri

T1W = "sub-01/anat/sub-01_T1w.nii.gz"
BOLD = "sub-01/ses-1/func/sub-01_ses-1_task-rest_bold.nii.gz"
FMAP = "sub-01/ses-1/fmap/sub-01_ses-1_phasediff.nii.gz"
SEG = "sub-01/anat/sub-01_desc-brain_dseg.nii.gz"


def _description(**fields):
    return json.dumps({"Name": "x", "BIDSVersion": "1.11.2", **fields})


def _populate(top, links=None, other_links=None):
    """A raw dataset `raw/`, a derivative `raw/derivatives/seg/`, and a
    third dataset `other/` that no folder above holds.

    `links` are the DatasetLinks of the derivative.
    """
    top = BidsPath(top, mode="w")
    raw = top / "raw"
    raw.mkdir(parents=True, exist_ok=True)
    (raw / "dataset_description.json").write_text(_description())
    for rel in (T1W, BOLD, FMAP):
        target = raw / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b"")
    seg = raw / "derivatives" / "seg"
    seg.mkdir(parents=True, exist_ok=True)
    (seg / "dataset_description.json").write_text(
        _description(
            DatasetType="derivative",
            DatasetLinks=links or {},
        )
    )
    (seg / SEG).parent.mkdir(parents=True, exist_ok=True)
    (seg / SEG).write_bytes(b"")
    other = top / "other"
    other.mkdir(parents=True, exist_ok=True)
    (other / "dataset_description.json").write_text(
        _description(**({"DatasetLinks": other_links} if other_links else {}))
    )
    return raw.with_mode("r"), seg.with_mode("r"), other.with_mode("r")


@pytest.fixture
def memory_store():
    pytest.importorskip("upath")
    from fsspec.implementations.memory import MemoryFileSystem

    MemoryFileSystem.store.clear()
    MemoryFileSystem.pseudo_dirs[:] = [""]


@pytest.fixture
def loose(memory_store):
    """A folder in no dataset (in memory: a local folder could be below one)."""
    loose = BidsPath("memory://loose", mode="w")
    (loose / "sub-01" / "anat").mkdir(parents=True)
    return loose


@pytest.fixture(params=["local", "memory"])
def top(request, tmp_path):
    if request.param == "memory":
        request.getfixturevalue("memory_store")
        return "memory://refs"
    return str(tmp_path / "refs")


# -- parsing --------------------------------------------------------------------


def test_parse_bids_uri():
    assert parse_bids_uri("bids::sub-01/anat/x.nii.gz") == ("", "sub-01/anat/x.nii.gz")
    assert parse_bids_uri("bids:raw:sub-01/./anat//x") == ("raw", "sub-01/anat/x")
    assert parse_bids_uri("sub-01/anat/x.nii.gz") is None
    assert parse_bids_uri("https://example.org/x") is None


@pytest.mark.parametrize(
    "bad",
    [
        "bids:sub-01/x",
        "bids::",
        "bids::/sub-01/x",
        "bids::../x",
        "bids:raw:sub-01/../../x",
    ],
)
def test_parse_bids_uri_refuses(bad):
    with pytest.raises(ValueError, match="BIDS URI"):
        parse_bids_uri(bad)


# -- dataset ------------------------------------------------------------------


def test_dataset(top):
    raw, seg, other = _populate(top)
    assert (raw / T1W).dataset == raw
    assert (raw / BOLD).parent.dataset == raw
    assert raw.dataset == raw  # itself
    assert (raw / "dataset_description.json").dataset == raw
    assert (seg / SEG).dataset == seg  # nearest
    assert (other / "x.txt").dataset == other


def test_dataset_of_a_pipeline_folder_without_description(top):
    raw, _, _ = _populate(top)
    bare = raw.with_mode("w") / "derivatives" / "bare"
    (bare / "sub-01").mkdir(parents=True)
    assert (
        raw / "derivatives" / "bare" / "sub-01"
    ).dataset == raw / "derivatives" / "bare"


def test_no_dataset(loose):
    assert (loose / T1W).dataset is None


def test_dataset_keeps_mode_and_filter(top):
    raw, _, _ = _populate(top)
    path = (raw / T1W).with_mode("w").with_filter(BidsFilter(sub="01"))
    dataset = path.dataset
    assert dataset.mode == "w"
    assert dataset.filter == path.filter


def test_dataset_counts_a_description_written_in_a_block(loose):
    ds = loose
    assert (ds / T1W).dataset is None
    with ds:
        ds["dataset_description.json"] = {"Name": "x", "BIDSVersion": "1.11.2"}
        assert (ds / T1W).dataset == ds


# -- locate -------------------------------------------------------------------


def test_locate_a_bids_uri_in_its_own_dataset(top):
    raw, seg, _ = _populate(top)
    fmap = raw / FMAP
    assert fmap.locate(f"bids::{BOLD}") == raw / BOLD
    assert (seg / SEG).locate(f"bids::{SEG}") == seg / SEG


@pytest.mark.parametrize(
    "base,reference,expected",
    [
        ("dataset", BOLD, BOLD),
        ("subject", "ses-1/func/sub-01_ses-1_task-rest_bold.nii.gz", BOLD),
        (
            "file",
            "sub-01_ses-1_phasediff.json",
            "sub-01/ses-1/fmap/sub-01_ses-1_phasediff.json",
        ),
    ],
)
def test_locate_a_legacy_path(top, base, reference, expected):
    raw, _, _ = _populate(top)
    assert (raw / FMAP).locate(reference, base=base) == raw / expected


def test_locate_keeps_mode_and_filter(top):
    raw, _, _ = _populate(top)
    fmap = (raw / FMAP).with_mode("w").with_filter(BidsFilter(sub="01"))
    bold = fmap.locate(f"bids::{BOLD}")
    assert bold.mode == "w"
    assert bold.filter == fmap.filter


def test_locate_through_a_relative_link(top):
    raw, seg, _ = _populate(top, links={"raw": "../.."})
    assert (seg / SEG).locate(f"bids:raw:{T1W}") == raw / T1W


def test_locate_through_a_link_with_a_scheme(top, tmp_path):
    raw, _, _ = _populate(top)
    location = (
        "memory://refs/raw"
        if top.startswith("memory://")
        else (tmp_path / "refs" / "raw").as_uri()
    )
    _, seg, _ = _populate(top, links={"raw": location})
    found = (seg / SEG).with_filter(BidsFilter(sub="01")).locate(f"bids:raw:{T1W}")
    assert found == raw / T1W
    assert found.filter is None  # another dataset: no filter


def test_locate_through_an_absolute_link(tmp_path):
    raw, seg, _ = _populate(
        str(tmp_path / "refs"), links={"raw": str(tmp_path / "refs" / "raw")}
    )
    assert (seg / SEG).locate(f"bids:raw:{T1W}") == raw / T1W


def test_locate_refuses(top):
    raw, seg, _ = _populate(top, links={"raw": "../.."})
    with pytest.raises(ValueError, match="do not name 'derivs'.*'raw'"):
        (seg / SEG).locate(f"bids:derivs:{T1W}")
    with pytest.raises(ValueError, match="stays inside it"):
        (raw / FMAP).locate("../../x.nii.gz", base="subject")
    with pytest.raises(ValueError, match="base must be one of"):
        (raw / FMAP).locate(BOLD, base="session")
    with pytest.raises(ValueError, match="no sub-<label> folder"):
        (raw / "README").locate("anat/x.nii.gz", base="subject")


def test_locate_outside_every_dataset(loose):
    path = loose / T1W
    assert path.locate("x.json", base="file") == path.parent / "x.json"
    with pytest.raises(ValueError, match="in no dataset"):
        path.locate(f"bids::{T1W}")
    with pytest.raises(ValueError, match="in no dataset"):
        path.locate("anat/x.nii.gz", base="subject")


def test_locate_reads_links_written_in_a_block(top):
    raw, seg, _ = _populate(top)
    seg = seg.with_mode("w")
    with seg:
        seg["dataset_description.json"]["DatasetLinks"] = {"raw": "../.."}
        assert (seg / SEG).locate(f"bids:raw:{T1W}") == raw / T1W


# -- as_bids_uri --------------------------------------------------------------


def test_as_bids_uri(top):
    raw, seg, _ = _populate(top)
    assert (raw / T1W).as_bids_uri() == f"bids::{T1W}"
    assert (seg / SEG).as_bids_uri() == f"bids::{SEG}"
    assert (raw / T1W).as_bids_uri(relative_to=raw / BOLD) == f"bids::{T1W}"


def test_as_bids_uri_from_a_linked_dataset(top):
    raw, seg, _ = _populate(top, links={"raw": "../.."})
    uri = (raw / T1W).as_bids_uri(relative_to=seg / SEG)
    assert uri == f"bids:raw:{T1W}"
    assert (seg / SEG).locate(uri) == raw / T1W
    assert (raw / T1W).as_bids_uri(relative_to=seg) == uri
    assert (raw / T1W).as_bids_uri(relative_to=str(seg)) == uri


def test_as_bids_uri_refuses(top, loose):
    raw, seg, other = _populate(top, links={"raw": "../.."})
    with pytest.raises(ValueError, match="none of its DatasetLinks"):
        (raw / T1W).as_bids_uri(relative_to=other)
    with pytest.raises(ValueError, match="root of its dataset"):
        raw.as_bids_uri()
    with pytest.raises(ValueError, match="in no dataset"):
        (loose / T1W).as_bids_uri()


# -- async ----------------------------------------------------------------------


@pytest.mark.anyio
async def test_async_family(top):
    raw, seg, _ = _populate(top, links={"raw": "../.."})
    araw, aseg = AsyncBidsPath(raw), AsyncBidsPath(seg)
    assert await (araw / T1W).dataset == araw
    assert await (aseg / SEG).dataset == aseg
    uri = await (araw / T1W).as_bids_uri(relative_to=aseg)
    assert uri == f"bids:raw:{T1W}"
    assert await (aseg / SEG).locate(uri) == araw / T1W
    assert (
        await (araw / FMAP).locate(
            "ses-1/func/sub-01_ses-1_task-rest_bold.nii.gz", base="subject"
        )
        == araw / BOLD
    )
    with pytest.raises(ValueError, match="do not name"):
        await (aseg / SEG).locate(f"bids:x:{T1W}")
