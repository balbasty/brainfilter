"""How many listing requests a filtered walk makes (#88).

The store is an fsspec memory filesystem that counts its `ls` (one
directory) and `find` (everything below a directory, in one request, as
on an object store or OpenNeuro), used through bagof-paths, synchronously
and asynchronously (natively, and in a worker thread). A walk prunes with
`could_match` at every level, and lists a folder in one `find` once
nothing below it can be ruled out.
"""

from __future__ import annotations

import sys

import pytest

from brainfilter.bidspath import AsyncBidsPath, BidsPath
from brainfilter.conditions import Not
from brainfilter.filter import BidsFilter
from brainfilter.tests.conftest import awalk, walk

fsspec = pytest.importorskip("fsspec")
pytest.importorskip("upath")
from fsspec.implementations.asyn_wrapper import (  # noqa: E402
    AsyncFileSystemWrapper,
)
from fsspec.implementations.memory import MemoryFileSystem  # noqa: E402

PROTOCOL = "countmem"


class CountingMemory(MemoryFileSystem):
    """An in-process store that records its listing requests."""

    protocol = PROTOCOL
    store: dict = {}
    pseudo_dirs = [""]
    calls: list[tuple[str, str]] = []

    @classmethod
    def _strip_protocol(cls, path):
        if isinstance(path, str) and path.startswith(PROTOCOL + "://"):
            path = path[len(PROTOCOL) + 3 :]
        return super()._strip_protocol(path)

    def ls(self, path, detail=True, **kwargs):
        self.calls.append(("ls", self._strip_protocol(path).rstrip("/")))
        return super().ls(path, detail=detail, **kwargs)

    def find(self, path, *args, **kwargs):
        self.calls.append(("find", self._strip_protocol(path).rstrip("/")))
        return super().find(path, *args, **kwargs)


class AsyncCountingMemory(AsyncFileSystemWrapper):
    """The same store, natively async for bagof-paths' `AsyncPath`."""

    protocol = PROTOCOL
    async_impl = True

    def __init__(self, *args, **kwargs):
        super().__init__(CountingMemory(), asynchronous=True)

    @classmethod
    def _strip_protocol(cls, path):
        return CountingMemory._strip_protocol(path)


N = 8
FILES = [
    "dataset_description.json",
    "participants.tsv",
    "README",
    "task-rest_bold.json",
]
for _s in range(1, N + 1):
    _sub = f"sub-{_s:02d}"
    _sessions = (
        [("", _sub)] if _s <= 6 else [(f"ses-{t}/", f"{_sub}_ses-{t}") for t in (1, 2)]
    )
    for _ses, _pre in _sessions:
        FILES += [
            f"{_sub}/{_ses}anat/{_pre}_T1w.nii.gz",
            f"{_sub}/{_ses}anat/{_pre}_T1w.json",
            f"{_sub}/{_ses}func/{_pre}_task-rest_bold.nii.gz",
            f"{_sub}/{_ses}func/{_pre}_task-rest_events.tsv",
        ]
FILES += [
    "sub-08/ses-2/meg/sub-08_ses-2_task-rest_meg.ds/a.meg4",
    "sub-08/ses-2/meg/sub-08_ses-2_task-rest_meg.ds/b.res4",
    "derivatives/prep/dataset_description.json",
    "derivatives/prep/sub-01/anat/sub-01_desc-x_T1w.nii.gz",
    "derivatives/prep/sub-02/func/sub-02_task-rest_desc-x_bold.nii.gz",
    "sourcedata/sub-01/raw/scan.zip",
    "code/run.py",
    ".git/objects/ab/cdef",
]
ROOT = "/ds"
URL = f"{PROTOCOL}://{ROOT.lstrip('/')}"


@pytest.fixture
def store(monkeypatch):
    from upath.registry import register_implementation

    register_implementation(
        PROTOCOL, "upath.implementations.memory.MemoryPath", clobber=True
    )
    registry = sys.modules["fsspec.registry"]._registry
    monkeypatch.setitem(registry, PROTOCOL, CountingMemory)
    CountingMemory.store.clear()
    CountingMemory.pseudo_dirs[:] = [""]
    root = BidsPath(URL, mode="w")
    for rel in FILES:
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(
            "participant_id\n" + "\n".join(f"sub-{s:02d}" for s in range(1, N + 1))
            if rel == "participants.tsv"
            else "{}"
        )
    CountingMemory.calls.clear()
    yield CountingMemory.calls
    CountingMemory.store.clear()
    CountingMemory.pseudo_dirs[:] = [""]


@pytest.fixture(params=["sync", "async", "async-native"])
def listed(request, store, monkeypatch):
    """List with a walk; return the kept paths, relative, and the requests."""
    if request.param == "async-native":
        registry = sys.modules["fsspec.registry"]._registry
        monkeypatch.setitem(registry, PROTOCOL, AsyncCountingMemory)

    def run(f):
        store.clear()
        if request.param == "sync":
            root = BidsPath(URL)
            kept = walk(f, root)
        else:
            root = AsyncBidsPath(URL)
            native = type(root.wrapped).__name__ == "AsyncFSPath"
            assert native is (request.param == "async-native")
            kept = _run(awalk(f, root))
        calls = list(store)
        rel = [p.relative_to(root).as_posix() for p in kept]
        # what select keeps of the whole listing, read synchronously
        registry = sys.modules["fsspec.registry"]._registry
        native, registry[PROTOCOL] = registry[PROTOCOL], CountingMemory
        try:
            whole = BidsPath(URL)
            expected = f.select([whole / r for r in FILES], root=whole)
        finally:
            registry[PROTOCOL] = native
        assert rel == [p.relative_to(whole).as_posix() for p in expected], f
        return rel, calls

    return run


def _run(coroutine):
    import asyncio

    return asyncio.run(coroutine)


def _under(calls, folder):
    """The requests that list `folder` or something in it."""
    return [
        (op, d)
        for op, d in calls
        if d == f"{ROOT}/{folder}" or d.startswith(f"{ROOT}/{folder}/")
    ]


@pytest.mark.parametrize(
    "subjects",
    [
        ["99"],
        ["01"],
        ["03", "05"],
        ["02", "07", "08"],
        [f"{s:02d}" for s in range(1, N + 1)],
    ],
)
def test_subjects_cost_one_request_each(listed, subjects):
    # the root, then one recursive listing per kept subject (with sessions
    # or without), whatever it holds
    kept, calls = listed(BidsFilter(sub=subjects))
    found = [s for s in subjects if s != "99"]
    assert sorted(calls) == sorted(
        [
            ("ls", ROOT),
            *(("find", f"{ROOT}/sub-{s}") for s in found),
        ]
    )
    assert len(calls) == 1 + len(found)
    assert bool(kept) is bool(found)


def test_a_combination_of_subjects_costs_the_same(listed):
    f = BidsFilter(sub="02") | (BidsFilter(sub=Not("01")) & BidsFilter(sub="08"))
    _, calls = listed(f)
    assert sorted(calls) == [
        ("find", f"{ROOT}/sub-02"),
        ("find", f"{ROOT}/sub-08"),
        ("ls", ROOT),
    ]


def test_a_datatype_never_lists_the_others(listed):
    _, calls = listed(BidsFilter(datatype="anat"))
    assert not [d for _, d in calls if "/func" in d or "/meg" in d]
    # the subjects (and sessions) a level at a time; anat in one request
    assert not [d for op, d in calls if op == "find" and "anat" not in d]
    anat = {d for op, d in calls if op == "find"}
    assert anat == {f"{ROOT}/sub-{s:02d}/anat" for s in range(1, 7)} | {
        f"{ROOT}/sub-{s:02d}/ses-{t}/anat" for s in (7, 8) for t in (1, 2)
    }
    # sub-07/ses-2 and sub-08/ses-2 hold no anat folder, which a listing
    # of the session tells
    assert len(calls) == 1 + N + 4 + len(anat)


def test_a_datatype_and_subjects(listed):
    _, calls = listed(BidsFilter(sub=["01", "08"], datatype="func"))
    assert sorted(calls) == sorted(
        [
            ("ls", ROOT),
            ("ls", f"{ROOT}/sub-01"),
            ("ls", f"{ROOT}/sub-08"),
            ("ls", f"{ROOT}/sub-08/ses-1"),
            ("ls", f"{ROOT}/sub-08/ses-2"),
            ("find", f"{ROOT}/sub-01/func"),
            ("find", f"{ROOT}/sub-08/ses-1/func"),
            ("find", f"{ROOT}/sub-08/ses-2/func"),
        ]
    )


@pytest.mark.parametrize(
    "f",
    [
        BidsFilter(sub="08", suffix="meg"),
        BidsFilter(sub="08", suffix="bold"),
        BidsFilter(sub="08", extension=".json"),
        BidsFilter(sub="08", task="rest"),
        BidsFilter(sub="08", kind="data"),
        BidsFilter(sub="08", kind="sidecar"),
        BidsFilter(sub="08", include="*.tsv"),
        BidsFilter(sub="08", exclude="*.ds"),
        BidsFilter(sub="08") & ~BidsFilter(suffix="T1w"),
    ],
)
def test_a_condition_on_file_names_lists_a_subject_whole(listed, f):
    # no listing is saved by a condition on the names of files (a directory
    # recording, which one could rule out, comes with the recursive listing)
    _, calls = listed(f)
    assert sorted(calls) == [("find", f"{ROOT}/sub-08"), ("ls", ROOT)]


def test_a_suffix_costs_one_request_per_subject(listed):
    _, calls = listed(BidsFilter(suffix="T1w"))
    assert sorted(calls) == sorted(
        [
            ("ls", ROOT),
            *(("find", f"{ROOT}/sub-{s:02d}") for s in range(1, N + 1)),
        ]
    )


def test_a_session_lists_the_subjects_a_level_at_a_time(listed):
    # the session folders that fail are pruned, and so are the datatype
    # folders of the subjects without sessions, whose names have none
    _, calls = listed(BidsFilter(ses="2", suffix="bold"))
    assert sorted(calls) == sorted(
        [
            ("ls", ROOT),
            *(("ls", f"{ROOT}/sub-{s:02d}") for s in range(1, N + 1)),
            ("find", f"{ROOT}/sub-07/ses-2"),
            ("find", f"{ROOT}/sub-08/ses-2"),
        ]
    )
    assert len(calls) == 11


def test_a_session_in_a_subject_without_sessions_is_not_valid_bids(store):
    # select judges such a name exactly; a walk, which prunes the datatype
    # folders of a subject without sessions, misses it (as it misses a name
    # that contradicts its subject folder)
    odd = "sub-01/anat/sub-01_ses-2_T1w.nii.gz"
    (BidsPath(URL, mode="w") / odd).write_text("x")
    f = BidsFilter(ses="2")
    assert f.matches(odd) and f.select([odd]) == [odd]
    assert not f.could_match("sub-01/anat")
    kept = [p.relative_to(BidsPath(URL)).as_posix() for p in walk(f, URL)]
    assert odd not in kept


def test_sidecar_values_do_not_stop_a_recursive_listing(listed):
    _, calls = listed(BidsFilter(sub="03", RepetitionTime=2))
    assert sorted(calls) == [("find", f"{ROOT}/sub-03"), ("ls", ROOT)]


@pytest.mark.parametrize(
    "f",
    [
        BidsFilter(),
        BidsFilter(sub="01"),
        BidsFilter(suffix="T1w"),
        BidsFilter(datatype="anat"),
        BidsFilter(kind="other"),
    ],
)
def test_an_optional_folder_not_asked_for_is_never_listed(listed, f):
    _, calls = listed(f)
    for folder in ("derivatives", "sourcedata", "code", ".git"):
        assert not _under(calls, folder), (f, folder)
    # the root itself is never listed recursively
    assert ("find", ROOT) not in calls


def test_an_optional_folder_asked_for_is_listed(listed):
    _, calls = listed(BidsFilter(folders={"derivatives"}))
    assert ("find", f"{ROOT}/derivatives") in calls
    assert not _under(calls, "sourcedata") and not _under(calls, "code")
    # a derivative dataset is pruned as the raw one is
    _, calls = listed(BidsFilter(sub="02", folders={"derivatives"}))
    assert ("find", f"{ROOT}/derivatives/prep/sub-02") in calls
    assert not _under(calls, "derivatives/prep/sub-01")


def test_without_a_recursive_listing_the_walk_goes_a_level_at_a_time(
    store, monkeypatch
):
    import brainfilter.filter as filter_module

    monkeypatch.setattr(filter_module, "_lists_whole", lambda *args: False)
    f = BidsFilter(sub="01")
    kept = walk(f, BidsPath(URL))
    assert [p.relative_to(BidsPath(URL)).as_posix() for p in kept] == (f.select(FILES))
    assert sorted(store) == [
        ("ls", ROOT),
        ("ls", f"{ROOT}/sub-01"),
        ("ls", f"{ROOT}/sub-01/anat"),
        ("ls", f"{ROOT}/sub-01/func"),
    ]


def test_a_local_store_is_listed_a_level_at_a_time(tmp_path, monkeypatch):
    import brainfilter.filter as filter_module

    called = []
    monkeypatch.setattr(
        filter_module, "_listed_whole", lambda folder: called.append(folder)
    )
    root = BidsPath(str(tmp_path), mode="w")
    for rel in FILES:
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text("{}")
    f = BidsFilter(sub="01")
    kept = walk(f, root.with_mode("r"))
    assert [p.relative_to(root).as_posix() for p in kept] == f.select(FILES)
    assert not called


# -- filtered paths (#87) -----------------------------------------------------------


@pytest.fixture(params=["sync", "async", "async-native"])
def filtered(request, store, monkeypatch):
    """List with a filtered path; return what a call gives, and the requests.

    `run(call)` calls `call(root)` on the filtered dataset of the family,
    and collects what it gives (a list for an iterator).
    """
    if request.param == "async-native":
        registry = sys.modules["fsspec.registry"]._registry
        monkeypatch.setitem(registry, PROTOCOL, AsyncCountingMemory)
    cls = BidsPath if request.param == "sync" else AsyncBidsPath

    def run(f, call):
        store.clear()
        root = cls(URL).with_filter(f)
        result = call(root)
        if hasattr(result, "__aiter__") or hasattr(result, "__await__"):

            async def collect():
                if hasattr(result, "__aiter__"):
                    return [item async for item in result]
                return await result

            result = _run(collect())
        elif hasattr(result, "__next__"):
            result = list(result)
        return result, list(store)

    return run


@pytest.mark.parametrize(
    "call",
    [
        lambda root: root.iterdir(),
        lambda root: root.subjects(),
        lambda root: root.keys(),
    ],
)
def test_a_filtered_listing_of_the_root_costs_one_request(filtered, call):
    # the root is found by its own listing, which the listing uses
    _, calls = filtered(BidsFilter(sub=["01", "07"]), call)
    assert calls == [("ls", ROOT)]


def test_a_filtered_iterdir_lists_only_the_folder(filtered):
    kept, calls = filtered(
        BidsFilter(sub="07"), lambda root: (root / "sub-07").iterdir()
    )
    assert sorted(p.name for p in kept) == ["ses-1", "ses-2"]
    # the folder, and the root once, to find it is the dataset root
    assert sorted(calls) == [("ls", ROOT), ("ls", f"{ROOT}/sub-07")]


@pytest.mark.parametrize("subjects", [["99"], ["01"], ["03", "05"], ["02", "07", "08"]])
def test_rglob_costs_what_a_walk_costs(filtered, subjects):
    kept, calls = filtered(BidsFilter(sub=subjects), lambda root: root.rglob("*"))
    found = [s for s in subjects if s != "99"]
    assert sorted(calls) == sorted(
        [
            ("ls", ROOT),
            *(("find", f"{ROOT}/sub-{s}") for s in found),
        ]
    )
    files = {p.relative_to(BidsPath(URL)).as_posix() for p in kept} & set(FILES)
    assert sorted(files) == BidsFilter(sub=subjects).select(FILES)


def test_rglob_of_a_datatype_costs_what_a_walk_costs(filtered):
    _, calls = filtered(
        BidsFilter(sub=["01", "08"], datatype="func"), lambda root: root.rglob("*")
    )
    assert sorted(calls) == sorted(
        [
            ("ls", ROOT),
            ("ls", f"{ROOT}/sub-01"),
            ("ls", f"{ROOT}/sub-08"),
            ("ls", f"{ROOT}/sub-08/ses-1"),
            ("ls", f"{ROOT}/sub-08/ses-2"),
            ("find", f"{ROOT}/sub-01/func"),
            ("find", f"{ROOT}/sub-08/ses-1/func"),
            ("find", f"{ROOT}/sub-08/ses-2/func"),
        ]
    )


def test_a_bounded_glob_lists_no_folder_whole(filtered):
    # `*/anat/*` goes no deeper than a subject's anat folder
    kept, calls = filtered(
        BidsFilter(sub=["01", "02"]), lambda root: root.glob("*/anat/*")
    )
    assert sorted(calls) == [
        ("ls", ROOT),
        ("ls", f"{ROOT}/sub-01"),
        ("ls", f"{ROOT}/sub-01/anat"),
        ("ls", f"{ROOT}/sub-02"),
        ("ls", f"{ROOT}/sub-02/anat"),
    ]
    assert len(kept) == 4


@pytest.fixture(params=["sync", "async", "async-native"])
def kept_root(request, store, monkeypatch):
    """A filtered root kept between calls; `run(result)` collects what it gives."""
    if request.param == "async-native":
        registry = sys.modules["fsspec.registry"]._registry
        monkeypatch.setitem(registry, PROTOCOL, AsyncCountingMemory)
    cls = BidsPath if request.param == "sync" else AsyncBidsPath
    import asyncio

    loop = asyncio.new_event_loop()

    def run(result):
        if hasattr(result, "__aiter__") or hasattr(result, "__await__"):

            async def collect():
                if hasattr(result, "__aiter__"):
                    return [item async for item in result]
                return await result

            return loop.run_until_complete(collect())
        if hasattr(result, "__next__"):
            return list(result)
        return result

    yield cls, run
    loop.close()


def test_a_second_cached_listing_costs_nothing(store, kept_root):
    cls, run = kept_root
    root = cls(URL).with_filter(BidsFilter(sub="01", associated=True))
    first = run(root.rglob("*"))
    assert ("ls", ROOT) in store and ("find", f"{ROOT}/sub-01") in store
    store.clear()
    assert run(root.rglob("*")) == first
    run((root / "sub-01").iterdir())
    run(root.walk())
    run(root.subjects())
    run((root / "sub-01" / "anat").glob("*.nii.gz"))
    assert store == []


def test_a_write_to_a_cached_selection_costs_no_listing(store, kept_root):
    cls, run = kept_root
    root = cls(URL, mode="w").with_filter(
        BidsFilter(sub="01", suffix="T1w", associated={"sidecar"})
    )
    run(root.rglob("*"))
    new = "sub-01/anat/sub-01_acq-x_T1w.json"
    run((root / new).write({"EchoTime": 1}))
    store.clear()
    kept = run(root.rglob("*"))
    assert new in [p.relative_to(BidsPath(URL)).as_posix() for p in kept]
    assert store == []


def test_a_folder_made_has_the_selection_listed_again(store, kept_root):
    cls, run = kept_root
    root = cls(URL, mode="w").with_filter(BidsFilter(sub="01", associated=True))
    run(root.rglob("*"))
    run((root / "sub-01" / "dwi").mkdir())
    store.clear()
    kept = run(root.rglob("*"))
    assert ("ls", ROOT) in store
    assert "sub-01/dwi" in [p.relative_to(BidsPath(URL)).as_posix() for p in kept]


def test_a_virtual_path_asks_its_cache(store, kept_root):
    cls, run = kept_root
    root = cls(URL).with_filter(
        BidsFilter(sub="01", suffix="T1w", kind="data"), virtual=True
    )
    run(root.rglob("*"))
    store.clear()
    listed = root / "sub-01/anat/sub-01_T1w.nii.gz"
    unlisted = root / "sub-01/anat/sub-01_T1w.json"
    assert run(listed.exists()) and run(listed.is_file())
    assert not run(unlisted.exists()) and not run((root / "sub-02").is_dir())
    assert run((root / "sub-01").is_dir())
    assert store == []


def test_m6_a_write_that_failed_keeps_the_cache(store, kept_root):
    cls, run = kept_root
    root = cls(URL, mode="w").with_filter(BidsFilter(sub="01", associated=True))
    run(root.rglob("*"))
    with pytest.raises(FileNotFoundError):
        run((root / "sub-01/anat/nope.nii.gz").unlink())
    with pytest.raises(FileExistsError):
        run((root / "sub-01").mkdir())
    store.clear()
    run(root.rglob("*"))
    assert store == []


def test_m6_a_file_renamed_or_copied_keeps_the_cache(store, kept_root):
    cls, run = kept_root
    root = cls(URL, mode="w").with_filter(
        BidsFilter(sub="01", suffix="T1w", associated={"sidecar"})
    )
    run(root.rglob("*"))
    old = root / "sub-01/anat/sub-01_T1w.json"
    run(old.rename(root / "sub-01/anat/sub-01_acq-r_T1w.json"))
    run(
        (root / "sub-01/anat/sub-01_acq-r_T1w.json").copy(
            str(BidsPath(URL) / "sub-01/anat/sub-01_acq-c_T1w.json")
        )
    )
    store.clear()
    kept = [p.relative_to(BidsPath(URL)).as_posix() for p in run(root.rglob("*"))]
    assert store == []
    assert "sub-01/anat/sub-01_acq-r_T1w.json" in kept
    assert "sub-01/anat/sub-01_acq-c_T1w.json" in kept
    assert "sub-01/anat/sub-01_T1w.json" not in kept


def test_the_files_of_rglob_hold_a_block_with_no_request(store):
    root = BidsPath(URL, mode="w").with_filter(BidsFilter(sub="01", associated=True))
    list(root.rglob("*", type="file"))
    new = "sub-01/anat/sub-01_acq-n_T1w.json"
    with root:
        (root / new).write({"A": 1})
        store.clear()
        files = [
            p.relative_to(BidsPath(URL)).as_posix()
            for p in root.rglob("*", type="file")
        ]
        assert store == []
    assert new in files
    # the streaming listing too, from its walk (no folder holding a file of
    # the block is listed whole)
    streaming = BidsPath(URL, mode="w").with_filter(BidsFilter(sub="01"))
    with streaming:
        (streaming / new).write({"A": 2})
        store.clear()
        files = [
            p.relative_to(BidsPath(URL)).as_posix()
            for p in streaming.rglob("*", type="file")
        ]
    assert new in files


# -- type= and filter= of the listings ------------------------------------------


@pytest.fixture
def asked(store, monkeypatch):
    """Count the requests a path asked what it is makes too (`info`, `isfile`)."""

    def counted(name):
        real = getattr(CountingMemory, name)

        def member(self, path, **kwargs):
            self.calls.append((name, self._strip_protocol(path).rstrip("/")))
            return real(self, path, **kwargs)

        return member

    for name in ("info", "isfile"):
        monkeypatch.setattr(CountingMemory, name, counted(name))
    asked = BidsPath(URL) / "README"
    store.clear()
    assert asked.is_file() and asked.parent.is_dir() and store
    store.clear()
    return store


KEPT = [None, BidsFilter(sub="01"), BidsFilter(sub="01", associated=True)]


@pytest.mark.parametrize("f", KEPT, ids=["bare", "streaming", "cached"])
def test_type_costs_what_the_listing_costs(asked, kept_root, f):
    cls, run = kept_root

    def fresh():
        return cls(URL) if f is None else cls(URL).with_filter(f)

    asked.clear()
    everything = run(fresh().rglob("*"))
    plain = sorted(asked)  # a level's listings run at once, async
    for kind in ("file", "dir"):
        asked.clear()
        root = fresh()
        typed = run(root.rglob("*", type=kind))
        assert sorted(asked) == plain, kind
        assert 0 < len(typed) < len(everything)
        if f is not None and f.associated:
            # a second listing comes from the cache
            asked.clear()
            assert run(root.rglob("*", type=kind)) == typed
            assert asked == []


G = BidsFilter(datatype="anat", associated=False)


@pytest.mark.parametrize("f", KEPT, ids=["bare", "streaming", "cached"])
def test_a_filter_per_call_costs_a_fresh_listing(asked, kept_root, f):
    cls, run = kept_root
    root = cls(URL) if f is None else cls(URL).with_filter(f)
    run(root.rglob("*"))
    for g in (G, BidsFilter(suffix="T1w", associated=True)):
        asked.clear()
        once = run(root.rglob("*", filter=g))
        per_call = sorted(asked)
        asked.clear()
        fresh = run(root.with_filter(g, **g._options).rglob("*"))
        assert sorted(asked) == per_call
        assert [p.as_posix() for p in once] == [p.as_posix() for p in fresh]
    if f is not None and f.associated:
        # the path's own cache is left as it was
        asked.clear()
        run(root.rglob("*"))
        assert asked == []
