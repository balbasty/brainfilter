"""`BidsFilter.awalk`: the sync walk tests, mirrored with coroutines."""
import pytest

from brainfilter.bidspath import AsyncBidsPath, BidsPath
from brainfilter.conditions import Not
from brainfilter.filter import BidsFilter
from brainfilter.tests.conftest import awalk, walk
from brainfilter.tests.test_filter import LISTING, SET_UP, _make

pytestmark = pytest.mark.anyio

FILTERS = [BidsFilter(), BidsFilter(sub="02"), BidsFilter(folders="derivatives"),
           BidsFilter(datatype="anat"), BidsFilter(task="rest", exclude="*.tsv")]


async def test_awalk_local(tmp_path):
    _make(tmp_path, LISTING)
    root = AsyncBidsPath(str(tmp_path))
    for f in FILTERS:
        kept = await awalk(f, str(tmp_path))
        assert all(isinstance(p, AsyncBidsPath) for p in kept)
        assert [p.relative_to(root).as_posix() for p in kept] == f.select(LISTING)
        assert kept == walk(f, str(tmp_path))
        assert await awalk(f, root) == kept


@pytest.fixture
def memory_listing():
    pytest.importorskip("upath")
    from fsspec.implementations.memory import MemoryFileSystem

    MemoryFileSystem.store.clear()
    MemoryFileSystem.pseudo_dirs[:] = [""]
    _make(BidsPath("memory:///brainfilter-walk"), LISTING)
    yield "memory:///brainfilter-walk"
    MemoryFileSystem.store.clear()
    MemoryFileSystem.pseudo_dirs[:] = [""]


async def test_awalk_memory_native_async(memory_listing, async_memory):
    root = AsyncBidsPath(memory_listing)
    assert type(root.wrapped).__name__ == "AsyncFSPath"   # the native driver
    for f in FILTERS:
        kept = await awalk(f, root)
        assert all(isinstance(p, AsyncBidsPath) for p in kept)
        assert all(type(p.wrapped).__name__ == "AsyncFSPath" for p in kept)
        assert [p.relative_to(root).as_posix() for p in kept] == f.select(LISTING)
        assert await awalk(f, memory_listing) == kept


async def test_awalk_companion_files(tmp_path):
    _make(tmp_path, SET_UP)
    root = AsyncBidsPath(str(tmp_path))
    for f in (BidsFilter(task="rest"), BidsFilter(ses="2"),
              BidsFilter(suffix="pet"), BidsFilter(acq="crosstalk"),
              BidsFilter(suffix="photo"), BidsFilter(acq="b"),
              BidsFilter(task="noise", ses="1")):
        kept = await awalk(f, root)
        assert [p.relative_to(root).as_posix() for p in kept] == f.select(SET_UP)


async def test_awalk_results_read_asynchronously(tmp_path):
    (tmp_path / "dataset_description.json").write_text('{"Name": "x"}')
    (tmp_path / "participants.tsv").write_text("participant_id\nsub-01\n")
    (tmp_path / "sub-01" / "anat").mkdir(parents=True)
    (tmp_path / "sub-01" / "anat" / "sub-01_T1w.nii.gz").write_bytes(b"")
    kept = {p.name: p for p in await awalk(BidsFilter(), str(tmp_path))}
    assert await kept["dataset_description.json"].get("Name") == "x"
    assert await kept["participants.tsv"].as_list() == [
        {"participant_id": "sub-01"}
    ]
    assert all(p.mode == "r" for p in kept.values())


@pytest.fixture
def count_listings(monkeypatch):
    """Record each directory the in-process memory store lists, and how many
    listings were running at once at most. A recursive listing (`find`) is
    recorded as `<directory>/**`."""
    import threading
    import time

    from fsspec.implementations.memory import MemoryFileSystem

    listed = []
    running = [0, 0]   # now, most
    lock = threading.Lock()

    def counted(real, mark):
        def listing(self, path, *args, **kwargs):
            with lock:
                listed.append(
                    MemoryFileSystem._strip_protocol(path).rstrip("/") + mark
                )
                running[0] += 1
                running[1] = max(running)
            try:
                time.sleep(0.02)   # long enough for siblings to overlap
                return real(self, path, *args, **kwargs)
            finally:
                with lock:
                    running[0] -= 1
        return listing

    monkeypatch.setattr(MemoryFileSystem, "ls", counted(MemoryFileSystem.ls, ""))
    monkeypatch.setattr(
        MemoryFileSystem, "find", counted(MemoryFileSystem.find, "/**")
    )
    return listed, running


WALKED = {"", "sub-01", "sub-01/ses-1", "sub-01/ses-1/anat",
          "sub-01/ses-1/fmap", "sub-01/ses-2", "sub-01/ses-2/func", "sub-02",
          "sub-02/ses-1", "sub-02/ses-1/anat", "sub-02/ses-1/dwi", "phenotype"}


def _sync_memory(monkeypatch):
    """Make memory:// synchronous again (the store is the same)."""
    import sys

    from fsspec.implementations.memory import MemoryFileSystem

    registry = sys.modules["fsspec.registry"]._registry
    monkeypatch.setitem(registry, "memory", MemoryFileSystem)


async def test_awalk_native_async_prunes_and_lists_levels_at_once(
    memory_listing, async_memory, count_listings, monkeypatch
):
    from fsspec.implementations.memory import MemoryFileSystem

    # a deep hidden tree and skipped folders that must never be listed
    for rel in [f".git/objects/{a}/{b}" for a in "abcd" for b in "xyz"] + [
        "derivatives/a/b/c/d.txt", "sourcedata/a/b/c.zip",
    ]:
        MemoryFileSystem().pipe_file(f"/brainfilter-walk/{rel}", b"")
    listed, running = count_listings
    root = AsyncBidsPath(memory_listing)
    assert type(root.wrapped).__name__ == "AsyncFSPath"
    prefix = "/brainfilter-walk"
    # Without recursive listings, the walk lists one level at a time.
    import brainfilter.filter as filter_module

    monkeypatch.setattr(filter_module, "_lists_whole", lambda *args: False)
    f = BidsFilter(extension=Not(".foo"))
    kept = await awalk(f, root)
    assert [p.relative_to(root).as_posix() for p in kept] == f.select(LISTING)
    assert sorted(listed) == sorted(
        (prefix + "/" + d).rstrip("/") for d in WALKED
    )
    assert running[1] > 1           # one level's directories at once
    # the sync walk lists the same directories, on the synchronous store
    _sync_memory(monkeypatch)
    listed.clear()
    assert walk(f, memory_listing) == [
        BidsPath(memory_listing) / p.relative_to(root).as_posix() for p in kept
    ]
    assert sorted(set(listed)) == sorted(
        (prefix + "/" + d).rstrip("/") for d in WALKED
    )


async def test_awalk_lists_each_top_level_folder_in_one_listing(
    memory_listing, async_memory, count_listings
):
    from fsspec.implementations.memory import MemoryFileSystem

    for rel in [f".git/objects/{a}/{b}" for a in "abcd" for b in "xyz"] + [
        "derivatives/a/b/c/d.txt", "sourcedata/a/b/c.zip",
    ]:
        MemoryFileSystem().pipe_file(f"/brainfilter-walk/{rel}", b"")
    listed, running = count_listings
    root = AsyncBidsPath(memory_listing)
    # nothing can be ruled out below a top-level folder: one recursive
    # listing each, all at once, and none of the hidden or skipped folders
    kept = await awalk(BidsFilter(), root)
    assert [p.relative_to(root).as_posix() for p in kept] == (
        BidsFilter().select(LISTING)
    )
    prefix = "/brainfilter-walk"
    assert sorted(listed) == [prefix, *(
        f"{prefix}/{d}/**" for d in ("phenotype", "sub-01", "sub-02")
    )]
    assert running[1] > 1


async def test_awalk_lists_folders_asked_for(memory_listing, async_memory,
                                             count_listings):
    listed, _ = count_listings
    kept = await awalk(BidsFilter(folders="derivatives"), memory_listing)
    assert "/brainfilter-walk/derivatives/**" in listed
    assert any(p.name == "x.gii" for p in kept)


async def test_walk_and_awalk_rebuild_a_root_of_the_other_family(
    memory_listing, async_memory, monkeypatch
):
    f = BidsFilter(sub="01")
    expected = f.select(LISTING)
    native = AsyncBidsPath(memory_listing)
    assert type(native.wrapped).__name__ == "AsyncFSPath"
    # a synchronous root, listed on the native async driver
    kept = await awalk(f, BidsPath(memory_listing))
    assert all(type(p.wrapped).__name__ == "AsyncFSPath" for p in kept)
    assert [p.relative_to(native).as_posix() for p in kept] == expected
    # a native async root, listed synchronously
    _sync_memory(monkeypatch)
    kept = walk(f, native)
    assert all(isinstance(p, BidsPath) for p in kept)
    assert [p.relative_to(BidsPath(memory_listing)).as_posix() for p in kept] == (
        expected
    )


def test_rebuilt_root_keeps_storage_options():
    pytest.importorskip("upath")
    from brainfilter._family import in_family

    root = BidsPath("memory:///ds", storage_options={"skip_instance_cache": True})
    rebuilt = in_family(root, AsyncBidsPath)
    assert isinstance(rebuilt, AsyncBidsPath) and str(rebuilt) == str(root)
    assert dict(rebuilt.storage_options) == {"skip_instance_cache": True}
    assert in_family(rebuilt, BidsPath).storage_options == root.storage_options
    assert rebuilt.mode == "r"
    writable = in_family(root.with_mode("w"), AsyncBidsPath)
    assert writable.mode == "w"
    assert in_family(writable, BidsPath).mode == "w"
    assert dict(writable.storage_options) == {"skip_instance_cache": True}
