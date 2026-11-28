"""`exclude` sees a directory-shaped data file as one item (#73)."""
import re

import pytest

from brainfilter.bidspath import BidsPath
from brainfilter.filter import BidsFilter
from brainfilter.tests.test_filter import _make

DS = "sub-01/meg/sub-01_task-rest_meg.ds"
ZARR = "sub-01/micr/sub-01_sample-A_BF.ome.zarr"
DIRECTORIES = [
    "dataset_description.json",
    f"{DS}/sub-01_task-rest_meg.meg4",
    f"{DS}/sub-01_task-rest_meg.res4",
    "sub-01/meg/sub-01_task-rest_meg.json",
    f"{ZARR}/.zattrs",
    f"{ZARR}/0/0.0",
    "sub-01/micr/sub-01_sample-A_BF.json",
]


def _members(kept, item):
    return {p for p in kept if p.startswith(item + "/")}


@pytest.mark.parametrize("pattern", ["*.meg4", "*.res4", "*/0/*",
                                     re.compile(r"\.zattrs$")])
def test_exclude_does_not_cut_into_a_data_directory(pattern):
    kept = BidsFilter(exclude=pattern).select(DIRECTORIES)
    assert len(_members(kept, DS)) == 2
    assert len(_members(kept, ZARR)) == 2


@pytest.mark.parametrize("pattern, removed", [
    ("*_meg.ds", DS), ("*.ome.zarr", ZARR), (re.compile(r"_meg\.ds$"), DS),
    ("sub-01/micr/*", ZARR),
])
def test_exclude_removes_a_data_directory_whole(pattern, removed):
    kept = BidsFilter(exclude=pattern).select(DIRECTORIES)
    assert _members(kept, removed) == set()
    other = ZARR if removed == DS else DS
    assert len(_members(kept, other)) == 2


def test_exclude_on_a_data_directory_keeps_its_sidecar():
    kept = BidsFilter(exclude="*_meg.ds").select(DIRECTORIES)
    # the sidecar comes along with nothing, and is judged alone (rule 3)
    assert "sub-01/meg/sub-01_task-rest_meg.json" in kept
    kept = BidsFilter(exclude=["*_meg.ds", "*_meg.json"]).select(DIRECTORIES)
    assert "sub-01/meg/sub-01_task-rest_meg.json" not in kept


def test_include_and_exclude_agree_on_a_data_directory():
    included = BidsFilter(include="*_meg.ds").select(DIRECTORIES)
    assert len(_members(included, DS)) == 2
    # the directory is removed whole; its sidecar, as for a file, is not
    assert BidsFilter(include="*_meg.ds", exclude="*_meg.ds").select(
        DIRECTORIES
    ) == ["dataset_description.json", "sub-01/meg/sub-01_task-rest_meg.json"]


def test_exclude_in_a_combination_sees_a_data_directory_whole():
    f = BidsFilter(datatype="meg", exclude="*.meg4") | BidsFilter(datatype="micr")
    assert len(_members(f.select(DIRECTORIES), DS)) == 2
    f = BidsFilter(datatype="meg", exclude="*_meg.ds") | BidsFilter(sub="02")
    assert _members(f.select(DIRECTORIES), DS) == set()


def test_walk_excludes_a_data_directory_as_select_does(tmp_path):
    _make(tmp_path, DIRECTORIES)
    root = BidsPath(str(tmp_path))
    for f in (BidsFilter(exclude="*.meg4"), BidsFilter(exclude="*_meg.ds"),
              BidsFilter(exclude="*/.zattrs")):
        kept = [p.relative_to(root).as_posix() for p in f.walk(root)]
        assert kept == f.select(DIRECTORIES)
