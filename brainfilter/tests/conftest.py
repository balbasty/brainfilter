import asyncio
import functools
import inspect
import sys

import pytest

from brainfilter._family import in_family as _in_family
from brainfilter.bidspath import AsyncBidsPath, BidsPath


def pytest_configure(config):
    config.addinivalue_line(
        "markers", "slow: a benchmark, skipped unless BRAINFILTER_BENCHMARK=1",
    )


@pytest.fixture(autouse=True)
def no_filtered_path_listed_inside(monkeypatch):
    """Fail if bagof-paths or the engine lists a filtered path (#87).

    A filtered path's `iterdir`, `glob`, `rglob` and `walk` are its
    filtered listings: bagof-paths' own walks, globs, copies and stages
    call the wrapper's, and so do the engine's walks, so a filtered path
    handed to either would be filtered twice, or not as asked. They must be
    given the bare path.
    """
    from brainfilter._filtered import AsyncFilteredMixin, FilteredMixin

    def checked(real):
        @functools.wraps(real)
        def listing(self, *args, **kwargs):
            if getattr(self, "_filt", None) is not None:
                caller = sys._getframe(1).f_globals.get("__name__", "")
                if caller.startswith(("bagof.", "brainfilter.filter")):
                    pytest.fail(
                        f"{caller} listed the filtered path {self!r} "
                        f"({real.__name__})"
                    )
            return real(self, *args, **kwargs)
        return listing

    for cls in (FilteredMixin, AsyncFilteredMixin):
        for name in ("iterdir", "glob", "rglob", "walk"):
            monkeypatch.setattr(cls, name, checked(getattr(cls, name)))


@pytest.fixture
def anyio_backend():
    """Run the async tests on asyncio (bagof-paths' bridge needs it)."""
    return "asyncio"


@pytest.fixture
def async_memory(monkeypatch):
    """Make memory:// natively async for `AsyncPath`, for one test.

    `AsyncPath("memory://...")` then gets bagof-paths' native async driver,
    over fsspec's `AsyncFileSystemWrapper` around the in-process
    `MemoryFileSystem` (whose store is shared with the sync backend), as in
    bagof-paths' own tests. No network and no credentials are involved.
    """
    pytest.importorskip("fsspec")
    wrapper = pytest.importorskip("fsspec.implementations.asyn_wrapper")
    from fsspec.implementations.memory import MemoryFileSystem

    class AsyncMemoryFileSystem(wrapper.AsyncFileSystemWrapper):
        protocol = "memory"
        async_impl = True

        def __init__(self, *args, **kwargs):
            # bagof-paths passes asynchronous= and skip_instance_cache=
            super().__init__(MemoryFileSystem(), asynchronous=True)

        @classmethod
        def _strip_protocol(cls, path):
            return MemoryFileSystem._strip_protocol(path)

    registry = sys.modules["fsspec.registry"]._registry
    monkeypatch.setitem(registry, "memory", AsyncMemoryFileSystem)
    return AsyncMemoryFileSystem


@pytest.fixture
def fail_nth(monkeypatch):
    """Make the store refuse the n-th file a commit writes (1-based).

    The failure is injected where bagof-paths moves a staged file onto its
    target, so the transaction sees the `CommitError` a real refusal gives.
    """
    from bagof.paths import _staged

    def arm(n):
        calls = []

        def wrap(real):
            def commit(*args, **kwargs):
                calls.append(args)
                if len(calls) == n:
                    raise PermissionError(13, "refused by the test")
                return real(*args, **kwargs)
            return commit

        def awrap(real):
            async def commit(*args, **kwargs):
                calls.append(args)
                if len(calls) == n:
                    raise PermissionError(13, "refused by the test")
                return await real(*args, **kwargs)
            return commit

        monkeypatch.setattr(_staged, "_commit_local", wrap(_staged._commit_local))
        monkeypatch.setattr(_staged, "_commit_remote", wrap(_staged._commit_remote))
        monkeypatch.setattr(
            _staged, "_acommit_remote", awrap(_staged._acommit_remote)
        )
        return calls

    return arm


class _Listed(list):
    """The directories a store lists, in order; `calls` says how.

    `calls` holds `("ls", directory)` for the listing of one directory and
    `("find", directory)` for a recursive listing of everything below it.
    """

    def __init__(self) -> None:
        super().__init__()
        self.calls: list[tuple[str, str]] = []

    def clear(self) -> None:
        super().clear()
        self.calls.clear()

    def record(self, operation: str, path: str) -> None:
        from fsspec.implementations.memory import MemoryFileSystem

        directory = MemoryFileSystem._strip_protocol(path).rstrip("/")
        self.append(directory)
        self.calls.append((operation, directory))


@pytest.fixture
def listed_dirs(monkeypatch):
    """Record each directory the in-process memory store lists, in order.

    A recursive listing (`find`) is recorded as its directory, too; the
    `calls` attribute tells the two apart.
    """
    pytest.importorskip("fsspec")
    from fsspec.implementations.memory import MemoryFileSystem

    listed = _Listed()
    real_ls, real_find = MemoryFileSystem.ls, MemoryFileSystem.find

    def ls(self, path, *args, **kwargs):
        listed.record("ls", path)
        return real_ls(self, path, *args, **kwargs)

    def find(self, path, *args, **kwargs):
        listed.record("find", path)
        return real_find(self, path, *args, **kwargs)

    monkeypatch.setattr(MemoryFileSystem, "ls", ls)
    monkeypatch.setattr(MemoryFileSystem, "find", find)
    return listed


def walk(f, root, **options):
    """List a dataset with a filter: the files of `rglob("*")`, sorted.

    `root` is listed as a `BidsPath`, with `f` and the options
    (`associated=`, `folders=`, `bidsignore=`) overriding its own.
    """
    from brainfilter._family import in_family
    from brainfilter.bidspath import BidsPath

    filtered = in_family(root, BidsPath).with_filter(f, **options)
    return sorted(filtered.rglob("*", type="file"), key=lambda p: p.as_posix())


async def awalk(f, root, **options):
    """List a dataset with a filter asynchronously, as an `AsyncBidsPath`."""
    from brainfilter._family import in_family
    from brainfilter.bidspath import AsyncBidsPath

    filtered = in_family(root, AsyncBidsPath).with_filter(f, **options)
    return sorted(
        [p async for p in filtered.rglob("*", type="file")],
        key=lambda p: p.as_posix(),
    )


# -- the dataset of the filtered-path tests (#87) ------------------------------------

DATASET = {
    "dataset_description.json": '{"Name": "x", "BIDSVersion": "1.10.0"}',
    "participants.tsv": "participant_id\tgroup\nsub-01\ta\nsub-02\tb\nsub-03\ta\n",
    "README": "x",
    "task-rest_bold.json": '{"RepetitionTime": 2}',
    "sub-01/anat/sub-01_T1w.nii.gz": "x",
    "sub-01/anat/sub-01_T1w.json": '{"EchoTime": 1}',
    "sub-01/func/sub-01_task-rest_bold.nii.gz": "x",
    "sub-01/func/sub-01_task-rest_events.tsv": "onset\n",
    "sub-02/ses-1/anat/sub-02_ses-1_T1w.nii.gz": "x",
    "sub-02/ses-2/func/sub-02_ses-2_task-rest_bold.nii.gz": "x",
    "sub-02/ses-2/func/sub-02_ses-2_task-rest_bold.json": '{"RepetitionTime": 3}',
    "sub-03/anat/sub-03_T1w.nii.gz": "x",
    "sub-03/meg/sub-03_task-rest_meg.ds/a.meg4": "x",
    "sub-03/meg/sub-03_task-rest_meg.ds/b.res4": "x",
    "derivatives/prep/sub-01/anat/sub-01_desc-x_T1w.nii.gz": "x",
    "derivatives/prep/sub-02/anat/sub-02_desc-x_T1w.nii.gz": "x",
    "code/run.py": "x",
    ".git/HEAD": "x",
}
URL = "memory://filtered"


def write_files(root, files):
    root = BidsPath(str(root), mode="w") if isinstance(root, str) else (
        _in_family(root, BidsPath).with_mode("w")
    )
    for rel, content in files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)


BARE = {"sub-01/anat/sub-01_T1w.nii.gz": "x", "sub-02/anat/sub-02_T1w.nii.gz": "x"}


@pytest.fixture
def local_copy(tmp_path_factory):
    """The dataset on a local disk, to read what `select` needs."""
    root = tmp_path_factory.mktemp("filtered")
    write_files(str(root), DATASET)
    return BidsPath(str(root))


@pytest.fixture
def filtered_store():
    """The dataset of the filtered-path tests, at `URL` in memory (#87)."""
    pytest.importorskip("upath")
    from fsspec.implementations.memory import MemoryFileSystem

    MemoryFileSystem.store.clear()
    MemoryFileSystem.pseudo_dirs[:] = [""]
    write_files(URL, DATASET)
    write_files("memory://bare", BARE)     # no dataset_description.json
    yield URL
    MemoryFileSystem.store.clear()
    MemoryFileSystem.pseudo_dirs[:] = [""]


_LOOP = []


@pytest.fixture(params=["sync", "async", "async-native"])
def family(request, filtered_store):
    """The family a test lists with: sync, async (a thread), native async.

    The async calls of a test run on one event loop (see `run`).
    """
    if request.param == "async-native":
        request.getfixturevalue("async_memory")
        assert type(AsyncBidsPath(URL).wrapped).__name__ == "AsyncFSPath"
    loop = asyncio.new_event_loop()
    _LOOP.append(loop)
    yield BidsPath if request.param == "sync" else AsyncBidsPath
    _LOOP.remove(loop)
    loop.close()


def run(value):
    """The result of a call, sync or async: a list for an iterator."""
    if hasattr(value, "__aiter__"):
        async def collect():
            return [item async for item in value]
        return _LOOP[-1].run_until_complete(collect())
    if inspect.isawaitable(value):
        async def wait():
            return await value
        return _LOOP[-1].run_until_complete(wait())
    if hasattr(value, "__next__"):
        return list(value)
    return value


def rel(paths, root=URL):
    """The paths, relative to `root`, sorted."""
    top = BidsPath(root)
    return sorted(_in_family(p, BidsPath).relative_to(top).as_posix() for p in paths)


def files(paths, root=URL):
    """The files among the paths, relative to `root`, sorted."""
    return [r for r in rel(paths, root) if r in DATASET]
