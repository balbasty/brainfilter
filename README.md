<h1 align="center">
  <img src="docs/images/brainfilter-wordmark.svg" alt="brainfilter" width="400">
</h1>

Build, read and filter BIDS datasets on any storage backend.

`brainfilter` walks a BIDS dataset, local or remote, exposes its files and
their metadata as Python objects, and selects files by subject, session,
datatype, suffix, kind of file, any BIDS entity, sidecar value, glob or
regex, reading names alone, so you can filter a large remote dataset and
download only what you need.

**Documentation: <https://brainspresso.github.io/brainfilter/>**

## Installation

```shell
pip install brainfilter
```

Remote paths (`s3://`, `gs://`, `https://`, ...) need a backend:
[universal-pathlib](https://github.com/fsspec/universal-pathlib) plus the
fsspec package for your store (for example `pip install universal-pathlib
s3fs`), or [cloudpathlib](https://github.com/drivendataorg/cloudpathlib).
See [Installation](https://brainspresso.github.io/brainfilter/getting-started/installation/).

## A first look

The example runs on a small dataset in memory (`memory://`); a local path
or an `s3://` URL works the same way.

```python
from brainfilter import BidsPath

ds = BidsPath("memory://ds")                    # read-only by default
t1w = ds["sub-01"]["anat"]["sub-01_T1w.nii.gz"]
t1w.sidecar["RepetitionTime"]                   # merged sidecars, nearest first
ds["participants.tsv"]["age"]                   # one typed column of a table

kept = ds.with_filter(sub=1, datatype="anat")  # the dataset, filtered
[str(p.relative_to(ds)) for p in kept.rglob("*", type="file")]

ds = ds.with_mode("w")                          # opt in to writing
with ds:                                        # written together on exit
    ds["sub-01"]["anat"]["sub-01_T1w.json"]["RepetitionTime"] = 2.3
    ds["participants.tsv"]["handedness"] = ["R", "L"]
```

## Learn more

- [First steps](https://brainspresso.github.io/brainfilter/getting-started/first-steps/):
  opening a dataset, reading sidecars and tables, a first filter.
- [Filtering a local dataset](https://brainspresso.github.io/brainfilter/tutorials/filter-local/)
  and [a remote one on S3](https://brainspresso.github.io/brainfilter/tutorials/filter-remote/).
- [Editing a dataset safely](https://brainspresso.github.io/brainfilter/tutorials/edit-dataset/):
  read-only paths, write-through and transactions.
- [API reference](https://brainspresso.github.io/brainfilter/api/paths/).
