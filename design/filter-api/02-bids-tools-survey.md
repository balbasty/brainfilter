# BIDS ecosystem survey: file query vs "related files"  (for brainfilter API naming)
Sources: shallow clones in .../scratchpad/survey/<tool> (pybids 0.22 main 39656a8; bids-specification f9d3b8a;
bids-validator e8eeb2b; bids-matlab ccb950b; ancp-bids 11436b5; bids2table 2015aa5; CuBIDS 6cf1db8). Paths below are repo-relative.
GH base: https://github.com/<org>/<repo>/blob/main/<path>

## 1. pybids  (bids-standard/pybids)
(a) Glob-like: every indexed file is a row, JSON/bval/tsv included. Verified on bids-examples/ds000117:
    `layout.get(subject='01', session='mri')` -> 42 files, extensions {.bval .bvec .json .nii .nii.gz .tsv}. `extension=` narrows.
    src/bids/layout/layout.py:715-775  get(return_type='object'|'file'|'filename'|'dir'|'id', target, scope, regex_search=False,
    invalid_filters='error'|'drop'|'allow', **entity_filters) ; Query.NONE / Query.ANY enums for "must be absent/present".
    scope = 'all'|'raw'|'derivatives'|'self'|<pipeline name> (which dataset(s), not which kind of file).
(b) Vocabulary = "association" (src/bids/layout/models.py:489-535):
    `BIDSFile.get_associations(kind=None, include_parents=False)`; "Get associated files, optionally limiting by association kind
    ... kind: The kind of association to return (e.g., "Child")"; include_parents: "files related through inheritance are included".
    Kinds are free strings written in src/bids/layout/index.py (FileAssociation table, src/bids/layout/models.py:984, src/bids/layout/index.py:432-494):
      Metadata   index.py:432  JSON sidecar (nearest/most specific) <-> data file (symmetric, same kind name both ways)
      Child/Parent index.py:452,459  inheritance chain: general JSON <- more specific JSON (and dir ancestors); only reached with include_parents
      IntendedFor / InformedBy  index.py:471-494  fmap->target via IntendedFor metadata; also *hard-coded* links events/physio/stim/sbref -> bold
                 and bval/bvec/sbref -> dwi. Direction: companion --IntendedFor--> image; image --InformedBy--> companion.
    Observed (ds000117): dwi.nii.gz.get_associations() -> [dwi.json] only (bval/bvec NOT returned for the image); bold -> [fmap phasediff, task-bold.json].
    So pybids has no tunable "kinds" beyond that one string, and its companion coverage is partial.
    Related: get_metadata(path) (merged sidecars), get_nearest(path, strict, all_, full_search, **filters) (walk up tree),
    get_bvec/get_bval (get_nearest wrappers, layout.py:1250), get_fieldmap(path) (IntendedFor-based), build_path / copy_files (path patterns, no relation logic).
(c) Use cases: get(subject, task, suffix, extension) to list images; get_metadata for TR; get_nearest for bval/bvec; get_fieldmap for SDC.

## 2. BIDS schema  (bids-standard/bids-specification, src/schema)  <- canonical term
    TERM = "associations" (+ "sidecar" for metadata by inheritance). src/schema/README.md:253:
    "`associations`: associated files, discovered by the inheritance principle"; sidecar (:252): "the metadata values, accumulated by the inheritance principle".
    src/schema/meta/context.yaml:136-142: "Associated files, indexed by suffix, selected according to the inheritance principle"
    (comment: "not intended to be an exhaustive list of associated files ... specifically those files ... for which a rule needs to be applied").
    Keys (context.yaml:145+): events aslcontext m0scan magnitude magnitude1 bval bvec channels electrodes coordsystem coordsystems physio atlas_description
    (validator adds scans, probes, ...: bids-validator src/schema/associations.ts:125,138).
    src/schema/meta/associations.yaml defines per key: `selectors` (expressions on the origin file, e.g. `extension != '.json'`,
    `suffix == 'asl'`), `target` {suffix, extension, entities}, `inherit: true|false` (may be found at shallower directory level).
    Examples: events {target: events.tsv, inherit}; bval/bvec {target ext .bval/.bvec, inherit}; physio {physio.tsv.gz, inherit:false};
    channels/coordsystem/electrodes (eeg/ieeg/meg...). Origin: any non-JSON data file; sidecar JSON itself is NOT an association, it is context.sidecar.
    Selection is by key name -> a per-kind switch is natural (kind == schema key / suffix). Inheritance Principle: src/common-principles.md:753.
    Not covered by schema associations: scans.tsv, sessions.tsv, participants.tsv, dataset_description.json, IntendedFor targets, derivative links.

## 3. fMRIPrep / sMRIPrep / niworkflows / nibabies  (nipreps)
(a) Data-only. docs/faq.rst:232-262: `--bids-filter-file` JSON, syntax "{<query>: {<entity>: <filter>, ...},...}"; default queries
    fmap/bold/sbref/flair/t2w/t1w/roi (niworkflows/niworkflows/utils/bids.py:36-48 DEFAULT_BIDS_QUERIES). Filters merge into the named query;
    "null" = entity must be absent (Query.NONE), "'*'" = any value (Query.ANY). collect_data (bids.py:168) forces
    `layout_get_kwargs = {'return_type':'file','subject':..,'extension':['.nii','.nii.gz'],'session':..}` (:264-269) -> sidecars never queried.
(b) No "related files" notion in the query layer: sidecars/metadata found later by pybids get_metadata; fmaps via IntendedFor / B0FieldIdentifier.
(c) Use: restrict to ses-02, drop acq-*, pick runs. Naming: "query" (named), "filter".

## 4. Other tools
ancpbids (ancp-bids): (a) layout.get/query (ancpbids/query.py:192) mirrors pybids args (return_type, target, scope, extension, suffix, regex_search, entity kwargs, OR-lists)
  but `_require_artifact` (query.py:177) wraps every predicate in isinstance(Artifact) -> JSON sidecars (MetadataArtifact, model_base.py:283, a subclass
  of Artifact) likely pass entity filters if they carry entities (not run-tested); fnmatch glob by default (FnMatchExpr), regex_search=True switches. (b) "sidecar": ArtifactOps.sidecar(**entities)
  (model_ops.py:183) = re-query parent with same entities; get_metadata(include_entities) walks parents and deep-merges MetadataArtifacts (:188). No association kinds.
bids2table (childmindresearch): (a) sidecar JSON are NOT rows (_indexing.py:664 `_is_bids_json_sidecar` -> False); data files only (JSON "data" like coordsystem kept via
  get_json_data_suffixes, _schema.py:210). Filtering: `--filter ENTITY=PATTERN` glob, repeat = OR within key, AND across keys (README "Filtering files"); python
  `index_dataset(root, filters={'sub': ['01','02']})`. README example `--filter suffix=bold --filter suffix=events --filter sub=01` -> companions requested by hand.
  (b) Metadata = columns/`layout.get_metadata(path)` (MIGRATION.md:29,55); get_associations has no substitute. No relation concept.
BIDS-Matlab (bids-matlab/+bids/query.m:20-27): query types 'data' (filenames), 'metadata' ("associated metadata (using the inheriance principle)"),
  'metafiles' ("json sidecar files"), 'dependencies' ("associated files (for example the event.tsv for a bold.nii or eeg.eeg file)").
  (a) 'data' excludes JSON (sidecars live in file.metafile; layout.m / append_to_layout.m:130). (b) Term "dependencies"; layout.m:684-695 defines 3 kinds,
  stored per file as `dependencies.{explicit,data,group}` (+ `context`, `m0` for ASL):
    explicit - "list of data files containing "IntendedFor" referencing current file"
    data     - "files with same name but different extension ... split in header and data (BrainVision), also bval/bvec"
    group    - "files that have same name except extension and suffix ... fmri and events; fmap magnitude1/2/phasediff; also files shared across runs (electrodes.tsv)"
  Tunable? layout(..., 'index_dependencies', true) (layout.m:29) toggles explicit only; copy_to_derivative(..., 'skip_dep', false) (copy_to_derivative.m:37-40)
  copies "all the dependencies of each file" (copy_to_derivative.m:373-392) -> copy-with-companions use case.  Note: query 'dependencies' returns the struct d(k).dependencies (query.m:510).
Nipype BIDSDataGrabber (nipype/interfaces/io.py:2845,2914): `output_query` dict name->pybids kwargs, default {bold,T1w} each with extension ['nii','.nii.gz'] -> data-only; no relations.
bidsschematools: loads schema; exposes `schema.meta.associations` (rules) only, no file query API (tools/schemacode/src/bidsschematools/schema.py, rules.py regexify_*). Reference implementation of association lookup is the validator (associations.ts buildAssociations:108: for each rule, if all selectors match, walk back through inheritance to find target).
CuBIDS (PennLINC): works on pybids layout; groups data files by "entity set" and "parameter group" (sidecar metadata). Companion logic hand-coded:
  cubids.py:525 get_associated_file_pairs(filepath,new_path): "sidecar JSON, DWI and fmap EPI gradient tables, sbref, events, physio, and ASL companions";
  get_nifti_associations (:1239) = same-stem files; get_files_to_purge (:600) = "NIfTIs plus each of their existing associated files"; scans.tsv rows rewritten on rename (:495-520).
  Terms: "associations", "associated files", "companions", "purge". Use: rename/delete a scan and everything attached to it. Not tunable.
bids-subset (childmindresearch, Rust): (a) glob on paths, METADATA INCLUDED: -s subject, -e session, -d datatype, -f file glob (e.g. -f "*run-1*" matches all files incl. json/tsv);
  top-level files kept by default: TOP_LEVEL_FILES = CHANGES, dataset_description.json, participants.tsv, participants.json, README (src/main.rs:~50); `-x/--exclude-top-level` ("Exclude top level metadata files") is its only kind switch (bool). Use: make a small symlink/copy dataset.
datalad: no BIDS awareness; `datalad get sub-01/ ...` = path/glob subset of git-annex content; dataset-level files are small and stay in git, so "subset" = paths (not verified from source; general knowledge).
bidscoin: converter; IntendedFor/B0FieldIdentifier written into sidecars, "sidecar" term (bidscoin/bids.py:223-266); no query API.  clinica: glob patterns on data files
  (utils/inputs.py:421 clinica_file_reader "glob pattern (using *)"), data-only, no relations.  No `bids-filter` tool found on PyPI/GitHub in clones.

## SYNTHESIS
(i) Default: Data-only is the majority for pipeline-facing tools (fMRIPrep/niworkflows, Nipype, bids2table, BIDS-Matlab 'data', clinica); glob-like all-files
    is pybids (+ancpbids mostly) and bids-subset (path tools). Every data-only tool keeps a SEPARATE accessor for metadata ("metadata", "metafiles", get_metadata,
    sidecar). So brainfilter's glob-like plain filter is consistent with pybids/bids-subset; the related-files query is the analogue of BIDS-Matlab 'dependencies'/pybids get_associations.
(ii) Vocabulary
| term | used by | meaning |
|---|---|---|
| associations / associated files | BIDS schema (meta.associations, context.associations), validator, pybids get_associations, CuBIDS | schema: companion files found per rule, keyed by suffix, w/ inherit flag; pybids: any link (sidecar, inheritance, IntendedFor) |
| sidecar | schema (context.sidecar), ancpbids, bids2table docs, bidscoin, CuBIDS | JSON metadata for a file, merged by inheritance principle |
| metadata / metafiles | BIDS-Matlab, pybids ('Metadata' kind, get_metadata), ancpbids | values (metadata) or JSON file list (metafiles) |
| dependencies | BIDS-Matlab (explicit/data/group), copy_to_derivative skip_dep | files that a data file needs / is needed by |
| companions | CuBIDS (docstrings), bids-subset none | informal: events, physio, bval/bvec |
| Child/Parent | pybids | JSON inheritance chain (general=parent) |
| IntendedFor/InformedBy | pybids; BIDS metadata field IntendedFor | explicit fmap->target link, plus hard-coded events/physio/bval/bvec->image |
| inherit | schema associations.yaml | target may sit at shallower directory level (inheritance principle) |
| scope | pybids/ancpbids | which dataset layer (raw/derivatives) - NOT file kind; avoid reusing |
| kind | pybids get_associations(kind=) | association type string |
| top-level / exclude_top_level | bids-subset | dataset-level files |
(iii) Naming proposals
 A. `associated(query, kinds=...)`  [follows BIDS schema + pybids]. kinds values = schema keys ("events","bval","bvec","channels","physio",...) plus
    brainfilter-level classes: "sidecars" (own + inherited JSON), "inherited", "tables" (scans/sessions/participants), "dataset" (top-level files), "intended" (IntendedFor targets/sources).
    Pros: most canonical (schema term, validator, pybids); per-schema-key switch comes free from associations.yaml. Cons: in the schema, sidecar is NOT an association
    and scans/dataset files are not either, so the kind list mixes two layers; "association" in pybids includes sidecars (mild inconsistency); must document.
 B. `dependencies(query, include=...)`  [BIDS-Matlab]. include values: "explicit" (IntendedFor), "data" (same stem), "group" (same-run companions, shared files), + extra "sidecar","dataset".
    Pros: reads naturally for "what must I also copy/get" (matches copy_to_derivative skip_dep); direction is implied (what the match depends on). Cons: only one tool uses it, its 3 kinds are
    structural not semantic (explicit/data/group tell nothing about events vs bvec); "dependents" in the task wording is the reverse direction.
 C. `related(query, kinds=...)` / `with_related`, kind names "sidecar", "companion", "table", "dataset"  [neutral, CuBIDS "companions"/ancpbids "related"].
    Pros: no clash with schema/pybids semantics; easy to explain; kinds can be our own tiers. Cons: not an established BIDS term, invites bikeshedding.
 Recommendation: function `associated`/`associations` naming keyed to schema (A) with `kinds` as a set, defaults = all; accept schema keys verbatim ("events","bval") and
 a few coarse group aliases ("sidecars","tables","dataset"); avoid "scope" (pybids meaning) and "metadata" (ambiguous: file vs values). Offer negative form (e.g. `exclude=`) if desired,
 cf. bids-subset `-x`.
