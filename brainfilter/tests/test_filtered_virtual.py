"""Virtual filtered paths: a file the filter does not list does not exist (#87).

The table of section 5 of the filter API's specification, cell by cell, in
both modes (`virtual=False`, a selection; `virtual=True`, a virtual
dataset), sync, async in a worker thread and natively async; and the
writes of a virtual path, inside and outside a block.
"""

import pytest

from brainfilter import AsyncBidsPath, BidsFilter, BidsPath, FilteredOutError
from brainfilter.tests.conftest import DATASET, URL, files, rel, run

T1W = "sub-01/anat/sub-01_T1w.nii.gz"
T1W_JSON = "sub-01/anat/sub-01_T1w.json"
BOLD_JSON = "sub-02/ses-2/func/sub-02_ses-2_task-rest_bold.json"


def _raises(error, call):
    with pytest.raises(error):
        run(call())


@pytest.mark.parametrize("virtual", [False, True])
def test_listing_is_filtered_in_both_modes(family, local_copy, virtual):
    f = BidsFilter(sub="01", kind="data")
    ds = family(URL).with_filter(f, virtual=virtual)
    assert files(run(ds.rglob("*"))) == f.select(list(DATASET), root=local_copy)
    assert rel(run(ds.iterdir())) == ["sub-01"]
    assert run(ds.subjects()) == ["01"]
    assert run(ds.sessions()) == []
    rows = run(ds.walk())
    assert {rel([p])[0] for p, _, _ in rows} == {
        ".",
        "sub-01",
        "sub-01/anat",
        "sub-01/func",
    }


@pytest.mark.parametrize("virtual", [False, True])
def test_direct_access(family, virtual):
    ds = family(URL).with_filter(sub="01", kind="data", virtual=virtual)
    listed, unlisted = ds / T1W, ds / T1W_JSON
    other = ds / "sub-02/ses-1/anat/sub-02_ses-1_T1w.nii.gz"
    for path in (listed, ds / "sub-01", ds / "sub-01/anat"):
        assert run(path.exists())
    assert run(listed.is_file()) and run((ds / "sub-01").is_dir())
    assert run(listed.read_bytes()) == b"x"
    for path in (unlisted, other, ds / "sub-02", ds / "README"):
        assert run(path.exists()) is not virtual, path
    assert run(unlisted.is_file()) is not virtual
    assert run((ds / "sub-02").is_dir()) is not virtual
    if virtual:
        assert run(unlisted.is_symlink()) is False
        for call in (
            unlisted.read_text,
            unlisted.read_bytes,
            unlisted.stat,
            unlisted.lstat,
            lambda: unlisted.open("r"),
        ):
            _raises(FileNotFoundError, call)
    else:
        assert run(unlisted.read_text()) == '{"EchoTime": 1}'
        assert run(unlisted.stat()).st_size
    # the root, and the folders above it, are there; nothing else is
    assert run(ds.exists()) and run(ds.parent.exists())
    assert run((ds.parent / "bare").exists()) is not virtual


@pytest.mark.parametrize("virtual", [False, True])
def test_navigation(family, virtual):
    ds = family(URL).with_filter(sub="01", kind="data", virtual=virtual)
    t1w = ds / T1W
    sidecars = run(t1w.sidecars)
    if virtual:
        # the sidecar is not listed: it does not exist
        assert sidecars == ()
        assert run(t1w.sidecar).as_dict() == {}
        assert run((ds / "sub-01/func/sub-01_task-rest_bold.nii.gz").companions) == ()
    else:
        assert rel(sidecars) == [T1W_JSON]
        assert run(t1w.sidecar)["EchoTime"] == 1
    # with the sidecars listed, they are found
    kept = family(URL).with_filter(
        sub="01", kind="data", associated=True, virtual=virtual
    )
    assert run((kept / T1W).sidecar)["EchoTime"] == 1
    assert len(run((kept / "sub-01/func/sub-01_task-rest_bold.nii.gz").companions)) == 1


@pytest.mark.parametrize("virtual", [False, True])
def test_writes(family, virtual):
    ds = family(URL, mode="w").with_filter(sub="01", virtual=virtual)
    unlisted = ds / "sub-02/ses-1/anat/sub-02_ses-1_T1w.json"
    if virtual:
        with pytest.raises(FilteredOutError, match="virtual"):
            run(unlisted.write({"A": 1}))
        with pytest.raises(PermissionError):
            run(unlisted.write_text("{}"))
        assert not run(
            ds.with_filter(None)
            .joinpath("sub-02/ses-1/anat/sub-02_ses-1_T1w.json")
            .exists()
        )
    else:
        run(unlisted.write({"A": 1}))
        assert run(unlisted.read_text())


def test_a_ruled_out_folder_does_not_exist_in_virtual_mode(family):
    ds = family(URL).with_filter(sub="01", virtual=True)
    with pytest.raises(FileNotFoundError):
        run((ds / "sub-02").iterdir())
    with pytest.raises(FileNotFoundError):
        run((ds.parent / "bare").iterdir())
    assert run((ds / "sub-02").rglob("*")) == []
    assert rel(run(ds.parent.iterdir()), "memory://") == ["filtered"]


def test_virtual_writes_follow_what_would_be_listed(family):
    ds = family(URL, mode="w").with_filter(
        sub="01",
        suffix="T1w",
        associated={"sidecar"},
        virtual=True,
    )
    # a file listed (by association), one that would be listed by its
    # name, one that association would bring, and a folder
    run((ds / T1W_JSON).write({"EchoTime": 2}))
    run((ds / "sub-01/anat/sub-01_acq-x_T1w.nii.gz").write_text("x"))
    run((ds / "sub-01/anat/sub-01_acq-x_T1w.json").write({"A": 1}))
    run((ds / "sub-01/dwi").mkdir())
    listed = rel(run(ds.rglob("*")))
    assert {
        T1W_JSON,
        "sub-01/anat/sub-01_acq-x_T1w.nii.gz",
        "sub-01/anat/sub-01_acq-x_T1w.json",
        "sub-01/dwi",
    } <= set(listed)
    # files and folders it would not list
    refused = [
        lambda: (ds / "sub-01/func/sub-01_task-rest_bold.json").write({}),
        lambda: (ds / "sub-01/func/sub-01_task-rest_events.tsv").unlink(),
        lambda: (ds / "sub-01/func/notes.txt").write_text("x"),
        lambda: (ds / "sub-02/new").mkdir(),
        lambda: (ds / "sub-01/func/sub-01_task-rest_bold.nii.gz").touch(),
    ]
    for call in refused:
        _raises(FilteredOutError, call)
    # a folder is not removed, moved or renamed whole
    for call in (
        lambda: (ds / "sub-01").rmdir(recursive=True),
        lambda: (ds / "sub-01").rename(ds / "sub-09"),
        lambda: (ds / "sub-01").move(ds / "sub-09"),
        lambda: (ds / "sub-01").replace(ds / "sub-09"),
        lambda: (ds / "sub-01").move_into(ds / "code"),
    ):
        _raises(FilteredOutError, call)
    # a listed file is renamed, to a name it would list
    moved = run(
        (ds / "sub-01/anat/sub-01_acq-x_T1w.nii.gz").rename(
            ds / "sub-01/anat/sub-01_acq-y_T1w.nii.gz"
        )
    )
    assert run(moved.exists())
    _raises(FilteredOutError, lambda: moved.rename(ds / "sub-01/anat/notes.txt"))


def test_copying_out_of_a_virtual_dataset(family):
    ds = family(URL).with_filter(sub="01", kind="data", virtual=True)
    out = family("memory://bare/t1w.nii.gz", mode="w")
    copied = run((ds / T1W).copy(out))
    assert run(copied.read_bytes()) == b"x"
    with pytest.raises(FileNotFoundError):
        run((ds / T1W_JSON).copy(family("memory://bare/t1w.json", mode="w")))
    # onto a virtual path, the destination must be one it would list
    target = family(URL, mode="w").with_filter(sub="01", virtual=True)
    with pytest.raises(FilteredOutError):
        run(out.copy(target / "sub-02/x.nii.gz"))


def test_virtual_writes_in_a_block(filtered_store):
    ds = BidsPath(URL, mode="w").with_filter(
        sub="01",
        suffix="T1w",
        associated={"sidecar"},
        virtual=True,
    )
    with ds:
        (ds / T1W_JSON)["EchoTime"] = 3
        (ds / "sub-01/anat/sub-01_acq-z_T1w.json").write({"A": 1})
        with pytest.raises(FilteredOutError):
            (ds / "sub-01/func/sub-01_task-rest_bold.json").write({})
        # the block's files are listed, and exist
        assert "sub-01/anat/sub-01_acq-z_T1w.json" in rel(ds.rglob("*"))
        assert (ds / "sub-01/anat/sub-01_acq-z_T1w.json").exists()
        assert "sub-01_acq-z_T1w.json" in ds["sub-01"]["anat"]
        assert (ds / T1W_JSON)["EchoTime"] == 3
    assert (ds / T1W_JSON)["EchoTime"] == 3
    bare = ds.with_filter(None)
    assert (bare / "sub-01/anat/sub-01_acq-z_T1w.json").exists()
    assert not (bare / "sub-01/func/sub-01_task-rest_bold.json").exists()


@pytest.mark.anyio
async def test_async_virtual_writes_in_a_block(filtered_store):
    ds = AsyncBidsPath(URL, mode="w").with_filter(
        sub="01",
        suffix="T1w",
        associated={"sidecar"},
        virtual=True,
    )
    async with ds:
        await (ds / T1W_JSON).set("EchoTime", 3)
        with pytest.raises(FilteredOutError):
            await (ds / "sub-01/func/sub-01_task-rest_bold.json").write({})
    assert await (ds / T1W_JSON).get("EchoTime") == 3


def test_the_sync_staged_of_an_async_path(filtered_store):
    ds = AsyncBidsPath(URL, mode="w").with_filter(sub="01", virtual=True)
    # no listing yet: the name alone tells
    with pytest.raises(FilteredOutError):
        (ds / "sub-02/x.json").staged()
    (ds / "sub-01/x.json").staged()
    assert ds._filt.facts is None  # nothing was read
