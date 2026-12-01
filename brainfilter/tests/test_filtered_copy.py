"""Copying a filtered folder, and the per-call `filter=` of the copies (#89).

A filtered folder is copied file by file: the files its
`rglob("*", type="file")` lists, to the same paths below the destination,
across stores, sync, async in a worker thread and natively async.
"""
import os
import threading
import time

import pytest

from brainfilter import FilteredOutError
from brainfilter._family import in_family
from brainfilter.bidspath import BidsPath
from brainfilter.tests.conftest import DATASET, URL, rel, run

DESCRIPTION = {"dataset_description.json": DATASET["dataset_description.json"]}


def _tree(root):
    """The files below a local folder, relative, with their contents."""
    found = {}
    for top, _, names in os.walk(root):
        for name in names:
            path = os.path.join(top, name)
            with open(path) as file:
                found[os.path.relpath(path, root).replace(os.sep, "/")] = (
                    file.read()
                )
    return found


def _empty_folders(root):
    return [top for top, dirs, names in os.walk(root) if not dirs and not names]


def _listed(path):
    """The files a filtered path lists, relative to it."""
    return rel(run(path.rglob("*", type="file")), root=_bare_text(path))


def _bare_text(path):
    return str(in_family(path, BidsPath).with_filter(None))


@pytest.fixture(params=["memory", "local"])
def source(request, family, local_copy):
    """The dataset, in memory or on a local disk, as a path of the family."""
    return family(URL if request.param == "memory" else str(local_copy))


@pytest.mark.parametrize("member", ["copy", "copy_into", "download_to"])
@pytest.mark.parametrize("associated", [False, True])
def test_a_selection_is_copied(family, source, tmp_path, member, associated):
    view = source.with_filter(sub="01", kind="data", associated=associated)
    listed = _listed(view)
    assert listed and associated is ("sub-01/anat/sub-01_T1w.json" in listed)
    out = tmp_path / "out"
    result = run(getattr(view, member)(
        tmp_path if member == "copy_into" else str(out)
    ))
    copied = out if member != "copy_into" else tmp_path / view.name
    assert isinstance(result, family)
    assert os.path.normpath(str(result)) == str(copied)
    tree = _tree(copied)
    assert sorted(tree) == listed
    assert tree == {name: DATASET[name] for name in listed}
    assert _empty_folders(copied) == []


def test_a_recording_is_copied_whole(family, source, tmp_path):
    view = source.with_filter(sub="03", datatype="meg")
    run(view.copy(str(tmp_path / "out")))
    assert sorted(_tree(tmp_path / "out")) == [
        "sub-03/meg/sub-03_task-rest_meg.ds/a.meg4",
        "sub-03/meg/sub-03_task-rest_meg.ds/b.res4",
    ]
    # the folders of the files not copied are not made
    assert sorted(os.listdir(tmp_path / "out")) == ["sub-03"]
    assert os.listdir(tmp_path / "out/sub-03") == ["meg"]


def test_a_subfolder_is_copied_relative_to_it(family, source, tmp_path):
    view = source.with_filter(sub="02") / "sub-02"
    run(view.copy(str(tmp_path / "out")))
    assert sorted(_tree(tmp_path / "out")) == [
        "ses-1/anat/sub-02_ses-1_T1w.nii.gz",
        "ses-2/func/sub-02_ses-2_task-rest_bold.json",
        "ses-2/func/sub-02_ses-2_task-rest_bold.nii.gz",
    ]


def test_filter_given_to_the_call(family, source, tmp_path):
    given = {"sub": "02", "associated": True}
    run(source.copy(str(tmp_path / "a"), filter=given))
    run(source.with_filter(**given).copy(str(tmp_path / "b")))
    assert _tree(tmp_path / "a") == _tree(tmp_path / "b")
    assert sorted(_tree(tmp_path / "a")) == _listed(source.with_filter(**given))
    # on a filtered path, both filters apply
    run(source.with_filter(datatype="anat").copy(
        str(tmp_path / "c"), filter={"sub": "02"}
    ))
    assert sorted(_tree(tmp_path / "c")) == [
        "sub-02/ses-1/anat/sub-02_ses-1_T1w.nii.gz",
    ]
    with pytest.raises(TypeError, match="filter="):
        run(source.copy(str(tmp_path / "d"), filter="sub-01"))


def test_an_unfiltered_copy_is_bagofs(family, local_copy, tmp_path):
    from bagof.paths import AsyncPath, Path

    plain = Path if family is BidsPath else AsyncPath
    ours = run(family(str(local_copy)).copy(str(tmp_path / "a")))
    theirs = run(plain(str(local_copy)).copy(str(tmp_path / "b")))
    assert isinstance(ours, family) and ours._filt is None
    assert type(ours.wrapped) is type(theirs.wrapped)
    assert _tree(tmp_path / "a") == _tree(tmp_path / "b") == DATASET
    # with filter=None, too
    run(family(str(local_copy)).copy(str(tmp_path / "c"), filter=None))
    assert _tree(tmp_path / "c") == DATASET


def test_existing_files_are_overwritten(family, source, tmp_path):
    out = tmp_path / "out/sub-01/anat"
    out.mkdir(parents=True)
    (out / "sub-01_T1w.nii.gz").write_text("old")
    (out / "other.txt").write_text("kept")
    run(source.with_filter(sub="01").copy(str(tmp_path / "out")))
    assert (out / "sub-01_T1w.nii.gz").read_text() == "x"
    assert (out / "other.txt").read_text() == "kept"


# -- a virtual destination ----------------------------------------------------------

DEST = "memory://dest"


@pytest.fixture
def dest(family):
    from fsspec.implementations.memory import MemoryFileSystem

    for name, text in DESCRIPTION.items():
        MemoryFileSystem().pipe(f"/dest/{name}", text.encode())
    return family(DEST, mode="w").with_filter(sub="01", virtual=True)


def test_onto_a_virtual_destination(family, dest):
    result = run(family(URL).with_filter(sub="01", kind="data").copy(dest))
    assert result._filt is dest._filt
    assert _listed(result) == [
        "sub-01/anat/sub-01_T1w.nii.gz",
        "sub-01/func/sub-01_task-rest_bold.nii.gz",
    ]


def test_onto_a_virtual_destination_it_would_not_list(family, dest):
    # sub-01 is listed there, sub-02 is not: nothing is written
    with pytest.raises(FilteredOutError):
        run(family(URL).with_filter(sub=["01", "02"], kind="data").copy(dest))
    assert rel(run(dest.with_filter(None).rglob("*")), root=DEST) == [
        "dataset_description.json",
    ]
    # a folder without a filter is refused there, as before
    with pytest.raises(FilteredOutError, match="folder"):
        run(family(URL).copy(dest))


def test_the_destination_cache_sees_the_copy(family, dest, listed_dirs):
    assert _listed(dest) == []          # listed, and remembered
    run(family(URL).with_filter(sub="01").copy(dest))
    listed_dirs.clear()
    assert _listed(dest) == [
        name for name in sorted(DATASET) if name.startswith("sub-01/")
    ]
    assert listed_dirs == []            # from the cache, with the copies


# -- requests and concurrency -------------------------------------------------------

def test_the_source_is_listed_once(family, tmp_path, listed_dirs):
    run(family(URL).with_filter(sub="01").rglob("*", type="file"))
    listing = list(listed_dirs.calls)
    listed_dirs.clear()
    run(family(URL).with_filter(sub="01").copy(str(tmp_path / "out")))
    assert listed_dirs.calls == listing


def test_copies_are_bounded(family, source, tmp_path, monkeypatch):
    from brainfilter import _filtered, filter

    monkeypatch.setattr(filter, "_CONCURRENCY", 2)
    lock = threading.Lock()
    running, most = [0], [0]

    def start():
        with lock:
            running[0] += 1
            most[0] = max(most[0], running[0])

    def end():
        with lock:
            running[0] -= 1

    real, areal = _filtered._copy_file, _filtered._acopy_file

    def copy_file(*args):
        start()
        time.sleep(0.02)
        try:
            return real(*args)
        finally:
            end()

    async def acopy_file(*args):
        import asyncio

        start()
        await asyncio.sleep(0.02)
        try:
            return await areal(*args)
        finally:
            end()

    monkeypatch.setattr(_filtered, "_copy_file", copy_file)
    monkeypatch.setattr(_filtered, "_acopy_file", acopy_file)
    view = source.with_filter(sub=["01", "02"])
    run(view.copy(str(tmp_path / "out")))
    assert len(_tree(tmp_path / "out")) == len(_listed(view)) > 2
    assert most[0] == 2
