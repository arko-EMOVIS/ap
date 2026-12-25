"""SAP stamps on an invoice PDF, written as Acrobat's own Fill & Sign text boxes.

A port of the ``apply-sap-number`` skill's ``fillsign.py``, so a stamp from AP and one from the
skill are the same thing and either can go on where the other stopped. In a PDF such a box is a
marked block on page 1 that draws three nested forms (page, fields, text); the text one also holds
its size and a hash of its words, which Acrobat checks.

``write`` only ever adds to the end of the file: the invoice's own bytes stay as they are, which is
also how Undo gets the exact original back. Everything it made is read back and compared before
it is returned, and nothing here writes outside the given scratch folder.
"""

from __future__ import annotations

import functools
import hashlib
import os
import random
import re
import string
import sys
import tempfile
import threading
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pymupdf

from ap.errors import APError

SIZE = LEAD = 12.0  # points; lines are this far apart too
ASC, DESC = 1.040, 0.325  # Acrobat's Arial box, of the size
LEFT, TOP, PAD = 5.23639, 17.716, 3.0  # where Arko's own Acrobat stamps stand; clear space around
MAX_DOWN = 0.30  # of the page: a stamp never goes lower
CHARS = range(32, 127)
HIDDEN = "The stamp does not show there. Choose another position or color."
LATER = "The payment number would not show there later. Choose another position or color."
SHOWS = 60  # of 255: how much a stamp has to differ from what is under it
BLACK, WHITE = "0 0 0", "1 1 1"
NO_SPOT = "There is no clear space at the top of page 1."
SAP_LIKE = re.compile(r"(?<!\d)(?:55|15)\d{8}(?!\d)")
SAP_LINE = re.compile(r"^SAP ?(\d*)\s*$", re.M)


PDFS = threading.RLock()  # PyMuPDF is for one thread at a time


def _alone(fn):
    @functools.wraps(fn)
    def call(*args, **kwargs):
        with PDFS:
            return fn(*args, **kwargs)

    return call


class StampError(APError):
    """The PDF cannot be stamped, and why, in words."""

    def __init__(self, message: str) -> None:
        super().__init__("cannot_stamp", message)


@dataclass(frozen=True)
class Stamp:
    """What is on page 1 already. ``box``: a Fill & Sign box, the only kind that can be filled in.
    ``numbers``: one for each SAP line, empty for a blank one."""

    numbers: tuple[str, ...] = ()
    box: bool = False


@dataclass(frozen=True)
class Place:
    """Where the top left corner of a new stamp goes on page 1 as it is seen, in points, and
    whether it is white, for a dark page."""

    x: float
    y: float
    white: bool = False


@dataclass
class Look:
    stamp: Stamp
    text: str  # of every page; empty for a scan
    pages: int
    problem: str = ""  # why nothing can be added to it
    signed: bool = False  # digitally
    others: tuple[str, ...] = ()  # numbers like SAP's on page 1, outside the stamp


def font_file() -> Path:
    """Arial itself. Look-alikes have the same widths but thinner strokes, which shows."""
    if sys.platform == "win32":
        found = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts" / "arial.ttf"
    else:  # tests and the demo in a cloud session
        found = Path("/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf")
    if not found.is_file():
        raise StampError("Windows' Arial font was not found on this PC, so AP cannot stamp.")
    return found


def lines_of(numbers: tuple[str, ...]) -> list[str]:
    return [f"SAP {n}" for n in numbers]


def _open(data: bytes) -> pymupdf.Document:
    try:
        doc = pymupdf.open(stream=data, filetype="pdf")
    except Exception as exc:
        raise StampError("This PDF cannot be read. It may be damaged.") from exc
    if doc.needs_pass or doc.is_encrypted:
        raise StampError("This PDF is protected, so nothing can be added to it.")
    if not len(doc):
        raise StampError("This PDF has no pages.")
    return doc


@_alone
def look(data: bytes) -> Look:
    """Read a PDF: its stamp, its text, and whether something can be added to it."""
    try:
        doc = _open(data)
    except StampError as exc:
        return Look(Stamp(), "", 0, exc.message)
    with doc:
        out = Look(_stamp(doc), "".join(p.get_text() for p in doc), len(doc))
        # a signature's byte range is never compressed, so it can be seen in the file itself
        out.signed = b"/ByteRange" in data or doc.get_sigflags() == 3
        words = doc[0].get_text() + "".join(
            "\n" + a.info.get("content", "") for a in doc[0].annots() or []
        )
        out.others = tuple(
            n for n in dict.fromkeys(SAP_LIKE.findall(words)) if n not in out.stamp.numbers
        )
        if doc.is_repaired or not data.lstrip()[:5] == b"%PDF-":
            out.problem = "This PDF is damaged inside, so AP leaves it alone. Stamp it in Acrobat."
    return out


def _stamp(doc: pymupdf.Document) -> Stamp:
    page = doc[0]
    boxes = [b for b in _boxes(doc, page) if b.lines and b.lines[0].startswith("SAP")]
    if len(boxes) == 1 and all(re.fullmatch(r"SAP ?\d*\s*", x) for x in boxes[0].lines):
        return Stamp(tuple(x[3:].strip() for x in boxes[0].lines), box=True)
    for note in page.annots() or []:
        words = note.info.get("content", "")
        if words.strip().startswith("SAP"):
            return Stamp(tuple(re.findall(r"SAP ?(\d*)", words)))
    return Stamp(tuple(SAP_LINE.findall(page.get_text())))


# -- writing ----------------------------


@_alone
def write(
    data: bytes, numbers: tuple[str, ...], scratch: Path, place: Place | None = None
) -> bytes:
    """The same PDF with its stamp reading ``numbers`` (an empty one is a blank SAP line). A box
    that is there is filled in, in its own color; otherwise a new one goes where ``place`` says,
    or to the highest, then leftmost clear spot."""
    if not numbers or any(n and not re.fullmatch(r"\d{10}", n) for n in numbers):
        raise ValueError("a SAP number has 10 digits")
    lines = lines_of(numbers)
    before = look(data)
    if before.problem:
        raise StampError(before.problem)
    if before.stamp.numbers and not before.stamp.box:
        raise StampError("Its stamp is not a Fill & Sign box. Change it in Acrobat.")
    scratch.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(
        dir=scratch, prefix="stamp-", ignore_cleanup_errors=True
    ) as folder:
        # PyMuPDF can only add to a file on the disk, not to bytes
        path = Path(folder) / "invoice.pdf"
        path.write_bytes(data)
        try:
            with pymupdf.open(path) as doc:
                page = doc[0]
                font, widths = _font(doc)
                if before.stamp.box:
                    box = next(b for b in _boxes(doc, page) if b.lines[0].startswith("SAP"))
                    _fill(doc, box, lines, font, widths)
                    area = None
                else:
                    spot = _chosen(page, lines, place) if place else find_spot(page, lines)
                    if spot is None:
                        raise StampError(NO_SPOT)
                    color = WHITE if place and place.white else BLACK
                    _add(doc, page, spot, lines, font, widths, color)
                    area = _area(spot, lines)
                doc.saveIncr()
            new = path.read_bytes()
        except StampError:
            raise
        except Exception as exc:
            raise StampError("This PDF could not be stamped. Stamp it in Acrobat.") from exc
    _prove(data, new, numbers, area)
    return new


@dataclass(frozen=True)
class _Box:
    xref: int
    lines: list[str]
    parents: list[int]


def _refs(doc, xref: int) -> list[int]:
    kind, value = doc.xref_get_key(xref, "Resources")
    if kind == "xref":
        kind, value = doc.xref_get_key(int(value.split()[0]), "XObject")
    else:
        kind, value = doc.xref_get_key(xref, "Resources/XObject")
    if kind == "xref":
        kind, value = "dict", doc.xref_object(int(value.split()[0]))
    return [int(r) for r in re.findall(r"(\d+) 0 R", value)] if kind == "dict" else []


def _boxes(doc, page) -> list[_Box]:
    """The Fill & Sign text boxes on a page."""
    out: list[_Box] = []
    seen: set[int] = set()

    def walk(xref: int, chain: list[int]) -> None:
        if xref in seen:
            return
        seen.add(xref)
        kind = doc.xref_get_key(xref, "ADBE_FillSign/Subtype")[1]
        if kind == "/text":
            stream = (doc.xref_stream(xref) or b"").decode("latin-1")
            shown = re.findall(r"\(((?:\\.|[^\\)])*)\)\s*Tj", stream)
            out.append(_Box(xref, [re.sub(r"\\(.)", r"\1", s) for s in shown], chain))
        elif kind in ("/page", "/fields"):
            for ref in _refs(doc, xref):
                walk(ref, [*chain, xref])

    for ref in _refs(doc, page.xref):
        walk(ref, [])
    return out


_subset: dict[Path, tuple[bytes, dict[int, int]]] = {}


def _arial() -> tuple[bytes, dict[int, int]]:
    """Arial with only the plain characters (about 30 KB instead of 1 MB), and their widths."""
    path = font_file()
    if path not in _subset:
        import io

        from fontTools import subset
        from fontTools.ttLib import TTFont

        o = subset.Options()
        o.hinting = o.notdef_outline = o.legacy_cmap = o.symbol_cmap = True
        o.name_IDs, o.layout_features = [1, 2, 3, 4, 5, 6], []
        o.drop_tables += ["GSUB", "GPOS", "GDEF", "kern", "DSIG", "JSTF", "BASE", "meta", "hdmx",
                          "VDMX", "LTSH", "PCLT"]  # fmt: skip
        font = subset.load_font(str(path), o)
        only = subset.Subsetter(o)
        only.populate(text="".join(map(chr, CHARS)))
        only.subset(font)
        kept = io.BytesIO()
        subset.save_font(font, kept, o)
        small = TTFont(io.BytesIO(kept.getvalue()))
        em, cmap, wide = small["head"].unitsPerEm, small.getBestCmap(), small["hmtx"]
        widths = {c: round(wide[cmap[c]][0] * 1000 / em) if c in cmap else 0 for c in CHARS}
        _subset[path] = kept.getvalue(), widths
    return _subset[path]


def _font(doc) -> tuple[int, dict[int, int]]:
    """A font of this document's own, always new: numbers of one PDF mean nothing in another."""
    data, widths = _arial()
    file = _new(doc, "<<>>", data, compress=True)
    doc.xref_set_key(file, "Length1", str(len(data)))
    name = "".join(random.choice(string.ascii_uppercase) for _ in range(6)) + "+Arial"
    about = _new(
        doc,
        f"<</Type/FontDescriptor/FontName/{name}/FontFamily(Arial)/FontStretch/Normal"
        "/FontWeight 400/Flags 32/FontBBox[-665 -325 2000 1040]/ItalicAngle 0/Ascent 1040"
        f"/Descent -325/CapHeight 716/XHeight 519/StemV 88/FontFile2 {file} 0 R>>",
    )
    each = " ".join(str(widths[c]) for c in CHARS)
    font = _new(
        doc,
        f"<</Type/Font/Subtype/TrueType/BaseFont/{name}/Encoding/WinAnsiEncoding/FirstChar 32"
        f"/LastChar 126/Widths[{each}]/FontDescriptor {about} 0 R>>",
    )
    return font, widths


def _new(doc, text: str, stream: bytes | None = None, *, compress: bool = False) -> int:
    xref = doc.get_new_xref()
    doc.update_object(xref, text)
    if stream is not None:
        doc.update_stream(xref, stream, compress=compress)
    return xref


def java_hash(text: str) -> int:
    """Java's ``String.hashCode``: Acrobat keeps it beside the words."""
    h = 0
    for ch in text:
        h = (31 * h + ord(ch)) & 0xFFFFFFFF
    return h - (1 << 32) if h >= (1 << 31) else h


def _text_stream(lines: list[str], color: str) -> bytes:
    out = ["BT", "/P BMC ", f"{color} rg", "0 i ", "/RelativeColorimetric ri", f"/TT0 {SIZE:g} Tf",
           "0 Tc 0 Tw 0 Ts 100 Tz 0 Tr 1 0 0 1 0 0 Tm", f"({lines[0]})Tj", "EMC "]  # fmt: skip
    for line in lines[1:]:
        out += ["/P BMC ", f"0 -{LEAD:g} TD", f"({line})Tj", "EMC "]
    return ("\n".join([*out, "ET"]) + "\n").encode("latin-1")


def _color(stream: str) -> str:
    """The color a box's words have: what is filled in later looks the same."""
    seen = re.findall(r"(?<![\d.])([\d.]+ [\d.]+ [\d.]+)\s+rg\b", stream)
    gray = re.findall(r"(?<![\d.])([\d.]+)\s+g\b", stream)
    return seen[-1] if seen else " ".join(gray[-1:] * 3) or BLACK


def _extent(widths: dict[int, int], lines: list[str]) -> tuple[float, float, float]:
    wide = max(sum(widths.get(ord(c), 0) for c in x) for x in lines) * SIZE / 1000
    return wide, -(LEAD * (len(lines) - 1) + DESC * SIZE), ASC * SIZE


def _add(
    doc, page, spot: tuple[float, float], lines: list[str], font: int, widths, color: str
) -> None:
    group = _layer(doc)
    member = _new(doc, f"<</Type/OCMD/OCGs {group} 0 R>>")
    wide, low, high = _extent(widths, lines)
    # from the box (up is up, 0 is the first line) to the page as it is seen, to the PDF's own
    m = pymupdf.Matrix(1, 0, 0, -1, *spot) * ~_seen(page)
    r = pymupdf.Rect(0, low, wide, high) * m
    around = f"[{r.x0:.6g} {r.y0:.6g} {r.x1:.6g} {r.y1:.6g}]"
    form = "<</Type/XObject/Subtype/Form/FormType 1"
    text = _new(
        doc,
        f"{form}/BBox[0 {low:.4g} {wide:.6g} {high:.4g}]"
        f"/Matrix[{m.a:.6g} {m.b:.6g} {m.c:.6g} {m.d:.6g} {m.e:.6g} {m.f:.6g}]"
        f"/Resources<</Font<</TT0 {font} 0 R>>/ProcSet[/PDF/Text]>>"
        f"/ADBE_FillSign<</Type/FillSignData/Subtype/text/AutoWidth true/FieldColor[{color}]"
        f"/Size[{wide:.6g} {high - low:.4g}]/Text {java_hash(chr(10).join(lines))}>>>>",
        _text_stream(lines, color),
    )
    fields = _new(
        doc,
        f"{form}/BBox{around}/Matrix[1 0 0 1 0 0]/OC {member} 0 R"
        f"/Resources<</XObject<</Fm0 {text} 0 R>>>>"
        "/ADBE_FillSign<</Type/FillSignData/Subtype/fields>>>>",
        b"0 TL\nq\nq\n/Fm0 Do\nQ\nQ\n",
    )
    whole = _new(
        doc,
        f"{form}/BBox{around}/Matrix[1 0 0 1 0 0]/Resources<</XObject<</Fm0 {fields} 0 R>>>>"
        "/ADBE_FillSign<</Type/FillSignData/Subtype/page>>>>",
        b"q\n0 Tc 0 Tw 0 Ts 100 Tz 0 Tr /Fm0 Do\nQ\n",
    )
    name = _put_on_page(doc, page, whole)
    # the invoice's own drawing between q and Q, then the box
    pre = _new(doc, "<<>>", b"q\n")
    post = _new(doc, "<<>>", f"Q\n/ADBE_FillSign BMC \nq\n/{name} Do\nQ\nEMC \n".encode())
    drawn = " ".join(f"{x} 0 R" for x in [pre, *page.get_contents(), post])
    doc.xref_set_key(page.xref, "Contents", f"[{drawn}]")


def _fill(doc, box: _Box, lines: list[str], font: int, widths) -> None:
    """New words in a box that is there: same place, its size and hash as Acrobat would set them."""
    wide, low, high = _extent(widths, lines)
    doc.xref_set_key(box.xref, "Resources/Font/TT0", f"{font} 0 R")
    doc.xref_set_key(box.xref, "BBox", f"[0 {low:.4g} {wide:.6g} {high:.4g}]")
    doc.xref_set_key(box.xref, "ADBE_FillSign/Size", f"[{wide:.6g} {high - low:.4g}]")
    doc.xref_set_key(box.xref, "ADBE_FillSign/Text", str(java_hash("\n".join(lines))))
    color = _color((doc.xref_stream(box.xref) or b"").decode("latin-1"))
    doc.update_stream(box.xref, _text_stream(lines, color), compress=False)
    at = [float(v) for v in doc.xref_get_key(box.xref, "Matrix")[1].strip("[]").split()]
    r = pymupdf.Rect(0, low, wide, high) * pymupdf.Matrix(*at)
    for xref in box.parents:
        doc.xref_set_key(xref, "BBox", f"[{r.x0:.6g} {r.y0:.6g} {r.x1:.6g} {r.y1:.6g}]")


def _layer(doc) -> int:
    """The "Adobe Fill & Sign" layer, made when the PDF has none."""
    top = doc.pdf_catalog()
    if doc.xref_get_key(top, "ADBE_FillSignInfo")[0] == "null":
        doc.xref_set_key(top, "ADBE_FillSignInfo", "<</Version 100>>")
    for xref in range(1, doc.xref_length()):
        if (
            doc.xref_get_key(xref, "Type")[1] == "/OCG"
            and "Adobe Fill & Sign" in doc.xref_get_key(xref, "Name")[1]
        ):
            return xref
    group = _new(doc, "<</Type/OCG/Name(Adobe Fill & Sign)>>")
    kind, value = doc.xref_get_key(top, "OCProperties")
    if kind == "null":
        ref = f"[{group} 0 R]"
        doc.xref_set_key(top, "OCProperties", f"<</OCGs{ref}/D<</ON{ref}/Order[]/RBGroups[]>>>>")
        return group
    holder, start = (int(value.split()[0]), "") if kind == "xref" else (top, "OCProperties/")
    for key in ("OCGs", "D/ON"):
        kind, value = doc.xref_get_key(holder, start + key)
        if kind == "xref":  # a list of its own
            own = int(value.split()[0])
            doc.update_object(own, _longer(doc.xref_object(own), group))
        else:
            doc.xref_set_key(
                holder, start + key, _longer(value if kind == "array" else "[]", group)
            )
    return group


def _longer(array: str, xref: int) -> str:
    return array.strip().removesuffix("]").rstrip() + f" {xref} 0 R]"


def _put_on_page(doc, page, form: int) -> str:
    """Add ``form`` to what the page may draw, under a name that is not taken."""
    kind, value = doc.xref_get_key(page.xref, "Resources")
    holder, start = page.xref, "Resources/"
    if kind == "xref":
        holder, start = int(value.split()[0]), ""
    elif kind == "null":  # it uses its parent's: give the page its own copy
        at, inherited = page.xref, "<<>>"
        while True:
            up, parent = doc.xref_get_key(at, "Parent")
            if up != "xref":
                break
            at = int(parent.split()[0])
            kind, value = doc.xref_get_key(at, "Resources")
            if kind != "null":
                inherited = doc.xref_object(int(value.split()[0])) if kind == "xref" else value
                break
        doc.xref_set_key(page.xref, "Resources", inherited)
    kind, value = doc.xref_get_key(holder, start + "XObject")
    taken = value if kind == "dict" else ""
    start += "XObject/"
    if kind == "xref":
        holder, start = int(value.split()[0]), ""
        taken = doc.xref_object(holder)
    n = 0
    while re.search(rf"/FSFm{n}\b", taken):
        n += 1
    doc.xref_set_key(holder, f"{start}FSFm{n}", f"{form} 0 R")
    return f"FSFm{n}"


# -- where a new stamp goes ----------------------------


def _reach(lines: list[str]) -> tuple[float, float, float]:
    """Its width, and how far it goes above and below the first line."""
    wide = max(pymupdf.get_text_length(x, fontname="helv", fontsize=SIZE) for x in lines)
    return wide, ASC * SIZE, LEAD * (len(lines) - 1) + DESC * SIZE


def _area(spot: tuple[float, float], lines: list[str]) -> pymupdf.Rect:
    (x, y), (wide, up, down) = spot, _reach(lines)
    return pymupdf.Rect(x - 2, y - up - 2, x + wide + 2, y + down + 2)


def size_of(numbers: tuple[str, ...]) -> tuple[float, float]:
    """How wide and high a stamp is, in points."""
    wide, up, down = _reach(lines_of(numbers))
    return wide, up + down


def _chosen(page, lines: list[str], place: Place) -> tuple[float, float]:
    """The spot a person chose, moved inside the page when it is over the edge."""
    wide, up, down = _reach(lines)
    x = max(1.0, min(place.x, page.rect.width - wide - 1))
    y = max(1.0, min(place.y, page.rect.height - up - down - 1))
    return x, y + up


def _seen(page) -> pymupdf.Matrix:
    """From the PDF's own coordinates to the page as it is seen. MuPDF's own answer: PyMuPDF's two
    matrices together are wrong for a page that is turned and also cropped or offset."""
    m = pymupdf.mupdf.FzMatrix()
    pymupdf.mupdf.pdf_page_transform(page._pdf_page(), pymupdf.mupdf.FzRect(), m)
    return pymupdf.Matrix(m.a, m.b, m.c, m.d, m.e, m.f)


_tried: dict[tuple, str] = {}


def problem(
    data: bytes, numbers: tuple[str, ...], scratch: Path, place: Place | None = None
) -> str:
    """Why this stamp cannot be made, or nothing. Tried for real, so it is said before anything is
    done; with a blank line, the number that comes there later has to show too."""
    key = hashlib.sha256(data).hexdigest(), numbers, place
    if key not in _tried:
        try:
            new, why = write(data, numbers, scratch, place), ""
            if not all(numbers):
                try:
                    write(new, tuple(n or "0" * 10 for n in numbers), scratch)
                except StampError as exc:
                    why = LATER if exc.message == HIDDEN else exc.message
        except StampError as exc:
            why = exc.message
        if len(_tried) > 2000:
            _tried.clear()
        _tried[key] = why
    return _tried[key]


def find_spot(page, lines: list[str]) -> tuple[float, float] | None:
    """As HIGH as possible first, then as far LEFT as possible there (Arko's rule). A logo's whole
    area is taken, not only its dark pixels; a picture over 15% of the page is a scan."""
    s = 2.0
    pix = page.get_pixmap(matrix=pymupdf.Matrix(s, s), colorspace=pymupdf.csGRAY, alpha=False)
    seen = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.stride)
    ink = (seen[:, : pix.width] < 245).copy()
    whole = page.rect.width * page.rect.height
    for picture in page.get_images(full=True):
        try:
            rects = page.get_image_rects(picture[0])
        except Exception:  # a picture nothing draws
            continue
        for r in rects:
            r = r * ~page.transformation_matrix * _seen(page) & page.rect
            if not r.is_empty and r.width * r.height <= 0.15 * whole:
                ink[
                    int(r.y0 * s) : int(np.ceil(r.y1 * s)), int(r.x0 * s) : int(np.ceil(r.x1 * s))
                ] = True
    total = np.pad(ink.astype(np.int32).cumsum(0).cumsum(1), ((1, 0), (1, 0)))

    wide, up, down = _reach(lines)
    xs = np.arange(LEFT, page.rect.width - LEFT - wide)
    a = np.maximum(0, ((xs - PAD) * s).astype(int))
    c = np.minimum(ink.shape[1], np.ceil((xs + wide + PAD) * s).astype(int))
    for y in np.arange(TOP, TOP + page.rect.height * MAX_DOWN):
        b = max(0, int((y - up - PAD) * s))
        d = min(ink.shape[0], int(np.ceil((y + down + PAD) * s)))
        clear = np.flatnonzero(total[d, c] - total[b, c] - total[d, a] + total[b, a] == 0)
        if len(clear):
            return float(xs[clear[0]]), float(y)
    return None


# -- proving it ----------------------------


def _prove(old: bytes, new: bytes, numbers: tuple[str, ...], area: pymupdf.Rect | None) -> None:
    """The new file is the old one plus this stamp, and nothing else looks different."""
    bad = StampError("The stamped PDF did not pass AP's check, so nothing was changed.")
    if len(new) <= len(old) or new[: len(old)] != old:
        raise bad
    with _open(old) as a, _open(new) as b:
        if b.is_repaired or len(a) != len(b) or _stamp(b) != Stamp(numbers, box=True):
            raise bad
        if [p.get_text() for p in a][1:] != [p.get_text() for p in b][1:]:
            raise bad
        if _dangling(b) - _dangling(a):
            raise bad
        if area is None:  # the box that was there, and the longer one now
            area = pymupdf.Rect()
            for doc in (a, b):
                box = next(x for x in _boxes(doc, doc[0]) if x.lines[0].startswith("SAP"))
                area |= _drawn(doc, box)
        change, strong = _different(a[0], b[0])
        if change is not None and strong < SHOWS:
            raise StampError(HIDDEN)
        if change is None or not (area + (-2, -2, 2, 2)).contains(change):
            raise bad
        # the other pages: their objects did not change, which is quicker to see than to draw
        if any(_page(a, n) != _page(b, n) for n in range(1, len(a))):
            raise bad


def _page(doc, n: int) -> tuple[str, bytes]:
    return doc.xref_object(doc[n].xref), doc[n].read_contents()


def _drawn(doc, box: _Box) -> pymupdf.Rect:
    """Where a box is on the page as it is seen."""

    def numbers(key: str) -> list[float]:
        return [float(v) for v in doc.xref_get_key(box.xref, key)[1].strip("[]").split()]

    page = doc[0]
    m = pymupdf.Matrix(*numbers("Matrix"))
    seen = pymupdf.Rect(numbers("BBox")) * m * _seen(page)
    return seen.normalize()


def _different(a, b) -> tuple[pymupdf.Rect | None, int]:
    """Where two pages differ, and how much at most (0 to 255). None: they are not the same size."""
    one, two = a.get_pixmap(dpi=96, alpha=False), b.get_pixmap(dpi=96, alpha=False)
    if (one.width, one.height, one.stride) != (two.width, two.height, two.stride):
        return None, 0
    shape = (one.height, one.stride)
    gap = np.abs(
        np.frombuffer(one.samples, np.uint8).reshape(shape).astype(np.int16)
        - np.frombuffer(two.samples, np.uint8).reshape(shape)
    )
    ys, xs = np.nonzero(gap)
    if not len(ys):
        return pymupdf.Rect(), 0
    k = 72 / 96
    x0, x1 = int(xs.min()) // one.n, int(xs.max()) // one.n + 1
    return pymupdf.Rect(x0 * k, int(ys.min()) * k, x1 * k, (int(ys.max()) + 1) * k), int(gap.max())


def _dangling(doc) -> set[tuple[int, int]]:
    """References from page 1 that lead nowhere: readers repair these silently, so look."""
    last, bad, seen, todo = doc.xref_length(), set(), set(), [doc[0].xref]
    while todo:
        xref = todo.pop()
        if xref in seen:
            continue
        seen.add(xref)
        text = re.sub(r"/Parent\s+\d+ 0 R", "", doc.xref_object(xref))
        for ref in map(int, re.findall(r"(\d+) 0 R", text)):
            if not 0 < ref < last or doc.xref_object(ref).strip() in ("", "null"):
                bad.add((xref, ref))
            else:
                todo.append(ref)
    return bad
