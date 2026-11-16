"""What every step hands to the For You sheet of the review workbook (plan §6.4).

A shared contract: checks, matching, stamping, moves, the sweep and the vendor
folder directory each return ``ForYouItem``s; ``review_sheet`` only lists them.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict

Source = Literal[
    "checks", "match", "posted", "exports", "filing", "stamp", "moves", "sweep", "folders"
]


class ForYouItem(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    source: Source  # the step that raised it
    kind: str  # a short fixed code, e.g. "file_out_of_place"; never free text
    company: str | None  # four-digit code
    subject: str  # what it is about: "Vendor Inv. 123", or a file name
    text: str  # plain words for an AP clerk: what was found and what to do
    tracker_row: int | None = None  # Excel row in the tracker, when it is about one
    path: str | None = None  # relative to the sandbox root, "/" separators
