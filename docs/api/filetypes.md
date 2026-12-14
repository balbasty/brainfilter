# File and folder types

::: brainfilter.filetypes
    options:
      show_root_heading: false
      show_root_toc_entry: false
      members: false

## Files and folders

::: brainfilter.filetypes.BidsFile
    options:
      heading_level: 3

::: brainfilter.filetypes.BidsDirectory
    options:
      heading_level: 3

::: brainfilter.filetypes.BidsCodeDirectory
    options:
      heading_level: 3

## JSON files

A JSON file is a mapping of its content. On a writable path
(`mode="w"`), setting or deleting a key writes the file at once, in one
atomic replace, or at the end of the transaction it is in.

::: brainfilter.filetypes.BidsJSONFile
    options:
      heading_level: 3
      inherited_members: true
      show_category_heading: false
      members: [__getitem__, get, keys, values, items, as_dict,
                __setitem__, __delitem__, update, write]

::: brainfilter.filetypes.BidsSidecarFile
    options:
      heading_level: 3

::: brainfilter.filetypes.BidsDatasetDescriptionFile
    options:
      heading_level: 3

::: brainfilter.filetypes.BidsTableSidecarFile
    options:
      heading_level: 3

## TSV files

A TSV file is a mapping of its columns, each typed from its sidecar's
`Format` (or else from its values). See also
[`Table`][brainfilter.Table].

::: brainfilter.filetypes.BidsTSVFile
    options:
      heading_level: 3
      inherited_members: true
      show_category_heading: false
      members: [__getitem__, get, keys, values, items, columns, rows,
                as_dict, as_list, as_dataframe, __setitem__, __delitem__,
                write]

## Tables and their sidecars

The tabular files BIDS names, and the JSON sidecar of each.

::: brainfilter.filetypes.BidsParticipantsFile
    options:
      heading_level: 3

::: brainfilter.filetypes.BidsParticipantsSidecarFile
    options:
      heading_level: 3

::: brainfilter.filetypes.BidsSessionsFile
    options:
      heading_level: 3

::: brainfilter.filetypes.BidsSessionsSidecarFile
    options:
      heading_level: 3

::: brainfilter.filetypes.BidsSamplesFile
    options:
      heading_level: 3

::: brainfilter.filetypes.BidsSamplesSidecarFile
    options:
      heading_level: 3

::: brainfilter.filetypes.BidsScansFile
    options:
      heading_level: 3

::: brainfilter.filetypes.BidsScansSidecarFile
    options:
      heading_level: 3

::: brainfilter.filetypes.BidsPhenotypeFile
    options:
      heading_level: 3

::: brainfilter.filetypes.BidsPhenotypeSidecarFile
    options:
      heading_level: 3

## Data files

The images that have shortcuts to the files that come with them. Any data
file has them under [`companion`][brainfilter.BidsPath.companion].

::: brainfilter.filetypes.BidsDwiFile
    options:
      heading_level: 3
      show_category_heading: false

::: brainfilter.filetypes.BidsBoldFile
    options:
      heading_level: 3
      show_category_heading: false

::: brainfilter.filetypes.BidsAslFile
    options:
      heading_level: 3
      show_category_heading: false

## Async file types

Each class above has an `AsyncBids...` counterpart, a subclass of
[`AsyncBidsPath`][brainfilter.AsyncBidsPath], whose I/O members are
coroutines. Python cannot await indexing, so the mappings of the JSON and
TSV files have coroutine methods instead (`get`, `has`, `set`, `delete`).
Those that add members to their family root are below; the others are
named alike (`AsyncBidsSidecarFile`, `AsyncBidsParticipantsFile`, ...).

::: brainfilter.filetypes.AsyncBidsJSONFile
    options:
      heading_level: 3
      inherited_members: true
      show_category_heading: false
      members: [get, has, keys, values, items, as_dict, set, delete,
                update, write]

::: brainfilter.filetypes.AsyncBidsTSVFile
    options:
      heading_level: 3
      inherited_members: true
      show_category_heading: false
      members: [get, has, keys, values, items, columns, rows, as_dict,
                as_list, as_dataframe, set, delete, write]

::: brainfilter.filetypes.AsyncBidsDwiFile
    options:
      heading_level: 3
      show_category_heading: false

::: brainfilter.filetypes.AsyncBidsBoldFile
    options:
      heading_level: 3
      show_category_heading: false

::: brainfilter.filetypes.AsyncBidsAslFile
    options:
      heading_level: 3
      show_category_heading: false

## Pure file types

Each class above also has a `PureBids...` counterpart, a subclass of
[`PureBidsPath`][brainfilter.PureBidsPath] (`PureBidsSidecarFile`,
`PureBidsDwiFile`, ...). A pure path does no I/O, so these add nothing to
their root but their type, for `isinstance`.
