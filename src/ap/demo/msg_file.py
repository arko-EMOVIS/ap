"""Writes made-up Outlook emails (.msg) for the demo and the tests, from nothing: a compound file
with a folder tree, and the few properties of an email in it."""

from __future__ import annotations

import struct
from dataclasses import dataclass, field
from datetime import UTC, datetime

FREE, END, FAT = 0xFFFFFFFF, 0xFFFFFFFE, 0xFFFFFFFD
SECTOR, MINI, CUTOFF = 512, 64, 4096


def _pad(data: bytes, size: int) -> bytes:
    return data + bytes(-len(data) % size)


def compound(tree: dict) -> bytes:
    """``tree``: name -> bytes for a stream, a dict for a folder."""
    entries: list[list] = [["Root Entry", 5, FREE, FREE, None]]  # name, type, right, child, data

    def add(folder: dict, parent: int) -> None:
        before = None
        for name, value in folder.items():
            at = len(entries)
            entries.append([name, 1 if isinstance(value, dict) else 2, FREE, FREE, value])
            if before is None:
                entries[parent][3] = at
            else:
                entries[before][2] = at
            before = at
            if isinstance(value, dict):
                add(value, at)

    add(tree, 0)
    sectors: list[bytes] = []
    fat: list[int] = []

    def put(data: bytes) -> int:
        if not data:
            return END
        first = len(sectors)
        data = _pad(data, SECTOR)
        n = len(data) // SECTOR
        sectors.extend(data[i * SECTOR : (i + 1) * SECTOR] for i in range(n))
        fat.extend([*range(first + 1, first + n), END])
        return first

    mini, minifat, place = b"", [], {}
    for at, (_, kind, _, _, data) in enumerate(entries):
        if kind != 2:
            continue
        if len(data) >= CUTOFF:
            place[at] = put(data), len(data)
        elif data:
            n = len(_pad(data, MINI)) // MINI
            first = len(minifat)
            place[at] = first, len(data)
            minifat += [*range(first + 1, first + n), END]
            mini += _pad(data, MINI)
        else:
            place[at] = END, 0
    place[0] = put(mini), len(mini)
    first_minifat = put(struct.pack(f"<{len(minifat)}I", *minifat).ljust(
        -(-len(minifat) // 128) * SECTOR, b"\xff"))  # fmt: skip
    directory = b""
    for at, (name, kind, right, child, _) in enumerate(entries):
        raw = name.encode("utf-16-le") + b"\0\0"
        start, size = place.get(at, (0, 0))
        directory += raw.ljust(64, b"\0") + struct.pack(
            "<HBBIII16sIQQIQ", len(raw), kind, 1, FREE, right, child, bytes(16), 0, 0, 0, start,
            size,
        )  # fmt: skip
    while len(directory) % SECTOR:
        directory += bytes(66) + struct.pack("<BBIII", 0, 0, FREE, FREE, FREE) + bytes(48)
    first_directory = put(directory)
    n = 1
    while n * 128 < len(sectors) + n:
        n += 1
    if n > 109:
        raise ValueError("too large for this writer")
    fats = list(range(len(sectors), len(sectors) + n))
    fat += [FAT] * n
    fat += [FREE] * (n * 128 - len(fat))
    table = struct.pack(f"<{len(fat)}I", *fat)
    header = struct.pack(
        "<8s16sHHHHH6sIIIIIIIII", bytes.fromhex("D0CF11E0A1B11AE1"), bytes(16), 0x3E, 3, 0xFFFE, 9,
        6, bytes(6), 0, n, first_directory, 0, CUTOFF, first_minifat, -(-len(minifat) // 128), END,
        0,
    )  # fmt: skip
    header += struct.pack("<109I", *fats, *[FREE] * (109 - n))
    return header + b"".join(sectors) + table


@dataclass
class File:
    name: str
    data: bytes
    hidden: bool = False
    mime: str = ""


@dataclass
class Mail:
    subject: str = "Invoice"
    sender: str = "Accounts"
    address: str = "billing@example.com"
    date: datetime | None = datetime(2026, 12, 3, 15, 0, tzinfo=UTC)
    body: str = "Please find the invoice attached."
    attached: list[File | Mail] = field(default_factory=list)
    ansi: bool = False  # as Outlook saved it long ago
    exchange: str = ""  # an address only Exchange knows
    kind: str = "IPM.Note"

    def tree(self, head: int = 32) -> dict:
        ticks = int((self.date - datetime(1601, 1, 1, tzinfo=UTC)).total_seconds()) * 10**7 \
            if self.date else 0  # fmt: skip
        fixed = [(0x0E060040, struct.pack("<Q", ticks))] if self.date else []
        out = {}
        texts = {0x0037: self.subject, 0x0C1A: self.sender, 0x1000: self.body, 0x001A: self.kind,
                 0x0C1E: "EX" if self.exchange else "SMTP",
                 0x0C1F: self.exchange or self.address}  # fmt: skip
        if self.exchange:
            texts[0x5D01] = self.address
        for prop, text in texts.items():
            if self.ansi:
                out[f"__substg1.0_{prop:04X}001E"] = text.encode("cp1252")
            else:
                out[f"__substg1.0_{prop:04X}001F"] = text.encode("utf-16-le")
        for n, a in enumerate(self.attached):
            out[f"__attach_version1.0_#{n:08X}"] = _attachment(a)
        out["__properties_version1.0"] = _properties(head, fixed)
        return out

    def bytes(self) -> bytes:
        return compound(self.tree())


def _properties(head: int, fixed: list[tuple[int, bytes]]) -> bytes:
    return bytes(head) + b"".join(struct.pack("<II8s", t, 6, v.ljust(8, b"\0")) for t, v in fixed)


def _attachment(a: File | Mail) -> dict:
    if isinstance(a, Mail):
        return {
            "__substg1.0_3001001F": a.subject.encode("utf-16-le"),
            "__substg1.0_3701000D": a.tree(24),
            "__properties_version1.0": _properties(8, [(0x37050003, struct.pack("<I", 5))]),
        }
    fixed = [(0x37050003, struct.pack("<I", 1)), (0x7FFE000B, struct.pack("<I", a.hidden))]
    return {
        "__substg1.0_3707001F": a.name.encode("utf-16-le"),
        "__substg1.0_370E001F": a.mime.encode("utf-16-le"),
        "__substg1.0_37010102": a.data,
        "__properties_version1.0": _properties(8, fixed),
    }
