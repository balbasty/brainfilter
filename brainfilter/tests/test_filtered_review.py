"""Filtered paths: the findings of the review of #87, each with its test.

Each test names the finding it covers (H1-H4, M1-M6, L1-L8, and the
decisions on the returned paths and the symbolic links). They run sync,
async in a worker thread and natively async where the finding is about
both families.
"""

import os
import threading
import time

import pytest

from brainfilter import AsyncBidsPath, BidsPath, FilteredOutError
from brainfilter.tests.conftest import URL, rel, run, write_files


def _pipe(url, files):
    """Write files straight to the memory store (seen by both families)."""
    from fsspec.implementations.memory import MemoryFileSystem

    base = url.split("://", 1)[1]
    for name, content in files.items():
        data = content.encode() if isinstance(content, str) else content
        MemoryFileSystem().pipe(f"/{base}/{name}", data)


def _bare(path):
    return path.with_filter(None)


# -- H1: virtual navigation finds the root ------------------------------------------

NAV = {
    "dataset_description.json": "{}",
    "sub-01/sub-01_task-rest_bold.json": '{"RepetitionTime": 2}',
    "sub-01/func/sub-01_task-rest_bold.nii.gz": "x",
    "sub-01/fmap/sub-01_phasediff.nii.gz": "x",
    "sub-01/fmap/sub-01_phasediff.json": (
        '{"IntendedFor": "func/sub-01_task-rest_bold.nii.gz"}'
    ),
    "sub-01/fmap/sub-01_magnitude1.nii.gz": "x",
}


def test_h1_virtual_navigation_finds_the_root_it_does_not_list(family):
    _pipe("memory://nav", NAV)
    ds = family("memory://nav").with_filter(sub=1, virtual=True)
    assert not run((ds / "dataset_description.json").exists())
    bold = ds / "sub-01/func/sub-01_task-rest_bold.nii.gz"
    assert rel(run(bold.sidecars), "memory://nav") == [
        "sub-01/sub-01_task-rest_bold.json",
    ]
    assert run(bold.sidecar)["RepetitionTime"] == 2
    assert rel(run(bold.fieldmaps), "memory://nav") == [
        "sub-01/fmap/sub-01_phasediff.nii.gz",
    ]


# -- H2: a cached listing read while files change -----------------------------------


@pytest.mark.parametrize("virtual", [False, True])
def test_h2_a_removal_while_a_cached_listing_is_read(family, virtual):
    ds = family(URL, mode="w").with_filter(
        suffix="T1w", associated=True, virtual=virtual
    )
    t1w = ds / "sub-01/anat/sub-01_T1w.nii.gz"

    async def aread(listing):
        seen = []
        async for item in listing:
            if not seen:
                await t1w.unlink()
            seen.append(item)
        return seen

    def read(listing):
        seen = []
        for item in listing:
            if not seen:
                t1w.unlink()
            seen.append(item)
        return seen

    listing = ds.rglob("*")
    seen = run(aread(listing)) if family is AsyncBidsPath else read(listing)
    # the listing read the cache as it was when it started
    assert "sub-01/anat/sub-01_T1w.nii.gz" in rel(seen)
    assert "sub-01/anat/sub-01_T1w.nii.gz" not in rel(run(ds.rglob("*")))
    # walk, likewise
    run((_bare(ds) / "sub-01/anat/sub-01_T1w.nii.gz").write_text("x"))
    walked = ds.walk()
    rows = run(aread(walked)) if family is AsyncBidsPath else read(walked)
    assert rows


def test_h2_listings_and_writes_from_threads(filtered_store):
    ds = BidsPath(URL, mode="w").with_filter(suffix="T1w", associated=True)
    names = [f"sub-01/anat/sub-01_acq-{i}_T1w.nii.gz" for i in range(20)]
    errors = []
    stop = threading.Event()

    def churn():
        try:
            while not stop.is_set():
                for name in names:
                    (ds / name).write_text("x")
                for name in names:
                    (ds / name).unlink()
        except Exception as error:
            errors.append(error)

    thread = threading.Thread(target=churn)
    thread.start()
    try:
        for _ in range(30):
            list(ds.rglob("*"))
            for _ in ds.walk():
                pass
            list((ds / "sub-01").iterdir())
    finally:
        stop.set()
        thread.join()
    assert errors == []


# -- H3: what a virtual path lets be written --------------------------------------


def test_h3a_a_matching_name_in_a_folder_it_rules_out_is_refused(family):
    v = family(URL, mode="w").with_filter(sub=1, virtual=True)
    odd = v / "sub-02/ses-1/anat/sub-01_T1w.nii.gz"
    with pytest.raises(FilteredOutError):
        run(odd.write_text("x"))
    with pytest.raises(FilteredOutError):
        run((v / "README").copy_into(v / "sub-02/ses-1/anat"))
    # written past the filter, it is no more listed by the cache than by a
    # fresh listing
    run((_bare(v) / "sub-02/ses-1/anat/sub-01_T1w.nii.gz").write_text("x"))
    cached = rel(run(v.rglob("*")))
    fresh = rel(run(v.with_filter(virtual=True).rglob("*")))
    assert cached == fresh
    assert "sub-02/ses-1/anat/sub-01_T1w.nii.gz" not in cached


def test_h3b_a_folder_is_not_written_onto_a_virtual_path(family):
    v = family(URL, mode="w").with_filter(sub=1, virtual=True)
    folder = _bare(v) / "sub-02"
    for call in (
        lambda: folder.copy(v / "sub-01/extra"),
        lambda: folder.move(v / "sub-01/extra"),
        lambda: folder.rename(v / "sub-01/extra"),
    ):
        with pytest.raises(FilteredOutError, match="folder"):
            run(call())
    with pytest.raises(FilteredOutError):  # its name rules it out too
        run(folder.copy_into(v / "sub-01"))
    assert run((_bare(v) / "sub-02/ses-1").exists())


def test_h3c_a_virtual_file_moves_only_where_it_would_be_listed(family):
    v = family(URL, mode="w").with_filter(sub=1, virtual=True)
    t1w = v / "sub-01/anat/sub-01_T1w.nii.gz"
    elsewhere = _bare(v) / "sub-02/ses-1/anat/sub-02_ses-1_T2w.nii.gz"
    for target in (str(elsewhere), elsewhere, v.with_filter(None) / "README2"):
        with pytest.raises(FilteredOutError):
            run(t1w.rename(target))
    assert run(t1w.exists())
    # out of the dataset's tree, it may go
    moved = run(t1w.rename("memory://elsewhere/t1w.nii.gz"))
    assert run(_bare(moved).exists())


def test_returned_paths_have_the_filter_of_where_they_go(family):
    ds = family(URL, mode="w").with_filter(sub=1)
    t1w = ds / "sub-01/anat/sub-01_T1w.nii.gz"
    target = _bare(ds) / "sub-01/anat/sub-01_T2w.nii.gz"
    by_string = run(t1w.copy(str(target)))
    by_path = run(t1w.copy(target))
    assert by_string._filt is ds._filt and by_path._filt is ds._filt
    other = family(URL, mode="w").with_filter(sub=2)
    assert run(t1w.copy(other / "x.nii.gz"))._filt is other._filt
    out = run(t1w.copy("memory://elsewhere/x.nii.gz"))
    assert out._filt is None


# -- H4: staged() on a filtered path ---------------------------------------------


def test_h4a_a_virtual_file_is_staged(family):
    v = family(URL, mode="w").with_filter(sub=1, virtual=True)
    t2w = v / "sub-01/anat/sub-01_T2w.nii.gz"

    async def astage():
        async with t2w.staged() as tmp:
            await tmp.write_text("x")

    if family is BidsPath:
        with t2w.staged() as tmp:
            tmp.write_text("x")
    else:
        run(astage())
    assert run(_bare(t2w).read_text()) == "x"
    with pytest.raises(FilteredOutError):
        (v / "sub-02/x.json").staged()


def test_h4a_a_virtual_folder_is_not_staged(filtered_store):
    v = BidsPath(URL, mode="w").with_filter(sub=1, virtual=True)
    with pytest.raises(FilteredOutError, match="folder"):
        v.joinpath("sub-01").staged()


def test_h4b_staging_a_filtered_folder_replaces_it_whole(filtered_store):
    ds = BidsPath(URL, mode="w").with_filter(datatype="anat")
    with (ds / "sub-01").staged(copy=True) as tmp:
        copied = sorted(
            p.relative_to(tmp).as_posix() for p in tmp.rglob("*") if p.is_file()
        )
    # every file was copied in, not the filtered ones alone
    assert "func/sub-01_task-rest_bold.nii.gz" in copied
    with (ds / "sub-01").staged(replace_type=True) as tmp:
        tmp.mkdir()
        (tmp / "anat").mkdir()
        (tmp / "anat" / "sub-01_T1w.nii.gz").write_text("y")
    left = sorted(
        p.relative_to(_bare(ds) / "sub-01").as_posix()
        for p in (_bare(ds) / "sub-01").rglob("*")
        if p.is_file()
    )
    assert left == ["anat/sub-01_T1w.nii.gz"]


def test_the_check_catches_a_filtered_walk_or_glob_from_bagof(filtered_store):
    ds = BidsPath(URL).with_filter(sub="01")
    namespace = {"__name__": "bagof.paths._fake", "ds": ds}
    for call in ("list(ds.walk())", "list(ds.glob('*'))", "list(ds.rglob('*'))"):
        with pytest.raises(pytest.fail.Exception, match="listed the filtered"):
            exec(call, namespace)


# -- M1, M2: the cache after writes ----------------------------------------------


def test_m1_a_copy_or_rename_to_a_string_updates_the_cache(tmp_path):
    import pathlib

    write_files(
        str(tmp_path),
        {
            "dataset_description.json": "{}",
            "README": "x",
            "sub-01/anat/sub-01_T1w.nii.gz": "x",
        },
    )
    root = BidsPath(str(tmp_path), mode="w")
    ds = root.with_filter(suffix="T1w", associated=True)
    assert rel(ds.rglob("*"), str(tmp_path))
    targets = {
        "sub-01/anat/sub-01_acq-a_T1w.nii.gz": lambda t: (root / "README").copy(str(t)),
        "sub-01/anat/sub-01_acq-b_T1w.nii.gz": lambda t: (root / "README").copy(
            pathlib.Path(os.fspath(t))
        ),
        "sub-01/anat/sub-01_acq-c_T1w.nii.gz": lambda t: (
            root / "sub-01/anat/sub-01_acq-a_T1w.nii.gz"
        ).rename(str(t)),
    }
    for name, call in targets.items():
        call(root / name)
    listed = rel(ds.rglob("*"), str(tmp_path))
    assert "sub-01/anat/sub-01_acq-b_T1w.nii.gz" in listed
    assert "sub-01/anat/sub-01_acq-c_T1w.nii.gz" in listed
    assert "sub-01/anat/sub-01_acq-a_T1w.nii.gz" not in listed  # renamed
    fresh = rel(ds.with_filter(associated=True).rglob("*"), str(tmp_path))
    assert listed == fresh


def test_m2_staging_a_folder_keeps_the_cache_right(filtered_store):
    ds = BidsPath(URL, mode="w").with_filter(suffix="T1w", associated=True)
    list(ds.rglob("*"))
    with _bare(ds).joinpath("sub-01/newdir").staged() as tmp:
        tmp.mkdir()
        (tmp / "sub-01_acq-n_T1w.nii.gz").write_text("x")
    cached = rel(ds.rglob("*"))
    assert "sub-01/newdir/sub-01_acq-n_T1w.nii.gz" in cached
    assert cached == rel(ds.with_filter(associated=True).rglob("*"))


# -- M3: the filter after resolve() and absolute() --------------------------------


def test_m3_resolve_and_absolute_keep_the_filter(tmp_path, monkeypatch):
    write_files(
        str(tmp_path / "ds"),
        {
            "dataset_description.json": "{}",
            "sub-01/anat/sub-01_T1w.nii.gz": "x",
            "sub-02/anat/sub-02_T1w.nii.gz": "x",
        },
    )
    monkeypatch.chdir(tmp_path)
    ds = BidsPath("ds").with_filter(sub=1)
    for path in (ds, ds.resolve(), ds.absolute()):
        assert [p.name for p in path.iterdir()] == ["sub-01"], path
    virtual = ds.with_filter(virtual=True)
    assert virtual.resolve().joinpath("sub-01").exists()
    assert not virtual.absolute().joinpath("sub-02").exists()
    if os.name != "nt":
        os.symlink(tmp_path / "ds", tmp_path / "link")
        linked = BidsPath("link").with_filter(sub=1)
        assert [p.name for p in linked.resolve().iterdir()] == ["sub-01"]
    # a relative anchor finds a root above the working directory
    monkeypatch.chdir(tmp_path / "ds" / "sub-01")
    anat = BidsPath("anat").with_filter(include="sub-01/anat/*")
    assert [p.name for p in anat.iterdir()] == ["sub-01_T1w.nii.gz"]
    assert anat._filt.root == BidsPath(str(tmp_path / "ds"))


# -- M4: virtual writes do not grow with the dataset ------------------------------


def _virtual_writes(tmp_path, subjects):
    root = BidsPath(str(tmp_path / f"ds{subjects}"), mode="w")
    files = {"dataset_description.json": "{}"}
    for s in range(subjects):
        for name in ("T1w.nii.gz", "T1w.json", "T2w.nii.gz", "task-a_bold.nii.gz"):
            files[f"sub-{s:04d}/anat/sub-{s:04d}_{name}"] = "x"
    write_files(str(root), files)
    v = root.with_filter(suffix="T1w", virtual=True)
    list(v.rglob("*"))
    start = time.perf_counter()
    for i in range(10):
        (v / f"sub-0001/anat/sub-0001_acq-{i}_T1w.nii.gz").write_text("x")
    with v:
        (v / "README").exists()
        for i in range(10):
            (v / f"sub-0001/anat/sub-0001_acq-{i}_T1w.json").write({"A": i})
            (v / f"sub-0001/anat/sub-0001_acq-{i}_T1w.json").exists()
    return time.perf_counter() - start


def test_m4_virtual_writes_do_not_grow_with_the_dataset(tmp_path):
    small = _virtual_writes(tmp_path, 100)
    big = _virtual_writes(tmp_path, 1000)
    assert big < 3 * small + 0.05, (small, big)


# The filters of the M4 tests: the first ones judge each file by its name, so
# a write judges again only the files it changed; a sidecar filter and the
# association look at the files around, and make the selection again.
M4_FILTERS = [
    {"suffix": "T1w"},
    {"suffix": "T1w", "participants": {"group": "a"}},
    {"sub": "01", "datatype": "anat"},
    {"suffix": "T1w", "sidecar": {"A": 1}},
    {"suffix": "T1w", "associated": True},
]
M4_WRITTEN = {
    "sub-01/anat/sub-01_acq-new_T1w.nii.gz": "x",  # kept
    "sub-01/anat/sub-01_acq-new_T1w.json": '{"A": 1}',  # its sidecar
    "sub-01/anat/sub-01_acq-new_T2w.nii.gz": "x",  # another suffix
    "sub-01/anat/sub-01_acq-ign_T1w.nii.gz": "x",  # .bidsignore'd
    "sub-01/anat/.sub-01_acq-hid_T1w.nii.gz": "x",  # hidden
    "sub-02/ses-1/anat/sub-02_ses-1_acq-new_T1w.nii.gz": "x",  # group b
    "sub-03/anat/sub-03_acq-new_T1w.nii.gz": "x",
    "derivatives/prep/sub-01/anat/sub-01_acq-new_T1w.nii.gz": "x",
}
M4_REMOVED = ["sub-01/anat/sub-01_T1w.nii.gz", "sub-03/anat/sub-03_T1w.nii.gz"]


@pytest.mark.parametrize("given", M4_FILTERS, ids=str)
def test_m4_a_cached_selection_after_writes_is_the_selection_made_again(
    family,
    given,
):
    v = family(URL, mode="w")
    run((v / ".bidsignore").write_text("*_acq-ign_*\n"))
    v = v.with_filter(**given, virtual=True)
    run(v.rglob("*"))
    for name, content in M4_WRITTEN.items():
        run((_bare(v) / name).write_text(content))
    for name in M4_REMOVED:
        run((_bare(v) / name).unlink())
    cached = rel(run(v.rglob("*")))
    fresh = rel(run(_bare(v).with_filter(**given, virtual=True).rglob("*")))
    assert cached == fresh


@pytest.mark.parametrize(
    # a virtual path with a sidecar filter refuses the file before its sidecar
    "given",
    [g for g in M4_FILTERS if "sidecar" not in g],
    ids=str,
)
def test_m4_the_overlay_of_a_block_is_the_selection_made_again(
    filtered_store,
    given,
):
    v = BidsPath(URL, mode="w").with_filter(**given, virtual=True)
    list(v.rglob("*"))
    with v:
        (v / "sub-01/anat/sub-01_acq-new_T1w.json").write({"A": 1})
        (v / "sub-01/anat/sub-01_acq-new_T1w.nii.gz").write_text("x")
        inside = rel(v.rglob("*"))
    fresh = rel(_bare(v).with_filter(**given, virtual=True).rglob("*"))
    assert inside == fresh
    assert "sub-01/anat/sub-01_acq-new_T1w.nii.gz" in inside


def test_m4_a_write_judges_again_only_the_files_it_changed(
    filtered_store,
    monkeypatch,
):
    import brainfilter.filter as filter_module

    made = []
    real = filter_module._Selection
    monkeypatch.setattr(
        filter_module,
        "_Selection",
        lambda *args, **kwargs: made.append(1) or real(*args, **kwargs),
    )
    v = BidsPath(URL, mode="w").with_filter(suffix="T1w", virtual=True)
    list(v.rglob("*"))
    assert len(made) == 1
    (v / "sub-01/anat/sub-01_acq-a_T1w.nii.gz").write_text("x")
    (_bare(v) / "sub-01/anat/sub-01_acq-a_T2w.nii.gz").write_text("x")
    with v:
        (v / "sub-01/anat/sub-01_acq-b_T1w.nii.gz").write_text("x")
        assert "sub-01/anat/sub-01_acq-b_T1w.nii.gz" in rel(v.rglob("*"))
    (v / "sub-01/anat/sub-01_acq-a_T1w.nii.gz").unlink()
    assert [p for p in rel(v.rglob("*")) if "acq-" in p] == [
        "sub-01/anat/sub-01_acq-b_T1w.nii.gz",
    ]
    assert len(made) == 1


def test_m4_the_overlay_of_a_block_is_made_once(filtered_store, monkeypatch):
    import brainfilter.filter as filter_module

    made = []
    real = filter_module._overlay
    monkeypatch.setattr(
        filter_module,
        "_overlay",
        lambda *args: made.append(1) or real(*args),
    )
    ds = BidsPath(URL, mode="w").with_filter(suffix="T1w", associated=True)
    with ds:
        (ds / "sub-01/anat/sub-01_acq-z_T1w.json").write({"A": 1})
        for _ in range(5):
            list(ds.rglob("*"))
        assert len(made) == 1
        (ds / "sub-01/anat/sub-01_acq-z_T1w.json")["A"] = 2
        list(ds.rglob("*"))
        assert len(made) == 2


# -- M5: a write between prepare() and the selection ------------------------------


def test_m5_a_write_after_the_anchor_is_listed_is_seen(filtered_store):
    w = BidsPath(URL, mode="w").with_filter(kind="dataset", associated=True)
    filt = w._filt
    known = filt.prepare()
    (w / "README2").write_text("x")
    view = filt.view(filt.state(), known)
    assert "README2" in view.kept
    assert "README2" in rel(w.rglob("*"))


# -- L1, L4, L8: listings that agree ---------------------------------------------


def test_l1_a_folder_made_by_a_write_is_listed_from_the_cache(filtered_store):
    ds = BidsPath(URL, mode="w").with_filter(suffix="T1w", associated={"sidecar"})
    list(ds.rglob("*"))
    (_bare(ds) / "sub-01/dwi/sub-01_dwi.nii.gz").write_text("x")
    cached = sorted(p.name for p in (ds / "sub-01").iterdir())
    fresh = sorted(
        p.name for p in (ds.with_filter(associated={"sidecar"}) / "sub-01").iterdir()
    )
    assert cached == fresh and "dwi" in cached


@pytest.mark.parametrize("cached", [False, True])
def test_l4_listing_a_file_raises_not_a_directory(family, cached):
    ds = family(URL).with_filter(kind="dataset", associated=True if cached else None)
    # as a bare path's listing raises (but the native async driver's)
    with pytest.raises(NotADirectoryError):
        run((ds / "README").iterdir())


def test_l8_a_virtual_read_of_a_held_file_goes_through_the_block(family):
    v = family(URL, mode="w").with_filter(sub=1, virtual=True)
    new = v / "sub-01/anat/sub-01_acq-n_T1w.json"

    async def ablock():
        async with v:
            await new.write({"A": 1})
            handle = await new.open("r")
            return (
                await new.exists(),
                await new.read_text(),
                await new.read_bytes(),
                await handle.read(),
            )

    def block():
        with v:
            new.write({"A": 1})
            with new.open("r") as handle:
                return new.exists(), new.read_text(), new.read_bytes(), handle.read()

    exists, text, data, read = run(ablock()) if family is AsyncBidsPath else block()
    assert exists and '"A": 1' in text and data == text.encode() and read == text


# -- L2: a folder above the root, replaced ------------------------------------------


def test_l2_staging_a_folder_above_the_root_walks_again(tmp_path):
    write_files(
        str(tmp_path / "top" / "ds"),
        {
            "dataset_description.json": "{}",
            "sub-01/anat/sub-01_T1w.nii.gz": "x",
        },
    )
    ds = BidsPath(str(tmp_path / "top" / "ds")).with_filter(
        suffix="T1w", associated=True
    )
    list(ds.rglob("*"))
    top = BidsPath(str(tmp_path / "top"), mode="w")
    with top.staged(copy=True) as staged:
        (staged / "ds/sub-01/anat/sub-01_acq-n_T1w.nii.gz").write_text("x")
    assert "sub-01/anat/sub-01_acq-n_T1w.nii.gz" in rel(
        ds.rglob("*"), str(tmp_path / "top" / "ds")
    )


# -- L6: the sync staged() of an async virtual path ------------------------------


def test_l6_the_staged_of_an_async_virtual_path_is_checked_at_commit(filtered_store):
    v = AsyncBidsPath(URL, mode="w").with_filter(
        sub=1, kind="data", associated=True, virtual=True
    )
    notes = v / "sub-01/anat/notes.txt"

    async def stage():
        async with notes.staged() as tmp:  # the name alone lets it by
            await tmp.write_text("x")

    import asyncio

    with pytest.raises(FilteredOutError):
        asyncio.run(stage())
    assert not BidsPath(URL).joinpath("sub-01/anat/notes.txt").exists()


# -- symbolic links to folders ----------------------------------------------------


@pytest.mark.skipif(os.name == "nt", reason="symbolic links need privileges")
@pytest.mark.parametrize("cached", [False, True])
def test_a_link_to_a_folder_is_shown_and_never_walked(tmp_path, cached):
    write_files(
        str(tmp_path),
        {
            "dataset_description.json": "{}",
            "sub-01/anat/sub-01_T1w.nii.gz": "x",
            "elsewhere/sub-09/anat/sub-09_T1w.nii.gz": "x",
        },
    )
    os.symlink(tmp_path / "elsewhere" / "sub-09", tmp_path / "sub-09")
    ds = BidsPath(str(tmp_path)).with_filter(
        suffix="T1w", associated=True if cached else None
    )
    assert ds._filt.cached is cached
    assert {"sub-01", "sub-09"} <= {p.name for p in ds.iterdir()}
    top, dirnames, filenames = next(iter(ds.walk()))
    assert "sub-01" in dirnames and "sub-09" not in dirnames
    assert "sub-09" in filenames
    listed = rel(ds.rglob("*"), str(tmp_path))
    assert "sub-09" in listed
    assert not [r for r in listed if r.startswith("sub-09/")]
    assert ds.subjects() == ["01", "09"] == BidsPath(str(tmp_path)).subjects()
