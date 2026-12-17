"""`associated=`: the files that come along with the matched ones (#86).

The relations are those of section 4 of the filter API spec; the invariant
against `path.sidecars` and `path.companions` is in `test_associated.py`,
and the walks in `test_pattern.py` and `test_pruning.py`.
"""

import os
import random
import re
import time

import pytest

from brainfilter import AsyncBidsPath, BidsFilter, BidsPath, Missing, PureBidsPath
from brainfilter._names import KINDS, parse_path
from brainfilter.tests.conftest import walk
from brainfilter.tests.test_pattern import (
    _random_filter,
    _random_folders,
    _random_listing,
)

SUB = "sub-01/ses-1/"
FUNC = "sub-01/ses-1/func/sub-01_ses-1_task-rest_"
PERF = "sub-01/ses-1/perf/sub-01_ses-1_"
FMAP = "sub-01/ses-1/fmap/sub-01_ses-1_"

LISTING = sorted(
    [
        "dataset_description.json",
        "README",
        "CHANGES",
        "participants.tsv",
        "participants.json",
        "task-rest_bold.json",
        "task-rest_events.json",
        "scans.json",
        "sub-01/sub-01_sessions.tsv",
        "sub-01/sub-01_sessions.json",
        f"{SUB}sub-01_ses-1_scans.tsv",
        f"{FUNC}bold.nii.gz",
        f"{FUNC}bold.json",
        f"{FUNC}events.tsv",
        f"{FUNC}sbref.nii.gz",
        f"{FUNC}sbref.json",
        f"{PERF}asl.nii.gz",
        f"{PERF}asl.json",
        f"{PERF}aslcontext.tsv",
        f"{PERF}m0scan.nii.gz",
        f"{PERF}m0scan.json",
        f"{FMAP}phasediff.nii.gz",
        f"{FMAP}phasediff.json",
        f"{FMAP}magnitude1.nii.gz",
        f"{FMAP}magnitude2.nii.gz",
        f"{FMAP}run-2_magnitude1.nii.gz",  # another run: not its group
        "sub-01/ses-1/anat/sub-01_ses-1_T1w.nii.gz",
        "sub-02/anat/sub-02_T1w.nii.gz",
        "sub-02/sub-02_scans.tsv",
        "code/run.py",
    ]
)


def _added(f, listing=LISTING, **options):
    """What association adds to the matches of `f`."""
    return set(f.select(listing, **options)) - set(f.select(listing, associated=False))


def test_a_data_file_brings_its_rows():
    added = _added(BidsFilter(suffix="bold", extension=".nii.gz", associated=True))
    assert added == {
        # its sidecars, at every level, and its companions
        f"{FUNC}bold.json",
        "task-rest_bold.json",
        f"{FUNC}events.tsv",
        "task-rest_events.json",
        # the image of its group, which brings its own sidecar
        f"{FUNC}sbref.nii.gz",
        f"{FUNC}sbref.json",
        # the tables of its session, subject and dataset, with their sidecars
        f"{SUB}sub-01_ses-1_scans.tsv",
        "scans.json",
        "sub-01/sub-01_sessions.tsv",
        "sub-01/sub-01_sessions.json",
        "participants.tsv",
        "participants.json",
        # the dataset's files
        "dataset_description.json",
        "README",
        "CHANGES",
    }


def test_a_sidecar_brings_only_the_dataset_files():
    assert _added(BidsFilter(suffix="bold", extension=".json", associated=True)) == {
        "dataset_description.json",
        "README",
        "CHANGES",
    }


@pytest.mark.parametrize(
    "filter_kwargs, kept, left",
    [
        # #72: a companion brings its subject's sessions.tsv, not scans.tsv
        (
            {"suffix": "events", "extension": ".tsv"},
            {"sub-01/sub-01_sessions.tsv"},
            f"{SUB}sub-01_ses-1_scans.tsv",
        ),
        (
            {"suffix": "events"},
            {"sub-01/sub-01_sessions.tsv"},
            f"{SUB}sub-01_ses-1_scans.tsv",
        ),
        # ... and so does a table but participants.tsv
        (
            {"suffix": "scans", "sub": "01"},
            {"sub-01/sub-01_sessions.tsv"},
            "participants.tsv",
        ),
        ({"suffix": "participants"}, set(), "sub-01/sub-01_sessions.tsv"),
        # a data file brings both
        (
            {"suffix": "T1w", "sub": "01"},
            {
                "sub-01/sub-01_sessions.tsv",
                f"{SUB}sub-01_ses-1_scans.tsv",
                "participants.tsv",
            },
            "sub-02/sub-02_scans.tsv",
        ),
        # without a session, the scans.tsv of the subject
        (
            {"suffix": "T1w", "sub": "02"},
            {"sub-02/sub-02_scans.tsv", "participants.tsv"},
            "sub-01/sub-01_sessions.tsv",
        ),
    ],
)
def test_the_tables_a_file_brings(filter_kwargs, kept, left):
    added = _added(BidsFilter(**filter_kwargs, associated={"table"}))
    assert added == kept
    assert left not in added


@pytest.mark.parametrize(
    "suffix, group",
    [
        ("asl", {f"{PERF}m0scan.nii.gz"}),
        ("phasediff", {f"{FMAP}magnitude1.nii.gz", f"{FMAP}magnitude2.nii.gz"}),
        ("bold", {f"{FUNC}sbref.nii.gz"}),
        # the group goes from the recording to its images, not back
        ("m0scan", set()),
        ("magnitude1", set()),
        ("sbref", set()),
    ],
)
def test_the_images_of_a_group(suffix, group):
    f = BidsFilter(suffix=suffix, extension=".nii.gz", associated={"data"})
    assert _added(f) == group


def test_an_aslcontext_is_a_companion():
    f = BidsFilter(suffix="asl", extension=".nii.gz")
    assert _added(f, associated={"companion"}) == {f"{PERF}aslcontext.tsv"}


def test_a_file_of_another_kind_brings_nothing():
    # participants.tsv is not added, so its sidecar does not come either;
    # the top-level scans.json is a companion of every recording, as the
    # JSON of a companion table
    f = BidsFilter(suffix="T1w", sub="02")
    assert _added(f, associated={"sidecar"}) == {"scans.json"}
    assert _added(f, associated={"sidecar", "table"}) == {
        "participants.tsv",
        "participants.json",
        "sub-02/sub-02_scans.tsv",
        "scans.json",
    }


def test_the_dataset_files_come_when_anything_matches():
    f = BidsFilter(sub="01", suffix="T1w", associated={"dataset"})
    assert _added(f) == {"dataset_description.json", "README", "CHANGES"}
    assert BidsFilter(sub="03", associated=True).select(LISTING) == []
    # whatever the filter excludes: association only adds
    f = BidsFilter(exclude="*.json")
    assert "dataset_description.json" not in f.select(LISTING)
    assert "dataset_description.json" in f.select(LISTING, associated="dataset")
    # no file of kind "other" is added
    f = BidsFilter(sub="01", associated=True)
    assert "code/run.py" not in f.select(LISTING, folders="code")


NESTED = sorted(
    [
        "dataset_description.json",
        "README",
        "participants.tsv",
        "derivatives/prep/dataset_description.json",
        "derivatives/prep/README",
        "derivatives/prep/participants.tsv",
        "derivatives/prep/sub-01/sub-01_sessions.tsv",
        "derivatives/prep/sub-01/ses-1/anat/sub-01_ses-1_desc-x_T1w.nii.gz",
        "derivatives/prep/sub-01/ses-1/anat/sub-01_ses-1_desc-x_T1w.json",
        "derivatives/prep/desc-x_T1w.json",
        "T1w.json",  # the raw dataset's: does not apply
        "sub-01/ses-1/anat/sub-01_ses-1_T1w.nii.gz",
    ]
)


def test_a_derivative_file_brings_the_files_of_its_datasets():
    f = BidsFilter(desc="x", extension=".nii.gz", associated=True)
    assert set(f.select(NESTED, folders="derivatives")) == {
        "derivatives/prep/sub-01/ses-1/anat/sub-01_ses-1_desc-x_T1w.nii.gz",
        "derivatives/prep/sub-01/ses-1/anat/sub-01_ses-1_desc-x_T1w.json",
        "derivatives/prep/desc-x_T1w.json",
        "derivatives/prep/sub-01/sub-01_sessions.tsv",
        # its dataset's, and those of the dataset it is in
        "derivatives/prep/dataset_description.json",
        "derivatives/prep/README",
        "derivatives/prep/participants.tsv",
        "dataset_description.json",
        "README",
        "participants.tsv",
    }
    # a raw file brings the raw dataset's alone
    f = BidsFilter(sub="01", datatype="anat", desc=Missing, associated=True)
    assert set(f.select(NESTED, folders="derivatives")) == {
        "sub-01/ses-1/anat/sub-01_ses-1_T1w.nii.gz",
        "T1w.json",
        "dataset_description.json",
        "README",
        "participants.tsv",
    }


def test_a_directory_recording_comes_whole_and_brings_its_rows():
    listing = [
        "dataset_description.json",
        "sub-01/meg/sub-01_task-x_meg.ds/a.meg4",
        "sub-01/meg/sub-01_task-x_meg.ds/b.res4",
        "sub-01/meg/sub-01_task-x_meg.json",
        "sub-01/meg/sub-01_task-x_channels.tsv",
        "sub-01/sub-01_scans.tsv",
    ]
    f = BidsFilter(include="*_meg.ds", associated=True)
    assert f.select(listing) == sorted(listing)


@pytest.mark.parametrize("acq, comes", [("a", False), ("b", True)])
def test_a_directory_recording_has_its_acq_label_for_an_acq_tag(
    tmp_path,
    acq,
    comes,
):
    # with a recording labelled acq-a, the head shape is that recording's
    # alone; the walk looks into the session it pruned to tell
    shape = "sub-01/sub-01_acq-a_headshape.pos"
    fif = "sub-01/ses-2/meg/sub-01_ses-2_task-x_meg.fif"
    listing = [
        "dataset_description.json",
        shape,
        fif,
        f"sub-01/ses-1/meg/sub-01_ses-1_task-x_acq-{acq}_meg.ds/a.meg4",
    ]
    for rel in listing:
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text("x")
    root = BidsPath(str(tmp_path))
    f = BidsFilter(ses="2", associated=True)
    kept = f.select(listing)
    assert (shape in kept) is comes
    assert (shape in _rel((root / fif).companions, root)) is comes
    assert _rel(walk(f, root), root) == kept


def test_a_derivatives_pipeline_folder_is_a_root_without_a_description(tmp_path):
    # the raw dataset's T1w.json does not apply below derivatives/x/, for a
    # filter as for `path.sidecars`
    listing = [
        "dataset_description.json",
        "T1w.json",
        "derivatives/x/T1w.json",
        "derivatives/x/sub-01/anat/sub-01_T1w.nii.gz",
    ]
    for rel in listing:
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text("{}")
    root = BidsPath(str(tmp_path))
    image = root / listing[-1]
    assert _rel(image.sidecars, root) == ["derivatives/x/T1w.json"]
    f = BidsFilter(suffix="T1w", extension=".nii.gz", associated="sidecar")
    assert f.select(listing, folders="derivatives") == listing[2:]


def test_the_tables_of_a_nested_dataset_are_its_own():
    # a dataset rooted at a session has no subject folder of its own: its
    # files bring the scans.tsv of their folder, not the subject's table
    listing = [
        "dataset_description.json",
        "sub-01/sub-01_sessions.tsv",
        "sub-01/ses-1/dataset_description.json",
        "sub-01/ses-1/sub-01_ses-1_scans.tsv",
        "sub-01/ses-1/anat/sub-01_ses-1_T1w.nii.gz",
        "sub-01/ses-2/sub-01_ses-2_scans.tsv",
        "sub-01/ses-2/anat/sub-01_ses-2_T1w.nii.gz",
    ]
    f = BidsFilter(ses="1", suffix="T1w", associated="table")
    assert f.select(listing) == [
        "sub-01/ses-1/anat/sub-01_ses-1_T1w.nii.gz",
        "sub-01/ses-1/sub-01_ses-1_scans.tsv",
    ]
    f = BidsFilter(ses="2", suffix="T1w", associated="table")
    assert f.select(listing) == [
        "sub-01/ses-2/anat/sub-01_ses-2_T1w.nii.gz",
        "sub-01/ses-2/sub-01_ses-2_scans.tsv",
        "sub-01/sub-01_sessions.tsv",
    ]


MULTI = [
    "dataset_description.json",
    "sub-01/eeg/sub-01_task-x_eeg.vhdr",
    "sub-01/eeg/sub-01_task-x_eeg.vmrk",
    "sub-01/eeg/sub-01_task-x_eeg.eeg",
    "sub-01/eeg/sub-01_task-x_eeg.json",
    "sub-01/eeg/sub-01_task-y_eeg.eeg",  # another recording
    "sub-01/eeg/sub-01_task-x_run-1_eeg.vmrk",  # another one too
    "sub-01/eeg/sub-01_task-z_eeg.set",
    "sub-01/eeg/sub-01_task-z_eeg.fdt",
]


def test_a_recording_in_several_files_comes_whole():
    vhdr = BidsFilter(extension=".vhdr")
    assert vhdr.select(MULTI, associated=True) == sorted(MULTI[:5])
    assert vhdr.select(MULTI, associated="data") == sorted(MULTI[1:4])
    assert vhdr.select(MULTI, associated="sidecar") == sorted(
        [
            MULTI[1],
            MULTI[4],
        ]
    )
    assert BidsFilter(extension=".set").select(MULTI, associated="data") == [
        MULTI[-1],
        MULTI[-2],
    ]


# -- time: association grows with the number of files ------------------------------


def _crowded_folder(n):
    """One folder with `n` runs of an image, its sidecar and its events."""
    stem = "sub-01/func/sub-01_task-x_run-{}_"
    return [
        "dataset_description.json",
        *(
            f"{stem.format(i)}{name}"
            for i in range(n)
            for name in ("bold.nii.gz", "bold.json", "events.tsv")
        ),
    ]


def _crowded_root(n):
    """`n` tasks, each with an image in a subject and a sidecar at the top."""
    return [
        "dataset_description.json",
        *(
            path
            for i in range(n)
            for path in (
                f"task-t{i}_bold.json",
                f"sub-01/func/sub-01_task-t{i}_bold.nii.gz",
            )
        ),
    ]


def _crowded_zarr(n):
    """`n` images next to a directory recording of `n` chunks."""
    zarr = "sub-01/micr/sub-01_sample-A_BF.ome.zarr"
    return [
        "dataset_description.json",
        *(f"sub-01/micr/sub-01_sample-A_run-{i}_BF.png" for i in range(n)),
        *(f"{zarr}/0/{i}" for i in range(n)),
    ]


def _per_file(listing, f):
    best = min(_timed(lambda: f.select(listing)) for _ in range(3))
    return best / len(listing)


def _timed(call):
    start = time.perf_counter()
    call()
    return time.perf_counter() - start


@pytest.mark.parametrize(
    "crowded, f",
    [
        (_crowded_folder, BidsFilter(suffix="bold", extension=".nii.gz")),
        (_crowded_root, BidsFilter(extension=".nii.gz")),
        (_crowded_zarr, BidsFilter(extension=".png")),
    ],
    ids=["folder", "root", "zarr"],
)
def test_association_takes_a_time_linear_in_the_files(crowded, f):
    # ten times the files take about ten times as long, not a hundred
    f = f & BidsFilter(associated=True)
    assert len(f.select(crowded(200))) > 200
    small, large = _per_file(crowded(200), f), _per_file(crowded(2000), f)
    assert large < 3 * small, (small, large)


# -- properties on random listings --------------------------------------------------


def _random_kinds(rng):
    return rng.choice(
        [
            True,
            False,
            {"data"},
            {"sidecar"},
            {"table"},
            {"companion", "table"},
            {"dataset"},
            set(rng.sample(KINDS[:5], rng.randint(1, 4))),
        ]
    )


def _kinds(associated):
    if associated is True:
        return set(KINDS) - {"other"}
    return set(associated or ())


@pytest.mark.parametrize("seed", range(40))
def test_association_only_adds_files_of_its_kinds(seed):
    rng = random.Random(seed)
    listing = _random_listing(seed)
    for _ in range(20):
        f = _random_filter(rng)
        folders = _random_folders(rng)
        associated = _random_kinds(rng)
        matched = f.select(listing, folders=folders)
        selected = f.select(listing, folders=folders, associated=associated)
        assert selected == sorted(set(selected))
        # every match is kept; what is added is of the kinds asked for, and
        # a file the listing considers
        assert set(matched) <= set(selected)
        for path in set(selected) - set(matched):
            assert PureBidsPath(path).kind in _kinds(associated), (f, path)
            assert not f._ignores(path, folders=folders)
        # more kinds add more files
        every = f.select(listing, folders=folders, associated=True)
        assert set(selected) <= set(every)
        # what is added is added once more from the whole selection
        again = (
            BidsFilter(include=_exactly(selected)).select(
                listing,
                folders=folders,
                associated=associated,
            )
            if selected
            else []
        )
        assert set(again) == set(selected), f


def _exactly(paths):
    """An `include=` that matches these paths and no other."""
    return [re.compile(f"^{re.escape(parse_path(p).item)}$") for p in paths]


# -- filtered paths ------------------------------------------------------------------


@pytest.fixture
def local_ds(tmp_path):
    for rel in LISTING:
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text("{}" if rel.endswith(".json") else "x")
    return BidsPath(str(tmp_path))


def _rel(paths, root):
    return [p.relative_to(root).as_posix() for p in paths]


def _files(paths):
    return sorted((p for p in paths if p.is_file()), key=str)


def test_with_filter_takes_the_options(local_ds):
    f = BidsFilter(suffix="asl")
    expected = f.select(LISTING, associated=True)
    assert (
        _rel(_files(local_ds.with_filter(f, associated=True).rglob("*")), local_ds)
        == expected
    )
    assert (
        _rel(
            _files(local_ds.with_filter(suffix="asl", associated=True).rglob("*")),
            local_ds,
        )
        == expected
    )
    assert _rel(
        _files(
            local_ds.with_filter(
                BidsFilter(suffix="asl", associated=True),
                associated=False,
            ).rglob("*")
        ),
        local_ds,
    ) == f.select(LISTING)
    assert "code/run.py" in _rel(
        _files(local_ds.with_filter(BidsFilter(), folders="code").rglob("*")),
        local_ds,
    )
    # conditions given with a filter are combined with it
    assert _rel(_files(local_ds.with_filter(f, sub="02").rglob("*")), local_ds) == (
        f & BidsFilter(sub="02")
    ).select(LISTING)


@pytest.mark.anyio
async def test_async_with_filter_takes_the_options(local_ds):
    ads = AsyncBidsPath(str(local_ds))
    f = BidsFilter(suffix="phasediff")
    listed = [
        p
        async for p in ads.with_filter(f, associated={"data"}).rglob("*")
        if await p.is_file()
    ]
    assert _rel(sorted(listed, key=str), ads) == f.select(LISTING, associated={"data"})


# -- benchmark ------------------------------------------------------------------------

BENCHMARK = os.environ.get("BRAINFILTER_BENCHMARK", "") not in ("", "0")


def _big_listing(subjects, sessions=2):
    """The listing of #74: 19 files a subject, and 4 at the top."""
    files = [
        "dataset_description.json",
        "participants.tsv",
        "README",
        "task-rest_bold.json",
    ]
    for s in range(1, subjects + 1):
        sub = f"sub-{s:05d}"
        files.append(f"{sub}/{sub}_sessions.tsv")
        for t in range(1, sessions + 1):
            base, pre = f"{sub}/ses-{t}", f"{sub}_ses-{t}"
            files += [
                f"{base}/{pre}_scans.tsv",
                f"{base}/anat/{pre}_T1w.nii.gz",
                f"{base}/anat/{pre}_T1w.json",
                f"{base}/func/{pre}_task-rest_bold.nii.gz",
                f"{base}/func/{pre}_task-rest_bold.json",
                f"{base}/func/{pre}_task-rest_events.tsv",
                f"{base}/dwi/{pre}_dwi.nii.gz",
                f"{base}/dwi/{pre}_dwi.bval",
                f"{base}/dwi/{pre}_dwi.bvec",
            ]
    return files


def _best(call, repeat=3):
    times = []
    for _ in range(repeat):
        start = time.perf_counter()
        call()
        times.append(time.perf_counter() - start)
    return min(times)


@pytest.mark.slow
@pytest.mark.skipif(not BENCHMARK, reason="set BRAINFILTER_BENCHMARK=1 to run")
def test_benchmark_association_on_190k_paths():
    """`associated=True` on 190,004 paths, within 2x brainspresso's selection.

    brainspresso's `Selection.select` keeps a data file with every file
    that applies to it, as `associated=True` does. Without brainspresso,
    the budget is `BRAINFILTER_BENCHMARK_BUDGET` seconds (4.5 by default,
    2x brainspresso's time on the machine it was set on).
    """
    listing = _big_listing(10_000)
    assert len(listing) == 190_004
    subjects = [f"{i:05d}" for i in range(1, 11)]
    try:
        from brainspresso.bids.select import Selection
    except ImportError:
        reference = {}
    else:
        reference = {
            "no filter": _best(lambda: Selection().select(listing)),
            "task": _best(lambda: Selection(task=["rest"]).select(listing)),
            "10 subjects": _best(lambda: Selection(sub=subjects).select(listing)),
        }
    timings = {
        name: _best(lambda f=f: f.select(listing))
        for name, f in [
            ("no filter", BidsFilter(associated=True)),
            ("task", BidsFilter(task="rest", associated=True)),
            ("10 subjects", BidsFilter(sub=subjects, associated=True)),
        ]
    }
    print({"brainfilter": timings, "brainspresso": reference})
    budget = float(os.environ.get("BRAINFILTER_BENCHMARK_BUDGET", "4.5"))
    for name, seconds in timings.items():
        assert seconds <= (2 * reference[name] if reference else budget), (
            name,
            timings,
            reference,
        )
