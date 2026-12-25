"""Small real PDFs that look like different vendors' invoices."""

from __future__ import annotations

from pathlib import Path

import pymupdf

from ap import fillsign
from ap.demo.model import VENDORS, PdfSpec, World, money_text, r2

PAGE = (612, 792)
INKS = [(0.10, 0.23, 0.42), (0.38, 0.09, 0.16), (0.07, 0.31, 0.24), (0.24, 0.17, 0.39),
        (0.13, 0.13, 0.13), (0.47, 0.27, 0.05), (0.05, 0.33, 0.42)]
GREY = (0.45, 0.45, 0.45)
NOTE = "Made-up document for the AP demo. Not a real invoice."
ACCOUNTS_PER_PAGE = 3


def _text(page, x: float, y: float, text: str, size: float = 10, color=(0, 0, 0),
          bold: bool = False, right: bool = False) -> None:
    font = "hebo" if bold else "helv"
    if right:
        x -= pymupdf.get_text_length(text, fontname=font, fontsize=size)
    page.insert_text((x, y), text, fontname=font, fontsize=size, color=color)


def _title(spec: PdfSpec) -> str:
    return "CREDIT MEMO" if spec.row.amount < 0 else "INVOICE"


def _header(page, spec: PdfSpec, style: int, ink) -> float:
    r = spec.row
    day = spec.dated or f"{r.invoice_date:%B} {r.invoice_date.day}, {r.invoice_date.year}"
    facts = [f"Invoice Number: {r.number}", f"Invoice Date: {day}", f"Currency: {r.currency}"]
    address = f"{100 + VENDORS.get(spec.vendor, 0) % 800} Sample Way, Exampleville"
    if style == 0:  # letterhead left, facts right
        _text(page, 54, 70, spec.vendor, 19, ink, bold=True)
        _text(page, 54, 86, address, 9, GREY)
        _text(page, 558, 70, _title(spec), 16, ink, bold=True, right=True)
        for i, line in enumerate(facts):
            _text(page, 558, 90 + 14 * i, line, 10, right=True)
        page.draw_line((54, 138), (558, 138), color=ink, width=1.5)
        return 164
    if style == 1:  # a coloured band
        page.draw_rect(pymupdf.Rect(0, 0, 612, 96), color=ink, fill=ink)
        _text(page, 54, 52, spec.vendor, 20, (1, 1, 1), bold=True)
        _text(page, 54, 72, address, 9, (0.85, 0.85, 0.85))
        _text(page, 558, 58, _title(spec), 15, (1, 1, 1), bold=True, right=True)
        for i, line in enumerate(facts):
            _text(page, 54, 124 + 14 * i, line, 10)
        return 184
    if style == 2:  # centred
        width = pymupdf.get_text_length(spec.vendor, fontname="hebo", fontsize=18)
        _text(page, 306 - width / 2, 64, spec.vendor, 18, ink, bold=True)
        width = pymupdf.get_text_length(address, fontname="helv", fontsize=9)
        _text(page, 306 - width / 2, 80, address, 9, GREY)
        page.draw_line((180, 92), (432, 92), color=ink, width=0.8)
        _text(page, 54, 124, _title(spec), 13, ink, bold=True)
        for i, line in enumerate(facts):
            _text(page, 54, 142 + 14 * i, line, 10)
        return 204
    page.draw_rect(pymupdf.Rect(0, 0, 14, 792), color=ink, fill=ink)  # a side bar
    _text(page, 54, 62, _title(spec), 24, ink, bold=True)
    _text(page, 558, 56, spec.vendor, 13, bold=True, right=True)
    _text(page, 558, 72, address, 9, GREY, right=True)
    for i, line in enumerate(facts):
        _text(page, 54, 92 + 14 * i, line, 10)
    return 164


def _items(spec: PdfSpec) -> list[tuple[str, float]]:
    r = spec.row
    taxes = [(n, v) for n, v in (("Sales tax", r.tax), ("GST 5%", r.gst), ("QST 9.975%", r.qst))
             if v]
    net = r2(r.amount - sum(v for _, v in taxes))
    what = r.description or "Goods and services"
    if net > 900:
        first = r2(net * 0.7)
        lines = [(what, first), ("Handling and delivery", r2(net - first))]
    else:
        lines = [(what, net)]
    return lines + taxes


def _body(page, spec: PdfSpec, top: float, ink) -> None:
    r = spec.row
    _text(page, 54, top, "Bill To", 9, GREY, bold=True)
    _text(page, 54, top + 14, "Emovis (demo data)", 10)
    _text(page, 54, top + 27, "1 Demonstration Avenue, Exampleville", 10)
    if spec.printed_po:
        _text(page, 340, top, "Your Purchase Order", 9, GREY, bold=True)
        _text(page, 340, top + 14, spec.printed_po, 11, bold=True)
    y = top + 62
    _text(page, 54, y, "Description", 9, ink, bold=True)
    _text(page, 558, y, "Amount", 9, ink, bold=True, right=True)
    page.draw_line((54, y + 8), (558, y + 8), color=ink, width=0.8)
    y += 26
    for label, amount in _items(spec):
        _text(page, 54, y, label[:70])
        _text(page, 558, y, f"{amount:,.2f}", right=True)
        y += 18
    page.draw_line((340, y), (558, y), color=ink, width=0.8)
    _text(page, 340, y + 20, "Total due", 12, bold=True)
    _text(page, 558, y + 20, money_text(r.amount, r.currency), 12, bold=True, right=True)


def _footer(page, number: int, total: int) -> None:
    _text(page, 54, 752, NOTE, 8, GREY)
    _text(page, 558, 752, f"Page {number} of {total}", 8, GREY, right=True)


def _cloud(doc, spec: PdfSpec, ink) -> None:
    r = spec.row
    first = doc[0]
    sign = "-" if r.amount < 0 else ""
    _text(first, 54, 470, f"Total for this invoice    {sign}USD {abs(r.amount):,.2f}", 12,
          bold=True)
    month = r.invoice_date.replace(day=1)
    end = r.invoice_date.fromordinal(month.toordinal() - 1)
    _text(first, 54, 492, f"Charges for the billing period {end:%B} 1 - {end:%B} {end.day}, "
                          f"{end.year}", 10)
    if r.amount < 0:
        _text(first, 340, 124, "Credit Memo", 12, ink, bold=True)
    if spec.original:
        _text(first, 54, 510, f"Original Invoice Number: {spec.original}", 10)
    for i, (name, account, amount) in enumerate(spec.accounts):
        page = doc[1 + i // ACCOUNTS_PER_PAGE]
        y = 130 + 120 * (i % ACCOUNTS_PER_PAGE)
        sign = "-" if amount < 0 else ""
        _text(page, 54, y, f"{name} ({account})    {sign}USD {abs(amount):,.2f}", 11, bold=True)
        for k, (label, part) in enumerate((("Compute", 0.6), ("Storage", 0.3), ("Transfer", 0.1))):
            _text(page, 72, y + 20 + 15 * k, f"{label}: {amount * part:,.2f}", 9, GREY)
    for n in range(1, doc.page_count):
        _text(doc[n], 54, 80, "Activity By Account", 14, ink, bold=True)


def _detail(page, spec: PdfSpec, number: int, ink, items: list[dict]) -> None:
    mine = next((i for i in items if i["page"] == number), None)
    if mine:
        _text(page, 54, 80, "Time Sheet", 14, ink, bold=True)
        _text(page, 54, 110, mine["item"], 11, bold=True)
        _text(page, 558, 110, f"{mine['amount']:,.2f}", 11, right=True)
        _text(page, 54, 130, f"Purchase order {mine['ref']}", 10, GREY)
        y = 170
        for day in ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday"):
            _text(page, 72, y, f"{day}: advisory work", 10)
            y += 17
        return
    _text(page, 54, 80, f"Supporting Detail, sheet {number - 1}", 14, ink, bold=True)
    y = 116
    for k in range(1, 15):
        _text(page, 54, y, f"Reference item {number}.{k:02d}", 10)
        _text(page, 558, y, "Included", 10, GREY, right=True)
        y += 18


def render(spec: PdfSpec, items: list[dict]) -> pymupdf.Document:
    seed = sum(map(ord, spec.vendor))
    ink = INKS[seed % len(INKS)]
    doc = pymupdf.open()
    pages = spec.pages
    if spec.accounts:
        pages = max(pages, 2 + (len(spec.accounts) - 1) // ACCOUNTS_PER_PAGE)
    for n in range(1, pages + 1):
        page = doc.new_page(width=PAGE[0], height=PAGE[1])
        if n == 1:
            _body(page, spec, _header(page, spec, seed % 4, ink), ink)
        else:
            _text(page, 558, 44, f"{spec.vendor}  {spec.row.number}", 9, GREY, right=True)
            if not spec.accounts:
                _detail(page, spec, n, ink, items)
        _footer(page, n, pages)
    if spec.accounts:
        _cloud(doc, spec, ink)
    doc.set_metadata({"title": f"{spec.vendor} {spec.row.number}", "producer": "AP demo",
                      "creationDate": "", "modDate": ""})
    return doc


def write_pdfs(w: World, root: Path, folder_of) -> None:
    """``folder_of(spec)`` gives the folder a PDF goes in."""
    items = w.state.get("invoice_items", {})
    recorded = 0
    for spec in w.pdfs + w.extra_pdfs:
        folder = folder_of(root, spec)
        folder.mkdir(parents=True, exist_ok=True)
        doc = render(spec, items.get(str(spec.row.number), []))
        path = folder / f"{spec.name}.pdf"
        doc.save(path, deflate=True, no_new_id=True)
        doc.close()
        if spec.stage == "awaiting":  # recorded: its number is on it, its payment's is not
            recorded += 1
            path.write_bytes(
                fillsign.write(path.read_bytes(), (f"{5599100000 + recorded}", ""), folder)
            )
