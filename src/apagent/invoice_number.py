"""The normalised invoice number (shared by duplicate and "already posted" checks).

Vendors, SAP and the tracker write one number in different ways
(INV-2025-142844-555726, 142844-555726, FAC/2024/00138). Two numbers are
the same when they are equal after ``normalise``; one being the tail of the
other is only ever a probable match, a flag for a person (STATUS.md, M3
contracts). Pure functions; no I/O.
"""

from __future__ import annotations

from typing import Literal

Match = Literal["same", "probable", "different"]

# A tail shorter than this is too common to mean anything.
MIN_TAIL = 6


def normalise(text: str | None) -> str:
    """Upper case, letters and digits only, leading zeros dropped.

    Zeros are dropped at the start of the whole string only (after the
    punctuation is gone): "0012-34" is "1234", "INV-0012" stays "INV0012".
    A number made only of zeros is kept as "0". No letter or digit gives "".
    """
    kept = "".join(ch for ch in (text or "").upper() if ch.isalnum())
    stripped = kept.lstrip("0")
    return stripped or ("0" if kept else "")


def compare(a: str | None, b: str | None) -> Match:
    """"same", "probable" (one is the tail of the other, six characters or
    more) or "different". An empty number matches nothing."""
    x, y = normalise(a), normalise(b)
    if not x or not y:
        return "different"
    if x == y:
        return "same"
    short, long = sorted((x, y), key=len)
    if len(short) >= MIN_TAIL and long.endswith(short):
        return "probable"
    return "different"
