"""Writes to a BIDS tree: written at once, or kept until a block ends.

A path is read-only unless it is writable (`BidsPath(url, mode="w")`, or
`path.with_mode("w")`). On a writable path, each write to a JSON or TSV
file writes it at once, in one atomic replace:

```python
ds = BidsPath("ds", mode="w")
ds["T1w.json"]["RepetitionTime"] = 2.3       # read, changed, replaced
ds["participants.tsv"]["handedness"] = ["R", "L"]
```

Inside `with path:`, the writes to the files below the path are kept in
memory instead, and written when the block ends:

```python
with ds:                                     # gives the path itself
    ds["T1w.json"]["RepetitionTime"] = 2.3
    del ds["T1w.json"]["Obsolete"]
    ds["participants.tsv"]["age"] = [30, 41]
    (ds / "sub-03")["sub-03_T1w.json"] = {"Level": "new"}  # new file

with ds.transaction() as tx:                 # the same, gives the Transaction
    ...
tx.written                                   # the files it wrote
```

The async family has the same blocks, with `async with`; see
[`AsyncTransaction`][brainfilter.AsyncTransaction].

Inside a block, every write to a covered file is kept, whichever path object
it goes through (one derived from the block's path, one built from a string,
sync or async), and every read of the tree sees them: a file's keys and
values, `as_dict()`, the directory listing (new files included), `sidecars`
and `sidecar`, `companions` and `fieldmaps`, `subjects()` and `sessions()`,
and the listings of a filtered path (`ds.with_filter(f).rglob("*")`,
`iterdir()`, `glob()`, `walk()`, sync and async), which list the new files
with the folders that hold them and read the sidecars and
`participants.tsv` as the block holds them. A write that raises leaves the
file's content as it was. Leaving the block with an exception discards
everything: nothing is written. Leaving it cleanly writes each changed file
once. A file that was read but not changed is not written, and in a table
that changed, the cells left unchanged keep their exact text.

The members a path shares with `pathlib` read the store as it is, inside a
block too: `exists`, `stat`, `read_text`, `read_bytes` and `open` do not
show a new file until the commit has written it, nor an edit before then,
and neither do `iterdir`, `glob`, `rglob` and `walk` on a path without a
filter. On a filtered path, they list the files the block holds, as the
tree does. `BidsFilter.select` lists nothing: it reads the sidecars of the
paths it is given as the block holds them, so a listing made with the
`rglob` of a path without a filter misses the new files, and one made
with a filtered path's has them.

Inside a block, the search for a file's sidecars lists each directory
below the block's root once, and uses that listing again for the rest of
the block, with the files the block holds added, until brainfilter changes
a store: a write through a path member (`mkdir`, `rename`, `copy`,
`write_bytes`, ...) or a file written outside the block. A file that
another program adds to one of those directories meanwhile is not seen, as
a change another writer makes to a file the block holds is not.

Inside a block, on a writable path, `sidecar[key]` (`await sidecar.get(key)`
in the async family) returns the transaction's own value, and
`table[column]` (`await table.get(column)`) a live column of its own table
(a `list` whose values are the table's), so a nested value changed in place
is an edit too:

```python
with ds:
    ds["T1w.json"]["Extra"]["Coil"] = "neck"     # saved on exit
    ds["T1w.json"]["Notes"].append("checked")
    ds["participants.tsv"]["age"][0] = 31        # the other cells keep their text
```

Every other read returns a copy, inside a block too: `as_dict()`,
`as_list()`, `rows()`, `values()`, `items()`, `as_dataframe()`, and the
merged `sidecar`. A value written through a file (`path[key] = value`,
`update()`, `write()`, a column set) is copied, so the caller's object is
never the file's. A value stored into a live value is not copied
(`ds["b.json"]["Y"]["s"] = ds["a.json"]["X"]` makes the two files share
one object, and a later change to it is written to both): copy it first
to keep them apart; a live column stored that way is written as the list
it holds. Outside a block, every read is a copy. A read-only path is given
copies inside a block as well. Once the block has ended, a live column
raises `RuntimeError` when it is used (its `repr()` says so instead), and
a live JSON value is a plain object that no longer belongs to the file.

Inside a block, a raw write through a path to a file the block covers would
be overwritten by the commit, or would mix with its edits, so it is refused
with `RuntimeError`: `write_text`, `write_bytes`, `open` for writing,
`touch`, `unlink`, `rename` and `replace` (either side), and every other
member that a read-only path refuses, to a JSON or TSV file below the root,
whether the transaction has read it yet or not, and to a directory that
holds a file the transaction holds (one it has read or edited), apart from
`touch`, `chmod` and `lchmod` of a directory that exists (on a remote
store: one that holds a held file that existed), which change it alone.
Raw writes to other files (a `.nii.gz`, say) are allowed, and so are reads.
`mkdir` is allowed, except where the transaction holds a file with content,
at the path or above it, since the commit would find a directory in its
place. The refusal holds whichever path the write goes through, and
from every thread and task while the transaction is open. The wrapped
driver object and the backend's own handles are not checked.

A transaction covers the files below its root, in the thread or task that
opened it (and the tasks started inside it), while it is open. A write
through the tree to one of those files from anywhere else raises
`RuntimeError` rather than being lost or written past the transaction:
from another thread (a `threading.Thread` or a `ThreadPoolExecutor` worker
does not share the block's context, so it does not join the transaction),
from a task started outside the block, and, once the block has closed, from
a task that outlived it or during its commit. A write that started before
the block opened raises the same way if the block covers the file by the
time the write holds it; if the write got there first, the block reads the
file it wrote. That ordering holds within one family (and, for the async
family, one event loop), whose writes and blocks take one lock per file.
Across them (a sync thread and an async block, two event loops, or a worker
thread of an async block and a task of its loop), whichever comes second
raises `RuntimeError` instead, and neither write is lost: the write raises,
with nothing written, if the block has already read the file, and the
block's first use of the file raises while the write is being made.
Transactions on overlapping trees cannot be nested, nor be
open at once in two threads or tasks, whether sync or async; on disjoint
trees they can. A file is known by its
location: two names for one file (`sub-01/../T1w.json` and `T1w.json`, or a
symbolic link and its target on a local disk) share one entry. A file is
read into the transaction when it is first used there, and is not read
again: a change another writer makes meanwhile is overwritten. A file that
did not exist is created only once it is given content. A file with no
sidecar has an empty `sidecar` that cannot be written to: create a sidecar
first.

Writing
-------
Before the first file is written, every changed file is serialized, so a
value that cannot be written (a tab in a TSV cell, a value JSON cannot hold
set inside a live value) raises its error with nothing written; the message
names the file, and in a JSON file the key that holds the value
(`T1w.json: Extra.Coils[0]: ...`). Two changed files where one is below the
other (`a.json` and `a.json/b.json`) raise `NotADirectoryError` there too,
on every store. On a local disk, a directory found where
a file goes, or a file where its directory goes, raises too (an
`IsADirectoryError` or `NotADirectoryError`), with nothing written. Then
the files are written one at a time, in the order the transaction first
used them (read or written), each through bagof-paths' `staged()`: it is
replaced in one step, so a reader sees the old file or the
new one, never a torn one (on POSIX and on object stores). A missing parent
directory is created first.

A set of files is not replaced atomically, on remote stores in particular.
If writing a file fails, the commit **stops there**: the files before it were
written, that file and the ones after it were not, and their edits are
dropped. [`TransactionError`][brainfilter.TransactionError] then says which
is which (`written`, `failed`, `not_written`), and its cause is the error
the write raised (a `bagof.paths.CommitError` when the store refused the
file). Stopping keeps the outcome a prefix of a known order: a file first
used after another is never written ahead of it, and a store that is down
is not tried once per remaining file. Files already written are not rolled
back. The async family writes the files one at a time too, so the report
means the same there.

If the commit is interrupted by an exception that is not an error
(`KeyboardInterrupt`, or the cancellation of an async task), that exception
propagates as itself, with a note (PEP 678, `__notes__`) saying which files
were written and which were not.

A write outside a block raises the error of its one write directly. Two
writes to one file outside a block are made one after the other, so that
neither is lost: through the sync family across the threads of the
process, and through the async family across the tasks of one event loop.
Writes from other processes are not coordinated: the last replace wins.
"""

from __future__ import annotations

import asyncio
import contextlib
import copy
import errno
import os
import posixpath
import threading
import weakref
from contextvars import ContextVar
from pathlib import PurePath, PurePosixPath
from typing import TYPE_CHECKING, Any

from brainfilter import _content
from brainfilter._family import in_family
from brainfilter._names import parse_name

if TYPE_CHECKING:
    from collections.abc import (
        AsyncIterator,
        Callable,
        Iterable,
        Iterator,
        Mapping,
    )
    from types import TracebackType

    from brainfilter.bidspath import AsyncBidsPath, BidsPath

__all__ = ["AsyncTransaction", "Transaction", "TransactionError"]

# The transactions open in this context (thread or task).
_ACTIVE: ContextVar[tuple[_TransactionBase, ...]] = ContextVar(
    "brainfilter_transactions", default=()
)

# Every transaction open (or committing) in the process, whatever context
# opened it, guarded by `_REGISTRY_LOCK`: a write from another context to a
# file one of them covers is refused rather than written past it.
_REGISTRY_LOCK = threading.Lock()
_REGISTRY: list[_TransactionBase] = []


def active_for(path: object, *, write: bool = False) -> _TransactionBase | None:
    """Return the open transaction that covers `path`, or `None`.

    A transaction that has closed (or is committing) is not active, but a
    task started inside it still sees it: with `write`, such a transaction
    raises `RuntimeError`, since a write through it would be lost. With
    `write`, a transaction that covers `path` but was opened in another
    context (a thread, or a task not started inside its block) raises
    `RuntimeError` too: the write would go past it.
    """
    own = _ACTIVE.get()
    closed = None
    for tx in own:
        if tx.covers(path):
            if tx._state == _OPEN:
                return tx
            closed = closed or tx
    if write:
        if closed is not None:
            raise closed._closed_error(path)
        elsewhere = _open_elsewhere(path, own)
        if elsewhere is not None:
            raise elsewhere._elsewhere_error(path)
    return None


def _open_elsewhere(
    path: object, own: tuple[_TransactionBase, ...]
) -> _TransactionBase | None:
    """Return a transaction covering `path` that this context is not in."""
    with _REGISTRY_LOCK:
        others = [tx for tx in _REGISTRY if not any(tx is t for t in own)]
    if not others:
        return None
    location = _location(path)
    for tx in others:
        if _within(location, tx._location):
            return tx
    return None


# The transaction whose commit is writing in this context: the commit's own
# writes go through the guarded members of the paths, and are not refused as
# raw writes to the files it covers.
_COMMITTING_HERE: ContextVar[_TransactionBase | None] = ContextVar(
    "brainfilter_committing", default=None
)

# Whether this context is writing a file through (outside every block),
# having checked under the file's lock that no transaction covers it: that
# write is brainfilter's own, and is not refused as a raw write.
_WRITING_THROUGH: ContextVar[bool] = ContextVar(
    "brainfilter_writing_through", default=False
)

# `location -> how many`: the files being read, changed and written through
# right now, outside every block (see `marking_through`). Guarded by
# `_REGISTRY_LOCK`, as is what each transaction has claimed
# (`_Buffer.claimed`).
_THROUGH: dict[object, int] = {}

# Held while a live column is put in step with its table or ended, so that
# a change finishing as its block ends does not make an ended column live.
# A leaf lock: nothing else is taken while it is held.
LIVE_LOCK = threading.Lock()

# The extensions of the files a transaction holds (JSON and TSV).
_CONTENT_EXTENSIONS = (".json", ".tsv")

# The members that change a directory without replacing or removing what it
# holds: a held file in it is not lost.
_KEEPS_FILES = frozenset({"touch", "chmod", "lchmod"})


@contextlib.contextmanager
def marking_through(path: object) -> Iterator[None]:
    """Mark the file at `path` as being written through, for a block.

    Used around the read, change and write of one file outside every
    transaction, under the file's lock, once `active_for(path, write=True)`
    has passed. A transaction in this family and event loop reads the file
    under the same lock, so after the write. One that reads through another
    lock (the other family, another event loop, a worker thread of an async
    block) may have opened meanwhile, and neither may lose the other's
    write: if one has already claimed the file (see
    `_TransactionBase._claim`), the write raises here, before it reads or
    writes anything, since the commit would overwrite it; one that claims
    the file while it is marked raises instead.
    """
    location = _location(path)
    with _REGISTRY_LOCK:
        holder = next((tx for tx in _REGISTRY if location in tx._buffer.claimed), None)
        if holder is None:
            _THROUGH[location] = _THROUGH.get(location, 0) + 1
    if holder is not None:
        raise holder._elsewhere_error(path)
    try:
        yield
    finally:
        with _REGISTRY_LOCK:
            count = _THROUGH[location] - 1
            if count:
                _THROUGH[location] = count
            else:
                del _THROUGH[location]


@contextlib.contextmanager
def writing_through() -> Iterator[None]:
    """Mark the writes of a block as a write through, not raw writes.

    Used around the write of one file, outside every transaction, inside
    `marking_through(path)`.
    """
    token = _WRITING_THROUGH.set(True)
    try:
        yield
    finally:
        _WRITING_THROUGH.reset(token)


# Whether this context is in `write_file`, which tells of the file it
# writes once (see `writing_file`).
_WRITING_FILE: ContextVar[bool] = ContextVar("brainfilter_writing_file", default=False)


def writing_file() -> bool:
    """Whether this context is writing a file with `write_file`.

    The path members it calls (`mkdir`, `staged`, the stage's writes) are
    not told of to the listeners: `write_file` tells of the file, once.
    """
    return _WRITING_FILE.get()


def in_block(tx: _TransactionBase) -> bool:
    """Whether this context is inside `tx`'s block, and `tx` is open."""
    return tx._state == _OPEN and tx in _ACTIVE.get()


def refuse_raw_write(path: object, member: str, verb: str) -> None:
    """Refuse a raw write to `path` that a transaction would lose.

    `member` is the path member called (`write_text`, `rename`, ...) and
    `verb` what it does to `path`, both for the error. A raw write is
    refused, with `RuntimeError`, while a transaction is open (in any
    context) or committing when `path` is a JSON or TSV file below its root,
    held yet or not, or a directory that holds a file it holds (unless the
    member only touches the directory or changes its mode): the commit would
    overwrite the write, or write the file back. `mkdir` is refused only at
    a file the transaction holds, or below one. The commit's own writes,
    and a write through outside every block, are not refused.
    """
    with _REGISTRY_LOCK:
        if not _REGISTRY:
            return
        others = list(_REGISTRY)
    if _WRITING_THROUGH.get():
        return
    writing = _COMMITTING_HERE.get()
    location = _location(path)
    for tx in others:
        if tx is writing:
            continue
        held = tx._holds_at(location, path, member)
        if held is not None:
            raise tx._raw_write_error(path, member, verb, held)


def pending_names(directory: object) -> set[str]:
    """Names of the children of `directory` that an open transaction holds.

    A new file, or a new directory above one, is listed this way before it
    is written.
    """
    names: set[str] = set()
    for tx in _ACTIVE.get():
        if tx._state == _OPEN:
            names |= tx._buffer.names_in(directory)
    return names


def held_text(path: object) -> str | None:
    """Return the text of the file at `path` as a block open here holds it.

    `None` when no block open in this context holds it with content.
    """
    tx = active_for(path)
    if tx is None:
        return None
    entry = tx._buffer.get(path)
    if entry is None or entry.absent():
        return None
    return _content.dump(entry.kind, entry.content)


def pending_tree(top: object) -> dict[tuple[str, ...], dict[str, bool]]:
    """Return what the open transactions of this context hold below `top`.

    `{parts: {name: is_directory}}`: for each directory below `top` (by its
    parts relative to `top`, `()` for `top` itself), the names of the held
    files with content in it, and of the directories above them, with
    whether each is a directory. Empty outside every block, and for a
    transaction opened in another thread or task.
    """
    tree: dict[tuple[str, ...], dict[str, bool]] = {}
    open_here = [tx for tx in _ACTIVE.get() if tx._state == _OPEN]
    if not open_here:
        return tree
    kind, place = _location(top)
    for tx in open_here:
        for (entry_kind, location), entry in list(tx._buffer._entries.items()):
            if entry_kind != kind or place not in location.parents:
                continue
            if entry.absent():
                continue
            parts = location.relative_to(place).parts
            for depth in range(len(parts)):
                names = tree.setdefault(parts[:depth], {})
                is_dir = depth < len(parts) - 1
                names[parts[depth]] = names.get(parts[depth], False) or is_dir
    return tree


def pending_kinds(directory: object) -> dict[str, bool]:
    """Return the children of `directory` the transactions open here hold.

    `{name: is_directory}`, as `pending_tree` gives them for one directory.
    """
    return pending_tree(directory).get((), {})


# -- what brainfilter changed ------------------------------------------------------

# How many times a write through brainfilter has changed a store, in this
# process: a JSON or TSV file written (at once or by a commit), or a path
# member that changes the store called. What was remembered from a listing
# at one count is not used at another. Guarded by `_CHANGES_LOCK`.
_CHANGES_LOCK = threading.Lock()
_changes = 0


# The objects told of each change (a filtered path's `_Filtered`, whose
# cache it keeps in step), held weakly: by the location of the folder they
# watch (see `place`), or, until they know it, told of every change.
# Guarded by `_CHANGES_LOCK`.
_LISTENERS: dict[tuple, weakref.WeakSet] = {}
_UNPLACED: weakref.WeakSet = weakref.WeakSet()

# The members that may move, remove or replace a folder above the one a
# listener watches (a stage or a copy of a whole tree included), which
# every listener is told of.
_MOVES = frozenset(
    {
        None,
        "rmdir",
        "rename",
        "replace",
        "move",
        "move_into",
        "symlink_to",
        "staged",
        "upload_from",
        "copy",
        "copy_into",
        "download_to",
    }
)


def changed(
    path: object = None,
    member: str | None = None,
    target: object = None,
) -> None:
    """Count one change of a store made through brainfilter, and tell of it.

    `member` is the path member that made it (`write_text`, `mkdir`,
    `rename`, ..., `write_file` for a JSON or TSV file written), `path` the
    path it was called on, and `target` its destination, if any. `member`
    is `None` for a change not known to be done (a member that raised).
    The listeners (see `listen`) of a folder at or above `path` or `target`
    are told, with `listener.changed(path, member, target, places)`,
    `places` the `place` of both, in the thread that made the change;
    every listener is, for a change that may move or remove a folder (or
    that names no path).
    """
    global _changes
    with _CHANGES_LOCK:
        _changes += 1
        anyone = bool(_UNPLACED) or any(_LISTENERS.values())
    if not anyone:
        return
    places = (place(path), place(target))
    with _CHANGES_LOCK:
        if member in _MOVES or places == (None, None):
            listeners = {
                listener for watching in _LISTENERS.values() for listener in watching
            }
        else:
            listeners = {
                listener
                for at in places
                if at is not None
                for depth in range(len(at) + 1)
                for listener in _LISTENERS.get(at[:depth], ())
            }
        listeners.update(_UNPLACED)
    for listener in listeners:
        listener.changed(path, member, target, places)


def counted() -> None:
    """Count one change, telling no listener: it changed no listing."""
    global _changes
    with _CHANGES_LOCK:
        _changes += 1


def listen(listener: object, top: object = None) -> None:
    """Tell `listener` of the changes `changed` counts, while it lives.

    With `top`, of the changes at or below it (and of those that may move
    it); without, of every change. It is held weakly, and has a
    `changed(path, member, target, places)` method, which must not raise,
    block or await.
    """
    at = None if top is None else place(top)
    with _CHANGES_LOCK:
        for watching in _LISTENERS.values():
            watching.discard(listener)
        if at is None:
            _UNPLACED.add(listener)
            return
        _UNPLACED.discard(listener)
        watching = _LISTENERS.get(at)
        if watching is None:
            # A good moment to forget the folders no one watches.
            for gone in [k for k, w in _LISTENERS.items() if not w]:
                del _LISTENERS[gone]
            watching = _LISTENERS[at] = weakref.WeakSet()
        watching.add(listener)


def place(path: object) -> tuple | None:
    """Return where `path` is, as a tuple of names, or `None` for a string.

    The same for every name of one place, as `_location` tells, and the
    place of a folder is the start of the places below it: a local path
    is resolved (`("", *parts)`), a remote one collapsed lexically
    (`(scheme, *parts)`). Nothing is read but the local links.
    """
    try:
        if path.is_local():  # type: ignore[attr-defined]
            return ("", *PurePath(os.path.realpath(os.fspath(path))).parts)
        scheme, _, rest = str(path).rpartition("://")
    except (AttributeError, OSError, TypeError, ValueError):
        return None
    return (scheme, *PurePosixPath(posixpath.normpath("/" + rest)).parts)


# How many times a block has given a file content (an edit, or a file it
# reads in): what a block holds differs from one count to the next.
_edits = 0


def edited() -> None:
    """Count one edit a block holds (see `edits`)."""
    global _edits
    with _CHANGES_LOCK:
        _edits += 1


def edits() -> int:
    """Return how many edits `edited` has counted so far."""
    return _edits


def changes() -> int:
    """Return how many changes `changed` has counted so far."""
    return _changes


def entered(root: object) -> _TransactionBase:
    """Return the open transaction that `with root:` opened in this context."""
    for tx in reversed(_ACTIVE.get()):
        if tx._root is root and tx._state == _OPEN:
            return tx
    raise RuntimeError(f"no transaction was opened by `with` on {str(root)!r} here")


# -- locations (pure, apart from resolving local symbolic links) -------------------


def _lexical(path: Any) -> Any:  # noqa: ANN401
    """Return `path` with its `.` and `..` parts collapsed, lexically.

    A `..` above the anchor is dropped, as POSIX does at `/`. The path is
    returned as it is when it has neither.
    """
    names = []
    anchor = path
    while anchor.name and anchor.parent != anchor:
        names.append(anchor.name)
        anchor = anchor.parent
    if "." not in names and ".." not in names:
        return path
    kept: list[str] = []
    for name in reversed(names):
        if name == "..":
            if kept:
                kept.pop()
        elif name != ".":
            kept.append(name)
    for name in kept:
        anchor = anchor / name
    return anchor


def _location(path: Any) -> tuple[str, Any]:  # noqa: ANN401
    """Return where `path` is, the same for every name of one file.

    A local path is resolved (symbolic links and `..`, as the system does);
    a remote one is collapsed lexically. Paths of the sync and the async
    family at one place have the same location.
    """
    if path.is_local():
        return "local", PurePath(os.path.realpath(os.fspath(path)))
    return "remote", _lexical(path)


def _within(location: tuple[str, Any], top: tuple[str, Any]) -> bool:
    """Whether `location` is `top` or below it."""
    if location[0] != top[0]:
        return False
    return location[1] == top[1] or top[1] in location[1].parents


def _write_path(path: Any, location: tuple[str, Any]) -> Any:  # noqa: ANN401
    """Return the path to write the file at `location`, named as `path` is.

    Its `.` and `..` parts are collapsed, unless (locally) a symbolic link
    makes the collapsed path another file.
    """
    clean = _lexical(path)
    if clean is path or location[0] == "remote":
        return clean
    return clean if _location(clean) == location else path


# -- one write at a time per file ---------------------------------------------------


class _Slot:
    """A lock, and how many writes hold it or wait for it."""

    __slots__ = ("lock", "users")

    def __init__(self, lock: object) -> None:
        self.lock = lock
        self.users = 0


# `location -> slot` for the sync family, and `loop -> {location -> slot}`
# for the async one (an `asyncio.Lock` belongs to one event loop). A slot
# is dropped when its last user lets it go (a cancelled wait included), and
# a loop's table with its last slot, so neither holds a file or a loop that
# no write is using. Both are changed under `_LOCKS_LOCK`.
_LOCKS_LOCK = threading.Lock()
_LOCKS: dict[object, _Slot] = {}
_ALOCKS: dict[asyncio.AbstractEventLoop, dict[object, _Slot]] = {}


def _take(
    table: dict[object, _Slot], location: object, new: Callable[[], object]
) -> _Slot:
    slot = table.get(location)
    if slot is None:
        slot = table[location] = _Slot(new())
    slot.users += 1
    return slot


def _let_go(table: dict[object, _Slot], location: object, slot: _Slot) -> None:
    slot.users -= 1
    if not slot.users:
        del table[location]


@contextlib.contextmanager
def file_lock(path: object) -> Iterator[None]:
    """Hold the lock on the file at `path` (by location) for a block.

    One write through at a time per file, across the threads of the
    process: a read, change and replace of the file is not interleaved with
    another of the same file.
    """
    location = _location(path)
    with _LOCKS_LOCK:
        slot = _take(_LOCKS, location, threading.Lock)
    try:
        with slot.lock:  # type: ignore[attr-defined]
            yield
    finally:
        with _LOCKS_LOCK:
            _let_go(_LOCKS, location, slot)


@contextlib.asynccontextmanager
async def afile_lock(path: object) -> AsyncIterator[None]:
    """Hold the lock on the file at `path` for a block, in this event loop.

    The async counterpart of `file_lock`: one write through at a time per
    file, across the tasks of the running event loop.
    """
    location = _location(path)
    loop = asyncio.get_running_loop()
    with _LOCKS_LOCK:
        table = _ALOCKS.get(loop)
        if table is None:
            table = _ALOCKS[loop] = {}
        slot = _take(table, location, asyncio.Lock)
    try:
        async with slot.lock:  # type: ignore[attr-defined]
            yield
    finally:
        with _LOCKS_LOCK:
            _let_go(table, location, slot)
            if not table:
                _ALOCKS.pop(loop, None)


# -- the buffer (pure) ------------------------------------------------------------


class _Entry:
    """One file held by a transaction."""

    __slots__ = ("content", "kind", "live", "missing", "original", "path")

    def __init__(
        self,
        path: object,
        kind: str,
        content: object,
        original: str | None,
        missing: bool = False,
    ) -> None:
        self.path = path
        self.kind = kind
        self.content = content
        # The text the file would be written with if unchanged, or `None`
        # when it must be written (a file replaced, read or not).
        self.original = original
        # Whether the file did not exist when it was first used: it is
        # created only if its content is set or replaced.
        self.missing = missing
        # `column -> LiveColumn`: the live columns read from this table in
        # the block, kept in step with it by every change (see `_tree`).
        self.live: dict | None = None

    def replace(self, content: object) -> None:
        """Hold `content` as the whole new content of the file."""
        self.content = content
        if self.missing:
            # A new file that is written, even empty.
            self.original = None

    def text(self) -> str | None:
        """Return the text to write, or `None` if the file is unchanged."""
        text = _content.dump(self.kind, self.content)
        return None if text == self.original else text

    def absent(self) -> bool:
        """Whether the file does not exist, and would not be created."""
        if not self.missing:
            return False
        try:
            return self.text() is None
        except Exception:
            # Content that cannot be written is not the empty content.
            return False

    def snapshot(self) -> Callable[[], None]:
        """Return a function that puts this entry back as it is now.

        The content is put back in place, as the same object, and so is
        each value in it: a change only sets, removes or replaces the
        top-level values (the keys of a JSON object, the cells of a table's
        rows), so their own objects are kept as they are, and a value a
        caller holds from the content stays the content's own.
        """
        content, original, missing = self.content, self.original, self.missing
        restore_content = None
        if isinstance(content, _content.Table):
            restore_content = content._snapshot()
        elif isinstance(content, (dict, list)):
            saved = copy.copy(content)

            def restore_content() -> None:
                if isinstance(content, dict):
                    content.clear()
                    content.update(saved)
                else:
                    content[:] = saved
        # Any other JSON value (a string, a number) cannot be changed in
        # place: holding it again is enough.

        def restore() -> None:
            if restore_content is not None:
                restore_content()
            self.content = content
            self.original = original
            self.missing = missing

        return restore


class _Buffer:
    """The files a transaction holds, in the order it first used them."""

    def __init__(self) -> None:
        # `location -> entry`: two names for one file share an entry.
        self._entries: dict[object, _Entry] = {}
        # An index of the held files, so that a raw write is checked in
        # time proportional to its path's depth: `location -> how many
        # files that existed when held are at it or below it`, and the
        # files that did not exist (which count once they have content).
        self._below: dict[object, int] = {}
        # `location -> the held files that did not exist, at it or below it`.
        self._missing_below: dict[object, list[_Entry]] = {}
        # The locations the transaction has read, or begun to read: a write
        # through to one raises (see `marking_through`). Changed and read
        # under `_REGISTRY_LOCK`.
        self.claimed: set[object] = set()
        # Tasks run in a thread with `asyncio.to_thread` join the block, so
        # two threads may hold a file at once.
        self._lock = threading.Lock()

    def get(self, path: object) -> _Entry | None:
        return self._entries.get(_location(path))

    def source(self, path: object) -> Any:  # noqa: ANN401
        """Return the name the file at `path` is read and written by."""
        return _write_path(path, _location(path))

    def load(
        self,
        path: object,
        kind: str,
        text: str | None,
        descriptions: Mapping | None = None,
    ) -> _Entry:
        """Hold the file at `path`, read as `text` (`None`: no file yet).

        `descriptions` types the columns of a TSV file. If the file is
        already held (another task read it meanwhile), that entry is kept
        and returned.
        """
        location = _location(path)
        entry = self._entries.get(location)
        if entry is not None:
            return entry
        content = _content.parse(kind, text, descriptions)
        original = _content.dump(kind, content)
        with self._lock:
            entry = self._entries.get(location)
            if entry is None:
                entry = self._entries[location] = _Entry(
                    _write_path(path, location),
                    kind,
                    content,
                    original,
                    missing=text is None,
                )
                self._index(location, entry)
        edited()
        return entry

    def _index(self, location: tuple[str, Any], entry: _Entry) -> None:
        kind, place = location
        for at in (place, *place.parents):
            key = (kind, at)
            if entry.missing:
                self._missing_below.setdefault(key, []).append(entry)
            else:
                self._below[key] = self._below.get(key, 0) + 1

    def exists_below(self, location: tuple[str, Any]) -> bool:
        """Whether a held file that existed when held is at or below it."""
        return bool(self._below.get(location))

    def holds_below(self, location: tuple[str, Any]) -> bool:
        """Whether a file held at `location`, or below it, has content."""
        if self._below.get(location):
            return True
        return any(
            not entry.absent() for entry in list(self._missing_below.get(location, ()))
        )

    def file_at_or_above(self, location: tuple[str, Any], top: tuple[str, Any]) -> bool:
        """Whether a held file with content is at `location`, or above it.

        Only the places from `location` up to `top` are looked at.
        """
        kind, place = location
        for at in (place, *place.parents):
            entry = self._entries.get((kind, at))
            if entry is not None and not entry.absent():
                return True
            if at == top[1]:
                break
        return False

    def names_in(self, directory: object) -> set[str]:
        """Names, directly in `directory`, of held files or their parents."""
        kind, top = _location(directory)
        names = set()
        for (entry_kind, location), entry in list(self._entries.items()):
            if entry_kind != kind or entry.absent():
                continue
            child = location
            for parent in location.parents:
                if parent == top:
                    names.add(child.name)
                    break
                child = parent
        return names

    def plan(self) -> list[tuple[Any, bytes]]:
        """`(path, data)` of each changed file, in order: nothing is written.

        Every file is serialized here, so a content error raises before the
        first write; its message names the file, and the key that holds the
        value in a JSON file.
        """
        plan = []
        for entry in list(self._entries.values()):
            try:
                text = entry.text()
            except Exception as error:
                named = _content_error(entry, error)
                if named is None:
                    raise
                raise named from error
            if text is not None:
                plan.append((entry.path, text.encode("utf-8")))
        return plan

    def end_live(self) -> None:
        """End every live column read from a held table (the block ended)."""
        with LIVE_LOCK:
            for entry in list(self._entries.values()):
                for column in list((entry.live or {}).values()):
                    column._end()

    def clear(self) -> None:
        with self._lock:
            self._entries.clear()
            self._below.clear()
            self._missing_below.clear()


def _serializable(value: object) -> bool:
    try:
        _content.dump_json(value)
    except (TypeError, ValueError):
        return False
    return True


def _key_path(content: object) -> str:
    """Return where, in JSON `content`, the first value JSON cannot hold is.

    As `Extra.Coils[0]`: a key after a dot, an index (or a key that is not
    text) in brackets. Empty when it is `content` itself.
    """
    parts: list[str] = []
    seen: set[int] = set()
    value = content
    while isinstance(value, (dict, list, tuple)) and id(value) not in seen:
        seen.add(id(value))
        items = value.items() if isinstance(value, dict) else enumerate(value)
        for key, item in items:
            if isinstance(value, dict) and isinstance(key, str):
                part = f".{key}" if parts else key
            else:
                part = f"[{key!r}]"
            if isinstance(value, dict) and not (
                key is None or isinstance(key, (str, int, float, bool))
            ):
                parts.append(part)
                return "".join(parts)
            if not _serializable(item):
                parts.append(part)
                value = item
                break
        else:
            break
    return "".join(parts)


def _content_error(entry: _Entry, error: Exception) -> Exception | None:
    """Return `error` again, its message naming the file (and the key).

    `None` when an error of its type cannot be built from a message alone.
    """
    where = str(entry.path)
    if entry.kind == _content.JSON:
        keys = _key_path(entry.content)
        if keys:
            where = f"{where}: {keys}"
    try:
        return type(error)(f"{where}: {error}")
    except Exception:
        return None


# -- errors ---------------------------------------------------------------------


class TransactionError(OSError):
    """Writing the files of a transaction failed partway.

    The files are written one at a time, and the commit stops at the first
    failure. Files already written are not rolled back.

    Attributes
    ----------
    root
        The root of the transaction.
    written : list
        The files that were written, in order.
    failed
        The file whose write failed.
    not_written : list
        The files that were not written: `failed` and every file after it.
    error
        The error the write raised, also chained as `__cause__`: a
        `bagof.paths.CommitError` when the store refused the file.
    """

    def __init__(
        self,
        root: object,
        written: list,
        not_written: list,
        error: BaseException,
    ) -> None:
        self.root = root
        self.written = list(written)
        self.not_written = list(not_written)
        self.failed = self.not_written[0]
        self.error = error
        super().__init__(
            f"the transaction on {str(root)!r} failed writing "
            f"{str(self.failed)!r} ({error}); "
            + _report(self.written, self.not_written)
        )
        self.errno = getattr(error, "errno", None)


def _report(written: list, not_written: list) -> str:
    names = ", ".join(repr(str(p)) for p in written) or "none"
    rest = ", ".join(repr(str(p)) for p in not_written)
    return f"written: {names}; not written: {rest}"


def _add_note(error: BaseException, note: str) -> None:
    """Add a PEP 678 note to `error` (by hand before Python 3.11)."""
    if hasattr(error, "add_note"):
        error.add_note(note)
    else:  # pragma: no cover - Python 3.10
        error.__notes__ = [*getattr(error, "__notes__", ()), note]


# -- transactions ------------------------------------------------------------------

_NEW, _OPEN, _COMMITTING, _DONE = "new", "open", "committing", "done"


class _TransactionBase:
    """What the sync and async transactions share: everything but I/O."""

    def __init__(self, root: object) -> None:
        self._root = root
        # The family the files are written through, whatever path held them.
        self._family = getattr(type(root), "_root", type(root))
        self._buffer = _Buffer()
        self._state = _NEW
        self._written: list = []
        self._location = _location(root)
        # `location -> (changes, names)`: the directories below the root
        # that a sidecar search listed in the block, as the store had them
        # when `changes()` was `changes` (see `listed_names`).
        self._listings: dict[object, tuple[int, frozenset[str]]] = {}

    @property
    def root(self) -> object:
        """The path whose files this transaction covers (itself included)."""
        return self._root

    @property
    def written(self) -> list:
        """The files written when the transaction committed, in order."""
        return list(self._written)

    @property
    def changed(self) -> list:
        """The files that committing now would write, in order."""
        return [path for path, _ in self._buffer.plan()]

    def covers(self, path: object) -> bool:
        """Whether `path` is the root or below it, sync or async alike.

        `..` is collapsed, and a local path resolved, before comparing.
        """
        return _within(_location(path), self._location)

    def listed_names(self, directory: object) -> frozenset[str] | None:
        """Return the names a sidecar search listed in `directory`, if known.

        Only a directory this transaction covers is remembered, from the
        first listing in the block until brainfilter changes a store (see
        `changed`); `None` when it is not known. The files the block holds
        are not among them.
        """
        listed = self._listings.get(_location(directory))
        if listed is None or listed[0] != _changes:
            return None
        return listed[1]

    def remember_names(
        self, directory: object, count: int, names: Iterable[str]
    ) -> None:
        """Remember the names of `directory`, listed when `changes()` was `count`.

        A directory the transaction does not cover is not remembered, nor
        a listing made before the store last changed.
        """
        location = _location(directory)
        if count == _changes and _within(location, self._location):
            self._listings[location] = (count, frozenset(names))

    def _overlaps(self, other: _TransactionBase) -> bool:
        """Whether the two transactions cover a file in common (any family)."""
        return _within(self._location, other._location) or _within(
            other._location, self._location
        )

    def _open(self) -> None:
        if self._state != _NEW:
            raise RuntimeError("a transaction can be entered once; start a new one")
        # A transaction that has closed is still listed in the tasks that
        # were started inside it; it no longer counts.
        active = tuple(t for t in _ACTIVE.get() if t._state == _OPEN)
        for other in active:
            if self._overlaps(other):
                raise RuntimeError(
                    f"a transaction on {str(other._root)!r} is already open; "
                    "transactions on the same files cannot be nested, "
                    "whether sync or async"
                )
        with _REGISTRY_LOCK:
            for other in _REGISTRY:
                if self._overlaps(other):
                    raise RuntimeError(
                        f"a transaction on {str(other._root)!r} is already "
                        f"{_doing(other)} in another thread or task; "
                        "transactions on the same files cannot be open at "
                        "once: open this one after it ends"
                    )
            _REGISTRY.append(self)
        _ACTIVE.set((*active, self))
        self._state = _OPEN

    def _close(self) -> None:
        _ACTIVE.set(tuple(t for t in _ACTIVE.get() if t is not self))
        self._state = _COMMITTING

    def _plan(self) -> list:
        """Serialize the changed files, then end the live columns.

        A live column stored into a live JSON value is written as the list
        it holds, so the files are serialized first. Once the block has
        ended, a live column holds values that are no longer the file's, so
        it is not read or written.
        """
        try:
            plan = self._buffer.plan()
        finally:
            self._buffer.end_live()
        self._check_plan(plan)
        return plan

    def _check_plan(self, plan: list) -> None:
        """Refuse, before the first write, a file that cannot be written.

        Two files of the plan where one is below the other cannot both be
        written (anywhere: the check is on their names). On a local disk, a
        directory at a file's place, or a file at its parent's, would stop
        the commit partway too. Each error raises with nothing written.
        """
        planned = {_location(path): path for path, _ in plan}
        for (kind, place), path in planned.items():
            for parent in place.parents:
                above = planned.get((kind, parent))
                if above is not None:
                    raise NotADirectoryError(
                        errno.ENOTDIR,
                        f"cannot commit the transaction on "
                        f"{str(self._root)!r}, nothing was written: it gives "
                        f"content to the file {str(above)!r} and to a file "
                        "below it, which would need it to be a directory",
                        str(path),
                    )
        for path, _ in plan:
            if not path.is_local():
                continue
            name = os.fspath(path)
            if os.path.isdir(name):
                raise IsADirectoryError(
                    errno.EISDIR,
                    f"cannot commit the transaction on {str(self._root)!r}, "
                    "nothing was written: a directory is now where this "
                    "file goes",
                    name,
                )
            parent = os.path.dirname(name)
            while parent and not os.path.isdir(parent):
                if os.path.lexists(parent):
                    raise NotADirectoryError(
                        errno.ENOTDIR,
                        f"cannot commit the transaction on "
                        f"{str(self._root)!r}, nothing was written: a file "
                        f"is now where the directory {parent!r} goes",
                        name,
                    )
                above = os.path.dirname(parent)
                if above == parent:
                    break
                parent = above

    def _finish(self) -> None:
        """Drop the held files, and let other contexts write the files."""
        self._buffer.end_live()
        self._buffer.clear()
        self._listings.clear()
        self._state = _DONE
        with _REGISTRY_LOCK:
            _REGISTRY[:] = [t for t in _REGISTRY if t is not self]
            self._buffer.claimed.clear()

    def _claim(self, path: object) -> None:
        """Claim the file at `path`, before this transaction first reads it.

        Raises `RuntimeError` if the file is being written through outside
        every block (see `marking_through`): the block would hold it as it
        was before that write, and its commit would undo the write.
        """
        location = _location(path)
        with _REGISTRY_LOCK:
            busy = location in _THROUGH
            if not busy:
                self._buffer.claimed.add(location)
        if busy:
            raise RuntimeError(
                f"cannot read {str(path)!r} into the transaction on "
                f"{str(self._root)!r}: it is being written outside the block "
                "at this moment, from another thread or task, so the block "
                "could start from the file as it was before that write, and "
                "its commit would undo it; make that write inside the block "
                "(a task started there shares it), or let it finish before "
                "the block opens"
            )

    def _closed_error(self, path: object) -> RuntimeError:
        when = (
            "is being committed" if self._state == _COMMITTING else "has already closed"
        )
        return RuntimeError(
            f"cannot edit {str(path)!r}: the transaction on "
            f"{str(self._root)!r} {when}, so the edit would be lost; make "
            "every edit inside the transaction's block (await the tasks "
            "that make them before it ends)"
        )

    def _elsewhere_error(self, path: object) -> RuntimeError:
        if self._state == _COMMITTING:
            return self._closed_error(path)
        return RuntimeError(
            f"cannot edit {str(path)!r}: a transaction on "
            f"{str(self._root)!r} is open in another thread or task, and "
            "this write would go past it (it would be written now, whatever "
            "the transaction does, and its commit could overwrite it); make "
            "the edit inside the transaction's block (a task started there "
            "shares it, a thread does not), or after it ends"
        )

    def _holds_at(
        self,
        location: tuple[str, Any],
        path: Any,  # noqa: ANN401
        member: str,
    ) -> str | None:
        """Say what this transaction covers at `location`, or `None`.

        `"file"`: a JSON or TSV file below the root (held yet or not);
        `"directory"`: a directory that holds a file the transaction holds
        (not said to `touch`, `chmod` or `lchmod` when the path is known
        to be a directory, which they change alone: one of those files
        existed, or the path is a directory on a local disk);
        `"pending"`, said to `mkdir` alone: a file the transaction holds is
        there, or above it, so the commit would find a directory there.
        Each check takes time in proportion to the depth of `path`.
        """
        if member == "mkdir":
            if _within(location, self._location) and (
                self._buffer.file_at_or_above(location, self._location)
            ):
                return "pending"
            return None
        if parse_name(path.name).extension in _CONTENT_EXTENSIONS and (
            _within(location, self._location)
        ):
            return "file"
        if member in _KEEPS_FILES and (
            self._buffer.exists_below(location)
            or (location[0] == "local" and os.path.isdir(location[1]))
        ):
            # A directory (a file below it existed, or it is one on a local
            # disk): changed alone.
            return None
        if self._buffer.holds_below(location):
            return "directory"
        return None

    def _raw_write_error(
        self, path: object, member: str, verb: str, held: str
    ) -> RuntimeError:
        where = (
            "open"
            if self._state == _OPEN and any(tx is self for tx in _ACTIVE.get())
            else f"{_doing(self)} in another thread or task"
        )
        if held == "file":
            why = (
                f"a transaction on {str(self._root)!r} is {where}, and it "
                "covers this file, so its commit could overwrite this write"
            )
            how = (
                "inside the block, change a JSON or TSV file through "
                "brainfilter (`path[key] = value`, `path.write(...)`), or "
                "make this write after the block ends"
            )
        elif held == "pending":
            why = (
                f"a transaction on {str(self._root)!r} is {where}, and it "
                "holds a file at this path (or above it), which its commit "
                "will write"
            )
            how = (
                "make this directory after the block ends, or do not give "
                "that file content in the block"
            )
        else:
            why = (
                f"a transaction on {str(self._root)!r} is {where}, and it "
                "holds files in this directory (read or edited), so its "
                "commit could write them back"
            )
            how = "make this change after the block ends"
        return RuntimeError(
            f"cannot {verb} {str(path)!r} with {member}(): {why}; {how}"
        )

    def _target(self, path: object) -> Any:  # noqa: ANN401
        """Return the path to write `path` through: of this family, writable.

        A file may have been held through a path of the other family, or a
        read-only one; the transaction was opened on a writable path. It is
        written without a filter: a virtual path's file was checked when it
        was given content.
        """
        return in_family(path, self._family)._bare().with_mode("w")

    def _failed(self, plan: list, index: int, error: Exception) -> TransactionError:
        return TransactionError(
            self._root,
            [path for path, _ in plan[:index]],
            [path for path, _ in plan[index:]],
            error,
        )

    def _interrupted(self, plan: list, index: int, error: BaseException) -> None:
        """Note on `error` which files were written before it interrupted."""
        current = str(plan[index][0])
        _add_note(
            error,
            (
                f"the transaction on {str(self._root)!r} was interrupted "
                f"writing {current!r}; "
                + _report(
                    [path for path, _ in plan[:index]],
                    [path for path, _ in plan[index:]],
                )
                + f" ({current!r} is either the old file or the new one)"
            ),
        )

    def __repr__(self) -> str:
        return f"{type(self).__name__}({str(self._root)!r})"


def _doing(tx: _TransactionBase) -> str:
    return "being committed" if tx._state == _COMMITTING else "open"


def _unfiltered(path: Any) -> Any:  # noqa: ANN401
    """Return a path without its filter: a write through was checked already."""
    bare = getattr(path, "_bare", None)
    return path if bare is None else bare()


def write_file(path: BidsPath, data: bytes) -> None:
    """Replace the file at `path` with `data`, in one step."""
    path = _unfiltered(path)
    # The members it calls are not told of one by one: the file is, once.
    token = _WRITING_FILE.set(True)
    try:
        parent = path.parent
        if not parent.exists():
            parent.mkdir(parents=True, exist_ok=True)
        with path.staged() as staged:
            staged.write_bytes(data)
    except BaseException:
        _WRITING_FILE.reset(token)
        changed(path)
        raise
    _WRITING_FILE.reset(token)
    changed(path, "write_file")


async def awrite_file(path: AsyncBidsPath, data: bytes) -> None:
    """Replace the file at `path` with `data`, in one step (a coroutine)."""
    path = _unfiltered(path)
    # The members it calls are not told of one by one: the file is, once.
    token = _WRITING_FILE.set(True)
    try:
        parent = path.parent
        if not await parent.exists():
            await parent.mkdir(parents=True, exist_ok=True)
        async with path.staged() as staged:
            await staged.write_bytes(data)
    except BaseException:
        _WRITING_FILE.reset(token)
        changed(path)
        raise
    _WRITING_FILE.reset(token)
    changed(path, "write_file")


class Transaction(_TransactionBase):
    """The writes to the JSON and TSV files below a path, kept until it ends.

    Returned by `path.transaction()`, and opened by `with path:`; use it as
    a context manager. Every write to a file below its root is kept until
    the block ends, and every read of the tree sees it. On a clean exit,
    each changed file is written once, in one step; on an exception,
    nothing is written. If a write fails, the commit stops there and raises
    [`TransactionError`][brainfilter.TransactionError].

    ```python
    with ds.transaction() as tx:
        ds["T1w.json"]["RepetitionTime"] = 2.3
        ds["T1w.json"]["Extra"]["Coil"] = "neck"   # a nested edit, kept too
    tx.written       # the files the commit wrote, in order
    ```

    Inside the block, a raw write (`write_text`, `unlink`, ...) to a JSON or
    TSV file it covers raises `RuntimeError`, since the commit would
    overwrite it; see the module documentation.
    """

    def __enter__(self) -> Transaction:
        self._open()
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self._close()
        try:
            if exc_type is None:
                self._commit()
        finally:
            self._finish()

    def _commit(self) -> None:
        plan = self._plan()
        token = _COMMITTING_HERE.set(self)
        try:
            for index, (path, data) in enumerate(plan):
                try:
                    write_file(self._target(path), data)
                except Exception as error:
                    raise self._failed(plan, index, error) from error
                except BaseException as error:
                    self._interrupted(plan, index, error)
                    raise
                self._written.append(path)
        finally:
            _COMMITTING_HERE.reset(token)


class AsyncTransaction(_TransactionBase):
    """The async counterpart of `Transaction`, used with `async with`.

    Returned by `AsyncBidsPath.transaction()`, and opened by
    `async with path:`. Reads inside it are awaited as usual and see the
    kept writes; the files are written one at a time, as in `Transaction`.

    ```python
    async with dataset:
        sidecar = dataset / "T1w.json"
        await sidecar.set("RepetitionTime", 2.3)
        await sidecar.delete("Obsolete")
        await (dataset / "participants.tsv").set("age", [30, 41])
    ```
    """

    async def __aenter__(self) -> AsyncTransaction:
        self._open()
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self._close()
        try:
            if exc_type is None:
                await self._commit()
        finally:
            self._finish()

    async def _commit(self) -> None:
        plan = self._plan()
        token = _COMMITTING_HERE.set(self)
        try:
            for index, (path, data) in enumerate(plan):
                try:
                    await awrite_file(self._target(path), data)
                except Exception as error:
                    raise self._failed(plan, index, error) from error
                except BaseException as error:
                    # Cancelled, or interrupted: propagate as itself.
                    self._interrupted(plan, index, error)
                    raise
                self._written.append(path)
        finally:
            _COMMITTING_HERE.reset(token)
