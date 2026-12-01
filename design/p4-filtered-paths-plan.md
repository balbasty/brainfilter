# P4 (#87): filtered paths, implementation plan

Implemented in #97. This plan is by Fable (plan scope), based on `claude/feat/88-listing` at 968721b, which is now in `main`.
The maintainer accepted it on 2026-11-30, and answered the three questions at the end.
Spec: §5 of `filter-api-spec.md`.

Three facts drive the design:

- **bagof copies every slot.** bagof's `with_wrapped` is a `copy.copy` of all state slots, so a new slot is
  carried along exactly like `_mode`. `_key()` ignores slots, so equality and hashing are unchanged.
- **bagof calls the public listing methods.** bagof's own `glob`, `walk`, `copy`, `download_to` and
  `rmdir(recursive)` call the wrapper's public `iterdir()`/`walk()`. A filtered path must therefore
  never be handed to bagof or to the engine.
- **Write overrides must match bagof exactly.** `guard_members` wraps the first inherited definition
  of each write member, so every override must keep bagof's exact signature and its sync/async nature.

## 1. State

- **Module and slot:** add a new module, `brainfilter/_filtered.py`. Add a slot `_filt` to `BidsPath` and
  `AsyncBidsPath` only (not to `PureBidsPath`), and read it with `getattr(self, "_filt", None)`.
- **`_Filtered`** holds:
  - `filter: BidsFilter` (options baked in), `settings: _Settings` and `virtual: bool`;
  - `anchor` (a bare path) and `root` (a bare path, `None` until it is resolved);
  - `facts: _Walk | None`, `cache: _Cache | None`, and locks.

  Its `__reduce__` rebuilds the object from `(filter, virtual, anchor)`, so a pickled or deep-copied path
  starts with a fresh cache.
- **`BidsFilter._with_options(*, associated=None, folders=None, bidsignore=None) -> BidsFilter`**, in
  `filter.py`:
  - on a leaf: `BidsFilter(**{**dict(self._args), **given})`;
  - on a `_Combined`: rebuilt from the `_with_options` of each operand.

  Every leaf then agrees, so `_agreed_options` never raises, and repr and pickle stay correct. Option
  overrides never go through `f & BidsFilter(**options)`.
- **Public API**, in a `FilterStateMixin` shared by both families. Everything is synchronous:

  ```python
  BidsPathMixin.__init__(self, path, *, mode=None, filter=None, virtual=None, **kwargs)
  @property filter -> BidsFilter | None
  @property virtual -> bool
  def with_filter(self, f=_UNSET, /, *, virtual=None, associated=None, folders=None,
                  bidsignore=None, **conditions) -> Self
  def _bare(self) -> Self          # copy.copy with _filt = None
  ```

  - `with_filter(None)` returns `_bare()`.
  - Passing both `f` and `**conditions` combines them with AND.
  - On a filtered path, the new filter is `old._with_options(**opts) & new._with_options(**opts)`. It keeps
    the old anchor and the resolved root, and gets a new cache.
  - `virtual=None` inherits the current value (decision 2).
  - `BidsPath(p, filter=f)` is the same as `BidsPath(p).with_filter(f)`, and `BidsPath(filtered_path)` shares
    its `_filt`.
  - `in_family` across families calls `filt.for_family(cls)`: the same filter and `virtual`, the anchor
    converted to the other family, and a fresh cache.
- **No change** to `with_wrapped`, `_class_for`, `with_mode`, `/` or `parent`: the slot copy covers them.
  `__repr__` appends `filter=…, virtual=True`.
- **MRO:** `class BidsPath(FilteredMixin, TreeMixin, BidsPathMixin, Path)`, and the same with
  `AsyncFilteredMixin` for the async family.

## 2. Interception: method overrides on the mixin, not a wrapper driver

There is no wrapper driver, because bagof's adapters are private and bypass `iterdir` for `**`. Every
override starts with `if self._filt is None: return super()…`. Otherwise it works on `self._bare()` and
attaches `_filt` again to whatever it yields. Objects fresh from the engine get `p._filt = filt` assigned
directly, which keeps their `pathinfo` facts.

- **Listing methods:**
  - `iterdir`, `glob`, `rglob` and `walk` are overridden.
  - `subjects()`, `sessions()` and `values()` need no override, because they call `iterdir`.
  - On a filtered path, skip `_with_pending_dirs`/`_with_pending`: the filtered `iterdir` already merges the
    pending files.
- **Reads in virtual mode:**
  - `exists`, `is_file`, `is_dir` and `is_symlink` return `False` for a file that is not listed.
  - `stat`, `lstat`, `open` (in read modes), `read_bytes`, `read_text` and `download_to` raise
    `FileNotFoundError(ENOENT)`.
  - `pathinfo`, `wrapped` and `fs` are not virtualised; document this.
- **Members acting on a whole tree:**
  - `rmdir`, `move`, `move_into`, `rename`, `replace`, `copy`, `copy_into` and `download_to` go through
    `_bare()`.
  - `copy`, `copy_into` and `download_to` of a filtered *directory* raise `UnsupportedPathOperation` until
    P6.
  - In virtual mode, `rmdir(recursive=True)`, `move`, `rename` and `replace` of a directory raise
    `FilteredOutError`.
- **Navigation** (`_tree.py`: `_list_names`, `_sidecar_names` and `_has_description`, in both families):
  - list with `directory._bare().iterdir()`;
  - always probe a bare path for a `dataset_description.json`;
  - in virtual mode, keep only the names that are also in `filt.child_names(directory)` (`achild_names` when
    async).

  The paths returned are derived from `self`, so they keep the filter.
- **Transactions:** `_TransactionBase._target` returns `…_bare().with_mode("w")`.

## 3. Engine (`filter.py`)

- **`_list(directory, pending) -> list[(child, is_dir, is_link)]`** replaces `_walk_tree`. It is the sync
  twin of `_alist`: one walk built on `iterdir` for both families, with the same request counts, and it can
  take a listing made beforehand. Keep the names `_lists_whole`, `_listed_whole` and `_descend`, because
  tests patch them.
- **`_verdict(f, settings, rel, state) -> bool | None`** is extracted from `_Selection.__init__`
  (`_considered` plus `_judge`/`_evaluate`).
- **`_stream(filt, top, *, known=None, descend=None)`** and `_astream` walk top-down:
  - folders are pruned by `_descend`, using `_lists_whole`/`_listed_whole`;
  - they yield the folders that are visible, and the files whose `_verdict` is `True`;
  - below a folder listed whole, the folders come from the parents of its files.
- **`_selected(filt, known=None) -> _Cache`** and `_aselected` take the body of today's `_walk`/`_awalk`.
  They also record `dirs` (every folder `_descend` accepted, plus the ancestors of each file) and `contents`.
- **Which mode applies:** the cache mode applies when `settings.associated`, or `virtual`, or
  `f._reads_sidecars`; otherwise listings stream.

| method | streaming | cache mode |
|---|---|---|
| `iterdir` | `_list(bare)`; folders by `_descend`, files by `_verdict` | children from the cache, no I/O |
| `rglob(p)` | `glob("**/" + p)` | same |
| `glob(p)` | `_stream` with a `descend` predicate built from the pattern | cached entries that match the pattern |
| `walk` | one directory at a time (async too), so pruning `dirnames` in place works | triples from the cache |

- **Glob matching:** use our own matcher, `_glob_match(parts, segments, is_dir)`, with `fnmatch` per segment.
  - `**` stands for zero or more folders, and a trailing `/` matches folders only.
  - A bad pattern raises, as in pathlib.

  The reason: Python 3.10 has no `full_match`, and bagof's translator is private.
- **Order:** listings yield in listing order when streaming, and sorted in cache mode.
- **`walk(top_down=False)`:** collect the top-down results, then yield them reversed.
- **Symlinks:** `follow_symlinks=True` and `recurse_symlinks=True` raise `NotImplementedError`.
- **A folder the filter rules out:** listing it yields nothing; in virtual mode it raises `FileNotFoundError`.
- **In a block:** filtered listings see the block's pending files. Update the docstring in `transaction.py`.

## 4. Dataset root

- **When:** `filt.prepare() -> known` (`aprepare` when async) runs once, under the build lock, on the first
  listing or the first virtual access. `with_filter` itself does no I/O.
- **How:**
  1. `_list(anchor)` makes one `ls`, which is handed to the engine as `known`, so the request counts of P5
     do not change.
  2. The root is the anchor if it holds a `dataset_description.json` or is a `derivatives/<pipeline>/`
     folder. Otherwise, probe its ancestors with `_has_description`, nearest first. If none has one, the
     root is the anchor.
  3. Facts (`.bidsignore`, the subject sets from `participants.tsv`) come from that listing when the root
     is the anchor, and from a read attempt otherwise.
- **Names** are judged as `_relative(_lexical(path), root)`.
- **Anchor in an optional folder:** if the anchor lies in an optional top-level folder of the root, that
  folder is added to `folders` (decision 3).
- **Paths outside the root's subtree:** they are not filtered in non-virtual mode. In virtual mode, only
  the root's ancestors exist.
- **`kind` and `datatype`** keep the guess from the name. Open a follow-up issue about real root detection
  for these two synchronous properties.

## 5. Cache

- **`_Cache`** holds `found: dict[rel, path]`, `dirs`, `kept: set`, `contents` and `stale`. It lives on
  `_Filtered`, so every path derived from the same filtered path shares it. Cached path objects are shared;
  callers with another mode get `with_mode` copies.
- **Thread and task safety:**
  - A `threading.Lock` protects changes to its fields.
  - Builds run one at a time: a `threading.Lock` for the sync family, and for the async family one
    `asyncio.Lock` per event loop, kept in a `WeakKeyDictionary`.
  - A build installs its result only if no change was noted while it ran.
  - Never await while holding a lock.
- **Invalidation:**
  - `transaction.changed(path=None, member=None, target=None)` notifies the listeners in a `WeakSet`
    (registered with `transaction.listen(filt)`). `_mode._guard`, `write_file` and `awrite_file` pass their
    arguments to it.
  - A file written or removed under the root updates `found`, drops its `contents` entry and marks the
    selection dirty; it is recomputed in memory.
  - Any directory-level operation marks the cache `stale`, so the next listing walks again.
- **An open block in this context** (`active_for(root)`) is applied on top of the cache, never stored in it.
  The selection is computed over the cached listing plus `pending_tree(root)`, and the facts and contents of
  the files the block holds are read through the block.
- **External changes** are not seen. Document that calling `with_filter` again gives a fresh cache.

## 6. Writes in virtual mode

- **`class FilteredOutError(PermissionError)`** is defined in `_mode.py`, exported again by `bidspath.py` and
  by `brainfilter/__init__.py` (`__all__`), and listed in `docs/api/transactions.md`.
- **`require_listable(path, verb)`** (and `arequire_listable`) is called:
  - in `_guard` after `require_writable` (coroutine members await it);
  - in `_ContentMixin._change` and `_AsyncContentMixin._change`, before the file is loaded.

  A target is checked only when it is a virtual path itself, so copying out of a virtual dataset still works.
- **`filt.would_list(rel, is_dir)`:**
  - A folder uses the cheap rule.
  - A file counts if it is in `kept`, or if its `_verdict` is `True`.
  - Otherwise, when association or a `None` verdict could decide, it counts if
    `rel in _Selection(found ∪ {rel})`. This is memoised per cache version. A new JSON file counts with empty
    content.
- **The sync `staged()` on an async path** uses the built cache, or the name alone if there is no cache yet.

## 7. What P4 leaves for P6

- `_listed_files()` / `_alisted_files()`: the files of `rglob("*")`, with their facts.
- `_bare()`.
- The `copy`/`copy_into`/`download_to` overrides, whose directory branch P6 fills in.
- `filter._gather` and `_CONCURRENCY`.

## 8. Migration

- **Delete** `TreeMixin.filter`, `AsyncTreeMixin.filter`, `_make_filter`, `_FILTER_OPTIONS`, `_walk` and
  `_awalk`.
- **Update the test helpers:** in `tests/conftest.py`, `walk`/`awalk` become
  `sorted(files of in_family(root, …).with_filter(f, **options).rglob("*"))`. This covers 13 test files.
- **Update direct calls:**
  - `test_listings.py` (10), `test_block_walk.py` (9), `test_association.py` (8) and
    `test_filter_combine.py` (2);
  - the docstrings and error messages in `filter.py` (7), `transaction.py` and `_tree.py`;
  - `test_public_api.py`.
- **Update the docs:**
  - `README.md`, `docs/index.md` and `getting-started/first-steps.md`;
  - `tutorials/filter-local.md`, `filter-remote.md`, `associated-files.md`, `async.md` and `edit-dataset.md`;
  - `concepts/modes-and-transactions.md` and `concepts/associated-files.md`;
  - a new "Filtered paths" section in `concepts/paths-and-backends.md`.

## 9. Tests

New files: `tests/test_filtered_paths.py` and `tests/test_filtered_virtual.py`, each run sync, async and
natively async.

- **The spec:** the §5 table, cell by cell, in both modes.
- **Property:** the files of `rglob("*")` equal `f.select(listing, root=ds)`, on random datasets, with and
  without `associated`, from the root and from a subfolder.
- **Glob oracle:** `with_filter(folders=all, bidsignore=False).glob(p)` equals `ds.glob(p)` for a table of
  patterns.
- **`walk`:** pruning, and `top_down=False`.
- **Propagation:** `/`, `parent`, `with_mode`, the dispatch to file classes, pickling, equality and hashing,
  `f & g`, conflicting options, and `with_filter(None)`.
- **Navigation:** with `with_filter(kind="data")` a data file's `.sidecar` is read; in virtual mode it is not.
- **Virtual writes:** to files that are listed, that would be listed, that are only associated, and that are
  not listed, and to folders; inside and outside `with ds:`; then the commit.
- **Cache:**
  - a write followed by a listing makes no new listing call (counted);
  - an operation on a directory makes the next listing walk again;
  - a write from another thread is seen;
  - an external change is not seen;
  - a new `with_filter` gets a fresh cache.
- **Root:** an anchor below the root, a dataset with no description, and a pipeline folder.
- **Request counts** (`test_listing_requests.py`):
  - the existing counts stay the same;
  - `iterdir` and `subjects()` cost 1 `ls`;
  - a second listing from the cache costs nothing.

## 10. Commits

1. `_list` replaces `_walk_tree`, and `_verdict` is extracted. No change in behaviour.
2. `BidsFilter._with_options`.
3. State: the slot, `_Filtered`, `with_filter`/`filter`/`virtual`, repr, pickling and `in_family`. Remove the
   `filter()` methods; the test helpers call the engine directly for now.
4. `prepare`, `_stream`, the streaming `iterdir`/`glob`/`rglob`/`walk`, and `subjects`/`sessions`.
5. The cache, `_selected`, the listeners, and the block applied on top of the cache.
6. Navigation through bare paths in non-virtual mode, and the members acting on a whole tree.
7. Virtual reads, `FilteredOutError`, virtual writes, and `_target` in transactions.
8. A review of async parity, and the request-count tests.
9. Docs and tutorials.

## Risks

- **A filtered path leaks into bagof or the engine.** Add a test fixture that fails if `iterdir` is entered
  on a filtered path from inside bagof (a stack check).
- **Our glob matcher diverges from pathlib.** Covered by the oracle test.
- **`would_list` costs O(N) for files that are only associated.** Memoise it, and extend `test_select_speed`.
- **Notifications from another thread reach an async cache.** Only change it under the lock, and never await
  while holding the lock.
- **A guarded override drifts from bagof's signature.** Add a test comparing `inspect.signature` with bagof's.

## Maintainer decisions (2026-11-30)

1. "`rglob` stays exact" means its *files* are exact. Folders follow the cheap rule in
   `rglob`/`glob`/`walk`, as in `iterdir`. Yes.
2. `virtual=None` inherits the current value on a chained `with_filter`, so a virtual view is never widened
   by accident. This changes the spec's default. Yes.
3. A `derivatives/<pipeline>/` folder without a description counts as a root. An anchor inside an optional
   folder (`code/`, …) implicitly requests that folder. Yes.
