# Paths and storage backends

Everything in brainfilter starts from a path. A dataset, a subject's directory,
an image and a sidecar are all the same kind of object, and the same few
spellings work whether the data is on your disk, in a bucket on S3, or behind
an HTTP server. This page explains what that object is, what it knows about a
BIDS name without ever touching storage, and how the same code reaches
different backends.

## Three families of path

brainfilter provides three path classes, which differ in what they are allowed
to do with storage.

| Class | Touches storage | Use it for |
|---|---|---|
| [`PureBidsPath`](../api/purebidspath.md#brainfilter.PureBidsPath) | never | working with names: building, parsing and editing paths |
| [`BidsPath`](../api/bidspath.md#brainfilter.BidsPath) | yes, synchronously | reading a dataset, listing it, and (opt in) writing |
| [`AsyncBidsPath`](../api/asyncbidspath.md#brainfilter.AsyncBidsPath) | yes, with `await` | the same, when you want to overlap many remote requests |

All three are built on the path classes of
[bagof-paths](https://github.com/bagofseeds/bagof-paths), which give every
backend the same `pathlib`-style interface, and add what is specific to BIDS on
top. You construct them from a string, a URL, or another path.

```python
from brainfilter import BidsPath

ds = BidsPath("/data/ds000224")  # a local directory
ds = BidsPath("s3://openneuro.org/ds000224")  # a bucket
ds = BidsPath("https://example.org/ds000224")  # a web server
```

## The class is chosen from the name

A path is not only a location. `BidsPath("ds/participants.tsv")` is a
participants table, and `BidsPath("ds/sub-01/func/sub-01_task-rest_bold.json")`
is a sidecar, and each of them has the methods that suit it: you can ask a
table for its columns and a JSON file for its keys. brainfilter picks the class
from the name of the path and the name of its parent directory, and only from
those. It does not look at the filesystem, so a file on a remote bucket, a
file that does not exist yet, and a file on your disk all get the same class.

```pycon
>>> from brainfilter import BidsPath, PureBidsPath, AsyncBidsPath
>>> type(BidsPath("ds/participants.tsv")).__name__
'BidsParticipantsFile'
>>> type(BidsPath("ds/dataset_description.json")).__name__
'BidsDatasetDescriptionFile'
>>> type(BidsPath("ds/sub-01/func/sub-01_task-rest_bold.json")).__name__
'BidsSidecarFile'
>>> type(PureBidsPath("ds/participants.tsv")).__name__
'PureBidsParticipantsFile'
>>> type(AsyncBidsPath("ds/participants.tsv")).__name__
'AsyncBidsParticipantsFile'
```

The class follows the path through every operation. A path built with `/`,
`parent` or any of the editors below is classified again from its new name, so
`ds / "participants.tsv"` is a table, and its `parent` is a plain directory
path. You never choose these specialised classes yourself. You construct one of the
three classes above, and the specialised class is what you receive.

## What a name says

BIDS packs a lot into a file name. In `sub-01_ses-1_T1w.nii.gz`, the
*entities* are the `key-label` pairs (`sub-01`, `ses-1`), the *suffix* is the
word before the extension (`T1w`), and the *extension* is everything from the
first dot (`.nii.gz`). The *datatype* is that of the datatype folder BIDS
defines (`anat`, `func`, `dwi`, and so on), directly in a `sub-<label>/` or
`sub-<label>/ses-<label>/` folder, which every file below it has, whatever
lies between; a folder of a datatype name nested deeper
(`sub-01/anat/func/`) is not a datatype folder. A path exposes each of them
as an attribute, computed from the name whenever you ask.

```pycon
>>> p = BidsPath("ds/sub-01/ses-1/anat/sub-01_ses-1_T1w.nii.gz")
>>> p.entities
{'sub': '01', 'ses': '1'}
>>> p.suffix, p.extension, p.datatype
('T1w', '.nii.gz', 'anat')
>>> p.basename
'sub-01_ses-1_T1w'
>>> p.subject, p.session
('01', '1')
```

The `subject` and `session` labels come from the name when it has them, and
otherwise from the nearest `sub-<label>` or `ses-<label>` directory above the
path. This is how a sidecar in `sub-01/` can know its subject although its name
says nothing about it.

!!! warning "`suffix` is the BIDS suffix, not the extension"
    On a standard `pathlib` path, `suffix` is `.gz`. On these paths it is the
    BIDS suffix (`T1w`), and the file extension is `extension`. The same goes
    for `with_suffix`, which replaces the BIDS suffix, and `with_extension`,
    which replaces the extension.

### Kinds of files and recordings

`kind` says what a file is, from its name and place: `"data"` (a recording),
`"companion"` (`events.tsv`, `physio.tsv.gz`, `.bval`, `.bvec`, ...),
`"sidecar"` (a `.json` that describes another file), `"table"`
(`participants.tsv`, `*_scans.tsv`, ...), `"dataset"`
(`dataset_description.json`, `README`, ...) or `"other"`. `is_metadata` is
true for a sidecar or a companion.

Where the dataset starts decides `kind` and `datatype`. A relative
`PureBidsPath` is a name relative to its dataset root, so
`PureBidsPath("ds/sub-01/anat/sub-01_T1w.nii.gz")` is `"other"`, with no
datatype. For an absolute or store path, the root is guessed from the name
alone (the parent of the first `sub-<label>` folder). A concrete path
(`BidsPath`, `AsyncBidsPath`) is a location rather than a name: written
relative to the working directory, it is read as its absolute form, so
`BidsPath("ds/sub-01/anat/sub-01_T1w.nii.gz")` is `"data"`, in `anat`. Each
`derivatives/<pipeline>/` folder
is taken as the root of a derivative dataset, but other nested datasets, which
only their `dataset_description.json` reveals, are not recognised. A file inside a directory recording
(`sub-01_meg.ds/`, `*.ome.zarr/`) is data, has that recording's entities,
suffix and datatype, and `recording` returns the recording itself.
`applies_to` tells whether a metadata file applies to a data file, by BIDS
inheritance.

```pycon
>>> m = PureBidsPath("sub-01/meg/sub-01_task-a_meg.ds/x.res4")
>>> m.kind, m.entities, m.suffix
('data', {'sub': '01', 'task': 'a'}, 'meg')
>>> print(m.recording)
sub-01/meg/sub-01_task-a_meg.ds
>>> PureBidsPath("T1w.json").applies_to("sub-01/anat/sub-01_T1w.nii.gz")
True
```

## Changing a name

Because the components are read from the name, they are edited by building a
new name, and each editor returns a new path of the same kind. The path you
started from does not change, and nothing on disk is renamed; these methods
compute a location.

`with_subject()` and `with_session()` rename every place where the subject or
session appears: the entity in the file name and the directories above it.

```pycon
>>> print(p.with_subject("02"))
ds/sub-02/ses-1/anat/sub-02_ses-1_T1w.nii.gz
>>> print(p.with_session("2"))
ds/sub-01/ses-2/anat/sub-01_ses-2_T1w.nii.gz
```

`with_suffix()` and `with_extension()` replace the two other components. The
usual pairing is a data file and its sidecar.

```pycon
>>> print(p.with_suffix("T2w"))
ds/sub-01/ses-1/anat/sub-01_ses-1_T2w.nii.gz
>>> print(p.with_extension(".json"))
ds/sub-01/ses-1/anat/sub-01_ses-1_T1w.json
```

`with_entities()` sets any entity. Keywords or a dictionary give the values,
and a value of `None` removes an entity. The name keeps its other entities,
and the result is put in the canonical BIDS order. With `keep_existing=False`,
the entities you pass replace all the existing ones, in the order you give.

```pycon
>>> print(p.with_entities(acq="mprage"))
ds/sub-01/ses-1/anat/sub-01_ses-1_acq-mprage_T1w.nii.gz
>>> print(p.with_entities(ses=None))
ds/sub-01/ses-1/anat/sub-01_T1w.nii.gz
>>> print(p.with_entities({"sub": "01", "run": 2}, keep_existing=False))
ds/sub-01/ses-1/anat/sub-01_run-2_T1w.nii.gz
```

Removing an entity from the name does not move the file between directories,
as the second result shows: only the name changes. `with_basename()` replaces
the part of the name before the extension, and `with_name()` replaces the whole
name.

An edit that cannot produce a valid BIDS name raises an error instead of
guessing. Adding an entity to a directory such as `anat` is refused with a
`BidsNameError`, and a suffix or label that contains a character BIDS reserves
(`_`, `.`, `/`, and `-` in a key) raises a `ValueError` that names the problem.

```pycon
>>> BidsPath("ds/anat").with_entities(sub="01")
Traceback (most recent call last):
    ...
brainfilter.bidspath.BidsNameError: cannot add the entity sub-01 to 'anat': it is not a BIDS name of a file, which has a suffix and entities or an extension (<key>-<label>_..._<suffix><extension>)
```

## One interface, many backends

Reading a dataset looks the same wherever the dataset is. The following
examples use `memory://`, an in-memory store provided by universal-pathlib, so
that they run anywhere. Only the string you pass to `BidsPath` would change for
a bucket.

```python
w = BidsPath("memory://ds", mode="w")
w["dataset_description.json"] = {"Name": "Toy dataset", "BIDSVersion": "1.9.0"}
(w / "participants.tsv").write_text("participant_id\tage\nsub-01\t30\nsub-02\tn/a\n")
```

```pycon
>>> ds = BidsPath("memory://ds")
>>> ds.keys()
['dataset_description.json', 'participants.tsv']
>>> ds["participants.tsv"]["age"]
[30.0, None]
>>> ds.protocol, ds.is_local()
('memory', False)
```

A local path needs nothing beyond brainfilter. For any other scheme, the work
of talking to the storage is done by a path library, and brainfilter chooses
one for you: [universal-pathlib](https://github.com/fsspec/universal_pathlib)
(imported as `upath`), which builds on fsspec and so reaches S3, Google Cloud
Storage, HTTP, Azure, and many more, or
[cloudpathlib](https://cloudpathlib.drivendata.org/) if that is what you have
installed. The library that talks to the particular service has to be installed
too. For example, `s3://` needs `s3fs`, and `gs://` needs `gcsfs`; HTTP needs
`aiohttp`. [Installation](../getting-started/installation.md) covers
installing them. A scheme whose backend is missing still parses, and every lexical
operation works; the first read is what raises, with a message that says which
package to install.

```python
ds = BidsPath("s3://openneuro.org/ds000224")
ds["participants.tsv"].as_dict()  # needs universal-pathlib and s3fs

ds = BidsPath("gs://my-bucket/ds000224")  # needs gcsfs
ds = BidsPath("https://example.org/ds000224")
```

Wherever the dataset is, `BidsPath` gives you the same methods: indexing to
reach children, `sidecars`, `as_dict()` and `as_dataframe()`, and everything
the other pages describe. What the backend changes is cost. Each read of a
remote file is a request, and `keys()` on a directory is a listing. A
[`BidsFilter`](../tutorials/filter-local.md) decides on the names of a listing before
any file is downloaded, which is the reason it exists (see
[Filtered paths](#filtered-paths)).

A typed read of a table also looks for the sidecars that describe its columns,
and that lists the folders between the table and the dataset root. A path object
does this once and remembers the answer for its later reads, until brainfilter
next writes to a store, so reading several columns through one object, as in
`events["onset"]` followed by `events["duration"]`, lists those folders once.
The sidecars themselves are read again each time, so an edit to one is always
seen. A sidecar that another program adds in the meantime is found by a new
path object, such as `ds / "sub-01" / ...` built again.

### Credentials and options

Connection details go in `storage_options`, a dictionary that is passed
straight to the backend. Without it, the backend uses what it normally uses:
environment variables, a configuration file, or an instance role. This is how
you read a public bucket anonymously, or point at an S3-compatible server.

```python
ds = BidsPath(
    "s3://openneuro.org/ds000224",
    storage_options={"anon": True},
)

ds = BidsPath(
    "s3://my-bucket/ds",
    storage_options={
        "key": "...",
        "secret": "...",
        "endpoint_url": "https://minio.local",
    },
)
```

Every path derived from `ds` keeps these options, so you pass them once.
bagof-paths can also set defaults for a whole scheme, which a per-call
`storage_options` then overrides key by key; its documentation describes
`set_storage_options`. The `storage_options` attribute of a path returns the
dictionary as it is, secrets included, so it is better not printed or logged.
The path's own `repr` does not show them.

### Reaching what brainfilter does not wrap

A path is a thin layer over the object that does the work. The `wrapped`
attribute is that underlying object (a `pathlib.Path`, a `UPath` or a cloudpathlib
`CloudPath`), and `fs` or `client` are the filesystem or client behind it, for
the backends that have one. They are the way to reach a feature of a particular
library. They also bypass brainfilter's read-only default, which is a rule of
brainfilter and not a permission of the filesystem.

## Pure paths, concrete paths

A `PureBidsPath` has the entire naming interface of this page and nothing that
could read or write: there is no `exists()`, no `read_text()` and no
`iterdir()`. That is not a limitation to work around but the reason to use it.
It works with no backend installed, even for a URL, so it is the right type
for code that only computes names: deciding which files to expect, building
the paths of a download plan, or checking that a name is well formed.

```pycon
>>> url = PureBidsPath("s3://bucket/ds/sub-01/anat/sub-01_T1w.nii.gz")
>>> url
PureBidsPath('s3://bucket/ds/sub-01/anat/sub-01_T1w.nii.gz')
>>> print(url.with_subject("02"))
s3://bucket/ds/sub-02/anat/sub-02_T1w.nii.gz
>>> url.datatype, url.suffix
('anat', 'T1w')
>>> hasattr(url, "read_text")
False
```

Moving between the families is a construction. A concrete path can be made
from a pure one when you are ready to read it, and it keeps the pure path's
mode, which is `"r"` (read-only) unless you ask for `"w"`. The mode is what
[Editing a dataset](../tutorials/edit-dataset.md) is about.

```pycon
>>> BidsPath(PureBidsPath("ds", mode="w")).mode
'w'
>>> BidsPath(url).mode
'r'
```

## Filtered paths

A concrete path can carry a [`BidsFilter`][brainfilter.BidsFilter], as it
carries its mode. `ds.with_filter(f)`, or `BidsPath(url, filter=f)`, is the
dataset seen through the filter: its listings keep what the filter selects,
and every path derived from it (`/`, `parent`, `with_mode()`, the children a
listing yields, `sidecars`, ...) carries the same filter. Nothing is read
until a listing is asked for. The examples use the dataset of
[First steps](../getting-started/first-steps.md).

```pycon
>>> from brainfilter import BidsFilter
>>> ds = BidsPath("ds")
>>> anat = ds.with_filter(sub=1, datatype="anat")
>>> anat
BidsPath('ds', filter=BidsFilter(sub=1, datatype='anat'))
>>> anat.filter, anat.virtual
(BidsFilter(sub=1, datatype='anat'), False)
>>> sorted(p.name for p in anat.iterdir())
['sub-01']
>>> sorted(p.name for p in (anat / "sub-01" / "ses-1").iterdir())
['anat']
>>> (anat / "sub-01").filter is anat.filter, anat == ds
(True, True)
```

The filter is not part of a path's identity: `anat == ds`, and both hash
alike; the repr shows it. `with_filter(g)` on a filtered path gives
`f & g`, with the options given here (`associated`, `folders`, `bidsignore`)
applied to both, and `with_filter(None)` removes the filter. Names are judged
from the dataset root: the nearest folder, at or above the path `with_filter`
was called on, that holds a `dataset_description.json` or is a
`derivatives/<pipeline>/` folder, else that path itself. A path in an
optional folder (`code/`, `sourcedata/`, ...) asks for that folder.

`glob()` and `rglob()` take `type="file"` or `type="dir"` to keep the files,
or the folders, alone, as the listing tells them apart (no request per
path); `rglob("*", type="file")` lists the files of the selection. A
symbolic link counts as what it leads to, as `is_file()` and `is_dir()` say:
a link to a folder is a `"dir"`, a link that leads nowhere neither. Every
listing (`iterdir()`, `glob()`, `rglob()`, `walk()`, `subjects()`,
`sessions()`) also takes `filter=`, a `BidsFilter` or a dict of its
keywords, to select further for that call alone: `p.rglob("*", filter=g)`
is `p.with_filter(g).rglob("*")`, the options `g` sets overriding the
path's, and the paths it yields keep the path's own filter. Each such call
lists the dataset afresh; for repeated listings, use `with_filter`.

```pycon
>>> [p.relative_to(ds).as_posix() for p in anat.rglob("*", type="dir")]
['sub-01', 'sub-01/ses-1', 'sub-01/ses-1/anat']
>>> sorted(p.name for p in anat.rglob("*", type="file", filter={"run": 1}))
['sub-01_ses-1_acq-mprage_run-01_T1w.json', 'sub-01_ses-1_acq-mprage_run-01_T1w.nii.gz']
>>> ds.subjects(filter=BidsFilter(participants={"sex": "F"}))
['01', '10']
```

What the filter changes depends on `virtual`:

| | `virtual=False` (a selection, the default) | `virtual=True` (a virtual dataset) |
|---|---|---|
| Listings: `iterdir()`, `glob()`, `rglob()`, `walk()`, `subjects()`, `sessions()`, `keys()` | filtered | filtered |
| Direct access: `/`, `exists()`, `stat()`, `open()`, `read_*()` | the whole store | a file not listed does not exist (`FileNotFoundError`) |
| Navigation: `sidecar(s)`, `companion(s)`, `fieldmaps` | the whole store | the listed files only |
| Writes | unchanged | a file it would not list raises [`FilteredOutError`][brainfilter.FilteredOutError] |

A listing shows the files the filter selects, with those `associated=`
brings, and the folders below which it may select something: a folder is
listed unless `could_match()` rules it out, so it may turn out empty. As in
`select()`, hidden folders, optional folders not asked for and the folders
`.bidsignore` names are not listed. Without a filter, a data file's sidecar
is found wherever it is; in a virtual dataset, only the listed ones are.

```pycon
>>> name = "sub-01/ses-1/anat/sub-01_ses-1_acq-mprage_run-01_T1w.nii.gz"
>>> [p.name for p in (anat / name).sidecars]
['sub-01_ses-1_acq-mprage_run-01_T1w.json', 'T1w.json']
>>> virtual = anat.with_filter(virtual=True)
>>> [p.name for p in (virtual / name).sidecars]
['sub-01_ses-1_acq-mprage_run-01_T1w.json']
>>> (ds / "README").exists(), (virtual / "README").exists()
(True, False)
>>> (virtual.with_mode("w") / "README").write_text("changed")
Traceback (most recent call last):
  ...
brainfilter.FilteredOutError: cannot write to 'ds/README': the path is virtual, and its filter would not list it; write it through a path that is not virtual (path.with_filter(f), or path.with_filter(None)), or change the filter
```

In a virtual dataset, a file the filter would list may be written: one it
lists, a new one whose name it selects in a folder it lists, or one
`associated=` would bring. A file it would not list is refused, and so is a
file of a virtual dataset moved or renamed to such a name in the dataset,
whatever the destination is given as (a path, a string). `rmdir(recursive=True)`,
`move()`, `rename()`, `replace()` and `staged()` of a folder are refused,
since the folder may hold files the filter does not list, and so is a folder
copied or moved onto a virtual path; copying a file out of a virtual dataset
is allowed. With a sidecar filter, a new file is judged as if its JSON
sidecar were empty, so a new recording that the filter would keep for its
sidecar values cannot be written through the virtual dataset: write it
through a path that is not virtual. Inside a block, a file the block holds
is read (`read_text()`, `read_bytes()`, `open()`) as the block holds it.
The `wrapped` driver object, `fs`, `pathinfo`, `owner()`, `group()`,
`resolve(strict=True)`, `samefile()` and `as_url()` are not filtered: they
answer for a file the filter does not list too.

A path that `rename()`, `move()` or `copy()` returns has the filter of the
destination given when that one has a filter; otherwise, the filter of the
path moved or copied when the destination lies in its dataset's tree, and
none elsewhere. A symbolic link to a folder is shown as a folder by
`iterdir()` and `glob()`, given among the file names by `walk()` (as
`pathlib` gives it), and never walked into. `staged()` of a filtered path
stages a new version of the whole path, as on a path without a filter.

**What a listing costs.** Without `associated`, a sidecar filter or
`virtual=True`, each listing streams: it lists what it needs, skips the
folders the filter rules out, and lists a folder below which nothing more
can be ruled out in one recursive listing on a remote store. With any of
those, the first listing makes one selection of the whole dataset, which is
kept on the filtered path and shared by every path derived from it: later
listings make no request. The selection is of the whole dataset, from its
root, also for a path below it (`ds_root / "sub-01"` filtered lists that
folder twice the first time: once to find the root). Writes made through
brainfilter, through any path and from any thread (a transaction's commit
included), keep it up to date; a change another program makes is not seen
until a new `with_filter(...)`, which starts afresh. Inside a block (`with ds:`), the
listings show the files the block holds. Symbolic links are not followed
(`walk(follow_symlinks=True)` and `glob(recurse_symlinks=True)` raise), and
copying a filtered folder whole is not available yet
([#89](https://github.com/brainspresso/brainfilter/issues/89)).

## When to use the async family

`AsyncBidsPath` has the same classes, the same names and the same editors, and
its operations that touch storage are coroutines. The reason to choose it is a
remote dataset and many things to read: while one request waits for the
network, the others proceed. For a native async backend, such as S3 through
`s3fs`, requests really are concurrent on one event loop. For a backend that is
only synchronous, brainfilter runs each call in a worker thread, so the same
code works but the gain is smaller. On local disk there is little to gain.

Python cannot await an index, a membership test or an assignment, so the
mappings have methods in their place: `child()` and `has()` on a directory, and
`get()`, `has()`, `set()` and `delete()` on a JSON or TSV file. Everything
else keeps its name and is awaited. Here, two datasets are read at the same
time.

```python
import asyncio

for name, ids in {"a": ["sub-01", "sub-02"], "b": ["sub-01"]}.items():
    root = BidsPath(f"memory://{name}", mode="w")
    (root / "participants.tsv").write_text(
        "participant_id\n" + "".join(f"{i}\n" for i in ids)
    )
```

```pycon
>>> async def count(root):
...     table = AsyncBidsPath(root) / "participants.tsv"
...     return len(await table.get("participant_id"))
>>> async def main():
...     return await asyncio.gather(count("memory://a"), count("memory://b"))
>>> asyncio.run(main())
[2, 1]
```

The pure parts of the path (`name`, `parent`, `entities`, the `with_*`
editors, `/`) remain ordinary synchronous calls on an `AsyncBidsPath`, since
they never wait for anything.

## Where to go next

[Reading sidecars and tables](../tutorials/read-metadata.md) uses these paths
to read the content of a dataset, and
[Sidecar inheritance](inheritance.md) explains the rules that connect a file to
its sidecars. The full list of members is in the reference for
[`BidsPath`](../api/bidspath.md#brainfilter.BidsPath),
[`PureBidsPath`](../api/purebidspath.md#brainfilter.PureBidsPath) and
[`AsyncBidsPath`](../api/asyncbidspath.md#brainfilter.AsyncBidsPath).
