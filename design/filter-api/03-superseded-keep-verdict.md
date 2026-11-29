# U3 design note: `keep()`, `keep_under()` and the sidecar rule (brainfilter #69, #70, #71)
Status: proposal for the owner. **[OWNER]** = users will notice the behaviour; **[TECH]** = implementation choice.
Checked against brainfilter `origin/main` 8f868a7 and the BIDS 1.11.2 schema (bidsschematools 2.0.1).

## 0. Facts that shape the answers
- Rule 1 only matters for filters on something the sidecar's name *lacks*. A filter on an entity, datatype
  or suffix the name *has* already gives the same `False` under rule 2. So Q1 is the main case of rule 1.
- The schema cannot rescue it: `anat` suffixes allow `task` in 1.11.2, so `sub-01_T1w.json` does apply to a
  `sub-01_task-rest_T1w.nii.gz`. 87 of 174 `(datatype, suffix)` pairs require only `sub`; only `meg/meg` has
  more than one rule; 9 pairs have no `.json` rule (`photo` outside micr, `headshape`, `markers`,
  `aslcontext`, `asllabeling`).
- Today's rule 3 is inconsistent (measured): under `run=1`, `sub-01_T1w.json` is dropped with its image, but
  an orphan `sub-01_T2w.json` beside it is kept. A sidecars-only listing keeps its sidecars with a
  `dataset_description.json`, and none without one.
- Today `select` keeps `sub-01_T1w.json` under `acq="mprage"` and `sub-01_task-rest_bold.json` under `run=1`
  when a more specific sibling passes (measured). Dropping them would strip required metadata from kept data.

## 1. Answers
**Q1. Rule 1 against inheritance: the invariant gives way, in one named case. [OWNER]**
- `select()` has the listing, so it sees what a sidecar applies to: **inheritance always wins there**. A
  sidecar a kept data file inherits from is kept, complete name or not. Rule 1 never drops anything in `select`.
- `keep()` has no listing. Rule 1 is its presumption: *a complete sidecar describes the file it is named
  after* (the namesake). `keep()` returns the namesake's verdict, as the owner decided.
- They disagree exactly when the listing shows a complete sidecar is in fact shared (it applies to a data
  item other than its namesake). "Fail only on entities the name has" is rule 2 again and leaves the quirk.
- So the invariant is scoped (I1-I3), and `keep(path, shared=True)` judges every sidecar by rule 2 and
  holds it without exception (name for the maintainer).
- Why rule 1 as the default: complete names only exist inside a datatype folder with `sub`, where one
  sidecar per recording is the norm; the other default hands every writer `None` for its own sidecar.
  Risk to accept: a stream pre-filter on `keep()` under `run=1` loses a `sub-01_task-rest_bold.json` shared
  by runs. The alternative is the reverse default (`None`, rule 1 on request); both fix roast.

**Q2. Rule 3: global, with an opt-out; `select` does not guess. [OWNER]**
- New rule, replacing today's rules 2-3 for metadata: *a metadata file is kept iff it comes along with a
  kept data item of the listing*. An orphan is dropped, whatever the filter.
- Global, because (a) the result must not hold a `SIDECAR_WITHOUT_DATAFILE`; (b) `walk` always has the
  whole listing and `walk == select` is a tested invariant, so an opt-in keyword would split them; (c) it
  removes the lenient path behind the quirk (`task="nback"` keeps an orphan `sub-01_T1w.json` today).
- Visible changes: `BidsFilter().select(L)` no longer returns orphan sidecars (doc: "keeps every file of a
  *valid* dataset"); a sidecars-only listing returns no sidecar, with or without a description.
- `select` cannot tell a partial listing from a complete one: a heuristic ("any data file listed", "in its
  scope") fails on a page of an API listing. The caller says so: `select(paths, partial=True)` keeps an
  orphan `m` when `keep(m) is not False`. A sidecar that applies to a listed data item still follows it.
- [TECH] Bonus: the rule-3 half of `_Plan.unsure` goes away, so `walk` needs fewer extra LIST calls.

**Q3. Which filters rule 1 applies. [TECH], sound choices**
- Entities, datatype, suffix, folder subject/session: judged on the namesake, strictly, as for a data file.
- `extension=` and `include` filter the data item, whose extension and path are unknown: they contribute
  `None`, never `False` (`select` does not apply them to metadata that follows data). Sidecar-value and
  participants filters: `None`. `exclude` is matched on the sidecar's own path, as in `select`: `False`.
- A companion's sidecar (`*_events.json`, `*_physio.json`): its namesake is the companion file, so its
  verdict is `keep()` of that file: `True` under `suffix="events"`, `None` under `suffix="bold"` (may follow
  a recording), `False` when an entity it has fails. Not the verdict of the recording.

**Q4. Scope of "complete". [TECH], one visible corner**
- Rule 1 covers every file `_classify` calls metadata, `.bval`/`.bvec` included (`sub-01_dwi.bval` follows
  `sub-01_dwi`). No schema-valid `.tsv` is non-companion metadata inside `sub-*/`, so nothing to decide.
- Complete = in a datatype folder, with every entity required by **some** rule of its `(datatype, suffix)`
  that allows its extension (#69 as written). With no such rule it is never complete: shared (rule 2).
- `meg/meg`: for `.json` only `meg.meg` applies (`task` required). For `is_complete` on data names, honour
  the `acq` enum of the calibration/crosstalk rules, else `sub-01_acq-x_meg.fif` passes. Also require the
  name to carry the `sub`/`ses` of its folders. Not in v1: *allowed* entities to sharpen rule 2.

**Q5. #71 can be split. [TECH]**
- PR A now: `walk`/`awalk` skip datatype folders that fail `datatype=`, with the existing `unsure` guard. It
  needs only the `False` verdict and changes no result (`walk == select` fuzz).
- PR B: public `keep_under`. Define `True` so it does not depend on Q2: *the filter removes nothing under
  the prefix*, i.e. `select` keeps there exactly what an unfiltered `BidsFilter(folders=, bidsignore=)`
  keeps. Orphans, hidden files and unknown folders are filter-independent hygiene, not part of the verdict.

## 2. Semantics after the change
**`keep(path, *, shared=False) -> bool | None`** (no listing, no I/O). `None` = "the listing decides".

| kind | verdict |
|---|---|
| always kept (rule 4, requested folder) | `True`; an own `exclude` hit: `False` (never `dataset_description.json`) |
| skipped (rule 5, hidden, unknown folder) | `False` |
| data item | name fails: `False`; passes, no sidecar/participants filter: `True`; else `None` |
| companion | passes as data: `True`; else `False` if no recording it could describe can pass, else `None` |
| complete sidecar (rule 1) | the namesake's verdict, with Q3; `shared=True`: as the next row |
| other metadata (rule 2) | `False` if no data file it applies to can pass, else `None` |

Combinations: each leaf answers for the data the file describes (`False` none can pass, `True` all pass,
`None` depends), the expression is evaluated three-valued, and shared metadata maps a non-`False` result to
`None` (so `~f` is right). `keep_data` is unchanged.

**`select(paths, root=None, *, partial=False)`**: data items as today; metadata and companions follow the
kept data items they apply to (inheritance, unchanged); an orphan metadata file is dropped, or with
`partial=True` kept when `keep(m) is not False`. `walk`/`awalk` = `select` on the full listing.

**`keep_under(prefix) -> bool | None`**: `False` no file under the prefix can be kept; `True` the filter
removes nothing under it (Q5); `None` otherwise (an entity or suffix not in the prefix, `include`/`exclude`,
sidecar or participants filters). A failing `acq` in a name prefix without its suffix is `None` where an
`acq`-tagged companion or MEG system file may follow other recordings (`sub-01/meg/sub-01_acq-NAS`).

**brainspresso policy (stays there):** roast resolves `None` for an output of one recording with the verdict
of that recording's data output (needed for companions and `extension=` anyway); each call site chooses
`partial=`; streams that pre-filter call `keep(..., shared=True)`.

## 3. Invariants (name filters only; `L` any listing; "namesake" = the item a complete sidecar is named after)
- I1 `keep(p) is False` implies `p not in select(L)`, in both `partial` modes. Exception: a complete sidecar
  that applies to a kept data item of `L` other than its namesake.
- I2 `keep(p) is True` implies `p in select(L)`. Exception: a complete sidecar whose namesake is not in `L`.
  I3 With `shared=True`, I1 and I2 hold with no exception.
- I4 Every metadata file of `select(L)` comes along with a kept data item of `L`; every metadata file of
  `L` that applies to a kept data item is kept unless excluded.
- I5 `select(L) <= select(L, partial=True)`; the difference is the orphans `m` with `keep(m) is not False`.
  I6 `walk(root) == select(listing of root)`.
- K1 `keep_under(d) is False` implies `keep(p) is False` for every `p` under `d`, so `select` keeps none.
- K2 `keep_under(d) is True` implies `select(L)` and the unfiltered `select(L)` agree under `d`.
  K3 A decided `keep_under(d)` holds for every longer prefix.

## 4. Acceptance tests
`L` holds `dataset_description.json`, `task-rest_bold.json`, and under `sub-01/`: `anat/` `sub-01_T1w.nii.gz`,
`sub-01_T1w.json`, `sub-01_acq-mprage_T1w.nii.gz`, `sub-01_T2w.json` (orphan); `func/` `sub-01_bold.json`,
`sub-01_task-rest_bold.json`, `sub-01_task-rest_run-{1,2}_bold.nii.gz`, `sub-01_task-rest_run-1_events.{tsv,json}`;
`dwi/` `sub-01_dwi.{nii.gz,bval}`. "today" = measured on 8f868a7.

| # | filter | path | `keep` | in `select(L)` | note |
|---|---|---|---|---|---|
| 1 | `task="rest"` | `anat/sub-01_T1w.json` | F | no | owner's example; roast quirk |
| 2 | `acq="mprage"` | `anat/sub-01_T1w.json` | F; `shared=True`: N | yes (today too) | Q1 exception to I1 |
| 3 | `run=1` | `func/sub-01_task-rest_bold.json` | F; `shared=True`: N | yes (today too) | same |
| 4 | `run=1` | `func/sub-01_bold.json`, `task-rest_bold.json` | N | yes | rule 2 |
| 5 | `task="nback"` | `task-rest_bold.json` / `func/sub-01_bold.json` | F / N | no / no | |
| 6 | `sub="02"` | `func/sub-01_bold.json` / `task-rest_bold.json` | F / N | no / no | |
| 7 | `suffix="T1w"` | `anat/sub-01_T1w.json` / `anat/sub-01_T2w.json` | T / F | yes / no | |
| 8 | none | `anat/sub-01_T2w.json` | T | **no** (today yes); `partial=True`: yes | Q2; I2 exception |
| 9 | `run=1` | `anat/sub-01_T2w.json` | F | no (today **yes**) | today's inconsistency |
| 10 | `extension=".nii.gz"` | `anat/sub-01_T1w.json` | N | yes | Q3 |
| 11 | `include="*_T1w.nii.gz"` / `exclude="*.json"` | `anat/sub-01_T1w.json` | N / F | yes / no | Q3 |
| 12 | `suffix="events"` | `..._events.tsv` / `..._events.json` | T / T | yes / yes | Q3 |
| 13 | `suffix="bold"` / `task="nback"` | `..._events.tsv`, `..._events.json` | N / F | yes / no | Q3 |
| 14 | `acq="x"` / `sub="01"` | `dwi/sub-01_dwi.bval` | F / T | no / yes | Q4 |
| 15 | `sample="A"` / `task="a"` | `micr/sub-01_BF.json`, `meg/sub-01_meg.json` (incomplete) | N | (not in `L`) | #69 |
| 16 | `sub="01"` / `sub="02"` / `sub="01", RepetitionTime=2` | `anat/sub-01_T1w.nii.gz` | T / F / N | yes / no / reads | data |
| 17 | any / `exclude="*.tsv"` | `participants.tsv` | T / F | | rule 4 |
| 18 | `~BidsFilter(sub="01")` | `func/sub-01_bold.json` / `task-rest_bold.json` | F / N | no / no | three-valued |
| 19 | `task="nback"` | the sidecars of `L` alone (no data file) | | `[]`; `partial=True`: `sub-01_bold.json` only | Q2 |

`keep_under` (root-relative prefixes):

| filter | prefix | verdict |
|---|---|---|
| `sub="01"` | `sub-02` / `sub-01` | F / T |
| `sub="01", task="rest"` | `sub-01` / `sub-01/func/sub-01_task-rest` / `sub-01/func/sub-01_task-nback` | N / T / F |
| `datatype="func"` | `sub-01/anat` / `sub-01/func` / `sub-01` | F / T / N |
| `acq="x"` | `sub-01/anat/sub-01_acq-mprage` / `sub-01/anat` | F / N |
| `suffix="T1w"` | `sub-01/anat/sub-01_T1w` / `sub-01/anat/sub-01_T2w` | T / F |
| any / `folders="derivatives"` / `~BidsFilter(sub="01")` | `phenotype`, `derivatives` / same / `sub-01` | T, F / T, T / F |

Property tests: I1-I6, K1-K3 on the random listings (and `partial=True`); `test_pruning` for `datatype=`.
Other owner calls: rule 1 on `.bval`/`.bvec` (Q4), the keyword names, whether `shared` ships in v1.
