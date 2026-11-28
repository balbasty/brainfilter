"""`select` on large listings of strings: a fast path that changes no result.

A normal relative string (no empty or `.` part) is split once and builds no
path object but one per directory; the subject and session folders the
filters on their labels rule out are set aside, as a walk prunes them, and
put back when metadata above may depend on them. The benchmark at the end
runs only with `BRAINFILTER_BENCHMARK=1`.
"""
import os
import time

import pytest

import brainfilter._names as names_module
import brainfilter.filter as filter_module
from brainfilter.conditions import Missing, Not
from brainfilter.filter import BidsFilter, _Plan
from brainfilter.tests.test_pruning import FILES, NOT_PRUNING, PRUNING

LISTING = sorted(FILES)


def _unpruned(f, listing):
    """What `select` keeps of the whole listing, with nothing set aside."""
    items = {filter_module._relative(p, None): p for p in listing}
    return [items[r] for r in _Plan(f, items).finish({})]


@pytest.mark.parametrize("f", [
    f for f in [*PRUNING, *NOT_PRUNING] if not f._reads_participants
] + [
    BidsFilter(sub="01") | BidsFilter(ses="2"),
    BidsFilter(sub="10") & ~BidsFilter(ses="1"),
    ~BidsFilter(sub="01"),
    BidsFilter(sub=Not("01"), datatype="anat"),
])
def test_setting_folders_aside_changes_no_result(f):
    assert f.select(LISTING) == _unpruned(f, LISTING)


ODD = [
    "dataset_description.json",
    "sub-01/sub-01_task-rest_bold.json",
    # a name that contradicts its folders, which is judged on the name
    "sub-01/anat/sub-02_T1w.nii.gz",
    "sub-01/ses-1/func/sub-01_ses-2_task-rest_bold.nii.gz",
    # an entity inside a label, which the quick look cannot tell apart
    "sub-01/ses-1/func/sub-01_ses-1_acq-ses-2_task-rest_bold.nii.gz",
    # a nested dataset, which scopes the files below it
    "sub-01/ses-1/dataset_description.json",
    "sub-01/ses-2/func/sub-01_ses-2_task-rest_bold.nii.gz",
    "sub-02/ses-1/anat/sub-02_ses-1_T1w.nii.gz",
    "sub-02/ses-1/sub-02_ses-1_scans.tsv",
    "task-rest_bold.json",
]


@pytest.mark.parametrize("f", [
    BidsFilter(sub="02"), BidsFilter(sub="01"), BidsFilter(ses="2"),
    BidsFilter(ses="1"), BidsFilter(sub="01", ses=Missing),
    BidsFilter(sub=Not("01"), ses="1"), BidsFilter(sub="02") | BidsFilter(ses="2"),
])
def test_a_folder_with_a_name_that_disagrees_is_not_set_aside(f):
    assert f.select(ODD) == _unpruned(f, ODD)


def test_a_name_that_contradicts_its_folder_is_still_selected():
    assert "sub-01/anat/sub-02_T1w.nii.gz" in BidsFilter(sub="02").select(ODD)
    assert "sub-01/ses-1/func/sub-01_ses-2_task-rest_bold.nii.gz" in (
        BidsFilter(ses="2").select(ODD)
    )


@pytest.mark.parametrize("path", [
    "sub-01//anat/sub-01_T1w.nii.gz", "./sub-01/anat/sub-01_T1w.nii.gz",
    "sub-01/./anat/sub-01_T1w.nii.gz",
])
def test_a_path_that_is_not_normal_is_parsed_as_before(path):
    parsed = names_module.parse_path(path)
    assert parsed == names_module.parse_path(names_module.PurePosixPath(path))
    assert BidsFilter(sub="01").select([path]) == [path]


def _listing(subjects, sessions=2):
    files = ["dataset_description.json", "participants.tsv", "README",
             "task-rest_bold.json"]
    for s in range(1, subjects + 1):
        sub = f"sub-{s:05d}"
        files.append(f"{sub}/{sub}_sessions.tsv")
        for t in range(1, sessions + 1):
            base, pre = f"{sub}/ses-{t}", f"{sub}_ses-{t}"
            files += [
                f"{base}/{pre}_scans.tsv",
                f"{base}/anat/{pre}_T1w.nii.gz", f"{base}/anat/{pre}_T1w.json",
                f"{base}/func/{pre}_task-rest_bold.nii.gz",
                f"{base}/func/{pre}_task-rest_bold.json",
                f"{base}/func/{pre}_task-rest_events.tsv",
                f"{base}/dwi/{pre}_dwi.nii.gz", f"{base}/dwi/{pre}_dwi.bval",
                f"{base}/dwi/{pre}_dwi.bvec",
            ]
    return files


class _NoPathObject:
    def __init__(self, *args, **kwargs):
        raise AssertionError("a path object was built for a string listing")


def test_a_string_listing_builds_one_path_object_per_directory(monkeypatch):
    listing = _listing(20)
    directories = {p.rpartition("/")[0] for p in listing}
    built = []

    class Counted(names_module.PurePosixPath):
        def __new__(cls, *args):
            built.append(args)
            return super().__new__(cls, *args)

    names_module._directory.cache_clear()
    monkeypatch.setattr(names_module, "PurePosixPath", Counted)
    monkeypatch.setattr(filter_module, "PurePosixPath", _NoPathObject)
    monkeypatch.setattr(filter_module, "BidsPath", _NoPathObject)
    for f in (BidsFilter(), BidsFilter(sub="00003"), BidsFilter(task="rest"),
              BidsFilter(ses="1") | BidsFilter(datatype="anat")):
        assert f.select(listing)
    assert 0 < len(built) <= len(directories)
    names_module._directory.cache_clear()


def test_a_filter_on_subjects_parses_the_kept_subjects_only(monkeypatch):
    listing = _listing(50)
    parsed = []
    parse = names_module._parse_parts

    def counted(path, *args):
        parsed.append(path)
        return parse(path, *args)

    monkeypatch.setattr(filter_module, "_parse_parts", counted)
    kept = BidsFilter(sub=["00001", "00002"]).select(listing)
    assert len(kept) == 4 + 2 * 19
    assert len(parsed) < 3 * 19 + 8


# -- benchmark ------------------------------------------------------------------

BENCHMARK = os.environ.get("BRAINFILTER_BENCHMARK", "") not in ("", "0")
# 2x the time brainspresso's own selection took on this listing (2.0-2.4 s,
# one core) on the machine the budget was set on; override for another one.
BUDGET = float(os.environ.get("BRAINFILTER_BENCHMARK_BUDGET", "4.5"))


def _best(call, repeat=3):
    times = []
    for _ in range(repeat):
        start = time.perf_counter()
        call()
        times.append(time.perf_counter() - start)
    return min(times)


@pytest.mark.slow
@pytest.mark.skipif(not BENCHMARK, reason="set BRAINFILTER_BENCHMARK=1 to run")
def test_benchmark_select_on_190k_paths():
    listing = _listing(10_000)
    assert len(listing) == 190_004
    subjects = [f"{i:05d}" for i in range(1, 11)]
    timings = {
        name: _best(lambda f=f: f.select(listing))
        for name, f in [
            ("no filter", BidsFilter()),
            ("task", BidsFilter(task="rest")),
            ("10 subjects", BidsFilter(sub=subjects)),
        ]
    }
    print(timings)
    assert max(timings.values()) <= BUDGET, timings
    # the subjects that are left out cost (almost) nothing
    assert timings["10 subjects"] <= timings["no filter"] / 4, timings
