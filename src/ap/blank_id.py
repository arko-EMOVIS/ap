"""What was said about an invoice while it had no Vendor ID, once the tracker has one.

Marks and reminder choices are kept by invoice number and Vendor ID, and the daily run uses the
same keys. A stored entry is never moved: only when it is read, the one under the blank ID also
counts for the row with an ID, when no other row in the tracker has that number. Of the two the
newer one counts.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from datetime import datetime
from typing import Any

from ap.marks import _when


def name_key(name: str) -> str:
    return " ".join(name.split()).casefold()


def _said(entry: Any) -> tuple[datetime, str]:
    """When an entry was first said, and of which vendor. One that keeps neither is very old."""
    kept = entry if isinstance(entry, dict) else getattr(entry, "__dict__", {})
    return _when(kept.get("since") or kept.get("at")), str(kept.get("vendor") or "")


class Rows:
    """The tracker's rows now: (invoice number, Vendor ID, vendor) of each."""

    def __init__(self, rows: Iterable[tuple[str, str, str]] = ()) -> None:
        self.of: dict[str, list[tuple[str, str]]] = {}
        for number, vendor_id, vendor in rows:
            if number.strip():
                row = vendor_id.strip(), name_key(vendor)
                self.of.setdefault(number.strip(), []).append(row)

    def vendor(self, key: str) -> str:
        """The vendor of the row that a key with a blank ID is about; empty for any other."""
        number, _, rest = key.partition("|")
        blank = [name for vid, name in self.of.get(number.strip(), []) if not vid]
        place = int(rest[1:]) - 1 if rest[:1] == "|" and rest[1:].isdigit() else 0
        about = (not rest or rest.startswith("|")) and place < len(blank)
        return blank[place] if about else ""

    def read(
        self, kept: Mapping[str, Any], put_back: Mapping[str, datetime] | None = None
    ) -> dict[str, Any]:
        """What counts now, by today's keys. ``put_back``: what a person took back, and when."""
        out, before = {}, {}
        for key, value in kept.items():
            number, _, rest = key.partition("|")
            rows = self.of.get(number.strip(), [])
            if rest and not rest.startswith("|") or not rows:
                out[key] = value
                continue
            vendor = _said(value)[1]
            if len(rows) == 1 and rows[0][0]:
                if vendor in ("", rows[0][1]) and not rest[1:].isdigit():
                    before[f"{number}|{rows[0][0]}{rest}"] = value
            elif vendor == self.vendor(key) or not vendor and not any(vid for vid, _ in rows):
                out[key] = value  # with no vendor kept and an ID on one, nobody can tell whose
        for key, value in before.items():
            others = [_said(kept[key])[0]] if key in kept else []
            others += [put_back[key]] if put_back and key in put_back else []
            if all(_said(value)[0] > at for at in others):
                out[key] = value
        return out
