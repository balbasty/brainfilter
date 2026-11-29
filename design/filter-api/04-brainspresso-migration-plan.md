# Plan: replace `brainspresso.bids.select` with brainfilter

Baselines: brainspresso `main` f67ad1e; brainfilter `main`
8f868a78451b9030e625bdf973f53e7107686e96 (open upstream issues: only #1, #8; no
duplicates of what follows). Everything marked *measured* was run against these
two checkouts (brainfilter + `bagof-paths 0.4.1` in a scratch venv).

## 0. Findings that shape the plan

- `BidsFilter.select()` already takes plain relative-path strings and builds no
  tree and does no I/O for name filters. With a 20-line shim
  (`Selection -> BidsFilter`), `tests/test_bids_select.py` +
  `test_bids_select_modalities.py` give **41 passed, 2 failed, 1 skipped**
  (*measured*). The two failures are U4 and U5 below.
- `Selection` is more than a matcher: callers mutate it (`selection.sub = ...`
  in `bids/compost.restrict_participants`, `bids/harvest.resolve_participants`,
  `indi/harvest.site_selection` after `copy.copy`), `dataclasses.replace` it
  (`bids/keys._restrict`), read its fields (`.sub`, `.folders`, `.entities`...),
  pickle it (roast workers) and serialise it with `normalize(asdict(...))` into
  scope records and fingerprints (`KeySelection.fingerprint`,
  `RoastPolicy.scope`). `BidsFilter` is immutable, has no `exclude_sub`, no
  `__eq__`, no public field dump, and does not pickle when it holds `Not`.
  **So `Selection` stays as brainspresso's record; all matching moves to
  brainfilter.** `select.py` shrinks from 687 to roughly 150 lines.
- **The `roast(task=...)` quirk** (*reproduced*):
  `Selection(task=["rest"]).keeps("sub-01/anat/sub-01_T1w.json")` is `True`
  while the `.nii.gz` is `False`. Cause: `RoastPolicy.accept` judges each output
  alone with the listing-free `Selection.keeps`; for anything `_classify` calls
  metadata it runs `_check(..., missing=True)`, where a filter on an entity the
  name lacks passes ("may apply to a kept file"). `select()` on a listing does
  not have the problem (the sidecar follows its image through `_inherits`).
  The CLI is unaffected only because `bx roast` has no `--task` (roast groups:
  keys, subjects, sessions, sites, source); `--task` exists on hosted harvest
  and compost, which both go through `select()`. `tests/test_roast_cobre.py`
  only tests `task` together with `datatype="func"`, which hides it. A
  `KeySelection` without a key filter (`filtered=False`) defers to
  `base.keeps`, so keys do not help.
  Fix: section 4, PR 4. Note brainfilter alone does not fix it: its rule 3 is
  just as lenient for an orphan sidecar. The fix is the tri-state verdict (U3)
  plus one brainspresso rule for per-recording outputs.

## 1. Inventory of `bids/select.py` and 2. mapping

Kind: **M** = pure path/entity matching, **P** = brainspresso policy.

| Item (callers) | Kind | Target |
|---|---|---|
| `Selection` dataclass: fields `sub, exclude_sub, ses, datatype, suffix, task, include, exclude, folders, entities`; `__post_init__` normalisation (prefix stripping, `sub/ses/task` vs `entities` clash `ValueError`, unknown folder `ValueError`); mutable, copyable, picklable, `asdict`-able (all callers) | P | **Keep**, unchanged shape (fingerprints). New private `_filter()` builds a `BidsFilter` |
| `Selection.select(paths)` (`bids/harvest:263`, `bids/compost:277,391`, `bids/keys:226`, `indi/harvest:163,191`, `roast/hosted:596`) | M | `BidsFilter.select(strings)`; needs U2, U4, U5, U7 |
| `Selection.keeps_subject` / alias `keep_subject` (`sources/base` `LabelMap.keeps/hosts`, `roast/context`, `roast/hosted`, `keys`) | M | `BidsFilter.keep_subject` (exists) |
| `Selection.keeps(relpath)` listing-free (roast only: `roast/context:309-310`, `roast/policy:174,367`, `ixi/roaster:256`, `keys:190`) | M | U3a `BidsFilter.keep` + the PR 4 rule |
| `Selection.keeps(relpath, partial=True)` claims, tri-state (`roast/policy:160`, `keys._keeps_claim`, `actions.Claim`) | M | U3b `BidsFilter.keep_under` |
| `Selection._check(name, filters, missing=False/True)` used by `bids/keys.py` on key predicates (`bare`, `scans`) | M | `missing=False` -> `keep_data`; `missing=True` -> U3a |
| `_classify`, `_DATA`, `_META` (`bids/keys.py`) | M | U3a verdict + U1 `parse_path(...).is_metadata/.is_companion` |
| `BidsName.parse` -> `.entities/.suffix/.extension/.datatype/.unit/.is_metadata/._dir` (`bids/compost:213`, `bids/harvest:150`, `bids/hosted:143,240`, `indi/engine:573`, `keys`, `bids/__init__` re-export) | M | U1 `parse_path` / `ParsedPath` (`unit` = `item` when `item != path`) |
| `applies(meta, data)` (`bids/hosted:492`), `_applies` (`keys:249`) | M | U1 `applies_to` |
| `DATATYPES`, `INDEX_ENTITIES` (`bids/hosted:365`), `TOP_LEVEL_FILES` (`bids/compost`, `indi/engine`) | M | U1 constants |
| `COMPANIONS`, `SESSION_COMPANIONS`, `SIDECAR_EXTENSIONS` (tests only; bidsschematools check) | M | Delete; brainfilter owns the tables (`COMPANION_SUFFIXES`...). Move the schema check upstream (issue #8 covers it) |
| `OPTIONAL_FOLDERS` incl. `docs`, `logs` (`bids/hosted:140`, `bids/keys:414`, `roast/hosted:1102`); rule 4: sub/ses filters applied inside requested folders (`_keeps_folder_file`) | P | **Keep in brainspresso.** brainfilter knows 4 folders and keeps a requested one whole (*measured*). Folder paths never reach brainfilter |
| `FORMER_NAMES`, `check_former_names` (`datasets/base:950`, `roast/run:363`) | P | **Keep** |
| `exclude_sub` | P | Keep the field; map to `sub=` (section 4, PR 3) |
| Not in `select.py`, unchanged: sites (`indi/harvest.site_selection`, `--site`), `--where` queries (`bids/tables.query_participants` -> subject set), compost candidates (`_bids_candidates`), `KeySelection`/`KeyAliases` rules 1-6, grind `Query` (`Query.selection` is a `NotImplementedError` stub; grind only uses the type), `sources.LabelMap` | P | **Keep**; they keep calling `Selection` |

## 3. Upstream work (brainfilter)

Order: U1, U2, U6 are small and unblock PR 2-3; U3 unblocks PR 4; U4/U5 are
parity fixes; U7 is performance; U8 is release. One issue each, PR per issue.

**U1. Public lexical API: `brainfilter.names`.**
Spec: a public, documented module exporting what `_names` already has:
`parse_path`, `ParsedPath` (incl. `item`, `is_metadata`, `is_companion`,
`has_companions`), `applies_to`, `DATATYPES`, `INDEX_ENTITIES`,
`OPTIONAL_FOLDERS`, `TOP_LEVEL_FILES`. No behaviour change. Reason: tools that
hold a listing of strings (or names of files not written yet) need the same
parse the filter uses; `PureBidsPath("sub-01/meg/sub-01_task-a_meg.ds/x.res4")`
gives `entities == {}` where `parse_path` gives the recording's (*measured*).
Tests: names listed in `test_public_api`; `parse_path` of a file inside
`*_meg.ds/` has the recording's entities and `item`; `applies_to("T1w.json",
"sub-01/anat/sub-01_T1w.nii.gz")`; doc page under `docs/api/`.

**U2. `select()`: let the caller state that the listing root is a dataset root.**
Today inheritance stops at the nearest listed `dataset_description.json`;
without one only the data file's own folder applies (*measured*:
`BidsFilter(sub="01").select([...no description...])` drops `T1w.json` and
`sub-01/sub-01_T1w.json`). Partial listings (one subject, an API page, a
listing filtered before selection) have none.
Spec: keyword on `select` (name for the maintainer; e.g. `rooted=True`) that
treats `""` as a dataset root whether or not the description is listed; default
unchanged. Tests: the listing above with/without the keyword; nested
`derivatives/x/dataset_description.json` still scopes its own subtree.
Interim fallback in brainspresso if U2 slips: add the description to the
listing and drop it from the result.

**U3a. `BidsFilter.keep(path) -> bool | None`: verdict on one path, no listing.**
`keep_data` judges every path as a data file (`participants.tsv` -> `False`,
`task-rest_bold.json` under `task="rest", sub="01"` -> `False`; *measured*), so
a caller streaming a listing or deciding whether to write a file has no answer
for the other kinds. Spec, by kind (`_classify`):
- always kept (rule 4, requested folder): `True`; skipped (rule 5): `False`;
- data item: `False` if its name fails; `True` if it passes and there is no
  sidecar/participants filter; else `None`;
- companion: `True` if it passes as a data item; else as metadata below;
- metadata: `False` when no passing data file could have it apply (an entity it
  *has* fails its filter, companion-only entities aside; its datatype folder
  fails; a sidecar's suffix fails); else `None` ("kept iff a data file it
  applies to is kept");
- `exclude` turns any verdict to `False` (not `dataset_description.json`);
  combinations evaluate three-valued, as `keep_data` does.
Invariant test: for random listings, every path of `select(L)` has
`keep(p) is not False`, and `keep(p) is True` implies `p in select(L)` (name
filters only). Unit tests per kind, incl. `Not`, `Missing`, `f & g`, `~f`.

**U3b. `BidsFilter.keep_under(prefix) -> bool | None`: verdict on a folder or
partial name; use it to prune more of `walk`.**
Generalises the private `_holds` (subject/session folders only). `prefix` is a
directory relative to the root (`sub-01`, `sub-01/ses-2/anat`), optionally
followed by the start of a file name made of whole `key-label` pairs and
possibly the suffix (`sub-01/ses-2/anat/sub-01_ses-2_acq-mprage`). `False`:
no file under it can be kept; `True`: every file under it is kept; `None`:
depends on what is not in the prefix (unknown entity, unknown suffix, an
`include`/`exclude` that could match). Dataset-level and optional-folder
prefixes follow rules 4-5.
Upstream benefit: `walk` skips datatype folders that fail `datatype=` (one LIST
call less per folder on S3), under the same "metadata above may need it" guard
as `_Plan.unsure`. Tests: table of prefixes x filters; `test_pruning` cases for
`datatype=`; `keep_under(dir) is False` implies `select` keeps nothing under it.

**U4. `scans`/`sessions` tables follow any kept data item of their subject or
session.** *Measured*: `BidsFilter(suffix="events").select(L)` keeps
`*_events.tsv` but not `sub-01/ses-1/sub-01_ses-1_scans.tsv` nor
`sub-01/sub-01_sessions.tsv`; `suffix="scans"` does not keep `sessions.tsv`;
`suffix="blood"` and `suffix="T1w"` do keep them. A subject keeping only
`events.tsv` loses its session table. Spec: a kept companion that is not a
recording brings its JSON sidecars *and* the `scans`/`sessions` tables that
apply to it. Tests: the three cases above.

**U5. `exclude` should see a directory-shaped data item as one item.**
*Measured*: `BidsFilter(exclude="*.meg4")` removes
`sub-01_task-rest_meg.ds/sub-01_task-rest_meg.meg4` and keeps the rest of the
`.ds`, although rule 1 says its files "are kept or skipped with it" and
`include` already matches `name.item`. Spec: match `exclude` against the item
path for files inside a data directory. Tests: the case above;
`exclude="*_meg.ds"` drops the whole directory.

**U6. Small correctness items (one issue, or three):**
(a) `Not` cannot be pickled or deep-copied (`TypeError: Not.__new__() missing
'value'`, *measured*), so neither can a filter holding one; add
`__reduce__`/`__getnewargs__`; test `pickle.loads(pickle.dumps(BidsFilter(
sub=Not("02"))))` and a `&` combination.
(b) An empty collection is "no filter" (`BidsFilter(sub=set())` keeps all)
while `Not(set())` keeps nothing (*measured*). A computed set that comes out
empty silently selects the whole dataset. Document, or raise on an empty
collection. Test either way.
(c) CI runs on Linux only; add one Windows and one macOS job (string listings
must behave the same; brainspresso CI is otherwise the first Windows run).

**U7. Performance of `select()` on large string listings.** *Measured*, one
core, 190,004 paths (10,000 subjects x 2 sessions): brainspresso 2.0-2.4 s,
brainfilter 10.8-12.8 s; 19,004 paths: 0.15 s vs 0.95 s. `parse_path` alone is
5x slower than the string split it replaces (38,004 paths: 0.67 s vs 0.14 s):
`PurePosixPath` is built per path in `parse_path`, again in `_classify`, and is
the key type of `_Scopes`. A `sub=` filter keeping 10 of 10,000 subjects costs
the same as no filter. Spec: string fast path (split once, tuple/str keys in
scopes), then early drop of subject folders that fail `sub`/`ses` under the
`unsure` guard. Acceptance: results identical on the existing suite; a
benchmark test (marked slow) with the 190k listing at <= 2x the current
brainspresso time; no `BidsPath` built for string input.

**U8. First release.** Tag `0.1.0` and publish (the `publish-pypi` workflow and
`pip install brainfilter` in the README already exist) once U1-U6 are in.

Not proposed upstream (brainspresso policy): `exclude_sub`, `docs/`/`logs/`,
sub/ses filtering inside optional folders, `--where` query strings, keys.

## 4. Brainspresso migration (PRs off `main`, in order)

**PR 1. Dependency + parity harness (no behaviour change).**
Files: `setup.cfg`, `conda.yaml`, `bids/select.py` (add `Selection._filter()`
only), new `tests/test_select_parity.py`, `docs/design/architecture.md` (note).
`_filter()`: `entities=` gets every entity filter (never keyword form, so
unknown keys are accepted); `datatype`, `suffix`, `include`, `exclude` as sets
or lists, `None` when empty; `bidsignore=False` (brainspresso never honoured
it); no `folders`. Subjects: `sub - exclude_sub` when `sub` is given, else
`Not(exclude_sub)`; if `sub` was given and the difference is empty, pass the
existing `{"__none__"}` sentinel (U6b). Cache keyed on a snapshot of the
fields (callers mutate and `copy.copy`), excluded from `asdict` and from
pickling (`__getstate__`).
Parity test: every listing and filter of the two select test modules, plus a
seeded random generator (subjects, sessions, datatypes, companions, a `.ds`,
top-level sidecars), asserts old `select` == brainfilter `select`; known
differences are listed by name (U2, U4, U5, D1, D2) as strict `xfail`, so each
upstream fix flips one. Proof: whole existing suite unchanged and green.

**PR 2. Parsing helpers on brainfilter (needs U1).**
Files: `bids/{compost,harvest,hosted,__init__}.py`, `datasets/indi/engine.py`,
`bids/select.py` (delete `BidsName`, `_parse_filename`, `applies`, constants
but `OPTIONAL_FOLDERS`), `tests/test_bids_select*.py` (`test_parse_name` and
imports). `BidsName.parse(p).unit` -> `item if item != path else None`.
Proof: `test_hosted.py`, `test_indi.py`, `test_compost.py`, `test_sources.py`
unchanged. Check first with the parity generator that `parse_path` and
`BidsName.parse` agree on every path (expected difference: D2).

**PR 3. `Selection.select` on brainfilter (needs U2, U4, U5, U7).**
Files: `bids/select.py`, `bids/keys.py` (`KeySelection.select` uses
`parse_path`/`applies_to` instead of `_classify`/`_applies`/`_dir`).
`select`: split the listing on the first segment; optional-folder paths are
judged by the kept `_keeps_folder_file` (requested folder + sub/ses regex) and
their `exclude`; the rest goes to `_filter().select(rest, rooted=True)`.
Delete `_inherits`, the indexing and promotion code. Proof: the two select
modules unchanged (asserted sets are the spec), parity xfails removed, then
`test_hosted`, `test_indi`, `test_compost`, `test_sources`, `test_openneuro`.

**PR 4. Per-path verdicts, claims, keys; fix the task quirk (needs U3a, U3b).**
Files: `bids/select.py`, `bids/keys.py`, `roast/policy.py` (docstring only),
`tests/test_roast_scaffolding.py` or `test_roast_cobre.py` (new test).
- `keeps(p, partial=True)` -> folder policy for optional folders, else
  `keep_under`.
- `keeps(p)`: `v = keep(p)`. If `v is None` and the file is metadata **inside a
  datatype folder of a subject** (the one place a roaster writes the sidecar
  or companion of one recording), judge it as the recording it is named after:
  a second cached filter without `include` (and, for a companion, without
  `suffix`) answers `keep_data(p)`. Otherwise return `v is not False`.
  A sidecar and its image then always get the same verdict; metadata at
  session, subject or dataset level stays "may apply". This is the fix.
- `KeySelection`: `bare._check(missing=False)` -> `keep_data`;
  `missing=True` -> `keep(...) is not False` on the key's filter; kinds from
  `parse_path`. Rules 1-6 and their code stay.
- Delete `_classify`, `_check`, `_verdicts`, `_fold`, `_hidden`, `COMPANIONS`.
New test: `roast(root, keys={"T1w","func"}, task="rest")` writes only
`_task-rest_` files (today it also writes every `T1w.json`). Proof of no other
change: `test_roast_scope.py`, `test_roast_scope_fuzz.py` (fingerprints and
scope records byte-identical), the 76 `keeps(` assertions across
`test_bids_select_modalities`, `test_roast_oasis3`, `test_runner`,
`test_sources`, and the golden trees (`test_golden.py`).

**PR 5. Docs and cleanup.** `docs/design/architecture.md` section 3 (rules now
cite brainfilter's; what stays brainspresso policy), module docstring of
`select.py`, remove the bidsschematools test, pin bump to the release (U8).

Behaviour changes, as owner decisions:
- **D1. Orphan metadata.** A sidecar that applies to no data file of the
  listing is judged strictly today and leniently by brainfilter rule 3:
  `Selection(task=["rest"]).select([desc, "sub-01/anat/sub-01_T1w.json"])`
  drops the sidecar, brainfilter keeps it (*measured*). Visible when composting
  with `--task` a tree harvested with `--sidecars only`. Accept, or ask
  upstream for a strict mode.
- **D2. Unknown folder inside a datatype folder.** brainspresso treats any
  such directory as one recording; brainfilter only known directory
  extensions and extension-less BIDS names (`sub-01/anat/weird_dir/file.bin`
  is dropped under `datatype="anat"`, *measured*). Accept (recommended).
- **D3. PR 4 rule.** `roast(task=...)` would also drop a datatype-level
  inherited sidecar without the entity (`sub-01/func/sub-01_bold.json`). No
  brainspresso roaster writes one; hosted roasts filter on sub/ses only, where
  both readings agree.
- **D4. `.bidsignore`** stays ignored (`bidsignore=False`); honouring it would
  be a new feature.
- **D5.** If U4/U5 are declined upstream, the two failing assertions
  (`test_companion_requested_explicitly`, `test_recordings_are_units`) change.

## 5. Dependency spec

- Until U8: in `setup.cfg` `install_requires`
  `brainfilter @ git+https://github.com/balbasty/brainfilter@<full 40-char sha>`.
  Full SHA, not a branch: reproducible, and pip only caches the built wheel
  for an immutable commit. Bump it in the PR that needs each upstream fix.
  `conda.yaml`: same line under `pip:`. After U8: `brainfilter >= 0.1.0`.
- A direct URL in `install_requires` blocks an upload of brainspresso to PyPI
  (none is set up today) and needs `git` and github.com at install time (fine
  on GitHub runners; `actions/setup-python` pip cache key stays `setup.cfg`).
- Version string: brainfilter uses versioningit with `default-tag = "0.1"`, so
  a git install reports `0.1+<n>.g<sha>`; a GitHub zip URL would report
  `0+unknown`. Use the `git+` form.
- brainfilter's own deps: `bagof-paths >= 0.4.1` (PyPI, `py3-none-any`, needs
  only `typing_extensions`) and `typing_extensions >= 4.1`; Python `>= 3.10`,
  same floor as brainspresso. No fsspec/upath is pulled in: string listings
  need no backend.
- CI: the cyclopts 3.17 floor job is unaffected (brainfilter has no cyclopts
  dependency); it just installs one more git dependency. Windows and macOS
  jobs become the first runs of brainfilter on those platforms (U6c): always
  pass `/`-separated relative strings, never `Path` objects.
- Startup: `import brainfilter` costs about 55 ms cold, mostly `asyncio`
  (*measured*); `brainspresso.cli` is about 60 ms today. Check `bx --help`
  before and after PR 1; if it regresses, import brainfilter inside
  `Selection._filter()` with the `# noqa: PLC0415` reason the repo requires.

## 6. Risks and open questions

Risks: (1) PR 3-4 wait on six upstream changes; PR 1-2 can land early and the
parity xfails track the rest. (2) U7: until fixed, selecting a 200k-file
listing takes about 11 s instead of 2 s. (3) Fingerprints: any change to the
`Selection` fields or their normalisation invalidates recorded roast scopes;
PR 1-4 must not touch them. (4) The cache on a mutable `Selection` is the
likeliest source of a subtle bug; key it on the field values.

Questions for the owner:
1. Keep `Selection` as the brainspresso record over a `BidsFilter` (this
   plan), or expose `BidsFilter` directly in the Python API (breaks
   `exclude_sub`, fingerprints, pickling)?
2. D1-D4: accept each as written?
3. U3 names and shape (`keep`, `keep_under`) and the U2 keyword: your call as
   brainfilter maintainer; the plan only needs the semantics.
4. U4 and U5: do you agree they are brainfilter bugs, or is the current
   behaviour intended (then D5)?
5. Release brainfilter 0.1.0 on PyPI before PR 5, or keep the SHA pin?
6. Should `bx roast` gain `--datatype/--suffix/--task` once PR 4 makes the
   Python filters safe on their own?

## 8. Owner decisions (2026-11-28) — these override sections 3-7 where they differ

- Q1 `Selection` stays brainspresso's record (dataclass, same fields); matching moves to brainfilter.
- **Sidecar rule (replaces D1 and D3).** Principle: a filtered tree must still be valid BIDS; strict on data files, lenient on metadata only when what it describes is unknown.
  1. A sidecar whose name is a *complete* data-file name for its suffix (all entities the BIDS schema requires for that suffix/datatype are present; e.g. `sub-01_T1w.json`) gets the verdict of that recording. So `roast(task=["rest"])` drops `sub-01/anat/sub-01_T1w.json` (fixes the roast quirk).
  2. Any other sidecar (missing a required entity, e.g. `sub-01/func/sub-01_bold.json`, root `task-rest_bold.json`) is shared: kept iff it could apply (inheritance rule) to some data file the filter keeps.
  3. With a listing that holds the data files, a sidecar follows the data files it applies to and is dropped if it applies to none (validator: SIDECAR_WITHOUT_DATAFILE, error).
  Required entities per suffix come from the BIDS schema (`rules/files/raw/*`): add this knowledge upstream in brainfilter (part of U3a, or a new issue), not in brainspresso.
- **D2: unknown folders inside a datatype folder are always dropped** (brainfilter's current behaviour; validator NOT_INCLUDED). Accepted behaviour change.
- D4 `.bidsignore` stays ignored.
- **U4 accepted, refined:** `sessions.tsv` is kept whenever any file of that subject is kept; `scans.tsv` is kept only when a recording it could list is kept (`suffix=events` keeps `sessions.tsv`, not `scans.tsv`). brainspresso still trims rows.
- **U5 accepted:** folder recordings (`.ds/`, `.mefd/`, `.ome.zarr/`, extension-less BTi dirs: schema extensions ending in `/`) are one item for include and exclude.
- Dependency: pin `brainfilter @ git+https://github.com/balbasty/brainfilter@<full sha>` now; release brainfilter 0.1.0 on PyPI (U8) once the upstream PRs land, then switch to a version range before brainspresso's next release.
- `bx roast` gains `--datatype`, `--suffix`, `--task` (in PR 4 or 5, once the filters are safe for roast), with docs and config/env support like the other selection options.
