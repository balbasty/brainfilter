"""The read/write mode of a BIDS path, and the guard on its mutating members.

A path is read-only (`"r"`) unless it was built with `mode="w"` or
returned by `with_mode("w")`. The mode is held on the path object and
carried onto every path derived from it. It is a brainfilter rule, not a
filesystem permission: the wrapped driver object (`path.wrapped`) and the
backend's own handles (`path.fs`, `path.client`) reach the storage directly
and are not guarded.

The same members, on a writable path, refuse a raw write that an open
transaction would lose: to a JSON or TSV file below its root, to a
directory holding a file it holds, or a directory made where it holds a
file (see `transaction.refuse_raw_write`).
"""

from __future__ import annotations

import functools
import inspect
import os
from collections.abc import Callable
from typing import Any

from brainfilter._family import in_family
from brainfilter.transaction import (
    _unfiltered,
    changed,
    counted,
    refuse_raw_write,
    writing_file,
)

__all__ = [
    "MODES",
    "FilteredOutError",
    "ReadOnlyError",
    "arequire_listable",
    "check_mode",
    "guard_members",
    "is_read_only",
    "require_listable",
    "require_writable",
]

MODES = ("r", "w")

# The members of `bagof.paths.Path` and `AsyncPath` that change the
# filesystem, with what each is said to do in an error. `own`: the path
# itself is written or removed. `target`: the parameter that names a
# destination, refused when it is a read-only BIDS path.
_MEMBERS: dict[str, tuple[str, bool, str | None]] = {
    "write_text": ("write to", True, None),
    "write_bytes": ("write to", True, None),
    "open": ("open for writing", True, None),
    "touch": ("touch", True, None),
    "mkdir": ("create the directory", True, None),
    "unlink": ("remove", True, None),
    "rmdir": ("remove the directory", True, None),
    "rename": ("rename", True, "target"),
    "replace": ("rename", True, "target"),
    "symlink_to": ("make a symbolic link at", True, None),
    "hardlink_to": ("make a hard link at", True, None),
    "link_to": ("make a hard link at", False, "target"),
    "chmod": ("change the mode of", True, None),
    "lchmod": ("change the mode of", True, None),
    "staged": ("stage a new version of", True, None),
    "copy": ("copy onto", False, "target"),
    "copy_into": ("copy into", False, "target_dir"),
    "move": ("move", True, "target"),
    "move_into": ("move into", True, "target_dir"),
    "upload_from": ("upload to", True, None),
    "download_to": ("download to", False, "destination"),
}

# The characters of an `open()` mode that write.
_WRITING = frozenset("wax+")

# The errors of a member that acted on nothing: it changed nothing.
_NOTHING_DONE = (
    FileNotFoundError,
    FileExistsError,
    NotADirectoryError,
    IsADirectoryError,
)

# What each member's own path is: a folder (`True`), a file (`False`), or
# either (left out).
_IS_DIR = {
    "mkdir": True,
    "rmdir": True,
    "write_text": False,
    "write_bytes": False,
    "open": False,
    "unlink": False,
    "hardlink_to": False,
    "symlink_to": False,
}

# The members that move their path to their destination.
_MOVES = frozenset({"rename", "replace", "move", "move_into"})

# The members that may write a folder at their destination.
_TREES = frozenset(
    {
        "rename",
        "replace",
        "move",
        "move_into",
        "copy",
        "copy_into",
    }
)

# What a member does to its destination, said in the error of a raw write
# that a transaction refuses.
_ONTO = {
    "rename": "rename onto",
    "replace": "rename onto",
    "move": "move onto",
    "move_into": "move onto",
    "copy": "copy onto",
    "copy_into": "copy onto",
    "link_to": "make a hard link at",
    "download_to": "download to",
}

# The members that copy a filtered folder file by file (#89): on a
# filtered path, or one given `filter=`, the member itself checks each file
# a virtual destination is given and tells of each file it writes.
_COPIES = frozenset({"copy", "copy_into", "download_to"})

# The members whose destination is a directory, the path's name in it: a
# `download_to` destination may be either.
_INTO = frozenset({"copy_into", "move_into"})


class ReadOnlyError(PermissionError):
    """A write was asked of a read-only path.

    Paths are read-only by default. Build a writable one with
    `BidsPath(url, mode="w")`, or get one with `path.with_mode("w")`.
    """


class FilteredOutError(PermissionError):
    """A write was asked of a file that a virtual filtered path does not list.

    In virtual mode (`path.with_filter(f, virtual=True)`), a file the
    filter does not list does not exist, and writing one that it would not
    list is refused, so that the virtual dataset keeps what the filter
    selects. Writing a file it would list (a new data file the filter
    matches, a sidecar `associated=` brings) is allowed. Write it through a
    path that is not virtual (`path.with_filter(f)`, or without a filter)
    to write it anyway.
    """


def check_mode(mode: object) -> str:
    """Return `mode`, checked to be `"r"` or `"w"`."""
    if mode not in MODES:
        raise ValueError(
            f"invalid mode {mode!r}: a path is read-only (mode='r') or "
            "writable (mode='w')"
        )
    return mode  # type: ignore[return-value]


def is_read_only(path: object) -> bool:
    """Whether `path` is a BIDS path in read-only mode.

    Any other object (a string, a plain `bagof.paths.Path`) has no mode.
    """
    return getattr(path, "mode", None) == "r"


def require_writable(path: object, verb: str) -> None:
    """Raise `ReadOnlyError` if `path` is read-only; `verb` says what failed."""
    if is_read_only(path):
        raise ReadOnlyError(
            f"cannot {verb} {str(path)!r}: the path is read-only; get a "
            "writable path with path.with_mode('w'), or build it with "
            "mode='w'"
        )


def require_listable(
    path: object,
    verb: str,
    is_dir: bool | None = None,
    filt: Any = None,  # noqa: ANN401
) -> None:
    """Raise `FilteredOutError` if a virtual path would not list `path`.

    A path without a filter, or with a filter that is not virtual, is not
    checked. `is_dir` says whether `path` is a folder (`None`: as the
    listing knows it), which a listing shows by the cheap rule of
    `BidsFilter.could_match`. `verb` says what failed. With `filt` (the
    virtual filter of the path a member moves), `path` is checked against
    it when it lies in its dataset's tree, whatever filter it has.
    """
    if filt is None:
        filt = getattr(path, "_filt", None)
    else:
        filt.prepare()  # where its dataset's tree is
        if filt.parts(path) is None:
            return
    if filt is not None and filt.virtual and not filt.would_list(path, is_dir):
        raise _filtered_out(path, verb)


async def arequire_listable(
    path: object,
    verb: str,
    is_dir: bool | None = None,
    filt: Any = None,  # noqa: ANN401
) -> None:
    """Raise `FilteredOutError` if a virtual path would not list `path` (async)."""
    if filt is None:
        filt = getattr(path, "_filt", None)
    else:
        await filt.aprepare()
        if filt.parts(path) is None:
            return
    if filt is not None and filt.virtual and not (await filt.awould_list(path, is_dir)):
        raise _filtered_out(path, verb)


def _virtual(path: object) -> Any:  # noqa: ANN401
    """Return the filter of a virtual path, or `None`."""
    filt = getattr(path, "_filt", None)
    return filt if filt is not None and filt.virtual else None


def _folder_into(path: object, verb: str) -> FilteredOutError:
    return FilteredOutError(
        f"cannot {verb} the folder {str(path)!r} onto a virtual path: its "
        "files would not be checked against the filter; copy it with a "
        "filter (path.copy(target, filter=BidsFilter())), or write it "
        "through a path that is not virtual"
    )


def _filtered_out(path: object, verb: str) -> FilteredOutError:
    return FilteredOutError(
        f"cannot {verb} {str(path)!r}: the path is virtual, and its filter "
        "would not list it; write it through a path that is not virtual "
        "(path.with_filter(f), or path.with_filter(None)), or change the "
        "filter"
    )


def _inherited(owner: type, name: str) -> Callable | None:
    """Return the member `name` that `owner` inherits, or `None`."""
    for base in owner.__mro__[1:]:
        if name in base.__dict__:
            return base.__dict__[name]
    return None


def _guard(owner: type, name: str, real: Callable) -> Callable:
    """Return the guarded override of member `name` on class `owner`."""
    verb, own, target = _MEMBERS[name]
    signature = inspect.signature(real)

    def argument(args: tuple, kwargs: dict, parameter: str) -> object:
        try:
            bound = signature.bind(None, *args, **kwargs)
        except TypeError:
            # A bad call: the member raises its own error.
            return None
        bound.apply_defaults()
        return bound.arguments.get(parameter)

    def check(path: object, args: tuple, kwargs: dict) -> None:
        if name == "open":
            mode = argument(args, kwargs, "mode")
            if not (isinstance(mode, str) and _WRITING & set(mode)):
                return
        destination = None
        if own:
            require_writable(path, verb)
        if target is not None:
            destination = argument(args, kwargs, target)
            require_writable(destination, verb)
        if own:
            refuse_raw_write(path, name, verb)
        if destination is not None:
            for written in _destinations(name, path, destination):
                refuse_raw_write(written, name, _ONTO[name])

    # In virtual mode, the paths a member writes must be ones the filter
    # would list: the path itself, and a destination that is virtual.
    def listable(path: object, args: tuple, kwargs: dict) -> tuple[list, bool]:
        """Return what a virtual filter must list, and if a folder goes in.

        `(path, is_dir, filt)` for each path the member writes: the path
        itself, each destination that is a virtual path, and, when a
        virtual path is moved, each destination in its dataset's tree
        (`filt`, its filter), whatever filter that one has. The flag says
        whether a destination is virtual, for a member that may write a
        folder there.
        """
        if name == "open" and not writes(args, kwargs):
            return [], False
        checked: list = []
        if own:
            checked.append((path, _IS_DIR.get(name), None))
        into = False
        if target is not None:
            destination = argument(args, kwargs, target)
            if destination is not None:
                moved = _virtual(path) if name in _MOVES else None
                for written in _destinations(name, path, destination):
                    if _virtual(written) is not None:
                        checked.append((written, None, None))
                        into = True
                    elif moved is not None:
                        checked.append((written, None, moved))
        return checked, into and name in _TREES

    # A member that writes, once called (or refused part way), may have
    # changed what a listing gives: what was remembered from one is
    # dropped (see `transaction.changed`). `open` for reading does not.
    def writes(args: tuple, kwargs: dict) -> bool:
        if name != "open":
            return True
        mode = argument(args, kwargs, "mode")
        return isinstance(mode, str) and bool(_WRITING & set(mode))

    # It is told with what was changed, and how (see `transaction.changed`):
    # the member, the path and the destination when it returned, the path
    # and the destination alone when it raised.
    # The listeners are told of the destinations as paths of the family
    # (a string or a `pathlib` path is placed too), and not of a member
    # that raised for want of what it acts on, which changed nothing.
    def done(
        self: Any,  # noqa: ANN401
        args: tuple,
        kwargs: dict,
        error: BaseException | None,
    ) -> None:
        if not writes(args, kwargs):
            return
        if writing_file() or isinstance(error, _NOTHING_DONE):
            counted()
            return
        member = name if error is None else None
        destination = None if target is None else (argument(args, kwargs, target))
        written = (
            [] if destination is None else (_destinations(name, self, destination))
        )
        for each in written or [destination]:
            changed(self, member, each)

    # A filtered copy checks and tells of each file itself (see `_COPIES`).
    def filtered_copy(self: Any, kwargs: dict) -> bool:  # noqa: ANN401
        return name in _COPIES and (
            getattr(self, "_filt", None) is not None or kwargs.get("filter") is not None
        )

    if inspect.iscoroutinefunction(real):

        async def member(self: Any, *args, **kwargs) -> Any:  # noqa: ANN401
            check(self, args, kwargs)
            if filtered_copy(self, kwargs):
                return await getattr(super(owner, self), name)(*args, **kwargs)
            checked, into = listable(self, args, kwargs)
            for written, is_dir, filt in checked:
                await arequire_listable(written, verb, is_dir, filt)
            if into and await _unfiltered(self).is_dir():
                raise _folder_into(self, verb)
            try:
                result = await getattr(super(owner, self), name)(*args, **kwargs)
            except BaseException as error:
                done(self, args, kwargs, error)
                raise
            done(self, args, kwargs, None)
            return result
    else:

        def member(self: Any, *args, **kwargs) -> Any:  # noqa: ANN401
            check(self, args, kwargs)
            if filtered_copy(self, kwargs):
                return getattr(super(owner, self), name)(*args, **kwargs)
            checked, into = listable(self, args, kwargs)
            for written, is_dir, filt in checked:
                require_listable(written, verb, is_dir, filt)
            if into and _unfiltered(self).is_dir():
                raise _folder_into(self, verb)
            try:
                result = getattr(super(owner, self), name)(*args, **kwargs)
            except BaseException as error:
                done(self, args, kwargs, error)
                raise
            done(self, args, kwargs, None)
            return result

    return functools.wraps(real)(member)


def _destinations(name: str, path: Any, destination: object) -> list:  # noqa: ANN401
    """Return the paths that member `name` of `path` writes at `destination`.

    Each is a path of the family of `path`, so that its location can be
    told whatever `destination` is (a string, another path). One that
    cannot be built is left out: the member raises its own error for it.
    """
    try:
        family = getattr(type(path), "_root", type(path))
        written = in_family(destination, family)
        if name in _INTO:
            return [written / path.name]
        if (
            name == "download_to"
            and written.is_local()
            and os.path.isdir(os.fspath(written))
        ):
            # Into a directory (which is not changed), under the path's name.
            return [written / path.name]
        return [written]
    except Exception:
        return []


def guard_members(cls: type) -> type:
    """Guard the members of `cls` that change the filesystem (a decorator).

    Each refuses, with `ReadOnlyError`, to write to or remove a read-only
    path, and to write onto a read-only destination; with
    `FilteredOutError`, to write a path (or onto a destination) that a
    virtual filtered path would not list; and, with `RuntimeError`, a
    write that an open transaction would lose (see
    `transaction.refuse_raw_write`). A member the base class does not have
    is left out.
    """
    for name in _MEMBERS:
        real = _inherited(cls, name)
        if real is not None and name not in cls.__dict__:
            setattr(cls, name, _guard(cls, name, real))
    return cls
