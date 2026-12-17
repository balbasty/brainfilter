import copy
import pickle
import re
from pathlib import Path

import pytest

from brainfilter.conditions import (
    And,
    AndGlob,
    Glob,
    Globish,
    Missing,
    Not,
    NotACondition,
    Or,
    OrGlob,
    Present,
    Regex,
    Regexish,
)
from brainfilter.filter import BidsFilter
from brainfilter.tests.conftest import walk


def test_glob_call():
    g = Glob("sub-*/anat/*.nii.gz")
    assert g("sub-01/anat/sub-01_T1w.nii.gz")
    assert g(Path("sub-01/anat/sub-01_T1w.nii.gz"))
    assert not g("sub-01/func/sub-01_bold.nii.gz")


def test_glob_absolute():
    g = Glob("/data/*.json")
    assert g.root == Path("/")
    assert g("/data/x.json")
    assert not g("data/x.json")


def test_glob_truediv():
    g = Glob("sub-*") / "anat" / Glob("*.json")
    assert isinstance(g, Glob)
    assert str(g) == str(Path("sub-*/anat/*.json"))
    g = "/data" / Glob("**/*.json")
    assert isinstance(g, Glob)
    assert str(g) == str(Path("/data/**/*.json"))
    g = Glob("sub-*") / OrGlob("*.json", "*.tsv")
    assert isinstance(g, OrGlob)
    assert g("sub-01/x.tsv") and not g("sub-01/x.nii")


def test_glob_iter(tmp_path):
    for name in ("a.json", "b.json", "c.tsv"):
        (tmp_path / name).touch()
    assert set(tmp_path / Glob("*.json")) == {tmp_path / "a.json", tmp_path / "b.json"}
    assert set(tmp_path / OrGlob("a.*", "c.*")) == {
        tmp_path / "a.json",
        tmp_path / "c.tsv",
    }
    both = AndGlob(tmp_path / Glob("*.json"), tmp_path / Glob("a.*"))
    assert set(both) == {tmp_path / "a.json"}


def test_regex():
    r = Regex(r"sub-\d+")
    assert r("data/sub-01/anat")
    assert not r("data/sub-xx/anat")
    assert Regex(re.compile("anat"))("sub-01/anat")


def test_regex_full():
    r = Regex("1", full=True)
    assert r("1") and not r("10") and not r("sub-1")
    assert Regex(re.compile("sub-1"), full=True)("sub-1")
    assert not Regex("1")("sub-2") and Regex("1")("sub-10")
    assert repr(r) == "Regex(re.compile('1'), full=True)"
    either = Regexish("a", "b", full=True)
    assert either("a") and either("b") and not either("ab")


def test_factories():
    g = Glob("*.json")
    assert Globish(g) is g and g.pattern == "*.json"
    assert isinstance(Globish("*.json"), Glob)
    assert isinstance(Globish("*.json", "*.tsv"), OrGlob)
    r = Regex("x")
    assert Regexish(r) is r and r.pattern.pattern == "x"
    assert isinstance(Regexish("x"), Regex)
    # several arguments combine as any-of, for regexes and globs alike
    either = Regexish("x", "y")
    assert isinstance(either, Or) and not isinstance(either, And)
    assert either("x") and either("y") and not either("z")
    either = Globish("*.json", "*.tsv")
    assert either("a.json") and either("a.tsv") and not either("a.nii")
    with pytest.raises(ValueError):
        Globish()
    with pytest.raises(ValueError):
        Regexish()


def test_and_or():
    cond = And("sub-*", re.compile(r"\.json$"))
    assert isinstance(cond.cond[0], Glob) and isinstance(cond.cond[1], Regex)
    assert cond("sub-01_T1w.json")
    assert not cond("sub-01_T1w.nii")
    assert not cond("ses-01.json")
    cond = Or("*.json", Regex(r"\.tsv$"))
    assert cond("a.json") and cond("a.tsv") and not cond("a.nii")
    with pytest.raises(NotACondition.Error):
        And(1)
    with pytest.raises(NotACondition.Error):
        Or(1)


def test_regex_full_defaults_to_the_caller():
    r = Regex("a")
    assert r.full is None and r("ba")  # searches when used alone
    assert repr(Regex("a", full=False)) == "Regex(re.compile('a'), full=False)"
    # an explicit `full` survives a copy and Regexish
    assert Regex(Regex("a", full=True)).full is True
    assert Regexish(Regex("a"), full=True).full is True
    assert not Regexish(Regex("a"), full=True)("ba")
    assert Regexish(Regex("a", full=False), full=True).full is False
    either = Regexish(Or(Regex("a"), Regex("b", full=False)), full=True)
    assert [c.full for c in either.cond] == [True, False]


@pytest.mark.parametrize(
    "value",
    [
        "02",
        {"01", "02"},
        Missing,
        Glob("0*"),
        re.compile("0[12]"),
    ],
)
def test_not_pickles_and_copies(value):
    for copied in (
        pickle.loads(pickle.dumps(Not(value))),
        copy.copy(Not(value)),
        copy.deepcopy(Not(value)),
    ):
        assert isinstance(copied, Not)
        # (a set may print its members in another order once copied)
        assert repr(copied) == repr(Not(value)) or copied.value == value


def test_not_of_not_stays_its_value_through_pickle():
    assert pickle.loads(pickle.dumps(Not(Not("02")))) == "02"


@pytest.mark.parametrize(
    "make",
    [
        lambda: BidsFilter(sub=Not("02")),
        lambda: BidsFilter(sub="01") & BidsFilter(acq=Not("x")),
        lambda: ~BidsFilter(run=Not({1, 2})) | BidsFilter(sub=Not(Missing)),
        lambda: BidsFilter(Flag=Not(True), participants={"age": Not(Missing)}),
    ],
)
def test_a_filter_holding_not_pickles_and_copies(make):
    f = make()
    listing = [
        "dataset_description.json",
        "sub-01/anat/sub-01_T1w.nii.gz",
        "sub-01/anat/sub-01_acq-x_T1w.nii.gz",
        "sub-02/func/sub-02_task-a_run-1_bold.nii.gz",
        "sub-03/func/sub-03_task-a_bold.nii.gz",
    ]
    for copied in (pickle.loads(pickle.dumps(f)), copy.deepcopy(f)):
        assert repr(copied) == repr(f)
        if not f._reads_sidecars and not f._reads_participants:
            assert copied.select(listing) == f.select(listing)


def test_a_filter_on_sidecar_values_pickles(tmp_path):
    from brainfilter.bidspath import BidsPath

    root = BidsPath(str(tmp_path / "ds")).with_mode("w")
    files = {
        "dataset_description.json": "{}",
        "sub-01/func/sub-01_task-a_bold.nii.gz": "",
        "sub-01/func/sub-01_task-a_bold.json": '{"EchoTime": 0.03, "On": true}',
        "sub-02/func/sub-02_task-a_bold.nii.gz": "",
        "sub-02/func/sub-02_task-a_bold.json": '{"EchoTime": 0.05, "Name": "x"}',
    }
    for rel, text in files.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(text)
    f = BidsFilter(
        EchoTime={0.03, Missing},
        On=Not(False),
        sidecar={"Other": Not({None})},
    ) | BidsFilter(Name=Glob("x*"), EchoTime=0.05)
    g = BidsFilter(On=True, EchoTime=Present)
    for h in (f, g):
        copied = pickle.loads(pickle.dumps(h))
        assert repr(copied) == repr(h)
        assert walk(copied, root) == walk(h, root)
    assert len(walk(f, root)) == 5
    assert len(walk(g, root)) == 2
