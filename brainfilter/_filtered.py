"""Filtered paths: a path that carries a filter, as it carries its mode.

`ds.with_filter(f)` (or `BidsPath(url, filter=f)`) gives a path that
carries a `BidsFilter`: every path derived from it (`/`, `parent`,
`with_mode`, the children a listing yields, `sidecars`, ...) carries it
too, and its listings are filtered. The filter is held by a `_Filtered`
object on the path's `_filt` slot, shared by all the paths derived from it,
as bagof-paths copies every slot onto a derived path. It is left out of
equality and hashing, and shown in the repr.
"""

from __future__ import annotations

import asyncio
import copy
import os
import posixpath
import threading
import weakref
from collections.abc import AsyncIterator, Callable, Iterator, Mapping
from pathlib import PurePath, PurePosixPath
from typing import TYPE_CHECKING, Any

from bagof.paths import AsyncPath as _AsyncPath
from bagof.paths import Path as _Path

from brainfilter._names import OPTIONAL_FOLDERS

if TYPE_CHECKING:
    from typing_extensions import Self

    from brainfilter.filter import (
        BidsFilter,
        _Cache,
        _GlobPattern,
        _Settings,
        _Walk,
    )

__all__ = ["AsyncFilteredMixin", "FilterStateMixin", "FilteredMixin"]


class _Unset:
    """No value given (`with_filter()` without a filter)."""

    __slots__ = ()

    def __repr__(self) -> str:
        return "<unset>"


_UNSET: Any = _Unset()


class _Filtered:
    """The filter a path carries, shared by the paths derived from it.

    `filter` is the `BidsFilter` in effect, its options given (see
    `BidsFilter._with_options`), and `settings` its options; `virtual`
    whether paths it does not list do not exist. `anchor` is the bare path
    `with_filter` was called on, and `root` the dataset root names are
    judged from (`None` until it is found). The rest is what listings
    learn: `facts` (`.bidsignore` and the subjects `participants.tsv`
    keeps), the `cache` of a selection, and the locks that guard them.

    A pickled or deep-copied one is rebuilt from its filter, `virtual` and
    anchor, so it starts with nothing learnt.
    """

    def __init__(
        self,
        f: BidsFilter,
        virtual: bool,
        anchor: Any,  # noqa: ANN401
        root: Any = None,  # noqa: ANN401
    ) -> None:
        self.filter = f
        self.settings = f._settings()
        self.virtual = bool(virtual)
        self.anchor = anchor
        self.root = root
        self.facts: Any = None
        self.cache: _Cache | None = None
        # The facts are to be read again (a change was noted meanwhile).
        self.refresh = False
        # Where the root is, to tell the changes below it (`changed`).
        self.place: tuple | None = None
        # What `would_list` found, for the view it asked: `(view, {rel: bool})`.
        self.memo: tuple[Any, dict[str, bool]] = (None, {})
        # The files written (a path) or removed (`None`) since the cache
        # was made, by path below the root (see `view`).
        self.journal: dict[str, Any] = {}
        # The last selection with the files of a block (see `_overlaid`).
        self.overlays: dict[tuple, Any] = {}
        # Whether the paths are of the async family.
        self._async = _is_async(anchor)
        # How many changes were noted (see `transaction.changed`).
        self.version = 0
        # `lock` guards the fields; a build of the cache holds `build_lock`
        # (sync), or the `asyncio.Lock` of its event loop (async).
        self.lock = threading.Lock()
        self.build_lock = threading.Lock()
        self.alocks: weakref.WeakKeyDictionary = weakref.WeakKeyDictionary()

    def __reduce__(self) -> tuple:
        return _Filtered, (self.filter, self.virtual, self.anchor)

    def __repr__(self) -> str:
        return (
            f"_Filtered({self.filter!r}, virtual={self.virtual}, "
            f"anchor={str(self.anchor)!r})"
        )

    def for_family(self, cls: type) -> _Filtered:
        """Return the same filter for a path of another family (`cls`).

        The same filter and `virtual`, the anchor (and the root, if found)
        as paths of `cls`, and nothing learnt.
        """
        from brainfilter._family import in_family

        root = None if self.root is None else in_family(self.root, cls)
        return _Filtered(self.filter, self.virtual, in_family(self.anchor, cls), root)

    # -- where a path is -------------------------------------------------------
    @property
    def cached(self) -> bool:
        """Whether listings come from one selection, cached, or stream.

        A selection is made once (see `filter._selected`) with
        `associated`, in virtual mode, and for sidecar filters; otherwise
        each listing streams (see `filter._stream`).
        """
        return bool(
            self.settings.associated or self.virtual or self.filter._reads_sidecars
        )

    def parts(self, path: object) -> tuple[str, ...] | None:
        """Return the parts of `path` below the dataset root, or `None`."""
        return _below(path, self.root)

    def locator(self, top: object) -> Callable[[tuple[str, ...]], tuple[str, Any]]:
        """Return where each path below `top` is, by its parts below `top`.

        `("in", parts)`: in the dataset root's tree, at `parts` below the
        root. `("above", name)`: a folder above the root, on the way to it,
        `name` the next folder of that way. `("out", None)`: anywhere else.
        """
        base = self.parts(top)
        if base is not None:
            return lambda rel: ("in", (*base, *rel))
        up = _below(self.root, top)

        def locate(rel: tuple[str, ...]) -> tuple[str, Any]:
            if up is not None:
                if len(rel) < len(up) and rel == up[: len(rel)]:
                    return "above", up[len(rel)]
                if rel[: len(up)] == up:
                    return "in", rel[len(up) :]
            return "out", None

        return locate

    def visible(self, parts: tuple[str, ...], state: _Walk) -> bool:
        """Whether a listing shows the folder at `parts` below the root.

        Each folder down to it must be one a walk lists (`_descend`: the
        cheap rule of `could_match`, hidden and optional folders, and
        `.bidsignore`).
        """
        from brainfilter.filter import _descend

        return all(
            _descend(self.filter, self.settings, parts[:i], parts[i], state)
            for i in range(len(parts))
        )

    # -- the dataset root, and what it says ----------------------------------
    def prepare(self) -> dict:
        """Find the dataset root and read its facts, once (sync).

        Run before the first listing. The anchor is listed (one request);
        the root is the anchor if it holds a `dataset_description.json` or
        is a `derivatives/<pipeline>/` folder, else the nearest ancestor
        that is one (asked one at a time), else the anchor. `.bidsignore`
        and `participants.tsv` are read from it, as the listing tells.
        Return the anchor's listing, by its parts below the root, for the
        listing that asked (empty once prepared), with the version it was
        made at (a selection made later uses it only if no change was noted
        since: see `view`). The facts are read again when brainfilter
        writes one of those files.
        """
        if self.facts is not None and not self.refresh:
            return {}
        with self.build_lock:
            return self._prepare()

    def _prepare(self) -> dict:
        """Run `prepare`, holding the build lock."""
        if self.facts is not None and not self.refresh:
            return {}
        from brainfilter._associated import _is_pipeline
        from brainfilter._tree import TreeMixin
        from brainfilter.filter import _list, _read_facts, _read_root
        from brainfilter.transaction import listen

        listen(self)  # a write made meanwhile is noted
        version = self.version
        try:
            listing = _list(self.anchor)
        except OSError:
            listing = None
        root = self.root
        if root is None:
            root = self._root_from(listing)
        if root is None:
            root = self.anchor
            for parent in _probes(self.anchor):
                if _is_pipeline(parent) or TreeMixin._has_description(parent):
                    root = parent
                    break
        facts, settings = self._facts_at(root)
        try:
            if listing is not None and _below(self.anchor, root) == ():
                _read_root(self.filter, settings, root, listing, facts)
            else:
                _read_facts(self.filter, settings, root, facts)
        except FileNotFoundError:
            if not self.filter._reads_participants:
                raise
            facts.unread = True  # unless a block holds one (see `state`)
        return self._learnt(root, settings, facts, listing, version)

    async def aprepare(self) -> dict:
        """Find the dataset root and read its facts, once (see `prepare`)."""
        if self.facts is not None and not self.refresh:
            return {}
        async with self.alock():
            return await self._aprepare()

    async def _aprepare(self) -> dict:
        """Run `aprepare`, holding the build lock of this event loop."""
        if self.facts is not None and not self.refresh:
            return {}
        from brainfilter._associated import _is_pipeline
        from brainfilter._tree import AsyncTreeMixin
        from brainfilter.filter import _alist, _aread_facts, _aread_root
        from brainfilter.transaction import listen

        listen(self)  # a write made meanwhile is noted
        version = self.version
        try:
            listing = await _alist(self.anchor)
        except OSError:
            listing = None
        root = self.root
        if root is None:
            root = self._root_from(listing)
        if root is None:
            root = self.anchor
            for parent in _probes(self.anchor):
                if _is_pipeline(parent) or (
                    await AsyncTreeMixin._has_description(parent)
                ):
                    root = parent
                    break
        facts, settings = self._facts_at(root)
        try:
            if listing is not None and _below(self.anchor, root) == ():
                await _aread_root(self.filter, settings, root, listing, facts)
            else:
                await _aread_facts(self.filter, settings, root, facts)
        except FileNotFoundError:
            if not self.filter._reads_participants:
                raise
            facts.unread = True  # unless a block holds one (see `state`)
        return self._learnt(root, settings, facts, listing, version)

    def _root_from(self, listing: list | None) -> Any:  # noqa: ANN401
        """Return the anchor if it is a dataset root, by its listing; else `None`."""
        from brainfilter._associated import DATASET_DESCRIPTION, _is_pipeline
        from brainfilter.transaction import pending_names

        names = pending_names(self.anchor)
        if listing is not None:
            names |= {child.name for child, _, _ in listing}
        if DATASET_DESCRIPTION in names or _is_pipeline(self.anchor):
            return self.anchor
        return None

    def _facts_at(self, root: object) -> tuple[_Walk, _Settings]:
        """Return empty facts, and the settings of listings from `root`.

        An anchor in an optional top-level folder of the root (`code/`,
        `derivatives/`, ...) asks for that folder.
        """
        from brainfilter.filter import _Walk

        facts = _Walk()
        facts.started = True
        settings = self.filter._settings()
        at = _below(self.anchor, root)
        if at and at[0] in OPTIONAL_FOLDERS:
            settings = settings._replace(folders=settings.folders | {at[0]})
        return facts, settings

    def _learnt(
        self,
        root: object,
        settings: _Settings,
        facts: _Walk,
        listing: list | None,
        version: int,
    ) -> dict:
        """Keep what `prepare` found; return the anchor's listing, by parts.

        The writes brainfilter makes are noted from the start of
        `prepare` (see `changed`): facts read while one was made are read
        again next time.
        """
        from brainfilter.transaction import listen, place

        with self.lock:
            self.root, self.settings, self.facts = root, settings, facts
            self.place = place(root)
            self.refresh = self.version != version
        listen(self, root)
        at = _below(self.anchor, root)
        known = _Known()
        known.version = version
        if listing is not None and at is not None:
            known[at] = listing
        return known

    def alock(self) -> asyncio.Lock:
        """Return the lock of this event loop for the builds (async)."""
        loop = asyncio.get_running_loop()
        with self.lock:
            lock = self.alocks.get(loop)
            if lock is None:
                lock = self.alocks[loop] = asyncio.Lock()
        return lock

    def state(self) -> _Walk:
        """Return what a listing knows: the facts, and the files of a block.

        A fresh `_Walk` holding the root's `.bidsignore` and the subjects
        `participants.tsv` keeps, and what the blocks open here hold below
        the root (see `transaction.pending_tree`). A `participants.tsv`
        such a block holds is read as it holds it.
        """
        state = self._state()
        if self._reads_held(state):
            state.subjects = self.filter._subject_sets(
                self.filter._participants(self.root, True)
            )
        return state

    async def astate(self) -> _Walk:
        """Return what a listing knows (see `state`), as a coroutine."""
        from brainfilter.filter import _PARTICIPANTS

        state = self._state()
        if self._reads_held(state):
            rows = await (self.root / _PARTICIPANTS).as_list()
            state.subjects = self.filter._subject_sets(rows)
        return state

    def _reads_held(self, state: _Walk) -> bool:
        """Whether `participants.tsv` is to be read as a block holds it.

        Raise `FileNotFoundError` if the participants filters have none to
        read, in the store or in a block.
        """
        from brainfilter.filter import _PARTICIPANTS, _no_participants

        if not self.filter._reads_participants:
            return False
        if _held(state, _PARTICIPANTS):
            return True
        if self.facts.unread:
            raise _no_participants(self.root)
        return False

    def _state(self) -> _Walk:
        from brainfilter.transaction import pending_tree

        state = self.facts_state()
        state.pending = pending_tree(self.root)
        return state

    def facts_state(self) -> _Walk:
        """Return a fresh `_Walk` holding the facts, for the store alone."""
        from brainfilter.filter import _Walk

        state = _Walk()
        state.started = True
        state.ignore = self.facts.ignore
        state.subjects = self.facts.subjects
        return state

    # -- the cache of a selection --------------------------------------------
    def view(
        self,
        state: _Walk,
        known: dict | None = None,
        overlay: bool = True,
    ) -> _Cache:
        """Return the selection a cached listing shows (sync).

        The cache, made once (see `filter._selected`), made again from its
        listing and the files written since (see `_journaled`), and listed
        again when the store changed in a way only a walk tells (see
        `changed`). An installed cache is never changed: a listing that
        reads one sees it as it was. The files of the blocks open here
        (`state.pending`) are added on top, in a copy (see `_overlaid`).
        """
        from brainfilter.filter import _selected, _settle

        cache = self._fresh()
        if cache is None:
            with self.build_lock:
                cache = self._fresh()
                if cache is None:
                    fresh = self._prepare()
                    version, cache, journal = self._snapshot()
                    listings = _current(version, known, fresh)
                    if cache is None or cache.stale:
                        cache = _selected(self, listings)
                    else:
                        cache = _settle(
                            self,
                            self._journaled(cache, journal),
                            changed=journal,
                        )
                    self._install(cache, version)
        return self._overlaid(cache, state) if overlay else cache

    async def aview(
        self,
        state: _Walk,
        known: dict | None = None,
        overlay: bool = True,
    ) -> _Cache:
        """Return the selection a cached listing shows (see `view`)."""
        from brainfilter.filter import _aselected, _asettle

        cache = self._fresh()
        if cache is None:
            async with self.alock():
                cache = self._fresh()
                if cache is None:
                    fresh = await self._aprepare()
                    version, cache, journal = self._snapshot()
                    listings = _current(version, known, fresh)
                    if cache is None or cache.stale:
                        cache = await _aselected(self, listings)
                    else:
                        cache = await _asettle(
                            self,
                            self._journaled(cache, journal),
                            changed=journal,
                        )
                    self._install(cache, version)
        return await self._aoverlaid(cache, state) if overlay else cache

    def _snapshot(self) -> tuple[int, _Cache | None, dict]:
        """Return the version, the cache and the files written since it."""
        with self.lock:
            return self.version, self.cache, dict(self.journal)

    def _journaled(self, cache: _Cache, journal: dict) -> _Cache:
        """Return a copy of `cache` with the files written or removed since.

        A file written in a folder a listing would not show (ruled out by
        the filter, hidden, ...) is left out, as a walk would leave it; the
        folders above one it shows are shown.
        """
        again = cache.copy()
        state = self.facts_state()
        for rel, path in journal.items():
            parts = tuple(rel.split("/"))
            again.contents.pop(rel, None)
            if path is None or not self.visible(parts[:-1], state):
                again.found.pop(rel, None)
                continue
            again.found[rel] = path
            for depth in range(1, len(parts)):
                again.dirs.setdefault(parts[:depth], None)
        return again

    def _overlaid(self, cache: _Cache, state: _Walk) -> _Cache:
        """Return `cache` with the files of the blocks open here (sync)."""
        from brainfilter.filter import _overlay

        key = self._overlay_key(cache, state)
        if key is None:
            return cache
        memo = self.overlays.get(key)
        if memo is None:
            memo = self.overlays[key] = _overlay(self, cache, state)
        return memo

    async def _aoverlaid(self, cache: _Cache, state: _Walk) -> _Cache:
        """Return `cache` with the files of the blocks open here (async)."""
        from brainfilter.filter import _aoverlay

        key = self._overlay_key(cache, state)
        if key is None:
            return cache
        memo = self.overlays.get(key)
        if memo is None:
            memo = self.overlays[key] = await _aoverlay(self, cache, state)
        return memo

    def _overlay_key(self, cache: _Cache, state: _Walk) -> tuple | None:
        """Return what an overlay of the blocks open here depends on.

        `None` when there is none to make. Otherwise the cache, the changes
        noted, the edits of the blocks (see `transaction.edits`), and the
        files they hold: an overlay is made again when one of these is not
        what it was (the last one is kept).
        """
        from brainfilter.transaction import changes, edits

        if not state.pending and state.subjects is self.facts.subjects:
            return None
        held = frozenset(
            (parts, name, is_dir)
            for parts, names in state.pending.items()
            for name, is_dir in names.items()
        )
        key = (id(cache), self.version, changes(), edits(), held)
        if key not in self.overlays:
            self.overlays.clear()
        return key

    def _fresh(self) -> _Cache | None:
        """Return the cache if it holds the selection as it is, else `None`."""
        with self.lock:
            cache = self.cache
            if cache is None or cache.stale or self.journal or self.refresh:
                return None
            return cache

    def _install(self, cache: _Cache, version: int) -> None:
        """Keep a cache made since `version`, if no change was noted meanwhile.

        It then holds every file written until then: the journal is
        emptied.
        """
        with self.lock:
            if self.version == version:
                self.cache = cache
                self.journal.clear()

    # -- what brainfilter changes ---------------------------------------------
    def changed(
        self,
        path: object = None,
        member: str | None = None,
        target: object = None,
        places: tuple = (None, None),
    ) -> None:
        """Note a change brainfilter made to a store (see `transaction.changed`).

        `member` is the path member that made it, `path` the path it was
        called on, and `target` its destination (`None` when it has none),
        and `places` where both are (see `transaction.place`). `member` is
        `None` for a change not known to be done. A file written or removed
        below the root updates the cache's listing, and its selection is
        made again from it, in memory, next time. A change to `.bidsignore`
        or `participants.tsv` at the root has the facts read again, and any
        other change below the root (a folder made, moved or removed, a
        copy, a link) has the next listing walk the dataset again. Nothing
        is read here, and only the fields are changed, under `lock`, so it
        may be called from any thread.
        """
        top = self.place
        if top is None:
            with self.lock:
                self.version += 1  # being prepared: read it again
            return
        at, into = (
            None if where is None or where[: len(top)] != top else where[len(top) :]
            for where in places
        )
        source = at
        if member in _TARGET_ONLY:
            at = None  # the path is read, not changed
        if at is None and into is None:
            if path is None and target is None:
                self._stale(True)
                return
            for where, changes in (
                (places[0], member not in _TARGET_ONLY),
                (places[1], True),
            ):
                if changes and where is not None and top[: len(where)] == where:
                    # a folder at or above the root, moved, removed, replaced
                    self._stale(True)
                    return
            return
        if member in _NO_CHANGE:
            return
        if member in _FILE_MEMBERS and at and into is None:
            self._file(at, member != "unlink")
            return
        if member in _REPLACES and at and into is None and self._is_file(at):
            self._file(at, True)
            return
        if member in _MOVES_FILE and source and self._is_file(source):
            # a file moved (or copied) to another file
            if member not in _TARGET_ONLY:
                self._file(source, False)
            if into:
                self._file(into, True)
            return
        self._stale(False)

    def _is_file(self, parts: tuple[str, ...]) -> bool:
        """Whether the cache knows `parts` as a file, as written since."""
        rel = "/".join(parts)
        with self.lock:
            if rel in self.journal:
                return self.journal[rel] is not None
            return self.cache is not None and rel in self.cache.found

    # -- virtual paths -------------------------------------------------------
    def listed(self, path: object) -> str | bool | None:
        """Return what a virtual listing shows `path` as: `"file"`, `"dir"`, `False`.

        A path in the root's tree is there when its listing shows it (see
        `view`, with the files a block open here holds); a folder on the
        way to the root, and the root itself, when the store has it
        (`None`: ask the store); any other path is not.
        """
        known = self.prepare()
        where, at = self.locator(path)(())
        if where == "out":
            return False
        if where == "above" or not at:
            return None
        state = self.state()
        cache = self.view(state, known, overlay=False)
        shown = self._shows_now(cache, state, at)
        if shown is None:
            shown = _shows(self._overlaid(cache, state), at)
        return shown

    async def alisted(self, path: object) -> str | bool | None:
        """Return what a virtual listing shows `path` as (see `listed`)."""
        known = await self.aprepare()
        where, at = self.locator(path)(())
        if where == "out":
            return False
        if where == "above" or not at:
            return None
        state = await self.astate()
        cache = await self.aview(state, known, overlay=False)
        shown = self._shows_now(cache, state, at)
        if shown is None:
            shown = _shows(await self._aoverlaid(cache, state), at)
        return shown

    def _shows_now(
        self,
        cache: _Cache,
        state: _Walk,
        at: tuple[str, ...],
    ) -> str | bool | None:
        """Return `listed` from the cache and the name, or `None` if a selection tells.

        Without a block open here, the cache tells. With one, a folder it
        shows (or a block holds) is shown by the cheap rule, and a file
        there (on the store or in a block) whose name the filter keeps is
        shown, without making the selection again.
        """
        from brainfilter.filter import _verdict

        if not state.pending and state.subjects is self.facts.subjects:
            return _shows(cache, at)
        held = state.pending.get(at[:-1], {}).get(at[-1])
        if held or at in cache.dirs:
            return "dir" if self.visible(at, state) else False
        rel = "/".join(at)
        if (
            (held is False or rel in cache.found)
            and self.visible(at[:-1], state)
            and _verdict(self.filter, self.settings, rel, state) is True
        ):
            return "file"
        return None

    def folder(self, path: object) -> bool:
        """Whether a virtual listing shows `path` as a folder."""
        known = self.prepare()
        where, at = self.locator(path)(())
        if where != "in" or not at:
            return where != "out"
        return at in self.view(self.state(), known).dirs

    async def afolder(self, path: object) -> bool:
        """Whether a virtual listing shows `path` as a folder (see `folder`)."""
        known = await self.aprepare()
        where, at = self.locator(path)(())
        if where != "in" or not at:
            return where != "out"
        return at in (await self.aview(await self.astate(), known)).dirs

    def child_names(self, directory: object) -> set[str]:
        """Return the names a virtual listing shows in `directory`."""
        from brainfilter.filter import _children

        known = self.prepare()
        bare = _bare_of(directory)
        where, at = self.locator(bare)(())
        state = self.state()
        if where == "in" and not self.visible(at, state):
            return set()
        try:
            children = _children(
                self, bare, where, at, state, known, self.view(state, known)
            )
        except OSError:
            return set()
        return {child.name for child, _, _ in children}

    async def achild_names(self, directory: object) -> set[str]:
        """Return the names a virtual listing shows in `directory` (async)."""
        from brainfilter.filter import _achildren

        known = await self.aprepare()
        bare = _bare_of(directory)
        where, at = self.locator(bare)(())
        state = await self.astate()
        if where == "in" and not self.visible(at, state):
            return set()
        view = await self.aview(state, known)
        try:
            children = await _achildren(self, bare, where, at, state, known, view)
        except OSError:
            return set()
        return {child.name for child, _, _ in children}

    def would_list(self, path: object, is_dir: bool | None = None) -> bool:
        """Whether a virtual listing would show `path`, were it written.

        `is_dir` says whether `path` is a folder (`None`: as the listing
        knows it). A folder by the cheap rule of `could_match` (see
        `visible`). A file in a folder a listing shows, when the listing
        shows it or the filter keeps its name; else, when association or a
        sidecar decides, if the selection made again with it keeps it (a
        new JSON file with no content), which is remembered for the view it
        was asked of. The name decides first, without the selection, when
        it can. The folders above the root, and the root, are there. On the
        async family (the sync `staged()`), nothing is read: see
        `_would_list_now`.
        """
        if self._async:
            return self._would_list_now(path, is_dir)
        from brainfilter.filter import _would_keep

        known = self.prepare()
        where, at = self.locator(path)(())
        if where != "in" or not at:
            return where != "out"
        state = self.state()
        answer = self._by_name(state, at, is_dir)
        if answer is not None:
            return answer
        view = self.view(state, known)
        answer = self._would(view, state, at, is_dir)
        if answer is None:
            answer = self._remember(
                view, at, _would_keep(self, view, "/".join(at), state)
            )
        return answer

    async def awould_list(
        self,
        path: object,
        is_dir: bool | None = None,
    ) -> bool:
        """Whether a virtual listing would show `path` (see `would_list`)."""
        from brainfilter.filter import _awould_keep

        known = await self.aprepare()
        where, at = self.locator(path)(())
        if where != "in" or not at:
            return where != "out"
        state = await self.astate()
        answer = self._by_name(state, at, is_dir)
        if answer is not None:
            return answer
        view = await self.aview(state, known)
        answer = self._would(view, state, at, is_dir)
        if answer is None:
            answer = self._remember(
                view, at, await _awould_keep(self, view, "/".join(at), state)
            )
        return answer

    def _by_name(
        self,
        state: _Walk,
        at: tuple[str, ...],
        is_dir: bool | None,
    ) -> bool | None:
        """`would_list` from the name alone; `None` when the listing tells."""
        from brainfilter.filter import _verdict

        if is_dir:
            return self.visible(at, state)
        if not self.visible(at[:-1], state):
            return False if is_dir is False else None
        verdict = _verdict(self.filter, self.settings, "/".join(at), state)
        if verdict is True:
            return True
        if is_dir is False and verdict is False and not self.settings.associated:
            return False
        return None

    def _would(
        self,
        view: _Cache,
        state: _Walk,
        at: tuple[str, ...],
        is_dir: bool | None,
    ) -> bool | None:
        """`would_list` from the listing; `None` when the selection tells."""
        from brainfilter.filter import _verdict

        if is_dir or (is_dir is None and at in view.dirs):
            return self.visible(at, state)
        if not self.visible(at[:-1], state):
            return False
        rel = "/".join(at)
        if rel in view.kept:
            return True
        verdict = _verdict(self.filter, self.settings, rel, state)
        if verdict is not None and (verdict or not self.settings.associated):
            return verdict
        with self.lock:
            memo = self.memo
            if memo[0] is view and rel in memo[1]:
                return memo[1][rel]
        return None

    def _remember(self, view: _Cache, at: tuple[str, ...], answer: bool) -> bool:
        """Remember what the selection said of a file, for this view."""
        with self.lock:
            if self.memo[0] is not view:
                self.memo = (view, {})
            self.memo[1]["/".join(at)] = answer
        return answer

    def cached_folder(self, path: object) -> bool:
        """Whether the cache knows `path` as a folder (nothing is read)."""
        if self.root is None:
            return False
        at = _below(path, self.root)
        cache = self.cache
        return at is not None and (not at or (cache is not None and at in cache.dirs))

    def _would_list_now(self, path: object, is_dir: bool | None) -> bool:
        """`would_list` without reading anything (the sync check of an async path).

        From the cache if there is one, else from the name alone: a file
        whose name the filter may keep (or any file, with association), a
        folder by the cheap rule.
        """
        root = self.root if self.root is not None else self.anchor
        at = _below(path, root)
        if at is None:
            return _below(root, path) is not None
        if not at:
            return True
        rel = "/".join(at)
        cache = self.cache
        if cache is not None and (at in cache.dirs or rel in cache.kept):
            return True
        if is_dir:
            return self.filter.could_match(rel)
        if len(at) > 1 and not self.filter.could_match("/".join(at[:-1])):
            return False
        return bool(self.settings.associated) or (self.filter.matches(rel) is not False)

    def _stale(self, refresh: bool) -> None:
        with self.lock:
            self.version += 1
            self.refresh = self.refresh or refresh
            if self.cache is not None:
                self.cache.stale = True

    def _file(self, parts: tuple[str, ...], present: bool) -> None:
        """Note the file at `parts` below the root written (or removed)."""
        from brainfilter.filter import _BIDSIGNORE, _PARTICIPANTS

        if parts in ((_BIDSIGNORE,), (_PARTICIPANTS,)):
            return self._stale(True)
        rel = "/".join(parts)
        with self.lock:
            self.version += 1
            cache = self.cache
            if cache is None or cache.stale:
                return
            if parts in cache.dirs:
                # a folder: touched, or its mode changed
                return
            # The installed cache is never changed (a listing may be
            # reading it): the next `view` makes a copy with the journal.
            self.journal[rel] = (
                cache.found.get(rel) or self.root.joinpath(*parts) if present else None
            )


# The members after which a file is there (or, `unlink`, is not), and those
# that change no listing (see `_Filtered.changed`).
_FILE_MEMBERS = frozenset(
    {
        "write_text",
        "write_bytes",
        "open",
        "touch",
        "hardlink_to",
        "unlink",
        "write_file",
    }
)
# The members that replace what is at the path, which may be a folder: a
# file update when the cache knows it as a file, else a walk.
_REPLACES = frozenset({"staged", "upload_from"})
# The members that move or copy a file to another place.
_MOVES_FILE = frozenset(
    {
        "rename",
        "replace",
        "move",
        "move_into",
        "copy",
        "copy_into",
    }
)
_NO_CHANGE = frozenset({"chmod", "lchmod"})
# The members that change their destination alone.
_TARGET_ONLY = frozenset({"copy", "copy_into", "download_to", "link_to"})


class _Known(dict):
    """Listings made by `prepare`, by parts, and the version they were made at."""

    version = -1


def _current(version: int, *listings: dict | None) -> dict:
    """Merge the listings made at `version`: one made before a change is old."""
    merged: dict = {}
    for listing in listings:
        if listing and getattr(listing, "version", version) == version:
            merged.update(listing)
    return merged


def _probes(anchor: Any) -> list:  # noqa: ANN401
    """Return the folders above `anchor` asked for a description, nearest first.

    Those of its name; for a local path relative to the working directory,
    every folder above it on the disk, named relative to the working
    directory when they are in it, and absolute above it.
    """
    try:
        text = os.fspath(anchor) if anchor.is_local() else None
    except (AttributeError, TypeError, ValueError):
        text = None
    if text is None or os.path.isabs(text):
        return list(anchor.parents)
    family = getattr(type(anchor), "_root", type(anchor))
    probes = []
    for parent in PurePath(os.path.abspath(text)).parents:
        name = os.path.relpath(str(parent))
        if name == ".." or name.startswith(".." + os.sep):
            name = str(parent)
        probes.append(family(name, mode=anchor.mode))
    return probes


def _is_async(path: object) -> bool:
    """Whether a path is of the async family (`AsyncBidsPath`)."""
    from bagof.paths import AsyncPath

    return isinstance(path, AsyncPath)


def _bare_of(path: Any) -> Any:  # noqa: ANN401
    """Return a path without its filter."""
    bare = getattr(path, "_bare", None)
    return path if bare is None else bare()


def _shows(view: _Cache, at: tuple[str, ...]) -> str | bool:
    """Return what a selection's listing shows the path at `at` as, or `False`."""
    if at in view.dirs:
        return "dir"
    return "file" if "/".join(at) in view.kept else False


def _held(state: _Walk, name: str) -> bool:
    """Whether a block open here holds the file `name` of the root."""
    return state.pending.get((), {}).get(name) is False


def _below(path: object, top: object) -> tuple[str, ...] | None:
    """Return the parts of `path` below `top`, or `None`.

    Compared as absolute names (`..` collapsed, a path relative to the
    working directory read from it), and then, for local paths, with their
    symbolic links resolved, so that `resolve()` or `absolute()` of a path
    is placed as the path is. Nothing is read but the local links.
    """
    from brainfilter.transaction import place

    if top is None:
        return None
    for where in (_spot, place):
        below, above = where(path), where(top)
        if below is not None and above is not None and (below[: len(above)] == above):
            return tuple(below[len(above) :])
    return None


def _spot(path: object) -> tuple | None:
    """Return where `path` is, by its absolute name: `place` without links."""
    try:
        if path.is_local():  # type: ignore[attr-defined]
            return ("", *PurePath(os.path.abspath(os.fspath(path))).parts)
        scheme, _, rest = str(path).rpartition("://")
    except (AttributeError, OSError, TypeError, ValueError):
        return None
    return (scheme, *PurePosixPath(posixpath.normpath("/" + rest)).parts)


def _handed(path: Any, filt: _Filtered, mode: str) -> Any:  # noqa: ANN401
    """Give a path a listing found the filter, keeping its `pathinfo`.

    A path fresh from a listing, or kept by the cache, is given the filter
    itself (the cache's are shared); a caller of another mode is given a
    copy in its mode.
    """
    path._filt = filt
    return path if path.mode == mode else path.with_mode(mode)


def _same(base: type) -> Callable[[Callable], Callable]:
    """Give an override the signature and the documentation of bagof-paths'.

    The members `guard_members` wraps show bagof-paths' own (what a filter
    changes in them is documented on `with_filter`).
    """

    def same(member: Callable) -> Callable:
        real = getattr(base, member.__name__)
        member.__doc__ = real.__doc__
        member.__wrapped__ = real  # type: ignore[attr-defined]
        return member

    return same


def _again(path: Any, filt: _Filtered, target: object = None) -> Any:  # noqa: ANN401
    """Give the path a member returned (fresh from bagof-paths) a filter.

    The path is the destination: it has the filter of `target` (the
    destination given) when that one has a filter; otherwise (a path
    without one, a string, a `pathlib` path) the filter of the path moved
    or copied when it lies in that filter's dataset tree, and none
    elsewhere. So `p.rename(q)` and `p.rename(str(q))` agree when `q` has
    no filter.
    """
    given = _filt(target) if isinstance(target, FilterStateMixin) else None
    if given is None:
        top = filt.root if filt.root is not None else filt.anchor
        given = filt if _below(path, top) is not None else None
    if isinstance(path, FilterStateMixin):
        path._filt = given
    return path


_COPY_DOC = """

        On a filtered folder (or with `filter=`), the files its
        `rglob("*", type="file")` lists are copied, each to the same path
        relative to the folder under the destination, across stores (local,
        memory, fsspec): a directory recording (`.ds`, `.ome.zarr`) whole,
        and only the folders of copied files are made, so no folder is
        left empty. Existing files are overwritten. The files are copied
        concurrently, a bounded number at a time. When the destination is
        a virtual filtered path, every file is checked first, and if its
        listing would not show one of them, `FilteredOutError` is raised
        and nothing is written. When a copy fails part way, the files
        copied stay, the other copies under way finish, and the first
        error is raised.

        Parameters
        ----------
        filter
            A `BidsFilter` (or a mapping of its keywords) to copy with:
            `p.copy(t, filter=g)` is `p.with_filter(g, **the options g
            sets).copy(t)`. `None` (the default): the path's own filter.
            A folder without a filter, and without `filter=`, is copied by
            `bagof.paths` as it is.

        Returns
        -------
        The destination. It has the filter of the destination given when
        that is a filtered BIDS path; otherwise the filter of the path
        copied when it lies in that filter's dataset tree, and none
        elsewhere.
        """


def _with_doc(text: str) -> Callable[[Callable], Callable]:
    """Give an override of a copy member its documentation (see `_COPY_DOC`)."""

    def documented(member: Callable) -> Callable:
        member.__doc__ = text + _COPY_DOC
        return member

    return documented


def _copy_destination(path: Any, target: object) -> Any:  # noqa: ANN401
    """Return `target` as a writable path of the family of `path`, filter kept.

    A BIDS path keeps its filter (the guard has refused a read-only one);
    a string, a `pathlib` or a bagof path is a writable path without one.
    """
    from brainfilter._family import in_family

    if isinstance(target, FilterStateMixin):
        dest = in_family(target, type(path))
        return dest if dest.mode == "w" else dest.with_mode("w")
    return in_family(target, type(path)).with_mode("w")


def _copied(path: Any, filt: Any, dest: Any, target: object) -> Any:  # noqa: ANN401
    """Return the destination of a folder copied, as `copy` returns it."""
    result = dest._bare()
    if result.mode != path.mode:
        result = result.with_mode(path.mode)
    return _again(result, filt, target)


def _onto(path: Any, member: str, target: object) -> list:  # noqa: ANN401
    """Return the destinations a copy member of `path` writes, and its verb."""
    from brainfilter._mode import _ONTO, _destinations

    return [(written, _ONTO[member]) for written in _destinations(member, path, target)]


def _first_error(outcomes: list) -> None:
    """Raise the first error among the outcomes of the copies, if any."""
    for outcome in outcomes:
        if isinstance(outcome, BaseException):
            raise outcome


def _copy_file(
    source: Any,  # noqa: ANN401
    dest: Any,  # noqa: ANN401
    follow_symlinks: bool,
    preserve_metadata: bool,
) -> BaseException | None:
    """Copy the bare file `source` to the bare path `dest`; return the error.

    Within one store, bagof-paths copies it; across stores, it is
    streamed. Its folder is made first. The listeners of the destination
    are told of a file written (see `transaction.changed`), or, when the
    copy fails, of a change not known to be done.
    """
    import shutil

    from brainfilter.transaction import changed

    try:
        super(FilteredMixin, dest.parent).mkdir(parents=True, exist_ok=True)
        if source._store() == dest._store():
            super(FilteredMixin, source).copy(
                dest,
                follow_symlinks=follow_symlinks,
                preserve_metadata=preserve_metadata,
            )
        else:
            with (
                super(FilteredMixin, source).open("rb") as read,
                super(FilteredMixin, dest).open("wb") as write,
            ):
                shutil.copyfileobj(read, write)
    except Exception as error:
        changed(dest)
        return error
    changed(dest, "write_bytes")
    return None


async def _acopy_file(
    source: Any,  # noqa: ANN401
    dest: Any,  # noqa: ANN401
    follow_symlinks: bool,
    preserve_metadata: bool,
) -> BaseException | None:
    """Copy the bare file `source` to the bare path `dest` (see `_copy_file`)."""
    from brainfilter.transaction import changed

    try:
        await super(AsyncFilteredMixin, dest.parent).mkdir(parents=True, exist_ok=True)
        if source._store() == dest._store():
            await super(AsyncFilteredMixin, source).copy(
                dest,
                follow_symlinks=follow_symlinks,
                preserve_metadata=preserve_metadata,
            )
        else:
            data = await super(AsyncFilteredMixin, source).read_bytes()
            await super(AsyncFilteredMixin, dest).write_bytes(data)
    except Exception as error:
        changed(dest)
        return error
    changed(dest, "write_bytes")
    return None


def _held_text(path: Any) -> str | None:  # noqa: ANN401
    """Return the text a block open here holds for a virtual path, or `None`."""
    filt = _filt(path)
    if filt is None or not filt.virtual:
        return None
    from brainfilter.transaction import held_text

    return held_text(path)


def _held_file(text: str, mode: str) -> Any:  # noqa: ANN401
    """Return a file object reading `text`, in text or binary `mode`."""
    import io

    if "b" in mode:
        return io.BytesIO(text.encode("utf-8"))
    return io.StringIO(text)


def _writes(mode: object) -> bool:
    """Whether an `open()` mode writes."""
    from brainfilter._mode import _WRITING

    return isinstance(mode, str) and bool(_WRITING & set(mode))


def _tree_out(path: object, member: str) -> Exception:
    from brainfilter._mode import FilteredOutError

    return FilteredOutError(
        f"cannot {member} the folder {str(path)!r}: the path is virtual, "
        "and the folder may hold files its filter does not list, which "
        f"would be {member}d with it; {member} it through a path that is "
        "not virtual (path.with_filter(f), or path.with_filter(None))"
    )


def _not_found(path: object) -> FileNotFoundError:
    return FileNotFoundError(2, "No such file or directory", str(path))


def _case_sensitive(path: Any, given: bool | None) -> bool:  # noqa: ANN401
    """Whether a glob on `path` matches case: as `pathlib` decides by default."""
    if given is not None:
        return given
    return not (path.is_local() and os.name == "nt")


def _no_symlinks(name: str) -> NotImplementedError:
    return NotImplementedError(
        f"{name} on a filtered path does not follow symbolic links: drop it, "
        "or list the path without its filter (path.with_filter(None))"
    )


def _filt(path: object) -> _Filtered | None:
    """Return the `_Filtered` a path carries, or `None`."""
    return getattr(path, "_filt", None)


class FilterStateMixin:
    """The filter a concrete path carries: `filter`, `virtual`, `with_filter`.

    Shared by `BidsPath` and `AsyncBidsPath`; everything here is
    synchronous and does no I/O.
    """

    __slots__ = ()

    if TYPE_CHECKING:
        _filt: _Filtered | None

    @property
    def filter(self) -> BidsFilter | None:
        """The `BidsFilter` this path carries, with its options, or `None`.

        Its options (`associated`, `folders`, `bidsignore`) are those
        `with_filter` gave it. See `with_filter`.
        """
        filt = _filt(self)
        return None if filt is None else filt.filter

    @property
    def virtual(self) -> bool:
        """Whether the files this path's filter does not list do not exist.

        `False` for a path without a filter. See `with_filter`.
        """
        filt = _filt(self)
        return filt is not None and filt.virtual

    def with_filter(
        self,
        f: BidsFilter | Mapping[str, object] | None = _UNSET,
        /,
        *,
        virtual: bool | None = None,
        associated: object = None,
        folders: object = None,
        bidsignore: bool | None = None,
        **conditions: object,
    ) -> Self:
        """Return this path with a filter: its listings keep what it selects.

        ```python
        ds.with_filter(BidsFilter(sub=1, datatype="anat"))
        ds.with_filter(sub=1, datatype="anat")         # the same
        ds.with_filter(f, associated=True)             # f, with its files
        ds.with_filter(f, virtual=True)                # a virtual dataset
        ds.with_filter(None)                           # no filter
        ```

        Every path derived from the result carries the filter. On a path
        that has one already, the new filter is `old & new`, with the
        options given here on both, and `virtual` is kept unless given.
        Nothing is read: the dataset is listed when a listing is asked
        for.

        Parameters
        ----------
        f
            A `BidsFilter` (or a mapping of its keywords: `{"sub": 1}` is
            `BidsFilter(sub=1)`), or `None` to remove the filter. With
            `conditions`, both apply (`f & BidsFilter(**conditions)`).
        virtual
            Whether a file the filter does not list does not exist. By
            default, the current value (`False` on a path without a
            filter).
        associated, folders, bidsignore
            The options of the filter (see `BidsFilter`), overriding its
            own. `None` keeps them.
        **conditions
            Conditions of a `BidsFilter` (`sub=1`, `datatype="anat"`,
            `RepetitionTime=2`, ...).

        Raises
        ------
        TypeError
            If `f` is not a `BidsFilter`, a mapping or `None`, or is `None`
            with anything else.
        ValueError
            If the filters combined give an option two different values.
        """
        from brainfilter.filter import BidsFilter, _as_filter

        old = _filt(self)
        options = {
            "associated": associated,
            "folders": folders,
            "bidsignore": bidsignore,
        }
        if f is None:
            if (
                conditions
                or virtual is not None
                or any(value is not None for value in options.values())
            ):
                raise TypeError(
                    "with_filter(None) removes the filter, and takes no other argument"
                )
            return self._bare()
        new = None if f is _UNSET else _as_filter(f, "with_filter()")
        if conditions:
            given = BidsFilter(**conditions)
            new = given if new is None else new & given
        if old is None:
            new = BidsFilter() if new is None else new
            filt = _Filtered(new._with_options(**options), bool(virtual), self._bare())
        else:
            combined = old.filter._with_options(**options)
            if new is not None:
                combined = combined & new._with_options(**options)
            filt = _Filtered(
                combined,
                old.virtual if virtual is None else virtual,
                old.anchor,
                old.root,
            )
        path = copy.copy(self)
        path._filt = filt
        return path

    def _bare(self) -> Self:
        """Return the path without its filter (itself when it has none)."""
        if _filt(self) is None:
            return self
        path = copy.copy(self)
        path._filt = None
        return path

    def _for_call(self, given: object) -> Self:
        """Return the path a listing given `filter=` lists (see `iterdir`).

        `p.iterdir(filter=g)` is `p.with_filter(g, **the options g sets)
        .iterdir()`: the options `g` sets override the path's for the call,
        and `virtual` is the path's. Its filter is a new one, with its own
        listing: the path's cache is not used.
        """
        from brainfilter.filter import _as_filter

        f = _as_filter(given)
        return self.with_filter(f, **f._options)  # type: ignore[arg-type,union-attr]

    def __repr__(self) -> str:
        text = super().__repr__()
        filt = _filt(self)
        if filt is None:
            return text
        shown = f", filter={filt.filter!r}"
        if filt.virtual:
            shown += ", virtual=True"
        return f"{text[:-1]}{shown})"


class FilteredMixin(FilterStateMixin):
    """The members of `BidsPath` that a filter changes.

    Each starts with the path's own member when it has no filter.
    Otherwise it works on the bare path (`_bare()`) and gives what it
    yields the filter again, so a filtered path is never listed by
    bagof-paths or by the engine (whose own walks call `iterdir`).
    """

    __slots__ = ()

    # -- listings ------------------------------------------------------------
    def _listing(self) -> list[tuple[Self, bool]]:
        """Return the children a filtered listing shows, and which are folders."""
        from brainfilter.filter import _children

        filt: _Filtered = self._filt  # type: ignore[assignment]
        known = filt.prepare()
        bare = self._bare()
        where, at = filt.locator(bare)(())
        state = filt.state()
        if where == "in" and not filt.visible(at, state):
            if filt.virtual:
                raise _not_found(self)
            return []
        view = filt.view(state, known) if filt.cached else None
        children = _children(filt, bare, where, at, state, known, view)
        return [
            (_handed(child, filt, self.mode), is_dir) for child, is_dir, _ in children
        ]

    def iterdir(
        self,
        *,
        filter: BidsFilter | Mapping[str, object] | None = None,
    ) -> Iterator[Self]:
        """Yield the children of this directory, filtered by the path's filter.

        Without a filter, `bagof.paths.Path.iterdir`. With one, the folders
        the filter may keep something in (`BidsFilter.could_match`, the
        cheap rule: a folder may turn out empty) and the files it selects.

        `filter=g` (a `BidsFilter`, or a mapping of its keywords) selects
        further for this call: `p.iterdir(filter=g)` is
        `p.with_filter(g).iterdir()`, the options `g` sets (`associated`,
        `folders`, `bidsignore`) overriding the path's, and `virtual`
        the path's. The paths it yields have the path's own filter. Each
        such call lists the dataset again (the path's cache is not used):
        for repeated listings, use `with_filter`. `glob`, `rglob`,
        `walk`, `subjects` and `sessions` take `filter=` too.
        """
        if filter is not None:
            call = self._for_call(filter)
            return _owned(self, call, call.iterdir())
        if _filt(self) is None:
            return super().iterdir()  # type: ignore[misc]
        return iter([child for child, _ in self._listing()])

    def glob(
        self,
        pattern: str,
        *,
        case_sensitive: bool | None = None,
        recurse_symlinks: bool = False,
        type: str | None = None,
        filter: BidsFilter | Mapping[str, object] | None = None,
    ) -> Iterator[Self]:
        """Yield the paths below this one that match `pattern`, filtered.

        Without a filter, `bagof.paths.Path.glob`. With one, the paths a
        filtered listing shows (see `iterdir`) that match.

        `type="file"` yields the files alone, `type="dir"` the folders
        alone, and `None` (the default) both, as pathlib does; any other
        value raises `ValueError`. What each path is comes from its
        listing, so it costs no request: `ds.with_filter(f).rglob("*",
        type="file")` is what `f` selects below `ds`, with the files a
        block open on the dataset holds (see `Transaction`).
        A file inside a directory recording (`*_meg.ds/`, `*.ome.zarr/`)
        is a file, the recording a folder. On a filtered path,
        `type="dir"` gives the folders the listing shows, which the
        filter may keep something in (the cheap rule of `could_match`):
        one may turn out empty, as with a pattern ending in `/`.

        A symbolic link counts as what it leads to, as pathlib's
        `is_file()` and `is_dir()` say: a link to a folder is a `"dir"`
        (shown, never walked into), a link to a file a `"file"`, and a
        link that leads nowhere neither. A link is the one entry asked
        what it leads to (a `stat` on a local store); every other answer
        is the listing's. Without a filter, the answer is the path's
        `pathinfo`, which holds what the listing said where the store
        reports it, and is asked of the store otherwise.

        `filter=` selects further for this call (see `iterdir`).
        """
        kind = _glob_type(type)
        if filter is not None:
            call = self._for_call(filter)
            return _owned(
                self,
                call,
                call.glob(
                    pattern,
                    case_sensitive=case_sensitive,
                    recurse_symlinks=recurse_symlinks,
                    type=kind,
                ),
            )
        if _filt(self) is None:
            return _of_type(
                super().glob(  # type: ignore[misc]
                    pattern,
                    case_sensitive=case_sensitive,
                    recurse_symlinks=recurse_symlinks,
                ),
                kind,
            )
        return self._globbed(
            _pattern(self, pattern, case_sensitive, recurse_symlinks, False),
            kind,
        )

    def rglob(
        self,
        pattern: str,
        *,
        case_sensitive: bool | None = None,
        recurse_symlinks: bool = False,
        type: str | None = None,
        filter: BidsFilter | Mapping[str, object] | None = None,
    ) -> Iterator[Self]:
        """Like `glob`, recursively: `glob("**/" + pattern)`.

        `rglob("*", type="file")` lists the files below the path (of its
        selection, on a filtered path).
        """
        kind = _glob_type(type)
        if filter is not None:
            call = self._for_call(filter)
            return _owned(
                self,
                call,
                call.rglob(
                    pattern,
                    case_sensitive=case_sensitive,
                    recurse_symlinks=recurse_symlinks,
                    type=kind,
                ),
            )
        if _filt(self) is None:
            return _of_type(
                super().rglob(  # type: ignore[misc]
                    pattern,
                    case_sensitive=case_sensitive,
                    recurse_symlinks=recurse_symlinks,
                ),
                kind,
            )
        return self._globbed(
            _pattern(self, pattern, case_sensitive, recurse_symlinks, True),
            kind,
        )

    def _globbed(
        self, pattern: _GlobPattern, kind: str | None = None
    ) -> Iterator[Self]:
        for rel, path, is_dir, is_link in self._entries(pattern):
            if kind is None or _is_kind(kind, path, is_dir, is_link):
                yield self if not rel else path

    def _entries(
        self, pattern: _GlobPattern
    ) -> Iterator[tuple[tuple[str, ...], Self, bool, bool]]:
        """Yield `(rel, path, is_dir, is_link)` for the paths that match `pattern`."""
        from brainfilter.filter import _stream

        filt: _Filtered = self._filt  # type: ignore[assignment]
        known = filt.prepare()
        for rel, path, is_dir, is_link in _stream(
            filt, self._bare(), known=known, descend=pattern.descend
        ):
            if pattern.match(rel, is_dir):
                yield rel, _handed(path, filt, self.mode), is_dir, is_link

    def groupby(self, *entities: str) -> Iterator[tuple[tuple[str | None, ...], Self]]:
        """Group the data files the path selects by the labels of entities.

        ```python
        ds = BidsPath("ds").with_filter(datatype="anat")
        for (sub, ses), path in ds.groupby("sub", "ses"):
            ...                         # path: ds, filtered to sub and ses
        dict(ds.groupby("sub"))         # {("01",): ..., ("02",): ...}
        [p for _, p in ds.groupby("sub")]
        ```

        The data files that the path selects (its listing, as `rglob`
        gives it, kept to `kind="data"`: no sidecar, table or dataset
        file) are grouped by their labels of `entities`: those of the
        name, else (`sub`, `ses`) of the `sub-<label>/` and
        `ses-<label>/` folders above it; a file inside a directory
        recording has the labels of the recording. `datatype`, `suffix`
        and `extension` group too. A file without one of them has `None`
        for it: a dataset without sessions gives `("01", None)`.

        Each group is yielded once, in sorted order (`None` first), as
        its labels and this path with one more filter: the labels, and
        `Missing` for a `None`. Labels are strings, as written. With no
        entity, the one group is `((), self)`, if anything is selected.

        The whole selection is listed before the first group is yielded.

        Raises
        ------
        ValueError
            If an entity is not a lower-case name, is `kind`, or is
            given twice.
        """
        keys = _group_keys(entities)
        return self._grouped(keys)

    def _grouped(
        self, keys: tuple[str, ...]
    ) -> Iterator[tuple[tuple[str | None, ...], Self]]:
        found = {
            _group_labels(path, keys)
            for path in self.rglob("*", type="file", filter={"kind": "data"})
        }
        for labels in sorted(found, key=_group_order):
            yield labels, self.with_filter(_group_filter(keys, labels))

    def walk(
        self,
        top_down: bool = True,
        on_error: Callable | None = None,
        follow_symlinks: bool = False,
        *,
        filter: BidsFilter | Mapping[str, object] | None = None,
    ) -> Iterator[tuple[Self, list[str], list[str]]]:
        """Walk the tree, filtered: `(path, dirnames, filenames)` per folder.

        Without a filter, `bagof.paths.Path.walk`. With one, each folder
        holds what a filtered listing shows (see `iterdir`); with
        `top_down`, removing names from `dirnames` prunes the walk.
        `filter=` selects further for this call (see `iterdir`).
        """
        if filter is not None:
            call = self._for_call(filter)
            return _owned_rows(
                self, call, call.walk(top_down, on_error, follow_symlinks)
            )
        if _filt(self) is None:
            return super().walk(  # type: ignore[misc]
                top_down, on_error, follow_symlinks
            )
        if follow_symlinks:
            raise _no_symlinks("walk(follow_symlinks=True)")
        return self._walked(top_down, on_error)

    def _walked(
        self, top_down: bool, on_error: Callable | None
    ) -> Iterator[tuple[Self, list[str], list[str]]]:
        from brainfilter.filter import _children

        filt: _Filtered = self._filt  # type: ignore[assignment]
        known = filt.prepare()
        bare = self._bare()
        locate = filt.locator(bare)
        state = filt.state()
        where, at = locate(())
        if where == "in" and not filt.visible(at, state):
            return
        view = filt.view(state, known) if filt.cached else None
        rows = []
        stack = [((), bare)]
        while stack:
            rel, directory = stack.pop()
            where, at = locate(rel)
            try:
                children = _children(filt, directory, where, at, state, known, view)
            except OSError as error:
                if on_error is not None:
                    on_error(error)
                continue
            row = _row(self, rel, directory, children, filt)
            if top_down:
                yield row
            else:
                rows.append(row)
            stack.extend(_below_row(rel, row[1], children))
        yield from reversed(rows)

    # -- virtual reads ---------------------------------------------------------
    # A path a virtual listing does not show does not exist; one it shows
    # is what the listing says, a file a block holds included.
    def _shown(self) -> str | bool | None:
        filt = _filt(self)
        if filt is None or not filt.virtual:
            return None
        return filt.listed(self)

    def _absent(self) -> bool:
        return self._shown() is False

    def exists(self, *, follow_symlinks: bool = True) -> bool:
        """Whether the path exists; in virtual mode, whether it is listed."""
        shown = self._shown()
        if shown is not None:
            return bool(shown)
        return super().exists(follow_symlinks=follow_symlinks)  # type: ignore[misc]

    def is_file(self, *, follow_symlinks: bool = True) -> bool:
        """Whether the path is a file; in virtual mode, a file it lists."""
        shown = self._shown()
        if shown is not None:
            return shown == "file"
        return super().is_file(follow_symlinks=follow_symlinks)  # type: ignore[misc]

    def is_dir(self, *, follow_symlinks: bool = True) -> bool:
        """Whether the path is a folder; in virtual mode, a folder it lists."""
        shown = self._shown()
        if shown is not None:
            return shown == "dir"
        return super().is_dir(follow_symlinks=follow_symlinks)  # type: ignore[misc]

    def is_symlink(self) -> bool:
        """Whether the path is a link; in virtual mode, `False` unless listed."""
        if self._absent():
            return False
        return super().is_symlink()  # type: ignore[misc]

    def stat(self, *, follow_symlinks: bool = True) -> os.stat_result:
        """`stat` the path; in virtual mode, `FileNotFoundError` unless listed."""
        if self._absent():
            raise _not_found(self)
        return super().stat(follow_symlinks=follow_symlinks)  # type: ignore[misc]

    def lstat(self) -> os.stat_result:
        """`lstat` the path; in virtual mode, `FileNotFoundError` unless listed."""
        if self._absent():
            raise _not_found(self)
        return super().lstat()  # type: ignore[misc]

    @_same(_Path)
    def open(
        self,
        mode: str = "r",
        buffering: int = -1,
        encoding: str | None = None,
        errors: str | None = None,
        newline: str | None = None,
        *,
        atomic: bool = False,
    ) -> Any:  # noqa: ANN401
        """Open the file; in virtual mode, reading one not listed raises.

        `FileNotFoundError`. Writing is checked by `guard_members`.
        """
        if not _writes(mode):
            if self._absent():
                raise _not_found(self)
            held = _held_text(self)
            if held is not None:
                return _held_file(held, mode)
        return super().open(  # type: ignore[misc]
            mode, buffering, encoding, errors, newline, atomic=atomic
        )

    def read_bytes(self) -> bytes:
        """Read the file; in virtual mode, `FileNotFoundError` unless listed.

        In virtual mode, a file a block open here holds is read as the
        block holds it.
        """
        if self._absent():
            raise _not_found(self)
        held = _held_text(self)
        if held is not None:
            return held.encode("utf-8")
        return super().read_bytes()  # type: ignore[misc]

    def read_text(
        self,
        encoding: str | None = None,
        errors: str | None = None,
        newline: str | None = None,
    ) -> str:
        """Read the file; in virtual mode, `FileNotFoundError` unless listed.

        In virtual mode, a file a block open here holds is read as the
        block holds it.
        """
        if self._absent():
            raise _not_found(self)
        held = _held_text(self)
        if held is not None:
            return held
        return super().read_text(  # type: ignore[misc]
            encoding=encoding, errors=errors, newline=newline
        )

    def _whole(self, member: str, recursive: bool = True) -> None:
        """Refuse, in virtual mode, a member acting on a whole listed folder."""
        filt = _filt(self)
        if recursive and filt is not None and filt.virtual and filt.folder(self):
            raise _tree_out(self, member)

    # -- members acting on a whole tree --------------------------------------
    # Each keeps bagof-paths' exact signature, which `guard_members` wraps.
    @_same(_Path)
    def rmdir(self, *, recursive: bool = False) -> None:
        """Remove the directory, as `bagof.paths.Path.rmdir`, without the filter."""
        if _filt(self) is None:
            return super().rmdir(recursive=recursive)  # type: ignore[misc]
        self._whole("remove", recursive)
        return super(FilteredMixin, self._bare()).rmdir(  # type: ignore[misc]
            recursive=recursive
        )

    @_same(_Path)
    def rename(self, target: Any) -> Self:  # noqa: ANN401
        """Rename the path, as `bagof.paths.Path.rename`, without the filter."""
        filt = _filt(self)
        if filt is None:
            return super().rename(target)  # type: ignore[misc]
        self._whole("rename")
        bare = super(FilteredMixin, self._bare())
        return _again(bare.rename(target), filt, target)  # type: ignore[misc]

    @_same(_Path)
    def replace(self, target: Any) -> Self:  # noqa: ANN401
        """Rename the path over `target`, as `bagof.paths.Path.replace`."""
        filt = _filt(self)
        if filt is None:
            return super().replace(target)  # type: ignore[misc]
        self._whole("rename")
        bare = super(FilteredMixin, self._bare())
        return _again(bare.replace(target), filt, target)  # type: ignore[misc]

    @_same(_Path)
    def move(self, target: Any) -> Self:  # noqa: ANN401
        """Move the path, as `bagof.paths.Path.move`, without the filter."""
        filt = _filt(self)
        if filt is None:
            return super().move(target)  # type: ignore[misc]
        self._whole("move")
        bare = super(FilteredMixin, self._bare())
        return _again(bare.move(target), filt, target)  # type: ignore[misc]

    @_same(_Path)
    def move_into(self, target_dir: Any) -> Self:  # noqa: ANN401
        """Move the path into `target_dir`, as `bagof.paths.Path.move_into`."""
        filt = _filt(self)
        if filt is None:
            return super().move_into(target_dir)  # type: ignore[misc]
        self._whole("move")
        bare = super(FilteredMixin, self._bare())
        return _again(bare.move_into(target_dir), filt, target_dir)  # type: ignore[misc]

    @_same(_Path)
    def staged(
        self,
        *,
        copy: bool = False,
        replace_type: bool = False,
        keep_on_failure: bool = False,
    ) -> Any:  # noqa: ANN401
        """Stage a new version of the path, as `bagof.paths.Path.staged`."""
        if _filt(self) is None:
            return super().staged(  # type: ignore[misc]
                copy=copy,
                replace_type=replace_type,
                keep_on_failure=keep_on_failure,
            )
        self._whole("replace")
        return super(FilteredMixin, self._bare()).staged(  # type: ignore[misc]
            copy=copy,
            replace_type=replace_type,
            keep_on_failure=keep_on_failure,
        )

    @_with_doc("Copy the file or the folder to `target`, as `bagof.paths.Path.copy`.")
    def copy(
        self,
        target: Any,  # noqa: ANN401
        *,
        follow_symlinks: bool = True,
        preserve_metadata: bool = False,
        filter: BidsFilter | Mapping[str, object] | None = None,
    ) -> Self:
        return self._copy(
            "copy",
            target,
            filter,
            follow_symlinks,
            preserve_metadata,
        )

    @_with_doc("Copy into `target_dir`, as `bagof.paths.Path.copy_into`.")
    def copy_into(
        self,
        target_dir: Any,  # noqa: ANN401
        *,
        follow_symlinks: bool = True,
        preserve_metadata: bool = False,
        filter: BidsFilter | Mapping[str, object] | None = None,
    ) -> Self:
        return self._copy(
            "copy_into",
            target_dir,
            filter,
            follow_symlinks,
            preserve_metadata,
        )

    @_with_doc("Download to `destination`, as `bagof.paths.Path.download_to`.")
    def download_to(
        self,
        destination: Any,  # noqa: ANN401
        *,
        filter: BidsFilter | Mapping[str, object] | None = None,
    ) -> Any:  # noqa: ANN401
        return self._copy("download_to", destination, filter, True, False)

    def _copy(
        self,
        member: str,
        target: Any,  # noqa: ANN401
        given: object,
        follow_symlinks: bool,
        preserve_metadata: bool,
    ) -> Any:  # noqa: ANN401
        """Copy, as `member` (`copy`, `copy_into`, `download_to`) does."""
        options = (
            {}
            if member == "download_to"
            else {
                "follow_symlinks": follow_symlinks,
                "preserve_metadata": preserve_metadata,
            }
        )
        path = self if given is None else self._for_call(given)
        filt = _filt(path)
        if filt is None:
            return getattr(super(), member)(target, **options)  # type: ignore[misc]
        if path._absent():
            from brainfilter._mode import require_listable

            for written, verb in _onto(self, member, target):
                require_listable(written, verb)
            raise _not_found(path)
        bare = path._bare()
        if not path.pathinfo.is_dir():
            result = getattr(bare, member)(target, **options)
            return result if member == "download_to" else _again(result, filt, target)
        from brainfilter import filter as _filter
        from brainfilter._mode import _ONTO, require_listable

        dest = _copy_destination(self, target)
        if member == "copy_into":
            dest = dest / self.name
        pairs = [
            (source._bare(), dest.joinpath(*source.relative_to(path).parts))
            for source in path.rglob("*", type="file")
        ]
        for _, written in pairs:
            require_listable(written, _ONTO[member], False)
        from concurrent.futures import ThreadPoolExecutor

        with ThreadPoolExecutor(max_workers=_filter._CONCURRENCY) as pool:
            outcomes = list(
                pool.map(
                    lambda pair: _copy_file(
                        pair[0],
                        pair[1]._bare(),
                        follow_symlinks,
                        preserve_metadata,
                    ),
                    pairs,
                )
            )
        _first_error(outcomes)
        return _copied(self, filt, dest, target)


class AsyncFilteredMixin(FilterStateMixin):
    """The members of `AsyncBidsPath` that a filter changes (see `FilteredMixin`)."""

    __slots__ = ()

    # -- listings ------------------------------------------------------------
    async def _alisting(self) -> list[tuple[Self, bool]]:
        """Return the children a filtered listing shows, and which are folders."""
        from brainfilter.filter import _achildren

        filt: _Filtered = self._filt  # type: ignore[assignment]
        known = await filt.aprepare()
        bare = self._bare()
        where, at = filt.locator(bare)(())
        state = await filt.astate()
        if where == "in" and not filt.visible(at, state):
            if filt.virtual:
                raise _not_found(self)
            return []
        view = await filt.aview(state, known) if filt.cached else None
        children = await _achildren(filt, bare, where, at, state, known, view)
        return [
            (_handed(child, filt, self.mode), is_dir) for child, is_dir, _ in children
        ]

    def iterdir(
        self,
        *,
        filter: BidsFilter | Mapping[str, object] | None = None,
    ) -> AsyncIterator[Self]:
        """Yield the children of this directory, filtered (see `BidsPath.iterdir`).

        `filter=` selects further for this call, as `BidsPath.iterdir`'s.
        """
        if filter is not None:
            call = self._for_call(filter)
            return _aowned(self, call, call.iterdir())
        if _filt(self) is None:
            return super().iterdir()  # type: ignore[misc]
        return self._aiterdir()

    async def _aiterdir(self) -> AsyncIterator[Self]:
        for child, _ in await self._alisting():
            yield child

    def glob(
        self,
        pattern: str,
        *,
        case_sensitive: bool | None = None,
        recurse_symlinks: bool = False,
        type: str | None = None,
        filter: BidsFilter | Mapping[str, object] | None = None,
    ) -> AsyncIterator[Self]:
        """Yield the paths below this one that match `pattern`, filtered.

        See `BidsPath.glob`, `type=` and `filter=` included: `"file"` or
        `"dir"` yields the files or the folders alone, as their listing
        says.
        """
        kind = _glob_type(type)
        if filter is not None:
            call = self._for_call(filter)
            return _aowned(
                self,
                call,
                call.glob(
                    pattern,
                    case_sensitive=case_sensitive,
                    recurse_symlinks=recurse_symlinks,
                    type=kind,
                ),
            )
        if _filt(self) is None:
            return _aof_type(
                super().glob(  # type: ignore[misc]
                    pattern,
                    case_sensitive=case_sensitive,
                    recurse_symlinks=recurse_symlinks,
                ),
                kind,
            )
        return self._aglobbed(
            _pattern(self, pattern, case_sensitive, recurse_symlinks, False),
            kind,
        )

    def rglob(
        self,
        pattern: str,
        *,
        case_sensitive: bool | None = None,
        recurse_symlinks: bool = False,
        type: str | None = None,
        filter: BidsFilter | Mapping[str, object] | None = None,
    ) -> AsyncIterator[Self]:
        """Like `glob`, recursively: `glob("**/" + pattern)`."""
        kind = _glob_type(type)
        if filter is not None:
            call = self._for_call(filter)
            return _aowned(
                self,
                call,
                call.rglob(
                    pattern,
                    case_sensitive=case_sensitive,
                    recurse_symlinks=recurse_symlinks,
                    type=kind,
                ),
            )
        if _filt(self) is None:
            return _aof_type(
                super().rglob(  # type: ignore[misc]
                    pattern,
                    case_sensitive=case_sensitive,
                    recurse_symlinks=recurse_symlinks,
                ),
                kind,
            )
        return self._aglobbed(
            _pattern(self, pattern, case_sensitive, recurse_symlinks, True),
            kind,
        )

    async def _aglobbed(
        self, pattern: _GlobPattern, kind: str | None = None
    ) -> AsyncIterator[Self]:
        async for rel, path, is_dir, is_link in self._aentries(pattern):
            if kind is None or await _ais_kind(kind, path, is_dir, is_link):
                yield self if not rel else path

    async def _aentries(
        self, pattern: _GlobPattern
    ) -> AsyncIterator[tuple[tuple[str, ...], Self, bool, bool]]:
        """Yield `(rel, path, is_dir, is_link)` for the paths that match `pattern`."""
        from brainfilter.filter import _astream

        filt: _Filtered = self._filt  # type: ignore[assignment]
        known = await filt.aprepare()
        async for rel, path, is_dir, is_link in _astream(
            filt, self._bare(), known=known, descend=pattern.descend
        ):
            if pattern.match(rel, is_dir):
                yield rel, _handed(path, filt, self.mode), is_dir, is_link

    def groupby(
        self, *entities: str
    ) -> AsyncIterator[tuple[tuple[str | None, ...], Self]]:
        """Group the data files the path selects (see `BidsPath.groupby`)."""
        keys = _group_keys(entities)
        return self._agrouped(keys)

    async def _agrouped(
        self, keys: tuple[str, ...]
    ) -> AsyncIterator[tuple[tuple[str | None, ...], Self]]:
        found = set()
        async for path in self.rglob("*", type="file", filter={"kind": "data"}):
            found.add(_group_labels(path, keys))
        for labels in sorted(found, key=_group_order):
            yield labels, self.with_filter(_group_filter(keys, labels))

    def walk(
        self,
        top_down: bool = True,
        on_error: Callable | None = None,
        follow_symlinks: bool = False,
        *,
        filter: BidsFilter | Mapping[str, object] | None = None,
    ) -> AsyncIterator[tuple[Self, list[str], list[str]]]:
        """Walk the tree, filtered (see `BidsPath.walk`), a folder at a time."""
        if filter is not None:
            call = self._for_call(filter)
            return _aowned_rows(
                self, call, call.walk(top_down, on_error, follow_symlinks)
            )
        if _filt(self) is None:
            return super().walk(  # type: ignore[misc]
                top_down, on_error, follow_symlinks
            )
        if follow_symlinks:
            raise _no_symlinks("walk(follow_symlinks=True)")
        return self._awalked(top_down, on_error)

    async def _awalked(
        self, top_down: bool, on_error: Callable | None
    ) -> AsyncIterator[tuple[Self, list[str], list[str]]]:
        from brainfilter.filter import _achildren

        filt: _Filtered = self._filt  # type: ignore[assignment]
        known = await filt.aprepare()
        bare = self._bare()
        locate = filt.locator(bare)
        state = await filt.astate()
        where, at = locate(())
        if where == "in" and not filt.visible(at, state):
            return
        view = await filt.aview(state, known) if filt.cached else None
        rows = []
        stack = [((), bare)]
        while stack:
            rel, directory = stack.pop()
            where, at = locate(rel)
            try:
                children = await _achildren(
                    filt, directory, where, at, state, known, view
                )
            except OSError as error:
                if on_error is not None:
                    on_error(error)
                continue
            row = _row(self, rel, directory, children, filt)
            if top_down:
                yield row
            else:
                rows.append(row)
            stack.extend(_below_row(rel, row[1], children))
        for row in reversed(rows):
            yield row

    # -- virtual reads ---------------------------------------------------------
    async def _shown(self) -> str | bool | None:
        filt = _filt(self)
        if filt is None or not filt.virtual:
            return None
        return await filt.alisted(self)

    async def _absent(self) -> bool:
        return await self._shown() is False

    async def exists(self, *, follow_symlinks: bool = True) -> bool:
        """Whether the path exists; in virtual mode, whether it is listed."""
        shown = await self._shown()
        if shown is not None:
            return bool(shown)
        return await super().exists(  # type: ignore[misc]
            follow_symlinks=follow_symlinks
        )

    async def is_file(self, *, follow_symlinks: bool = True) -> bool:
        """Whether the path is a file; in virtual mode, a file it lists."""
        shown = await self._shown()
        if shown is not None:
            return shown == "file"
        return await super().is_file(  # type: ignore[misc]
            follow_symlinks=follow_symlinks
        )

    async def is_dir(self, *, follow_symlinks: bool = True) -> bool:
        """Whether the path is a folder; in virtual mode, a folder it lists."""
        shown = await self._shown()
        if shown is not None:
            return shown == "dir"
        return await super().is_dir(  # type: ignore[misc]
            follow_symlinks=follow_symlinks
        )

    async def is_symlink(self) -> bool:
        """Whether the path is a link; in virtual mode, `False` unless listed."""
        if await self._absent():
            return False
        return await super().is_symlink()  # type: ignore[misc]

    async def stat(self, *, follow_symlinks: bool = True) -> os.stat_result:
        """`stat` the path; in virtual mode, `FileNotFoundError` unless listed."""
        if await self._absent():
            raise _not_found(self)
        return await super().stat(  # type: ignore[misc]
            follow_symlinks=follow_symlinks
        )

    async def lstat(self) -> os.stat_result:
        """`lstat` the path; in virtual mode, `FileNotFoundError` unless listed."""
        if await self._absent():
            raise _not_found(self)
        return await super().lstat()  # type: ignore[misc]

    @_same(_AsyncPath)
    async def open(
        self,
        mode: str = "r",
        buffering: int = -1,
        encoding: str | None = None,
        errors: str | None = None,
        newline: str | None = None,
        *,
        atomic: bool = False,
    ) -> Any:  # noqa: ANN401
        """Open the file; in virtual mode, reading one not listed raises."""
        if not _writes(mode):
            if await self._absent():
                raise _not_found(self)
            held = _held_text(self)
            if held is not None:
                from bagof.paths._async_path import AsyncFile

                return AsyncFile(_held_file(held, mode))
        return await super().open(  # type: ignore[misc]
            mode, buffering, encoding, errors, newline, atomic=atomic
        )

    async def read_bytes(self) -> bytes:
        """Read the file; in virtual mode, `FileNotFoundError` unless listed.

        In virtual mode, a file a block open here holds is read as the
        block holds it.
        """
        if await self._absent():
            raise _not_found(self)
        held = _held_text(self)
        if held is not None:
            return held.encode("utf-8")
        return await super().read_bytes()  # type: ignore[misc]

    async def read_text(
        self,
        encoding: str | None = None,
        errors: str | None = None,
        newline: str | None = None,
    ) -> str:
        """Read the file; in virtual mode, `FileNotFoundError` unless listed.

        In virtual mode, a file a block open here holds is read as the
        block holds it.
        """
        if await self._absent():
            raise _not_found(self)
        held = _held_text(self)
        if held is not None:
            return held
        return await super().read_text(  # type: ignore[misc]
            encoding=encoding, errors=errors, newline=newline
        )

    async def _whole(self, member: str, recursive: bool = True) -> None:
        """Refuse, in virtual mode, a member acting on a whole listed folder."""
        filt = _filt(self)
        if (
            recursive
            and filt is not None
            and filt.virtual
            and (await filt.afolder(self))
        ):
            raise _tree_out(self, member)

    # -- members acting on a whole tree --------------------------------------
    # Each keeps bagof-paths' exact signature, which `guard_members` wraps.
    @_same(_AsyncPath)
    async def rmdir(self, *, recursive: bool = False) -> None:
        """Remove the directory, as `bagof.paths.AsyncPath.rmdir`, unfiltered."""
        if _filt(self) is None:
            return await super().rmdir(recursive=recursive)  # type: ignore[misc]
        await self._whole("remove", recursive)
        return await super(AsyncFilteredMixin, self._bare()).rmdir(  # type: ignore[misc]
            recursive=recursive
        )

    @_same(_AsyncPath)
    async def rename(self, target: Any) -> Self:  # noqa: ANN401
        """Rename the path, as `bagof.paths.AsyncPath.rename`, unfiltered."""
        filt = _filt(self)
        if filt is None:
            return await super().rename(target)  # type: ignore[misc]
        await self._whole("rename")
        bare = super(AsyncFilteredMixin, self._bare())
        return _again(await bare.rename(target), filt, target)  # type: ignore[misc]

    @_same(_AsyncPath)
    async def replace(self, target: Any) -> Self:  # noqa: ANN401
        """Rename the path over `target`, as `bagof.paths.AsyncPath.replace`."""
        filt = _filt(self)
        if filt is None:
            return await super().replace(target)  # type: ignore[misc]
        await self._whole("rename")
        bare = super(AsyncFilteredMixin, self._bare())
        return _again(await bare.replace(target), filt, target)  # type: ignore[misc]

    @_same(_AsyncPath)
    async def move(self, target: Any) -> Self:  # noqa: ANN401
        """Move the path, as `bagof.paths.AsyncPath.move`, unfiltered."""
        filt = _filt(self)
        if filt is None:
            return await super().move(target)  # type: ignore[misc]
        await self._whole("move")
        bare = super(AsyncFilteredMixin, self._bare())
        return _again(await bare.move(target), filt, target)  # type: ignore[misc]

    @_same(_AsyncPath)
    async def move_into(self, target_dir: Any) -> Self:  # noqa: ANN401
        """Move the path into `target_dir`, as `AsyncPath.move_into`."""
        filt = _filt(self)
        if filt is None:
            return await super().move_into(target_dir)  # type: ignore[misc]
        await self._whole("move")
        bare = super(AsyncFilteredMixin, self._bare())
        return _again(await bare.move_into(target_dir), filt, target_dir)  # type: ignore[misc]

    @_same(_AsyncPath)
    def staged(
        self,
        *,
        copy: bool = False,
        replace_type: bool = False,
        keep_on_failure: bool = False,
    ) -> Any:  # noqa: ANN401
        """Stage a new version of the path, as `bagof.paths.AsyncPath.staged`.

        Synchronous, as bagof-paths' own: in virtual mode, what it can tell
        without reading is checked now, and the rest when the stage is
        committed (see `_CheckedStage`).
        """
        filt = _filt(self)
        if filt is None:
            return super().staged(  # type: ignore[misc]
                copy=copy,
                replace_type=replace_type,
                keep_on_failure=keep_on_failure,
            )
        if filt.virtual and filt.cached_folder(self):
            raise _tree_out(self, "replace")
        stage = super(AsyncFilteredMixin, self._bare()).staged(  # type: ignore[misc]
            copy=copy,
            replace_type=replace_type,
            keep_on_failure=keep_on_failure,
        )
        return _CheckedStage(stage, self) if filt.virtual else stage

    @_with_doc("Copy the file or the folder to `target`, as `AsyncPath.copy`.")
    async def copy(
        self,
        target: Any,  # noqa: ANN401
        *,
        follow_symlinks: bool = True,
        preserve_metadata: bool = False,
        filter: BidsFilter | Mapping[str, object] | None = None,
    ) -> Self:
        return await self._copy(
            "copy",
            target,
            filter,
            follow_symlinks,
            preserve_metadata,
        )

    @_with_doc("Copy into `target_dir`, as `AsyncPath.copy_into`.")
    async def copy_into(
        self,
        target_dir: Any,  # noqa: ANN401
        *,
        follow_symlinks: bool = True,
        preserve_metadata: bool = False,
        filter: BidsFilter | Mapping[str, object] | None = None,
    ) -> Self:
        return await self._copy(
            "copy_into",
            target_dir,
            filter,
            follow_symlinks,
            preserve_metadata,
        )

    @_with_doc("Download to `destination`, as `AsyncPath.download_to`.")
    async def download_to(
        self,
        destination: Any,  # noqa: ANN401
        *,
        filter: BidsFilter | Mapping[str, object] | None = None,
    ) -> Any:  # noqa: ANN401
        return await self._copy("download_to", destination, filter, True, False)

    async def _copy(
        self,
        member: str,
        target: Any,  # noqa: ANN401
        given: object,
        follow_symlinks: bool,
        preserve_metadata: bool,
    ) -> Any:  # noqa: ANN401
        """Copy, as `member` (`copy`, `copy_into`, `download_to`) does."""
        options = (
            {}
            if member == "download_to"
            else {
                "follow_symlinks": follow_symlinks,
                "preserve_metadata": preserve_metadata,
            }
        )
        path = self if given is None else self._for_call(given)
        filt = _filt(path)
        if filt is None:
            return await getattr(super(), member)(target, **options)  # type: ignore[misc]
        if await path._absent():
            from brainfilter._mode import arequire_listable

            for written, verb in _onto(self, member, target):
                await arequire_listable(written, verb)
            raise _not_found(path)
        bare = path._bare()
        if not await path.pathinfo.is_dir():
            result = await getattr(bare, member)(target, **options)
            return result if member == "download_to" else _again(result, filt, target)
        from brainfilter._mode import _ONTO, arequire_listable
        from brainfilter.filter import _gather

        dest = _copy_destination(self, target)
        if member == "copy_into":
            dest = dest / self.name
        pairs = [
            (source._bare(), dest.joinpath(*source.relative_to(path).parts))
            async for source in path.rglob("*", type="file")
        ]
        for _, written in pairs:
            await arequire_listable(written, _ONTO[member], False)
        outcomes = await _gather(
            lambda pair: _acopy_file(
                pair[0],
                pair[1]._bare(),
                follow_symlinks,
                preserve_metadata,
            ),
            pairs,
        )
        _first_error(outcomes)
        return _copied(self, filt, dest, target)


class _CheckedStage:
    """The stage of a virtual async path, checked again before it commits.

    The sync `staged()` of an `AsyncBidsPath` cannot read, so a write it
    let through on the name alone (see `_Filtered.would_list`) is checked
    when the block of `async with` ends cleanly: a path the virtual
    listing would not show, or a folder it shows, is not committed, and
    raises `FilteredOutError`.
    """

    def __init__(self, stage: Any, path: Any) -> None:  # noqa: ANN401
        self._stage = stage
        self._path = path

    def __getattr__(self, name: str) -> Any:  # noqa: ANN401
        return getattr(self._stage, name)

    async def __aenter__(self) -> Any:  # noqa: ANN401
        return await self._stage.__aenter__()

    async def __aexit__(self, *exc: Any) -> Any:  # noqa: ANN401
        if exc[0] is None:
            from brainfilter._mode import arequire_listable

            try:
                await arequire_listable(self._path, "stage a new version of")
                await self._path._whole("replace")
            except BaseException as error:
                await self._stage.__aexit__(type(error), error, error.__traceback__)
                raise
        return await self._stage.__aexit__(*exc)


def _pattern(
    path: Any,  # noqa: ANN401
    pattern: object,
    case_sensitive: bool | None,
    recurse_symlinks: bool,
    recursive: bool,
) -> _GlobPattern:
    """Read a `glob` (`rglob`, when `recursive`) pattern of a filtered path."""
    from brainfilter.filter import _GlobPattern, _pattern_text

    if recurse_symlinks:
        raise _no_symlinks("glob(recurse_symlinks=True)")
    if recursive:
        pattern = "**/" + _pattern_text(pattern)
    return _GlobPattern(pattern, _case_sensitive(path, case_sensitive))


def _owned(owner: Any, call: Any, paths: Iterator[Any]) -> Iterator[Any]:  # noqa: ANN401
    """Yield what a listing given `filter=` yields, with the owner's filter.

    `call` is the path that listing was made on (`_for_call`): it is
    yielded as `owner`, and every other path gets the owner's own filter
    (none, on a path without one), as an entry of its listing.
    """
    filt = _filt(owner)
    for path in paths:
        yield owner if path is call else _given(path, filt)


async def _aowned(
    owner: Any,  # noqa: ANN401
    call: Any,  # noqa: ANN401
    paths: AsyncIterator[Any],
) -> AsyncIterator[Any]:
    """Yield what an async listing given `filter=` yields (see `_owned`)."""
    filt = _filt(owner)
    async for path in paths:
        yield owner if path is call else _given(path, filt)


def _owned_rows(
    owner: Any,  # noqa: ANN401
    call: Any,  # noqa: ANN401
    rows: Iterator[tuple],
) -> Iterator[tuple]:
    """Yield the rows of a walk given `filter=`, with the owner's filter.

    The lists of names are the walk's own, so pruning `dirnames` top-down
    prunes it.
    """
    filt = _filt(owner)
    for path, dirnames, filenames in rows:
        yield (owner if path is call else _given(path, filt), dirnames, filenames)


async def _aowned_rows(
    owner: Any,  # noqa: ANN401
    call: Any,  # noqa: ANN401
    rows: AsyncIterator[tuple],
) -> AsyncIterator[tuple]:
    """Yield the rows of an async walk given `filter=` (see `_owned_rows`)."""
    filt = _filt(owner)
    async for path, dirnames, filenames in rows:
        yield (owner if path is call else _given(path, filt), dirnames, filenames)


def _given(path: Any, filt: _Filtered | None) -> Any:  # noqa: ANN401
    """Give a path a per-call listing yielded the filter `filt`."""
    path._filt = filt
    return path


_GLOB_TYPES = ("file", "dir")


def _glob_type(kind: object) -> str | None:
    """Read the `type=` of `glob` and `rglob`: `"file"`, `"dir"` or `None`."""
    if kind is None or (isinstance(kind, str) and kind in _GLOB_TYPES):
        return kind  # type: ignore[return-value]
    raise ValueError(f"glob type= must be 'file', 'dir' or None, not {kind!r}")


def _of_type(paths: Iterator[Any], kind: str | None) -> Iterator[Any]:
    """Keep the paths of an unfiltered glob that are of `kind`.

    Each is asked through its `pathinfo`, which holds what its listing
    said where the store reports it (a link: what it leads to).
    """
    if kind is None:
        return paths
    if kind == "dir":
        return (path for path in paths if path.pathinfo.is_dir())
    return (path for path in paths if path.pathinfo.is_file())


async def _aof_type(paths: AsyncIterator[Any], kind: str | None) -> AsyncIterator[Any]:
    """Keep the paths of an unfiltered async glob that are of `kind`."""
    async for path in paths:
        if kind is None or (
            await path.pathinfo.is_dir()
            if kind == "dir"
            else await path.pathinfo.is_file()
        ):
            yield path


def _is_kind(kind: str, path: Any, is_dir: bool, is_link: bool) -> bool:  # noqa: ANN401
    """Whether an entry of a filtered listing is of `kind` (see `glob`).

    The listing says what it is; a symbolic link that is not to a folder
    is asked whether it leads to a file, as pathlib's `is_file()` does.
    """
    if kind == "dir":
        return is_dir
    return not is_dir and (not is_link or path.pathinfo.is_file())


async def _ais_kind(
    kind: str,
    path: Any,  # noqa: ANN401
    is_dir: bool,
    is_link: bool,
) -> bool:
    """Whether an entry of a filtered listing is of `kind`, as a coroutine."""
    if kind == "dir":
        return is_dir
    return not is_dir and (not is_link or await path.pathinfo.is_file())


def _row(
    top: Any,  # noqa: ANN401
    rel: tuple[str, ...],
    directory: Any,  # noqa: ANN401
    children: list[tuple],
    filt: _Filtered,
) -> tuple[Any, list[str], list[str]]:
    """Return a row of a filtered walk: `(path, dirnames, filenames)`.

    A symbolic link to a folder is among the file names, as `pathlib`'s
    walk (which does not follow links) puts it.
    """
    path = top if not rel else _handed(directory, filt, top.mode)
    dirnames = [
        child.name for child, is_dir, is_link in children if is_dir and not is_link
    ]
    filenames = [
        child.name for child, is_dir, is_link in children if not is_dir or is_link
    ]
    return path, dirnames, filenames


def _below_row(
    rel: tuple[str, ...],
    dirnames: list[str],
    children: list[tuple],
) -> list[tuple[tuple[str, ...], Any]]:
    """Return the folders a walk goes into next, as `dirnames` now holds them.

    A symbolic link to a folder is not walked into, as in `os.walk`.
    """
    folders = {
        child.name: child
        for child, is_dir, is_link in children
        if is_dir and not is_link
    }
    return [
        ((*rel, name), folders[name]) for name in reversed(dirnames) if name in folders
    ]


# --- groupby ----------------------------------------------------------

#: What `groupby` reads from a name besides its entities
_GROUP_PARTS = ("datatype", "suffix", "extension")


def _group_keys(entities: tuple[object, ...]) -> tuple[str, ...]:
    """Check the entities of `groupby`."""
    for key in entities:
        if not isinstance(key, str) or not key.isidentifier() or key != key.lower():
            raise ValueError(
                f"groupby takes entity names (`sub`, `ses`, `task`...), not {key!r}"
            )
        if key == "kind":
            raise ValueError("groupby lists data files only: it cannot group by `kind`")
    if len(set(entities)) != len(entities):
        raise ValueError(f"an entity is given twice: {entities!r}")
    return tuple(entities)  # type: ignore[arg-type]


def _group_labels(path: Any, keys: tuple[str, ...]) -> tuple[str | None, ...]:  # noqa: ANN401
    """Return the labels of a data file (of its recording) for `keys`."""
    recording = path.recording
    return tuple(
        (getattr(recording, key) or None)
        if key in _GROUP_PARTS
        else recording._label(key)
        for key in keys
    )


def _group_order(labels: tuple[str | None, ...]) -> tuple:
    """Sort key of groups: `None` first, then by label."""
    return tuple((label is not None, label or "") for label in labels)


def _group_filter(keys: tuple[str, ...], labels: tuple[str | None, ...]) -> BidsFilter:
    """Return the filter of one group: its labels, `Missing` for `None`."""
    from brainfilter.conditions import Missing
    from brainfilter.filter import BidsFilter

    return BidsFilter(
        **{key: Missing if label is None else label for key, label in zip(keys, labels)}
    )
