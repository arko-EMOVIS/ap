"""The export shapes and the M2 rule entries (plan §4.1 #6, #7). Made-up data only."""

from datetime import date
from decimal import Decimal as D

import pytest
from pydantic import ValidationError

from apagent.exports import GrLine, MixedPoError, PoLine, PrConversion, summarize_pos
from apagent.match_rules import Invoice, MatchResult, PrPoCell, PrPoRef
from apagent.rules import load_matching


def po_line(po="4500000001", item="10", **over) -> PoLine:
    base = {
        "company": "1391",
        "po": po,
        "item": item,
        "supplier_id": "100200",
        "delivered": "1000.00",
        "invoiced": "400.00",
        "to_invoice": "600.00",
    }
    return PoLine.model_validate(base | over)


def test_po_summary_adds_up_the_lines():
    lines = [
        po_line(item="10", delivered="4630.40", invoiced="0.00", to_invoice="4630.40"),
        po_line(item="20", delivered="4389.60", invoiced="0.00", to_invoice="4389.60"),
        po_line(item="30", delivered="4389.60", invoiced="0.00", to_invoice="4389.60"),
        po_line(po="4500000002", delivered="50.00", invoiced="50.00", to_invoice="0.00"),
    ]
    pos = summarize_pos(lines)
    assert list(pos) == ["4500000001", "4500000002"]
    ace = pos["4500000001"]
    assert (ace.delivered, ace.invoiced) == (D("13409.60"), D("0.00"))
    assert ace.to_invoice == D("13409.60")
    assert ace.open_gr == D("13409.60")
    assert len(ace.lines) == 3
    assert pos["4500000002"].open_gr == D("0.00")


def test_an_over_invoiced_line_lowers_the_po_total():
    lines = [
        po_line(item="10", delivered="100.00", invoiced="150.00"),
        po_line(item="20", delivered="100.00", invoiced="0.00"),
    ]
    assert summarize_pos(lines)["4500000001"].open_gr == D("50.00")


def test_unknown_amount_to_invoice_on_one_line_makes_the_po_unknown():
    lines = [po_line(item="10"), po_line(item="20", to_invoice=None)]
    assert summarize_pos(lines)["4500000001"].to_invoice is None


@pytest.mark.parametrize(
    "change", [{"company": "1279"}, {"supplier_id": "999"}, {"currency": "CAD"}]
)
def test_lines_of_one_po_must_agree(change):
    with pytest.raises(MixedPoError):
        summarize_pos([po_line(item="10"), po_line(item="20", **change)])


def test_amounts_must_be_exact_text_not_floats():
    with pytest.raises(ValidationError):
        po_line(delivered=1000.5)
    with pytest.raises(ValidationError):
        po_line(delivered="1,000.50")
    with pytest.raises(ValidationError):
        po_line(unknown_column="x")


def test_gr_line_and_pr_conversion():
    gr = GrLine(company="1391", po="4500000001", amount="4389.60", posting_date=date(2026, 11, 2))
    assert gr.amount == D("4389.60") and gr.reference == ""
    waiting = PrConversion(company="1391", pr="2000000001")
    done = PrConversion(company="1391", pr="2000000002", po="4500000009", minor=True)
    assert waiting.po is None and done.po == "4500000009" and done.minor is True


def test_rule_file_holds_the_pr_po_reading_and_the_sharing_order():
    rules = load_matching()
    assert rules.pr_po.po_number == "45[0-9]{8}"
    assert rules.pr_po.pr_number == "20[0-9]{8}"
    assert rules.pr_po.separators == ("/", ",", " - ")
    assert rules.pr_po.not_needed == ("N/A",)
    assert rules.pr_po.none_yet == ("No",)
    assert rules.sharing.oldest_first == ("invoice_date", "date_received", "invoice_number")
    assert rules.shortlist.max_candidates == 8


def test_match_shapes_refuse_floats_and_unknown_fields():
    inv = Invoice(
        key="r1", company="1391", vendor_id="100200", invoice_number="INV-1",
        invoice_date=date(2026, 11, 1), date_received=date(2026, 11, 3), currency="USD",
        amount="13428.00", pr_po="4500000001",
    )
    assert inv.amount == D("13428.00") and inv.split is None
    with pytest.raises(ValidationError):
        Invoice.model_validate(inv.model_dump() | {"amount": 13428.0})
    cell = PrPoCell(state="refs", refs=(PrPoRef(kind="po", number="4500000001"),))
    assert cell.unread == ()
    with pytest.raises(ValidationError):
        MatchResult(
            key="r1", gr="Maybe", variance=None, net_amount=D("1.00"), needs_review=False,
            new_po_needed=False, problems=(), reasons=(), pos=(),
        )
