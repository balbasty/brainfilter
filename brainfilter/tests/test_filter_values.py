"""Filters on sidecar values, on participants.tsv and on entity presence."""

import json
import re
import typing

import pytest
import typing_extensions

import brainfilter.filter as filter_module
from brainfilter._names import parse_path
from brainfilter.bidspath import AsyncBidsPath, BidsPath, PureBidsPath
from brainfilter.conditions import Glob, Not
from brainfilter.filter import BidsFilter
from brainfilter.tests.conftest import awalk, walk

Any = typing.Any
Never = typing_extensions.Never
Required = typing_extensions.Required

DATASET = {
    "dataset_description.json": {"Name": "values", "BIDSVersion": "1.10.0"},
    "participants.tsv": (
        "participant_id\tage\tgroup\n"
        "sub-01\t30\tcontrol\n"
        "sub-02\tn/a\tpatient\n"
        "sub-03\t17\tsham\n"
    ),
    "participants.json": {"age": {"Units": "year"}},
    "task-rest_bold.json": {
        "RepetitionTime": 2,
        "TaskName": "rest",
        "SliceTiming": [0.0, 0.5],
    },
    "sub-01/func/sub-01_task-rest_bold.nii.gz": b"",
    "sub-01/func/sub-01_task-rest_bold.json": {
        "EchoTime": 0.03,
        "PhaseEncodingDirection": "j",
        "IntendedFor": None,
        "Flag": True,
    },
    "sub-01/func/sub-01_task-rest_events.tsv": "onset\tduration\n0\t1\n",
    "sub-01/anat/sub-01_acq-mprage_T1w.nii.gz": b"",
    "sub-01/anat/sub-01_T1w.nii.gz": b"",
    "sub-02/func/sub-02_task-rest_bold.nii.gz": b"",
    "sub-02/func/sub-02_task-rest_bold.json": {
        "RepetitionTime": 1.5,
        "EchoTime": 0.025,
        "PhaseEncodingDirection": "j-",
        "B0FieldIdentifier": "fm",
        "Flag": 1,
    },
    "sub-03/func/sub-03_task-rest_bold.nii.gz": b"",
    "sub-04/anat/sub-04_T1w.nii.gz": b"",
}

BOLD = {s: f"sub-{s}/func/sub-{s}_task-rest_bold.nii.gz" for s in ("01", "02", "03")}
T1W = {
    "01": "sub-01/anat/sub-01_T1w.nii.gz",
    "01mp": "sub-01/anat/sub-01_acq-mprage_T1w.nii.gz",
    "04": "sub-04/anat/sub-04_T1w.nii.gz",
}


def _write(root, files):
    root = root.with_mode("w")
    for rel, content in files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, bytes):
            path.write_bytes(content)
        elif isinstance(content, str):
            path.write_text(content)
        else:
            path.write_text(json.dumps(content))


@pytest.fixture
def memory_store():
    pytest.importorskip("upath")
    from fsspec.implementations.memory import MemoryFileSystem

    MemoryFileSystem.store.clear()
    MemoryFileSystem.pseudo_dirs[:] = [""]
    yield
    MemoryFileSystem.store.clear()
    MemoryFileSystem.pseudo_dirs[:] = [""]


@pytest.fixture(params=["local", "memory"])
def ds(request, tmp_path):
    if request.param == "memory":
        request.getfixturevalue("memory_store")
        root = BidsPath("memory://values")
    else:
        root = BidsPath(str(tmp_path / "values"))
    _write(root, DATASET)
    return root


def _data(paths, root):
    """The image files among `paths`, relative to `root`."""
    return {p.relative_to(root).as_posix() for p in paths if p.name.endswith(".nii.gz")}


def _all(paths, root):
    return [p.relative_to(root).as_posix() for p in paths]


# -- sidecar values -----------------------------------------------------------


@pytest.mark.parametrize(
    "kwargs, expected",
    [
        # a plain value is compared with ==, and the nearest sidecar wins
        ({"RepetitionTime": 2.0}, {BOLD["01"], BOLD["03"]}),
        ({"RepetitionTime": 2}, {BOLD["01"], BOLD["03"]}),
        ({"RepetitionTime": 1.5}, {BOLD["02"]}),
        ({"RepetitionTime": "2"}, set()),  # a string is not a number
        ({"TaskName": "rest"}, set(BOLD.values())),
        ({"TaskName": "Rest"}, set()),  # strings are exact
        # a test
        ({"EchoTime": lambda t: t < 0.028}, {BOLD["02"]}),
        # a set is any of; a list is one value, compared whole
        ({"PhaseEncodingDirection": {"j", "j-"}}, {BOLD["01"], BOLD["02"]}),
        ({"SliceTiming": [0.0, 0.5]}, set(BOLD.values())),
        ({"SliceTiming": [0, 0.5]}, set(BOLD.values())),
        ({"SliceTiming": (0.0, 0.5)}, set(BOLD.values())),
        ({"SliceTiming": [0.5]}, set()),
        ({"SliceTiming": {0.0, 0.5}}, set()),  # neither is the list
        # presence
        ({"B0FieldIdentifier": Any}, {BOLD["02"]}),
        ({"B0FieldIdentifier": Required}, {BOLD["02"]}),
        ({"B0FieldIdentifier": Never}, {BOLD["01"], BOLD["03"], *T1W.values()}),
        ({"B0FieldIdentifier": {Never, "fm"}}, set(BOLD.values()) | set(T1W.values())),
        # None in a set is the JSON null, and null is there; alone, no filter
        ({"IntendedFor": {None}}, {BOLD["01"]}),
        ({"IntendedFor": {None, "x"}}, {BOLD["01"]}),
        ({"IntendedFor": lambda v: v is None}, {BOLD["01"]}),
        ({"IntendedFor": None}, set(BOLD.values()) | set(T1W.values())),
        ({"IntendedFor": Any}, {BOLD["01"]}),
        # a bool is not a number
        ({"Flag": True}, {BOLD["01"]}),
        ({"Flag": 1}, {BOLD["02"]}),
        # a glob or a regex matches text only
        ({"TaskName": Glob("re*")}, set(BOLD.values())),
        ({"TaskName": re.compile("res")}, set()),  # the whole value
        ({"RepetitionTime": Glob("2*")}, set()),
        # several fields: all of them
        ({"RepetitionTime": 2, "EchoTime": Any}, {BOLD["01"]}),
        ({"sidecar": {"RepetitionTime": 2}, "EchoTime": Any}, {BOLD["01"]}),
    ],
)
def test_sidecar_values(ds, kwargs, expected):
    assert _data(walk(BidsFilter(**kwargs), ds), ds) == expected


def test_sidecar_filters_match_every_kind_of_file(ds):
    # the image and its sidecar, whose merged value is 1.5; not the
    # sidecar above, whose value is 2
    kept = _all(walk(BidsFilter(RepetitionTime=1.5), ds), ds)
    assert kept == ["sub-02/func/sub-02_task-rest_bold.json", BOLD["02"]]
    kept = _all(walk(BidsFilter(RepetitionTime=2), ds), ds)
    assert "task-rest_bold.json" in kept
    assert "sub-02/func/sub-02_task-rest_bold.json" not in kept
    # a file no sidecar applies to has none of the fields
    assert "README" not in _all(walk(BidsFilter(EchoTime=Any), ds), ds)
    assert "participants.tsv" in _all(walk(BidsFilter(EchoTime=Never), ds), ds)


def test_sidecar_filters_keep_the_metadata_of_the_kept_data(ds):
    kept = _all(walk(BidsFilter(RepetitionTime=1.5), ds, associated=True), ds)
    assert kept == [
        "dataset_description.json",
        "participants.json",
        "participants.tsv",
        "sub-02/func/sub-02_task-rest_bold.json",
        BOLD["02"],
        "task-rest_bold.json",
    ]


def test_a_test_that_raises_on_a_wrong_value_fails(ds):
    for field, test in [
        ("RepetitionTime", lambda v: v.lower() == "2"),  # AttributeError
        ("TaskName", lambda v: v < 3),  # TypeError
        ("TaskName", lambda v: int(v) == 0),  # ValueError
    ]:
        assert _data(walk(BidsFilter(**{field: test}), ds), ds) == set()
    with pytest.raises(KeyError):
        walk(BidsFilter(TaskName=lambda v: {}[v]), ds)


@pytest.mark.parametrize(
    "keyword, meant",
    [
        ("Subjects", "sub"),
        ("Subject", "sub"),
        ("Sessions", "ses"),
        ("Datatypes", "datatype"),
        ("Suffix", "suffix"),
        ("Suffixes", "suffix"),
        ("Tasks", "task"),
        ("Extension", "extension"),
        ("Acquisition", "acq"),
        ("Participants", "participants"),
        ("Acq", "acq"),
        ("Run", "run"),
        ("Runs", "run"),
        ("Sub", "sub"),
    ],
)
def test_a_capitalised_keyword_is_a_misspelling(keyword, meant):
    with pytest.raises(TypeError, match=f"write {meant}=.*sidecar="):
        BidsFilter(**{keyword: "01"})
    # a sidecar field of that name goes in the mapping
    assert set(BidsFilter(sidecar={keyword: "01"}).sidecar) == {keyword}


def test_sidecar_keywords_and_mapping():
    with pytest.raises(TypeError, match="RepetitionTime"):
        BidsFilter(RepetitionTime=2, sidecar={"RepetitionTime": 2})
    with pytest.raises(TypeError, match="sidecar"):
        BidsFilter(repetitiontime=2)
    f = BidsFilter(sidecar={"weird-name": 1}, EchoTime=Any)
    assert set(f.sidecar) == {"weird-name", "EchoTime"}


def test_sidecars_are_read_once_and_only_for_passing_data(ds, monkeypatch):
    read = []
    real = filter_module._read_json

    def counting(path):
        read.append(path.name)
        return real(path)

    monkeypatch.setattr(filter_module, "_read_json", counting)
    walk(BidsFilter(EchoTime=Any), ds)
    # each sidecar once, `participants.json` as its own sidecar
    assert sorted(read) == sorted(
        {
            "task-rest_bold.json",
            "sub-01_task-rest_bold.json",
            "sub-02_task-rest_bold.json",
            "participants.json",
        }
    )
    read.clear()
    walk(BidsFilter(sub="02", EchoTime=Any), ds)
    assert sorted(read) == ["sub-02_task-rest_bold.json", "task-rest_bold.json"]
    read.clear()
    walk(BidsFilter(sub="02"), ds)
    assert read == []


def test_select_reads_sidecars_from_path_objects(ds):
    f = BidsFilter(RepetitionTime=2)
    listing = [p for p in ds.rglob("*") if p.is_file()]
    assert f.select(listing, root=ds) == walk(f, ds)
    with pytest.raises(TypeError, match="path objects"):
        f.select([p.relative_to(ds).as_posix() for p in listing])
    pure = [PureBidsPath(p.relative_to(ds).as_posix()) for p in listing]
    with pytest.raises(TypeError, match="path objects"):
        f.select(pure)


# -- participants.tsv ---------------------------------------------------------


@pytest.mark.parametrize(
    "kwargs, expected",
    [
        ({"participants": {"age": lambda a: a >= 18}}, {"01"}),
        ({"participants": {"group": {"control", "sham"}}}, {"01", "03"}),
        ({"participants": {"group": "patient", "age": {None}}}, {"02"}),
        ({"participants": {"age": 30}}, {"01"}),
        # a list or a tuple is one value, compared whole; a set is any of
        ({"participants": {"group": ["control", "sham"]}}, set()),
        ({"participants": {"group": ("control",)}}, set()),  # 30.0 in the table
        ({"participants": {"age": Any}}, {"01", "02", "03"}),
        ({"participants": {"weight": Never}}, {"01", "02", "03"}),
        ({"participants": {"weight": Any}}, set()),
        ({"participants": {"weight": 3}}, set()),
        ({"participants": {"group": Glob("c*")}}, {"01"}),
        # with sub=: both
        (
            {"participants": {"group": {"control", "patient"}}, "sub": ["02", "03"]},
            {"02"},
        ),
        ({"participants": {}}, {"01", "02", "03", "04"}),  # no filter
    ],
)
def test_participants(ds, kwargs, expected):
    kept = walk(BidsFilter(**kwargs), ds)
    subjects = {p.subject for p in kept if p.name.endswith(".nii.gz")}
    assert subjects == expected


def test_participants_match_the_files_of_the_subjects(ds):
    kept = _all(walk(BidsFilter(participants={"group": "control"}), ds), ds)
    assert kept == [
        T1W["01"],
        T1W["01mp"],
        "sub-01/func/sub-01_task-rest_bold.json",
        BOLD["01"],
        "sub-01/func/sub-01_task-rest_events.tsv",
    ]
    # a file without a subject has no row: each column is missing
    kept = _all(walk(BidsFilter(participants={"weight": Never}), ds), ds)
    assert "participants.tsv" in kept and "task-rest_bold.json" in kept
    assert T1W["04"] not in kept  # sub-04 has no row


def test_participants_keep_the_metadata_of_the_kept_data(ds):
    kept = _all(
        walk(BidsFilter(participants={"group": "control"}), ds, associated=True), ds
    )
    assert kept == [
        "dataset_description.json",
        "participants.json",
        "participants.tsv",
        T1W["01"],
        T1W["01mp"],
        "sub-01/func/sub-01_task-rest_bold.json",
        BOLD["01"],
        "sub-01/func/sub-01_task-rest_events.tsv",
        "task-rest_bold.json",
    ]


def test_participants_are_read_once(ds, monkeypatch):
    read = []
    real = filter_module._read_rows

    def counting(path):
        read.append(path.name)
        return real(path)

    monkeypatch.setattr(filter_module, "_read_rows", counting)
    walk(BidsFilter(participants={"age": Any}), ds)
    assert read == ["participants.tsv"]


def test_participants_need_a_table(tmp_path):
    root = BidsPath(str(tmp_path))
    _write(root, {k: v for k, v in DATASET.items() if k != "participants.tsv"})
    f = BidsFilter(participants={"age": Any})
    with pytest.raises(FileNotFoundError, match="participants.tsv"):
        walk(f, root)
    listing = [p for p in root.rglob("*") if p.is_file()]
    with pytest.raises(FileNotFoundError, match="participants.tsv"):
        f.select(listing, root=root)
    with pytest.raises(FileNotFoundError, match="participants.tsv"):
        walk(f, str(tmp_path / "missing"))
    assert walk(BidsFilter(), root)  # no filter, no need


def test_participants_need_an_id_column(tmp_path):
    root = BidsPath(str(tmp_path))
    _write(root, {**DATASET, "participants.tsv": "id\tage\nsub-01\t3\n"})
    with pytest.raises(ValueError, match="participant_id"):
        walk(BidsFilter(participants={"age": 3}), root)


def test_select_with_participants_needs_a_root(ds):
    f = BidsFilter(participants={"group": "control"})
    listing = [p.relative_to(ds).as_posix() for p in ds.rglob("*") if p.is_file()]
    with pytest.raises(TypeError, match="root"):
        f.select(listing)
    # path strings under a root that can be read
    under = [f"{ds}/{rel}" for rel in listing]
    assert f.select(under, root=str(ds)) == [
        f"{ds}/{p.relative_to(ds).as_posix()}" for p in walk(f, ds)
    ]


@pytest.mark.parametrize("suffix", ["beh.json", "events.tsv"])
def test_participants_with_orphan_metadata(suffix):
    # a metadata file that applies to no data file is judged on its subject,
    # and so is a companion with no recording, as any file
    listing = [
        "dataset_description.json",
        "participants.tsv",
        f"sub-01/beh/sub-01_task-x_{suffix}",
        f"sub-02/beh/sub-02_task-x_{suffix}",
    ]
    f = BidsFilter(participants={"age": Any})
    selection = filter_module._Selection(f, listing, frozenset(), subjects=[{"01"}])
    assert selection.finish({}) == [f"sub-01/beh/sub-01_task-x_{suffix}"]
    # with the dataset's files, by association
    selection = filter_module._Selection(
        f, listing, frozenset(), subjects=[{"01"}], associated=frozenset({"dataset"})
    )
    assert selection.finish({}) == [
        "dataset_description.json",
        f"sub-01/beh/sub-01_task-x_{suffix}",
    ]


# -- presence and absence of an entity ------------------------------------------

PRESENCE = [
    "sub-01/anat/sub-01_T1w.nii.gz",
    "sub-01/anat/sub-01_acq-mprage_T1w.nii.gz",
    "sub-01/anat/sub-01_acq-fse_T1w.nii.gz",
    "sub-01/func/sub-01_task-rest_run-1_bold.nii.gz",
    "sub-01/func/sub-01_task-rest_run-2_bold.nii.gz",
    "sub-01/func/sub-01_task-rest_bold.nii.gz",
]


def _images(f, listing=PRESENCE):
    return {i for i, p in enumerate(PRESENCE) if p in f.select(listing)}


# typing and typing_extensions give distinct objects on older Pythons
ABSENT_MARKERS = [
    typing.NoReturn,
    typing_extensions.Never,
    typing_extensions.NoReturn,
    *filter(None, [getattr(typing, "Never", None)]),
]
PRESENT_MARKERS = [
    typing.Any,
    typing_extensions.Any,
    typing_extensions.Required,
    *filter(None, [getattr(typing, "Required", None)]),
]


@pytest.mark.parametrize("never", ABSENT_MARKERS)
def test_never_keeps_files_without_the_entity(never):
    assert _images(BidsFilter(acq=never)) == {0, 3, 4, 5}
    assert _images(BidsFilter(entities={"acq": never})) == {0, 3, 4, 5}
    assert _images(BidsFilter(run=never)) == {0, 1, 2, 5}
    assert _images(BidsFilter(task=never)) == {0, 1, 2}
    assert _images(BidsFilter(ses=never)) == set(range(len(PRESENCE)))
    assert _images(BidsFilter(sub=never)) == set()
    assert _images(BidsFilter(datatype=never)) == set()


REMOVED_KEYWORDS = [
    ("subjects", "sub="),
    ("exclude_subjects", r"sub=Not\(\.\.\.\)"),
    ("sessions", "ses="),
    ("datatypes", "datatype="),
    ("suffixes", "suffix="),
    ("tasks", "task="),
]


@pytest.mark.parametrize("keyword, hint", REMOVED_KEYWORDS)
def test_a_plural_keyword_names_the_singular(keyword, hint):
    with pytest.raises(
        TypeError, match=f"unknown keywords {keyword}; use {hint} instead of {keyword}="
    ):
        BidsFilter(**{keyword: "01"})


@pytest.mark.parametrize("keyword", ["datatype", "suffix", "extension"])
def test_a_part_keyword_none_is_no_filter(keyword):
    import inspect

    assert inspect.signature(BidsFilter).parameters[keyword].default is None
    everything = set(range(len(PRESENCE)))
    assert _images(BidsFilter()) == everything
    assert _images(BidsFilter(**{keyword: None})) == everything
    # every image has a suffix and an extension, and is in a datatype folder
    assert _images(BidsFilter(**{keyword: Never})) == set()


def test_none_is_no_filter_on_an_entity_keyword():
    everything = set(range(len(PRESENCE)))
    assert _images(BidsFilter(sub=None)) == everything
    assert _images(BidsFilter(entities={"task": None})) == everything
    assert _images(BidsFilter(sub=Never)) == set()
    assert _images(BidsFilter(entities={"task": Never})) == {0, 1, 2}
    assert _images(BidsFilter(task=[Never, "rest"])) == everything


@pytest.mark.parametrize(
    "kwargs",
    [
        {"acq": {None, "x"}},
        {"task": [None]},
        {"entities": {"acq": (None,)}},
        {"datatype": {None, "anat"}},
        {"suffix": [None]},
        {"extension": {None}},
        {"acq": Not({None, "x"})},
    ],
)
def test_none_among_values_is_refused(kwargs):
    with pytest.raises(TypeError, match=r"use Missing \(typing.Never\)"):
        BidsFilter(**kwargs)


@pytest.mark.parametrize(
    "kwargs",
    [
        {"acq": Not(None)},
        {"datatype": Not(None)},
        {"RepetitionTime": Not(None)},
        {"participants": {"age": Not(None)}},
    ],
)
def test_not_none_is_refused(kwargs):
    with pytest.raises(TypeError, match=r"Not\(None\)"):
        BidsFilter(**kwargs)


@pytest.mark.parametrize("anything", PRESENT_MARKERS)
def test_any_keeps_files_with_the_entity(anything):
    assert _images(BidsFilter(acq=anything)) == {1, 2}
    assert _images(BidsFilter(run=anything)) == {3, 4}
    assert _images(BidsFilter(ses=anything)) == set()


def test_presence_mixes_with_values():
    assert _images(BidsFilter(acq={Never, "mprage"})) == {0, 1, 3, 4, 5}
    assert _images(BidsFilter(acq=[Never, "mprage"])) == {0, 1, 3, 4, 5}
    assert _images(BidsFilter(acq=(Never, Glob("f*")))) == {0, 2, 3, 4, 5}
    assert _images(BidsFilter(acq={Any, "mprage"})) == {1, 2}
    assert _images(BidsFilter(run={Never, 2})) == {0, 1, 2, 4, 5}


def test_label_tests_are_functions_of_the_label():
    assert _images(BidsFilter(run=lambda r: int(r) > 1)) == {4}
    assert _images(BidsFilter(acq=lambda a: a.startswith("m"))) == {1}


def test_an_empty_filter_still_keeps_everything():
    assert _images(BidsFilter()) == set(range(len(PRESENCE)))
    assert _images(BidsFilter(acq=[])) == set(range(len(PRESENCE)))


@pytest.mark.parametrize("empty", [set(), [], (), frozenset(), {}.keys(), iter([])])
def test_an_empty_collection_is_no_filter(empty):
    listing = ["dataset_description.json", *PRESENCE]
    assert BidsFilter(sub=empty).select(listing) == BidsFilter().select(listing)


def test_not_of_an_empty_collection_keeps_nothing():
    listing = [
        "dataset_description.json",
        "participants.tsv",
        *PRESENCE,
        "sub-01/anat/sub-01_T1w.json",
    ]
    for f in (
        BidsFilter(sub=Not(set())),
        BidsFilter(acq=Not([])),
        BidsFilter(kind=Not(set())),
    ):
        assert f.select(listing) == []
        assert all(f.matches(p) is False for p in listing)


def test_an_empty_collection_walks_the_whole_dataset(tmp_path):
    root = BidsPath(str(tmp_path / "ds"))
    _write(root, DATASET)
    assert _all(walk(BidsFilter(sub=set()), root), root) == (
        _all(walk(BidsFilter(), root), root)
    )
    assert _data(walk(BidsFilter(sub=Not(set())), root), root) == set()
    assert _data(walk(BidsFilter(Flag=Not(set())), root), root) == set()


def test_the_docstring_says_what_an_empty_collection_does():
    doc = " ".join(BidsFilter.__doc__.split())
    assert "An empty collection (`sub=set()`) is no filter" in doc
    assert "`sub=Not(set())`" in doc


# A sidecar that describes no data file of the listing.
ORPHAN = ["sub-01/beh/sub-01_task-x_beh.json"]
ORPHAN_LISTING = ["dataset_description.json", *ORPHAN]
# A companion with no recording to describe.
LONE_EVENTS = ["dataset_description.json", "sub-01/beh/sub-01_task-x_events.tsv"]


@pytest.mark.parametrize("listing", [ORPHAN_LISTING, LONE_EVENTS])
@pytest.mark.parametrize(
    "value, kept",
    [
        ("x", False),  # a filter on an entity a name lacks fails
        (Never, True),  # ... unless it admits a name without it
        ({Never, "x"}, True),
        (Any, False),
        (Required, False),
        ({Any, "x"}, False),
        ({Any, Never}, True),
    ],
)
def test_presence_on_a_name_without_the_entity(listing, value, kept):
    # every kind of file is judged the same way, the dataset's files too
    assert BidsFilter(acq=value).select(listing) == (listing if kept else [])
    assert BidsFilter(acq=value).select(listing[1:]) == (listing[1:] if kept else [])


@pytest.mark.parametrize(
    "value, content, kept",
    [
        (2, {"RepetitionTime": 2}, ORPHAN),
        (2, {}, []),
        ({2, None}, {"RepetitionTime": None}, ORPHAN),
        (Never, {}, ORPHAN_LISTING),
        (Never, {"RepetitionTime": 2}, ORPHAN_LISTING[:1]),
        (Any, {"RepetitionTime": 2}, ORPHAN),
        (Any, {}, []),
        ({Any, Never}, {}, ORPHAN_LISTING),
    ],
)
def test_sidecar_filters_on_an_orphan_sidecar_read_its_own_values(
    value,
    content,
    kept,
):
    # a sidecar that describes no file is its own nearest sidecar; the
    # dataset's description is no sidecar, and has no value
    selection = filter_module._Selection(
        BidsFilter(RepetitionTime=value), ORPHAN_LISTING, frozenset()
    )
    assert selection.reads == set(ORPHAN)
    assert selection.finish({ORPHAN[0]: content}) == kept


@pytest.mark.parametrize(
    "content, error, message",
    [
        ("{bad", json.JSONDecodeError, "sub-01_task-rest_bold.json.*not valid JSON"),
        ("[1, 2]", TypeError, "sub-01_task-rest_bold.json.*not hold a JSON object"),
    ],
)
def test_a_sidecar_that_cannot_be_read(tmp_path, content, error, message):
    root = BidsPath(str(tmp_path))
    _write(root, DATASET)
    _write(root, {"sub-01/func/sub-01_task-rest_bold.json": content})
    with pytest.raises(error, match=message):
        walk(BidsFilter(EchoTime=Any), root)
    listing = [p for p in root.rglob("*") if p.is_file()]
    with pytest.raises(error, match=message):
        BidsFilter(EchoTime=Any).select(listing, root=root)


@pytest.mark.anyio
@pytest.mark.parametrize(
    "content, error",
    [
        ("{bad", json.JSONDecodeError),
        ("[1, 2]", TypeError),
    ],
)
async def test_awalk_a_sidecar_that_cannot_be_read(tmp_path, content, error):
    _write(BidsPath(str(tmp_path)), DATASET)
    _write(BidsPath(str(tmp_path)), {"sub-01/func/sub-01_task-rest_bold.json": content})
    with pytest.raises(error, match="sub-01_task-rest_bold.json"):
        await awalk(BidsFilter(EchoTime=Any), str(tmp_path))


# -- the dataset root ------------------------------------------------------------

ROOTLESS = {
    "task-rest_bold.json": {"RepetitionTime": 2},
    "sub-01/sub-01_task-rest_bold.json": {"EchoTime": 0.03},
    "sub-01/func/sub-01_task-rest_bold.nii.gz": b"",
    "sub-01/func/sub-01_task-rest_bold.json": {"Flag": True},
    "sub-02/func/sub-02_task-rest_bold.nii.gz": b"",
}
DESCRIPTION = {"dataset_description.json": {"Name": "x", "BIDSVersion": "1.10.0"}}


def _selects(f, root):
    """What walk keeps, after checking that select and awalk keep it too."""
    import asyncio

    kept = _all(walk(f, root), root)
    listing = [p for p in root.rglob("*") if p.is_file()]
    assert _all(f.select(listing, root=root), root) == kept
    aroot = AsyncBidsPath(str(root))
    assert _all(asyncio.run(awalk(f, aroot)), aroot) == kept
    return kept


def test_the_listing_root_is_a_dataset_root(tmp_path):
    root = BidsPath(str(tmp_path / "rootless"))
    _write(root, ROOTLESS)
    bold = "sub-01/func/sub-01_task-rest_bold.nii.gz"
    # (a path alone, without a description, finds the sidecars beside it)
    assert [s.name for s in (root / bold).sidecars] == ["sub-01_task-rest_bold.json"]
    # a selection inherits from its listing root: every sidecar applies
    assert _data(walk(BidsFilter(Flag=True), root), root) == {bold}
    assert _data(walk(BidsFilter(RepetitionTime=2), root), root) == {
        bold,
        "sub-02/func/sub-02_task-rest_bold.nii.gz",
    }
    assert _selects(BidsFilter(EchoTime=Any), root) == [
        "sub-01/func/sub-01_task-rest_bold.json",
        bold,
        "sub-01/sub-01_task-rest_bold.json",
    ]
    assert "task-rest_bold.json" in _selects(BidsFilter(RepetitionTime=2), root)
    # the sidecars match on their own names
    kept = _selects(BidsFilter(datatype="func"), root)
    assert kept == [
        "sub-01/func/sub-01_task-rest_bold.json",
        bold,
        "sub-02/func/sub-02_task-rest_bold.nii.gz",
    ]
    # and on their subject
    assert _selects(BidsFilter(sub="02"), root) == [
        "sub-02/func/sub-02_task-rest_bold.nii.gz"
    ]


def test_with_a_description_sidecars_are_inherited(tmp_path):
    root = BidsPath(str(tmp_path / "rooted"))
    _write(root, {**ROOTLESS, **DESCRIPTION})
    bold = "sub-01/func/sub-01_task-rest_bold.nii.gz"
    assert _data(walk(BidsFilter(RepetitionTime=2), root), root) == {
        bold,
        "sub-02/func/sub-02_task-rest_bold.nii.gz",
    }
    assert _selects(BidsFilter(EchoTime=Any), root) == [
        "sub-01/func/sub-01_task-rest_bold.json",
        bold,
        "sub-01/sub-01_task-rest_bold.json",
    ]
    assert _selects(BidsFilter(RepetitionTime=2), root) == [
        "sub-01/func/sub-01_task-rest_bold.json",
        bold,
        "sub-01/sub-01_task-rest_bold.json",
        "sub-02/func/sub-02_task-rest_bold.nii.gz",
        "task-rest_bold.json",
    ]
    assert "task-rest_bold.json" not in _selects(BidsFilter(datatype="func"), root)


def test_a_nested_description_is_the_root_of_what_is_below_it(tmp_path):
    root = BidsPath(str(tmp_path / "nested"))
    _write(
        root,
        {
            **ROOTLESS,
            **DESCRIPTION,
            "sub-01/dataset_description.json": {},
        },
    )
    bold = "sub-01/func/sub-01_task-rest_bold.nii.gz"
    assert [s.name for s in (root / bold).sidecars] == [
        "sub-01_task-rest_bold.json",
        "sub-01_task-rest_bold.json",
    ]
    assert _data(walk(BidsFilter(RepetitionTime=2), root), root) == {
        "sub-02/func/sub-02_task-rest_bold.nii.gz",
    }
    assert _data(walk(BidsFilter(EchoTime=0.03), root), root) == {bold}
    assert _selects(BidsFilter(RepetitionTime=2), root) == [
        "sub-02/func/sub-02_task-rest_bold.nii.gz",
        "task-rest_bold.json",
    ]
    # the names below it are judged as before: it roots inheritance only
    assert _selects(BidsFilter(sub="01", datatype="func"), root) == [
        "sub-01/func/sub-01_task-rest_bold.json",
        bold,
    ]


SHAPES = {
    "rooted": {**DATASET},
    "rootless": {k: v for k, v in DATASET.items() if k != "dataset_description.json"},
    "nested": {
        **DATASET,
        "sub-01/dataset_description.json": {},
        "sub-01/sub-01_task-rest_bold.json": {"X": 1},
        "sub-02/sub-02_task-rest_bold.json": {"X": 2},
    },
    "in a session": {
        **DESCRIPTION,
        "T1w.json": {},
        "ses-1_T1w.json": {},
        "sub-01/sub-01_T1w.json": {},
        "sub-01/ses-1/dataset_description.json": {},
        "sub-01/ses-1/sub-01_ses-1_T1w.json": {},
        "sub-01/ses-1/anat/sub-01_ses-1_T1w.nii.gz": b"",
        "sub-01/ses-1/anat/sub-01_ses-1_T1w.json": {},
        "sub-01/ses-2/anat/sub-01_ses-2_T1w.nii.gz": b"",
    },
    "ignored": {**DATASET, ".bidsignore": "*.json\nsub-02/\n"},
}


@pytest.mark.parametrize("shape", sorted(SHAPES))
def test_the_sidecars_a_filter_reads_are_path_sidecars(tmp_path, shape):
    root = BidsPath(str(tmp_path / "shape"))
    _write(root, SHAPES[shape])
    listing = sorted(
        p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file()
    )
    # whatever `.bidsignore` names: the scopes are those of the listing
    scopes = filter_module._Scopes()
    for rel in listing:
        scopes.note(rel)
    parsed = [parse_path(rel) for rel in listing]
    data = [p for p in parsed if PureBidsPath(p.path).kind == "data"]
    chains = filter_module._sidecar_chains(data, parsed, scopes)
    assert chains
    for item, chain in chains.items():
        expected = tuple(s.relative_to(root).as_posix() for s in (root / item).sidecars)
        assert chain == expected, item


# -- async ----------------------------------------------------------------------


@pytest.fixture(params=["local", "memory"])
def ads(request, tmp_path):
    if request.param == "memory":
        request.getfixturevalue("memory_store")
        _write(BidsPath("memory://values"), DATASET)
        request.getfixturevalue("async_memory")
        return AsyncBidsPath("memory://values")
    _write(BidsPath(str(tmp_path / "values")), DATASET)
    return AsyncBidsPath(str(tmp_path / "values"))


ASYNC_FILTERS = [
    BidsFilter(RepetitionTime=2),
    BidsFilter(EchoTime=lambda t: t < 0.028),
    BidsFilter(B0FieldIdentifier=Never),
    BidsFilter(IntendedFor={None}),
    BidsFilter(participants={"group": {"control", "sham"}}),
    BidsFilter(participants={"age": Any}, PhaseEncodingDirection=Any),
    BidsFilter(acq={Never, "mprage"}, run=Never),
]


@pytest.mark.anyio
async def test_awalk_values(ads, tmp_path, monkeypatch):
    local = BidsPath(str(tmp_path / "expected"))  # what walk keeps
    _write(local, DATASET)
    for f in ASYNC_FILTERS:
        kept = await awalk(f, ads)
        assert all(isinstance(p, AsyncBidsPath) for p in kept)
        assert _all(kept, ads) == _all(walk(f, local), local)
    read = []
    real = filter_module._aread_json

    async def counting(path):
        read.append(path.name)
        return await real(path)

    monkeypatch.setattr(filter_module, "_aread_json", counting)
    await awalk(BidsFilter(EchoTime=Any), ads)
    assert sorted(read) == sorted(
        {
            "task-rest_bold.json",
            "sub-01_task-rest_bold.json",
            "sub-02_task-rest_bold.json",
            "participants.json",
        }
    )


@pytest.mark.anyio
async def test_awalk_reads_and_lists_a_few_at_a_time(tmp_path, monkeypatch):
    import asyncio

    files = dict(DATASET)
    for s in range(10):
        files[f"sub-1{s}/func/sub-1{s}_task-rest_bold.nii.gz"] = b""
        files[f"sub-1{s}/func/sub-1{s}_task-rest_bold.json"] = {"EchoTime": 1}
    _write(BidsPath(str(tmp_path)), files)
    monkeypatch.setattr(filter_module, "_CONCURRENCY", 3)
    running, most = 0, {}

    def counting(name, real):
        async def call(path, *args):
            nonlocal running
            running += 1
            most[name] = max(most.get(name, 0), running)
            await asyncio.sleep(0.001)
            try:
                return await real(path, *args)
            finally:
                running -= 1

        return call

    for name in ("_aread_json", "_alist"):
        monkeypatch.setattr(
            filter_module, name, counting(name, getattr(filter_module, name))
        )
    kept = await awalk(BidsFilter(EchoTime=Any), str(tmp_path))
    assert len(_data(kept, AsyncBidsPath(str(tmp_path)))) == 12
    assert most == {"_aread_json": 3, "_alist": 3}


@pytest.mark.anyio
async def test_awalk_participants_need_a_table(tmp_path):
    _write(
        BidsPath(str(tmp_path)),
        {k: v for k, v in DATASET.items() if k != "participants.tsv"},
    )
    with pytest.raises(FileNotFoundError, match="participants.tsv"):
        await awalk(BidsFilter(participants={"age": Any}), str(tmp_path))


def test_present_and_missing_are_the_typing_markers():
    import brainfilter

    assert brainfilter.Present is typing_extensions.Required
    assert brainfilter.Missing is typing_extensions.Never
    assert {"Present", "Missing"} <= set(brainfilter.__all__)
    assert _images(BidsFilter(acq=brainfilter.Present)) == {1, 2}
    assert _images(BidsFilter(acq=brainfilter.Missing)) == _images(
        BidsFilter(acq=typing_extensions.Never)
    )


def test_dataclasses_missing_is_not_a_marker():
    import dataclasses

    # an ordinary value: a label never equals its text
    assert _images(BidsFilter(acq=dataclasses.MISSING)) == set()


@pytest.mark.parametrize(
    "make",
    [
        list,
        tuple,
        set,
        frozenset,
        lambda v: dict.fromkeys(v).keys(),
        dict.fromkeys,
        iter,
        lambda v: (x for x in v),
    ],
)
def test_every_iterable_is_any_of_on_a_label(make):
    assert _images(BidsFilter(acq=make(["mprage", "fse"]))) == _images(
        BidsFilter(acq={"mprage", "fse"})
    )
    assert _images(BidsFilter(run=make([1, 2]))) == _images(BidsFilter(run={1, 2}))
    assert _images(BidsFilter(extension=make(["nii.gz"]))) == _images(BidsFilter())


def test_a_range_is_any_of_on_an_index_entity():
    assert _images(BidsFilter(run=range(1, 3))) == _images(BidsFilter(run={1, 2}))


def test_a_string_is_one_label():
    assert _images(BidsFilter(acq="fse")) == _images(BidsFilter(acq={"fse"}))
    assert _images(BidsFilter(acq=b"fse")) == set()
