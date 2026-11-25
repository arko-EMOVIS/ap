"""Write a small, real Outlook ``.msg`` file from Python (for the made-up demo and for tests).

An Outlook item is an OLE compound file (a tiny file system in one file) holding a properties
stream and one stream per text or binary property. This writes the least that ``extract_msg``
(the reader AP uses, ``ap.io.mail``) understands: subject, plain body, an optional HTML body,
the sender, recipients, a date, and attachments. It is not a general writer: every stream sits
in ordinary 512-byte sectors (no mini stream), the directory is a plain chain, and everything is
Unicode. Invented content only; nothing here touches the real mail.
"""

from __future__ import annotations

import hashlib
import struct
from dataclasses import dataclass, field
from datetime import datetime
from email.utils import format_datetime

ENDOFCHAIN = 0xFFFFFFFE
FREESECT = 0xFFFFFFFF
FATSECT = 0xFFFFFFFD
NOSTREAM = 0xFFFFFFFF
SECTOR = 512
MINI = 64
MINI_CUTOFF = 4096
PT_LONG, PT_UNICODE, PT_BINARY, PT_SYSTIME = 0x0003, 0x001F, 0x0102, 0x0040


@dataclass
class _Node:
    name: str
    kind: int  # 1 storage, 2 stream
    data: bytes = b""
    children: list[_Node] = field(default_factory=list)
    start: int = ENDOFCHAIN
    sid: int = 0


def _entry(node: _Node | None, left: int, right: int, child: int, *, root: bool = False,
           root_start: int = ENDOFCHAIN, root_size: int = 0) -> bytes:
    name = "Root Entry" if root else (node.name if node else "")
    raw = (name + "\0").encode("utf-16-le") if name else b""
    kind = 5 if root else (node.kind if node else 0)
    if root:
        start, size = root_start, root_size
    else:
        start = ENDOFCHAIN if node is None else node.start
        size = 0 if (node is None or node.kind == 1) else len(node.data)
    return (raw.ljust(64, b"\0") + struct.pack("<H", len(raw)) + bytes([kind, 1])
            + struct.pack("<III", left, right, child) + b"\0" * 16 + struct.pack("<I", 0)
            + b"\0" * 16 + struct.pack("<I", start if kind != 0 else 0) + struct.pack("<Q", size))


def _streams(root: _Node) -> list[_Node]:
    out: list[_Node] = []

    def walk(n: _Node) -> None:
        for c in n.children:
            out.append(c)
            walk(c)

    walk(root)
    return out


def _chain(table: list[int], first: int, count: int) -> None:
    for i in range(count):
        table[first + i] = first + i + 1 if i < count - 1 else ENDOFCHAIN


def write_cfb(root: _Node) -> bytes:
    """The bytes of a compound file whose tree is ``root``. A stream under 4096 bytes goes in the
    mini stream (64-byte sectors), as the format requires; larger ones in 512-byte sectors."""
    nodes = _streams(root)
    for i, n in enumerate(nodes, 1):
        n.sid = i
    dir_count = 1 + len(nodes)
    dir_sectors = -(-dir_count // 4)
    small = [n for n in nodes if n.kind == 2 and 0 < len(n.data) < MINI_CUTOFF]
    big = [n for n in nodes if n.kind == 2 and len(n.data) >= MINI_CUTOFF]
    mini_fat: list[int] = []
    mini_blob = b""
    for n in small:
        count = -(-len(n.data) // MINI)
        n.start = len(mini_fat)
        mini_fat += [n.start + i + 1 for i in range(count - 1)] + [ENDOFCHAIN]
        mini_blob += n.data.ljust(count * MINI, b"\0")
    mini_fat_sectors = -(-len(mini_fat) // 128)
    mini_sectors = -(-len(mini_blob) // SECTOR)
    n_big = sum(-(-len(n.data) // SECTOR) for n in big)
    body = dir_sectors + mini_fat_sectors + mini_sectors + n_big
    fat_sectors = 1
    while fat_sectors * 128 < fat_sectors + body:
        fat_sectors += 1
    if fat_sectors > 109:
        raise ValueError("this file is too big for the small writer")
    fat = [FREESECT] * (fat_sectors * 128)
    for i in range(fat_sectors):
        fat[i] = FATSECT
    nxt = fat_sectors
    first_dir = nxt
    _chain(fat, nxt, dir_sectors)
    nxt += dir_sectors
    first_mini_fat = nxt if mini_fat_sectors else ENDOFCHAIN
    if mini_fat_sectors:
        _chain(fat, nxt, mini_fat_sectors)
        nxt += mini_fat_sectors
    mini_start = nxt if mini_sectors else ENDOFCHAIN
    if mini_sectors:
        _chain(fat, nxt, mini_sectors)
        nxt += mini_sectors
    blobs: list[bytes] = []
    for n in big:
        count = -(-len(n.data) // SECTOR)
        n.start = nxt
        _chain(fat, nxt, count)
        nxt += count
        blobs.append(n.data.ljust(count * SECTOR, b"\0"))

    # the directory: each storage's children are a chain linked through the right sibling
    entries = [b""] * dir_count

    def link(parent: _Node, is_root: bool) -> None:
        kids = parent.children
        child = kids[0].sid if kids else NOSTREAM
        if is_root:
            entries[0] = _entry(None, NOSTREAM, NOSTREAM, child, root=True,
                                root_start=mini_start, root_size=len(mini_blob))
        for i, k in enumerate(kids):
            right = kids[i + 1].sid if i + 1 < len(kids) else NOSTREAM
            kid_child = k.children[0].sid if k.children else NOSTREAM
            entries[k.sid] = _entry(k, NOSTREAM, right, kid_child)
            if k.kind == 1:
                link(k, False)

    link(root, True)
    dir_bytes = bytearray(b"".join(entries).ljust(dir_sectors * SECTOR, b"\0"))
    for i in range(dir_count, dir_sectors * 4):  # an unused entry: no links
        off = i * 128
        dir_bytes[off + 68:off + 80] = struct.pack("<III", NOSTREAM, NOSTREAM, NOSTREAM)

    difat = list(range(fat_sectors)) + [FREESECT] * (109 - fat_sectors)
    # after the six reserved bytes: directory sectors (0 for version 3), FAT sectors, first
    # directory sector, transaction number, mini stream cutoff, first mini FAT sector, mini FAT
    # sector count, first DIFAT sector (none), DIFAT sector count
    header = (bytes.fromhex("D0CF11E0A1B11AE1") + b"\0" * 16
              + struct.pack("<HHHHH", 0x003E, 3, 0xFFFE, 9, 6) + b"\0" * 6
              + struct.pack("<IIIIIIIII", 0, fat_sectors, first_dir, 0, MINI_CUTOFF,
                            first_mini_fat, mini_fat_sectors, ENDOFCHAIN, 0)
              + struct.pack("<109I", *difat))
    assert len(header) == SECTOR
    mf = (mini_fat + [FREESECT] * (mini_fat_sectors * 128 - len(mini_fat)))
    return (header + struct.pack(f"<{len(fat)}I", *fat) + bytes(dir_bytes)
            + struct.pack(f"<{len(mf)}I", *mf) + mini_blob.ljust(mini_sectors * SECTOR, b"\0")
            + b"".join(blobs))


# -- the Outlook item itself -------------------------------------------------------------------

def _unicode(prop: int, text: str) -> tuple[int, int, bytes]:
    return prop, PT_UNICODE, text.encode("utf-16-le")


def _props_stream(header_extra: bytes, props: list[tuple[int, int, bytes, int | None]]) -> bytes:
    out = b"\0" * 8 + header_extra
    for prop, ptype, data, value in props:
        tag = (prop << 16) | ptype
        if ptype == PT_SYSTIME:  # eight bytes in the entry itself
            out += struct.pack("<II", tag, 6) + data
        elif value is not None:
            out += struct.pack("<IIII", tag, 6, value, 0)
        else:
            size = len(data) + (2 if ptype == PT_UNICODE else 0)
            out += struct.pack("<IIII", tag, 6, size, 0)
    return out


def _stream(prop: int, ptype: int, data: bytes) -> _Node:
    return _Node(f"__substg1.0_{prop:04X}{ptype:04X}", 2, data)


def make_msg(*, subject: str, sender_name: str, sender_address: str, to: list[str],
             body: str, sent: datetime, html: str | None = None, cc: list[str] | None = None,
             attachments: list[tuple[str, bytes]] | None = None) -> bytes:
    """A ``.msg`` (bytes). ``to`` and ``cc`` are addresses; ``sent`` must have a time zone."""
    attachments = attachments or []
    cc = cc or []
    mid = hashlib.sha1(f"{subject}{sent}".encode()).hexdigest()[:12]
    headers = (f"From: {sender_name} <{sender_address}>\r\nTo: {', '.join(to)}\r\n"
               + (f"Cc: {', '.join(cc)}\r\n" if cc else "")
               + f"Subject: {subject}\r\nDate: {format_datetime(sent)}\r\n"
               f"Message-ID: <{mid}@demo.example>\r\n")
    text_props = [(0x001A, "IPM.Note"), (0x0037, subject), (0x1000, body), (0x007D, headers),
                  (0x0C1A, sender_name), (0x0C1F, sender_address), (0x0042, sender_name),
                  (0x0E04, "; ".join(to)), (0x0E03, "; ".join(cc))]
    root = _Node("Root Entry", 1)
    props: list[tuple[int, int, bytes, int | None]] = []
    for prop, text in text_props:
        node = _stream(prop, PT_UNICODE, text.encode("utf-16-le"))
        root.children.append(node)
        props.append((prop, PT_UNICODE, text.encode("utf-16-le"), None))
    stamp = struct.pack("<Q", int((sent.timestamp() + 11644473600) * 10_000_000))
    props.append((0x0039, PT_SYSTIME, stamp, None))
    if html is not None:
        raw = html.encode("utf-8")
        root.children.append(_stream(0x1013, PT_BINARY, raw))
        props.append((0x1013, PT_BINARY, raw, None))
    header_extra = struct.pack("<IIII", 0, len(attachments), 0, len(attachments)) + b"\0" * 8
    root.children.insert(0, _Node("__properties_version1.0", 2,
                                  _props_stream(header_extra, props)))
    nameid = _Node("__nameid_version1.0", 1, children=[
        _Node("__substg1.0_00020102", 2, b""), _Node("__substg1.0_00030102", 2, b""),
        _Node("__substg1.0_00040102", 2, b"")])
    root.children.append(nameid)
    for i, (name, data) in enumerate(attachments):
        att = _Node(f"__attach_version1.0_#{i:08X}", 1)
        a_props: list[tuple[int, int, bytes, int | None]] = [
            (0x0E21, PT_LONG, b"", i), (0x3705, PT_LONG, b"", 1), (0x0FFE, PT_LONG, b"", 7),
            (0x3701, PT_BINARY, data, None), (0x3707, PT_UNICODE, name.encode("utf-16-le"), None),
            (0x3704, PT_UNICODE, name.encode("utf-16-le"), None),
            (0x3703, PT_UNICODE, ("." + name.rsplit(".", 1)[-1]).encode("utf-16-le"), None)]
        att.children.append(_Node("__properties_version1.0", 2, _props_stream(b"", a_props)))
        att.children.append(_stream(0x3701, PT_BINARY, data))
        att.children.append(_stream(0x3707, PT_UNICODE, name.encode("utf-16-le")))
        att.children.append(_stream(0x3704, PT_UNICODE, name.encode("utf-16-le")))
        att.children.append(_stream(0x3703, PT_UNICODE, ("." + name.rsplit(".", 1)[-1]).encode(
            "utf-16-le")))
        root.children.append(att)
    return write_cfb(root)
