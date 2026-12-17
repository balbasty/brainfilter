"""The links between files, both ways: `references` and `referenced_by`."""

from __future__ import annotations

import json

import pytest

from brainfilter import AsyncBidsPath, BidsPath
from brainfilter._references import FIELDS, search_referenced_by

BOLD = "sub-01/func/sub-01_task-rest_bold.nii.gz"
BOLD2 = "sub-01/func/sub-01_task-nback_bold.nii.gz"
T1W = "sub-01/anat/sub-01_T1w.nii.gz"
T1W2 = "sub-02/anat/sub-02_T1w.nii.gz"
PHASEDIFF = "sub-01/fmap/sub-01_phasediff.nii.gz"
EPI = "sub-01/fmap/sub-01_dir-AP_epi.nii.gz"
ASL = "sub-01/perf/sub-01_asl.nii.gz"
M0 = "sub-01/perf/sub-01_m0scan.nii.gz"
MEG = "sub-01/meg/sub-01_task-rest_meg.fif"
EMPTY = "sub-emptyroom/ses-20200101/meg/sub-emptyroom_ses-20200101_task-noise_meg.fif"
MEG_COORDS = "sub-01/meg/sub-01_coordsystem.json"
HEADSHAPE = "sub-01/meg/sub-01_headshape.pos"
IEEG_COORDS = "sub-01/ieeg/sub-01_space-ACPC_coordsystem.json"
MRS = "sub-01/mrs/sub-01_svs.nii.gz"
MRSREF = "sub-01/mrs/sub-01_mrsref.nii.gz"
DSEG = "sub-01/anat/sub-01_desc-brain_dseg.nii.gz"
MASK = "sub-01/anat/sub-01_desc-brain_mask.nii.gz"


def _description(**fields):
    return json.dumps({"Name": "x", "BIDSVersion": "1.11.2", **fields})


def _write(root, files):
    """Write `{relative path: content}` below `root`: a dict is JSON."""
    for rel, content in files.items():
        target = root / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, dict):
            target.write_text(json.dumps(content))
        elif isinstance(content, str):
            target.write_text(content)
        else:
            target.write_bytes(b"")


@pytest.fixture
def memory_store():
    pytest.importorskip("upath")
    from fsspec.implementations.memory import MemoryFileSystem

    MemoryFileSystem.store.clear()
    MemoryFileSystem.pseudo_dirs[:] = [""]


@pytest.fixture(params=["local", "memory"])
def top(request, tmp_path):
    if request.param == "memory":
        request.getfixturevalue("memory_store")
        return BidsPath("memory://links", mode="w")
    return BidsPath(str(tmp_path / "links"), mode="w")


@pytest.fixture
def raw(top):
    """A raw dataset whose sidecars name other files, in both forms."""
    raw = top / "raw"
    _write(
        raw,
        {
            "dataset_description.json": _description(),
            "README": "x",
            BOLD: None,
            BOLD2: None,
            T1W: None,
            T1W2: None,
            ASL: None,
            PHASEDIFF: None,
            EPI: None,
            M0: None,
            MEG: None,
            EMPTY: None,
            HEADSHAPE: None,
            MRS: None,
            MRSREF: None,
            # A fieldmap: one legacy entry, one BIDS URI, one of each for the
            # same file (once), and one that names no file of a dataset.
            PHASEDIFF.replace(".nii.gz", ".json"): {
                "IntendedFor": [
                    "func/sub-01_task-rest_bold.nii.gz",
                    f"bids::{BOLD2}",
                    f"bids::{BOLD}",
                    "https://example.org/x.nii.gz",
                ]
            },
            # By B0FieldIdentifier, not IntendedFor: not a reference.
            EPI.replace(".nii.gz", ".json"): {"B0FieldIdentifier": "pepolar"},
            "sub-01/func/sub-01_task-rest_bold.json": {"B0FieldSource": "pepolar"},
            M0.replace(".nii.gz", ".json"): {"IntendedFor": "perf/sub-01_asl.nii.gz"},
            MEG.replace(".fif", ".json"): {
                "AssociatedEmptyRoom": EMPTY,
                "DigitizedHeadPoints": True,
            },
            MEG_COORDS: {
                "DigitizedHeadPoints": "sub-01_headshape.pos",
                "IntendedFor": f"bids::{T1W}",
            },
            IEEG_COORDS: {"IntendedFor": T1W},
            MRS.replace(".nii.gz", ".json"): {
                "AnatomicalImage": f"bids::{T1W}",
                # Legacy forms are not allowed here: left out.
                "ReferenceSignal": ["mrs/sub-01_mrsref.nii.gz", f"bids::{MRSREF}"],
            },
        },
    )
    return raw.with_mode("r")


@pytest.fixture
def seg(raw):
    """A derivative dataset in `raw/derivatives/`, linked to it."""
    seg = raw.with_mode("w") / "derivatives" / "seg"
    _write(
        seg,
        {
            "dataset_description.json": _description(
                DatasetType="derivative",
                DatasetLinks={"raw": "../.."},
            ),
            DSEG: None,
            MASK: None,
            DSEG.replace(".nii.gz", ".json"): {
                "Sources": [f"bids:raw:{T1W}", "bids:unknown:x.nii.gz"],
                "RawSources": [T1W],
                "SpatialReference": "orig",
            },
            MASK.replace(".nii.gz", ".json"): {
                "Sources": [f"bids::{DSEG}"],
                "BasedOn": "anat/sub-01_desc-brain_dseg.nii.gz",
                "SpatialReference": {
                    "volume": f"bids:raw:{T1W}",
                    "surface": "https://templateflow.org/tpl.gii",
                    "orig": "orig",
                },
            },
        },
    )
    return seg.with_mode("r")


# -- references ---------------------------------------------------------------------


def test_fields_are_those_of_the_schema():
    assert set(FIELDS) == {
        "IntendedFor",
        "Sources",
        "RawSources",
        "BasedOn",
        "SpatialReference",
        "AssociatedEmptyRoom",
        "DigitizedHeadPoints",
        "AnatomicalImage",
        "ReferenceSignal",
    }


def test_references_of_a_fieldmap(raw):
    fmap = raw / PHASEDIFF
    assert fmap.references == {"IntendedFor": (raw / BOLD, raw / BOLD2)}
    assert fmap.intended_for == (raw / BOLD, raw / BOLD2)
    # Its sidecar, read as a JSON file of its own.
    sidecar = raw / PHASEDIFF.replace(".nii.gz", ".json")
    assert sidecar.intended_for == (raw / BOLD, raw / BOLD2)


def test_references_without_any(raw):
    assert (raw / BOLD).references == {}
    assert (raw / BOLD).intended_for == ()
    assert (raw / BOLD).sources == ()
    assert (raw / BOLD).empty_room == ()


def test_references_of_m0scan_meg_mrs(raw):
    assert (raw / M0).intended_for == (raw / ASL,)
    assert (raw / MEG).references == {"AssociatedEmptyRoom": (raw / EMPTY,)}
    assert (raw / MEG).empty_room == (raw / EMPTY,)
    assert (raw / MRS).references == {
        "AnatomicalImage": (raw / T1W,),
        "ReferenceSignal": (raw / MRSREF,),
    }


def test_references_of_coordsystem_files(raw):
    assert (raw / MEG_COORDS).references == {
        "IntendedFor": (raw / T1W,),
        "DigitizedHeadPoints": (raw / HEADSHAPE,),
    }
    # An iEEG coordsystem's legacy IntendedFor is relative to the dataset.
    assert (raw / IEEG_COORDS).intended_for == (raw / T1W,)


def test_references_inherited_from_a_sidecar_above(raw):
    _write(
        raw.with_mode("w"),
        {
            "task-nback_bold.json": {"Sources": [f"bids::{T1W}"]},
        },
    )
    assert (raw / BOLD2).references == {"Sources": (raw / T1W,)}


def test_references_of_derivatives(raw, seg):
    dseg, mask = seg / DSEG, seg / MASK
    assert dseg.references == {
        "Sources": (raw / T1W,),
        "RawSources": (raw / T1W,),
    }
    assert dseg.sources == (raw / T1W,)
    assert mask.references == {
        "Sources": (seg / DSEG,),
        "BasedOn": (seg / DSEG,),
        "SpatialReference": (raw / T1W,),
    }
    assert mask.sources == (seg / DSEG,)


def test_raw_sources_of_a_dataset_kept_apart(top):
    apart = top / "apart"
    _write(
        apart,
        {
            "dataset_description.json": _description(DatasetType="derivative"),
            DSEG.replace(".nii.gz", ".json"): {"RawSources": [T1W]},
        },
    )
    dseg = apart.with_mode("r") / DSEG
    assert dseg.sources == (apart / T1W,)


# -- referenced_by ------------------------------------------------------------------


def test_referenced_by_intended_for_agrees_with_fieldmaps(raw):
    bold = raw / BOLD
    assert bold.referenced_by("IntendedFor") == (raw / PHASEDIFF,)
    # `fieldmaps` also matches B0FieldIdentifier.
    assert set(bold.fieldmaps) == {raw / PHASEDIFF, raw / EPI}
    assert (raw / ASL).referenced_by("IntendedFor") == (raw / M0,)


def test_referenced_by_every_field(raw, seg):
    t1w = raw / T1W
    assert t1w.referenced_by() == tuple(
        sorted(
            [raw / MEG_COORDS, raw / IEEG_COORDS, raw / MRS, seg / DSEG, seg / MASK],
            key=str,
        )
    )
    assert t1w.referenced_by("AnatomicalImage") == (raw / MRS,)
    assert t1w.referenced_by(["Sources", "RawSources"]) == (seg / DSEG,)
    assert t1w.referenced_by("SpatialReference") == (seg / MASK,)


def test_referenced_by_across_subjects(raw):
    assert (raw / EMPTY).referenced_by("AssociatedEmptyRoom") == (raw / MEG,)
    # Only the subject folder holds files that are intended for a file.
    assert (raw / EMPTY).referenced_by("IntendedFor") == ()


def test_referenced_by_a_file_that_is_not_a_recording(raw):
    assert (raw / HEADSHAPE).referenced_by() == (raw / MEG_COORDS,)


def test_referenced_by_within_the_same_derivative(raw, seg):
    assert (seg / DSEG).referenced_by("Sources") == (seg / MASK,)
    assert (seg / DSEG).referenced_by("BasedOn") == (seg / MASK,)


def test_referenced_by_within(raw, seg, top):
    t1w = raw / T1W
    apart = top / "apart"
    _write(
        apart,
        {
            "dataset_description.json": _description(
                DatasetType="derivative",
                DatasetLinks={"raw": "../raw"},
            ),
            T1W.replace("T1w", "desc-bias_T1w"): None,
            T1W.replace("T1w.nii.gz", "desc-bias_T1w.json"): {
                "Sources": [f"bids:raw:{T1W}"],
            },
        },
    )
    apart = apart.with_mode("r")
    found = apart / T1W.replace("T1w", "desc-bias_T1w")
    assert t1w.referenced_by("Sources") == (seg / DSEG,)  # not `apart`
    assert t1w.referenced_by("Sources", within=apart) == (found,)
    assert t1w.referenced_by("Sources", within=str(apart)) == (found,)
    assert t1w.referenced_by("Sources", within=[apart, seg]) == tuple(
        sorted([found, seg / DSEG], key=str)
    )
    # A filtered folder is listed with its filter.
    assert t1w.referenced_by("Sources", within=apart.with_filter(sub="02")) == ()
    assert t1w.referenced_by("Sources", within=apart.with_filter(sub="01")) == (
        apart.with_filter(sub="01") / T1W.replace("T1w", "desc-bias_T1w"),
    )


def test_referenced_by_outside_every_dataset(memory_store):
    loose = BidsPath("memory://loose", mode="w")
    _write(loose, {T1W: None})
    assert (loose / T1W).referenced_by() == ()


def test_referenced_by_refuses_unknown_fields(raw):
    with pytest.raises(ValueError, match="not a metadata field that names"):
        (raw / T1W).referenced_by("Foo")


def _recording(search, log):
    """Forward the requests of `search`, noting each in `log`."""
    try:
        request = next(search)
        while True:
            log.append((request[0], str(request[1])))
            request = search.send((yield request))
    except StopIteration as done:
        return done.value


def test_referenced_by_lists_and_reads_once(raw, seg):
    t1w = raw / T1W
    log = []
    found = t1w._answer(_recording(search_referenced_by(t1w, tuple(FIELDS)), log))
    assert found == t1w.referenced_by()
    assert log
    assert len(log) == len(set(log))


# -- async --------------------------------------------------------------------------


@pytest.mark.anyio
async def test_async_family(raw, seg):
    araw, aseg = AsyncBidsPath(raw), AsyncBidsPath(seg)
    fmap = araw / PHASEDIFF
    assert await fmap.references == {"IntendedFor": (araw / BOLD, araw / BOLD2)}
    assert await fmap.intended_for == (araw / BOLD, araw / BOLD2)
    assert await (aseg / DSEG).sources == (araw / T1W,)
    assert await (araw / MEG).empty_room == (araw / EMPTY,)
    t1w = araw / T1W
    assert await t1w.referenced_by() == tuple(
        AsyncBidsPath(p) for p in (raw / T1W).referenced_by()
    )
    assert await t1w.referenced_by("Sources", within=aseg) == (aseg / DSEG,)
    with pytest.raises(ValueError, match="not a metadata field"):
        await t1w.referenced_by("Foo")
