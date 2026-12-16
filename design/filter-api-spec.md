# Filter API: specification

Status: **implemented** (2026-12-01). It was agreed with the maintainer on 2026-11-30, and supersedes the draft
notes of PR #82. Later decisions are recorded in place, with their dates.

The phases were tracked in #91:

| phase | PR |
|---|---|
| P1 | #92 |
| P2 | #93 |
| P3 | #94 |
| P4 | #97 |
| P5 | #95 |
| P6 | #98 |
| plain-string globs | #99 |
| P7 (openneurofs) | neuroscales/openneurofs#2 |
| P8 (brainspresso) | brainspresso/brainspresso#66 |

The plan for P4 is `p4-filtered-paths-plan.md`. The plan for P8 is in brainspresso, at
`docs/design/p8-brainfilter-migration.md`.

The open follow-ups are #100, #96, #90 and #8.

## 0. Principles

1. **`BidsFilter` is a pattern.** It tests BIDS names and does no I/O.
2. **Paths do the I/O.** A path can carry a filter, as it carries `mode`. Every path method keeps
   the pathlib name and signature.
3. **Matching and association are separate.** A file is listed when its own name matches.
   Association adds related files. It never removes a file.
4. **Storage is the job of bagof-paths and fsspec.** brainfilter contains no S3, HTTP or OpenNeuro
   code.
5. **Policy stays with the caller.** In brainspresso, that means its download manager, locks,
   manifests, `exclude_sub`, fingerprints, and the roast rule that a sidecar is written with its
   image.

## 1. Kinds of files

Every file has exactly one kind, `PureBidsPath.kind`:

| kind | files |
|---|---|
| `data` | Recordings. This includes every file inside a directory recording (`*_meg.ds/`, `*.ome.zarr/`) and every part of a multi-file recording (BrainVision `.vhdr`/`.vmrk`/`.eeg`). `m0scan`, `magnitude*`, `phasediff` and `sbref` are data. |
| `companion` | The schema's `associations` that are not images: events, physio, stim, channels, electrodes, coordsystem, aslcontext, `.bval`, `.bvec`, and so on. Also the companions the schema does not list: photo, headshape, markers, and so on. |
| `sidecar` | Every `.json` file that describes another file, including `events.json`, `participants.json`, and the JSON of the `scans` and `sessions` tables. |
| `table` | `participants.tsv`, `samples.tsv`, `*_sessions.tsv`, `*_scans.tsv`, `phenotype/*.tsv`. |
| `dataset` | `dataset_description.json`, `README*`, `CHANGES`, `LICENSE`, `CITATION.cff`. |
| `other` | Everything else: unknown files, `code/`, `stimuli/`, and so on. |

A nested dataset (`derivatives/x/` with its own `dataset_description.json`) follows the same rules
from its own root.

## 2. `PureBidsPath`: lexical knowledge

This section replaces a public `brainfilter.names` module.

- **Fix:** a file inside a directory recording gets the recording's entities, suffix and datatype.
  Today it gets none.
- **New:**
  - `p.kind`;
  - `p.recording`: the directory recording that `p` lies in, or `p` itself;
  - `meta.applies_to(data)`: BIDS inheritance between two names.
- **Kept:** `p.is_metadata`, which becomes `p.kind in {"sidecar", "companion"}`.
- **Where the dataset root is (decided 2026-11-30):**
  - A relative path is relative to the dataset root, by contract.
  - On an absolute or store path, a `PureBidsPath` guesses the root: the parent of the first
    `sub-<label>` folder, extended through an enclosing `derivatives/<pipeline>/`.
  - With no `sub-` folder, the file is judged by its own name, as a top-level file.
  - A concrete `BidsPath` uses the cached root detection instead (the nearest ancestor with a
    `dataset_description.json`).
- `*_blood.tsv`, `*_beh.tsv` and `*_motion.tsv` are `data`.

## 3. `BidsFilter`

**Conditions.** A condition is a test on one name. Conditions combine with `&`, `|`, `~` and
`Not`.

- The entity, sidecar-value and `participants` conditions are unchanged.
- **New:** `kind=`. Examples: `kind="data"`, `kind={"data", "companion"}`, `kind=Not("sidecar")`.
- `include=` and `exclude=` become ordinary conditions on the path relative to the root. A
  directory recording is matched on its own path (from PR #80).
- A filter ranges over every kind of file by default, as a glob does: `suffix="bold"` matches the
  image and `*_bold.json`.
- An empty collection is no filter, and `Not` of an empty collection keeps nothing. This is
  documented (PR #77).
- **Plain strings** (decided 2026-12-01):
  - On BIDS names (entity labels, `suffix`, `datatype`, `extension`, `kind`, `include`/`exclude`) a plain
    string is a glob (`sub="0*"`). BIDS labels are alphanumeric, so `*`, `?` and `[` are never ambiguous there.
  - On sidecar and `participants` values, a plain string is literal: free text from DICOM headers contains
    these characters (Siemens `SequenceName="*tfl3d1_16ns"`, `SeriesDescription="T1 [ND]"`). `Glob(...)` and
    `Regex(...)` are the explicit opt-in there.
- `exclude` protects no file. `exclude="*.json"` also drops `dataset_description.json`;
  `associated={"dataset"}` brings it back.
- **Sidecar-value conditions** (decided 2026-11-30):
  - A file's values are those of the JSON sidecars that apply to it, the nearest first.
  - A JSON file of kind `sidecar` or `companion` counts as its own nearest sidecar, so
    `RepetitionTime=2` matches the JSON files that set or inherit that value.
  - Other JSON files have no sidecar values and are never read as sidecars.
- **`participants` conditions:** a file with no subject sees every column as missing.

**Options.** These are defaults, which a filtered path or `select` may override:

- `associated=False | True | {kinds}`. `True` means every kind except `other`.
- `folders=` and `bidsignore=`, as today.
- In a combination, the current `_agreed_options` rule applies.

**Methods:**

| method | meaning |
|---|---|
| `f.matches(name) -> bool \| None` | Takes a string or path relative to the dataset root. Returns `None` when a sidecar-value or `participants` condition cannot be answered from the name. Replaces `keep_data`. |
| `f.could_match(prefix) -> bool` | Takes a folder, optionally followed by the start of a file name made of whole `key-label` pairs. `False` means nothing under it can match. `True` means maybe. Replaces `keep_subject` and the private `_holds`. |
| `f.select(paths, root=None, *, associated=…, folders=…, bidsignore=…)` | Returns the paths whose names match, plus their associated files. The listing root is a dataset root, and a nested `dataset_description.json` roots the tree below it. `root=` is needed only to read sidecars or `participants.tsv`. The result is sorted and has no duplicates. Absolute or `scheme://` items without `root=` raise `ValueError`. Without `associated` and without content conditions, `f.select(L) == [p for p in sorted(L) if not f._ignores(p) and f.matches(p)]`. |

**Ignored paths** (decided 2026-11-30):

- `matches` is a pure test of the name.
- Listings (`select`, walks, filtered paths) first drop the paths they ignore.
- The private `f._ignores(name, *, folders=None)` is the part of that rule that needs only the
  name: hidden files, and optional folders not requested with `folders=`.
- `.bidsignore` is applied by listings only, because it needs the file's content.
- `_ignores` may be made public later under the same name.

**Removed:** `walk`, `awalk`, `__call__`, `keep_data`, `keep_subject`. A filter pickles (PR #77).

## 4. Association

Association runs until nothing more is added. It starts from the matched files, and it adds only
files whose kind is in `associated`.

| from a matched … | it adds |
|---|---|
| any file but a sidecar | its JSON sidecars, at every level (inheritance) |
| `data` | its companions, found by inheritance where the schema allows; the data files of its group (`asl` → `m0scan`; `phasediff` → `magnitude1`/`magnitude2`; bold or dwi → `sbref`); the `scans.tsv` of its session; the `sessions.tsv` of its subject; `participants.tsv` |
| `companion`, or a `table` other than `participants.tsv` | the `sessions.tsv` of its subject. It does not add `scans.tsv`. |
| any file | the `dataset` files, when that kind is asked for |

**Invariants:**

- For one path, the association equals `p.sidecars + p.companions` plus the table above.
- A matched file is always listed.

Table rows are never trimmed.

Fieldmaps (`IntendedFor`, `B0FieldIdentifier`) are not associated for now. A separate issue tracks
this.

## 5. Filtered paths

```python
ds = BidsPath(url, filter=f)                        # constructor
ds = BidsPath(url).with_filter(f, virtual=False, associated=…, folders=…, bidsignore=…)
ds = BidsPath(url).with_filter(sub=1, kind="data")  # conditions as keywords
ds.filter       # the BidsFilter in effect (with overrides), or None
ds.virtual      # bool
```

**General rules:**

- Every derived path inherits the filter, as it inherits `mode`: `/`, `parent`, `iterdir`,
  `sidecars`, and so on.
- `with_filter(g)` on a filtered path gives `f & g`. `with_filter(None)` removes the filter.
- The filter is left out of equality and hashing. The repr shows it.
- Names are judged from the dataset root: the nearest ancestor with a `dataset_description.json`,
  else the path where `with_filter` was called.
- The current `ds.filter(...) -> list` becomes `ds.with_filter(...).rglob("*", type="file")`.

**Listing methods: `type=` and per-call `filter=`** (decided 2026-12-01):

- **`type=`:** `glob` and `rglob` take a keyword-only `type=None | "file" | "dir"`, as in `find -type`.
  - It works on any `BidsPath`, filtered or not.
  - Whether an entry is a file or a folder comes from the listing, never from a request per path.
  - Files held by a `with ds:` block, and files inside a directory recording, count as files.
  - Symbolic links follow pathlib's `is_file()`/`is_dir()`.
  - On a filtered path, `type="dir"` follows the cheap folder rule, so a folder may turn out empty.
  - Recursion comes from the pattern (`**`) or from `rglob`, never from a default.
  - No `files()`/`dirs()` methods are added.
- **Per-call `filter=`:** `iterdir`, `glob`, `rglob`, `walk`, `subjects()` and `sessions()` take a keyword-only
  `filter=`; `copy`/`copy_into` get it in P6.
  - `p.method(..., filter=g)` is `p.with_filter(g).method(...)`: the path's filter `&` `g`.
  - Options that `g` sets explicitly override the path's options for that call, without raising a conflict.
  - `virtual` comes from the path.
  - Each such call builds a temporary view and does not reuse the path's cache, so for repeated listings,
    use `with_filter`.
- **Filter values:** wherever `filter=` is accepted (including `BidsPath(..., filter=)`), it takes a `BidsFilter`, a
  mapping read as `BidsFilter(**mapping)`, or `None`.

**What the filter affects:**

| | `virtual=False` (selection) | `virtual=True` (virtual dataset) |
|---|---|---|
| **Listing:** `iterdir`, `glob`, `rglob`, `walk`, `copy` of a folder, `subjects()`, `sessions()` | filtered | filtered |
| **Direct access:** `/`, `exists`, `stat`, `open`, `read_*` | the whole store | an unlisted file does not exist (`FileNotFoundError`) |
| **BIDS navigation:** `sidecar(s)`, `companion(s)`, `fieldmaps` | the whole store | listed files only |
| **Writes** | unchanged | writing a file that would not be listed raises `FilteredOutError` (a `PermissionError`); writing a file that would be listed is allowed |

**Listings:**

- **Folders:** a folder is listed unless `could_match` is `False` (the cheap rule), so it may turn
  out empty. `rglob` and `copy` stay exact. `copy` creates only the folders of the files it copies.
- **Without `associated`:** listings stream, and they prune with `could_match`.
- **With `associated` or `virtual=True`:**
  - One pass computes the selection under the dataset root. It prunes with `could_match`, and lists
    a folder recursively once nothing more can be pruned below it, if the store can do so.
  - The selection is cached on the filtered root and shared by the paths derived from it.
  - Writes made through those paths update the cache. A new `with_filter(...)` gives a new cache.

**`copy` of a filtered folder** (sync, and async on `AsyncBidsPath`):

- It copies the files that `rglob("*")` lists, keeping their relative paths, across stores.
- It copies directory recordings whole.
- It copies concurrently.
- It keeps the bagof-paths signature and the pathlib behaviour, so existing files are overwritten.

## 6. `openneurofs` (separate repository)

- **URL:** `openneuro://<dataset>[@<tag>|@draft]/<path>`.
  - The tag sits at the dataset level only: `ds000117@1.0.6` acts as the bucket
    (`bucketed=True`, `absolute=True`).
  - With no tag, "latest" is resolved once, when the filesystem is created, and shows in the paths.
  - `tag=` as a storage option is an alternative. It is an error if it disagrees with the URL.
  - Staging is selected with `url=`.
- **Filesystem:**
  - fsspec `AsyncFileSystem` on aiohttp, registered through the `fsspec.specs` entry point.
    Read-only.
  - `_ls`: GraphQL `files(tree: <id>)`, with a cache from path to tree id.
  - `_find`: `recursive: true` on a subtree.
  - `_info`: size, type, urls, annexed, and the SHA256 from the annex key.
  - `_cat_file`: through the versioned S3 URL, with byte ranges.
- **Token:** `token=`, then `OPENNEURO_API_KEY`, then the keyring (`[auth]` extra).
- **Packaging:** brainfilter exposes it as `brainfilter[openneuro]`. brainspresso depends on it
  directly and keeps its S3 fallback for the latest snapshot.
- **To confirm on the live API:** the exact GraphQL field names.

## 7. Fate of the earlier work

| item | fate |
|---|---|
| PRs #77, #78 | merge |
| PR #80 / #73 | keep; rebase on `include`/`exclude` as conditions |
| PR #81 / #74 | keep the string fast path and the string-keyed scopes; rebase on the new `select`; the early drop becomes `could_match` |
| PR #79 / #72 | close; the rule moves into association (section 4) |
| PR #76 / #65 | close; the root rule becomes the default (section 3) |
| PR #75 / #64 | close; replaced by section 2 |
| #70, #71 | close; replaced by `matches` and `could_match` |
| #69 | park under #8 |
| PR #82 | close; superseded by this document |

## 8. Implementation plan

One PR per phase. P1, P6 and P7 run in parallel with the rest. P2, then P3, then P4.

| phase | content | tier |
|---|---|---|
| P1 | section 2 | Low-Effort Opus |
| P2 | section 3 | High-Effort Opus |
| P3 | section 4, with the invariant tests | High-Effort Opus, then Fable (review of the code only) |
| P4 | section 5: filtered paths, `virtual=`, the cache, transactions | Fable (plan only), then High-Effort Opus |
| P5 | pruning at every level, recursive listing where the store has one, rebase of #81 | High-Effort Opus |
| P6 | `copy` of filtered folders | Low-Effort Opus |
| P7 | the `openneurofs` repository | Low-Effort Opus |
| P8 | brainspresso migration (brainspresso/brainspresso#9) | High-Effort Opus |
