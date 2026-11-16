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
import importlib.util
import re
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

from apagent.filing import ExistingFile
from apagent.io.files import FileBusyError, LocalFileStore, OutsideRootError
from apagent.io.stamp_files import (
    ChangedError,
    DifferentDriveError,
    NotAPdfError,
    read_pdf_file,
    replace_pdf,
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
    """The PDF, or None when it cannot be opened, is protected, is empty or had to be
    repaired (a cut-off or damaged file is never stamped)."""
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
            and not doc.is_encrypted
            and doc.page_count >= 1
            and not doc.is_repaired
        )
    except Exception:
        ok = False
    if not ok:
        doc.close()
        return None
    return doc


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
                    out.append(_Ch(ch["c"], r.x0, r.y0, r.x1, r.y1, o.x, o.y))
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
                    chars.append(_Ch(ch["c"], r.x0, r.y0, r.x1, r.y1, o.x, o.y))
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
    """True when the PDF has a digital signature or a signature field. Such a file is
    never rewritten (that would break the signature). When it cannot be told: True."""
    import pymupdf

    doc = _open(data)
    if doc is None:
        return False
    try:
        kind, value = doc.xref_get_key(doc.pdf_catalog(), "AcroForm/SigFlags")
        if kind != "null" and value.strip() not in ("0", ""):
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


def _font(rules: StampRules) -> tuple[str, str | None]:
    """(font name, font file or None): Arial when its file is there and the font tools
    that embed only the few letters used are installed; else the built-in Helvetica
    (the same letter widths, nothing embedded)."""
    if importlib.util.find_spec("fontTools") is not None:
        for name in rules.font.files:
            if Path(name).is_file():
                return "arial", name
    return rules.font.fallback, None


def _text_length(text: str, rules: StampRules) -> float:
    import pymupdf

    name, file = _font(rules)
    font = pymupdf.Font(fontfile=file) if file else pymupdf.Font(fontname=name)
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


def _find_spot(page, width: float, n_lines: int, rules: StampRules) -> tuple[float, float] | None:
    """(x, first baseline) of the first clear place: the layout's corner, else as HIGH as
    possible and then as far LEFT as possible, no lower than the layout allows. A place is
    clear when nothing is drawn in the stamp's box on the page as it looks (text, pictures,
    lines, annotations)."""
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

    def clear(box) -> bool:
        if box.x0 < 0 or box.y0 < 0 or box.x1 > w or box.y1 > h:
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
    """Print ``text`` with its baseline at the visible point (x, y), upright as seen."""
    import pymupdf

    name, file = _font(rules)
    kwargs: dict[str, Any] = {"fontfile": file} if file else {}
    page.insert_text(
        pymupdf.Point(x, y) * page.derotation_matrix,
        text,
        fontsize=rules.layout.font_size,
        fontname=name,
        color=rules.layout.color,
        rotate=page.rotation,
        **kwargs,
    )


def apply_stamp(data: bytes, sap_doc: str, sap_payment: str | None, rules: StampRules) -> bytes:
    """New PDF bytes with the stamp on page 1. Pure: nothing is written anywhere.

    * no stamp yet: "SAP <doc>" and below it a blank "SAP " (or "SAP <payment>" when a
      payment number is given too: both lines in one go);
    * the invoice stamp is there and a payment number is given: the number is printed
      after the blank "SAP ";
    * the same numbers are already there: the very same bytes come back.

    Raises ``StampError`` when it cannot be done safely: a number on the PDF is
    different (it is never replaced), the stamp is not as expected, or there is no clear
    place. Nothing but the stamp is added; nothing already on the page is changed.
    """
    _check_shapes(sap_doc, sap_payment, rules)
    doc = _open(data)
    if doc is None:
        raise StampError("the PDF cannot be opened (damaged, protected or empty)")
    try:
        page = doc[0]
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
            _write_text(page, spot[0], spot[1], first, rules)
            _write_text(page, spot[0], spot[1] + rules.layout.line_height, second, rules)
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
            _write_text(page, ln.ox + _text_length(ln.raw.rstrip() + " ", rules), ln.oy,
                        sap_payment, rules)
        if _font(rules)[1] is not None:
            doc.subset_fonts()
        return doc.tobytes(garbage=0, clean=False)
    except StampError:
        raise
    except Exception as exc:
        raise StampError(f"the stamp could not be made ({type(exc).__name__})") from exc
    finally:
        doc.close()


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
    try:
        return tuple(_verify(old, new, expected, rules))
    except Exception as exc:  # a check that cannot run is a failed check
        return (f"the stamped PDF could not be checked ({type(exc).__name__})",)
    finally:
        old.close()
        new.close()


def _verify(old, new, expected: StampInfo, rules: StampRules) -> list[str]:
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


def seen_file(path: str, data: bytes) -> SeenFile:
    return SeenFile(
        path=path,
        sha256=hashlib.sha256(data).hexdigest(),
        stamp=read_stamp(data),
        signed=is_signed(data),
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


class StampPlan(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    jobs: tuple[StampJob, ...] = ()
    items: tuple[ForYouItem, ...] = ()
    already: int = 0  # rows whose PDF already carries the stamp the tracker calls for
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
                 "The PDF is digitally signed; stamping it would break the signature. "
                 "Stamp it by hand if it must be stamped.", file.path)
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
    return StampPlan(jobs=tuple(jobs), items=tuple(items), already=already,
                     not_applicable=legacy)


# --- carrying it out -----------------------------------------------------------------

KIND = "stamp_pdf"
BACKUP_FOLDER = "stamp_backups"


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


def backup_path(sha256: str) -> str:
    return f"{BACKUP_FOLDER}/{sha256}.pdf"


def stamp_action_id(job: StampJob) -> str:
    where = hashlib.sha256(job.path.casefold().encode("utf-8")).hexdigest()[:8]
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
    kept, nothing else changed); UNCLEAR = anything else, or locked."""
    try:
        data = read_pdf_file(ap_root, path, retries=rules.replace.retries,
                             wait=rules.replace.wait_seconds)
    except (FileNotFoundError, FileBusyError, NotAPdfError, OutsideRootError):
        return UNCLEAR
    if hashlib.sha256(data).hexdigest() == before_sha:
        return ABSENT
    if _read(data, rules) != expected:
        return UNCLEAR
    kept = backup_path(before_sha)
    if agent_store.exists(kept):
        try:
            original = agent_store.read_bytes(kept)
        except FileBusyError:
            return UNCLEAR
        if verify_stamp(original, data, expected, rules):
            return UNCLEAR
    return PRESENT


def _keep_original(agent_store: LocalFileStore, sha256: str, original: bytes) -> str | None:
    """Keep the untouched PDF in the state folder. None when done; else why not."""
    kept = backup_path(sha256)
    try:
        try:
            agent_store.write_new(kept, original)
        except FileExistsError:
            pass
        stored = agent_store.read_bytes(kept)
    except FileBusyError:
        return "the backup copy could not be written just now (locked)"
    except OSError as exc:
        return f"the backup copy could not be written ({type(exc).__name__})"
    if stored != original:
        return f"a different file is already kept as {kept}"
    return None


def _stamp_one(
    job: StampJob,
    ap_root: Path,
    agent_store: LocalFileStore,
    ledger: Ledger,
    rules: StampRules,
    write: bool,
) -> tuple[Stamped, ForYouItem | None]:
    def stop(kind: str, why: str) -> tuple[Stamped, ForYouItem]:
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
    if hashlib.sha256(original).hexdigest() != job.sha256:
        return stop("stamp_changed", "The PDF changed after the list was made. Run it again.")

    if write:
        why = _keep_original(agent_store, job.sha256, original)
        if why:
            return stop("stamp_blocked", why + ".")
    try:
        stamped = apply_stamp(original, job.sap_doc, job.sap_payment, rules)
    except StampError as exc:
        return stop("stamp_failed", f"The stamp could not be made: {exc}.")
    problems = verify_stamp(original, stamped, expected, rules)
    if problems:
        return stop("stamp_failed", "The stamped copy failed its check: " + "; ".join(problems)
                    + ".")
    if stamped == original:
        return stop("stamp_failed", "The PDF already carries this stamp.")
    if not write:
        return Stamped(job=job, outcome="would_stamp", detail="the stamp checks out"), None

    action_id = stamp_action_id(job)
    known = ledger.action(action_id)
    if known is not None and known.phase == "done":
        return stop("stamp_blocked", "The ledger says this PDF was stamped, yet it is as it "
                    "was before. A person needs to look at it.")
    new_sha = hashlib.sha256(stamped).hexdigest()

    def do() -> dict[str, Any]:
        replace_pdf(ap_root, job.path, job.sha256, stamped, agent_store.root,
                    retries=rules.replace.retries, wait=rules.replace.wait_seconds)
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
    except (LedgerUnavailableError, LedgerCorruptError, LedgerConflictError):
        raise
    except ActionBlockedError:
        return stop("stamp_blocked", "What is on disk is neither the PDF as it was nor "
                    f"the stamped PDF. The untouched original is kept as {backup_path(job.sha256)}"
                    " in the program's folder.")
    except ActionNotVerifiedError:
        return stop("stamp_blocked", "The PDF was replaced but does not check out. The "
                    f"untouched original is kept as {backup_path(job.sha256)} in the "
                    "program's folder.")
    except ChangedError:
        return stop("stamp_changed", "The PDF changed while it was being stamped; it was "
                    "left as it was.")
    except FileBusyError:
        return stop("stamp_busy", "The PDF is locked just now (syncing?). Try again later.")
    except DifferentDriveError:
        return stop("stamp_blocked", "The PDF and the program's folder are on different "
                    "drives; the file is not replaced that way.")
    except Exception as exc:
        return stop("stamp_blocked", f"Stamping stopped ({type(exc).__name__}). The untouched "
                    f"original is kept as {backup_path(job.sha256)} in the program's folder.")
    return Stamped(job=job, outcome="stamped", detail="stamped and read back"), None


def _recover(
    ap_root: Path, agent_store: LocalFileStore, ledger: Ledger, rules: StampRules
) -> list[ForYouItem]:
    """Finish what a stopped run left in the ledger: a PDF that carries its stamp gets
    its ledger entry closed; a PDF that is neither as before nor stamped is reported."""
    found: list[ForYouItem] = []
    for action in ledger.unfinished():
        if action.kind != KIND:
            continue
        p = action.params
        expected = StampInfo(readable=True, sap_doc=p["sap_doc"], sap_payment=p["sap_payment"])
        state = _state(ap_root, agent_store, p["path"], p["before_sha"], expected, rules)
        if state == ABSENT:
            continue  # untouched: the plan makes the job again if it is still due

        def never() -> dict[str, Any]:
            raise AssertionError("recovery must not stamp")

        try:
            ledger.run(action.action_id, KIND, p, never, lambda s=state: s)
        except ActionBlockedError:
            found.append(
                ForYouItem(
                    source="stamp", kind="stamp_blocked", company=None,
                    subject=p["path"].rsplit("/", 1)[-1],
                    text="A stopped run left this PDF neither as it was nor stamped as "
                    f"planned. The untouched original is kept as {backup_path(p['before_sha'])}"
                    " in the program's folder. A person needs to look at it.",
                    path=p["path"],
                )
            )
    return found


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
    untouched original in the state folder; build the stamped copy and check it in memory;
    ledger intent; replace the PDF in one step (``io.stamp_files.replace_pdf``); read it
    back (same bytes, expected stamp); ledger done. A run stopped anywhere is finished or
    reported by the next one; a PDF is never stamped twice.

    ``write=False`` is a trial: it builds and checks in memory, and changes nothing
    anywhere (no backup, no ledger line, no file).
    """
    results: list[Stamped] = []
    items: list[ForYouItem] = []
    stopped = None
    try:
        if write:
            items.extend(_recover(ap_root, agent_store, ledger, rules))
        for job in plan.jobs:
            result, item = _stamp_one(job, ap_root, agent_store, ledger, rules, write)
            results.append(result)
            if item is not None:
                items.append(item)
    except (LedgerUnavailableError, LedgerCorruptError, LedgerConflictError) as exc:
        stopped = f"the ledger could not be used ({exc}); a person needs to look at it"
    return StampReport(results=tuple(results), items=tuple(items), stopped=stopped, write=write)
