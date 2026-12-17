# Filtering a remote dataset (S3 / OpenNeuro)

Neuroimaging datasets are large, and the part of a dataset a study needs is
usually small. [OpenNeuro](https://openneuro.org) publishes its datasets in a
public S3 bucket, and this tutorial uses one of them, `ds000001`, to show the
workflow that brainfilter is designed for: open the dataset without
downloading it, list what it contains, decide which files you want, and only
then download those.

The tutorial needs network access and an S3 backend, which
[Installation](../getting-started/installation.md#remote-backends) explains:

```bash
pip install brainfilter universal-pathlib s3fs
```

## Open the dataset

A remote dataset is opened like a local one, with a URL in place of the path.
The bucket is public, so the connection must be anonymous. Connection options
go in `storage_options`, and they are handed unchanged to the backend, which
for S3 is [s3fs](https://s3fs.readthedocs.io). Its `anon` option turns off
authentication.

```pycon
>>> from brainfilter import BidsPath, BidsFilter
>>> ds = BidsPath("s3://openneuro.org/ds000001", storage_options={"anon": True})
>>> ds
BidsPath('s3://openneuro.org/ds000001')
```

Opening the path sent nothing over the network. The first request happens when
you ask the dataset a question, and the answer to a small question is a small
download.

```pycon
>>> ds.keys()
['.datalad', '.gitattributes', 'CHANGES', 'README', 'dataset_description.json', 'participants.tsv', 'sub-01', 'sub-02', ...]
>>> ds["dataset_description.json"]["Name"]
'Balloon Analog Risk-taking Task'
>>> ds["participants.tsv"].as_list()[:2]
[{'participant_id': 'sub-01', 'sex': 'F', 'age': 26.0}, {'participant_id': 'sub-02', 'sex': 'M', 'age': 24.0}]
```

Every call above transferred a directory listing or a file of a few hundred
bytes. The images, which are the bulk of the dataset, have not been touched.

!!! tip "Other S3 stores and private buckets"

    Anonymous access is specific to public buckets. For a private bucket, leave
    `storage_options` out to use the credentials the environment already
    provides (environment variables, `~/.aws/config`, an instance role), or
    pass `key` and `secret` explicitly. A store that speaks the S3 protocol
    but is not Amazon's, such as MinIO, takes an `endpoint_url` in the same
    dictionary. Anything that s3fs accepts can go there.

## Filter before downloading

Suppose a study needs the T1-weighted image of the first three participants.
The filter is the same one that would be used on a local disk:

```pycon
>>> f = BidsFilter(sub=[1, 2, 3], datatype="anat", suffix="T1w")
>>> kept = list(ds.with_filter(f).rglob("*", type="file"))
>>> print(*sorted(p.relative_to(ds).as_posix() for p in kept), sep="\n")
sub-01/anat/sub-01_T1w.nii.gz
sub-02/anat/sub-02_T1w.nii.gz
sub-03/anat/sub-03_T1w.nii.gz
```

`ds.with_filter(f)` is the dataset seen through the filter, and its
`rglob("*")` listed it folder by folder and applied the filter to the names
it found, and no file was opened to do so. It yields the files the filter
selects and the folders that may hold some; `type="file"` keeps the files,
told apart from the folders by what the listing said, without a request. It did not even list
the folders of the other subjects, since no file below them could match
(`f.could_match("sub-04")` is `False`), nor the datatype folders other than
`anat`. A folder below which nothing more can be ruled out (with `sub=`
alone, each kept subject) is listed in one recursive listing, which an
object store answers in one request. The filter selects exactly the files
whose names match, whatever their kind: in `ds000001`, which includes no
sidecar for these images, the three images are all there is. On a dataset
with sidecars beside the images, those would match too, as they did in the
[local tutorial](filter-local.md#every-kind-of-file); the files at the root
of the dataset have no subject, and a filter on `kind="dataset"`, joined
with `|`, would add them.

Because nothing has been downloaded yet, this is the moment to check the cost
of the selection. A path knows its size from the listing, so the total can be
computed without transferring any content:

```pycon
>>> sum(p.stat().st_size for p in kept) / 1e6
16.676897
```

A little under 17 MB, against about 2.4 GB for the whole dataset. If the number
is larger than expected, the filter can be refined and run again at no cost.

!!! note "Filters apply to every file they touch"

    Combining `task="balloonanalogrisktask"` with `datatype="anat"` selects
    nothing from `anat`, because an anatomical image has no `task` entity and
    a filter on an entity rejects the files that lack it. To select
    anatomical and functional data together, filter each kind separately and
    join the results.

## Copy a selection

The dataset seen through the filter is a folder like any other, and its
`copy()` downloads it: it copies the files its `rglob("*", type="file")`
lists, each to the same path relative to the dataset under the
destination. Keeping the relative path preserves the BIDS layout, so the
local copy can be opened by brainfilter or any other BIDS tool (add
`dataset_description.json` to the selection, with
`| BidsFilter(kind="dataset")`, for it to be a valid dataset).

```pycon
>>> out = ds.with_filter(f).copy("ds000001-subset")
>>> print(
...     *sorted(
...         p.relative_to(out).as_posix() for p in BidsPath(out).rglob("*", type="file")
...     ),
...     sep="\n",
... )
sub-01/anat/sub-01_T1w.nii.gz
sub-02/anat/sub-02_T1w.nii.gz
sub-03/anat/sub-03_T1w.nii.gz
```

Only now did the images cross the network. The dataset was listed once, to
find the files, and the files were downloaded several at a time. Only the
folders of the files copied were made, a directory recording (a `.ds`
folder, an `.ome.zarr` store) is copied whole, and a file already at the
destination is overwritten. If a download fails part way, the files already
copied stay, and the first error is raised once the other downloads under
way have finished. The result can be opened with a local `BidsPath` and
filtered again, with the same `BidsFilter`, whenever the selection needs to
be narrowed further.

The filter can also be given to the call: `ds.copy(target, filter=f)` is
`ds.with_filter(f).copy(target)`, and `copy_into()` and `download_to()` take
it too. Without a filter, `copy()` copies the whole folder, as bagof-paths
does.

OpenNeuro's own file system, [openneurofs](https://pypi.org/project/openneurofs/)
(`pip install openneurofs`), reaches a dataset at a given version by its
accession number, and an `AsyncBidsPath` downloads with `await`:

```python
from brainfilter import AsyncBidsPath, BidsFilter

ds = AsyncBidsPath("openneuro://ds000117@1.0.6")
f = BidsFilter(sub=[1, 2], datatype="anat") | BidsFilter(kind="dataset")
await ds.copy("ds000117", filter=f)
```

If a library needs the file by name but you would rather not keep a copy, the
`local_copy()` method of a path, documented in bagof-paths, downloads it to a
temporary location for the length of a `with` block.

## Reuse one listing for several filters

Listing is the part of the workflow that costs time on a remote store, so it is
worth doing once. Instead of listing a filtered dataset for every filter,
list it a single time with an empty `BidsFilter`, which keeps every file of
the raw dataset, and apply each filter to that listing with `select()`. The
`root` argument tells `select()` which part of each path to compare, so the
paths do not have to be converted to strings first.

```pycon
>>> everything = ds.with_filter()
>>> files = list(everything.rglob("*", type="file"))
>>> len(files)
133
>>> len(BidsFilter(datatype="anat").select(files, root=ds))
32
>>> len(BidsFilter(task="balloonanalogrisktask", run=1).select(files, root=ds))
32
```

The listing took a few seconds, and each `select()` call is a computation on a
list in memory. Trying out a dozen filters therefore costs the same network
time as trying one. The result of `select()` holds the files that
`ds.with_filter(f).rglob("*")` would have listed for the same filter. The
listing also gives the size of the whole dataset, and so the proportion of
it that a filter would download:

```pycon
>>> sum(p.stat().st_size for p in files) / 1e9
2.416199965
```

## Why listing once per directory matters

On a local disk, asking whether a file exists takes microseconds, and a
program can afford to ask about every file. On an object store, every question
is an HTTP request that takes tens or hundreds of milliseconds, and a dataset
with thousands of files turns a per-file question into minutes of waiting.

brainfilter avoids this by working from listings. A single request returns the
names of everything in a folder, together with the information needed to tell
files from folders, so the dataset is traversed with one request per folder and
none per file. The filter then decides on the names alone. This is also why
the same code is cheap on `ds000001`, which has 136 files, and still
practical on a dataset with hundreds of thousands.

Two habits keep it that way. Avoid loops that call `exists()`, `is_file()` or
`stat()` on one path after another when the paths came from a listing (their
`pathinfo` answers from it), and prefer one filtered listing,
`ds.with_filter(f).rglob("*", type="file")`, to ask about the whole tree. When a dataset
is large and deeply nested, the asynchronous interface lists the folders of
each level concurrently:

```python
import asyncio
from brainfilter import AsyncBidsPath, BidsFilter


async def main():
    ds = AsyncBidsPath("s3://openneuro.org/ds000001", storage_options={"anon": True})
    selected = ds.with_filter(sub=[1, 2, 3], datatype="anat")
    return [p async for p in selected.rglob("*", type="file")]


kept = asyncio.run(main())
```

The `rglob()` of a filtered `AsyncBidsPath` lists the same selection as that
of a `BidsPath`, as `AsyncBidsPath` objects. On `ds000001` it
is roughly three times faster, and the
difference grows with the number of folders. The
[async tutorial](async.md) covers the asynchronous interface in more detail.

## Where to go next

Filtering a dataset on a different store only changes the URL and the
`storage_options`: `gs://` for Google Cloud Storage, `https://` for a web
server (see the caveat on listing in
[Installation](../getting-started/installation.md#remote-backends)), and so
on. The [Paths and backends](../concepts/paths-and-backends.md) page explains
how a backend is chosen, and the [`BidsFilter`][brainfilter.BidsFilter] reference
lists every condition available.
