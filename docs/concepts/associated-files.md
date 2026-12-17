# Associated files

A [`BidsFilter`](../api/filtering.md#brainfilter.BidsFilter) is a pattern on
names: it selects the files whose names match, and nothing else. A recording
selected that way is rarely enough on its own. Its parameters may sit in a
sidecar at the top of the dataset, its events in a file of their own, and the
tables of its session, subject and dataset describe where it belongs. The
`associated` option adds those files to a selection. This page says which
files come along with which, and why.

## The option

`associated` is an option of a filter, like `folders` and `bidsignore`, and
`select()` and `ds.with_filter()` take it too, over the filter's own. It takes:

- `False` (the default): nothing is added, and a selection holds exactly the
  matches;
- `True`: files of every kind but `other` are added;
- a kind, or a set of kinds, among those of
  [`PureBidsPath.kind`](../api/purebidspath.md#brainfilter.PureBidsPath): `"data"`,
  `"companion"`, `"sidecar"`, `"table"` and `"dataset"`. Only files of those
  kinds are added.

```pycon
>>> from brainfilter import BidsFilter
>>> listing = [
...     "dataset_description.json",
...     "README",
...     "participants.tsv",
...     "participants.json",
...     "task-rest_bold.json",
...     "sub-01/sub-01_sessions.tsv",
...     "sub-01/ses-1/sub-01_ses-1_scans.tsv",
...     "sub-01/ses-1/func/sub-01_ses-1_task-rest_bold.nii.gz",
...     "sub-01/ses-1/func/sub-01_ses-1_task-rest_bold.json",
...     "sub-01/ses-1/func/sub-01_ses-1_task-rest_events.tsv",
...     "sub-01/ses-1/func/sub-01_ses-1_task-rest_sbref.nii.gz",
...     "sub-01/ses-1/anat/sub-01_ses-1_T1w.nii.gz",
...     "sub-02/ses-1/func/sub-02_ses-1_task-rest_bold.nii.gz",
... ]
>>> image = BidsFilter(sub="01", suffix="bold", extension=".nii.gz")
>>> image.select(listing)
['sub-01/ses-1/func/sub-01_ses-1_task-rest_bold.nii.gz']
>>> for name in image.select(listing, associated=True):
...     print(name)
README
dataset_description.json
participants.json
participants.tsv
sub-01/ses-1/func/sub-01_ses-1_task-rest_bold.json
sub-01/ses-1/func/sub-01_ses-1_task-rest_bold.nii.gz
sub-01/ses-1/func/sub-01_ses-1_task-rest_events.tsv
sub-01/ses-1/func/sub-01_ses-1_task-rest_sbref.nii.gz
sub-01/ses-1/sub-01_ses-1_scans.tsv
sub-01/sub-01_sessions.tsv
task-rest_bold.json
>>> for name in image.select(listing, associated={"sidecar"}):
...     print(name)
sub-01/ses-1/func/sub-01_ses-1_task-rest_bold.json
sub-01/ses-1/func/sub-01_ses-1_task-rest_bold.nii.gz
task-rest_bold.json
```

## What comes along with what

Association starts from the matched files. Each file brings the files
related to it, by the rules of the table, and each file it adds brings its
own, until nothing more is added. A file whose kind is not asked for is not
added, and so brings nothing.

| From a file of kind … | come along |
|---|---|
| any kind but `sidecar` | its JSON sidecars, at every level up to its dataset root, by [inheritance](inheritance.md): what `path.sidecars` finds |
| `data` | the companions of its recording, by inheritance where the schema allows it: what `path.companions` finds (events, physiological recordings, channels, gradient tables, the `scans.tsv` and `sessions.tsv` that apply, ...) |
| `data` | the other parts of its recording: the files with its name and another extension, of kind `data` (the `.vmrk` and `.eeg` of a BrainVision `.vhdr`, the `.fdt` of an EEGLAB `.set`) |
| `data` | the images of its group, in its folder and with its entities: a `bold`, `cbv`, `phase` or `dwi` image brings its `sbref`, an `asl` series its `m0scan`, an `svs` or `mrsi` scan its `mrsref`, a `phasediff` fieldmap its `magnitude1` and `magnitude2` |
| `data` | the `scans.tsv` of its session (or of its subject, without sessions), the `sessions.tsv` of its subject, in its dataset, and `participants.tsv` |
| `companion`, or `table` but `participants.tsv` | the `sessions.tsv` of its subject, and no `scans.tsv` |
| any kind | the `dataset` files: `dataset_description.json`, `README`, `CHANGES`, `LICENSE`, `CITATION.cff` |

A few consequences follow from the table:

- A sidecar brings only the dataset's files. Selecting
  `*_bold.json` does not bring the images it describes.
- The images of a group go one way, from the recording to the images
  acquired with it: an `m0scan` does not bring the ASL series.
- An events file lists no recording, so it brings the `sessions.tsv` of its
  subject but not the `scans.tsv` of its session, which lists recordings.
- The dataset's files come whenever anything is selected, and only then.

```pycon
>>> for name in BidsFilter(sub="01", suffix="events").select(listing, associated=True):
...     print(name)
README
dataset_description.json
sub-01/ses-1/func/sub-01_ses-1_task-rest_events.tsv
sub-01/sub-01_sessions.tsv
>>> BidsFilter(sub="03").select(listing, associated=True)
[]
```

For one data file, what comes along is its `sidecars` and the `companions`
of its recording (see
[Companions and fieldmaps](../tutorials/associated-files.md)), the rest of
the table, and what those files bring in turn: the sidecars of its
companions and tables, for instance. A file inside a directory recording
(`*_meg.ds/`, `*.ome.zarr/`) brings what the recording brings.

## Datasets within a dataset

The listing root is a dataset root, and so is each folder of the listing
that holds a `dataset_description.json`, and each `derivatives/<pipeline>/`
folder, with a description or without, as for `path.sidecars`. Sidecars and
companions are found up to the nearest root, as for
[inheritance](inheritance.md), and the `scans.tsv` and `sessions.tsv` of a
file are those of the subject and session folders of its nearest root.
`participants.tsv` and the dataset's files are those of the nearest root
and of every root above it: a file of a derivative dataset brings the
description, `README` and `participants.tsv` of its pipeline, and those of
the raw dataset.

## What is never added

Association adds only files that the listing considers. A hidden file, a
file of an optional folder (`derivatives`, `sourcedata`, `code`, `stimuli`)
not requested with `folders`, and a file that `.bidsignore` names never come
along, whatever they describe. A file of kind `other` is never added either.
And association only adds: every match stays in the selection, whatever
kinds are asked for, and a filter's `exclude` does not apply to what comes
along. So `BidsFilter(exclude="*.json")` drops `dataset_description.json`,
and `associated={"dataset"}` brings it back; to keep the sidecars out of a
selection with association, leave `"sidecar"` out of `associated`.

A sidecar that `.bidsignore` names still gives its values to a sidecar
filter (`RepetitionTime=2`), as it describes the files below it, but it
is not returned. `bidsignore=False` returns it. In the same way, only the
recordings the listing considers tell whether a photo, a head shape or
markers with an acquisition label needs that label: on a dataset whose
`.bidsignore` names recordings, what comes along may then differ from what
`path.companions` finds, which sees every recording of the store.

Fieldmaps (`IntendedFor`, `B0FieldIdentifier`) do not come along yet: the
`fieldmaps` of a path finds those of one image
([#90](https://github.com/brainspresso/brainfilter/issues/90)).

## No file is read

Association works on names alone, as a filter does: the same rules on a
listing of strings and on a dataset. `ds.with_filter(f, associated=True)`
lists the dataset as `ds.with_filter(f)` does, and leaves out the subject and
session folders in which nothing can match, since nothing that comes along lies in
them: a file brings files of its own folders and of the folders above.

One case needs a look into such a folder. A photo, a head shape or markers
with an acquisition label (`acq-NAS`) applies to every recording when no
recording it may describe has that label, and to the recordings with the
label otherwise (see [Companions and fieldmaps](../tutorials/associated-files.md)).
When such a file comes along for want of a recording with its label, the
walk lists the folders it left out below that file, until it finds one or
has listed them all. So the files of
`ds.with_filter(f, associated=True).rglob("*")` are always what `f.select()`
returns of the whole listing.

This has a cost. A photo of the nasion (`sub-01/sub-01_acq-NAS_photo.jpg`)
at the level of a subject, whose label no recording has, makes the walk list
every session of that subject it left out, to find that none has it: with
`BidsFilter(ses="1", associated=True)`, every session of every subject that
has such a photo is listed. Leaving `"companion"` out of `associated`, or
the photos out of the listing, avoids it.
