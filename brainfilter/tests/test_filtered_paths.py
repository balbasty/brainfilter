"""Filtered paths: a path carries a filter, as it carries its mode (#87).

The state of a filtered path (`filter`, `virtual`, `with_filter`), how it
propagates to derived paths, and, on a dataset, the filtered listings,
sync, async in a worker thread and natively async.
"""

import copy
import inspect
import pickle

import pytest

from brainfilter import AsyncBidsPath, BidsFilter, BidsPath, Not, PureBidsPath
from brainfilter._family import in_family
from brainfilter.filetypes import (
    AsyncBidsParticipantsFile,
    BidsParticipantsFile,
    BidsSidecarFile,
)
from brainfilter.tests.conftest import (
    DATASET,
    URL,
    files,
    rel,
    run,
)

FAMILIES = [BidsPath, AsyncBidsPath]


# -- state -----------------------------------------------------------------------


@pytest.mark.parametrize("cls", FAMILIES)
def test_a_path_has_no_filter_by_default(cls):
    p = cls("ds")
    assert p.filter is None and p.virtual is False
    assert p._bare() is p
    assert p.with_filter(None) == p and p.with_filter(None).filter is None


@pytest.mark.parametrize("cls", FAMILIES)
def test_with_filter_takes_a_filter_or_conditions(cls):
    f = BidsFilter(sub=1)
    p = cls("ds/never/listed")  # nothing is read
    assert repr(p.with_filter(f).filter) == repr(f)
    assert repr(p.with_filter(sub=1).filter) == "BidsFilter(sub=1)"
    both = p.with_filter(f, datatype="anat").filter
    assert repr(both) == "BidsFilter(sub=1) & BidsFilter(datatype='anat')"
    assert repr(p.with_filter().filter) == "BidsFilter()"
    with pytest.raises(TypeError, match="a mapping of its keywords or None"):
        p.with_filter("sub-01")
    # a mapping is the BidsFilter of its keywords
    assert repr(p.with_filter({"sub": 1}).filter) == "BidsFilter(sub=1)"
    with pytest.raises(TypeError, match="no other argument"):
        p.with_filter(None, virtual=True)
    with pytest.raises(TypeError, match="no other argument"):
        p.with_filter(None, sub=1)
    with pytest.raises(TypeError, match="unknown keywords"):
        p.with_filter(nope=1)


@pytest.mark.parametrize("cls", FAMILIES)
def test_with_filter_gives_the_options(cls):
    p = cls("ds").with_filter(
        BidsFilter(sub=1, associated=True), folders="code", bidsignore=False
    )
    settings = p.filter._settings()
    assert settings.folders == {"code"} and settings.bidsignore is False
    assert settings.associated  # the filter's own, kept
    q = p.with_filter(associated=False)
    assert not q.filter._settings().associated
    assert repr(q.filter) == repr(p.filter._with_options(associated=False))


@pytest.mark.parametrize("cls", FAMILIES)
def test_a_second_filter_combines_with_the_first(cls):
    p = cls("ds").with_filter(sub=1)
    q = p.with_filter(datatype="anat")
    assert repr(q.filter) == "BidsFilter(sub=1) & BidsFilter(datatype='anat')"
    assert repr(p.filter) == "BidsFilter(sub=1)"  # p is unchanged
    # options given apply to both
    r = p.with_filter(BidsFilter(ses=2), folders="code")
    assert all(leaf.folders == {"code"} for leaf in r.filter._leaves)
    # options that disagree are refused, as in `f & g`
    a = cls("ds").with_filter(BidsFilter(folders="code"))
    with pytest.raises(ValueError, match="folders="):
        a.with_filter(BidsFilter(folders="derivatives"))
    assert a.with_filter(
        BidsFilter(folders="derivatives"), folders="sourcedata"
    ).filter.folders == {"sourcedata"}
    # None removes the filter
    assert q.with_filter(None).filter is None
    assert q.with_filter(None)._filt is None


@pytest.mark.parametrize("cls", FAMILIES)
def test_virtual_is_kept_unless_given(cls):
    p = cls("ds").with_filter(sub=1, virtual=True)
    assert p.virtual
    assert p.with_filter(datatype="anat").virtual  # never widened
    assert not p.with_filter(datatype="anat", virtual=False).virtual
    assert not cls("ds").with_filter(sub=1).virtual
    # the same filter, made virtual
    v = cls("ds").with_filter(sub=1).with_filter(virtual=True)
    assert v.virtual and repr(v.filter) == "BidsFilter(sub=1)"


@pytest.mark.parametrize("cls", FAMILIES)
def test_a_new_filter_keeps_the_anchor_and_starts_afresh(cls):
    p = cls("ds").with_filter(sub=1)
    child = p / "sub-01"
    q = child.with_filter(datatype="anat")
    assert q._filt is not p._filt
    assert q._filt.anchor == p._filt.anchor == cls("ds")
    assert q._filt.anchor.filter is None


# -- propagation -----------------------------------------------------------------


@pytest.mark.parametrize("cls", FAMILIES)
def test_derived_paths_carry_the_filter(cls):
    p = cls("ds", mode="w").with_filter(sub=1, virtual=True)
    filt = p._filt
    derived = [
        p / "sub-01",
        p / "sub-01" / "anat",
        (p / "sub-01").parent,
        p.with_mode("r"),
        p / "participants.tsv",
        (p / "sub-01/anat/sub-01_T1w.nii.gz").with_extension(".json"),
        (p / "sub-01/anat/sub-01_T1w.nii.gz").with_subject("02"),
        p.joinpath("a", "b"),
        copy.copy(p),
    ]
    for q in derived:
        assert q._filt is filt, q
        assert q.virtual and repr(q.filter) == "BidsFilter(sub=1)"
    assert p.with_mode("r").mode == "r"
    # the class is still picked from the name
    table = p / "participants.tsv"
    assert isinstance(table, (BidsParticipantsFile, AsyncBidsParticipantsFile))
    sidecar = (p / "sub-01/anat/sub-01_T1w.nii.gz").with_extension(".json")
    assert type(sidecar).__name__.endswith("BidsSidecarFile")
    assert isinstance(sidecar, BidsSidecarFile) is (cls is BidsPath)


@pytest.mark.parametrize("cls", FAMILIES)
def test_the_filter_is_not_part_of_equality(cls):
    p = cls("ds/sub-01")
    q = p.with_filter(sub=1, virtual=True)
    assert p == q and hash(p) == hash(q)
    assert {p: 1}[q] == 1


@pytest.mark.parametrize("cls", FAMILIES)
def test_the_repr_shows_the_filter(cls):
    name = cls.__name__
    assert repr(cls("ds").with_filter(sub=1)) == (
        f"{name}('ds', filter=BidsFilter(sub=1))"
    )
    assert repr(cls("ds", mode="w").with_filter(sub=1, virtual=True)) == (
        f"{name}('ds', mode='w', filter=BidsFilter(sub=1), virtual=True)"
    )


@pytest.mark.parametrize("cls", FAMILIES)
def test_a_pickled_or_deep_copied_path_keeps_its_filter(cls):
    p = (
        cls("ds", mode="w").with_filter(
            BidsFilter(sub=1) | BidsFilter(ses=2), virtual=True, associated=True
        )
        / "sub-01"
    )
    p._filt.facts = "learnt"
    for q in (pickle.loads(pickle.dumps(p)), copy.deepcopy(p)):
        assert q == p and q.mode == "w" and q.virtual
        assert repr(q.filter) == repr(p.filter)
        assert q.filter._settings() == p.filter._settings()
        assert q._filt is not p._filt and q._filt.facts is None
        assert q._filt.anchor == cls("ds") and q._filt.anchor.filter is None


@pytest.mark.parametrize("cls", FAMILIES)
def test_the_constructor_takes_a_filter(cls):
    f = BidsFilter(sub=1)
    p = cls("ds", filter=f)
    assert repr(p.filter) == repr(f) and not p.virtual
    assert cls("ds", filter=f, virtual=True).virtual
    assert cls("ds", virtual=True).filter is not None
    # a filtered path keeps its filter, shared
    q = cls(p)
    assert q._filt is p._filt
    r = cls(p, filter=BidsFilter(ses=2))
    assert repr(r.filter) == "BidsFilter(sub=1) & BidsFilter(ses=2)"
    with pytest.raises(TypeError, match="pure path"):
        PureBidsPath("ds", virtual=True)
    assert BidsPath(PureBidsPath("ds")).filter is None


@pytest.mark.parametrize(
    "cls,other",
    [
        (BidsPath, AsyncBidsPath),
        (AsyncBidsPath, BidsPath),
    ],
)
def test_a_path_of_the_other_family_keeps_the_filter(cls, other):
    p = cls("ds", mode="w").with_filter(sub=1, virtual=True) / "sub-01"
    p._filt.facts = "learnt"
    q = in_family(p, other)
    assert isinstance(q, other) and q == p and q.mode == "w"
    assert q.virtual and repr(q.filter) == repr(p.filter)
    assert isinstance(q._filt.anchor, other) and q._filt.anchor == cls("ds")
    assert q._filt.facts is None
    assert in_family(p.with_filter(None), other).filter is None


# -- listings --------------------------------------------------------------------


def test_iterdir_shows_what_the_filter_may_keep(family):
    ds = family(URL).with_filter(datatype="anat")
    children = run(ds.iterdir())
    assert rel(children) == ["sub-01", "sub-02", "sub-03"]
    assert all(c._filt is ds._filt for c in children)
    # a folder below which the filter may keep something is listed, though
    # it may turn out empty (the cheap rule of could_match)
    assert rel(run((ds / "sub-02").iterdir())) == [
        "sub-02/ses-1",
        "sub-02/ses-2",
    ]
    assert rel(run((ds / "sub-02/ses-2").iterdir())) == []
    assert rel(run((ds / "sub-01/anat").iterdir())) == [
        "sub-01/anat/sub-01_T1w.json",
        "sub-01/anat/sub-01_T1w.nii.gz",
    ]
    top = family(URL).with_filter(BidsFilter())
    assert rel(run(top.iterdir())) == [
        "README",
        "dataset_description.json",
        "participants.tsv",
        "sub-01",
        "sub-02",
        "sub-03",
        "task-rest_bold.json",
    ]


def test_a_folder_the_filter_rules_out_lists_nothing(family):
    ds = family(URL).with_filter(sub="01")
    for folder in ("sub-02", "sub-02/ses-1", "code", ".git", "derivatives"):
        assert run((ds / folder).iterdir()) == []
        assert run((ds / folder).rglob("*")) == []
    # ... but it is there: direct access sees the whole store
    assert run((ds / "sub-02/ses-1/anat/sub-02_ses-1_T1w.nii.gz").exists())
    with pytest.raises(OSError):  # as the bare path's iterdir
        run((ds / "sub-01/nope").iterdir())


FILTERS = [
    BidsFilter(),
    BidsFilter(sub="01"),
    BidsFilter(datatype="anat"),
    BidsFilter(ses="2"),
    BidsFilter(suffix="T1w") | BidsFilter(task="rest"),
    BidsFilter(sub=Not("02"), extension=".nii.gz"),
    BidsFilter(kind="data"),
    BidsFilter(participants={"group": "a"}, suffix="T1w"),
    BidsFilter(folders="derivatives", desc="x"),
    BidsFilter(include="sub-0[13]/*", exclude="*.json"),
]


@pytest.mark.parametrize("f", FILTERS)
def test_the_files_of_rglob_are_select(family, local_copy, f):
    ds = family(URL).with_filter(f)
    listed = run(ds.rglob("*"))
    assert files(listed) == f.select(list(DATASET), root=local_copy)
    # the folders are those the filter may keep something in
    for folder in set(rel(listed)) - set(DATASET):
        assert f.could_match(folder), folder
        assert not folder.startswith((".git", "code"))
    assert all(p._filt is ds._filt for p in listed)


@pytest.mark.parametrize(
    "pattern",
    [
        "*",
        "*/",
        "**",
        "**/",
        "**/*",
        "sub-*",
        "sub-0[12]/**/*.json",
        "**/anat/*",
        "**/*.nii.gz",
        "sub-01/*/",
        "sub-02/ses-*/**",
        "README",
        "sub-01/anat/sub-01_T1w.nii.gz",
        "nope/*",
        "[!s]*",
        "**/*_bold*",
        "sub-03/meg/*.ds/*",
        "*.json",
        "sub-0?",
        "**/func/",
        "derivatives/*/sub-*",
        "code/*",
        "sub-01/./anat/*",
    ],
)
def test_glob_matches_as_pathlib_does(family, pattern):
    # with every file and folder considered, a filtered glob is the glob
    everything = family(URL).with_filter(
        folders=["code", "derivatives", "sourcedata", "stimuli"],
        bidsignore=False,
    )
    bare = everything.with_filter(None)
    expected = [r for r in rel(run(bare.glob(pattern))) if not r.startswith(".git")]
    assert rel(run(everything.glob(pattern))) == expected
    expected = [r for r in rel(run(bare.rglob(pattern))) if not r.startswith(".git")]
    assert rel(run(everything.rglob(pattern))) == expected
    # type=: bagof-paths' glob, each path asked what it is
    for kind in ("file", "dir"):
        for glob in ("glob", "rglob"):
            found = run(getattr(bare, glob)(pattern))
            expected = rel(
                [p for p in found if run(p.is_file() if kind == "file" else p.is_dir())]
            )
            assert rel(run(getattr(bare, glob)(pattern, type=kind))) == (expected), (
                glob,
                kind,
            )
            expected = [r for r in expected if not r.startswith(".git")]
            assert rel(run(getattr(everything, glob)(pattern, type=kind))) == (
                expected
            ), (glob, kind)


def test_glob_is_case_sensitive_as_asked(family):
    ds = family(URL).with_filter(datatype="anat")
    assert run(ds.glob("SUB-*")) == []
    assert rel(run(ds.glob("SUB-*", case_sensitive=False))) == [
        "sub-01",
        "sub-02",
        "sub-03",
    ]


def test_a_bad_pattern_raises_as_in_pathlib(family):
    ds = family(URL).with_filter(sub="01")
    with pytest.raises(ValueError, match="Unacceptable pattern"):
        run(ds.glob(""))
    with pytest.raises(NotImplementedError, match="Non-relative"):
        run(ds.glob("/sub-01"))
    with pytest.raises(NotImplementedError, match="'..'"):
        run(ds.glob("sub-01/../*"))
    with pytest.raises(TypeError, match="glob pattern"):
        run(ds.glob(3))


def test_symbolic_links_are_not_followed(family):
    ds = family(URL).with_filter(sub="01")
    with pytest.raises(NotImplementedError, match="symbolic links"):
        run(ds.glob("*", recurse_symlinks=True))
    with pytest.raises(NotImplementedError, match="symbolic links"):
        run(ds.rglob("*", recurse_symlinks=True))
    with pytest.raises(NotImplementedError, match="symbolic links"):
        run(ds.walk(follow_symlinks=True))


def test_walk_is_filtered_and_prunes(family):
    ds = family(URL).with_filter(datatype="anat")
    rows = [(rel([p])[0], sorted(d), sorted(f)) for p, d, f in run(ds.walk())]
    assert rows[0] == (".", ["sub-01", "sub-02", "sub-03"], [])
    assert ("sub-01", ["anat"], []) in rows
    assert ("sub-01/anat", [], ["sub-01_T1w.json", "sub-01_T1w.nii.gz"]) in rows
    assert not [r for r in rows if "func" in r[0] or "meg" in r[0]]
    # bottom-up: every folder after the folders below it
    up = [rel([p])[0] for p, _, _ in run(ds.walk(top_down=False))]
    assert sorted(up) == sorted(r[0] for r in rows)
    assert up.index("sub-01/anat") < up.index("sub-01") < up.index(".")
    # pruning dirnames in place, top-down
    seen = []

    async def apruned():
        async for path, dirnames, _ in ds.walk():
            seen.append(rel([path])[0])
            dirnames[:] = [d for d in dirnames if d != "sub-02"]

    if family is BidsPath:
        for path, dirnames, _ in ds.walk():
            seen.append(rel([path])[0])
            dirnames[:] = [d for d in dirnames if d != "sub-02"]
    else:
        run(apruned())
    assert not [s for s in seen if s.startswith("sub-02")]
    assert "sub-03/anat" in seen


def test_subjects_and_sessions_are_filtered(family):
    ds = family(URL).with_filter(sub=["01", "02"])
    assert run(ds.subjects()) == ["01", "02"]
    assert run(ds.sessions()) == ["1", "2"]
    assert run(family(URL).with_filter(ses="2").sessions()) == ["2"]
    assert run(family(URL).with_filter(sub="03").sessions()) == []
    assert run(ds.keys()) == ["sub-01", "sub-02"]


def test_names_are_judged_from_the_dataset_root(family):
    # from a folder below the root, the root is found above it
    sub = family(f"{URL}/sub-01").with_filter(include="sub-01/anat/*")
    assert files(run(sub.rglob("*"))) == [
        "sub-01/anat/sub-01_T1w.json",
        "sub-01/anat/sub-01_T1w.nii.gz",
    ]
    assert sub._filt.root == BidsPath(URL)
    # a derivatives/<pipeline>/ folder is a root, with no description
    prep = family(f"{URL}/derivatives/prep").with_filter(sub="01", desc="x")
    assert files(run(prep.rglob("*"))) == [
        "derivatives/prep/sub-01/anat/sub-01_desc-x_T1w.nii.gz",
    ]
    # an anchor in an optional folder asks for it
    code = family(f"{URL}/code").with_filter()
    assert files(run(code.rglob("*"))) == ["code/run.py"]


def test_a_dataset_without_a_description_is_rooted_where_asked(family):
    ds = family("memory://bare/sub-01").with_filter(include="anat/*")
    assert rel(run(ds.rglob("*")), "memory://bare") == [
        "sub-01/anat",
        "sub-01/anat/sub-01_T1w.nii.gz",
    ]
    assert ds._filt.root == BidsPath("memory://bare/sub-01")


def test_paths_outside_the_root_are_not_filtered(family):
    ds = family(f"{URL}/sub-01").with_filter(sub="02")
    assert ds._filt.root is None
    run(ds.iterdir())
    assert ds._filt.root == BidsPath(URL)
    above = rel(run(ds.parent.parent.iterdir()), "memory://")
    assert "filtered" in above


def test_a_listing_in_a_block_sees_its_files(family):
    ds = family(URL, mode="w").with_filter(sub="04")
    new = "sub-04/anat/sub-04_T1w.json"

    async def ablock():
        async with ds:
            await (ds / new).write({"Level": 1})
            return (
                rel([p async for p in ds.rglob("*")]),
                await ds.subjects(),
            )

    if family is BidsPath:
        with ds:
            (ds / new).write({"Level": 1})
            inside = rel(ds.rglob("*")), ds.subjects()
    else:
        inside = run(ablock())
    assert inside == (["sub-04", "sub-04/anat", new], ["04"])


def test_the_check_catches_a_filtered_path_listed_by_bagof(filtered_store):
    from bagof.paths import Path

    ds = BidsPath(URL).with_filter(sub="01")
    with pytest.raises(pytest.fail.Exception, match="listed the filtered"):
        list(Path.glob(ds, "*"))


# -- the cache of a selection ----------------------------------------------------

CACHED = [
    BidsFilter(suffix="bold", associated=True),
    BidsFilter(sub="01", associated={"sidecar"}),
    BidsFilter(RepetitionTime=2),
    BidsFilter(sub="02", RepetitionTime=3, associated=True),
    BidsFilter(participants={"group": "a"}, associated={"table", "dataset"}),
]


@pytest.mark.parametrize("f", CACHED)
def test_the_files_of_a_cached_rglob_are_select(family, local_copy, f):
    assert family(URL).with_filter(f)._filt.cached
    selected = f.select(list(DATASET), root=local_copy)
    ds = family(URL).with_filter(f)
    assert files(run(ds.rglob("*"))) == selected
    assert files(run(ds.rglob("*"))) == selected  # from the cache
    # from a folder: the files of the selection below it
    sub = family(f"{URL}/sub-01").with_filter(f)
    assert files(run(sub.rglob("*"))) == [
        r for r in selected if r.startswith("sub-01/")
    ]
    names = [p.name for p in run(ds.iterdir())]
    assert names == sorted(names)
    for path, dirnames, filenames in run(ds.walk()):
        assert dirnames == sorted(dirnames) and filenames == sorted(filenames)


def _write_file(path, content):
    """Write a JSON file through brainfilter, sync or async."""
    return run(path.write(content))


def test_a_write_updates_the_cache(family):
    ds = family(URL, mode="w").with_filter(suffix="bold", associated={"sidecar"})
    new = "sub-01/func/sub-01_task-rest_bold.json"
    assert new not in rel(run(ds.rglob("*")))
    _write_file(ds / new, {"X": 1})
    assert new in rel(run(ds.rglob("*")))
    assert new in rel(run((ds / "sub-01/func").iterdir()))
    run((ds / new).unlink())
    assert new not in rel(run(ds.rglob("*")))


def test_a_write_decides_a_sidecar_filter(family):
    ds = family(URL, mode="w").with_filter(RepetitionTime=3)
    bold = "sub-02/ses-2/func/sub-02_ses-2_task-rest_bold.nii.gz"
    assert bold in rel(run(ds.rglob("*")))
    _write_file(ds / bold.replace(".nii.gz", ".json"), {"RepetitionTime": 4})
    assert bold not in rel(run(ds.rglob("*")))


def test_an_external_change_is_not_seen_until_a_new_filter(family):
    from fsspec.implementations.memory import MemoryFileSystem

    ds = family(URL).with_filter(suffix="T1w", associated=True)
    before = rel(run(ds.rglob("*")))
    # written past brainfilter, on the store itself
    MemoryFileSystem().pipe("/filtered/sub-03/anat/sub-03_T1w.json", b"{}")
    assert rel(run(ds.rglob("*"))) == before
    again = ds.with_filter(associated=True)  # a new cache
    assert "sub-03/anat/sub-03_T1w.json" in rel(run(again.rglob("*")))


def test_a_write_from_another_thread_is_seen(filtered_store):
    import threading

    ds = BidsPath(URL, mode="w").with_filter(suffix="T1w", associated=True)
    new = "sub-03/anat/sub-03_T1w.json"
    assert new not in rel(ds.rglob("*"))
    thread = threading.Thread(target=lambda: (ds / new).write({"A": 1}))
    thread.start()
    thread.join()
    assert new in rel(ds.rglob("*"))


def test_a_folder_changed_has_the_dataset_walked_again(family):
    from fsspec.implementations.memory import MemoryFileSystem

    ds = family(URL, mode="w").with_filter(sub="04", associated=True)
    assert run(ds.rglob("*")) == []
    # written past brainfilter: not seen
    MemoryFileSystem().pipe("/filtered/sub-04/anat/sub-04_T1w.nii.gz", b"x")
    assert run(ds.rglob("*")) == []
    # a folder made through any path: the dataset is listed again
    run((ds.with_filter(None) / "sub-04/func").mkdir())
    listed = rel(run(ds.rglob("*")))
    assert {"sub-04/anat/sub-04_T1w.nii.gz", "sub-04/func"} <= set(listed)
    assert "dataset_description.json" in listed  # with its files


def test_a_block_is_shown_on_top_of_the_cache(family):
    ds = family(URL, mode="w").with_filter(suffix="T1w", associated={"sidecar"})
    new = "sub-03/anat/sub-03_T1w.json"
    before = rel(run(ds.rglob("*")))
    assert new not in before

    class Discard(Exception):
        pass

    async def ablock():
        async with ds:
            await (ds / new).write({"A": 1})
            seen = rel([p async for p in ds.rglob("*")])
            raise Discard(seen)

    with pytest.raises(Discard) as raised:
        if family is BidsPath:
            with ds:
                (ds / new).write({"A": 1})
                raise Discard(rel(ds.rglob("*")))
        else:
            run(ablock())
    assert new in raised.value.args[0]
    # discarded: the cache never held it
    assert rel(run(ds.rglob("*"))) == before


def test_a_cache_is_shared_by_derived_paths_not_by_a_new_filter(filtered_store):
    ds = BidsPath(URL).with_filter(suffix="T1w", associated=True)
    list((ds / "sub-01").iterdir())
    assert ds._filt.cache is not None
    assert (ds / "sub-02").parent._filt.cache is ds._filt.cache
    assert ds.with_filter(associated=True)._filt.cache is None
    copied = pickle.loads(pickle.dumps(ds))
    assert copied._filt.cache is None and copied._filt.root is None


# -- navigation, and the members acting on a whole tree --------------------------


@pytest.mark.parametrize("cached", [False, True])
def test_navigation_sees_the_whole_store(family, cached):
    # a data file's sidecar is read, though the filter lists no JSON file
    ds = family(URL).with_filter(
        kind="data", associated=None if not cached else {"data"}
    )
    t1w = ds / "sub-01/anat/sub-01_T1w.nii.gz"
    sidecars = run(t1w.sidecars)
    assert rel(sidecars) == ["sub-01/anat/sub-01_T1w.json"]
    assert all(s._filt is ds._filt for s in sidecars)
    assert run(t1w.sidecar)["EchoTime"] == 1
    bold = ds / "sub-01/func/sub-01_task-rest_bold.nii.gz"
    assert run(bold.sidecar)["RepetitionTime"] == 2
    assert rel(run(bold.companions)) == [
        "sub-01/func/sub-01_task-rest_events.tsv",
    ]
    assert run(bold.companion("events")) is not None
    # direct access, too
    assert run((ds / "sub-01/anat/sub-01_T1w.json").exists())
    assert run((ds / "README").read_text()) == "x"


def test_members_acting_on_a_tree_work_without_the_filter(family):
    ds = family(URL, mode="w").with_filter(sub="01")
    old = ds / "sub-02/ses-1/anat/sub-02_ses-1_T1w.nii.gz"
    moved = run(old.move(ds / "sub-02/moved.nii.gz"))
    assert moved._filt is ds._filt and run(moved.exists())
    assert not run(old.exists())
    run((ds / "sub-02/ses-1/anat").rmdir())
    run((ds / "sub-03").rmdir(recursive=True))
    assert not run((ds / "sub-03").exists())
    copied = run((ds / "README").copy(ds / "README.txt"))
    assert copied._filt is ds._filt and run(copied.read_text()) == "x"
    into = run((ds / "README").copy_into(ds / "code"))
    assert rel([into]) == ["code/README"]
    # a filtered folder is copied file by file (#89)
    tree = run((ds / "sub-01").copy(ds / "sub-09"))
    assert tree._filt is ds._filt
    assert run((ds / "sub-09/anat/sub-01_T1w.nii.gz").read_text()) == "x"


# the keyword-only parameters a listing member adds to bagof-paths' own
EXTRA = {
    "iterdir": ("filter",),
    "walk": ("filter",),
    "glob": ("type", "filter"),
    "rglob": ("type", "filter"),
    "copy": ("filter",),
    "copy_into": ("filter",),
    "download_to": ("filter",),
}


@pytest.mark.parametrize(
    "mixin,base",
    [
        ("FilteredMixin", "Path"),
        ("AsyncFilteredMixin", "AsyncPath"),
    ],
)
def test_overrides_keep_the_signatures_of_bagof(mixin, base):
    # guard_members wraps the first definition of each write member: an
    # override must take what bagof-paths' member takes, sync or async alike;
    # a listing member may add keyword-only parameters after them (`type=`
    # of glob and rglob, the per-call `filter=`), defaulting to None, and
    # so may the copies (their `filter=`, #89)
    import bagof.paths

    from brainfilter import _filtered
    from brainfilter._mode import _COPIES, _MEMBERS

    ours, theirs = getattr(_filtered, mixin), getattr(bagof.paths, base)
    checked = []
    for name, member in vars(ours).items():
        if name.startswith("_") or not callable(member):
            continue
        if not hasattr(theirs, name):
            continue
        real = getattr(theirs, name)

        def shape(function):
            return [
                (p.name, p.kind, p.default)
                for p in inspect.signature(function).parameters.values()
            ]

        mine, bagofs = shape(member), shape(real)
        assert mine[: len(bagofs)] == bagofs, name
        for added, kind, default in mine[len(bagofs) :]:
            assert name not in _MEMBERS or name in _COPIES, name
            assert added in EXTRA.get(name, ()), (name, added)
            assert (kind, default) == (inspect.Parameter.KEYWORD_ONLY, None)
        if name in _MEMBERS:
            assert inspect.iscoroutinefunction(member) is (
                inspect.iscoroutinefunction(real)
            ), name
        checked.append(name)
    assert {
        "rmdir",
        "rename",
        "replace",
        "move",
        "move_into",
        "copy",
        "copy_into",
        "download_to",
        "iterdir",
        "glob",
        "rglob",
        "walk",
    } <= set(checked)


# -- random datasets, every family -----------------------------------------------


def _random_case(seed):
    """A random dataset (with a description), and filters to list it with."""
    import random

    from brainfilter._names import OPTIONAL_FOLDERS
    from brainfilter.tests.test_pattern import (
        TAGGED,
        _random_associated,
        _random_filter,
        _random_listing,
        _write_dataset,
    )

    rng = random.Random(seed)
    listing = sorted(
        {
            *_random_listing(seed),
            *rng.sample(TAGGED, 6),
            "dataset_description.json",
        }
    )
    if rng.random() < 0.6:
        listing = sorted({*listing, ".bidsignore"})
    root = BidsPath(f"memory://random{seed}")
    _write_dataset(root, listing, rng)
    cases = []
    for _ in range(4):
        options = {}
        if rng.random() < 0.5:
            options["associated"] = _random_associated(rng)
        if rng.random() < 0.3:
            options["folders"] = OPTIONAL_FOLDERS
        cases.append((_random_filter(rng, content=rng.random() < 0.5), options))
    # a subject folder that is no dataset root of its own
    subjects = sorted(
        {p.split("/")[0] for p in listing if p.startswith("sub-")}
        - {p.split("/")[0] for p in listing if p.endswith("/dataset_description.json")}
    )
    folder = rng.choice(subjects) if subjects else ""
    return root, cases, folder


@pytest.mark.parametrize("seed", range(16))
def test_rglob_is_select_on_random_datasets(filtered_store, seed):
    # from the root and from a subject folder, in both modes, the files of
    # rglob("*") are those select keeps of the whole listing (below it)
    root, cases, folder = _random_case(seed)
    listing = [p for p in root.rglob("*") if p.is_file()]
    for f, options in cases:
        expected = rel(f.select(listing, root=root, **options), str(root))
        for top in ("", folder):
            below = [r for r in expected if r.startswith(f"{top}/") or not top]
            for virtual in (False, True):
                path = (root / top if top else root).with_filter(
                    f, virtual=virtual, **options
                )
                got = rel(path.rglob("*", type="file"), str(root))
                assert got == below, (f, options, top, virtual)


@pytest.mark.anyio
@pytest.mark.parametrize("seed", range(4))
async def test_async_rglob_is_select_on_random_datasets(filtered_store, seed):
    root, cases, folder = _random_case(100 + seed)
    listing = [p for p in root.rglob("*") if p.is_file()]
    for f, options in cases:
        expected = rel(f.select(listing, root=root, **options), str(root))
        for top in ("", folder):
            below = [r for r in expected if r.startswith(f"{top}/") or not top]
            path = AsyncBidsPath(str(root / top if top else root)).with_filter(
                f, virtual=top == folder, **options
            )
            assert (
                rel([p async for p in path.rglob("*", type="file")], str(root)) == below
            )
            assert (
                rel([p async for p in path.rglob("*") if await p.is_file()], str(root))
                == below
            )
