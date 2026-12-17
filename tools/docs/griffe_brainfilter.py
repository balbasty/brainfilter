"""A griffe extension for the API reference of brainfilter.

The reference is built from the source (static analysis), which differs from
what Python sees at run time in two ways that this extension corrects:

* Members declared under `if TYPE_CHECKING:` (the stubs a mixin declares
  for the members its host class provides) do not exist at run time, but
  griffe records them, and with inherited members shown, a stub shadows the
  real member of a later base (`TreeMixin.suffix` would hide
  `BidsPathMixin.suffix`). They are removed.
* A docstring set at run time (`_filtered._with_doc`) is not in the
  source. A function that has none is given the one Python sees.

It is listed in `zensical.toml` (`extensions` of the python handler).
"""

from __future__ import annotations

import inspect
from typing import Any

import griffe


class BrainfilterDocs(griffe.Extension):
    """Make the static view of brainfilter's classes match the runtime one."""

    def on_class_members(self, *, cls: griffe.Class, **kwargs: Any) -> None:  # noqa: ANN401
        """Remove the members a class only declares for type checkers."""
        if not cls.path.startswith("brainfilter."):
            return
        for name, member in list(cls.members.items()):
            if not member.is_alias and not member.runtime:
                cls.del_member(name)

    def on_function_instance(
        self,
        *,
        func: griffe.Function,
        **kwargs: Any,  # noqa: ANN401
    ) -> None:
        """Give a function without a docstring the one set at run time."""
        if func.docstring is not None or not func.path.startswith("brainfilter."):
            return
        if func.parent is None or not func.parent.is_class:
            return
        try:
            owner = griffe.dynamic_import(func.parent.path)
        except ImportError:
            return
        doc = getattr(owner.__dict__.get(func.name), "__doc__", None)
        if doc:
            func.docstring = griffe.Docstring(
                inspect.cleandoc(doc),
                parent=func,
                lineno=func.lineno,
            )
