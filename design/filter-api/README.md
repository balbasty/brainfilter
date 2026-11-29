# Filter API: design notes (draft, not decided)

Working notes for extending brainfilter's query API, written while moving
brainspresso's selection onto brainfilter. Nothing here is implemented or
decided; the maintainer will revisit it.

1. [`01-filter-api-proposal.md`](01-filter-api-proposal.md): what the filter
   does today (with measured examples), what brainspresso needs, and a
   proposal: `select` returns exact matches (glob-like, every kind of file),
   and a separate query returns the matches plus their related files, with
   the kinds tunable by an argument.
2. [`02-bids-tools-survey.md`](02-bids-tools-survey.md): how pybids, the BIDS
   schema, BIDS-Matlab, fMRIPrep, bids2table, CuBIDS, ancpBIDS and others
   query files and name related files ("associations", "dependencies",
   "sidecars"); naming options.
3. [`03-superseded-keep-verdict.md`](03-superseded-keep-verdict.md):
   superseded. An earlier design (`keep(path)`, `keep_under(prefix)`, an
   orphan-sidecar rule) that the maintainer rejected as implicit filtering;
   kept for the record.
4. [`04-brainspresso-migration-plan.md`](04-brainspresso-migration-plan.md):
   the brainspresso migration plan and owner decisions (section 8). Its
   upstream items U3a/U3b are superseded by (1).

Status of the related open work: PRs #75-#81 and issues #64-#74 were opened
before this proposal; (1) section 6 lists which still fit.

Open decisions:
- the name of the related-files query (`associated`, `related`,
  `dependencies`, ...) and of its kind argument;
- how to ask for data files only under the glob-like default (a
  `metadata=False` condition, or extensions as in pybids).
