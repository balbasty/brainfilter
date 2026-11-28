"""Lexical BIDS names: how a path parses, and which metadata applies to it.

The rules the filter applies to a listing, for tools that hold paths as
strings (the keys of an S3 listing, the names of files not written yet)::

    >>> from brainfilter import names
    >>> p = names.parse_path("sub-01/meg/sub-01_task-a_meg.ds/x.res4")
    >>> p.entities, p.suffix, p.datatype, p.item
    ({'sub': '01', 'task': 'a'}, 'meg', 'meg', 'sub-01/meg/sub-01_task-a_meg.ds')
    >>> names.applies_to("T1w.json", "sub-01/anat/sub-01_T1w.nii.gz")
    True

Everything here reads names only, never a filesystem, and never raises on
a name that is not BIDS. A path is relative to its dataset root and
`/`-separated, or a path object (`PurePosixPath`, `PureBidsPath`, ...).
A file inside a data file that is a directory (a CTF MEG `*_meg.ds/`, an
OME-Zarr `*.ome.zarr/`) parses as that data file, which is what the filter
keeps or skips whole: its `item`.

[`PureBidsPath`][brainfilter.PureBidsPath] parses one name, and builds and
edits names; this module parses a path the way a
[`BidsFilter`][brainfilter.BidsFilter] reads a listing.
"""
from brainfilter import _names
from brainfilter._names import ParsedPath, applies_to, parse_path

__all__ = [
    "DATATYPES",
    "INDEX_ENTITIES",
    "OPTIONAL_FOLDERS",
    "ParsedPath",
    "TOP_LEVEL_FILES",
    "applies_to",
    "parse_path",
]

DATATYPES = _names.DATATYPES
"""The datatype directories (`anat`, `func`, `dwi`, ...), as a frozenset.

The `objects.datatypes` of the BIDS 1.11.2 schema, but `phenotype`, which
is a dataset-level directory."""

INDEX_ENTITIES = _names.INDEX_ENTITIES
"""The entities whose label is a number (`run`, `echo`, `flip`, `inv`,
`split`, `chunk`), as a frozenset: `run-1` and `run-01` are the same run."""

OPTIONAL_FOLDERS = _names.OPTIONAL_FOLDERS
"""The top-level folders that are not raw data, as a tuple:
`derivatives`, `sourcedata`, `code` and `stimuli`. A filter skips them
unless they are requested with `folders=`."""

TOP_LEVEL_FILES = _names.TOP_LEVEL_FILES
"""The dataset-level files a filter always keeps, as a frozenset
(`dataset_description.json`, `participants.tsv`, `README`, `CHANGES`,
`.bidsignore`, ...)."""

# Show the names as `brainfilter.names.X`, not under the private module.
for _obj in (ParsedPath, applies_to, parse_path):
    _obj.__module__ = __name__
del _obj
