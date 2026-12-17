"""`.bidsignore`: the files it names are not data to select."""

import re

import pytest

from brainfilter.bidspath import AsyncBidsPath, BidsPath, PureBidsPath
from brainfilter.conditions import Not
from brainfilter.filter import BidsFilter, _BidsIgnore
from brainfilter.tests.conftest import awalk, walk

# -- the patterns -------------------------------------------------------------


@pytest.mark.parametrize(
    "text, rel, is_dir, ignored",
    [
        # a name at any depth
        ("extra", "extra", False, True),
        ("extra", "sub-01/extra", True, True),
        ("extra", "sub-01/extra/x.txt", False, True),  # inside an ignored dir
        ("extra", "sub-01/extras", False, False),
        # globs
        ("*.txt", "sub-01/anat/notes.txt", False, True),
        ("*.txt", "sub-01/anat/notes.txt.gz", False, False),
        ("sub-0?", "sub-01/x", False, True),
        ("sub-0[12]", "sub-02/x", False, True),
        ("sub-0[!12]", "sub-02/x", False, False),
        ("sub-0[!12]", "sub-03/x", False, True),
        # a slash at the start or in the middle anchors at the root
        ("/extra", "extra/x", False, True),
        ("/extra", "sub-01/extra/x", False, False),
        ("sub-01/anat", "sub-01/anat/x.nii", False, True),
        ("anat/x.nii", "sub-01/anat/x.nii", False, False),
        ("*/anat/*.json", "sub-01/anat/x.json", False, True),
        ("*/anat/*.json", "sub-01/ses-1/anat/x.json", False, False),
        # a trailing slash matches directories only
        ("anat/", "sub-01/anat/x.nii", False, True),
        ("anat/", "sub-01/func/anat", False, False),
        ("anat/", "sub-01/func/anat", True, True),
        # double stars
        ("**/anat/*.json", "sub-01/ses-1/anat/x.json", False, True),
        ("**/anat/*.json", "anat/x.json", False, True),
        ("sub-01/**/x.json", "sub-01/x.json", False, True),
        ("sub-01/**/x.json", "sub-01/ses-1/anat/x.json", False, True),
        ("sub-01/**", "sub-01/ses-1/anat/x.json", False, True),
        ("sub-01/**", "sub-01", True, False),
        ("**", "anything/at/all", False, True),
        # comments, blank lines, escapes
        ("# extra\n\nother", "# extra", False, False),
        ("\\#extra", "#extra", False, True),
        ("\\!extra", "!extra", False, True),
        ("extra   ", "extra", False, True),  # trailing spaces
        ("ex\\*", "ex*", False, True),
        ("ex\\*", "exa", False, False),
        # `!` re-includes, and the last matching pattern decides
        ("*.json\n!keep.json", "sub-01/keep.json", False, False),
        ("*.json\n!keep.json", "sub-01/drop.json", False, True),
        ("!keep.json\n*.json", "sub-01/keep.json", False, True),
        # ... but not a file inside an ignored directory
        ("extra/\n!extra/keep.json", "extra/keep.json", False, True),
        ("extra/*\n!extra/keep.json", "extra/keep.json", False, False),
        # trailing spaces are dropped, unless escaped
        ("trail\\ ", "trail ", False, True),
        ("trail\\ ", "trail", False, False),
        ("trail ", "trail ", False, False),
        ("trail\\\\ ", "trail\\", False, True),  # an escaped backslash
        # classes, as git reads them (each checked against `git check-ignore`)
        ("foo[!x]bar", "foo/bar", False, False),  # never matches /
        ("foo[!x]bar", "fooybar", False, True),
        ("[!/]x", "ax", False, True),
        ("[/]x", "ax", False, False),
        ("[\\d]x", "dx", False, True),  # backslash escapes
        ("[\\d]x", "\\x", False, False),
        ("[\\d]x", "5x", False, False),
        ("[[]x", "[x", False, True),
        ("[]]x", "]x", False, True),  # ] first is literal
        ("[!]]x", "ax", False, True),
        ("[!]]x", "]x", False, False),
        ("[a-]x", "-x", False, True),
        ("[[:digit:]]x", "5x", False, True),
        ("[[:digit:]]x", "dx", False, False),
        ("[[:alpha:]-z]x", "-x", False, True),
        ("[z-a]x", "zx", False, True),  # a reversed range
        ("[z-a]x", "bx", False, False),  # ... is its start
        ("[z-ab]x", "bx", False, True),
        # what git cannot match matches nothing
        ("foo[bar", "foo[bar", False, False),  # unterminated
        ("[[:bogus:]]x", "ax", False, False),  # unknown class
        ("trail\\", "trail\\", False, False),  # trailing backslash
        # never ignored
        ("*", "dataset_description.json", False, False),
        ("*", ".bidsignore", False, False),
        ("*", "sub-01/dataset_description.json", False, True),
    ],
)
def test_patterns(text, rel, is_dir, ignored):
    ignore = _BidsIgnore.parse(text)  # None when no pattern can match
    assert (ignore is not None and ignore.ignores(rel, is_dir)) is ignored


def test_no_patterns():
    assert _BidsIgnore.parse("") is None
    assert _BidsIgnore.parse("# only a comment\n\n   \n/\n") is None


@pytest.mark.parametrize(
    "pattern",
    [
        "[z-a]*",
        "[[]x",
        "foo[bar",
        "[[:bogus:]]x",
        "x[",
        "\\",
        "[\\",
    ],
)
def test_odd_patterns_neither_raise_nor_warn(pattern, recwarn):
    re.purge()  # a regex already compiled would not warn again
    ignore = _BidsIgnore.parse(f"{pattern}\nextra\n")
    for rel in ("zz", "[x", "foo[bar", "ax", "x[", "\\"):
        ignore.ignores(rel)
    assert ignore.ignores("extra")
    assert not recwarn.list


def test_a_walk_survives_a_malformed_class(tmp_path):
    root = BidsPath(str(tmp_path))
    _write(root, {**FILES, ".bidsignore": "[z-a]*\n[[:bogus:]]\n"})
    assert _rel(walk(BidsFilter(), root), root) == _rel(
        walk(BidsFilter(bidsignore=False), root), root
    )


# -- walking ------------------------------------------------------------------

FILES = {
    "dataset_description.json": "{}",
    "participants.tsv": "participant_id\nsub-01\nsub-02\n",
    "README": "x",
    "T2w.json": "{}",
    "sub-01/anat/sub-01_T1w.nii.gz": "x",
    "sub-01/anat/sub-01_T1w.json": "{}",
    "sub-01/anat/sub-01_T2w.nii.gz": "x",
    "sub-01/anat/sub-01_notes.txt": "x",
    "sub-01/extra/deep/file.nii.gz": "x",
    "sub-02/anat/sub-02_T1w.nii.gz": "x",
    "sub-02/anat/sub-02_T1w.json": "{}",
}
IGNORE = (
    "# not BIDS\n*.txt\nextra/\n*_T2w.nii.gz\nsub-02/anat/*\n!sub-02/anat/*.nii.gz\n"
)


def _write(root, files):
    root = root.with_mode("w")
    for rel, content in files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)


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
        root = BidsPath("memory://ignored")
    else:
        root = BidsPath(str(tmp_path / "ignored"))
    _write(root, {**FILES, ".bidsignore": IGNORE})
    return root


def _rel(paths, root):
    return [p.relative_to(root).as_posix() for p in paths]


# The ignored files are never selected (sub-02_T1w.json among them); T2w.json
# is not ignored, and matched on its own name.
KEPT = [
    ".bidsignore",
    "README",
    "T2w.json",
    "dataset_description.json",
    "participants.tsv",
    "sub-01/anat/sub-01_T1w.json",
    "sub-01/anat/sub-01_T1w.nii.gz",
    "sub-02/anat/sub-02_T1w.nii.gz",
]


def test_walk_honours_bidsignore(ds):
    assert _rel(walk(BidsFilter(), ds), ds) == KEPT
    assert _rel(walk(BidsFilter(bidsignore=False), ds), ds) == sorted(
        [
            ".bidsignore",
            "README",
            "T2w.json",
            "dataset_description.json",
            "participants.tsv",
            *[k for k in FILES if k.startswith("sub-")],
        ]
    )
    # the T2w images are ignored; T2w.json is not
    assert _rel(walk(BidsFilter(suffix="T2w"), ds), ds) == ["T2w.json"]


def test_ignored_folders_are_not_listed(ds, listed_dirs):
    if ds.is_local():
        pytest.skip("counts the listings of the memory store")
    # a condition on the datatype may rule out a folder below a subject,
    # so the walk lists sub-01 one level at a time
    f = BidsFilter(datatype=Not("func"))
    walk(f, ds)
    assert "/ignored/sub-01/extra" not in listed_dirs
    listed_dirs.clear()
    walk(f & BidsFilter(bidsignore=False), ds)
    assert ("find", "/ignored/sub-01/extra") in listed_dirs.calls
    # nothing can be ruled out below a subject: one recursive listing of it,
    # which holds the ignored folder too, whose files are not kept
    listed_dirs.clear()
    kept = _rel(walk(BidsFilter(), ds), ds)
    assert ("find", "/ignored/sub-01") in listed_dirs.calls
    assert "sub-01/extra/deep/file.nii.gz" not in kept


def test_everything_ignored_but_the_dataset_level_files(tmp_path):
    root = BidsPath(str(tmp_path))
    _write(root, {**FILES, ".bidsignore": "*\n"})
    kept = _rel(walk(BidsFilter(), root), root)
    assert kept == sorted(p for p in kept if "/" not in p)
    assert {
        ".bidsignore",
        "README",
        "dataset_description.json",
        "participants.tsv",
    } <= set(kept)
    listing = [p for p in root.rglob("*") if p.is_file()]
    assert _rel(BidsFilter().select(listing, root=root), root) == kept


def test_ignored_dataset_level_files_are_kept(tmp_path):
    root = BidsPath(str(tmp_path))
    _write(
        root,
        {
            **FILES,
            "phenotype/scores.tsv": "participant_id\nsub-01\n",
            ".bidsignore": "participants.tsv\nREADME\nphenotype/\n",
        },
    )
    listing = [p for p in root.rglob("*") if p.is_file()]
    kept = _rel(walk(BidsFilter(), root), root)
    assert {"README", "participants.tsv", "phenotype/scores.tsv"} <= set(kept)
    assert _rel(BidsFilter().select(listing, root=root), root) == kept
    # they are considered, and matched as any file: they have no subject
    f = BidsFilter(sub="02")
    kept = _rel(walk(f, root), root)
    assert not {"README", "participants.tsv"} & set(kept)
    assert _rel(f.select(listing, root=root), root) == kept


def test_select_honours_a_bidsignore_it_can_read(ds):
    listing = [p for p in ds.rglob("*") if p.is_file()]
    assert _rel(BidsFilter().select(listing, root=ds), ds) == KEPT
    if ds.is_local():
        strings = [str(p) for p in listing]
        assert (
            _rel(map(BidsPath, BidsFilter().select(strings, root=str(ds))), ds) == KEPT
        )
    # relative strings, or pure paths: there is nothing to read
    rel = _rel(listing, ds)
    assert BidsFilter().select(rel) == BidsFilter(bidsignore=False).select(rel)
    pure = [PureBidsPath(r) for r in rel]
    assert BidsFilter().select(pure) == BidsFilter(bidsignore=False).select(pure)
    # a listing without the file is not ignoring anything
    no_file = [p for p in listing if p.name != ".bidsignore"]
    assert BidsFilter().select(no_file, root=ds) == (
        BidsFilter(bidsignore=False).select(no_file, root=ds)
    )


def test_an_ignored_participants_table(tmp_path):
    # still read by a participants filter, and kept
    root = BidsPath(str(tmp_path))
    _write(
        root,
        {
            **FILES,
            ".bidsignore": "participants.tsv\n",
            "participants.tsv": "participant_id\tgroup\nsub-01\ta\nsub-02\tb\n",
        },
    )
    assert "participants.tsv" in _rel(walk(BidsFilter(), root), root)
    f = BidsFilter(participants={"group": "b"})
    expected = ["sub-02/anat/sub-02_T1w.json", "sub-02/anat/sub-02_T1w.nii.gz"]
    got = _rel(walk(f, root), root)
    assert got == expected
    listing = [p for p in root.rglob("*") if p.is_file()]
    assert _rel(f.select(listing, root=root), root) == got


@pytest.mark.anyio
@pytest.mark.parametrize("backend", ["local", "memory"])
async def test_awalk_honours_bidsignore(backend, tmp_path, request):
    if backend == "memory":
        request.getfixturevalue("memory_store")
        _write(BidsPath("memory://ignored"), {**FILES, ".bidsignore": IGNORE})
        request.getfixturevalue("async_memory")
        root = AsyncBidsPath("memory://ignored")
    else:
        _write(BidsPath(str(tmp_path)), {**FILES, ".bidsignore": IGNORE})
        root = AsyncBidsPath(str(tmp_path))
    assert _rel(await awalk(BidsFilter(), root), root) == KEPT
    assert len(await awalk(BidsFilter(bidsignore=False), root)) > len(KEPT)


# -- ignored metadata still applies --------------------------------------------

INHERIT = {
    "dataset_description.json": "{}",
    "participants.tsv": "participant_id\tgroup\nsub-01\ta\nsub-02\tb\n",
    "task-rest_bold.json": '{"RepetitionTime": 2}',
    "sub-01/func/sub-01_task-rest_bold.nii.gz": "x",
    "sub-01/func/sub-01_task-rest_bold.json": '{"RepetitionTime": 1}',
    "sub-01/func/sub-01_task-rest_events.tsv": "onset\n0\n",
    "sub-01/func/sub-01_task-rest_physio.tsv.gz": "x",
    "sub-02/func/sub-02_task-rest_bold.nii.gz": "x",
    "sub-02/dwi/sub-02_dwi.nii.gz": "x",
    "sub-02/dwi/sub-02_dwi.bval": "0",
    "sub-02/dwi/sub-02_dwi.bvec": "0",
}


@pytest.fixture(params=["local", "memory"])
def inherit(request, tmp_path):
    if request.param == "memory":
        request.getfixturevalue("memory_store")
        return BidsPath("memory://inherit")
    return BidsPath(str(tmp_path / "inherit"))


def _walks(f, root):
    """What walk keeps, after checking that select keeps the same."""
    kept = _rel(walk(f, root), root)
    listing = [p for p in root.rglob("*") if p.is_file()]
    assert _rel(f.select(listing, root=root), root) == kept
    return kept


def test_an_ignored_nearest_sidecar_still_applies(inherit):
    _write(inherit, {**INHERIT, ".bidsignore": "sub-01/func/*.json\n"})
    bold = "sub-01/func/sub-01_task-rest_bold.nii.gz"
    sidecar = "sub-01/func/sub-01_task-rest_bold.json"
    # the value is the ignored sidecar's; the sidecar itself is not selected
    kept = _walks(BidsFilter(RepetitionTime=1), inherit)
    assert kept == [bold]
    assert bold not in _walks(BidsFilter(RepetitionTime=2), inherit)
    assert "task-rest_bold.json" in _walks(BidsFilter(RepetitionTime=2), inherit)
    assert sidecar not in _walks(BidsFilter(sub="01"), inherit)


def test_an_ignored_sidecar_does_not_come_along_with_its_data(inherit):
    # association adds the files a listing considers: not an ignored one
    _write(inherit, {**INHERIT, ".bidsignore": "sub-01/func/*.json\n"})
    f = BidsFilter(RepetitionTime=1, associated=True)
    kept = _walks(f, inherit)
    assert "sub-01/func/sub-01_task-rest_bold.nii.gz" in kept
    assert "sub-01/func/sub-01_task-rest_bold.json" not in kept
    assert "task-rest_bold.json" in kept


def test_ignored_tables_bvals_and_companions_are_not_selected(inherit):
    _write(
        inherit,
        {
            **INHERIT,
            ".bidsignore": "*.tsv\n*.tsv.gz\n*.bval\n*.bvec\n",
        },
    )
    kept = _walks(BidsFilter(), inherit)
    assert not any(p.endswith((".tsv.gz", ".bval", ".bvec")) for p in kept)
    assert [p for p in kept if p.endswith(".tsv")] == ["participants.tsv"]
    kept = _walks(BidsFilter(sub="02"), inherit)
    assert kept == [
        "sub-02/dwi/sub-02_dwi.nii.gz",
        "sub-02/func/sub-02_task-rest_bold.nii.gz",
    ]


def test_ignored_tables_bvals_and_companions_do_not_come_along(inherit):
    _write(
        inherit,
        {
            **INHERIT,
            ".bidsignore": "*.tsv\n*.tsv.gz\n*.bval\n*.bvec\n",
        },
    )
    kept = _walks(BidsFilter(associated=True), inherit)
    for rel in (
        "sub-01/func/sub-01_task-rest_events.tsv",
        "sub-01/func/sub-01_task-rest_physio.tsv.gz",
        "sub-02/dwi/sub-02_dwi.bval",
        "sub-02/dwi/sub-02_dwi.bvec",
    ):
        assert rel not in kept
    # a dataset-level file is never ignored
    assert "participants.tsv" in kept
    kept = _walks(BidsFilter(sub="02", associated=True), inherit)
    assert kept == [
        "dataset_description.json",
        "participants.tsv",
        "sub-02/dwi/sub-02_dwi.nii.gz",
        "sub-02/func/sub-02_task-rest_bold.nii.gz",
        "task-rest_bold.json",
    ]


def test_an_ignored_data_file_is_not_selected(inherit):
    _write(inherit, {**INHERIT, ".bidsignore": "*_bold.nii.gz\n"})
    kept = _walks(BidsFilter(), inherit)
    assert not any(p.endswith("_bold.nii.gz") for p in kept)
    # its sidecars are not ignored, and matched on their own names
    assert "task-rest_bold.json" in kept
    assert "sub-01/func/sub-01_task-rest_bold.json" in kept


def test_an_ignored_sidecar_directory(inherit):
    _write(
        inherit,
        {
            **INHERIT,
            ".bidsignore": "sub-01/func/\n",
            "sub-02/sub-02_task-rest_bold.json": '{"RepetitionTime": 3}',
        },
    )
    # sub-02 is described by a sidecar of an unignored folder...
    kept = _walks(BidsFilter(RepetitionTime=3), inherit)
    assert "sub-02/func/sub-02_task-rest_bold.nii.gz" in kept
    assert "sub-02/sub-02_task-rest_bold.json" in kept
    # ... and nothing of the ignored folder is kept, but it still holds the
    # data the top-level sidecar applies to
    kept = _walks(BidsFilter(sub="01"), inherit)
    assert not any(p.startswith("sub-01/func/") for p in kept)
    # a sidecar is matched on its own name, whatever is ignored below
    _write(inherit, {".bidsignore": "sub-01/func/\nsub-02/\n"})
    assert "task-rest_bold.json" in _walks(BidsFilter(), inherit)


def test_a_walk_never_lists_an_ignored_folder(memory_store, listed_dirs):
    root = BidsPath("memory://lists")
    _write(root, {**INHERIT, ".bidsignore": "sub-01/\n"})
    walk(BidsFilter(sub="02"), root)
    assert not any(d.startswith("/lists/sub-01") for d in listed_dirs)
    # nothing above an ignored folder depends on what it holds
    _write(root, {**INHERIT, ".bidsignore": "sub-01/\nsub-02/func/\n"})
    listed_dirs.clear()
    assert "task-rest_bold.json" in _rel(walk(BidsFilter(), root), root)
    assert "/lists/sub-01/func" not in listed_dirs
    assert "/lists/sub-02/func" not in listed_dirs
    assert "task-rest_bold.json" in _walks(BidsFilter(), root)


def test_an_ignored_participants_table_filters_awalk(tmp_path):
    import asyncio

    _write(
        BidsPath(str(tmp_path)),
        {
            **INHERIT,
            ".bidsignore": "participants.tsv\n",
        },
    )
    root = AsyncBidsPath(str(tmp_path))
    f = BidsFilter(participants={"group": "a"})
    kept = _rel(asyncio.run(awalk(f, root)), root)
    assert "sub-01/func/sub-01_task-rest_bold.nii.gz" in kept
    assert not any(p.startswith("sub-02/") for p in kept)
    # it has no subject, so no row to match
    assert "participants.tsv" not in kept
