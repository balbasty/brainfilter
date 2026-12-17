# Filtering a local dataset

A [`BidsFilter`][brainfilter.BidsFilter] describes which part of a BIDS dataset you
want. This tutorial builds filters for the situations that come up most often:
picking subjects and sessions, picking a kind of recording, matching on the
entities in a file name, on the values in the sidecars and on the
participants table, cutting a selection down with patterns, and combining
filters. The
examples use the small dataset from [First steps](../getting-started/first-steps.md)
(the collapsed script on that page creates it), opened as `ds`.

```pycon
>>> from brainfilter import BidsPath, BidsFilter
>>> ds = BidsPath("ds")
```

A filter never changes the dataset, and it holds no reference to one. It is a
pattern on the names of files, as a glob is: it tests one name at a time, and
reads nothing to do so. `ds.with_filter(f)` applies it: it returns the
dataset seen through the filter, whose listings (`iterdir()`, `glob()`,
`rglob()`, `walk()`) keep exactly the files whose names match, and the
folders that may hold some. `ds.with_filter(...)` also builds the filter from
keywords: `ds.with_filter(sub="01")` is `ds.with_filter(BidsFilter(sub="01"))`.
The examples below each try a new pattern once, so they pass keywords, and
build a `BidsFilter` only to reuse or combine one. A filter ranges over every kind of file, the sidecars and
tables as much as the images, so to keep the output short the examples below
print only the image files of `rglob("*")`, sorted, through a small helper.
Later in the tutorial the helper is dropped, to look at the other files.

```pycon
>>> def images(paths):
...     print(
...         *sorted(
...             p.relative_to(ds).as_posix() for p in paths if p.name.endswith(".nii.gz")
...         ),
...         sep="\n",
...     )
```

A listing also takes the filter for one call, as `filter=`:
`ds.rglob("*", filter=f)` lists what `ds.with_filter(f).rglob("*")` lists.
It is handy for a one-off question; each call lists the dataset afresh, so
for repeated listings keep the path `with_filter` returns.

```pycon
>>> images(ds.rglob("*", filter=BidsFilter(sub="01", suffix="T2w")))
sub-01/ses-1/anat/sub-01_ses-1_acq-fse_T2w.nii.gz
>>> images(ds.with_filter(sub="01", suffix="T2w").rglob("*"))
sub-01/ses-1/anat/sub-01_ses-1_acq-fse_T2w.nii.gz
```

## Subjects and sessions

The `sub` and `ses` keywords take a label, or several labels. Several
labels can come in any iterable but a string -- a list, a tuple, a set, a
`range`, even a generator -- and a file matches if it has any of them. A
label can be written with or without its `sub-` or `ses-` prefix.

```pycon
>>> images(ds.with_filter(sub="01", datatype="anat", suffix="T2w").rglob("*"))
sub-01/ses-1/anat/sub-01_ses-1_acq-fse_T2w.nii.gz
>>> images(
...     ds.with_filter(sub=["sub-01", "sub-02"], datatype="anat", suffix="T2w").rglob("*")
... )
sub-01/ses-1/anat/sub-01_ses-1_acq-fse_T2w.nii.gz
sub-02/ses-1/anat/sub-02_ses-1_acq-fse_T2w.nii.gz
```

Labels in BIDS are text, and a subject called `01` is not the same text as
`1`. For the common case of zero-padded numbers, an integer matches by value:
`sub=1` selects `sub-1`, `sub-01` and `sub-001`, but never `sub-10` or
`sub-1a`. A string, in contrast, matches exactly.

```pycon
>>> images(ds.with_filter(sub=1, datatype="anat", suffix="T2w").rglob("*"))
sub-01/ses-1/anat/sub-01_ses-1_acq-fse_T2w.nii.gz
>>> images(ds.with_filter(sub="1", datatype="anat", suffix="T2w").rglob("*"))
```

The second call prints nothing, because the dataset has no subject whose label
is exactly `1`. When you write the label as it appears in the dataset, either
form works, and the integer form is convenient when the labels are only
numbers.

Sessions work in the same way, and combine with subjects. The filter below asks
for the second session of subjects 1 and 10, and only subject 10 has one.

```pycon
>>> images(ds.with_filter(sub=[1, 10], ses=2, suffix="T2w").rglob("*"))
sub-10/ses-2/anat/sub-10_ses-2_acq-fse_T2w.nii.gz
```

To keep everyone except a few subjects, wrap them in `Not`, which keeps
whatever the value it is given does not:

```pycon
>>> from brainfilter import Not
>>> images(ds.with_filter(sub=Not([1, 10]), datatype="anat", suffix="T2w").rglob("*"))
sub-02/ses-1/anat/sub-02_ses-1_acq-fse_T2w.nii.gz
```

## Datatypes, suffixes and tasks

A *datatype* is the folder a recording lives in (`anat`, `func`, `dwi`, ...),
and a *suffix* is the last part of its name (`T1w`, `bold`, `events`). Both
take a value or a list, and `task` selects on the `task-` entity of
functional recordings.

```pycon
>>> images(ds.with_filter(sub=2, datatype="func").rglob("*"))
sub-02/ses-1/func/sub-02_ses-1_task-nback_bold.nii.gz
sub-02/ses-1/func/sub-02_ses-1_task-rest_bold.nii.gz
>>> images(ds.with_filter(sub=2, task="rest").rglob("*"))
sub-02/ses-1/func/sub-02_ses-1_task-rest_bold.nii.gz
>>> images(ds.with_filter(sub=2, suffix=["T1w", "T2w"]).rglob("*"))
sub-02/ses-1/anat/sub-02_ses-1_acq-fse_T2w.nii.gz
sub-02/ses-1/anat/sub-02_ses-1_acq-mprage_run-01_T1w.nii.gz
sub-02/ses-1/anat/sub-02_ses-1_acq-mprage_run-02_T1w.nii.gz
```

Filters combine with "and": a file is kept only if it passes every one of
them. This has a consequence worth knowing about. A filter on an entity
rejects the files that do not have that entity at all, whatever their kind.
Asking for `task="rest"` therefore drops the anatomical images of the
subject, since an anatomical image has no task, and so is its `sessions.tsv`;
the third example above is the way to ask for anatomy and function in one
go.

## Other entities

Any other entity of the BIDS specification can be given as a keyword of its
own name, such as `acq`, `run`, `echo`, `dir` or `space`.

```pycon
>>> images(ds.with_filter(sub=2, datatype="anat", acq="mprage").rglob("*"))
sub-02/ses-1/anat/sub-02_ses-1_acq-mprage_run-01_T1w.nii.gz
sub-02/ses-1/anat/sub-02_ses-1_acq-mprage_run-02_T1w.nii.gz
>>> images(ds.with_filter(sub=2, datatype="anat", run=[2]).rglob("*"))
sub-02/ses-1/anat/sub-02_ses-1_acq-mprage_run-02_T1w.nii.gz
```

Entities that count things (`run`, `echo`, `flip`, `inv`, `split` and `chunk`)
are always compared by number, so `run=1`, `run="1"` and `run="01"` all select
`run-01`. For the other entities, a string must match the text of the label,
and an integer matches by value, as it does for subjects.

Keywords are checked when the filter is built, so a misspelled entity fails
immediately instead of silently selecting nothing. For an entity that is not
part of the specification, pass a dictionary:
`BidsFilter(entities={"myentity": "value"})`.

## Globs and regexes

A label can also be matched against a pattern. On a name (an entity label,
the datatype, suffix, extension or kind), a string with `*`, `?` or `[` is a
glob, matched on the whole label, case-sensitively as BIDS names are. A BIDS
label is alphanumeric, so it never holds these characters, and a plain label
matches as before. A regular expression is given as a compiled `re.Pattern`
or as a [`Regex`][brainfilter.Regex].

```pycon
>>> images(ds.with_filter(datatype="anat", suffix="T2w", sub="0*").rglob("*"))
sub-01/ses-1/anat/sub-01_ses-1_acq-fse_T2w.nii.gz
sub-02/ses-1/anat/sub-02_ses-1_acq-fse_T2w.nii.gz
>>> images(ds.with_filter(sub=2, datatype="anat", acq="mp*", run=1).rglob("*"))
sub-02/ses-1/anat/sub-02_ses-1_acq-mprage_run-01_T1w.nii.gz
```

Sidecar values and `participants.tsv` cells are another matter: there, a
string is always literal text, because values do hold these characters (a
Siemens `SequenceName` starts with `*`, a `SeriesDescription` may read
`T1 [ND]`). To match a value against a glob, ask for one with
[`Glob`][brainfilter.Glob]: `SequenceName=Glob("*tfl*")`. `Glob` works on
labels too, where it is the same as the plain string.

A pattern is matched against the label without its entity key. For a subject,
that means `01` and not `sub-01`. A regular expression must match the *whole*
label, which differs from the behaviour of `re.search` and is the behaviour
people usually mean. The pattern `1` therefore matches the label `1` and
nothing else; it does not match `01`, and it certainly does not match `10`.

```pycon
>>> import re
>>> images(
...     ds.with_filter(sub=re.compile("0[12]"), datatype="anat", suffix="T2w").rglob("*")
... )
sub-01/ses-1/anat/sub-01_ses-1_acq-fse_T2w.nii.gz
sub-02/ses-1/anat/sub-02_ses-1_acq-fse_T2w.nii.gz
>>> images(ds.with_filter(sub=re.compile("1"), datatype="anat", suffix="T2w").rglob("*"))
```

When a partial match is what you want, say so with `Regex(..., full=False)`,
which finds the pattern anywhere in the label.

```pycon
>>> from brainfilter import Regex
>>> images(
...     ds.with_filter(sub=Regex("1", full=False), datatype="anat", suffix="T2w").rglob("*")
... )
sub-01/ses-1/anat/sub-01_ses-1_acq-fse_T2w.nii.gz
sub-10/ses-1/anat/sub-10_ses-1_acq-fse_T2w.nii.gz
sub-10/ses-2/anat/sub-10_ses-2_acq-fse_T2w.nii.gz
```

A list may mix plain values, globs and regexes, and selects a label that
matches any of them. A set does the same, and so does a function that takes
the label and says whether it matches, such as
`run=lambda run: int(run) > 1`.

## With or without an entity

A filter on an entity keeps only the files that have it, as the section on
tasks pointed out. Sometimes the files you want are precisely those without
it, or those with it whatever its label. Two markers say so: `Missing`
selects the files that do not have the entity, and `Present` the files that
have it with any label. Here are the images of subject 2
with no run number, and then those with one.

```pycon
>>> from brainfilter import Missing, Present
>>> images(ds.with_filter(sub=2, run=Missing).rglob("*"))
sub-02/ses-1/anat/sub-02_ses-1_acq-fse_T2w.nii.gz
sub-02/ses-1/func/sub-02_ses-1_task-nback_bold.nii.gz
sub-02/ses-1/func/sub-02_ses-1_task-rest_bold.nii.gz
>>> images(ds.with_filter(sub=2, run=Present).rglob("*"))
sub-02/ses-1/anat/sub-02_ses-1_acq-mprage_run-01_T1w.nii.gz
sub-02/ses-1/anat/sub-02_ses-1_acq-mprage_run-02_T1w.nii.gz
```

`Missing` and `Present` are the markers `typing.Never` and
`typing.Required` under other names, so those work the same (on Python
3.10, which lacks them, import them from `typing_extensions`). `Missing`
works on `datatype`, `suffix` and `extension` too: `datatype=Missing` keeps
the files that are not below a datatype folder. `None` is the default of every
keyword and applies no filter, so `acq=None` is the same as leaving `acq`
out. It is never one value among others: write "no acquisition label" as
`Missing`, and `acq={None, "fse"}` raises a `TypeError` saying so. A marker
can sit in a set beside ordinary values. The filter below keeps the images that have no
acquisition label, together with those acquired with the `fse` sequence.

```pycon
>>> images(ds.with_filter(sub=2, acq={Missing, "fse"}).rglob("*"))
sub-02/ses-1/anat/sub-02_ses-1_acq-fse_T2w.nii.gz
sub-02/ses-1/func/sub-02_ses-1_task-nback_bold.nii.gz
sub-02/ses-1/func/sub-02_ses-1_task-rest_bold.nii.gz
```

`Not` turns any of these values around. A file that lacks the entity
passes `Not(x)` unless `x` itself keeps such a file, so `acq=Not("fse")`
keeps the images with no acquisition label as well as the others, while
`Not(Missing)` keeps exactly the files that have the entity, as `Present` does.
`Not` goes around the whole value, `Not({"fse", "mprage"})`, and works on
the sidecar and participants filters as well.

```pycon
>>> images(ds.with_filter(sub=2, acq=Not("fse")).rglob("*"))
sub-02/ses-1/anat/sub-02_ses-1_acq-mprage_run-01_T1w.nii.gz
sub-02/ses-1/anat/sub-02_ses-1_acq-mprage_run-02_T1w.nii.gz
sub-02/ses-1/func/sub-02_ses-1_task-nback_bold.nii.gz
sub-02/ses-1/func/sub-02_ses-1_task-rest_bold.nii.gz
```

An empty collection of values is no filter at all, as `None` is:
`sub=[]`, `sub=set()` and `sub=()` keep every subject. So a set of subjects
computed elsewhere that comes out empty selects the whole dataset, not none
of it. To select no subject, say so with `Not(set())`, which matches no
file at all, or check for an empty set before building the filter.

## Values in the sidecars

The parameters of a recording live in its JSON sidecars, and a filter can
select on them too. A keyword that starts with a capital letter names a
sidecar field, and the value it is compared with is the one the
recording's merged sidecar holds, the nearest sidecar winning as it does for
[`sidecar`](read-metadata.md). In the example dataset, the resting-state
recordings take their repetition time of 2 seconds from the top-level
`task-rest_bold.json`, while the *n*-back recordings have sidecars of their
own that say 1.5.

```pycon
>>> images(ds.with_filter(sub=2, RepetitionTime=1.5).rglob("*"))
sub-02/ses-1/func/sub-02_ses-1_task-nback_bold.nii.gz
>>> images(ds.with_filter(sub=2, RepetitionTime=2).rglob("*"))
sub-02/ses-1/func/sub-02_ses-1_task-rest_bold.nii.gz
```

A plain value is compared with `==`, so the integer `2` matches the `2.0` of
the sidecar, while a string has to match exactly. A function of the value
expresses a condition, and the markers of the previous section ask whether a
field is there at all.

```pycon
>>> images(ds.with_filter(sub=2, EchoTime=lambda echo: echo < 0.01).rglob("*"))
sub-02/ses-1/anat/sub-02_ses-1_acq-mprage_run-01_T1w.nii.gz
sub-02/ses-1/anat/sub-02_ses-1_acq-mprage_run-02_T1w.nii.gz
>>> images(ds.with_filter(sub=2, RepetitionTime=Missing).rglob("*"))
sub-02/ses-1/anat/sub-02_ses-1_acq-fse_T2w.nii.gz
sub-02/ses-1/anat/sub-02_ses-1_acq-mprage_run-01_T1w.nii.gz
sub-02/ses-1/anat/sub-02_ses-1_acq-mprage_run-02_T1w.nii.gz
```

The function is only asked about recordings that have the field, and one that
fails on a value of the wrong type (a comparison between a number and a
string, say) does not match it rather than stopping the walk. Two forms
differ from the label filters, because a sidecar value need not be text. A
list (or a tuple) is a value in its own right, compared as a whole, so
`SliceTiming=[0.0, 0.5]` selects the recordings with exactly those slice
times; to accept one of several values, put them in a set, as in
`PhaseEncodingDirection={"j", "j-"}`. And `None` in a set matches a field
whose value is the JSON `null` (`IntendedFor={None}`), while `Missing` matches
one that is absent; `None` on its own, as everywhere, applies no filter. A field whose
name is not a valid keyword goes in a dictionary instead:
`BidsFilter(sidecar={"Field-Name": 1})`.

A sidecar filter tests every kind of file, as the other filters do. The
value of a file is that of its merged sidecar, and a JSON sidecar is its own
nearest sidecar, so the filter matches the sidecars that hold the value as
well as the recordings they describe:

```pycon
>>> files = ds.with_filter(sub=2, RepetitionTime=1.5).rglob("*", type="file")
>>> print(*sorted(p.relative_to(ds).as_posix() for p in files), sep="\n")
sub-02/ses-1/func/sub-02_ses-1_task-nback_bold.json
sub-02/ses-1/func/sub-02_ses-1_task-nback_bold.nii.gz
```

A file that no sidecar describes, such as `README`, has none of the fields.
The sidecars are read only for the files that pass every other filter, and
each file is read once. They are found within the dataset: the folder that
was listed is a dataset root, and so is each folder below it that holds a
`dataset_description.json`, and each `derivatives/<pipeline>/` folder.

## Participants

The `participants` keyword filters on the columns of `participants.tsv`, and
keeps the files of the subjects whose row passes every condition. The
values take the same forms as for sidecars, and they are compared with the
typed values of the table, so the ages below are numbers.

```pycon
>>> images(
...     ds.with_filter(participants={"age": lambda age: age > 28}, suffix="T2w").rglob("*")
... )
sub-01/ses-1/anat/sub-01_ses-1_acq-fse_T2w.nii.gz
sub-02/ses-1/anat/sub-02_ses-1_acq-fse_T2w.nii.gz
>>> images(ds.with_filter(participants={"sex": "F"}, suffix="T2w").rglob("*"))
sub-01/ses-1/anat/sub-01_ses-1_acq-fse_T2w.nii.gz
sub-10/ses-1/anat/sub-10_ses-1_acq-fse_T2w.nii.gz
sub-10/ses-2/anat/sub-10_ses-2_acq-fse_T2w.nii.gz
```

A cell written `n/a` reads as `None`, so `{None}` selects the subjects whose
value is missing, and a condition on the value does not match them.
`Present` asks for the column to exist, and `Missing` for it not to. A subject that has
no row in the table is left out, while a file without a subject, such as
`README`, has no row to look at: every column is missing for it. The filter
combines with `sub` and the other keywords: a file is kept only if it passes
them all. A dataset
without a `participants.tsv` cannot answer the question, and filtering it on
participants raises `FileNotFoundError`.

## Include and exclude

The keywords so far look at the parts of a file name. When a rule is easier to
state about the whole path, `include` and `exclude` match against the path
relative to the dataset root. A string is a glob, which must match the entire
path, and a compiled regex is searched for anywhere in it.

```pycon
>>> images(ds.with_filter(sub=2, include="*/func/*").rglob("*"))
sub-02/ses-1/func/sub-02_ses-1_task-nback_bold.nii.gz
sub-02/ses-1/func/sub-02_ses-1_task-rest_bold.nii.gz
>>> images(ds.with_filter(sub=2, exclude=re.compile("run-02|task-nback")).rglob("*"))
sub-02/ses-1/anat/sub-02_ses-1_acq-fse_T2w.nii.gz
sub-02/ses-1/anat/sub-02_ses-1_acq-mprage_run-01_T1w.nii.gz
sub-02/ses-1/func/sub-02_ses-1_task-rest_bold.nii.gz
```

These are conditions like the others: a file is kept when its path matches
`include` and does not match `exclude`, whatever its kind, and no file is
protected (`exclude="*.json"` drops `dataset_description.json` too), and
`Not` turns the patterns around (`include=Not("*.json")` is
`exclude="*.json"`). A
recording stored as a folder, such as a CTF `*_meg.ds`, is matched on the
path of that folder, so it is kept or dropped whole: `exclude="*.meg4"`
removes nothing from it, and `exclude="*_meg.ds"` removes all of it.

## Combining filters

The keywords of one filter all have to agree: a file is kept only if it
passes every one of them. To ask for one thing or another, or for one thing
but not another, combine filters with the operators `|` (or), `&` (and) and
`~` (not). Each filter keeps its own keywords, and the combination is a
filter in its own right, which `ds.with_filter()` and `select()` accept like
any other. Here are the T1-weighted images of subject 1 together with
the resting-state recordings of every subject, which no single filter can
ask for.

```pycon
>>> anatomy = BidsFilter(sub=1, suffix="T1w")
>>> rest = BidsFilter(task="rest")
>>> images(ds.with_filter(anatomy | rest).rglob("*"))
sub-01/ses-1/anat/sub-01_ses-1_acq-mprage_run-01_T1w.nii.gz
sub-01/ses-1/anat/sub-01_ses-1_acq-mprage_run-02_T1w.nii.gz
sub-01/ses-1/func/sub-01_ses-1_task-rest_bold.nii.gz
sub-02/ses-1/func/sub-02_ses-1_task-rest_bold.nii.gz
sub-10/ses-1/func/sub-10_ses-1_task-rest_bold.nii.gz
sub-10/ses-2/func/sub-10_ses-2_task-rest_bold.nii.gz
```

`Not` turns one value around, and `~` a whole filter. That says what no
value can: below are the T2-weighted images of every session but the second
session of subject 10, a pair of labels that `Not` on `sub` or on `ses`
alone would not single out.

```pycon
>>> images(ds.with_filter(BidsFilter(suffix="T2w") & ~BidsFilter(sub=10, ses=2)).rglob("*"))
sub-01/ses-1/anat/sub-01_ses-1_acq-fse_T2w.nii.gz
sub-02/ses-1/anat/sub-02_ses-1_acq-fse_T2w.nii.gz
sub-10/ses-1/anat/sub-10_ses-1_acq-fse_T2w.nii.gz
```

The operators follow Python's precedence, `~` before `&` before `|`, and a
combination prints as it is written, with the parentheses it needs.

```pycon
>>> BidsFilter(datatype="func") & ~(BidsFilter(task="rest") | BidsFilter(sub=10))
BidsFilter(datatype='func') & ~(BidsFilter(task='rest') | BidsFilter(sub=10))
```

A file is kept when the combination of what each filter says about its name
holds, and it is listed once. Below, the top-level `task-rest_bold.json` has
no subject, so neither side matches it.

```pycon
>>> files = ds.with_filter(
...     BidsFilter(sub=1, task="rest") | BidsFilter(sub=2, task="rest")
... ).rglob("*", type="file")
>>> print(*sorted(p.relative_to(ds).as_posix() for p in files), sep="\n")
sub-01/ses-1/func/sub-01_ses-1_task-rest_bold.nii.gz
sub-01/ses-1/func/sub-01_ses-1_task-rest_events.tsv
sub-02/ses-1/func/sub-02_ses-1_task-rest_bold.nii.gz
sub-02/ses-1/func/sub-02_ses-1_task-rest_events.tsv
```

Filters on sidecar values and on the participants table combine in the same
way. The filter below keeps the recordings of the male participant and the
*n*-back recordings of subject 10, whose sidecars set a repetition time of
1.5 seconds. Each sidecar is read once, however many filters ask about it,
and only when its values can change the answer.

```pycon
>>> male = BidsFilter(participants={"sex": "M"})
>>> images(ds.with_filter(male | BidsFilter(sub=10, RepetitionTime=1.5)).rglob("*"))
sub-02/ses-1/anat/sub-02_ses-1_acq-fse_T2w.nii.gz
sub-02/ses-1/anat/sub-02_ses-1_acq-mprage_run-01_T1w.nii.gz
sub-02/ses-1/anat/sub-02_ses-1_acq-mprage_run-02_T1w.nii.gz
sub-02/ses-1/func/sub-02_ses-1_task-nback_bold.nii.gz
sub-02/ses-1/func/sub-02_ses-1_task-rest_bold.nii.gz
sub-10/ses-1/func/sub-10_ses-1_task-nback_bold.nii.gz
sub-10/ses-2/func/sub-10_ses-2_task-nback_bold.nii.gz
```

`exclude` is a condition of the filter it is written in, as any keyword is.
Under `|`, a file that one side excludes is kept when the other side
matches it; under `&`, the `exclude` of every side applies; and `~` turns it
around, as it does any condition: `~BidsFilter(exclude="*.json")` matches the
JSON files alone.

```pycon
>>> no_json = BidsFilter(sub=1, task="nback", exclude="*.json")
>>> sorted(p.name for p in ds.with_filter(no_json).rglob("*", type="file"))
['sub-01_ses-1_task-nback_bold.nii.gz', 'sub-01_ses-1_task-nback_events.tsv']
>>> sorted(
...     p.name
...     for p in ds.with_filter(
...         no_json | BidsFilter(sub=1, extension=".json", task="nback")
...     ).rglob("*", type="file")
... )
['sub-01_ses-1_task-nback_bold.json', 'sub-01_ses-1_task-nback_bold.nii.gz', 'sub-01_ses-1_task-nback_events.tsv']
```

The keywords that say which part of a dataset is listed, `folders` and
`bidsignore` (both described below), apply to a combination as a whole: give
them on any one of its filters, or the same on several. Two filters that
give different values are an error.

## Optional folders

BIDS datasets often hold more than raw recordings. `derivatives`, `sourcedata`,
`code` and `stimuli` are left out unless they are requested, which keeps a
default selection to the raw data. Hidden files and folders, such as
`.datalad`, are never listed. Other top-level folders are listed like any
other, and their files are matched on their names as any file is.

```pycon
>>> files = ds.with_filter(sub=1, include="derivatives/*", folders="derivatives").rglob(
...     "*", type="file"
... )
>>> print(*sorted(p.relative_to(ds).as_posix() for p in files), sep="\n")
derivatives/fmriprep/sub-01/anat/sub-01_desc-preproc_T1w.nii.gz
derivatives/fmriprep/sub-01/anat/sub-01_space-MNI152NLin2009cAsym_desc-preproc_T1w.nii.gz
```

A requested folder is listed, and the filter applies inside it as anywhere
else. Each `derivatives/<pipeline>/` folder is the root of a dataset of its
own: the names below it are read from there, so `sub=1` matches
`derivatives/fmriprep/sub-01/...`. Ask for several folders with a list, such
as `folders=["derivatives", "code"]`; a name outside those four is an error
that lists the valid choices. `folders` (and `bidsignore`, below) are
defaults: `f.select(paths, folders=...)` overrides them for one call.

## Files the dataset ignores

A dataset can name files that the BIDS validator should not check in a
`.bidsignore` file at its root, written with the same patterns as a
`.gitignore`. Lines starting with `#` are comments, a pattern ending in `/`
names folders, a pattern containing a `/` is matched from the dataset root,
`**` stands for any number of folders, and a pattern starting with `!` brings
back a file that an earlier pattern left out. A dataset with the `.bidsignore`
below keeps its notes and its scanner logs out of every selection.

```text
# not part of the BIDS dataset
*_notes.txt
sub-*/logs/
```

A listing reads `.bidsignore` to decide which files it considers, and never
to decide which sidecars apply. A file that it names is never selected, and
a folder that it names is not listed. A sidecar that it names still
describes the files it applies to: its values count for a filter on sidecar
values, exactly as `path.sidecars` finds it. Dataset-level files, such as
`participants.tsv`, `README` and `phenotype/`, are considered whether
`.bidsignore` names them or not, and an ignored `participants.tsv` is still
read by a filter on participants.

To
see the files that the dataset ignores, build the filter with
`bidsignore=False`.

## Filtering a derivatives dataset

A pipeline such as fMRIPrep writes its outputs as a BIDS dataset of their own,
inside `derivatives`. To filter those outputs rather than the raw data, open
the derivatives dataset and filter it in the same way. Its folder names and
entities follow BIDS, so every keyword applies, including the entities that
only derivatives use, such as `space` and `desc`.

```pycon
>>> fmriprep = ds["derivatives"]["fmriprep"]
>>> files = fmriprep.with_filter(sub=1, space="MNI152NLin2009cAsym", desc="preproc").rglob(
...     "*", type="file"
... )
>>> print(*sorted(p.relative_to(fmriprep).as_posix() for p in files), sep="\n")
sub-01/anat/sub-01_space-MNI152NLin2009cAsym_desc-preproc_T1w.nii.gz
```

A filter run on the raw dataset does not descend into `derivatives` unless
the folder is requested with `folders=["derivatives"]`, as the previous
section showed. Filtering inside the derivatives dataset selects among its
files alone, and inherits nothing from the raw dataset above it.

## Every kind of file

So far the helper has hidden everything but the images. A filter is a
pattern on names, and it matches the sidecars, events tables and other files
of the dataset as it matches the images. Here is the complete result for the
*n*-back recording of one subject.

```pycon
>>> files = ds.with_filter(sub=1, task="nback").rglob("*", type="file")
>>> print(*sorted(p.relative_to(ds).as_posix() for p in files), sep="\n")
sub-01/ses-1/func/sub-01_ses-1_task-nback_bold.json
sub-01/ses-1/func/sub-01_ses-1_task-nback_bold.nii.gz
sub-01/ses-1/func/sub-01_ses-1_task-nback_events.tsv
```

These are the files whose names have `sub-01` and `task-nback`, whatever
their kind. The `scans.tsv` of the session has no task, and the files at the
root of the dataset have no subject, so none of them matches. Every file has
a *kind*, which [`PureBidsPath.kind`][brainfilter.PureBidsPath] tells from
its name and place, and the `kind` keyword selects on it: `data` for
recordings, `companion` for the files that describe recordings without being
their sidecars (events tables, `.bval`, the `*_photo.jpg` of a set-up, ...),
`sidecar` for JSON sidecars, `table` for the `participants`, `sessions` and
`scans` tables, `dataset` for `dataset_description.json`, `README` and the
like, and `other` for the rest.

```pycon
>>> files = ds.with_filter(sub=1, kind=Not("data")).rglob("*", type="file")
>>> print(*sorted(p.relative_to(ds).as_posix() for p in files), sep="\n")
sub-01/ses-1/anat/sub-01_ses-1_acq-mprage_run-01_T1w.json
sub-01/ses-1/anat/sub-01_ses-1_acq-mprage_run-02_T1w.json
sub-01/ses-1/func/sub-01_ses-1_task-nback_bold.json
sub-01/ses-1/func/sub-01_ses-1_task-nback_events.tsv
sub-01/ses-1/func/sub-01_ses-1_task-rest_events.tsv
sub-01/ses-1/sub-01_ses-1_scans.tsv
sub-01/sub-01_sessions.tsv
>>> files = ds.with_filter(
...     BidsFilter(sub=1, task="nback") | BidsFilter(kind="dataset")
... ).rglob("*", type="file")
>>> print(*sorted(p.relative_to(ds).as_posix() for p in files), sep="\n")
README
dataset_description.json
sub-01/ses-1/func/sub-01_ses-1_task-nback_bold.json
sub-01/ses-1/func/sub-01_ses-1_task-nback_bold.nii.gz
sub-01/ses-1/func/sub-01_ses-1_task-nback_events.tsv
```

A recording stored as a folder, such as a CTF `*_meg.ds` or an OME-Zarr
store, is one unit: every file inside it has the recording's entities,
suffix, extension and kind, and is kept or skipped with it.

## Adding the associated files

A filter selects the files it matches, and nothing else. A recording is
rarely of use alone, though: its sidecars, at every level of the dataset,
hold its parameters, its events say what happened during it, and the tables
of its session, subject and dataset describe where it belongs. The
`associated` option adds those files to the matches, by the
[inheritance principle](../concepts/inheritance.md), and the files they need
in turn. It is an option of the filter, which `ds.with_filter()` and
`select()` also take for one call.

```pycon
>>> nback = BidsFilter(sub=1, task="nback", kind="data")
>>> files = ds.with_filter(nback, associated=True).rglob("*", type="file")
>>> print(*sorted(p.relative_to(ds).as_posix() for p in files), sep="\n")
README
dataset_description.json
participants.tsv
sub-01/ses-1/func/sub-01_ses-1_task-nback_bold.json
sub-01/ses-1/func/sub-01_ses-1_task-nback_bold.nii.gz
sub-01/ses-1/func/sub-01_ses-1_task-nback_events.tsv
sub-01/ses-1/sub-01_ses-1_scans.tsv
sub-01/sub-01_sessions.tsv
```

`associated=True` adds files of every kind but `other`. A set of kinds adds
those alone: the sidecars and companions of the image, without the tables and
the dataset's files.

```pycon
>>> files = ds.with_filter(nback, associated={"sidecar", "companion"}).rglob(
...     "*", type="file"
... )
>>> print(*sorted(p.relative_to(ds).as_posix() for p in files), sep="\n")
sub-01/ses-1/func/sub-01_ses-1_task-nback_bold.json
sub-01/ses-1/func/sub-01_ses-1_task-nback_bold.nii.gz
sub-01/ses-1/func/sub-01_ses-1_task-nback_events.tsv
```

What comes along depends on the kind of file. A recording brings the
`scans.tsv` of its session, as above, but a companion, such as an events
file, brings the `sessions.tsv` of its subject alone: the `scans.tsv` lists
recordings, not their events.

```pycon
>>> files = ds.with_filter(sub=10, suffix="events", associated={"table"}).rglob(
...     "*", type="file"
... )
>>> print(*sorted(p.relative_to(ds).as_posix() for p in files), sep="\n")
sub-10/ses-1/func/sub-10_ses-1_task-nback_events.tsv
sub-10/ses-1/func/sub-10_ses-1_task-rest_events.tsv
sub-10/ses-2/func/sub-10_ses-2_task-nback_events.tsv
sub-10/ses-2/func/sub-10_ses-2_task-rest_events.tsv
sub-10/sub-10_sessions.tsv
```

Association only adds files: every match stays, whatever kinds are asked
for. It adds only files the listing considers, so a hidden file, a file of
an optional folder not in `folders` and a file `.bidsignore` names never come
along. [Associated files](../concepts/associated-files.md) lists what comes
along with what.

## Copy a selection

The dataset seen through a filter copies like a folder: its `copy()`
copies the files its `rglob("*", type="file")` lists, each to the same path
relative to the dataset under the destination, and makes only the folders
of those files. With `associated=True` the copy is a dataset of its own,
with its description and tables:

```pycon
>>> sub01 = ds.with_filter(nback, associated=True).copy("ds-nback")
>>> print(
...     *sorted(
...         p.relative_to(sub01).as_posix() for p in BidsPath(sub01).rglob("*", type="file")
...     ),
...     sep="\n",
... )
README
dataset_description.json
participants.tsv
sub-01/ses-1/func/sub-01_ses-1_task-nback_bold.json
sub-01/ses-1/func/sub-01_ses-1_task-nback_bold.nii.gz
sub-01/ses-1/func/sub-01_ses-1_task-nback_events.tsv
sub-01/ses-1/sub-01_ses-1_scans.tsv
sub-01/sub-01_sessions.tsv
```

The filter can be given to the call instead, as to a listing:
`ds.copy("ds-nback", filter=f)` copies what `ds.with_filter(f).copy("ds-nback")`
copies, and so do `copy_into()` and `download_to()`. Without a filter,
`copy()` copies the whole folder. The destination may be in another store
(a local selection uploaded to S3, a remote one downloaded, as
[Filtering a remote dataset](filter-remote.md#copy-a-selection) shows); the
files are copied several at a time, a file already there is overwritten,
and if a copy fails part way the files already copied stay. Onto a virtual
dataset (`with_filter(..., virtual=True)`), every file is checked first, and
nothing is written if the destination would not list one of them.

## Filtering a listing you already have

A filtered path lists the dataset itself, but a filter can also be applied
to a list of paths obtained some other way, with `select()`. It accepts path strings
relative to the dataset root, which is convenient when the listing comes from a
file, a database or a previous call.

```pycon
>>> listing = [
...     "sub-01/anat/sub-01_acq-mprage_run-1_T1w.nii.gz",
...     "sub-02/anat/sub-02_acq-mprage_run-1_T1w.nii.gz",
... ]
>>> BidsFilter(sub="01", datatype="anat", acq="mp*", run=[1, 2]).select(listing)
['sub-01/anat/sub-01_acq-mprage_run-1_T1w.nii.gz']
```

The same call accepts path objects together with the `root` they are under,
and returns the items it was given. That is the tool of choice when one
listing serves several filters, as the
[remote tutorial](filter-remote.md#reuse-one-listing-for-several-filters) shows.
Two details apply to `select()`: it expects files, as
`rglob("*", type="file")` lists them, and it returns the result sorted by
relative path.

Most filters only look at names, so they work on plain strings. The others
need something to read. A filter on participants reads `participants.tsv`
under `root`, a filter on sidecar values reads the sidecars of the listing,
from the path objects or under `root`, and a `.bidsignore` in the listing is
read when it is a path object or when `root` is given.

Two methods ask a filter about names without any listing. `f.matches(name)`
says whether a name relative to the dataset root matches: `True`, `False`, or
`None` when only a sidecar value or the participants table can tell. It tests
the name alone: a listing first ignores the hidden files and the optional
folders that were not requested, whatever they match.
`f.could_match(prefix)` says whether anything below a folder (`sub-01`,
`sub-01/ses-1/anat`), or among the files of a folder whose names begin with
whole `key-label` pairs (`sub-01/anat/sub-01_acq-mprage_`), may match:
`False` means that nothing there can, which is how a filtered path skips the
folders it need not list, at every level. The datatype of a file is that of
the datatype folder BIDS defines, directly in a `sub-<label>/` or
`sub-<label>/ses-<label>/` folder, whatever lies between it and the file: a
folder of a datatype name nested deeper (`sub-01/anat/func/`) is not a
datatype folder, and its files are `anat`. So `ds.with_filter(datatype="anat")`
never lists a `func` folder. In the same way, the files of a subject without
sessions have no session, and `ds.with_filter(ses="2")` does not list its
datatype folders: a name that contradicts its folders
(`sub-01/anat/sub-02_T1w.nii.gz`, `sub-01/anat/sub-01_ses-2_T1w.nii.gz`) is
not valid BIDS, and a filtered path may miss it, while `select` judges it on
its name.

```pycon
>>> f = BidsFilter(sub=1, suffix="T1w")
>>> f.matches("T1w.json"), f.matches("sub-01/anat/sub-01_T1w.json")
(False, True)
>>> BidsFilter(RepetitionTime=2).matches("sub-01/anat/sub-01_T1w.nii.gz") is None
True
>>> f.could_match("sub-02"), f.could_match("sub-01/ses-1")
(False, True)
```

## Where to go next

The [`BidsFilter`][brainfilter.BidsFilter] reference lists every keyword and the
complete rules. Reading the selected files, and the sidecars that go
with them, is covered by [Reading sidecars and tables](read-metadata.md), and
running the same filter against a dataset in the cloud only changes the path
you pass, as [Filtering a remote dataset](filter-remote.md) shows.
