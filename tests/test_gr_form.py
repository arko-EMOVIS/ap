"""The goods-receipt form reader. All values are invented; the helper lays them
out the way PyMuPDF's page text shows the real form (labels first, then their
values, one per line; a long description wraps onto a second line)."""

from __future__ import annotations

import random
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

import pytest

from apagent.gr_form import FormRead, read_form
from apagent.rules import GoodsReceiptFormRules, load_intake

RULES = load_intake().goods_receipt_form
D = Decimal


def money(value: Decimal) -> str:
    return f"{value:,.2f}"


@dataclass
class Row:
    desc: str = "Consulting hours"
    qty: str = "1.00"
    unit: str = "ST"
    price: str = "100.00"
    amount: str = "100.00"
    item: str = "10"
    po: str | None = None  # None = the form's PO


@dataclass
class Spec:
    receipt: str = "5002000001"
    date: str = "23.10.2026"
    po: str = "4500111111"
    supplier: str = "123456"
    company: str = "Emovis Test, Inc."
    vendor: str = "ACME TESTING LLC"
    rows: list[Row] = field(default_factory=lambda: [Row()])
    total: str | None = None  # None = the lines' sum
    currency: str = "USD"
    company_email: str = "AP@EMOVIS.COM"
    eu: bool = False  # rows are in the Quebec number style


def _block(s: Spec, page: int) -> str:
    return (
        "Goods receipt:\nDate:\nNº Order:\nVendor code:\n"
        f"{s.receipt}\n{s.date}\n{s.po}\n{s.supplier}\nPag: {page} / 2\n"
    ).replace("º", "º")


def page1(s: Spec) -> str:
    return (
        f"{s.company}\n1 Example Road\n12345 Testville\nContact person: \n"
        f"Telephone: (555) 000-0000\n{s.company_email}\n"
        f"{s.vendor}\n11-1111111\n9 Vendor Street\n99999 Vendortown, FL\nbilling@vendor.test\n"
        f"Invoice delivery address:\n{s.company}\n1 Example Road,\n12345 Testville\n"
        f"{s.company_email}\n" + _block(s, 1) + " IMPORTANT FOR THE ISSUANCE OF YOUR INVOICE\n"
        "Your invoice shall be sent in PDF format.\n"
    )


def page2(s: Spec) -> str:
    try:
        us = [to_eu(r.amount) if s.eu else r.amount for r in s.rows]
        total_sum = sum((D(a.replace(",", "")) for a in us), D(0))
    except ArithmeticError:  # an invented bad amount: the total is then beside the point
        total_sum = D(0)
    total = s.total if s.total is not None else (to_eu if s.eu else str)(money(total_sum))
    out = (
        f"{s.company}\n1 Example Road\n12345 Testville\nContact person: \n"
        f"Telephone: (555) 000-0000\n{s.company_email}\n"
        + _block(s, 2)
        + "PO./Pos.\nQuantity\nDescription\nUnit price\nAmount\n"
    )
    for r in s.rows:
        out += f"  {r.po or s.po}/{r.item}\n{r.qty} {r.unit}\n{r.desc}\n"
        out += f"{r.price}\n{r.amount} {s.currency}\n"
    return out + f"Total amount to be invoiced\n{total} {s.currency}\n"


def pages(s: Spec | None = None) -> list[str]:
    s = s or Spec()
    return [page1(s), page2(s)]


INVOICE_PAGE = (
    "INVOICE 1001\nAcme Testing LLC\nBill to: Emovis Test, Inc.\nPO 4500111111\n"
    "Please quote the goods receipt number. Total amount to be invoiced: see below.\n"
    "Total 100.00 USD\n"
)


def read(texts: list[str], rules: GoodsReceiptFormRules = RULES) -> FormRead:
    return read_form(texts, rules)


def refused(texts: list[str], word: str) -> FormRead:
    res = read(texts)
    assert res.state == "not_read", res
    assert res.form is None
    assert any(word.lower() in p.lower() for p in res.problems), res.problems
    return res


def test_plain_one_line_form():
    res = read(pages())
    assert res.state == "read" and res.problems == () and res.notes == ()
    f = res.form
    assert f is not None
    assert (f.receipt_number, f.po_number, f.supplier_id) == ("5002000001", "4500111111", "123456")
    assert f.receipt_date == date(2026, 10, 23)
    assert f.company_name == "Emovis Test, Inc."
    assert f.vendor_name == "ACME TESTING LLC"
    assert f.total == D("100.00") and f.currency == "USD"
    (line,) = f.lines
    assert (line.po_number, line.po_item, line.quantity, line.unit) == (
        "4500111111",
        "10",
        D(1),
        "ST",
    )
    assert line.unit_price == D("100.00") and line.amount == D("100.00")
    assert line.description == "Consulting hours"


def test_several_lines_and_wrapped_description():
    s = Spec(
        rows=[
            Row("Network Admin", "40.00", "ST", "115.76", "4,630.40", "10"),
            Row("LONG VENDOR NAME &\nATM (186827)", "1.00", "ST", "10.00", "10.00", "20"),
            Row("Jr Admin (PT)", "24.00", "ST", "86.82", "2,083.68", "30"),
        ]
    )
    res = read(pages(s))
    assert res.state == "read" and res.notes == ()
    assert res.form is not None
    assert [ln.po_item for ln in res.form.lines] == ["10", "20", "30"]
    assert res.form.lines[1].description == "LONG VENDOR NAME & ATM (186827)"
    assert res.form.total == D("6724.08")


@pytest.mark.parametrize(
    "text, expected",
    [
        ("23.10.2026", date(2026, 10, 23)),
        ("10/23/2026", date(2026, 10, 23)),
        ("03.04.2026", date(2026, 4, 3)),
        ("03/04/2026", date(2026, 3, 4)),
        ("29.02.2028", date(2028, 2, 29)),
    ],
)
def test_both_date_styles(text, expected):
    res = read(pages(Spec(date=text)))
    assert res.form is not None and res.form.receipt_date == expected


@pytest.mark.parametrize(
    "text",
    [
        "13/23/2026",
        "23/10/2026",
        "10.23.2026",
        "31.04.2026",
        "29.02.2027",
        "2026-10-23",
        "23-10-2026",
        "23.10.26",
        "23 Oct 2026",
        "",
        "00.10.2026",
    ],
)
def test_date_not_certain_is_refused(text):
    res = read(pages(Spec(date=text)))
    assert res.state == "not_read"
    assert any("date" in p for p in res.problems)


@pytest.mark.parametrize(
    "qty, price, amount, total",
    [
        ("1.00", "9,000.00", "9,000.00", "9,000.00"),
        ("11,316.26", "1.00", "11,316.26", "11,316.26"),
        ("1,234,567.00", "1.00", "1,234,567.00", "1,234,567.00"),
        ("0.50", "10.00", "5.00", "5.00"),
        ("1.00", "999.99", "999.99", "999.99"),
        ("1.00", "-5.00", "-5.00", "-5.00"),  # a cancellation
    ],
)
def test_number_formats_read(qty, price, amount, total):
    res = read(pages(Spec(rows=[Row(qty=qty, price=price, amount=amount)], total=total)))
    assert res.state == "read", res.problems
    assert res.form is not None
    line = res.form.lines[0]
    assert line.quantity == D(qty.replace(",", ""))
    assert line.unit_price == D(price.replace(",", ""))
    assert line.amount == D(amount.replace(",", ""))
    assert isinstance(line.amount, Decimal)
    assert res.form.total == D(total.replace(",", ""))


def to_eu(text: str) -> str:
    return text.translate(str.maketrans(",.", ".,"))


def eu_spec(s: Spec) -> Spec:
    """The Quebec printing: 3.482,83 and 1,00 (the total follows the lines)."""
    for r in s.rows:
        r.qty, r.price, r.amount = to_eu(r.qty), to_eu(r.price), to_eu(r.amount)
    s.eu = True
    return s


def test_quebec_number_style_is_read():
    s = Spec(
        currency="CAD",
        rows=[Row("Annual maintenance services on\nCA25", "1.00", "ST", "3,482.83", "3,482.83")],
    )
    eu_spec(s)
    res = read(pages(s))
    assert res.state == "read", res.problems
    assert res.form is not None
    assert res.form.total == D("3482.83") and res.form.currency == "CAD"
    assert res.form.lines[0].quantity == D("1.00")
    assert res.form.lines[0].unit_price == D("3482.83")


@pytest.mark.parametrize("plain", ["1234,56", "0,50", "999.999,99", "12,00"])
def test_quebec_style_plain_and_grouped(plain):
    s = Spec(rows=[Row(qty="1,00", price=plain, amount=plain)], total=plain, currency="CAD")
    res = read(pages(s))
    assert res.state == "read", res.problems
    assert res.form is not None and res.form.total == D(plain.replace(".", "").replace(",", "."))


def test_mixed_number_styles_in_one_form_are_refused():
    s = Spec(rows=[Row(qty="1,00", price="100.00", amount="100.00")])
    res = read(pages(s))
    assert res.state == "not_read" and any("two different styles" in p for p in res.problems)
    s = Spec(rows=[Row(price="100,00", amount="100.00")])
    assert read(pages(s)).state == "not_read"


@pytest.mark.parametrize(
    "bad",
    [
        "1.234",
        "1,234",
        "1,23.45",
        "12,34.56",
        "1.5",
        "1,5",
        "1.000",
        "1,2345.00",
        "1.234.567",
        "1.00.00",
        "5.00-",
        "1 234.56",
        "€5.00",
        "5.00e2",
        "1.234,5",
        "1,234.5",
        "1.23,45",
    ],
)
@pytest.mark.parametrize("where", ["qty", "price", "amount", "total"])
def test_ambiguous_or_odd_numbers_are_refused(bad, where):
    row = Row()
    s = Spec(rows=[row])
    if where == "qty":
        row.qty = bad
    elif where == "price":
        row.price = bad
    elif where == "amount":
        row.amount = bad
    else:
        s.total = bad
    res = read(pages(s))
    assert res.state == "not_read" and res.form is None and res.problems


def test_quantity_times_price_off_is_a_note_not_a_failure():
    # a fractional quantity of a whole-amount line (Decisions 16)
    s = Spec(rows=[Row("Whole amount line", "0.987", "ST", "1,000.00", "987.00")])
    # three decimals are refused, so the printed form shows two:
    s.rows[0].qty = "0.99"
    s.rows[0].amount = "987.00"
    res = read(pages(s))
    assert res.state == "read"
    assert len(res.notes) == 1 and "line 1" in res.notes[0] and "987.00" in res.notes[0]


def test_quantity_times_price_within_a_cent_has_no_note():
    s = Spec(rows=[Row("x", "3.00", "ST", "3.33", "9.99")])
    assert read(pages(s)).notes == ()
    s = Spec(rows=[Row("x", "3.00", "ST", "3.33", "10.00")])
    res = read(pages(s))
    assert res.state == "read" and res.notes == ()  # 9.99 vs 10.00: one cent


def test_lines_not_adding_to_total_are_refused():
    res = read(
        pages(Spec(rows=[Row(amount="100.00"), Row(amount="50.00", item="20")], total="150.01"))
    )
    assert res.state == "not_read"
    assert "add up" in res.problems[0]
    assert read(pages(Spec(total="100.00"))).state == "read"


def test_missing_anchor_phrases():
    text = pages()
    text[1] = text[1].replace("Total amount to be invoiced", "Total")
    refused(text, "Total amount to be invoiced")
    refused([t.replace("Goods receipt", "Receipt") for t in pages()], "Goods receipt")


@pytest.mark.parametrize(
    "mutate, word",
    [
        (lambda s: setattr(s, "po", "4400111111"), "PO number"),
        (lambda s: setattr(s, "po", "450011111"), "PO number"),
        (lambda s: setattr(s, "po", "45001111111"), "PO number"),
        (lambda s: setattr(s, "po", ""), "PO number"),
        (lambda s: setattr(s, "supplier", "ABC"), "vendor code"),
        (lambda s: setattr(s, "supplier", ""), "vendor code"),
        (lambda s: setattr(s, "receipt", "50020000"), "receipt number"),
        (lambda s: setattr(s, "receipt", "50020000AB"), "receipt number"),
        (lambda s: setattr(s, "currency", "US"), "total amount with its currency"),
        (lambda s: setattr(s, "currency", "usd"), "total amount with its currency"),
    ],
)
def test_malformed_header_values_name_what_is_wrong(mutate, word):
    s = Spec()
    mutate(s)
    res = read(pages(s))
    assert res.state == "not_read" and res.form is None
    assert any(word in p for p in res.problems), res.problems


def test_missing_values_after_labels():
    p1, p2 = pages()
    short = p1.replace("5002000001\n23.10.2026\n4500111111\n123456\n", "")
    res = read([short, p2])
    assert res.state == "not_read" and res.problems


def test_vendor_and_company_names_missing():
    p1, p2 = pages()
    res = read([p1.replace("ACME TESTING LLC\n", "").replace("11-1111111\n", "ACME\n", 1), p2])
    # the vendor line is simply the next one after the email: a missing name cannot be told from
    # a changed layout only when something else stands there, so check the name that was read
    assert res.state == "read" and res.form is not None and res.form.vendor_name == "ACME"
    res = read([p1.replace("Telephone: (555) 000-0000\n", ""), p2])
    assert res.state == "not_read" and any("vendor" in p for p in res.problems)
    res = read([p1.replace("Emovis Test, Inc.\n", "", 1), p2])
    assert res.state == "not_read"


def test_pages_must_agree():
    s = Spec()
    other = Spec(receipt="5002000002")
    res = read([page1(s), page2(other)])
    assert res.state == "not_read" and any("differ between" in p for p in res.problems)
    res = read([page1(s), page2(Spec(po="4500222222"))])
    assert res.state == "not_read"


def test_line_po_different_from_header_po_is_refused():
    s = Spec(rows=[Row(), Row(item="20", po="4500999999")])
    res = read(pages(s))
    assert res.state == "not_read"
    assert any("line 2" in p and "differs" in p for p in res.problems)


def test_form_after_an_invoice_in_one_pdf():
    res = read([INVOICE_PAGE, INVOICE_PAGE, *pages()])
    assert res.state == "read"
    assert res.form is not None and res.form.receipt_number == "5002000001"
    assert any("pages 3-4 of 4" in n for n in res.notes)
    res = read([*pages(), INVOICE_PAGE])
    assert res.state == "read" and any("pages 1-2 of 3" in n for n in res.notes)


def test_two_forms_in_one_pdf():
    refused([*pages(), *pages(Spec(receipt="5002000009"))], "more than one")
    refused([*pages(), *pages()], "more than one")


def test_pages_that_cannot_be_told_apart_or_do_not_follow():
    p1, p2 = pages()
    refused([p1, INVOICE_PAGE, p2], "follow")
    refused([p2, p1], "follow")
    refused([p1], "lacks")
    refused([p1, INVOICE_PAGE], "second page")
    refused([p2], "first page")
    refused([p1, p1, INVOICE_PAGE], "more than one")


def test_empty_or_textless():
    assert read([]).state == "not_read"
    res = read(["", "  \n"])
    assert res.state == "not_read" and "no text" in res.problems[0]


def test_text_that_only_mentions_the_phrases_is_not_the_form():
    refused([INVOICE_PAGE], "first page")
    refused([INVOICE_PAGE, "Goods receipt:\nTotal amount to be invoiced\n1.00 USD\n"], "first page")


def test_text_after_the_total_is_refused():
    p1, p2 = pages()
    refused([p1, p2 + "Some extra footer\n"], "after the total")


def test_label_spelling_quirks_are_tolerated():
    p1, p2 = pages()
    # no-break spaces, the masculine ordinal "o" read as plain "o", other case
    quirky = [
        t.replace("Nº Order:", "No Order:").replace("Vendor code:", "VENDOR  CODE:")
        for t in (p1, p2)
    ]
    quirky = [t.replace("Goods receipt:", "goods receipt:") for t in quirky]
    res = read(quirky)
    assert res.state == "read", res.problems
    nb = [t.replace("123456", "123456 ").replace("USD", "USD ") for t in (p1, p2)]
    assert read(nb).state == "read"


def test_wrong_rules_object_validation():
    base = RULES.model_dump()
    with pytest.raises(ValueError):
        GoodsReceiptFormRules.model_validate({**base, "date_styles": {".": "ymd"}})
    with pytest.raises(ValueError):
        GoodsReceiptFormRules.model_validate({**base, "date_styles": {"ab": "dmy"}})
    with pytest.raises(ValueError):
        GoodsReceiptFormRules.model_validate({**base, "date_styles": {}})
    with pytest.raises(ValueError):
        GoodsReceiptFormRules.model_validate({**base, "po_pattern": "(["})
    with pytest.raises(ValueError):
        GoodsReceiptFormRules.model_validate({**base, "total_label": " "})
    with pytest.raises(ValueError):
        GoodsReceiptFormRules.model_validate({**base, "table_headers": ["x"]})
    with pytest.raises(ValueError):
        GoodsReceiptFormRules.model_validate({**base, "mystery": 1})
    only_phrases = GoodsReceiptFormRules.model_validate({"phrases": ["a"]})
    assert only_phrases.date_styles == {".": "dmy", "/": "mdy"}


def test_real_rules_file_has_the_form_labels():
    assert RULES.po_label == "Nº Order:"
    assert RULES.date_styles == {".": "dmy", "/": "mdy"}


def test_the_date_rule_comes_from_the_rules():
    flipped = GoodsReceiptFormRules.model_validate(
        {**RULES.model_dump(), "date_styles": {".": "mdy"}}
    )
    res = read(pages(Spec(date="10.23.2026")), flipped)
    assert res.form is not None and res.form.receipt_date == date(2026, 10, 23)
    assert read(pages(Spec(date="10/23/2026")), flipped).state == "not_read"


def _random_spec(rng: random.Random) -> tuple[Spec, list[Row]]:
    n = rng.randint(1, 6)
    po = "45" + "".join(rng.choice("0123456789") for _ in range(8))
    rows = []
    for i in range(n):
        qty = D(rng.randint(1, 5_000_000)) / 100
        price = D(rng.randint(1, 5_000_000)) / 100
        amount = (qty * price).quantize(D("0.01"))
        if rng.random() < 0.2:
            amount = -amount
        desc = rng.choice(["Hours", "Taxes", "Shipping", "Monthly Charge", 'Dell Pro 24" Monitor'])
        if rng.random() < 0.3:
            desc += "\nsecond line (7)"
        rows.append(
            Row(
                desc,
                money(qty),
                rng.choice(["ST", "EA", "H"]),
                money(price),
                money(amount),
                str((i + 1) * 10),
            )
        )
    day = date(2026, rng.randint(1, 12), rng.randint(1, 28))
    text_date = day.strftime("%d.%m.%Y") if rng.random() < 0.5 else day.strftime("%m/%d/%Y")
    spec = Spec(
        receipt="5" + "".join(rng.choice("0123456789") for _ in range(9)),
        date=text_date,
        po=po,
        supplier=str(rng.randint(1, 999999)),
        company=rng.choice(["Emovis Test, Inc.", "emovis technologie Québec, Inc"]),
        vendor=rng.choice(["ACME TESTING LLC", "Vendor & Sons, P.A."]),
        rows=rows,
        currency=rng.choice(["USD", "CAD", "EUR"]),
        company_email=rng.choice(["AP@EMOVIS.COM", "PURCHASING.PR@EMOVIS-PR.COM"]),
    )
    if rng.random() < 0.3:
        eu_spec(spec)
    return spec, rows


def _value(text: str, eu: bool) -> Decimal:
    return D((to_eu(text) if eu else text).replace(",", ""))


def test_property_what_goes_in_comes_out():
    rng = random.Random(20261115)
    for _ in range(300):
        spec, rows = _random_spec(rng)
        prefix = [INVOICE_PAGE] * rng.randint(0, 2)
        res = read([*prefix, *pages(spec)])
        assert res.state == "read", (res.problems, spec)
        f = res.form
        assert f is not None
        assert f.receipt_number == spec.receipt and f.po_number == spec.po
        assert f.supplier_id == spec.supplier and f.currency == spec.currency
        assert f.company_name == spec.company and f.vendor_name == spec.vendor
        assert f.receipt_date.strftime("%d.%m.%Y" if "." in spec.date else "%m/%d/%Y") == spec.date
        assert len(f.lines) == len(rows)
        for got, put in zip(f.lines, rows, strict=True):
            assert got.po_item == put.item and got.unit == put.unit

            assert got.quantity == _value(put.qty, spec.eu)
            assert got.unit_price == _value(put.price, spec.eu)
            assert got.amount == _value(put.amount, spec.eu)
            assert got.description == " ".join(put.desc.split("\n"))
        assert f.total == sum((ln.amount for ln in f.lines), D(0))


# ---- review findings: wrong values that used to read -------------------------------------------


@pytest.mark.parametrize("digit", ["\u00b2", "\u2461", "\uff12", "\u2082", "\u0662"])
@pytest.mark.parametrize(
    "where", ["qty", "price", "amount", "total", "po", "receipt", "supplier", "date"]
)
def test_look_alike_digits_are_refused(digit, where):
    s = Spec(rows=[Row(qty="1.00", price="10.00", amount="10.00")])
    if where == "qty":
        s.rows[0].qty = f"1{digit}.00"
    elif where == "price":
        s.rows[0].price = f"1{digit}.00"
    elif where == "amount":
        s.rows[0].amount = f"1{digit}.00"
    elif where == "total":
        s.total = f"1{digit}.00"
    elif where == "po":
        s.po = f"450011111{digit}"
    elif where == "receipt":
        s.receipt = f"500200000{digit}"
    elif where == "supplier":
        s.supplier = f"12345{digit}"
    else:
        s.date = f"2{digit}.10.2026"
    res = read(pages(s))
    assert res.state == "not_read" and res.form is None


def test_look_alike_currency_letters_and_unit_are_refused():
    assert read(pages(Spec(currency="US\uff24"))).state == "not_read"
    assert read(pages(Spec(rows=[Row(unit="S\uff34")]))).state == "not_read"


def test_swallowed_row_is_refused():
    p1 = page1(Spec())
    s = Spec(
        rows=[
            Row("A", "1.00", "ST", "0.00", "0.00", "10"),
            Row("B", "1.00", "ST", "70.00", "70.00", "20"),
        ]
    )
    ok = read([p1, page2(s)])
    assert ok.state == "read" and ok.form is not None and len(ok.form.lines) == 2
    text = page2(s).replace("  4500111111/20\n", "")
    res = read([p1, text])
    assert res.state == "not_read", res
    s3 = Spec(
        rows=[
            Row("A", "1.00", "ST", "50.00", "50.00", "10"),
            Row("B", "1.00", "ST", "-50.00", "-50.00", "20"),
            Row("C", "1.00", "ST", "70.00", "70.00", "30"),
        ]
    )
    text = page2(s3).replace("  4500111111/20\n", "").replace("  4500111111/30\n", "")
    assert read([p1, text]).state == "not_read"


@pytest.mark.parametrize("line", ["70.00 USD", "70,00 USD", "1.00 ST", "1,00 EA", "3.482,83 USD"])
def test_description_line_that_looks_like_a_quantity_or_amount_is_refused(line):
    res = read(pages(Spec(rows=[Row(desc=f"Service\n{line}")])))
    assert res.state == "not_read"
    assert any("description" in p for p in res.problems), res.problems


@pytest.mark.parametrize("bare", ["12.00", "12,00", "1,234.56"])
def test_description_ending_in_a_bare_number_is_refused(bare):
    res = read(pages(Spec(rows=[Row(desc=f"Service\n{bare}")])))
    assert res.state == "not_read"
    assert any("description" in p for p in res.problems), res.problems


def test_description_with_numbers_inside_text_is_fine():
    res = read(pages(Spec(rows=[Row(desc="Dell 24in 1.00 ST kit\nModel 12.00 rev")])))
    assert res.state == "read", res.problems


def test_vendor_name_needs_the_company_email_line_right_after_telephone():
    p1, p2 = pages()
    lines = p1.split("\n")
    # email line missing: the vendor's own lines follow Telephone
    no_email = p1.replace(
        "AP@EMOVIS.COM\nACME TESTING LLC\n", "Fax 555-1234\nACME TESTING LLC\n", 1
    )
    res = read([no_email, p2])
    assert res.state == "not_read" and any("vendor" in p for p in res.problems)
    assert lines  # keep the original untouched
    spaced = p1.replace("AP@EMOVIS.COM\nACME", "AP @EMOVIS.COM\nACME", 1)
    res = read([spaced, p2])
    assert res.state == "not_read" and any("vendor" in p for p in res.problems)
    dropped = p1.replace("AP@EMOVIS.COM\nACME TESTING LLC\n", "ACME TESTING LLC\n", 1)
    res = read([dropped, p2])
    assert res.state == "not_read" and any("vendor" in p for p in res.problems)


def test_vendor_name_without_letters_is_refused():
    p1, p2 = pages()
    no_name = p1.replace("ACME TESTING LLC\n", "", 1)  # the tax ID would be taken as the name
    res = read([no_name, p2])
    assert res.state == "not_read" and any("vendor name" in p for p in res.problems)


def test_negative_zero_is_stored_as_zero():
    s = Spec(
        rows=[
            Row("A", "1.00", "ST", "-0.00", "-0.00", "10"),
            Row("B", "1.00", "ST", "5.00", "5.00", "20"),
        ]
    )
    res = read(pages(s))
    assert res.state == "read" and res.form is not None
    assert str(res.form.lines[0].amount) == "0.00" and str(res.form.lines[0].unit_price) == "0.00"
    assert res.form.total == D("5.00")
    one = read(
        pages(Spec(rows=[Row("A", "1,00", "ST", "0,00", "-0,00", "10")], currency="USD", eu=True))
    )
    assert one.state == "read" and one.form is not None
    assert str(one.form.total) == "0.00" and str(one.form.lines[0].amount) == "0.00"
