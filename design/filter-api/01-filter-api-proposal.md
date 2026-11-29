# brainfilter: the filter API, explained, and a proposal to extend it

Status: explainer first, proposal second. Nothing here is implemented.
"Today" outputs were run on `main` (8f868a7). "Proposed" outputs are by design, not run.

## 0. Words used here

- **Data file**: a file under `sub-*/` that holds a recording or a table of its own
  (`sub-01_T1w.nii.gz`, `sub-01_task-rest_events.tsv`).
- **Recording**: a data file that is the measurement itself (an image, a MEG file). A recording
  that is a directory (`*_meg.ds/`, `*.ome.zarr/`) is still one recording.
- **Metadata file**: a file that only describes data files: a JSON **sidecar**
  (`sub-01_T1w.json`), a `.bval`/`.bvec`.
- **Inherited sidecar**: a sidecar higher in the tree, with fewer entities in its name, that
  applies to every data file below that it matches (`task-rest_bold.json` at the root).
- **Companion**: a data file that describes a recording (`events.tsv`, `physio.tsv.gz`,
  `scans.tsv`, `sessions.tsv`, a photo). It has its own suffix.
- **Dataset files**: `dataset_description.json`, `participants.tsv`, `README`, ...
- **Associated files** of a data file: its sidecars, its companions, and the dataset files.

The listing `L` used in every example (9 paths):

```
dataset_description.json      participants.tsv      task-rest_bold.json
sub-01/anat/sub-01_T1w.nii.gz                       sub-01/anat/sub-01_T1w.json
sub-01/func/sub-01_task-rest_bold.nii.gz            sub-01/func/sub-01_task-rest_events.tsv
sub-02/anat/sub-02_T1w.nii.gz                       sub-02/anat/sub-02_T1w.json
```

## 1. What brainfilter does today

`BidsFilter(...).select(L)` does two things in one call. It picks the data files that pass the
filter. Then it adds everything associated with them. The result is meant to be a usable
BIDS subset. The filter keywords are applied to data files only.

| filter | `select(L)` today | what happened |
|---|---|---|
| `extension=".nii.gz"` | all 9 files | 3 images, plus their sidecars, the events table, the dataset files |
| `extension=".json"` | `dataset_description.json`, `participants.tsv` | no data file ends in `.json`, so no sidecar is returned at all |
| `suffix="bold"` | bold image, `task-rest_bold.json`, events table, 2 dataset files | events is a companion of the kept image |
| `sub="02"` | `sub-02` image and sidecar, 2 dataset files | |
| `suffix="events"` | events table, 2 dataset files | |
| `task="rest"` on `[dataset_description.json, sub-01/anat/sub-01_T1w.json]` | both files | a sidecar that describes nothing listed is judged leniently on its own name |

There are two single-path questions today, both without a listing and without I/O:

- `keep_data(path) -> bool` treats every path as a data file. Under `task="rest"` it says
  `False` for `participants.tsv`, and `True` for `task-rest_bold.json`.
- `keep_subject(label) -> bool`: `BidsFilter(sub="01").keep_subject("02")` is `False`.

`walk(root)` lists a dataset and returns what `select` returns. It does not list the subject
and session folders the filter rules out. Because sidecars follow data, it sometimes has to
go back and list a skipped folder, to learn whether a sidecar above it describes anything.

`path.sidecars`, `path.sidecar` (merged values) and `path.companions` already navigate from
one data file to its sidecars and companions. They use the same inheritance rules as `select`.

**The gap.** Today's `select` answers "give me a usable subset". It cannot answer "give me
the files that match this pattern" (second row). The single-path questions do not agree
with `select` for metadata. This is what the maintainer's four remarks point at.

## 2. What brainspresso needs, in plain words

1. **Harvest (download).** The user asks for recordings (subjects, sessions, tasks, ...).
   brainspresso has a listing of a remote store, up to about 190k paths. It must download the
   recordings, and also what makes them usable: sidecars, inherited sidecars, companions, the
   `scans`/`sessions` tables, the dataset files. Nothing can be read before it is downloaded.
   **Compost (delete)** needs the same set, on a local listing: what is in it is removed, or
   what is not in it is removed. It must be the exact same set as harvest.
2. **Roast (convert).** Roast writes files one recording at a time. Before writing a file, it
   asks: "is this name in the user's selection?" The file does not exist. There is no listing.
   It needs a yes or a no from the name alone. Today's brainspresso gets this wrong for
   sidecars: under `task="rest"` it writes `sub-01_T1w.json` and not the image.
3. **Remote walks.** Listing a folder on S3 or over HTTP costs one request. With `sub=1`,
   brainspresso wants to know that `sub-02/` cannot hold a wanted file, without listing it.
4. **Navigation.** From a data file, reach its metadata. `path.sidecar` and `path.companions`
   already do this. Nothing new is needed.

Needs 2 and 3 are questions about names. Need 1 is a pattern match followed by "and what
goes with it". We first tried to serve all three with one "keep" verdict per path. That forced
special rules for metadata (the "complete sidecar" rule of #69/#70, `shared=`, `partial=`).
The proposal below does not need them.

## 3. The model

**A filter is a pattern on BIDS names.** It is a glob that knows BIDS: it reads the entities,
suffix, extension and datatype of a path, and the subject and session of its folders. It
answers one question: *does this path match?* It applies the same test to every kind of
file. A sidecar is matched on its own name, like any other file. A file inside a directory
recording is matched on the recording's name, because BIDS treats that directory as one
file. A filter holds no dataset and does no association.

**Association is a separate relation between files.** "This sidecar applies to that image"
is BIDS inheritance. It does not depend on any filter. brainfilter already has it for one
path (`path.sidecars`, `path.companions`). The proposal adds the same relation for a whole
listing, with no I/O. A "usable subset" is then an explicit composition: match, then add the
associated files. A filter is **not** a subset builder and **not** a validator. It gives no
promise that its result is valid BIDS; the composition is what serves that purpose.

## 4. The proposed operations

Four operations on a filter, one function for association.

### 4.1 `f.matches(path) -> bool | None` (replaces `keep_data`)

One path, no listing, no I/O. `True`: the name passes every condition. `False`: it fails one.
`None`: the name passes, but the filter also has a condition on sidecar values
(`RepetitionTime=2`) or on `participants.tsv`, which a name cannot answer. A filter without
such conditions never returns `None`. In `f & g`, `f | g`, `~f`, `None` combines as
"unknown" (as `keep_data` does internally today). A filter on an entity the name does not
have fails, as today (`task="rest"` does not match `sub-01_T1w.*`).

```python
f = BidsFilter(task="rest")
f.matches("sub-01/func/sub-01_task-rest_bold.nii.gz")   # True   (today keep_data: True)
f.matches("task-rest_bold.json")                        # True   (same rule for every file)
f.matches("sub-01/anat/sub-01_T1w.json")                # False
f.matches("participants.tsv")                           # False  (no task; BidsFilter() matches it)
BidsFilter(sub="01", RepetitionTime=2).matches("sub-01/func/sub-01_task-rest_bold.nii.gz")  # None
```

### 4.2 `f.could_match(prefix) -> bool` (replaces `keep_subject`, `_holds`, and #71)

`prefix` is a folder (`sub-02`, `sub-01/anat`), optionally followed by the start of a file
name made of whole `key-label` pairs. `False` means: no path that starts with this prefix can
match, so skip it. `True` means "cannot rule it out", never "everything matches".

```python
BidsFilter(sub="01").could_match("sub-02")             # False  (today keep_subject("02"): False)
BidsFilter(datatype="func").could_match("sub-01/anat") # False  (today: no public way to ask)
BidsFilter(task="rest").could_match("sub-01/anat")     # True   (a name is needed to tell)
```

brainspresso only ever tests its three-valued claim verdict against `False` (checked in
`roast/policy.py`, `bids/keys.py`), so a boolean is enough.

### 4.3 `f.select(paths) -> list` : exactly the paths that match

The paths of the listing for which `matches` is `True`. A `None` is settled by reading the
sidecars or `participants.tsv`, with the same input requirements as today.

| filter | today | proposed |
|---|---|---|
| `extension=".nii.gz"` | all 9 | the 3 images |
| `extension=".json"` | 2 dataset files | `dataset_description.json`, `task-rest_bold.json`, the 2 `T1w.json` |
| `suffix="bold"` | 5 files | `task-rest_bold.json`, the bold image |
| `sub="02"` | 4 files | `sub-02` image and sidecar |
| `BidsFilter()` | all 9 | all 9 |

`include` and `exclude` become ordinary conditions on the path: "must match" and "must not
match". `exclude` stops being a last pass with rules of its own, and `~` works with it.
Unchanged: `folders=`, hidden files and `.bidsignore` still decide which part of the tree a
filter looks at.

### 4.4 `associated(paths, listing, kinds=...)` : what goes with these files

A function, not a filter method. For each data file in `paths`, it finds in `listing`:
`"sidecars"` (its JSON sidecars, inherited ones included), `"companions"` (events, bval,
physio, ... and their sidecars), `"tables"` (`scans.tsv` for a recording, `sessions.tsv` for
any file of the subject), `"dataset"` (the dataset files). Names only, no I/O. Given path
objects and no listing, it navigates with `path.sidecars` and `path.companions` instead.
Invariant to test: for one path, it equals `path.sidecars + path.companions` plus the dataset files.

```python
f = BidsFilter(suffix="bold", extension=".nii.gz")
hits = f.select(L)                  # ['sub-01/func/sub-01_task-rest_bold.nii.gz']
associated(hits, L)                 # dataset_description.json, participants.tsv,
                                    # task-rest_bold.json, sub-01/func/sub-01_task-rest_events.tsv
associated(hits, L, kinds={"sidecars"})   # ['task-rest_bold.json']
f.select(L, associated=True)        # hits + associated(hits, L): the 5 files select returns today
```

### 4.5 `f.walk(root, associated=False)` and `ds.filter(...)`

`walk` lists and returns the matching files. It skips every folder for which `could_match`
is `False`, at every level (subject, session, datatype, optional folders). A filter for
`.nii.gz` files no longer needs a second pass for sidecars. With `associated=True` it adds
the associated files. They always sit in the folders above a matched file, which the walk
has listed anyway. One existing guard stays (a photo with an `acq` label).

### 4.6 Options weighed for association

- **A. Free function plus a keyword on `select`/`walk`** (above). Association is usable with
  no filter, with a hand-made list, or with a second filter applied after it
  (`BidsFilter(exclude="*_events.tsv").select(...)`). Recommended.
- **B. A result object**: `ds.filter(...).with_associated()`. Reads well. But the result must
  carry the whole listing, become a new public type, and exist in sync and async forms.
- **C. Keep it implicit** (today). One call for the common download case. But the pattern
  question cannot be asked, and the single-path questions need special metadata rules.

**Directory recordings** stay one item in both layers. A file inside `*_meg.ds/` matches
when the directory's name matches, and `include`/`exclude` see the directory's path. This is
PR #80's rule; in the new model it follows from "a recording is one item".

## 5. The four use cases in the proposed API

```python
# 1. Harvest and compost: one set, computed the same way on a remote or a local listing
f = BidsFilter(sub=[1, 2], task="rest", suffix="bold", metadata=False)   # see decision 1
wanted = f.select(listing, associated=True)        # recordings + everything to use them
to_delete = sorted(set(local_listing) - set(f.select(local_listing, associated=True)))

# 2. Roast: a yes/no for a name that does not exist yet
image = "sub-01/anat/sub-01_T1w.nii.gz"
if f.matches(image):               # False under task="rest"
    write(image); write("sub-01/anat/sub-01_T1w.json")   # the sidecar follows its image
# a shared file (root task-rest_bold.json): written if roast writes a recording it applies to
shared = any(names.applies_to(meta, r) for r in recordings_written)

# 3. Remote walks
if not f.could_match("sub-02"):    # no LIST request for sub-02/
    continue

# 4. Navigation (unchanged)
path.sidecar["RepetitionTime"]; path.companions
```

The roast `task=` problem disappears without any filter rule. Roast knows which image a
sidecar is written for. So it asks about the image, once, and writes or skips the whole
group. That is a rule of the caller, written in brainspresso. brainfilter never has to guess
which recording a sidecar "belongs to", so "complete names" (#69) are not needed.

## 6. Migration

Breaking changes for current users (pre-1.0, no PyPI release yet):

- `select`, `walk`, `awalk`, `ds.filter` return only matching files. Pass `associated=True`
  for today's result (differences below).
- A filter with `sub`, `task`, ... no longer returns dataset files on its own.
- Keywords now apply to metadata files too: `extension=".json"` returns sidecars.
- A sidecar that describes no listed data file is no longer kept "leniently" (last row of
  the table in section 1). It matches or it does not.
- `exclude` no longer removes associated files; filter the result of `associated` instead.
- `keep_data` becomes `matches` (and may return `None`); `keep_subject` becomes `could_match`.
- Docs: filter tutorials, `concepts/inheritance.md`, the module docstring's six rules.

Open PRs and issues:

| item | fate |
|---|---|
| #75 `names` (#64), #77 pickle/empty (#66, #67), #78 Windows/macOS CI (#68) | unaffected; merge |
| #80 directory recording under `exclude` (#73) | keep; small rework. Its sidecar-of-excluded-directory case moves to `associated` |
| #79 `sessions.tsv` follows (#72) | rework: the rule moves from `select` into the `"tables"` kind of `associated`. Its open question (is `sessions.tsv` in `path.companions`?) is settled by the invariant in 4.4 |
| #76 `rooted=` (#65) | rework: name-only `select` needs no root. The keyword moves to `associated` and to sidecar-value conditions |
| #81 fast `select` (#74) | rework: keep the string fast path of `parse_path` and the string-keyed scopes (used by `associated`). The early-drop code is no longer needed: a name-only `select` is one test per path |
| #70 `keep(path)` | close: replaced by `matches` |
| #71 `keep_under` | close: replaced by `could_match`. Its datatype-folder pruning lands with `walk` |
| #69 required entities per suffix | not needed by the filter; close, or keep under #8 (schema) |

Suggested order: (1) `matches` and `could_match`, additive; (2) `associated`, additive, with
the invariant test against `path.sidecars`/`path.companions`; (3) switch `select`/`walk` to
"exact match" and add `associated=`; (4) rebase #76, #79, #80, #81.

## 7. Decisions for the maintainer

1. **Does a filter with no `extension` range over all files, or over data files only?**
   (a) All files: `suffix="bold"` matches the image and `*_bold.json`, as a glob would. A new
   condition `metadata=False` (the existing `path.is_metadata` notion) asks for data files
   only. (b) Data files by default, metadata on request. *Recommended: (a).* It is the "no
   implicit filtering" reading; (b) brings back a hidden rule.
2. **Is association off by default?** (a) Off: `ds.filter(...)` returns matches;
   `associated=True` is explicit. (b) On, for continuity. *Recommended: (a)*, with option A
   of 4.6 as the surface. It follows from "if the filter asks for nifti files, why would it
   also walk json files".
3. **Does brainfilter ship the `"tables"` and `"dataset"` kinds, or only sidecars and
   companions?** This is the "is the idea to generate a consistent bids subset?" question.
   (a) Ship all four kinds, as named, optional kinds, with no validity promise. (b) Ship the
   two that `path.sidecars`/`path.companions` already define; brainspresso adds the rest.
   *Recommended: (a).* The rules are BIDS knowledge, and harvest and compost must agree on them.
4. **Names.** `matches` / `could_match` / `associated`, and no `__contains__` for now
   (`path in f` would silently turn `None` into `False`). Alternatives: `excludes(prefix)`
   for the inverse of `could_match`; `related` or `companions_of` for `associated`.
   *Recommended: as written.*
