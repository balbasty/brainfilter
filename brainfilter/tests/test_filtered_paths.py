"""Filtered paths: a path carries a filter, as it carries its mode (#87).

The state of a filtered path (`filter`, `virtual`, `with_filter`), how it
propagates to derived paths, and, on a dataset, the filtered listings,
sync, async in a worker thread and natively async.
"""
import copy
import pickle

import pytest

from brainfilter import AsyncBidsPath, BidsFilter, BidsPath, PureBidsPath
from brainfilter._family import in_family
from brainfilter.bidspath import (
    AsyncBidsParticipantsFile,
    BidsParticipantsFile,
    BidsSidecarFile,
)

FAMILIES = [BidsPath, AsyncBidsPath]


# -- state -----------------------------------------------------------------------

@pytest.mark.parametrize("cls", FAMILIES)
def test_a_path_has_no_filter_by_default(cls):
    p = cls("ds")
    assert p.filter is None and p.virtual is False
    assert p._bare() is p
    assert p.with_filter(None) == p and p.with_filter(None).filter is None


@pytest.mark.parametrize("cls", FAMILIES)
def test_with_filter_takes_a_filter_or_conditions(cls):
    f = BidsFilter(sub=1)
    p = cls("ds/never/listed")      # nothing is read
    assert repr(p.with_filter(f).filter) == repr(f)
    assert repr(p.with_filter(sub=1).filter) == "BidsFilter(sub=1)"
    both = p.with_filter(f, datatype="anat").filter
    assert repr(both) == "BidsFilter(sub=1) & BidsFilter(datatype='anat')"
    assert repr(p.with_filter().filter) == "BidsFilter()"
    with pytest.raises(TypeError, match="BidsFilter or None"):
        p.with_filter("sub-01")
    with pytest.raises(TypeError, match="no other argument"):
        p.with_filter(None, virtual=True)
    with pytest.raises(TypeError, match="no other argument"):
        p.with_filter(None, sub=1)
    with pytest.raises(TypeError, match="unknown keywords"):
        p.with_filter(nope=1)


@pytest.mark.parametrize("cls", FAMILIES)
def test_with_filter_gives_the_options(cls):
    p = cls("ds").with_filter(BidsFilter(sub=1, associated=True),
                              folders="code", bidsignore=False)
    settings = p.filter._settings()
    assert settings.folders == {"code"} and settings.bidsignore is False
    assert settings.associated        # the filter's own, kept
    q = p.with_filter(associated=False)
    assert not q.filter._settings().associated
    assert repr(q.filter) == repr(p.filter._with_options(associated=False))


@pytest.mark.parametrize("cls", FAMILIES)
def test_a_second_filter_combines_with_the_first(cls):
    p = cls("ds").with_filter(sub=1)
    q = p.with_filter(datatype="anat")
    assert repr(q.filter) == "BidsFilter(sub=1) & BidsFilter(datatype='anat')"
    assert repr(p.filter) == "BidsFilter(sub=1)"      # p is unchanged
    # options given apply to both
    r = p.with_filter(BidsFilter(ses=2), folders="code")
    assert all(leaf.folders == {"code"} for leaf in r.filter._leaves)
    # options that disagree are refused, as in `f & g`
    a = cls("ds").with_filter(BidsFilter(folders="code"))
    with pytest.raises(ValueError, match="folders="):
        a.with_filter(BidsFilter(folders="derivatives"))
    assert a.with_filter(
        BidsFilter(folders="derivatives"), folders="sourcedata"
    ).filter.folders == {"sourcedata"}
    # None removes the filter
    assert q.with_filter(None).filter is None
    assert q.with_filter(None)._filt is None


@pytest.mark.parametrize("cls", FAMILIES)
def test_virtual_is_kept_unless_given(cls):
    p = cls("ds").with_filter(sub=1, virtual=True)
    assert p.virtual
    assert p.with_filter(datatype="anat").virtual      # never widened
    assert not p.with_filter(datatype="anat", virtual=False).virtual
    assert not cls("ds").with_filter(sub=1).virtual
    # the same filter, made virtual
    v = cls("ds").with_filter(sub=1).with_filter(virtual=True)
    assert v.virtual and repr(v.filter) == "BidsFilter(sub=1)"


@pytest.mark.parametrize("cls", FAMILIES)
def test_a_new_filter_keeps_the_anchor_and_starts_afresh(cls):
    p = cls("ds").with_filter(sub=1)
    child = p / "sub-01"
    q = child.with_filter(datatype="anat")
    assert q._filt is not p._filt
    assert q._filt.anchor == p._filt.anchor == cls("ds")
    assert q._filt.anchor.filter is None


# -- propagation -----------------------------------------------------------------

@pytest.mark.parametrize("cls", FAMILIES)
def test_derived_paths_carry_the_filter(cls):
    p = cls("ds", mode="w").with_filter(sub=1, virtual=True)
    filt = p._filt
    derived = [
        p / "sub-01", p / "sub-01" / "anat", (p / "sub-01").parent,
        p.with_mode("r"), p / "participants.tsv",
        (p / "sub-01/anat/sub-01_T1w.nii.gz").with_extension(".json"),
        (p / "sub-01/anat/sub-01_T1w.nii.gz").with_subject("02"),
        p.joinpath("a", "b"), copy.copy(p),
    ]
    for q in derived:
        assert q._filt is filt, q
        assert q.virtual and repr(q.filter) == "BidsFilter(sub=1)"
    assert p.with_mode("r").mode == "r"
    # the class is still picked from the name
    table = p / "participants.tsv"
    assert isinstance(table, (BidsParticipantsFile, AsyncBidsParticipantsFile))
    sidecar = (p / "sub-01/anat/sub-01_T1w.nii.gz").with_extension(".json")
    assert type(sidecar).__name__.endswith("BidsSidecarFile")
    assert isinstance(sidecar, BidsSidecarFile) is (cls is BidsPath)


@pytest.mark.parametrize("cls", FAMILIES)
def test_the_filter_is_not_part_of_equality(cls):
    p = cls("ds/sub-01")
    q = p.with_filter(sub=1, virtual=True)
    assert p == q and hash(p) == hash(q)
    assert {p: 1}[q] == 1


@pytest.mark.parametrize("cls", FAMILIES)
def test_the_repr_shows_the_filter(cls):
    name = cls.__name__
    assert repr(cls("ds").with_filter(sub=1)) == (
        f"{name}('ds', filter=BidsFilter(sub=1))"
    )
    assert repr(cls("ds", mode="w").with_filter(sub=1, virtual=True)) == (
        f"{name}('ds', mode='w', filter=BidsFilter(sub=1), virtual=True)"
    )


@pytest.mark.parametrize("cls", FAMILIES)
def test_a_pickled_or_deep_copied_path_keeps_its_filter(cls):
    p = cls("ds", mode="w").with_filter(BidsFilter(sub=1) | BidsFilter(ses=2),
                                        virtual=True, associated=True) / "sub-01"
    p._filt.facts = "learnt"
    for q in (pickle.loads(pickle.dumps(p)), copy.deepcopy(p)):
        assert q == p and q.mode == "w" and q.virtual
        assert repr(q.filter) == repr(p.filter)
        assert q.filter._settings() == p.filter._settings()
        assert q._filt is not p._filt and q._filt.facts is None
        assert q._filt.anchor == cls("ds") and q._filt.anchor.filter is None


@pytest.mark.parametrize("cls", FAMILIES)
def test_the_constructor_takes_a_filter(cls):
    f = BidsFilter(sub=1)
    p = cls("ds", filter=f)
    assert repr(p.filter) == repr(f) and not p.virtual
    assert cls("ds", filter=f, virtual=True).virtual
    assert cls("ds", virtual=True).filter is not None
    # a filtered path keeps its filter, shared
    q = cls(p)
    assert q._filt is p._filt
    r = cls(p, filter=BidsFilter(ses=2))
    assert repr(r.filter) == "BidsFilter(sub=1) & BidsFilter(ses=2)"
    with pytest.raises(TypeError, match="pure path"):
        PureBidsPath("ds", virtual=True)
    assert BidsPath(PureBidsPath("ds")).filter is None


@pytest.mark.parametrize("cls,other", [
    (BidsPath, AsyncBidsPath), (AsyncBidsPath, BidsPath),
])
def test_a_path_of_the_other_family_keeps_the_filter(cls, other):
    p = cls("ds", mode="w").with_filter(sub=1, virtual=True) / "sub-01"
    p._filt.facts = "learnt"
    q = in_family(p, other)
    assert isinstance(q, other) and q == p and q.mode == "w"
    assert q.virtual and repr(q.filter) == repr(p.filter)
    assert isinstance(q._filt.anchor, other) and q._filt.anchor == cls("ds")
    assert q._filt.facts is None
    assert in_family(p.with_filter(None), other).filter is None
