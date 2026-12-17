"""The file and folder types: the classes a BIDS path takes from its name.

A path of each family (`BidsPath`, `AsyncBidsPath`, `PureBidsPath`) is
built as an instance of one of the classes of this module, picked from its
name and its parent's name, without touching the filesystem:

    >>> BidsPath("ds/participants.tsv")
    BidsParticipantsFile('ds/participants.tsv')
    >>> type(BidsPath("ds/sub-01/dwi/sub-01_dwi.nii.gz")).__name__
    'BidsDwiFile'

Each class adds to the generic path what its kind of file has: a JSON file
is a mapping of its content (`BidsJSONFile`), a TSV file a mapping of its
columns (`BidsTSVFile`), a diffusion image has its gradient tables
(`BidsDwiFile.bval`), ... The classes are here to be tested against
(`isinstance(path, BidsJSONFile)`) and documented: a path is never built
from them directly, but from its family's root.

| Name                                 | Class (`BidsPath` family)     |
| ------------------------------------ | ----------------------------- |
| `code/`                              | `BidsCodeDirectory`           |
| `*.json`                             | `BidsSidecarFile`             |
| `dataset_description.json`           | `BidsDatasetDescriptionFile`  |
| `*.tsv`                              | `BidsTSVFile`                 |
| `participants.tsv`                   | `BidsParticipantsFile`        |
| `participants.json`                  | `BidsParticipantsSidecarFile` |
| `*_sessions.tsv`                     | `BidsSessionsFile`            |
| `*_sessions.json`                    | `BidsSessionsSidecarFile`     |
| `samples.tsv`                        | `BidsSamplesFile`             |
| `samples.json`                       | `BidsSamplesSidecarFile`      |
| `*_scans.tsv`                        | `BidsScansFile`               |
| `*_scans.json`                       | `BidsScansSidecarFile`        |
| `phenotype/*.tsv`                    | `BidsPhenotypeFile`           |
| `phenotype/*.json`                   | `BidsPhenotypeSidecarFile`    |
| `*_dwi.<ext>` (an image)             | `BidsDwiFile`                 |
| `*_bold.<ext>` (an image)            | `BidsBoldFile`                |
| `*_asl.<ext>` (an image)             | `BidsAslFile`                 |

Any other name is of the family root itself (`BidsPath`). `BidsFile`,
`BidsDirectory`, `BidsJSONFile` and `BidsTableSidecarFile` are bases of
the classes above, never picked by themselves.

The `AsyncBidsPath` and `PureBidsPath` families have the same classes,
named `AsyncBids...` and `PureBids...`. A pure path has no I/O, so its
classes add nothing but their type.

The family roots are in `brainfilter.bidspath`; importing `brainfilter`
imports this module, which registers its classes with their root.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from brainfilter._tree import (
    AsyncJSONContentMixin,
    AsyncTSVContentMixin,
    JSONContentMixin,
    TSVContentMixin,
)
from brainfilter.bidspath import AsyncBidsPath, BidsPath, PureBidsPath, _seal

if TYPE_CHECKING:
    from collections.abc import Awaitable

    from typing_extensions import Self

__all__ = [
    "AsyncBidsAslFile",
    "AsyncBidsBoldFile",
    "AsyncBidsCodeDirectory",
    "AsyncBidsDatasetDescriptionFile",
    "AsyncBidsDirectory",
    "AsyncBidsDwiFile",
    "AsyncBidsFile",
    "AsyncBidsJSONFile",
    "AsyncBidsParticipantsFile",
    "AsyncBidsParticipantsSidecarFile",
    "AsyncBidsPhenotypeFile",
    "AsyncBidsPhenotypeSidecarFile",
    "AsyncBidsSamplesFile",
    "AsyncBidsSamplesSidecarFile",
    "AsyncBidsScansFile",
    "AsyncBidsScansSidecarFile",
    "AsyncBidsSessionsFile",
    "AsyncBidsSessionsSidecarFile",
    "AsyncBidsSidecarFile",
    "AsyncBidsTSVFile",
    "AsyncBidsTableSidecarFile",
    "BidsAslFile",
    "BidsBoldFile",
    "BidsCodeDirectory",
    "BidsDatasetDescriptionFile",
    "BidsDirectory",
    "BidsDwiFile",
    "BidsFile",
    "BidsJSONFile",
    "BidsParticipantsFile",
    "BidsParticipantsSidecarFile",
    "BidsPhenotypeFile",
    "BidsPhenotypeSidecarFile",
    "BidsSamplesFile",
    "BidsSamplesSidecarFile",
    "BidsScansFile",
    "BidsScansSidecarFile",
    "BidsSessionsFile",
    "BidsSessionsSidecarFile",
    "BidsSidecarFile",
    "BidsTSVFile",
    "BidsTableSidecarFile",
    "PureBidsAslFile",
    "PureBidsBoldFile",
    "PureBidsCodeDirectory",
    "PureBidsDatasetDescriptionFile",
    "PureBidsDirectory",
    "PureBidsDwiFile",
    "PureBidsFile",
    "PureBidsJSONFile",
    "PureBidsParticipantsFile",
    "PureBidsParticipantsSidecarFile",
    "PureBidsPhenotypeFile",
    "PureBidsPhenotypeSidecarFile",
    "PureBidsSamplesFile",
    "PureBidsSamplesSidecarFile",
    "PureBidsScansFile",
    "PureBidsScansSidecarFile",
    "PureBidsSessionsFile",
    "PureBidsSessionsSidecarFile",
    "PureBidsSidecarFile",
    "PureBidsTSVFile",
    "PureBidsTableSidecarFile",
]


# -- concrete paths ------------------------------------------------------------
class BidsFile(BidsPath):
    """A BIDS file."""

    __slots__ = ()


class BidsDirectory(BidsPath):
    """A BIDS directory."""

    __slots__ = ()


class BidsCodeDirectory(BidsDirectory):
    """A BIDS `code/` directory."""

    __slots__ = ()
    _role = "code"


class BidsJSONFile(JSONContentMixin, BidsFile):
    """A BIDS JSON file."""

    __slots__ = ()


class BidsDatasetDescriptionFile(BidsJSONFile):
    """A BIDS `dataset_description.json` file."""

    __slots__ = ()
    _role = "dataset_description"


class BidsSidecarFile(BidsJSONFile):
    """A BIDS JSON sidecar."""

    __slots__ = ()
    _role = "sidecar"


class BidsTableSidecarFile(BidsSidecarFile):
    """A BIDS JSON sidecar describing a TSV table's columns."""

    __slots__ = ()


class BidsTSVFile(TSVContentMixin, BidsFile):
    """A BIDS TSV table."""

    __slots__ = ()
    _role = "table"


class BidsParticipantsFile(BidsTSVFile):
    """A BIDS `participants.tsv` file."""

    __slots__ = ()
    _role = "participants"


class BidsParticipantsSidecarFile(BidsTableSidecarFile):
    """A BIDS `participants.json` file."""

    __slots__ = ()
    _role = "participants_sidecar"


class BidsSessionsFile(BidsTSVFile):
    """A BIDS `[sub-<label>_]sessions.tsv` file."""

    __slots__ = ()
    _role = "sessions"


class BidsSessionsSidecarFile(BidsTableSidecarFile):
    """A BIDS `[sub-<label>_]sessions.json` file."""

    __slots__ = ()
    _role = "sessions_sidecar"


class BidsSamplesFile(BidsTSVFile):
    """A BIDS `samples.tsv` file."""

    __slots__ = ()
    _role = "samples"


class BidsSamplesSidecarFile(BidsTableSidecarFile):
    """A BIDS `samples.json` file."""

    __slots__ = ()
    _role = "samples_sidecar"


class BidsScansFile(BidsTSVFile):
    """A BIDS `[sub-<label>[_ses-<label>]_]scans.tsv` file."""

    __slots__ = ()
    _role = "scans"


class BidsScansSidecarFile(BidsTableSidecarFile):
    """A BIDS `[sub-<label>[_ses-<label>]_]scans.json` file."""

    __slots__ = ()
    _role = "scans_sidecar"


class BidsPhenotypeFile(BidsTSVFile):
    """A BIDS `phenotype/<measurement>.tsv` file."""

    __slots__ = ()
    _role = "phenotype"


class BidsPhenotypeSidecarFile(BidsTableSidecarFile):
    """A BIDS `phenotype/<measurement>.json` file."""

    __slots__ = ()
    _role = "phenotype_sidecar"


class BidsDwiFile(BidsFile):
    """A BIDS diffusion image (`*_dwi.nii.gz`).

    Its gradient tables and its single-band reference are a property away:
    `dwi.bval`, `dwi.bvec` and `dwi.sbref` (see `companion`).
    """

    __slots__ = ()
    _role = "dwi"

    @property
    def bval(self) -> Self | None:
        """The `.bval` file that applies to this image, or `None`.

        The same file as `companion("bval")`: the nearest one, so a
        `.bval` shared from higher up is found too.
        """
        return self.companion("bval")

    @property
    def bvec(self) -> Self | None:
        """The `.bvec` file that applies to this image, or `None`.

        The same file as `companion("bvec")`.
        """
        return self.companion("bvec")

    @property
    def sbref(self) -> Self | None:
        """The single-band reference image of this image, or `None`.

        The same file as `companion("sbref")`: the `_sbref` image in this
        directory with the same entities.
        """
        return self.companion("sbref")


class BidsBoldFile(BidsFile):
    """A BIDS functional image (`*_bold.nii.gz`).

    Its events and its single-band reference are a property away:
    `bold.events` and `bold.sbref` (see `companion`).
    """

    __slots__ = ()
    _role = "bold"

    @property
    def events(self) -> Self | None:
        """The `events.tsv` file that applies to this run, or `None`.

        The same file as `companion("events")`: the nearest one, so the
        events of a task shared from higher up are found too.
        """
        return self.companion("events")

    @property
    def sbref(self) -> Self | None:
        """The single-band reference image of this run, or `None`.

        The same file as `companion("sbref")`: the `_sbref` image in this
        directory with the same entities.
        """
        return self.companion("sbref")


class BidsAslFile(BidsFile):
    """A BIDS arterial spin labelling series (`*_asl.nii.gz`).

    Its volume types and its M0 scan are a property away:
    `asl.aslcontext` and `asl.m0scan` (see `companion`).
    """

    __slots__ = ()
    _role = "asl"

    @property
    def aslcontext(self) -> Self | None:
        """The `aslcontext.tsv` file that applies to this series, or `None`.

        The same file as `companion("aslcontext")`.
        """
        return self.companion("aslcontext")

    @property
    def m0scan(self) -> Self | None:
        """The M0 scan of this series, or `None`.

        The same file as `companion("m0scan")`: the `_m0scan` image in this
        directory with the same entities.
        """
        return self.companion("m0scan")


_seal(BidsPath)


# -- pure paths ----------------------------------------------------------------
class PureBidsFile(PureBidsPath):
    """A BIDS file name."""

    __slots__ = ()


class PureBidsDirectory(PureBidsPath):
    """A BIDS directory name."""

    __slots__ = ()


class PureBidsCodeDirectory(PureBidsDirectory):
    """A BIDS `code/` directory name."""

    __slots__ = ()
    _role = "code"


class PureBidsJSONFile(PureBidsFile):
    """A BIDS JSON file name."""

    __slots__ = ()


class PureBidsDatasetDescriptionFile(PureBidsJSONFile):
    """A BIDS `dataset_description.json` name."""

    __slots__ = ()
    _role = "dataset_description"


class PureBidsSidecarFile(PureBidsJSONFile):
    """A BIDS JSON sidecar name."""

    __slots__ = ()
    _role = "sidecar"


class PureBidsTableSidecarFile(PureBidsSidecarFile):
    """A BIDS JSON sidecar name for a TSV table."""

    __slots__ = ()


class PureBidsTSVFile(PureBidsFile):
    """A BIDS TSV table name."""

    __slots__ = ()
    _role = "table"


class PureBidsParticipantsFile(PureBidsTSVFile):
    """A BIDS `participants.tsv` name."""

    __slots__ = ()
    _role = "participants"


class PureBidsParticipantsSidecarFile(PureBidsTableSidecarFile):
    """A BIDS `participants.json` name."""

    __slots__ = ()
    _role = "participants_sidecar"


class PureBidsSessionsFile(PureBidsTSVFile):
    """A BIDS `[sub-<label>_]sessions.tsv` name."""

    __slots__ = ()
    _role = "sessions"


class PureBidsSessionsSidecarFile(PureBidsTableSidecarFile):
    """A BIDS `[sub-<label>_]sessions.json` name."""

    __slots__ = ()
    _role = "sessions_sidecar"


class PureBidsSamplesFile(PureBidsTSVFile):
    """A BIDS `samples.tsv` name."""

    __slots__ = ()
    _role = "samples"


class PureBidsSamplesSidecarFile(PureBidsTableSidecarFile):
    """A BIDS `samples.json` name."""

    __slots__ = ()
    _role = "samples_sidecar"


class PureBidsScansFile(PureBidsTSVFile):
    """A BIDS `[sub-<label>[_ses-<label>]_]scans.tsv` name."""

    __slots__ = ()
    _role = "scans"


class PureBidsScansSidecarFile(PureBidsTableSidecarFile):
    """A BIDS `[sub-<label>[_ses-<label>]_]scans.json` name."""

    __slots__ = ()
    _role = "scans_sidecar"


class PureBidsPhenotypeFile(PureBidsTSVFile):
    """A BIDS `phenotype/<measurement>.tsv` name."""

    __slots__ = ()
    _role = "phenotype"


class PureBidsPhenotypeSidecarFile(PureBidsTableSidecarFile):
    """A BIDS `phenotype/<measurement>.json` name."""

    __slots__ = ()
    _role = "phenotype_sidecar"


class PureBidsDwiFile(PureBidsFile):
    """A BIDS diffusion image name (`*_dwi.nii.gz`)."""

    __slots__ = ()
    _role = "dwi"


class PureBidsBoldFile(PureBidsFile):
    """A BIDS functional image name (`*_bold.nii.gz`)."""

    __slots__ = ()
    _role = "bold"


class PureBidsAslFile(PureBidsFile):
    """A BIDS arterial spin labelling series name (`*_asl.nii.gz`)."""

    __slots__ = ()
    _role = "asl"


_seal(PureBidsPath)


# -- async paths ---------------------------------------------------------------
class AsyncBidsFile(AsyncBidsPath):
    """A BIDS file, with coroutine I/O."""

    __slots__ = ()


class AsyncBidsDirectory(AsyncBidsPath):
    """A BIDS directory, with coroutine I/O."""

    __slots__ = ()


class AsyncBidsCodeDirectory(AsyncBidsDirectory):
    """A BIDS `code/` directory, with coroutine I/O."""

    __slots__ = ()
    _role = "code"


class AsyncBidsJSONFile(AsyncJSONContentMixin, AsyncBidsFile):
    """A BIDS JSON file, with coroutine I/O."""

    __slots__ = ()


class AsyncBidsDatasetDescriptionFile(AsyncBidsJSONFile):
    """A BIDS `dataset_description.json` file, with coroutine I/O."""

    __slots__ = ()
    _role = "dataset_description"


class AsyncBidsSidecarFile(AsyncBidsJSONFile):
    """A BIDS JSON sidecar, with coroutine I/O."""

    __slots__ = ()
    _role = "sidecar"


class AsyncBidsTableSidecarFile(AsyncBidsSidecarFile):
    """A BIDS JSON sidecar describing a TSV table, with coroutine I/O."""

    __slots__ = ()


class AsyncBidsTSVFile(AsyncTSVContentMixin, AsyncBidsFile):
    """A BIDS TSV table, with coroutine I/O."""

    __slots__ = ()
    _role = "table"


class AsyncBidsParticipantsFile(AsyncBidsTSVFile):
    """A BIDS `participants.tsv` file, with coroutine I/O."""

    __slots__ = ()
    _role = "participants"


class AsyncBidsParticipantsSidecarFile(AsyncBidsTableSidecarFile):
    """A BIDS `participants.json` file, with coroutine I/O."""

    __slots__ = ()
    _role = "participants_sidecar"


class AsyncBidsSessionsFile(AsyncBidsTSVFile):
    """A BIDS `[sub-<label>_]sessions.tsv` file, with coroutine I/O."""

    __slots__ = ()
    _role = "sessions"


class AsyncBidsSessionsSidecarFile(AsyncBidsTableSidecarFile):
    """A BIDS `[sub-<label>_]sessions.json` file, with coroutine I/O."""

    __slots__ = ()
    _role = "sessions_sidecar"


class AsyncBidsSamplesFile(AsyncBidsTSVFile):
    """A BIDS `samples.tsv` file, with coroutine I/O."""

    __slots__ = ()
    _role = "samples"


class AsyncBidsSamplesSidecarFile(AsyncBidsTableSidecarFile):
    """A BIDS `samples.json` file, with coroutine I/O."""

    __slots__ = ()
    _role = "samples_sidecar"


class AsyncBidsScansFile(AsyncBidsTSVFile):
    """A BIDS `[sub-<label>[_ses-<label>]_]scans.tsv` file, with coroutine I/O."""

    __slots__ = ()
    _role = "scans"


class AsyncBidsScansSidecarFile(AsyncBidsTableSidecarFile):
    """A BIDS `[sub-<label>[_ses-<label>]_]scans.json` file, with coroutine I/O."""

    __slots__ = ()
    _role = "scans_sidecar"


class AsyncBidsPhenotypeFile(AsyncBidsTSVFile):
    """A BIDS `phenotype/<measurement>.tsv` file, with coroutine I/O."""

    __slots__ = ()
    _role = "phenotype"


class AsyncBidsPhenotypeSidecarFile(AsyncBidsTableSidecarFile):
    """A BIDS `phenotype/<measurement>.json` file, with coroutine I/O."""

    __slots__ = ()
    _role = "phenotype_sidecar"


class AsyncBidsDwiFile(AsyncBidsFile):
    """A BIDS diffusion image (`*_dwi.nii.gz`), with coroutine I/O.

    `await dwi.bval`, `await dwi.bvec` and `await dwi.sbref`, as on
    `BidsDwiFile`.
    """

    __slots__ = ()
    _role = "dwi"

    @property
    def bval(self) -> Awaitable[Self | None]:
        """The `.bval` file that applies to this image, or `None`.

        Awaitable: `await dwi.bval`, as `await dwi.companion("bval")`.
        """
        return self.companion("bval")

    @property
    def bvec(self) -> Awaitable[Self | None]:
        """The `.bvec` file that applies to this image, or `None`.

        Awaitable: `await dwi.bvec`, as `await dwi.companion("bvec")`.
        """
        return self.companion("bvec")

    @property
    def sbref(self) -> Awaitable[Self | None]:
        """The single-band reference image of this image, or `None`.

        Awaitable: `await dwi.sbref`, as `await dwi.companion("sbref")`.
        """
        return self.companion("sbref")


class AsyncBidsBoldFile(AsyncBidsFile):
    """A BIDS functional image (`*_bold.nii.gz`), with coroutine I/O.

    `await bold.events` and `await bold.sbref`, as on `BidsBoldFile`.
    """

    __slots__ = ()
    _role = "bold"

    @property
    def events(self) -> Awaitable[Self | None]:
        """The `events.tsv` file that applies to this run, or `None`.

        Awaitable: `await bold.events`, as `await bold.companion("events")`.
        """
        return self.companion("events")

    @property
    def sbref(self) -> Awaitable[Self | None]:
        """The single-band reference image of this run, or `None`.

        Awaitable: `await bold.sbref`, as `await bold.companion("sbref")`.
        """
        return self.companion("sbref")


class AsyncBidsAslFile(AsyncBidsFile):
    """A BIDS arterial spin labelling series (`*_asl.nii.gz`), with coroutine I/O.

    `await asl.aslcontext` and `await asl.m0scan`, as on `BidsAslFile`.
    """

    __slots__ = ()
    _role = "asl"

    @property
    def aslcontext(self) -> Awaitable[Self | None]:
        """The `aslcontext.tsv` file that applies to this series, or `None`.

        Awaitable: `await asl.aslcontext`, as
        `await asl.companion("aslcontext")`.
        """
        return self.companion("aslcontext")

    @property
    def m0scan(self) -> Awaitable[Self | None]:
        """The M0 scan of this series, or `None`.

        Awaitable: `await asl.m0scan`, as `await asl.companion("m0scan")`.
        """
        return self.companion("m0scan")


_seal(AsyncBidsPath)
