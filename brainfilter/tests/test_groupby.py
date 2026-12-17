"""`path.groupby(*entities)`: the selection, grouped by labels."""

from __future__ import annotations

import pytest

from brainfilter import BidsPath

from .conftest import URL, files, run


def groups(path, *entities):
    """The groups as `{labels: data files of the group}`."""
    return {
        labels: files(run(group.rglob("*", type="file", filter={"kind": "data"})))
        for labels, group in run(path.groupby(*entities))
    }


def test_groupby_subject_and_session(family):
    got = groups(family(URL), "sub", "ses")
    assert list(got) == [
        ("01", None),
        ("02", "1"),
        ("02", "2"),
        ("03", None),
    ]
    assert got[("01", None)] == [
        "sub-01/anat/sub-01_T1w.nii.gz",
        "sub-01/func/sub-01_task-rest_bold.nii.gz",
    ]
    assert got[("02", "2")] == [
        "sub-02/ses-2/func/sub-02_ses-2_task-rest_bold.nii.gz",
    ]
    # the files of a directory recording are grouped with it
    assert got[("03", None)] == [
        "sub-03/anat/sub-03_T1w.nii.gz",
        "sub-03/meg/sub-03_task-rest_meg.ds/a.meg4",
        "sub-03/meg/sub-03_task-rest_meg.ds/b.res4",
    ]


def test_groupby_keeps_the_filter_of_the_path(family):
    anat = family(URL).with_filter(datatype="anat")
    got = groups(anat, "sub")
    assert list(got) == [("01",), ("02",), ("03",)]
    assert got[("01",)] == ["sub-01/anat/sub-01_T1w.nii.gz"]


def test_groupby_an_entity_of_names_only(family):
    got = groups(family(URL), "task")
    assert list(got) == [(None,), ("rest",)]
    assert got[(None,)] == [
        "sub-01/anat/sub-01_T1w.nii.gz",
        "sub-02/ses-1/anat/sub-02_ses-1_T1w.nii.gz",
        "sub-03/anat/sub-03_T1w.nii.gz",
    ]


def test_groupby_datatype_and_suffix(family):
    assert list(groups(family(URL), "datatype")) == [
        ("anat",),
        ("func",),
        ("meg",),
    ]
    assert list(groups(family(URL), "suffix")) == [
        ("T1w",),
        ("bold",),
        ("meg",),
    ]


def test_groupby_nothing_is_one_group(family):
    path = family(URL)
    [(labels, group)] = run(path.groupby())
    assert labels == ()
    assert str(group) == str(path)


def test_groupby_an_empty_selection_has_no_group(family):
    assert run(family(URL).with_filter(sub="99").groupby("sub")) == []


def test_groupby_gives_mappings_and_lists(filtered_store):
    path = BidsPath(URL)
    as_dict = dict(path.groupby("sub"))
    assert list(as_dict) == [("01",), ("02",), ("03",)]
    assert [str(p) for _, p in path.groupby("sub")] == [
        str(p) for p in as_dict.values()
    ]


@pytest.mark.parametrize(
    "entities",
    [
        ("Sub",),
        ("kind",),
        ("sub", "sub"),
        (1,),
        ("sub-01",),
        ("",),
    ],
)
def test_groupby_refuses(entities):
    with pytest.raises(ValueError):
        BidsPath("memory://none").groupby(*entities)
