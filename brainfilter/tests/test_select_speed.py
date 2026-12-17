"""`select` on large listings of strings: fast paths that change no result.

A normal relative string (no empty or `.` part) is split once and builds no
path object but one per directory; the subject and session folders that
`could_match` rules out are set aside without parsing their names, unless a
name contradicts its folder (#81, #88). The benchmark at the end runs only
with `BRAINFILTER_BENCHMARK=1`.
"""

import os
import random
import time

import pytest

import brainfilter._names as names_module
import brainfilter.filter as filter_module
from brainfilter.conditions import Missing, Not
from brainfilter.filter import BidsFilter
from brainfilter.tests.test_pattern import _random_filter, _random_listing
from brainfilter.tests.test_pruning import FILES, NOT_PRUNING, PRUNING

LISTING = sorted(FILES)


def _by_name(f, listing):
    """What `select` keeps of a listing, by the spec's rule."""
    return [p for p in sorted(listing) if not f._ignores(p) and f.matches(p)]


@pytest.mark.parametrize(
    "f",
    [f for f in [*PRUNING, *NOT_PRUNING] if not f._reads_participants]
    + [
        BidsFilter(sub="01") | BidsFilter(ses="2"),
        BidsFilter(sub="10") & ~BidsFilter(ses="1"),
        ~BidsFilter(sub="01"),
        BidsFilter(sub=Not("01"), datatype="anat"),
    ],
)
def test_setting_folders_aside_changes_no_result(f):
    assert f.select(LISTING) == _by_name(f, LISTING)


ODD = [
    "dataset_description.json",
    "sub-01/sub-01_task-rest_bold.json",
    # a name that contradicts its folders, which is judged on the name
    "sub-01/anat/sub-02_T1w.nii.gz",
    "sub-01/ses-1/func/sub-01_ses-2_task-rest_bold.nii.gz",
    # an entity inside a label, which the quick look cannot tell apart
    "sub-01/ses-1/func/sub-01_ses-1_acq-ses-2_task-rest_bold.nii.gz",
    # a directory recording that contradicts its folder
    "sub-01/meg/sub-02_task-x_meg.ds/sub-02_task-x_meg.meg4",
    # a nested dataset, which scopes the files below it
    "sub-01/ses-1/dataset_description.json",
    "sub-01/ses-2/func/sub-01_ses-2_task-rest_bold.nii.gz",
    "sub-02/ses-1/anat/sub-02_ses-1_T1w.nii.gz",
    "sub-02/ses-1/sub-02_ses-1_scans.tsv",
    "sub-02/notes.txt",
    "task-rest_bold.json",
]


@pytest.mark.parametrize(
    "f",
    [
        BidsFilter(sub="02"),
        BidsFilter(sub="01"),
        BidsFilter(ses="2"),
        BidsFilter(ses="1"),
        BidsFilter(sub="01", ses=Missing),
        BidsFilter(sub=Not("01"), ses="1"),
        BidsFilter(sub="02") | BidsFilter(ses="2"),
        BidsFilter(sub=Not("02")),
    ],
)
def test_a_folder_with_a_name_that_disagrees_is_not_set_aside(f):
    assert f.select(ODD) == _by_name(f, ODD)


def test_a_name_that_contradicts_its_folder_is_still_selected():
    kept = BidsFilter(sub="02").select(ODD)
    assert "sub-01/anat/sub-02_T1w.nii.gz" in kept
    assert "sub-01/meg/sub-02_task-x_meg.ds/sub-02_task-x_meg.meg4" in kept
    assert "sub-01/ses-1/func/sub-01_ses-2_task-rest_bold.nii.gz" in (
        BidsFilter(ses="2").select(ODD)
    )


@pytest.mark.parametrize("seed", range(40))
def test_setting_folders_aside_changes_no_result_on_random_listings(monkeypatch, seed):
    rng = random.Random(seed)
    listing = _random_listing(seed)
    filters = [_random_filter(rng) for _ in range(25)]
    fast = [f.select(listing) for f in filters]
    monkeypatch.setattr(filter_module._RuledOut, "__call__", lambda *a: False)
    assert fast == [f.select(listing) for f in filters]
    assert fast == [_by_name(f, listing) for f in filters]


@pytest.mark.parametrize(
    "path",
    [
        "sub-01//anat/sub-01_T1w.nii.gz",
        "./sub-01/anat/sub-01_T1w.nii.gz",
        "sub-01/./anat/sub-01_T1w.nii.gz",
        "sub-01/anat/",
        "/sub-01/x",
    ],
)
def test_a_path_that_is_not_normal_is_parsed_as_before(path):
    parsed = names_module.parse_path(path)
    assert parsed == names_module.parse_path(names_module.PurePosixPath(path))


def test_the_fast_parse_is_the_parse_of_a_path_object():
    rng = random.Random(0)
    words = [
        "sub",
        "-",
        "_",
        "01",
        ".",
        "ses",
        "1",
        "T1w",
        "nii",
        "gz",
        "a",
        "",
        "..",
        "json",
        "meg",
        "ds",
        "anat",
        "func",
        "ome",
        "zarr",
    ]
    for _ in range(20_000):
        parts = [
            "".join(rng.choice(words) for _ in range(rng.randint(1, 5)))
            for _ in range(rng.randint(1, 5))
        ]
        path = "/".join(parts)
        if "" in parts or "." in parts:
            continue
        fast = names_module.parse_path(path)
        slow = names_module.parse_path(names_module.PurePosixPath(path))
        assert fast == slow, path


def _listing(subjects, sessions=2):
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
    monkeypatch.setattr(filter_module, "PurePosixPath", Counted)
    for f in (
        BidsFilter(),
        BidsFilter(sub="00003"),
        BidsFilter(task="rest"),
        BidsFilter(ses="1") | BidsFilter(datatype="anat"),
    ):
        assert f.select(listing)
    # one per directory, and three per selection for the roots of the
    # sidecar scopes (the listing root, the dataset_description.json)
    assert 0 < len(built) <= len(directories) + 4 * 3
    names_module._directory.cache_clear()


def test_a_filter_on_subjects_parses_the_kept_subjects_only(monkeypatch):
    listing = _listing(50)
    parsed = []
    parse = names_module._parse_parts

    def counted(path, *args):
        parsed.append(path)
        return parse(path, *args)

    monkeypatch.setattr(names_module, "_parse_parts", counted)
    kept = BidsFilter(sub=["00001", "00002"]).select(listing)
    assert len(kept) == 2 * 19
    assert len(parsed) <= 2 * 19 + 4


def test_a_filter_on_sessions_parses_the_kept_sessions_only(monkeypatch):
    listing = _listing(20)
    parsed = []
    parse = names_module._parse_parts

    def counted(path, *args):
        parsed.append(path)
        return parse(path, *args)

    monkeypatch.setattr(names_module, "_parse_parts", counted)
    kept = BidsFilter(ses="2").select(listing)
    assert len(kept) == 20 * 9
    # the kept sessions, and the files of the subject folders themselves
    assert len(parsed) <= 20 * 9 + 20 + 4


# -- benchmark ------------------------------------------------------------------

BENCHMARK = os.environ.get("BRAINFILTER_BENCHMARK", "") not in ("", "0")
# The budget is twice the time of brainspresso's own selection, run on the
# same listing when brainspresso is installed. Without it: twice the time it
# took (2.0-2.3 s, one core) on the machine the budget was set on; override
# for another one.
BUDGET = float(os.environ.get("BRAINFILTER_BENCHMARK_BUDGET", "4.5"))


def _best(call, repeat=3):
    times = []
    for _ in range(repeat):
        start = time.perf_counter()
        call()
        times.append(time.perf_counter() - start)
    return min(times)


def _brainspresso():
    try:
        from brainspresso.bids.select import Selection
    except ImportError:
        return None
    return Selection


@pytest.mark.slow
@pytest.mark.skipif(not BENCHMARK, reason="set BRAINFILTER_BENCHMARK=1 to run")
def test_benchmark_select_on_190k_paths():
    # 10,000 subjects x 2 sessions
    listing = _listing(10_000)
    assert len(listing) == 190_004
    subjects = [f"{i:05d}" for i in range(1, 11)]
    cases = [
        ("no filter", BidsFilter(), {}),
        ("task", BidsFilter(task="rest"), {"task": ["rest"]}),
        ("10 subjects", BidsFilter(sub=subjects), {"sub": subjects}),
    ]
    selection = _brainspresso()
    timings = {}
    for name, f, options in cases:
        ours = _best(lambda f=f: f.select(listing))
        budget = (
            BUDGET
            if selection is None
            else 2 * _best(lambda o=options: selection(**o).select(listing))
        )
        timings[name] = (round(ours, 2), round(budget, 2))
    print(timings)
    for name, (ours, budget) in timings.items():
        assert ours <= budget, (name, timings)
    # the subjects that are left out cost little
    assert timings["10 subjects"][0] <= timings["no filter"][0] / 3, timings


def test_no_folder_is_set_aside_with_association():
    # whether the headshape comes along depends on the recording of a
    # session the filter rules out: that one must be seen
    listing = [
        "dataset_description.json",
        "sub-01/sub-01_acq-a_headshape.pos",
        "sub-01/ses-1/meg/sub-01_ses-1_task-x_acq-a_meg.fif",
        "sub-01/ses-2/meg/sub-01_ses-2_task-x_meg.fif",
    ]
    assert BidsFilter(ses="2").select(listing, associated=True) == [
        "dataset_description.json",
        "sub-01/ses-2/meg/sub-01_ses-2_task-x_meg.fif",
    ]


# -- writes of a virtual filtered path (#87) -----------------------------------------


def test_would_list_makes_a_selection_once_per_change(tmp_path, monkeypatch):
    # a file only association may list costs a selection of the whole
    # dataset; asked again before anything changes, it costs nothing
    import brainfilter.filter as filter_module
    from brainfilter import BidsPath

    root = BidsPath(str(tmp_path), mode="w")
    (root / "dataset_description.json").write_text("{}")
    for s in range(200):
        for name in (
            f"sub-{s:03d}/anat/sub-{s:03d}_T1w.nii.gz",
            f"sub-{s:03d}/func/sub-{s:03d}_task-x_bold.nii.gz",
        ):
            (root / name).parent.mkdir(parents=True, exist_ok=True)
            (root / name).write_text("x")
    ds = root.with_filter(suffix="T1w", associated={"sidecar"}, virtual=True)
    made = []
    real = filter_module._Selection

    class Counted(real):
        def __init__(self, *args, **kwargs):
            made.append(1)
            super().__init__(*args, **kwargs)

    monkeypatch.setattr(filter_module, "_Selection", Counted)
    filt = ds._filt
    sidecar = ds / "sub-005/anat/sub-005_T1w.json"
    other = ds / "sub-005/func/sub-005_task-x_bold.json"
    assert filt.would_list(sidecar)  # by its name: no selection
    assert made == []
    assert not filt.would_list(other)  # the cache, and its selection
    first = len(made)
    start = time.perf_counter()
    for _ in range(100):
        assert filt.would_list(sidecar)
        assert not filt.would_list(other)
    assert time.perf_counter() - start < 1.0
    assert len(made) == first  # remembered
    # a name the filter keeps needs no selection
    assert filt.would_list(ds / "sub-005/anat/sub-005_acq-x_T1w.nii.gz")
    assert len(made) == first
    # after a change, it is made again
    (ds / "sub-006/anat/sub-006_T1w.json").write({})
    assert not filt.would_list(other)
    assert len(made) > first
