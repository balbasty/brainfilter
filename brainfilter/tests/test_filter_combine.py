"""Filters combined with `&`, `|` and `~` (#61).

The operators combine what each filter says about a name, whatever its
kind; with `associated`, the files that go with the kept ones follow once.
Every walk is checked against `select` on the full listing.
"""

import pickle
import re

import pytest

import brainfilter.filter as bf
from brainfilter import BidsFilter as F
from brainfilter import Missing, Not, Present
from brainfilter.bidspath import AsyncBidsPath, BidsPath
from brainfilter.tests.conftest import awalk, walk

FILES = {
    "dataset_description.json": "{}",
    "participants.tsv": "participant_id\tgroup\nsub-01\ta\nsub-02\tb\nsub-03\ta\n",
    "README": "x",
    "task-rest_bold.json": '{"RepetitionTime": 2}',
    # describes no image of the dataset: matched on its own name
    "T2w.json": "{}",
    "acq-z_T1w.json": "{}",
    # describes sub-01's acq-c image only
    "acq-c_T1w.json": "{}",
    "sub-01/ses-1/anat/sub-01_ses-1_acq-a_run-1_T1w.nii.gz": "x",
    "sub-01/ses-1/anat/sub-01_ses-1_acq-b_run-2_T1w.nii.gz": "x",
    "sub-01/ses-1/anat/sub-01_ses-1_acq-b_run-2_T1w.json": "{}",
    "sub-01/ses-2/anat/sub-01_ses-2_acq-c_run-1_T1w.nii.gz": "x",
    "sub-01/ses-1/func/sub-01_ses-1_task-rest_bold.nii.gz": "x",
    "sub-01/ses-1/func/sub-01_ses-1_task-nback_bold.nii.gz": "x",
    "sub-01/ses-1/func/sub-01_ses-1_task-nback_bold.json": '{"RepetitionTime": 1.5}',
    "sub-01/ses-1/func/sub-01_ses-1_task-nback_events.tsv": "onset\n0\n",
    "sub-02/ses-1/anat/sub-02_ses-1_acq-a_run-1_T1w.nii.gz": "x",
    "sub-02/ses-1/func/sub-02_ses-1_task-rest_bold.nii.gz": "x",
    "sub-02/ses-2/anat/sub-02_ses-2_acq-b_T1w.nii.gz": "x",
    "sub-02/ses-2/func/sub-02_ses-2_task-nback_bold.nii.gz": "x",
    "sub-02/ses-2/func/sub-02_ses-2_task-nback_bold.json": '{"RepetitionTime": 1.5}',
    "sub-03/anat/sub-03_acq-a_T1w.nii.gz": "x",
    "sub-03/func/sub-03_task-rest_bold.nii.gz": "x",
}
ROOT = "memory://combine"


@pytest.fixture
def store():
    pytest.importorskip("upath")
    from fsspec.implementations.memory import MemoryFileSystem

    MemoryFileSystem.store.clear()
    MemoryFileSystem.pseudo_dirs[:] = [""]
    root = BidsPath(ROOT, mode="w")
    for rel, content in FILES.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(content)
    yield BidsPath(ROOT)
    MemoryFileSystem.store.clear()
    MemoryFileSystem.pseudo_dirs[:] = [""]


def _rel(paths, root):
    return [p.relative_to(root).as_posix() for p in paths]


def _kept(f, root, **options):
    """What a walk keeps, checked against `select` on the full listing."""
    walked = _rel(walk(f, root, **options), root)
    assert walked == _rel(
        f.select([root / r for r in FILES], root=root, **options), root
    )
    return walked


def _images(kept):
    return [p for p in kept if p.endswith(".nii.gz")]


# -- the examples of the issue -----------------------------------------------


def test_any_of_acquisitions_and_a_run_or_a_session(store):
    f = F(acq={"a", "b"}) & (F(run=1) | F(ses=2))
    kept = _kept(f, store)
    assert _images(kept) == [
        "sub-01/ses-1/anat/sub-01_ses-1_acq-a_run-1_T1w.nii.gz",
        "sub-02/ses-1/anat/sub-02_ses-1_acq-a_run-1_T1w.nii.gz",
        "sub-02/ses-2/anat/sub-02_ses-2_acq-b_T1w.nii.gz",
    ]
    assert _rel(walk(f, store), store) == kept
    assert f.select(list(FILES)) == sorted(p for p in FILES if f.matches(p))
    assert [p for p in f.select(list(FILES)) if p.endswith(".nii.gz")] == (
        _images(kept)
    )


def test_a_datatype_but_a_task(store):
    f = F(datatype="func") & ~F(task="rest")
    kept = _kept(f, store)
    assert _images(kept) == [
        "sub-01/ses-1/func/sub-01_ses-1_task-nback_bold.nii.gz",
        "sub-02/ses-2/func/sub-02_ses-2_task-nback_bold.nii.gz",
    ]
    # the rest sidecar describes only what the filter leaves out
    assert "task-rest_bold.json" not in kept
    assert "sub-01/ses-1/func/sub-01_ses-1_task-nback_events.tsv" in kept


COMBINATIONS = [
    F(acq={"a", "b"}) & (F(run=1) | F(ses=2)),
    F(datatype="func") & ~F(task="rest"),
    F(participants={"group": "a"}) | F(RepetitionTime=1.5),
    ~F(sub="01") & ~F(RepetitionTime=2),
    F(sub="02", suffix="T1w") | F(sub="03", exclude="*.json"),
]


@pytest.mark.anyio
async def test_awalk_keeps_what_walk_keeps(store, request):
    expected = [_kept(f, store) for f in COMBINATIONS]
    root = AsyncBidsPath(ROOT)  # a synchronous store, in a thread
    for f, kept in zip(COMBINATIONS, expected):
        assert _rel(await awalk(f, root), root) == kept
    request.getfixturevalue("async_memory")  # now natively async
    root = AsyncBidsPath(ROOT)
    assert type(root.wrapped).__name__ == "AsyncFSPath"
    for f, kept in zip(COMBINATIONS, expected):
        assert _rel(await awalk(f, root), root) == kept
        assert _rel(await awalk(f, root), root) == kept


# -- what the operators mean ---------------------------------------------------

FILTERS = [
    F(sub="01"),
    F(ses="2"),
    F(datatype="anat"),
    F(task="rest"),
    F(acq={"a", Missing}),
    F(RepetitionTime=2),
    F(RepetitionTime=Missing),
    F(participants={"group": "b"}),
    F(acq=Present),
    F(suffix="T2w"),
]


def test_de_morgan(store):
    for f, g in zip(FILTERS, FILTERS[3:] + FILTERS[:3]):
        assert _kept(~(f | g), store) == _kept(~f & ~g, store)
        assert _kept(~(f & g), store) == _kept(~f | ~g, store)


def test_or_keeps_what_either_keeps(store):
    for f, g in zip(FILTERS, FILTERS[1:]):
        assert set(_kept(f | g, store)) == set(_kept(f, store)) | set(_kept(g, store))


def test_and_of_different_keywords_is_one_filter(store):
    assert _kept(F(sub="01") & F(datatype="anat"), store) == _kept(
        F(sub="01", datatype="anat"), store
    )
    assert _kept(F(participants={"group": "a"}) & F(RepetitionTime=2), store) == (
        _kept(F(participants={"group": "a"}, RepetitionTime=2), store)
    )
    assert _kept(F(acq="z") & F(suffix="T1w"), store) == _kept(
        F(acq="z", suffix="T1w"), store
    )


def test_not_keeps_the_other_data_files(store):
    for f in FILTERS:
        images = set(_images(FILES))
        assert set(_images(_kept(~f, store))) == images - set(_images(_kept(f, store)))


def test_the_metadata_follows_the_kept_data_once(store):
    # the rest sidecar describes images kept through either side
    kept = _kept(
        F(sub="01", task="rest") | F(sub="03", task="rest"), store, associated=True
    )
    assert kept.count("task-rest_bold.json") == 1
    assert len(kept) == len(set(kept))
    # and an image kept by both sides is kept once
    kept = _kept(F(sub="01") | F(task="rest"), store, associated=True)
    assert len(kept) == len(set(kept))
    # a sidecar of images that every side leaves out is not kept
    assert "task-rest_bold.json" not in _kept(
        F(datatype="anat") | ~F(task="rest"), store, associated=True
    )


def test_a_name_matches_a_combination_once(store):
    kept = _kept(F(sub="01", task="rest") | F(task="rest"), store)
    assert kept.count("task-rest_bold.json") == 1
    kept = _kept(F(sub="01") | F(task="rest"), store)
    assert len(kept) == len(set(kept))
    # a sidecar is matched on its own name, as an image is
    assert "task-rest_bold.json" not in _kept(F(datatype="anat"), store)
    assert "task-rest_bold.json" in _kept(F(datatype="anat") | ~F(task="nback"), store)


def test_a_sidecar_that_describes_nothing_is_matched_on_its_name(store):
    # T2w.json and acq-z_T1w.json describe no image, which does not matter
    assert "T2w.json" not in _kept(F(acq="a"), store)  # no acq
    assert "T2w.json" in _kept(~F(acq="a"), store)
    assert "T2w.json" not in _kept(F(acq=Present), store)
    assert "T2w.json" in _kept(~F(acq=Present), store)
    assert "acq-z_T1w.json" in _kept(F(acq="z") | F(sub="01"), store)
    assert "acq-z_T1w.json" not in _kept(F(acq="z") & F(datatype="func"), store)
    assert "acq-z_T1w.json" in _kept(F(acq="z") & F(suffix="T1w"), store)
    # on a name without the entity, `~` and `Not` agree
    assert "T2w.json" in _kept(F(acq=Not("a")), store)


def test_participants_and_sidecar_values(store):
    f = F(participants={"group": "a"}) | F(RepetitionTime=1.5)
    images = _images(_kept(f, store))
    assert "sub-02/ses-2/func/sub-02_ses-2_task-nback_bold.nii.gz" in images
    assert "sub-02/ses-1/func/sub-02_ses-1_task-rest_bold.nii.gz" not in images
    assert all(not p.startswith("sub-02/") or "nback" in p for p in images)
    assert "sub-03/anat/sub-03_acq-a_T1w.nii.gz" in images
    negated = _images(_kept(~F(participants={"group": "a"}), store))
    assert negated and all(p.startswith("sub-02/") for p in negated)


def test_each_sidecar_is_read_once(store, monkeypatch):
    reads = []
    real = bf._read_json

    def counting(path):
        reads.append(path.relative_to(store).as_posix())
        return real(path)

    monkeypatch.setattr(bf, "_read_json", counting)
    walk(F(RepetitionTime=2), store)
    one = sorted(reads)
    reads.clear()
    walk(F(RepetitionTime=2) | F(RepetitionTime=1.5) | ~F(RepetitionTime=1), store)
    assert sorted(reads) == one and len(reads) == len(set(reads))
    # a sidecar is read only when it can change the answer
    reads.clear()
    walk(F(datatype="anat") | F(datatype="anat", RepetitionTime=2), store)
    assert reads == []


@pytest.mark.anyio
async def test_each_sidecar_is_read_once_asynchronously(
    store, async_memory, monkeypatch
):
    reads = []
    real = bf._aread_json

    async def counting(path):
        reads.append(path.name)
        return await real(path)

    monkeypatch.setattr(bf, "_aread_json", counting)
    await awalk(F(RepetitionTime=2) | ~F(RepetitionTime=1.5), ROOT)
    assert reads and len(reads) == len(set(reads))


# -- exclude -----------------------------------------------------------------


def test_exclude_is_a_condition_of_its_own_filter(store):
    f = F(sub="01", exclude="*.json") | F(sub="03")
    kept = _kept(f, store)
    assert not any(p.startswith("sub-01/") and p.endswith(".json") for p in kept)
    assert "sub-01/ses-1/func/sub-01_ses-1_task-nback_events.tsv" in kept
    assert "sub-03/func/sub-03_task-rest_bold.nii.gz" in kept
    # the rest sidecar has no subject: neither side matches it
    assert "task-rest_bold.json" not in kept
    assert "task-rest_bold.json" in _kept(
        F(sub="01", exclude="*.json") | F(task="rest"), store
    )
    # either side's exclude applies to what both keep
    kept = _kept(F(sub="01") & F(datatype="func", exclude="*_events.tsv"), store)
    assert not any(p.endswith("_events.tsv") for p in kept)
    assert "sub-01/ses-1/func/sub-01_ses-1_task-nback_bold.json" in kept


def test_exclude_on_dataset_files(store):
    assert "README" in _kept(F(), store)
    assert "README" not in _kept(F(exclude="README"), store)
    assert "README" not in _kept(F(exclude="README") | F(sub="01"), store)
    assert "README" in _kept(F(exclude="README") | ~F(sub="01"), store)
    # no file is protected: exclude is an ordinary condition
    kept = _kept(F(exclude="*.json"), store)
    assert "dataset_description.json" not in kept


def test_exclude_can_be_turned_around(store):
    f = F(task="nback", exclude="*.tsv")
    events = "sub-01/ses-1/func/sub-01_ses-1_task-nback_events.tsv"
    bold = "sub-01/ses-1/func/sub-01_ses-1_task-nback_bold.nii.gz"
    assert f.matches(bold) and not f.matches(events)
    assert not (~f).matches(bold) and (~f).matches(events)
    assert (~f).matches("sub-03/func/sub-03_task-rest_bold.nii.gz")
    kept = _kept(~f, store)
    assert events in kept and bold not in kept
    assert ~~f is f
    assert repr(~F(task="rest", exclude="*.tsv")) == (
        "~BidsFilter(task='rest', exclude='*.tsv')"
    )


# -- options on the whole dataset ----------------------------------------------


def test_folders_and_bidsignore_apply_to_the_whole_combination(store):
    root = BidsPath(ROOT, mode="w")
    (root / "derivatives/x/dataset_description.json").parent.mkdir(parents=True)
    (root / "derivatives/x/dataset_description.json").write_text("{}")
    derived = "derivatives/x/sub-01/anat/sub-01_desc-x_T1w.nii.gz"
    (root / derived).parent.mkdir(parents=True)
    (root / derived).write_text("x")
    (root / ".bidsignore").write_text("*_events.tsv\nsub-03/\n")
    f = F(sub="01", folders="derivatives") | F(sub="03")
    assert f.folders == frozenset({"derivatives"}) and f.bidsignore
    walked = _rel(walk(f, store), store)
    assert derived in walked
    assert "derivatives/x/dataset_description.json" not in walked
    assert derived not in _rel(walk(F(sub="01") | F(sub="03"), store), store)
    assert not any(p.startswith("sub-03/") for p in walked)
    g = (F(sub="01") | F(sub="03")) & F(bidsignore=False)
    assert not g.bidsignore
    assert any(p.startswith("sub-03/") for p in _rel(walk(g, store), store))
    assert _rel(walk(g, store), store) == _rel(
        walk(F(sub=["01", "03"], bidsignore=False), store), store
    )


def test_disagreeing_options_are_refused():
    with pytest.raises(ValueError, match="folders="):
        F(folders="code") | F(folders="derivatives")
    with pytest.raises(ValueError, match="bidsignore="):
        F(bidsignore=True) & ~F(bidsignore=False)
    with pytest.raises(ValueError, match="folders="):
        (F(folders="code") & F(sub=1)) | F(folders=[])
    f = F(folders="code") | F(folders={"code"}) & F(bidsignore=False)
    assert f.folders == {"code"} and f.bidsignore is False
    assert F().folders == frozenset() and F().bidsignore is True


@pytest.mark.parametrize(
    "f",
    [
        F(sub=1, RepetitionTime=2, include="*.nii.gz"),
        F(sub=1, folders="code") | ~F(ses=2, bidsignore=False),
        F(entities={"acq": "a"}, sidecar={"EchoTime": 1}, participants={"g": "a"}),
        F(suffix="T1w", associated={"sidecar"}) & F(task=Not("rest")),
    ],
)
def test_options_replaced_on_every_filter_of_an_expression(f):
    g = f._with_options(associated=True, folders=["code"], bidsignore=False)
    assert g._settings() == bf._Settings(
        frozenset(bf._ASSOCIATED_KINDS), frozenset({"code"}), False
    )
    # every leaf agrees, so the combination never raises; its expression
    # and its conditions are kept
    for leaf in g._leaves:
        assert leaf._options == g._options
    assert len(g._leaves) == len(f._leaves) and g._node == f._node
    names = [
        "sub-1/anat/sub-1_acq-a_T1w.nii.gz",
        "sub-1/ses-2/func/x_bold.json",
        "sub-2/anat/sub-2_T1w.json",
        "code/a.py",
    ]
    assert [g.matches(n) for n in names] == [f.matches(n) for n in names]
    for shown in ("associated=True", "folders=['code']", "bidsignore=False"):
        assert repr(g).count(shown) == len(g._leaves)
    assert pickle.loads(pickle.dumps(g))._settings() == g._settings()
    # an option left out keeps the filter's own; none given is the filter
    assert f._with_options() is f
    assert f._with_options(bidsignore=False)._settings().folders == (
        f._settings().folders
    )


def test_options_replace_disagreeing_ones():
    f = F(sub=1, folders="code")
    g = f._with_options(folders="derivatives") | F(folders="derivatives")
    assert g.folders == {"derivatives"}
    with pytest.raises(ValueError, match="folders="):
        f | F(folders="derivatives")
    # a filter shared in an expression stays one filter
    h = F(sub=1)
    shared = (h & F(ses=1)) | (h & F(ses=2))
    assert (
        len(shared._with_options(bidsignore=False)._leaves) == len(shared._leaves) == 3
    )


# -- the combination as an object ----------------------------------------------


def test_a_combination_is_a_filter():
    f, g, h = F(sub=1), F(ses=2), F(task="rest")
    for c in (f & g, f | g, ~f):
        assert isinstance(c, F)
    assert ~~f is f
    assert ~~(f | g) is not None and repr(~~(f | g)) == repr(f | g)
    assert (
        repr(f & g & h)
        == repr(f & (g & h))
        == ("BidsFilter(sub=1) & BidsFilter(ses=2) & BidsFilter(task='rest')")
    )
    assert repr((f | g) & h) == (
        "(BidsFilter(sub=1) | BidsFilter(ses=2)) & BidsFilter(task='rest')"
    )
    assert repr(f | g & h) == (
        "BidsFilter(sub=1) | BidsFilter(ses=2) & BidsFilter(task='rest')"
    )
    assert repr(~(f & g)) == "~(BidsFilter(sub=1) & BidsFilter(ses=2))"
    assert repr(F(sub=(s for s in ["01"]), RepetitionTime=2, folders="code")) == (
        "BidsFilter(sub=['01'], RepetitionTime=2, folders='code')"
    )
    assert repr(pickle.loads(pickle.dumps(~f | g))) == repr(~f | g)


def test_combining_with_something_else_is_refused():
    for other in (1, "sub-01", None, re.compile("x"), lambda p: True):
        with pytest.raises(TypeError, match="BidsFilter"):
            F() & other
        with pytest.raises(TypeError, match="BidsFilter"):
            other | F(sub=1) | F()


def test_matches_and_could_match():
    f = F(sub="01") | F(task="rest")
    assert f.could_match("sub-01") and f.could_match("sub-02")
    assert not (F(sub="01") & F(task="rest")).could_match("sub-02")
    assert not (~F(sub="01")).could_match("sub-01")
    assert not (~F(sub="01")).could_match("sub-01/ses-1/anat/sub-01_ses-1")
    assert (~F(sub="01", task="rest")).could_match("sub-01")
    assert (~F(participants={"group": "a"})).could_match("sub-01")
    assert f.matches("sub-02/func/sub-02_task-rest_bold.nii.gz") is True
    assert f.matches("sub-02/anat/sub-02_T1w.nii.gz") is False
    assert (~f).matches("sub-02/func/sub-02_task-rest_bold.nii.gz") is False
    # three-valued: a filter that reads files may match a name or not
    t1w = "sub-02/anat/sub-02_T1w.nii.gz"
    assert F(RepetitionTime=2).matches(t1w) is None
    assert (~F(RepetitionTime=2)).matches(t1w) is None
    assert (F(RepetitionTime=2) & F(sub="01")).matches(t1w) is False
    assert (F(RepetitionTime=2) | F(sub="02")).matches(t1w) is True
    assert (F(RepetitionTime=2) | F(sub="01")).matches(t1w) is None
    assert F(participants={"group": "a"}).matches(t1w) is None
    # a file without a subject has no row: every column is missing
    assert F(participants={"group": "a"}).matches("README") is False
    assert F(participants={"group": Missing}).matches("README") is True


# -- pruning -------------------------------------------------------------------


def _subjects_listed(listed_dirs):
    return {d.split("/")[2] for d in listed_dirs if d.count("/") >= 2}


def test_or_lists_a_folder_either_side_may_keep(store, listed_dirs):
    _kept(F(sub="01") | F(sub="03"), store)
    listed_dirs.clear()
    walk(F(sub="01", datatype="anat") | F(sub="03", datatype="anat"), store)
    assert _subjects_listed(listed_dirs) == {"sub-01", "sub-03"}
    listed_dirs.clear()
    walk(F(sub="01") | F(datatype="anat"), store)
    assert _subjects_listed(listed_dirs) == {"sub-01", "sub-02", "sub-03"}


def _covered(listed_dirs):
    """The directories whose entries a walk fetched: those it listed, and
    every directory below one it listed recursively."""
    folders = {"/combine"} | {
        "/combine/" + "/".join(rel.split("/")[:i])
        for rel in FILES
        for i in range(1, rel.count("/") + 1)
    }
    covered = set()
    for operation, directory in listed_dirs.calls:
        covered.add(directory)
        if operation == "find":
            covered |= {d for d in folders if d.startswith(directory + "/")}
    return covered


def test_and_lists_no_more_than_its_best_side(store, listed_dirs):
    for f, g in [
        (F(sub="01"), F(ses="1")),
        (F(datatype="anat"), F(sub=Not("02"))),
        (F(participants={"group": "a"}), F(ses="2")),
        (F(sub="02") | F(sub="03"), ~F(sub="03")),
    ]:
        covered = []
        for h in (f & g, f, g):
            listed_dirs.clear()
            _kept(h, store)
            covered.append(_covered(listed_dirs))
        assert len(covered[0]) <= min(map(len, covered[1:]))


def test_not_prunes_only_what_its_filter_keeps_whole(store, listed_dirs):
    # every file of sub-01 passes F(sub="01"), so ~ keeps none of them
    _kept(~F(sub="01"), store)
    listed_dirs.clear()
    walk(~F(sub="01"), store)
    assert not any(d.startswith("/combine/sub-01") for d in listed_dirs)
    listed_dirs.clear()
    walk(~F(sub="01", ses="1"), store)
    assert "/combine/sub-01/ses-2" in listed_dirs
    assert not any(d.startswith("/combine/sub-01/ses-1") for d in listed_dirs)
    # and every file of a subject in group a passes the participants filter
    listed_dirs.clear()
    _kept(~F(participants={"group": "a"}), store)
    assert _subjects_listed(listed_dirs) == {"sub-02"}
    # here sub-01 may hold a file the filter keeps: its anatomy
    listed_dirs.clear()
    walk(~F(sub="01", datatype="func"), store)
    assert "/combine/sub-01/ses-1/anat" in listed_dirs


def test_pruned_folders_are_never_listed(store, listed_dirs):
    # acq-c_T1w.json describes an image of sub-01 only: it is matched on
    # its own name, whatever is below, so sub-01 is not listed
    for f in (
        F(sub="02") & F(suffix="T1w"),
        F(sub="02", suffix="T1w") | F(sub="03", suffix="T1w"),
        F(sub="02") & F(datatype="anat"),
    ):
        listed_dirs.clear()
        assert "acq-c_T1w.json" not in _kept(f, store)
        assert not any(d.startswith("/combine/sub-01") for d in listed_dirs)


def test_a_companion_a_sidecar_filter_drops_follows_the_pruned_folders(
    tmp_path,
):
    # the headshape passes the names of F(ses={Missing, "1"}, X="a") but not
    # its sidecar filter, so whether it comes along with the ses-1 recording
    # depends on the acq-a recording in the pruned ses-2
    files = {
        "dataset_description.json": "{}",
        "sub-01/sub-01_acq-a_headshape.pos": "x",
        "sub-01/ses-1/meg/sub-01_ses-1_task-rest_meg.fif": "x",
        "sub-01/ses-1/meg/sub-01_ses-1_task-rest_meg.json": '{"X": "a"}',
        "sub-01/ses-2/meg/sub-01_ses-2_task-rest_acq-a_meg.fif": "x",
    }
    for rel, content in files.items():
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text(content)
    root = BidsPath(str(tmp_path))
    for f in (F(ses={Missing, "1"}, X="a"), F(ses={Missing, "1"}) & F(X="a")):
        walked = _rel(walk(f, root), root)
        assert walked == _rel(f.select([root / r for r in files], root=root), root)
        assert "sub-01/sub-01_acq-a_headshape.pos" not in walked
