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

import copy
import threading
import weakref
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from typing_extensions import Self

    from brainfilter.filter import BidsFilter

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
        self, f: BidsFilter, virtual: bool, anchor: Any,  # noqa: ANN401
        root: Any = None,  # noqa: ANN401
    ) -> None:
        self.filter = f
        self.settings = f._settings()
        self.virtual = bool(virtual)
        self.anchor = anchor
        self.root = root
        self.facts: Any = None
        self.cache: Any = None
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
        return _Filtered(
            self.filter, self.virtual, in_family(self.anchor, cls), root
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
        f: BidsFilter | None = _UNSET,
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
            A `BidsFilter`, or `None` to remove the filter. With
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
            If `f` is not a `BidsFilter`, or is `None` with anything else.
        ValueError
            If the filters combined give an option two different values.
        """
        from brainfilter.filter import BidsFilter

        old = _filt(self)
        options = {
            "associated": associated, "folders": folders,
            "bidsignore": bidsignore,
        }
        if f is None:
            if conditions or virtual is not None or any(
                value is not None for value in options.values()
            ):
                raise TypeError(
                    "with_filter(None) removes the filter, and takes no "
                    "other argument"
                )
            return self._bare()
        if f is not _UNSET and not isinstance(f, BidsFilter):
            raise TypeError(
                f"with_filter() takes a BidsFilter or None, not "
                f"{type(f).__name__}; give conditions as keywords "
                "(with_filter(sub=1))"
            )
        new = None if f is _UNSET else f
        if conditions:
            given = BidsFilter(**conditions)
            new = given if new is None else new & given
        if old is None:
            new = BidsFilter() if new is None else new
            filt = _Filtered(
                new._with_options(**options), bool(virtual), self._bare()
            )
        else:
            combined = old.filter._with_options(**options)
            if new is not None:
                combined = combined & new._with_options(**options)
            filt = _Filtered(
                combined, old.virtual if virtual is None else virtual,
                old.anchor, old.root,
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
    """The members of `BidsPath` that a filter changes."""

    __slots__ = ()


class AsyncFilteredMixin(FilterStateMixin):
    """The members of `AsyncBidsPath` that a filter changes."""

    __slots__ = ()
