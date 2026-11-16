"""Stamping (plan §4.1 #10-12). The shared contract first; the rest is below it."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict


class StampInfo(BaseModel):
    """What stamp a PDF carries now, read from the PDF itself."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    readable: bool  # False: the PDF could not be opened; the other fields say nothing
    sap_doc: str | None = None  # the "SAP 5500..." invoice document number on the stamp
    sap_payment: str | None = None  # the payment number on the stamp's second line
