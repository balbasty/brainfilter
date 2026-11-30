import functools
import sys

import pytest


def pytest_configure(config):
    config.addinivalue_line(
        "markers", "slow: a benchmark, skipped unless BRAINFILTER_BENCHMARK=1",
    )


@pytest.fixture(autouse=True)
def no_filtered_path_listed_inside(monkeypatch):
    """Fail if bagof-paths or the engine lists a filtered path (#87).

    A filtered path's `iterdir` is its filtered listing: bagof-paths' own
    walks, globs and copies call the wrapper's `iterdir`, and so do the
    engine's walks, so a filtered path handed to either would be filtered
    twice, or not as asked. They must be given the bare path.
    """
    from brainfilter._filtered import AsyncFilteredMixin, FilteredMixin

    def checked(real):
        @functools.wraps(real)
        def iterdir(self):
            if getattr(self, "_filt", None) is not None:
                caller = sys._getframe(1).f_globals.get("__name__", "")
                if caller.startswith(("bagof.", "brainfilter.filter")):
                    pytest.fail(f"{caller} listed the filtered path {self!r}")
            return real(self)
        return iterdir

    for cls in (FilteredMixin, AsyncFilteredMixin):
        monkeypatch.setattr(cls, "iterdir", checked(cls.iterdir))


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

    return in_family(root, BidsPath).with_filter(f, **options)._listed_files()


async def awalk(f, root, **options):
    """List a dataset with a filter asynchronously, as an `AsyncBidsPath`."""
    from brainfilter._family import in_family
    from brainfilter.bidspath import AsyncBidsPath

    filtered = in_family(root, AsyncBidsPath).with_filter(f, **options)
    return await filtered._alisted_files()
