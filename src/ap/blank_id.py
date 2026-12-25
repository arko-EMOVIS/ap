"""What a person said while an invoice had no Vendor ID, once the tracker has one.

Marks, ticks and assignments are kept by invoice number and Vendor ID, and the daily run uses the
same keys, so they stay as they are in the files. The ID is typed when the vendor is set up in SAP.
What was said before that still counts, but only when one row in the tracker has that invoice
number: with two, nobody can tell which of them it was about.
"""

from __future__ import annotations

from collections.abc import Iterable


def ids_now(rows: Iterable[tuple[str, str]]) -> dict[str, str]:
    """(invoice number, Vendor ID) of every row: number -> ID, for a number that one row has."""
    seen: dict[str, list[str]] = {}
    for number, vendor_id in rows:
        seen.setdefault(number.strip(), []).append(vendor_id.strip())
    return {n: ids[0] for n, ids in seen.items() if n and len(ids) == 1 and ids[0]}


def key_now(key: str, ids: dict[str, str]) -> str:
    """The key under the ID the invoice has now; the same key when it is not about a blank one."""
    parts = key.split("|", 2)
    if len(parts) < 2 or parts[1]:
        return key
    if len(parts) == 3 and "|" not in parts[2]:
        return key  # "number||2": the second of two rows
    vendor_id = ids.get(parts[0].strip())
    return "|".join([parts[0], vendor_id, *parts[2:]]) if vendor_id else key


def carried[T](kept: dict[str, T], ids: dict[str, str]) -> dict[str, T]:
    """What is kept, by the keys of today. What was said under the ID itself wins."""
    out = {key: value for key, value in kept.items() if key_now(key, ids) == key}
    for key, value in kept.items():
        out.setdefault(key_now(key, ids), value)
    return out
