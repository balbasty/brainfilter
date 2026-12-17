"""The keywords of the listings: `type=` of `glob`/`rglob`, and `filter=` (#87).

`type="file"` (`"dir"`) keeps the files (the folders) a listing gives, as
the listing says, with no request; `filter=` selects further for one call:
`p.rglob("*", filter=g)` is `p.with_filter(g).rglob("*")`, the options `g`
sets overriding the path's, and the paths it yields keep the path's own
filter. Both run sync, async in a worker thread and natively async.
"""

import asyncio
import os
import sys

import pytest

from brainfilter import AsyncBidsPath, BidsFilter, BidsPath
from brainfilter.tests.conftest import DATASET, URL, rel, run, write_files


def _kind(paths, kind):
    """The paths bagof-paths says are of `kind`, each asked afresh (an oracle)."""

    def of(path):
        bare = path.with_filter(None)
        return run(bare.is_file() if kind == "file" else bare.is_dir())

    return [p for p in paths if of(p)]


FILTERED = [
    None,  # no filter
    {"sub": "01"},  # streaming
    {"sub": "01", "associated": True},  # cached
    {"sub": "03"},  # a .ds recording
    {"sub": ["01", "02"], "virtual": True},  # virtual
    {"suffix": "T1w", "associated": True, "virtual": True},  # virtual, cached
]


def _path(family, case):
    if case is None:
        return family(URL)
    case = dict(case)
    virtual = case.pop("virtual", False)
    return family(URL).with_filter(BidsFilter(**case), virtual=virtual)


# -- type= -----------------------------------------------------------------------


@pytest.mark.parametrize("case", FILTERED)
def test_type_keeps_the_files_or_the_folders(family, case):
    ds = _path(family, case)
    if case is not None:
        assert ds._filt.cached is bool(case.get("associated") or case.get("virtual"))
    everything = run(ds.rglob("*"))
    for kind in ("file", "dir"):
        got = run(ds.rglob("*", type=kind))
        assert rel(got) == rel(_kind(everything, kind)), kind
        assert all(p._filt is ds._filt for p in got)
    assert run(ds.rglob("*", type=None)) == everything
    files = rel(run(ds.rglob("*", type="file")))
    assert set(files) <= set(DATASET)
    if case == {"sub": "03"}:
        # the files of a directory recording are files, the recording a folder
        assert "sub-03/meg/sub-03_task-rest_meg.ds/a.meg4" in files
        assert "sub-03/meg/sub-03_task-rest_meg.ds" in rel(
            run(ds.rglob("*", type="dir"))
        )


@pytest.mark.parametrize("case", FILTERED)
def test_type_of_glob_and_the_order_of_a_listing(family, case):
    ds = _path(family, case)
    for kind in ("file", "dir"):
        for pattern in ("*", "**", "sub-0*/**", "*/"):
            everything = run(ds.glob(pattern))
            got = run(ds.glob(pattern, type=kind))
            # the order of the listing, the paths of the other kind left out
            assert got == [p for p in everything if p in got], (pattern, kind)
            assert rel(got) == rel(_kind(everything, kind)), (pattern, kind)
    # "**" gives the path itself, a folder
    assert ds in run(ds.glob("**", type="dir"))
    assert ds not in run(ds.glob("**", type="file"))


def test_type_gives_a_generator_as_glob_does(family):
    for ds in (family(URL), family(URL).with_filter(sub="01")):
        listing = ds.rglob("*", type="file")
        if family is BidsPath:
            assert hasattr(listing, "__next__")
        else:
            assert hasattr(listing, "__aiter__")
        assert run(listing)


@pytest.mark.parametrize("bad", ["files", "directory", "", 1, True, str])
def test_a_bad_type_raises(family, bad):
    for ds in (family(URL), family(URL).with_filter(sub="01")):
        with pytest.raises(ValueError, match="'file', 'dir' or None"):
            ds.glob("*", type=bad)  # before the listing is iterated
        with pytest.raises(ValueError, match="'file', 'dir' or None"):
            ds.rglob("*", type=bad)


@pytest.mark.parametrize("associated", [None, True])
def test_a_file_a_block_holds_is_a_file(filtered_store, associated):
    ds = BidsPath(URL, mode="w").with_filter(sub="01", associated=associated)
    new = "sub-01/anat/sub-01_acq-n_T1w.json"
    with ds:
        (ds / new).write({"A": 1})
        assert new in rel(ds.rglob("*", type="file"))
        assert new not in rel(ds.rglob("*", type="dir"))
        assert "sub-01/anat" in rel(ds.rglob("*", type="dir"))


def test_a_file_a_block_holds_is_a_file_async(filtered_store):
    async def main():
        ds = AsyncBidsPath(URL, mode="w").with_filter(sub="01")
        new = "sub-01/anat/sub-01_acq-n_T1w.json"
        async with ds:
            await (ds / new).write({"A": 1})
            files = [p async for p in ds.rglob("*", type="file")]
            assert new in rel(files)

    asyncio.run(main())


def _linked(tmp_path):
    write_files(
        str(tmp_path),
        {
            "dataset_description.json": "{}",
            "sub-01/anat/sub-01_T1w.nii.gz": "x",
            "elsewhere/sub-09/anat/sub-09_T1w.nii.gz": "x",
        },
    )
    anat = tmp_path / "sub-01" / "anat"
    os.symlink(tmp_path / "elsewhere" / "sub-09", tmp_path / "sub-09")
    os.symlink(anat / "sub-01_T1w.nii.gz", anat / "sub-01_acq-l_T1w.nii.gz")
    os.symlink(anat / "nowhere.nii.gz", anat / "sub-01_acq-d_T1w.nii.gz")
    return str(tmp_path)


@pytest.mark.skipif(sys.platform == "win32", reason="symbolic links")
@pytest.mark.parametrize(
    "case",
    [
        None,
        {"suffix": "T1w"},
        {"suffix": "T1w", "associated": True},
        {"suffix": "T1w", "virtual": True},
        {"suffix": "T1w", "associated": True, "virtual": True},
    ],
)
@pytest.mark.parametrize("cls", [BidsPath, AsyncBidsPath])
def test_a_link_is_what_it_leads_to(tmp_path, case, cls):
    # a link to a folder is a "dir" (never walked into), a link to a file a
    # "file", and a link that leads nowhere neither, as pathlib says
    root = _linked(tmp_path)

    async def listed(ds, kind):
        if cls is BidsPath:
            return rel(ds.rglob("*", type=kind), root)
        return rel([p async for p in ds.rglob("*", type=kind)], root)

    async def main():
        ds = cls(root)
        if case is not None:
            options = dict(case)
            virtual = options.pop("virtual", False)
            ds = ds.with_filter(BidsFilter(**options), virtual=virtual)
        files, dirs = await listed(ds, "file"), await listed(ds, "dir")
        assert "sub-01/anat/sub-01_acq-l_T1w.nii.gz" in files
        assert "sub-01/anat/sub-01_T1w.nii.gz" in files
        assert "sub-01/anat/sub-01_acq-d_T1w.nii.gz" not in files + dirs
        assert "sub-09" in dirs and "sub-09" not in files
        assert not [r for r in files + dirs if r.startswith("sub-09/")]

    asyncio.run(main())


def test_the_glob_of_an_unfiltered_path_is_bagofs(filtered_store):
    # unfiltered: bagof-paths' glob, the paths of the other kind left out
    ds = BidsPath(URL)
    for pattern in ("*", "**", "sub-01/**", "**/*.json", "*/"):
        everything = list(ds.glob(pattern))
        for kind in ("file", "dir"):
            assert list(ds.glob(pattern, type=kind)) == _kind(everything, kind)


# -- filter= ---------------------------------------------------------------------

G = BidsFilter(datatype="anat")


@pytest.mark.parametrize("case", FILTERED)
def test_filter_is_with_filter_for_one_call(family, case):
    ds = _path(family, case)
    alone = ds.with_filter(G)
    assert rel(run(ds.rglob("*", filter=G))) == rel(run(alone.rglob("*")))
    assert rel(run(ds.glob("sub-0*/*", filter=G))) == rel(run(alone.glob("sub-0*/*")))
    assert rel(run(ds.rglob("*", type="file", filter=G))) == rel(
        run(alone.rglob("*", type="file"))
    )
    for top in ("", "sub-01", "sub-02"):
        here = ds / top if top else ds
        try:
            expected = rel(run((alone / top if top else alone).iterdir()))
        except FileNotFoundError:
            with pytest.raises(FileNotFoundError):
                run(here.iterdir(filter=G))
            continue
        assert rel(run(here.iterdir(filter=G))) == expected
    rows = [(rel([p])[0], sorted(d), sorted(f)) for p, d, f in run(ds.walk(filter=G))]
    assert rows == [
        (rel([p])[0], sorted(d), sorted(f)) for p, d, f in run(alone.walk())
    ]


@pytest.mark.parametrize("case", FILTERED)
def test_filter_yields_paths_with_the_paths_own_filter(family, case):
    ds = _path(family, case)
    own = ds._filt
    for listing in (
        ds.rglob("*", filter=G),
        ds.glob("**", filter=G),
        ds.iterdir(filter=G),
    ):
        got = run(listing)
        assert got and all(p._filt is own for p in got)
    assert ds in run(ds.glob("**", filter=G))  # the path itself
    for path, _, _ in run(ds.walk(filter=G)):
        assert path._filt is own
    # the per-call filter is not kept
    assert ds.filter == (None if case is None else ds.filter)
    assert rel(run(ds.rglob("*"))) != rel(run(ds.rglob("*", filter=G)))


def test_filter_overrides_the_options_without_conflict(family):
    ds = family(URL).with_filter(sub="01", associated=True)
    g = BidsFilter(
        suffix="T1w",
        extension=".nii.gz",
        associated=False,
        folders="derivatives",
    )
    alone = family(URL).with_filter(
        BidsFilter(sub="01") & BidsFilter(suffix="T1w", extension=".nii.gz"),
        associated=False,
        folders="derivatives",
    )
    expected = rel(run(alone.rglob("*")))
    assert rel(run(ds.rglob("*", filter=g))) == expected
    assert (
        rel(
            run(
                ds.rglob(
                    "*",
                    filter={
                        "suffix": "T1w",
                        "extension": ".nii.gz",
                        "associated": False,
                        "folders": "derivatives",
                    },
                )
            )
        )
        == expected
    )
    assert "sub-01/anat/sub-01_T1w.json" not in expected  # no sidecar
    assert "derivatives/prep/sub-01/anat/sub-01_desc-x_T1w.nii.gz" in expected
    # the path's own options are kept for its own listings
    assert "sub-01/anat/sub-01_T1w.json" in rel(run(ds.rglob("*")))
    # ... and with the call's filter alone, they come back
    with_sidecars = rel(
        run(ds.rglob("*", filter=BidsFilter(suffix="T1w", extension=".nii.gz")))
    )
    assert "sub-01/anat/sub-01_T1w.json" in with_sidecars
    # combining the filters with & would raise: the options disagree
    with pytest.raises(ValueError, match="associated="):
        ds.filter & g


def test_filter_keeps_the_virtual_of_the_path(family):
    ds = family(URL).with_filter(sub="01", virtual=True)
    with pytest.raises(FileNotFoundError):
        run((ds / "sub-02").iterdir(filter=G))
    bare = family(URL)
    assert run((bare / "sub-02").iterdir(filter={"sub": "01"})) == []


def test_filter_on_a_path_without_one(family):
    ds = family(URL)
    got = run(ds.rglob("*", filter=G))
    assert rel(got) == rel(run(ds.with_filter(G).rglob("*")))
    assert all(p.filter is None for p in got)
    assert run(ds.subjects(filter={"participants": {"group": "a"}})) == [
        "01",
        "03",
    ]


def test_a_mapping_is_a_bids_filter(family):
    ds = family(URL).with_filter(sub="01")
    for g, mapping in [
        (G, {"datatype": "anat"}),
        (
            BidsFilter(suffix="T1w", associated=True),
            {"suffix": "T1w", "associated": True},
        ),
        (
            BidsFilter(folders="derivatives", desc="x", bidsignore=False),
            {"folders": "derivatives", "desc": "x", "bidsignore": False},
        ),
    ]:
        assert rel(run(ds.rglob("*", filter=mapping))) == rel(
            run(ds.rglob("*", filter=g))
        )
    assert repr(family(URL, filter={"sub": "01"}).filter) == repr(
        family(URL, filter=BidsFilter(sub="01")).filter
    )
    assert repr(family(URL).with_filter({"sub": "01"}).filter) == (
        "BidsFilter(sub='01')"
    )


@pytest.mark.parametrize("bad", ["sub-01", 3, ["sub"], BidsFilter])
def test_a_bad_filter_raises(family, bad):
    for ds in (family(URL), family(URL).with_filter(sub="01")):
        for call in (
            lambda: ds.iterdir(filter=bad),
            lambda: ds.glob("*", filter=bad),
            lambda: ds.rglob("*", filter=bad),
            lambda: ds.walk(filter=bad),
            lambda: run(ds.subjects(filter=bad)),
            lambda: run(ds.sessions(filter=bad)),
        ):
            with pytest.raises(TypeError, match="a mapping of its keywords"):
                call()
    with pytest.raises(TypeError, match="filter= takes"):
        family(URL, filter="sub-01")


def test_a_bad_key_raises_what_bids_filter_raises(family):
    ds = family(URL)
    with pytest.raises(TypeError) as expected:
        BidsFilter(**{"nope": 1})
    for call in (
        lambda: ds.rglob("*", filter={"nope": 1}),
        lambda: family(URL, filter={"nope": 1}),
        lambda: ds.with_filter({"nope": 1}),
    ):
        with pytest.raises(TypeError) as got:
            call()
        assert str(got.value) == str(expected.value)
    with pytest.raises(ValueError, match="associated"):
        ds.rglob("*", filter={"associated": "nope"})


def test_subjects_and_sessions_with_a_filter(family):
    ds = family(URL)
    group = BidsFilter(participants={"group": "a"})
    assert run(ds.subjects(filter=group)) == ["01", "03"]
    assert run(ds.subjects(filter={"participants": {"group": "b"}})) == ["02"]
    assert run(ds.sessions(filter={"sub": "02"})) == ["1", "2"]
    assert run(ds.sessions(filter=group)) == []
    assert run((ds / "sub-02").sessions(filter={"ses": "1"})) == ["1"]
    filtered = ds.with_filter(datatype="anat")
    assert run(filtered.subjects(filter=group)) == ["01", "03"]
    assert run(filtered.subjects()) == ["01", "02", "03"]


def test_walk_with_a_filter_prunes_top_down(filtered_store):
    seen = []
    walk = BidsPath(URL).walk(filter=G)
    for path, dirnames, _ in walk:
        seen.append(rel([path])[0])
        dirnames[:] = [d for d in dirnames if d != "sub-02"]
    assert "sub-01/anat" in seen
    assert not [r for r in seen if r.startswith("sub-02")]


@pytest.mark.parametrize("seed", range(8))
def test_filter_is_select_on_random_datasets(filtered_store, seed):
    from brainfilter.tests.test_filtered_paths import _random_case

    root, cases, folder = _random_case(seed)
    listing = [p for p in root.rglob("*") if p.is_file()]
    for f, options in cases:
        g = f._with_options(**options)
        expected = rel(g.select(listing, root=root), str(root))
        for top in ("", folder):
            below = [r for r in expected if r.startswith(f"{top}/") or not top]
            here = root / top if top else root
            for path in (
                here,
                here.with_filter(BidsFilter()),
                here.with_filter(BidsFilter(), virtual=True),
            ):
                got = rel(path.rglob("*", type="file", filter=g), str(root))
                assert got == below, (f, options, top, path.filter)
                assert rel(path.rglob("*", filter=g), str(root)) == rel(
                    path.with_filter(g, **g._options).rglob("*"), str(root)
                )


@pytest.mark.parametrize("seed", range(3))
def test_filter_is_select_on_random_datasets_async(filtered_store, seed):
    from brainfilter.tests.test_filtered_paths import _random_case

    root, cases, folder = _random_case(100 + seed)
    listing = [p for p in root.rglob("*") if p.is_file()]

    async def main():
        for f, options in cases:
            g = f._with_options(**options)
            expected = rel(g.select(listing, root=root), str(root))
            for top in ("", folder):
                below = [r for r in expected if r.startswith(f"{top}/") or not top]
                here = AsyncBidsPath(str(root / top if top else root))
                for path in (here, here.with_filter(BidsFilter(), virtual=True)):
                    got = [p async for p in path.rglob("*", type="file", filter=g)]
                    assert rel(got, str(root)) == below, (f, options, top)

    asyncio.run(main())
