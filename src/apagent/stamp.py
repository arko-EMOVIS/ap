"""Stamping (plan §4.1 #10-12). The shared contract first; the rest is below it.

How the stamp looks: two lines of page text in the top-left corner of page 1,
the layout of Arko's Acrobat stamps and his two stamping skills (rules/stamp.toml)::

    SAP 5500000758     the invoice document number, once the invoice is recorded
    SAP                blank until it is paid; then the payment number follows it

Pure code (no disk, no clock): ``read_stamp``, ``apply_stamp``, ``verify_stamp``,
``plan_stamps``. ``stamp_files`` carries a plan out; the only code in the program that
overwrites a file is ``apagent.io.stamp_files.replace_pdf``.

Hard rules: CLAUDE.md 2 and 8. The program prints only a number a person typed into the
tracker; it never invents or changes one, and a number already on a PDF is never replaced.
"""

from __future__ import annotations

import hashlib
import re
import tempfile
import unicodedata
import uuid
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

from apagent.filing import ExistingFile
from apagent.io.files import FileBusyError, LocalFileStore, OutsideRootError
from apagent.io.stamp_files import (
    TMP_FOLDER,
    ChangedError,
    DifferentDriveError,
    NotAPdfError,
    read_pdf_file,
    replace_pdf,
    stamp_tmp_dir,
)
from apagent.io.tracker import TrackerRow
from apagent.ledger import (
    ABSENT,
    PRESENT,
    UNCLEAR,
    ActionBlockedError,
    ActionNotVerifiedError,
    Ledger,
    LedgerConflictError,
    LedgerCorruptError,
    LedgerUnavailableError,
    State,
)
from apagent.naming import UnsafeNameError, safe_name
from apagent.review_items import ForYouItem
from apagent.rules import CompanyRules, NamingRules
from apagent.stamp_rules import StampRules, default_stamp_rules


class StampInfo(BaseModel):
    """What stamp a PDF carries now, read from the PDF itself."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    readable: bool  # False: the PDF could not be opened; the other fields say nothing
    sap_doc: str | None = None  # the "SAP 5500..." invoice document number on the stamp
    sap_payment: str | None = None  # the payment number on the stamp's second line


class StampError(Exception):
    """A stamp cannot be made on this PDF (the message is in plain words)."""


# --- reading what is on a page -------------------------------------------------------


@dataclass(frozen=True)
class _Ch:
    c: str
    x0: float
    y0: float
    x1: float
    y1: float
    ox: float  # origin: the left end of the baseline
    oy: float


@dataclass(frozen=True)
class _Line:
    text: str  # spaces collapsed, ends trimmed
    raw: str  # as printed
    x0: float
    y0: float
    x1: float
    y1: float
    ox: float
    oy: float  # baseline
    chars: tuple[_Ch, ...] = ()


def _open(data: bytes):
    """The PDF, or None when it cannot be opened, needs a password to be read, is empty or
    had to be repaired (a cut-off or damaged file is never stamped). A PDF that has only
    an owner password (anyone can read it) is opened. MuPDF repairs some files lazily,
    when a page is first used, so page 1's text is read before the file is called sound."""
    import pymupdf

    if not data:
        return None
    try:
        doc = pymupdf.open(stream=data, filetype="pdf")
    except Exception:
        return None
    try:
        ok = (
            doc.is_pdf
            and not doc.needs_pass
            and doc.page_count >= 1
            and not doc.is_repaired
        )
        if ok:
            doc[0].get_text()
            ok = not doc.is_repaired
    except Exception:
        ok = False
    if not ok:
        doc.close()
        return None
    return doc


def _clean(c: str) -> str:
    """Every kind of space (a no-break space, a thin space, ...) is a plain space."""
    return " " if c.isspace() or unicodedata.category(c) == "Zs" else c


def _page_chars(page) -> list[_Ch]:
    """Every character of the page in visible coordinates (a rotated page as it appears)."""
    import pymupdf

    m = page.rotation_matrix
    out: list[_Ch] = []
    for block in page.get_text("rawdict")["blocks"]:
        for line in block.get("lines", ()):
            for span in line["spans"]:
                for ch in span["chars"]:
                    r = pymupdf.Rect(ch["bbox"]) * m
                    o = pymupdf.Point(ch["origin"]) * m
                    out.append(_Ch(_clean(ch["c"]), r.x0, r.y0, r.x1, r.y1, o.x, o.y))
    return out


def _page_lines(page) -> list[_Line]:
    """Upright lines of text, in visible coordinates, top to bottom. A payment number
    printed after a blank "SAP" (a piece of its own) joins that line."""
    import pymupdf

    m = page.rotation_matrix
    turn = pymupdf.Matrix(m.a, m.b, m.c, m.d, 0, 0)
    pieces: list[list[_Ch]] = []
    for block in page.get_text("rawdict")["blocks"]:
        for line in block.get("lines", ()):
            d = pymupdf.Point(*line["dir"]) * turn
            if not (d.x > 0.99 and abs(d.y) < 0.05):
                continue  # not upright on the page as seen
            chars = []
            for span in line["spans"]:
                for ch in span["chars"]:
                    r = pymupdf.Rect(ch["bbox"]) * m
                    o = pymupdf.Point(ch["origin"]) * m
                    chars.append(_Ch(_clean(ch["c"]), r.x0, r.y0, r.x1, r.y1, o.x, o.y))
            if chars:
                pieces.append(chars)
    pieces.sort(key=lambda p: (round(p[0].oy), p[0].ox))
    merged: list[list[_Ch]] = []
    for piece in pieces:
        if merged and abs(merged[-1][0].oy - piece[0].oy) <= 1.0:
            last = merged[-1]
            # Only a number printed after a bare "SAP" joins it (other text on the same
            # baseline, such as a logo beside the stamp, stays a line of its own).
            tail = "".join(c.c for c in last).strip()
            head = "".join(c.c for c in piece).strip()
            if (
                re.search(r"(?:^|\s)SAP$", tail)
                and head.isdigit()
                and piece[0].ox >= last[-1].x1 - 1.0
            ):
                gap = piece[0].x0 - last[-1].x1
                if gap > 0.5 and last[-1].c.strip() and piece[0].c.strip():
                    last.append(
                        _Ch(" ", last[-1].x1, last[-1].y0, piece[0].x0, last[-1].y1,
                            last[-1].x1, last[-1].oy)
                    )
                last.extend(piece)
                continue
        merged.append(list(piece))
    lines = []
    for chars in merged:
        raw = "".join(c.c for c in chars)
        lines.append(
            _Line(
                text=" ".join(raw.split()),
                raw=raw,
                x0=min(c.x0 for c in chars),
                y0=min(c.y0 for c in chars),
                x1=max(c.x1 for c in chars),
                y1=max(c.y1 for c in chars),
                ox=chars[0].ox,
                oy=chars[0].oy,
                chars=tuple(chars),
            )
        )
    return lines


_STAMP_AT_END = re.compile(r"(?<!\S)SAP(?: +([0-9]+))? *$")


def _tail(line: _Line, start: int) -> _Line:
    chars = line.chars[start:]
    raw = "".join(c.c for c in chars)
    return _Line(
        text=" ".join(raw.split()),
        raw=raw,
        x0=min(c.x0 for c in chars),
        y0=min(c.y0 for c in chars),
        x1=max(c.x1 for c in chars),
        y1=max(c.y1 for c in chars),
        ox=chars[0].ox,
        oy=chars[0].oy,
        chars=chars,
    )


def _stamp_lines(page, rules: StampRules) -> list[tuple[_Line, str | None]]:
    """The stamp's lines: in the top part of the page, "SAP" or "SAP <digits>" at the end
    of a line of text. (A stamp moved beside a logo is on the logo's line of text: only
    the end of the line is the stamp.)"""
    limit = page.rect.height * rules.layout.read_zone_fraction
    found = []
    for line in _page_lines(page):
        if line.y0 > limit:
            continue
        m = _STAMP_AT_END.search(line.raw)
        if m:
            tail = _tail(line, m.start()) if m.start() else line
            found.append((tail, m.group(1)))
    return found


def _numbers(lines: list[tuple[_Line, str | None]]) -> tuple[str | None, str | None]:
    """(document number, payment number): the first two numbers of the stamp's lines."""
    doc = payment = None
    for _, digits in lines:
        if digits is None:
            continue
        if doc is None:
            doc = digits
        elif payment is None:
            payment = digits
    return doc, payment


def _read(data: bytes, rules: StampRules) -> StampInfo:
    doc = _open(data)
    if doc is None:
        return StampInfo(readable=False)
    try:
        sap_doc, sap_payment = _numbers(_stamp_lines(doc[0], rules))
    except Exception:
        return StampInfo(readable=False)
    finally:
        doc.close()
    return StampInfo(readable=True, sap_doc=sap_doc, sap_payment=sap_payment)


def read_stamp(data: bytes) -> StampInfo:
    """What stamp the PDF carries now, read from page 1 itself: the number on the first
    "SAP ..." line is the invoice document number, the number on the next one is the
    payment number. A PDF that cannot be opened, is password-protected, is empty or had
    to be repaired is ``readable=False``.

    Recognises stamps made by this program and stamps made by Arko's skills or by hand in
    Acrobat: the same two lines as text near the top of page 1 (an Acrobat Fill & Sign
    box is page text too). Checked on made-up PDFs with that layout; not yet on a real
    Acrobat file.
    """
    return _read(data, default_stamp_rules())


def is_signed(data: bytes) -> bool:
    """True when the PDF has a digital signature, a signature field or a /Perms entry
    (a certified document or one with extended Reader rights). Such a file is not stamped
    (an added revision could break the signature). When it cannot be told: True."""
    import pymupdf

    doc = _open(data)
    if doc is None:
        return False
    try:
        kind, value = doc.xref_get_key(doc.pdf_catalog(), "AcroForm/SigFlags")
        if kind != "null" and value.strip() not in ("0", ""):
            return True
        if doc.xref_get_key(doc.pdf_catalog(), "Perms")[0] != "null":
            return True
        for page in doc:
            for w in page.widgets() or ():
                if w.field_type == pymupdf.PDF_WIDGET_TYPE_SIGNATURE:
                    return True
    except Exception:
        return True
    finally:
        doc.close()
    return False


# --- making the stamp ----------------------------------------------------------------


def _text_length(text: str, rules: StampRules) -> float:
    import pymupdf

    font = pymupdf.Font(fontname=rules.font.name)
    return font.text_length(text, fontsize=rules.layout.font_size)


def _stamp_box(x: float, baseline: float, width: float, n_lines: int, rules: StampRules):
    import pymupdf

    lay = rules.layout
    return pymupdf.Rect(
        x - lay.pad,
        baseline - lay.ascent * lay.font_size - lay.pad,
        x + width + lay.pad,
        baseline + (n_lines - 1) * lay.line_height + lay.descent * lay.font_size + lay.pad,
    )


def _occupied(page) -> list:
    """The rectangles of the page's annotations and form fields (comments, text boxes,
    stamps, whiteouts). Their position is taken both as given and turned with the page,
    because it is not sure in which of the two a PDF library reports it."""
    import pymupdf

    rects = []
    m = page.rotation_matrix
    for item in (*(page.annots() or ()), *(page.widgets() or ())):
        r = pymupdf.Rect(item.rect)
        rects.append(r)
        rects.append(pymupdf.Rect(r) * m)
    return rects


def _find_spot(page, width: float, n_lines: int, rules: StampRules) -> tuple[float, float] | None:
    """(x, first baseline) of the first clear place: the layout's corner, else as HIGH as
    possible and then as far LEFT as possible, no lower than the layout allows. A place is
    clear when nothing is drawn in the stamp's box on the page as it looks (text, pictures,
    lines) and no annotation or form field lies over it (a white box there would hide the
    stamp)."""
    import numpy as np
    import pymupdf

    lay = rules.layout
    w, h = page.rect.width, page.rect.height
    deepest = h * lay.search_down_fraction
    bottom = min(h, deepest + n_lines * lay.line_height + 2 * lay.pad + lay.font_size + 4)
    pix = page.get_pixmap(clip=pymupdf.Rect(0, 0, w, bottom), colorspace=pymupdf.csGRAY,
                          alpha=False)
    grey = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.stride)[
        :, : pix.width
    ]
    total = np.pad((grey < lay.ink_threshold).astype(np.int64).cumsum(0).cumsum(1),
                   ((1, 0), (1, 0)))
    occupied = _occupied(page)

    def clear(box) -> bool:
        if box.x0 < 0 or box.y0 < 0 or box.x1 > w or box.y1 > h:
            return False
        if any(r.intersects(box) for r in occupied):
            return False
        x0, y0 = int(box.x0), int(box.y0)
        x1, y1 = min(int(box.x1) + 1, pix.width), min(int(box.y1) + 1, pix.height)
        return int(total[y1, x1] - total[y0, x1] - total[y1, x0] + total[y0, x0]) == 0

    y = lay.first_baseline
    while _stamp_box(lay.left, y, width, n_lines, rules).y0 <= deepest:
        x = lay.left
        while x + width + lay.pad <= w:
            if clear(_stamp_box(x, y, width, n_lines, rules)):
                return x, y
            x += lay.step
        y += lay.step
    return None


def _check_shapes(sap_doc: str, sap_payment: str | None, rules: StampRules) -> None:
    if not re.fullmatch(rules.numbers.invoice, sap_doc):
        raise StampError("the SAP document number does not have the expected shape")
    if sap_payment is not None and not re.fullmatch(rules.numbers.payment, sap_payment):
        raise StampError("the SAP payment number does not have the expected shape")


def _write_text(page, x: float, y: float, text: str, rules: StampRules) -> None:
    """Print ``text`` with its baseline at the visible point (x, y), upright as seen. The
    font is the built-in Helvetica: nothing is embedded in the invoice."""
    import pymupdf

    page.insert_text(
        pymupdf.Point(x, y) * page.derotation_matrix,
        text,
        fontsize=rules.layout.font_size,
        fontname=rules.font.name,
        color=rules.layout.color,
        rotate=page.rotation,
    )


def _protection_changed(before: bytes, after: bytes, old, new) -> bool:
    """An owner-password PDF stays protected only if the added revision carries the same
    /Encrypt entry (its own trailer) and the permissions are the same."""
    if old.permissions != new.permissions:
        return True
    return (
        after != before
        and b"/Encrypt" in before
        and b"/Encrypt" not in after[len(before) :]
    )


def _check_font_name(doc, page, rules: StampRules) -> None:
    """The stamp is printed in the font the page would call ``rules.font.name``. If page 1
    already has a font of that name it would be reused, so it must be the plain Helvetica
    (not embedded, WinAnsi, no /Differences, no /ToUnicode); a vendor font of that name
    could draw other letters than the text says."""
    for item in page.get_fonts(full=True):
        xref, ext, kind, base, name = item[0], item[1], item[2], item[3], item[4]
        if name != rules.font.name:
            continue
        body = doc.xref_object(xref, compressed=False) if xref > 0 else ""
        plain = (
            ext == "n/a"
            and kind == "Type1"
            and "Helvetica" in base
            and "WinAnsiEncoding" in body
            and "/Differences" not in body
            and "/ToUnicode" not in body
        )
        if not plain:
            raise StampError(
                f"page 1 already has a font called {name} that is not plain Helvetica; "
                "the stamp could be drawn with other letters, so it is not stamped"
            )


def _page_parts(page) -> tuple[set[int], set[str]]:
    """Page 1's content objects, and the names of its fonts and pictures/forms."""
    contents = set(page.get_contents())
    names = {f[4] for f in page.get_fonts(full=True)}
    names |= {x[1] for x in page.parent.get_page_xobjects(page.number)}
    return contents, names


def _incremental(data: bytes, writes: list, rules: StampRules, work_dir: Path) -> bytes:
    """Put the texts on page 1 as an added revision at the end of the file: the original
    bytes stay exactly as they were (encryption, earlier revisions, fonts, everything)."""
    import pymupdf

    work_dir.mkdir(parents=True, exist_ok=True)
    path = work_dir / f"{uuid.uuid4().hex}.work.pdf"
    with path.open("xb") as fh:  # a scratch copy; MuPDF saves an added revision only to a file
        fh.write(data)
    doc = None
    contents_before: set[int] = set()
    names_before: set[str] = set()
    try:
        doc = pymupdf.open(str(path))
        if doc.needs_pass or doc.is_repaired or not doc.can_save_incrementally():
            raise StampError("the PDF cannot be stamped without rewriting it")
        page = doc[0]
        contents_before, names_before = _page_parts(page)
        for x, y, text in writes:
            _write_text(page, x, y, text, rules)
        if doc.is_repaired:
            raise StampError("the PDF had to be repaired; it is not stamped")
        doc.saveIncr()
    except StampError:
        raise
    except Exception as exc:
        raise StampError(f"the stamp could not be made ({type(exc).__name__})") from exc
    finally:
        if doc is not None:
            doc.close()
    result = path.read_bytes()
    kept = _open(result)
    original = _open(data)
    try:
        if kept is None or original is None:
            raise StampError("the PDF could not be read back after the stamp was added")
        contents_after, names_after = _page_parts(kept[0])
        if not contents_before <= contents_after or not names_before <= names_after:
            raise StampError(
                "the added revision would drop something page 1 uses (content, fonts or "
                "pictures); it is not stamped"
            )
        if _protection_changed(data, result, original, kept):
            raise StampError(
                "adding the stamp would change the PDF's protection (permissions), so it is "
                "not stamped"
            )
    finally:
        for d in (kept, original):
            if d is not None:
                d.close()
    return result


def apply_stamp(
    data: bytes,
    sap_doc: str,
    sap_payment: str | None,
    rules: StampRules,
    work_dir: Path | None = None,
) -> bytes:
    """New PDF bytes with the stamp on page 1: the original bytes followed by one added
    revision (an incremental save, like Arko's skills). Nothing of the invoice is rewritten.

    * no stamp yet: "SAP <doc>" and below it a blank "SAP " (or "SAP <payment>" when a
      payment number is given too: both lines in one go);
    * the invoice stamp is there and a payment number is given: the number is printed
      after the blank "SAP ";
    * the same numbers are already there: the very same bytes come back.

    MuPDF can save an added revision only to a file, so a scratch copy of the PDF is made in
    ``work_dir`` (the program's ``stamp_tmp`` folder; a scratch file is never deleted
    there). Without ``work_dir`` the operating system's temporary folder is used and
    cleaned up again.

    Raises ``StampError`` when it cannot be done safely: a number on the PDF is
    different (it is never replaced), the stamp is not as expected, there is no clear
    place (annotations and form fields count as occupied), the PDF had to be repaired or
    cannot be added to. Nothing but the stamp is added.
    """
    _check_shapes(sap_doc, sap_payment, rules)
    if b"/XRefStm" in data:
        raise StampError(
            "this PDF is of a layout the program does not stamp (hybrid cross-references); "
            "stamp it by hand"
        )
    doc = _open(data)
    if doc is None:
        raise StampError("the PDF cannot be opened (damaged, protected or empty)")
    writes: list[tuple[float, float, str]] = []
    try:
        page = doc[0]
        _check_font_name(doc, page, rules)
        lines = _stamp_lines(page, rules)
        have_doc, have_payment = _numbers(lines)
        if have_doc is None:
            if lines:
                raise StampError("page 1 has a blank SAP line but no SAP document number")
            first = rules.text.number_line.format(number=sap_doc)
            second = (
                rules.text.number_line.format(number=sap_payment)
                if sap_payment
                else rules.text.blank_line
            )
            width = max(_text_length(first, rules), _text_length(second, rules))
            spot = _find_spot(page, width, 2, rules)
            if spot is None:
                raise StampError("there is no clear place for the stamp at the top of page 1")
            writes.append((spot[0], spot[1], first))
            writes.append((spot[0], spot[1] + rules.layout.line_height, second))
        else:
            if have_doc != sap_doc:
                raise StampError(
                    f"the PDF already shows SAP {have_doc}; a number on the PDF is never replaced"
                )
            if sap_payment is None or have_payment == sap_payment:
                return data  # nothing to add
            if have_payment is not None:
                raise StampError(
                    f"the PDF already shows payment {have_payment}; "
                    "a number on the PDF is never replaced"
                )
            blank = [ln for ln, digits in lines if digits is None]
            if len(blank) != 1:
                raise StampError("the stamp has no single blank SAP line to fill")
            ln = blank[0]
            x = ln.ox + _text_length(ln.raw.rstrip() + " ", rules)
            box = _stamp_box(x, ln.oy, _text_length(sap_payment, rules), 1, rules)
            if any(r.intersects(box) for r in _occupied(page)):
                raise StampError(
                    "a comment, text box or form field lies over the place for the payment "
                    "number, so it would be hidden"
                )
            writes.append((x, ln.oy, sap_payment))
    except StampError:
        raise
    except Exception as exc:
        raise StampError(f"the stamp could not be made ({type(exc).__name__})") from exc
    finally:
        doc.close()
    if work_dir is None:
        with tempfile.TemporaryDirectory(prefix="apagent-stamp-") as scratch:
            return _incremental(data, writes, rules, Path(scratch))
    return _incremental(data, writes, rules, work_dir)


# --- checking the result -------------------------------------------------------------


def _key(c: _Ch) -> tuple[str, float, float, float, float]:
    return (c.c, round(c.x0, 1), round(c.y0, 1), round(c.x1, 1), round(c.y1, 1))


def _geometry(page) -> tuple:
    r, mb, cb = page.rect, page.mediabox, page.cropbox
    return (
        tuple(round(v, 2) for v in (r.x0, r.y0, r.x1, r.y1)),
        page.rotation,
        tuple(round(v, 2) for v in (mb.x0, mb.y0, mb.x1, mb.y1)),
        tuple(round(v, 2) for v in (cb.x0, cb.y0, cb.x1, cb.y1)),
    )


def _extras(page) -> tuple:
    """Pictures and annotations of a page, as numbers that must not change."""
    annots = tuple(sorted((a.type[0], tuple(round(v, 1) for v in a.rect)) for a in
                          (page.annots() or ())))
    links = len(page.get_links())
    return (len(page.get_images(full=True)), annots, links)


def _pixels(page, dpi: int):
    import numpy as np
    import pymupdf

    s = dpi / 72
    pix = page.get_pixmap(matrix=pymupdf.Matrix(s, s), alpha=False)
    return np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.stride)[
        :, : pix.width * pix.n
    ].copy(), pix.n


def _added_lines(chars: list[_Ch]) -> list[str]:
    """The text of the added characters, one string per baseline, spaces left out."""
    rows: list[list[_Ch]] = []
    for ch in sorted(chars, key=lambda c: (c.oy, c.ox)):
        if rows and abs(rows[-1][0].oy - ch.oy) <= 1.0:
            rows[-1].append(ch)
        else:
            rows.append([ch])
    return ["".join(c.c for c in sorted(r, key=lambda c: c.ox)) for r in rows]


def verify_stamp(
    before: bytes, after: bytes, expected: StampInfo, rules: StampRules
) -> tuple[str, ...]:
    """Everything that must be true of a stamped PDF. Empty means good. Pure.

    * the stamp reads as ``expected``, and a number that was on the PDF is unchanged;
    * the page count is the same; every page has the same size, rotation and boxes;
    * no text was lost, and the only text added to page 1 is the stamp, in the top part
      of the page, laid out as the rules say (two lines 12 pt apart, or the payment number
      on the blank line's own baseline and to the right of "SAP");
    * the text of every other page, and the pictures, annotations and links of every
      page, are the same;
    * how strict "the same picture" is: both PDFs are drawn at ``verify.dpi``; every page
      after page 1 must be identical pixel for pixel; page 1 must be identical pixel for
      pixel everywhere except in the box of the added text plus ``layout.pad`` points on
      each side; and where the stamp now is, the old page showed nothing (no ink, no
      character of the old text) so nothing was written over or hidden.
    """
    old = _open(before)
    if old is None:
        return ("the PDF as it was cannot be opened",)
    new = _open(after)
    if new is None:
        old.close()
        return ("the stamped PDF cannot be opened (or had to be repaired)",)
    kept = (
        []
        if after[: len(before)] == before
        else ["the original bytes are not kept unchanged at the start of the file"]
    )
    try:
        return tuple(kept + _verify(old, new, expected, rules, before, after))
    except Exception as exc:  # a check that cannot run is a failed check
        return (f"the stamped PDF could not be checked ({type(exc).__name__})",)
    finally:
        old.close()
        new.close()


def _verify(
    old, new, expected: StampInfo, rules: StampRules, before: bytes, after: bytes
) -> list[str]:
    import pymupdf

    lay = rules.layout
    problems: list[str] = []
    if old.page_count != new.page_count:
        return [f"the page count changed from {old.page_count} to {new.page_count}"]
    for i in range(old.page_count):
        if _geometry(old[i]) != _geometry(new[i]):
            problems.append(f"page {i + 1} changed its size or rotation")
    if problems:
        return problems
    if _protection_changed(before, after, old, new):
        problems.append("the PDF's protection or permissions changed")

    old_lines, new_lines = _stamp_lines(old[0], rules), _stamp_lines(new[0], rules)
    old_doc, old_pay = _numbers(old_lines)
    now = StampInfo(readable=True, sap_doc=_numbers(new_lines)[0],
                    sap_payment=_numbers(new_lines)[1])
    if now != expected:
        problems.append(
            f"the stamp reads SAP {now.sap_doc} / payment {now.sap_payment} instead of "
            f"SAP {expected.sap_doc} / payment {expected.sap_payment}"
        )
    if old_doc is not None and old_doc != expected.sap_doc:
        problems.append("the SAP number that was on the PDF would change")
    if old_pay is not None and old_pay != expected.sap_payment:
        problems.append("the payment number that was on the PDF would change")

    # Text: nothing lost; on page 1 only the stamp added.
    added: list[_Ch] = []
    for i in range(old.page_count):
        before_chars = Counter(_key(c) for c in _page_chars(old[i]) if c.c.strip())
        after_chars = [c for c in _page_chars(new[i]) if c.c.strip()]
        extra = []
        for c in after_chars:
            if before_chars[_key(c)] > 0:
                before_chars[_key(c)] -= 1
            else:
                extra.append(c)
        lost = sum(before_chars.values())
        if lost:
            problems.append(f"page {i + 1} lost {lost} characters of text")
        if i == 0:
            added = extra
        elif extra:
            problems.append(f"page {i + 1} gained {len(extra)} characters of text")
        if _extras(old[i]) != _extras(new[i]):
            problems.append(f"page {i + 1} changed its pictures, annotations or links")

    if old_doc is None:
        want = ["SAP" + expected.sap_doc if expected.sap_doc else "SAP",
                "SAP" + (expected.sap_payment or "")]
    elif expected.sap_payment and old_pay is None:
        want = [expected.sap_payment]
    else:
        want = []
    got = _added_lines(added)
    if got != want:
        problems.append(f"the text added to page 1 is {got}, not the stamp {want}")

    box = None
    if added:
        box = pymupdf.Rect(
            min(c.x0 for c in added), min(c.y0 for c in added),
            max(c.x1 for c in added), max(c.y1 for c in added),
        )
        page_rect = new[0].rect
        if not page_rect.contains(box):
            problems.append("the stamp is not inside the page")
        if box.y0 > page_rect.height * lay.read_zone_fraction:
            problems.append("the stamp is not at the top of the page")
        rows = sorted({round(c.oy, 1) for c in added})
        if old_doc is None:
            if len(rows) == 2:
                xs = {round(min(c.ox for c in added if abs(c.oy - r) < 1), 1) for r in rows}
                if max(xs) - min(xs) > 0.5 or abs(rows[1] - rows[0] - lay.line_height) > 0.5:
                    problems.append("the two lines of the stamp are not laid out as the rules say")
        else:
            blank = [ln for ln, digits in old_lines if digits is None]
            if len(blank) != 1:
                problems.append("there was no single blank SAP line to fill")
            else:
                ln = blank[0]
                if len(rows) != 1 or abs(rows[0] - ln.oy) > 0.5:
                    problems.append("the payment number is not on the blank SAP line")
                elif min(c.ox for c in added) < ln.ox + _text_length("SAP", rules) - 0.5:
                    problems.append("the payment number is not to the right of SAP")
        # The stamp is capitals and digits: its ink is between the cap height above the
        # baseline and the baseline. (The characters' own boxes are taller than the 12 pt
        # between two lines, so they would overlap the line above.)
        tight = pymupdf.Rect(box.x0, min(c.oy for c in added) - 0.75 * lay.font_size,
                             box.x1, max(c.oy for c in added) + 0.05 * lay.font_size)
        for c in _page_chars(old[0]):
            lo, hi = c.oy - 0.75 * lay.font_size, c.oy + 0.22 * lay.font_size
            if c.c.strip() and pymupdf.Rect(c.x0, lo, c.x1, hi).intersects(tight):
                problems.append("the stamp overlaps text that was already on page 1")
                break

    # Pictures: page 1 outside the stamp, the other pages whole.
    s = rules.verify.dpi / 72
    for i in range(old.page_count):
        a, n = _pixels(old[i], rules.verify.dpi)
        b, _ = _pixels(new[i], rules.verify.dpi)
        if a.shape != b.shape:
            problems.append(f"page {i + 1} is drawn at a different size")
            continue
        if i == 0 and box is not None:
            padded = pymupdf.Rect(box.x0 - lay.pad, box.y0 - lay.pad,
                                  box.x1 + lay.pad, box.y1 + lay.pad)
            x0, y0 = max(int(padded.x0 * s), 0), max(int(padded.y0 * s), 0)
            x1, y1 = int(padded.x1 * s) + 2, int(padded.y1 * s) + 2
            cx0, cy0 = max(int(tight.x0 * s), 0), max(int(tight.y0 * s), 0)
            cx1, cy1 = int(tight.x1 * s) + 1, int(tight.y1 * s) + 1
            if (a[cy0:cy1, cx0 * n : cx1 * n] < lay.ink_threshold).any():
                problems.append("something was already drawn where the stamp now is")
            if not (b[cy0:cy1, cx0 * n : cx1 * n] < lay.ink_threshold).any():
                problems.append("the stamp cannot be seen on the page (it is hidden or blank)")
            if (a[cy0:cy1, cx0 * n : cx1 * n] == b[cy0:cy1, cx0 * n : cx1 * n]).all():
                problems.append("page 1 looks the same where the stamp should be")
            a[y0:y1, x0 * n : x1 * n] = 0
            b[y0:y1, x0 * n : x1 * n] = 0
        if not (a == b).all():
            problems.append(
                f"page {i + 1} looks different outside the stamp"
                if i == 0
                else f"page {i + 1} looks different"
            )
    return problems


# --- deciding what to stamp ----------------------------------------------------------


class SeenFile(BaseModel):
    """What the planner needs to know about one PDF it was shown (see ``seen_file``)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    path: str  # relative to the AP store's root
    sha256: str
    stamp: StampInfo
    signed: bool = False
    # A comment, note, text box or form field on page 1 mentions SAP (a stamp made as a
    # comment cannot be read as a stamp, so a second one must not be added beside it).
    annotated_sap: bool = False
    # Numbers of the shape of an SAP document or payment number printed on page 1 (or in
    # its comments) that are not the stamp the reader recognised.
    stray_numbers: tuple[str, ...] = ()


def _annotation_texts(page) -> list[str]:
    texts: list[str] = []
    for a in page.annots() or ():
        texts.append(a.info.get("content", "") or "")
        try:
            texts.append(a.get_textpage().extractText())
        except Exception:
            pass
    for w in page.widgets() or ():
        texts.append(str(w.field_value or ""))
    return ["".join(_clean(c) for c in t) for t in texts]


def _scan_page1(data: bytes, rules: StampRules) -> tuple[bool, tuple[str, ...]]:
    """(an annotation mentions SAP, SAP-shaped numbers on page 1 that are not the stamp)."""
    doc = _open(data)
    if doc is None:
        return False, ()
    try:
        page = doc[0]
        notes = _annotation_texts(page)
        mention = any(re.search(r"(?<![A-Za-z0-9])SAP(?![A-Za-z0-9])", t) for t in notes)
        text = " ".join(["".join(_clean(c) for c in page.get_text()), *notes])
        shape = re.compile(
            f"(?<![0-9])(?:{rules.numbers.invoice}|{rules.numbers.payment})(?![0-9])"
        )
        found = Counter(m.group(0) for m in shape.finditer(text))
        for number in _numbers(_stamp_lines(page, rules)):
            if number is not None and found[number] > 0:
                found[number] -= 1
        stray = tuple(sorted(n for n, count in found.items() if count > 0))
    except Exception:
        return True, ("?",)  # cannot tell: a person looks
    finally:
        doc.close()
    return mention, stray


def seen_file(path: str, data: bytes) -> SeenFile:
    rules = default_stamp_rules()
    mention, stray = _scan_page1(data, rules)
    return SeenFile(
        path=path,
        sha256=hashlib.sha256(data).hexdigest(),
        stamp=read_stamp(data),
        signed=is_signed(data),
        annotated_sap=mention,
        stray_numbers=stray,
    )


class StampJob(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    kind: Literal["invoice", "payment"]  # which stamp this adds
    path: str  # relative to the AP store's root
    company: str
    tracker_row: int
    subject: str  # the tracker's File Name
    sha256: str  # the PDF as the planner saw it
    sap_doc: str
    sap_payment: str | None = None  # "payment" jobs only


class SettledFile(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    path: str
    sap_doc: str
    sap_payment: str | None = None


class StampPlan(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    jobs: tuple[StampJob, ...] = ()
    items: tuple[ForYouItem, ...] = ()
    already: int = 0  # rows whose PDF already carries the stamp the tracker calls for
    # Those PDFs: what the stamp on them was found to be (used to close a stopped run's
    # ledger entry that a person or a later run has made obsolete).
    settled: tuple[SettledFile, ...] = ()
    not_applicable: int = 0  # rows without an SAP Doc # (legacy rows): never stamped


def _blank(value: str | None) -> bool:
    return value is None or not value.strip()


def _stem(name: str) -> str | None:
    return name[:-4] if name.lower().endswith(".pdf") else None


def _by_name(files: Sequence[ExistingFile]) -> dict[tuple[str, str], list[ExistingFile]]:
    index: dict[tuple[str, str], list[ExistingFile]] = {}
    for f in files:
        stem = _stem(f.name)
        if stem is not None:
            index.setdefault((f.company, stem.casefold()), []).append(f)
    return index


def _target(row: TrackerRow, naming: NamingRules) -> str | None:
    """The file name (no ".pdf") the row's PDF has, or None when it cannot be told."""
    if _blank(row.file_name):
        return None
    try:
        return safe_name(row.file_name.strip(), naming).casefold()  # type: ignore[union-attr]
    except UnsafeNameError:
        return None


def wanted_paths(
    rows: Sequence[TrackerRow],
    files: Sequence[ExistingFile],
    companies: CompanyRules,
    naming: NamingRules,
) -> tuple[str, ...]:
    """The PDFs ``plan_stamps`` needs to have read (``seen_file``): those that belong to a
    row with an SAP Doc #. Names only; nothing is opened."""
    index = _by_name(files)
    wanted: list[str] = []
    for row in rows:
        target = _target(row, naming)
        if _blank(row.sap_doc) or target is None or row.company is None:
            continue
        wanted.extend(f.path for f in index.get((row.company, target), ()))
    return tuple(dict.fromkeys(wanted))


def _item(row: TrackerRow, kind: str, text: str, path: str | None = None) -> ForYouItem:
    return ForYouItem(
        source="stamp",
        kind=kind,
        company=row.company,
        subject=(row.file_name or "").strip() or f"Tracker row {row.row}",
        text=text,
        tracker_row=row.row,
        path=path,
    )


_FOLDER_WORDS = {
    "not_recorded": "Not Recorded",
    "awaiting_payment": "Awaiting Payment",
    "vendor_files": "Vendors' Files",
}


def plan_stamps(
    rows: Sequence[TrackerRow],
    files: Sequence[ExistingFile],
    stamps: Mapping[str, SeenFile],
    companies: CompanyRules,
    naming: NamingRules,
    rules: StampRules,
) -> StampPlan:
    """Which PDFs get which stamp, and what a person has to look at. Pure.

    A PDF belongs to a tracker row when its name (without ".pdf", capitals ignored) is the
    row's File Name made safe, in the row's own company. ``stamps`` holds what was read
    from the PDFs (``seen_file``, for the paths ``wanted_paths`` names).

    * SAP Doc # typed (Recorded or Paid), PDF found once in Not Recorded or Awaiting
      Payment, no stamp on it: an invoice stamp job.
    * SAP Doc #, SAP Payment #, Payment Date and Paid By typed, and the PDF has the invoice
      stamp (or none: both lines at once) but no payment number: a payment stamp job.
    * The PDF already carries the numbers: nothing (counted).
    * Everything doubtful is an item and no job: a number of the wrong shape; a number on
      the PDF that is not the tracker's; a file found twice, in another company, only in
      Vendors' Files without the stamp, not read, unreadable, protected or digitally signed;
      two rows with one File Name.
    * Rows without an SAP Doc # (the old legacy rows) are never stamped.
    Reading (Claude's, not confirmed): a payment number typed without its Payment Date or
    Paid By is not stamped yet (the invoice stamp is); a PDF that shows a payment the
    tracker does not have is left as it is.
    """
    index = _by_name(files)
    shared: Counter[tuple[str | None, str]] = Counter()
    for row in rows:
        target = _target(row, naming)
        if target is not None:
            shared[(row.company, target)] += 1

    jobs: list[StampJob] = []
    items: list[ForYouItem] = []
    already = 0
    settled: list[SettledFile] = []
    legacy = 0
    for row in rows:
        if _blank(row.sap_doc):
            legacy += 1
            continue
        sap_doc = row.sap_doc.strip()  # type: ignore[union-attr]
        sap_payment = None if _blank(row.sap_payment) else row.sap_payment.strip()  # type: ignore[union-attr]

        def item(kind: str, text: str, path: str | None = None, row: TrackerRow = row) -> None:
            items.append(_item(row, kind, text + " Nothing was stamped.", path))

        if not re.fullmatch(rules.numbers.invoice, sap_doc):
            item("stamp_bad_number",
                 f"The SAP Doc # in the tracker ({sap_doc}) is not a document number "
                 "(10 digits starting 5500). Check the cell.")
            continue
        if sap_payment is not None and not re.fullmatch(rules.numbers.payment, sap_payment):
            item("stamp_bad_number",
                 f"The SAP Payment # in the tracker ({sap_payment}) is not a payment number "
                 "(10 digits starting 1500). Check the cell.")
            continue
        if (row.status or "").strip().casefold() not in ("recorded", "paid"):
            item("stamp_status",
                 f"The row has an SAP Doc # but its Status is '{row.status or ''}', not "
                 "Recorded or Paid. Check the row.")
            continue
        if row.company is None:
            item("stamp_no_company", "The row's company is not one of the four. Check it.")
            continue
        target = _target(row, naming)
        if target is None:
            item("stamp_no_name",
                 "The row has no usable File Name, so its PDF cannot be found. Check it.")
            continue
        if shared[(row.company, target)] > 1:
            item("stamp_name_shared",
                 "Another row in this company has the same File Name, so it is not clear "
                 "which row this PDF belongs to. Check the two rows.")
            continue

        found = index.get((row.company, target), [])
        if not found:
            elsewhere = [
                f
                for (code, key), group in index.items()
                if key == target and code != row.company
                for f in group
            ]
            if elsewhere:
                item("stamp_other_company",
                     "The PDF is only in another company's folders "
                     f"({elsewhere[0].company}). Check which company the invoice belongs to.",
                     elsewhere[0].path)
            else:
                item("stamp_not_found",
                     "No PDF with this File Name is in the AP folders. Find it and put it "
                     "in Not Recorded or Awaiting Payment.")
            continue
        if len(found) > 1:
            where = ", ".join(f"{_FOLDER_WORDS[f.folder]}" for f in found)
            item("stamp_found_twice",
                 f"The PDF is there {len(found)} times ({where}). Keep one, then it can "
                 "be stamped.", found[0].path)
            continue
        file = found[0]
        seen = stamps.get(file.path)
        pay_ok = (
            sap_payment is not None
            and not _blank(row.paid_by)
            and row.payment_date is not None
        )

        if file.folder == "vendor_files":
            full = (
                seen is not None
                and seen.stamp.readable
                and seen.stamp.sap_doc == sap_doc
                and (not pay_ok or seen.stamp.sap_payment == sap_payment)
            )
            if full:
                already += 1
                settled.append(SettledFile(path=file.path, sap_doc=sap_doc,
                                           sap_payment=sap_payment if pay_ok else None))
            else:
                item("stamp_only_in_vendor_files",
                     "The PDF is only in Vendors' Files and does not carry the stamp the "
                     "tracker calls for. A paid invoice is not stamped there; check it.",
                     file.path)
            continue
        if seen is None:
            item("stamp_not_read", "The PDF could not be read just now. Try again.", file.path)
            continue
        if not seen.stamp.readable:
            item("stamp_unreadable",
                 "The PDF cannot be opened (damaged, cut off, or protected by a password). "
                 "Replace it by a good copy.", file.path)
            continue
        if seen.signed:
            item("stamp_signed",
                 "The PDF is digitally signed or certified; stamping it could break that. "
                 "Stamp it by hand if it must be stamped.", file.path)
            continue
        if seen.annotated_sap:
            item("stamp_in_comment",
                 "A comment, note, text box or form field on page 1 mentions SAP, perhaps a "
                 "stamp made as a comment. A person looks.", file.path)
            continue
        if seen.stray_numbers:
            item("stamp_number_elsewhere",
                 f"Page 1 shows {', '.join(seen.stray_numbers)}, which looks like an SAP "
                 "number but is not part of a stamp. A person looks.", file.path)
            continue

        have_doc, have_pay = seen.stamp.sap_doc, seen.stamp.sap_payment
        if have_doc is not None and have_doc != sap_doc:
            item("stamp_other_number",
                 f"The PDF already shows SAP {have_doc}, the tracker says {sap_doc}. "
                 "Find out which is right.", file.path)
            continue
        if have_doc is None and have_pay is not None:
            item("stamp_other_number", "The stamp on the PDF is not as expected. Look at it.",
                 file.path)
            continue
        if pay_ok and have_pay is not None and have_pay != sap_payment:
            item("stamp_other_payment",
                 f"The PDF already shows payment {have_pay}, the tracker says {sap_payment}. "
                 "Find out which is right.", file.path)
            continue

        if pay_ok and have_pay != sap_payment:
            jobs.append(StampJob(kind="payment", path=file.path, company=row.company,
                                 tracker_row=row.row, subject=row.file_name.strip(),  # type: ignore[union-attr]
                                 sha256=seen.sha256, sap_doc=sap_doc, sap_payment=sap_payment))
        elif have_doc is None:
            jobs.append(StampJob(kind="invoice", path=file.path, company=row.company,
                                 tracker_row=row.row, subject=row.file_name.strip(),  # type: ignore[union-attr]
                                 sha256=seen.sha256, sap_doc=sap_doc))
        else:
            already += 1
            settled.append(SettledFile(path=file.path, sap_doc=sap_doc,
                                       sap_payment=sap_payment if pay_ok else None))
    return StampPlan(jobs=tuple(jobs), items=tuple(items), already=already,
                     settled=tuple(settled), not_applicable=legacy)


# --- carrying it out -----------------------------------------------------------------

KIND = "stamp_pdf"
SUPERSEDED_KIND = "stamp_superseded"
BACKUP_FOLDER = "stamp_backups"
MAX_BACKUPS = 20


class Stamped(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    job: StampJob
    outcome: Literal["stamped", "recovered", "would_stamp", "not_stamped"]
    detail: str  # plain words


class StampReport(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    results: tuple[Stamped, ...] = ()
    items: tuple[ForYouItem, ...] = ()
    stopped: str | None = None  # why the run stopped early, in plain words
    write: bool = False
    # Scratch files in the program's stamp_tmp folder. The program never deletes a file;
    # a person can clear that folder.
    tmp_files: int = 0


def backup_path(sha256: str, n: int = 0) -> str:
    """Where the untouched original is kept: ``stamp_backups/<sha>.pdf``, or
    ``<sha>.1.pdf``, ``<sha>.2.pdf`` when an earlier name holds something else (a copy a
    stopped run left half written; the program never deletes it)."""
    return f"{BACKUP_FOLDER}/{sha256}.pdf" if n == 0 else f"{BACKUP_FOLDER}/{sha256}.{n}.pdf"


def find_backup(agent_store: LocalFileStore, sha256: str) -> str | None:
    """The kept copy of the original with this sha256, or None."""
    for n in range(MAX_BACKUPS):
        path = backup_path(sha256, n)
        try:
            if agent_store.exists(path) and (
                hashlib.sha256(agent_store.read_bytes(path)).hexdigest() == sha256
            ):
                return path
        except (OSError, FileBusyError):
            continue
    return None


def stamp_action_id(job: StampJob) -> str:
    # The exact path (not its lower-case form): it is what the ledger keeps in the params.
    where = hashlib.sha256(job.path.encode("utf-8")).hexdigest()[:8]
    what = hashlib.sha256(f"{job.sap_doc}|{job.sap_payment}".encode()).hexdigest()[:8]
    return f"stamp-{job.sha256}-{where}-{what}"


def _params(job: StampJob) -> dict[str, Any]:
    return {"path": job.path, "before_sha": job.sha256, "sap_doc": job.sap_doc,
            "sap_payment": job.sap_payment}


def _expected(job: StampJob) -> StampInfo:
    return StampInfo(readable=True, sap_doc=job.sap_doc, sap_payment=job.sap_payment)


def _job_item(job: StampJob, kind: str, text: str) -> ForYouItem:
    return ForYouItem(source="stamp", kind=kind, company=job.company, subject=job.subject,
                      text=text, tracker_row=job.tracker_row, path=job.path)


def _state(
    ap_root: Path, agent_store: LocalFileStore, path: str, before_sha: str,
    expected: StampInfo, rules: StampRules,
) -> State:
    """The ledger's look at the real file: ABSENT = still the PDF as it was before the
    stamp; PRESENT = it carries the expected stamp (and, when the untouched original is
    kept, nothing else changed); UNCLEAR = anything else, or locked or unreadable."""
    try:
        data = read_pdf_file(ap_root, path, retries=rules.replace.retries,
                             wait=rules.replace.wait_seconds)
    except (FileBusyError, NotAPdfError, OutsideRootError, OSError):
        return UNCLEAR
    if hashlib.sha256(data).hexdigest() == before_sha:
        return ABSENT
    if _read(data, rules) != expected:
        return UNCLEAR
    kept = find_backup(agent_store, before_sha)
    if kept is not None:
        try:
            original = agent_store.read_bytes(kept)
        except (FileBusyError, OSError):
            return UNCLEAR
        if verify_stamp(original, data, expected, rules):
            return UNCLEAR
    return PRESENT


def _keep_original(
    agent_store: LocalFileStore, sha256: str, original: bytes
) -> tuple[str | None, str | None]:
    """Keep the untouched PDF in the state folder: (its path, None), or (None, why not).
    A name that holds other bytes (a copy a stopped run left half written) is skipped:
    the next free name is used."""
    found = find_backup(agent_store, sha256)
    if found is not None:
        return found, None
    for n in range(MAX_BACKUPS):
        path = backup_path(sha256, n)
        try:
            if agent_store.exists(path):
                continue  # holds other bytes (find_backup found no good copy)
            agent_store.write_new(path, original)
            if agent_store.read_bytes(path) == original:
                return path, None
        except FileExistsError:
            continue
        except FileBusyError:
            return None, "the backup copy could not be written just now (locked)"
        except OSError as exc:
            return None, f"the backup copy could not be written ({type(exc).__name__})"
    return None, "no free name for the backup copy"


def _stamp_one(
    job: StampJob,
    ap_root: Path,
    agent_store: LocalFileStore,
    ledger: Ledger,
    rules: StampRules,
    write: bool,
) -> tuple[Stamped, ForYouItem | None]:
    kept: str | None = None
    replaced = False  # True once the PDF has been replaced: from then on it is not "unchanged"

    def stop(kind: str, why: str) -> tuple[Stamped, ForYouItem]:
        if replaced:
            kind = "stamp_blocked"
            where = kept or backup_path(job.sha256)
            text = (f"{why} The PDF was replaced; the kept original is {where} in the "
                    "program's folder; a person checks it.")
        else:
            text = f"{why} Nothing was changed on this PDF."
        return Stamped(job=job, outcome="not_stamped", detail=why), _job_item(job, kind, text)

    expected = _expected(job)
    try:
        original = read_pdf_file(ap_root, job.path, retries=rules.replace.retries,
                                 wait=rules.replace.wait_seconds)
    except FileBusyError:
        return stop("stamp_busy", "The PDF is locked just now (syncing?). Try again later.")
    except (FileNotFoundError, NotAPdfError, OutsideRootError):
        return stop("stamp_changed", "The PDF is no longer where the list saw it.")
    except OSError as exc:
        return stop("stamp_busy", f"The PDF could not be read just now ({type(exc).__name__}"
                    "; a file that is only in the cloud?). Try again later.")
    if hashlib.sha256(original).hexdigest() != job.sha256:
        return stop("stamp_changed", "The PDF changed after the list was made. Run it again.")

    action_id = stamp_action_id(job)
    if write:
        known = ledger.action(action_id)
        if known is not None and known.phase == "done":
            return stop("stamp_blocked", "The ledger says this PDF was stamped, yet it is as "
                        "it was before. A person needs to look at it.")
        kept, why = _keep_original(agent_store, job.sha256, original)
        if why:
            return stop("stamp_blocked", why + ".")
    work_dir = None
    if write:
        try:
            work_dir = stamp_tmp_dir(agent_store.root)
        except OutsideRootError:
            return stop("stamp_blocked", "The program's scratch folder stamp_tmp leads "
                        "outside its own folder; nothing is written there.")
        except OSError as exc:
            return stop("stamp_blocked", "The program's scratch folder could not be made "
                        f"({type(exc).__name__}).")
    try:
        stamped = apply_stamp(original, job.sap_doc, job.sap_payment, rules, work_dir=work_dir)
    except StampError as exc:
        return stop("stamp_failed", f"The stamp could not be made: {exc}.")
    except OSError as exc:
        return stop("stamp_failed", f"The stamp could not be made ({type(exc).__name__}).")
    problems = verify_stamp(original, stamped, expected, rules)
    if problems:
        return stop("stamp_failed", "The stamped copy failed its check: " + "; ".join(problems)
                    + ".")
    if stamped == original:
        return stop("stamp_failed", "The PDF already carries this stamp.")
    if not write:
        return Stamped(job=job, outcome="would_stamp", detail="the stamp checks out"), None

    new_sha = hashlib.sha256(stamped).hexdigest()

    def do() -> dict[str, Any]:
        nonlocal replaced
        replace_pdf(ap_root, job.path, job.sha256, stamped, agent_store.root,
                    retries=rules.replace.retries, wait=rules.replace.wait_seconds)
        replaced = True
        back = read_pdf_file(ap_root, job.path, retries=rules.replace.retries,
                             wait=rules.replace.wait_seconds)
        if hashlib.sha256(back).hexdigest() != new_sha:
            raise StampError("the PDF read back is not the stamped copy")
        if _read(back, rules) != expected:
            raise StampError("the PDF read back does not show the expected stamp")
        return {"after_sha": new_sha}

    try:
        ledger.run(
            action_id, KIND, _params(job), do,
            lambda: _state(ap_root, agent_store, job.path, job.sha256, expected, rules),
        )
    except (LedgerUnavailableError, LedgerCorruptError):
        raise
    except LedgerConflictError:
        return stop("stamp_blocked", "The ledger holds a different action under this PDF's "
                    "id. A person needs to look at the ledger.")
    except ActionBlockedError:
        return stop("stamp_blocked", "What is on disk is neither the PDF as it was nor "
                    "the stamped PDF.")
    except ActionNotVerifiedError:
        replaced = True
        return stop("stamp_blocked", "The PDF was replaced but does not check out.")
    except ChangedError:
        return stop("stamp_changed", "The PDF changed while it was being stamped; it was "
                    "left as it was.")
    except FileBusyError:
        return stop("stamp_busy", "The PDF is locked just now (syncing?). Try again later.")
    except DifferentDriveError:
        return stop("stamp_blocked", "The PDF and the program's folder are on different "
                    "drives; the file is not replaced that way.")
    except Exception as exc:
        return stop("stamp_blocked", f"Stamping stopped ({type(exc).__name__}).")
    return Stamped(job=job, outcome="stamped", detail="stamped and read back"), None


def _superseded(
    p: dict[str, Any], ledger: Ledger, ap_root: Path, settled: Sequence[SettledFile],
    rules: StampRules,
) -> bool:
    """A stopped run's entry that has become obsolete: the PDF at that path now carries the
    stamp the tracker calls for (a corrected number, a payment added, or a person stamped
    it), or the PDF is gone from that path and a newer action has dealt with the same file."""
    path = p["path"]
    try:
        data = read_pdf_file(ap_root, path, retries=1, wait=0)
    except (FileNotFoundError, NotAPdfError):
        return any(
            a.phase == "done" and a.params.get("before_sha") == p["before_sha"]
            for a in ledger.actions(KIND)
        )
    except (FileBusyError, OutsideRootError, OSError):
        return False
    expected = StampInfo(readable=True, sap_doc=p["sap_doc"], sap_payment=p["sap_payment"])
    if _read(data, rules) == expected:
        # It carries the stamp this entry was about, yet it did not check out against the
        # original: the file was changed beyond the stamp. Never closed quietly.
        return False
    return any(s.path.casefold() == path.casefold() for s in settled)


def _recover(
    ap_root: Path, agent_store: LocalFileStore, ledger: Ledger, rules: StampRules,
    settled: Sequence[SettledFile],
) -> list[ForYouItem]:
    """Finish what a stopped run left in the ledger: a PDF that carries its stamp gets its
    entry closed; an entry that has become obsolete is closed as superseded (with a note);
    a PDF that is neither as before nor stamped is reported."""
    found: list[ForYouItem] = []
    for action in ledger.unfinished():
        if action.kind != KIND:
            continue
        p = action.params
        expected = StampInfo(readable=True, sap_doc=p["sap_doc"], sap_payment=p["sap_payment"])
        state = _state(ap_root, agent_store, p["path"], p["before_sha"], expected, rules)
        if state == ABSENT:
            continue  # untouched: the plan makes the job again if it is still due
        if state == UNCLEAR and _superseded(p, ledger, ap_root, settled, rules):
            noted = [False]

            def note(action_id: str = action.action_id, noted: list[bool] = noted) -> dict:
                noted[0] = True
                return {
                    "superseded": action_id,
                    "note": "the PDF now carries the stamp the tracker calls for, or a newer "
                    "action dealt with it; this stopped run's entry is closed",
                }

            ledger.run(f"superseded-{action.action_id}", SUPERSEDED_KIND,
                       {"action": action.action_id}, note,
                       lambda noted=noted: PRESENT if noted[0] else ABSENT)
            state = PRESENT

        def never() -> dict[str, Any]:
            raise AssertionError("recovery must not stamp")

        try:
            ledger.run(action.action_id, KIND, p, never, lambda s=state: s)
        except ActionBlockedError:
            kept = find_backup(agent_store, p["before_sha"]) or "(no kept copy was found)"
            found.append(
                ForYouItem(
                    source="stamp", kind="stamp_blocked", company=None,
                    subject=p["path"].rsplit("/", 1)[-1],
                    text="A stopped run left this PDF neither as it was nor stamped as "
                    f"planned. The untouched original is kept as {kept} in the program's "
                    "folder. A person needs to look at it.",
                    path=p["path"],
                )
            )
    return found


def _count_tmp(agent_store: LocalFileStore) -> int:
    try:
        return sum(1 for p in (agent_store.root / TMP_FOLDER).iterdir() if p.is_file())
    except OSError:
        return 0


def stamp_files(
    plan: StampPlan,
    ap_root: Path,
    agent_store: LocalFileStore,
    ledger: Ledger,
    rules: StampRules,
    write: bool,
) -> StampReport:
    """Carry out the plan's jobs one at a time; each stops at the first thing not right.

    For each job: read the PDF (its sha256 must be the one the plan saw); keep the
    untouched original in the state folder; build the stamped copy (an added revision at
    the end of the file) and check it in memory; ledger intent; replace the PDF in one step
    (``io.stamp_files.replace_pdf``); read it back (same bytes, expected stamp); ledger
    done. A run stopped anywhere is finished or reported by the next one; a PDF is never
    stamped twice.

    ``write=False`` is a trial: it builds and checks in memory (the scratch copy MuPDF
    needs is made in the operating system's temporary folder and cleaned up again) and
    changes nothing in the sandbox or the state folder (no backup, no ledger line).
    """
    results: list[Stamped] = []
    items: list[ForYouItem] = []
    stopped = None
    try:
        if write:
            items.extend(_recover(ap_root, agent_store, ledger, rules, plan.settled))
        for job in plan.jobs:
            result, item = _stamp_one(job, ap_root, agent_store, ledger, rules, write)
            results.append(result)
            if item is not None:
                items.append(item)
    except (LedgerUnavailableError, LedgerCorruptError, LedgerConflictError) as exc:
        stopped = f"the ledger could not be used ({exc}); a person needs to look at it"
    return StampReport(results=tuple(results), items=tuple(items), stopped=stopped, write=write,
                       tmp_files=_count_tmp(agent_store))
