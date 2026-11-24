"""Flags and Ready to Record from the record and the SAP exports (AP_Plan.md §5). Made-up data.

The arithmetic is the M2 engine's; these tests check the wiring: the record's lines and PR/PO
become the engine's input, the answer becomes the §5 flags, and nothing that is not covered by
the calculation is ever Ready to Record."""

from __future__ import annotations

import itertools
from datetime import UTC, date, datetime
from decimal import Decimal as D

import pytest

from ap.exports import KIND_LABELS, ExportSet, FileReport, GrLine, PoLine, PrConversion
from ap.flags import COMPUTED, kept_flags, match_input, work_out
from ap.record import Flag, FlagCode, FlagFields, Invoice, InvoiceLine, Status
from ap.rules import load_companies, load_matching

TODAY = date(2026, 11, 23)
NOW = datetime(2026, 11, 23, 8, 0)
COMPANIES = load_companies()
RULES = load_matching()
F = FlagCode
_ids = itertools.count(1)


def po_line(po="4500000001", item="10", *, delivered="1000.00", invoiced="0.00", net="1000.00",
            supplier="100200", company="1391", currency="USD", status="Approved",
            to_invoice=None, to_deliver=None):
    return PoLine(company=company, po=po, item=item, supplier_id=supplier, currency=currency,
                  delivered=D(delivered), invoiced=D(invoiced),
                  net_value=None if net is None else D(net),
                  to_invoice=None if to_invoice is None else D(to_invoice),
                  to_deliver=None if to_deliver is None else D(to_deliver), status=status)


def exports(po_lines=(), gr_lines=(), conversions=(), *, modified=NOW, kinds=None, problems=()):
    kinds = list(KIND_LABELS) if kinds is None else kinds
    files = tuple(FileReport(kind=k, file_name=f"{k}.xlsx", modified=modified, rows_read=1,
                             other_companies=0, duplicates_dropped=0, rows_kept=1, rejected=())
                  for k in kinds)
    return ExportSet(po_lines=tuple(po_lines), gr_lines=tuple(gr_lines),
                     conversions=tuple(conversions), files=files, problems=tuple(problems),
                     as_of=modified.date() if len(kinds) == 4 else None)


def invoice(*, amount="1000.00", pr_po="4500000001", vendor_id="100200", company="1391",
            currency="USD", status=Status.PENDING, lines=(), flags=(), received=date(2026, 11, 1),
            invoice_date=date(2026, 10, 30), number=None, gst=None, qst=None, id=None,
            recorded=None):
    n = id or next(_ids)
    at = datetime(2026, 11, 1, tzinfo=UTC)
    return Invoice(
        id=n, status=status, company=company, vendor_id=vendor_id, vendor_name="Made Up Co",
        invoice_number=number or f"INV{n}", invoice_date=invoice_date, date_received=received,
        currency=currency, amount=None if amount is None else D(amount), pr_po=pr_po,
        gst=None if gst is None else D(gst), qst=None if qst is None else D(qst),
        lines=tuple(InvoiceLine(id=i + 1, line_no=i + 1, **ln) for i, ln in enumerate(lines)),
        flags=tuple(Flag(id=i + 1, raised_at=at, raised_by="AP", **f.model_dump())
                    for i, f in enumerate(flags)),
        date_recorded=recorded, created_at=at, updated_at=at,
    )


def run(invoices, ex):
    return work_out(invoices, ex, COMPANIES, RULES, TODAY).results


def codes(result):
    return [f.code for f in result.flags]


# --- Ready -----------------------------------------------------------------------------------

def test_gr_in_place_is_ready():
    inv = invoice()
    r = run([inv], exports([po_line()]))[inv.id]
    assert r.ready and r.status == Status.READY and r.flags == ()
    assert r.result is not None and r.result.gr == "Yes"


def test_no_po_needed_is_ready_without_exports():
    inv = invoice(pr_po="N/A")
    r = run([inv], exports(kinds=[]))[inv.id]
    assert r.ready and r.result.gr == "N/A"


def test_lines_all_no_po_needed_is_ready():
    inv = invoice(pr_po="4500000001", lines=[{"no_po_needed": True}, {"no_po_needed": True}])
    assert run([inv], exports())[inv.id].ready


def test_just_inside_tolerance_is_ready_with_variance():
    # 0.5% of 4,000.00 = 20.00: short 20.00 is still in place
    inv = invoice(amount="4000.00")
    r = run([inv], exports([po_line(delivered="3980.00", net="4000.00")]))[inv.id]
    assert r.ready and r.result.variance == D("-20.00")


def test_just_outside_tolerance_is_partial():
    inv = invoice(amount="4000.00")
    r = run([inv], exports([po_line(delivered="3979.99", net="4000.00")]))[inv.id]
    assert not r.ready and codes(r) == [F.PARTIAL_GR]
    assert "3,979.99" in r.flags[0].note


def test_cap_of_25():
    inv = invoice(amount="10000.00")
    inside = run([inv], exports([po_line(delivered="9975.00", net="10000.00")]))[inv.id]
    outside = run([inv], exports([po_line(delivered="9974.99", net="10000.00")]))[inv.id]
    assert inside.ready and not outside.ready


# --- each flag -------------------------------------------------------------------------------

def test_no_vendor_id_is_vendor_not_set_up_and_never_ready():
    inv = invoice(vendor_id=None)
    r = run([inv], exports([po_line()]))[inv.id]
    assert not r.ready and F.VENDOR_NOT_SET_UP in codes(r)


def test_vendor_not_set_up_even_with_no_po_needed():
    inv = invoice(vendor_id="  ", pr_po="N/A")
    r = run([inv], exports())[inv.id]
    assert not r.ready and codes(r) == [F.VENDOR_NOT_SET_UP]


@pytest.mark.parametrize("pr_po", [None, "", "No", " no "])
def test_no_po(pr_po):
    inv = invoice(pr_po=pr_po)
    r = run([inv], exports([po_line()]))[inv.id]
    assert not r.ready and codes(r) == [F.NO_PO]


def test_unreadable_pr_po_is_no_po_with_note():
    inv = invoice(pr_po="see email")
    r = run([inv], exports([po_line()]))[inv.id]
    assert not r.ready and codes(r) == [F.NO_PO] and "see email" in r.flags[0].note


def test_pr_not_converted_is_pr_pending_approval():
    inv = invoice(pr_po="PR 2000000001")
    ex = exports([po_line()], conversions=[PrConversion(company="1391", pr="2000000001")])
    r = run([inv], ex)[inv.id]
    assert not r.ready and codes(r) == [F.PR_PENDING_APPROVAL]
    assert "2000000001" in r.flags[0].note


def test_pr_converted_to_po_is_followed():
    inv = invoice(pr_po="PR 2000000001")
    ex = exports([po_line()], conversions=[
        PrConversion(company="1391", pr="2000000001", po="4500000001")])
    r = run([inv], ex)[inv.id]
    assert r.ready and r.result.pr_to_po == (("2000000001", "4500000001"),)


def test_po_awaiting_approval():
    inv = invoice()
    r = run([inv], exports([po_line(status="Awaiting Aproval")]))[inv.id]
    assert not r.ready and F.PO_PENDING_APPROVAL in codes(r)
    assert "Awaiting Aproval" in r.flags[codes(r).index(F.PO_PENDING_APPROVAL)].note


def test_no_gr():
    inv = invoice()
    r = run([inv], exports([po_line(delivered="0.00")]))[inv.id]
    assert not r.ready and codes(r) == [F.NO_GR]


def test_po_over_invoiced():
    inv = invoice()
    r = run([inv], exports([po_line(delivered="500.00", invoiced="900.00", net="5000.00")]))
    assert F.PO_OVER_INVOICED in codes(r[inv.id]) and not r[inv.id].ready
    assert "400.00" in r[inv.id].flags[codes(r[inv.id]).index(F.PO_OVER_INVOICED)].note


def test_new_po_needed():
    # received 1,400 but the PO has only 1,000 left to invoice: never Ready
    inv = invoice(amount="1400.00")
    ex = exports([po_line(delivered="10400.00", invoiced="9000.00", net="10000.00")])
    r = run([inv], ex)[inv.id]
    assert not r.ready and F.NEW_PO_NEEDED in codes(r)


def test_po_not_in_list_is_no_gr_with_note():
    inv = invoice(pr_po="4500000009")
    r = run([inv], exports([po_line()]))[inv.id]
    assert not r.ready and codes(r) == [F.NO_GR] and "not in the PO list" in r.flags[0].note


def test_other_supplier_currency_company():
    a = invoice(vendor_id="999999")
    b = invoice(currency="CAD", pr_po="4500000002")
    c = invoice(company="1279", pr_po="4500000003")
    ex = exports([po_line(), po_line(po="4500000002"), po_line(po="4500000003")])
    res = run([a, b, c], ex)
    for inv in (a, b, c):
        assert not res[inv.id].ready and F.NO_GR in codes(res[inv.id])


def test_older_invoice_takes_the_gr_first():
    old = invoice(received=date(2026, 10, 1), invoice_date=date(2026, 9, 30))
    new = invoice()
    res = run([new, old], exports([po_line(net="5000.00")]))
    assert res[old.id].ready and not res[new.id].ready
    assert "older invoices take 1,000.00 first" in res[new.id].flags[0].note


# --- lines -----------------------------------------------------------------------------------

def test_two_po_lines_each_covered():
    inv = invoice(amount="1500.00", pr_po="ignored", lines=[
        {"po": "4500000001", "amount": D("1000.00")}, {"po": "4500000002", "amount": D("500.00")}])
    ex = exports([po_line(), po_line(po="4500000002", delivered="500.00", net="500.00")])
    r = run([inv], ex)[inv.id]
    assert r.ready
    assert match_input(inv, COMPANIES, RULES).invoice.split == (
        ("4500000001", D("1000.00")), ("4500000002", D("500.00")))


def test_one_line_short_flags_that_po_only():
    inv = invoice(amount="1500.00", lines=[
        {"po": "4500000001", "amount": D("1000.00")}, {"po": "4500000002", "amount": D("500.00")}])
    ex = exports([po_line(), po_line(po="4500000002", delivered="0.00", net="500.00")])
    r = run([inv], ex)[inv.id]
    assert not r.ready and codes(r) == [F.NO_GR] and "4500000002" in r.flags[0].note


def test_lines_without_amounts_are_not_split():
    inv = invoice(amount="1500.00", lines=[{"po": "4500000001"}, {"po": "4500000002"}])
    ex = exports([po_line(delivered="5000.00"), po_line(po="4500000002", delivered="5000.00")])
    r = run([inv], ex)[inv.id]
    assert not r.ready and codes(r) == [F.NO_GR] and "amount on each PO" in r.flags[0].note


def test_lines_not_adding_up_are_never_ready():
    inv = invoice(amount="1500.00", lines=[
        {"po": "4500000001", "amount": D("1000.00")}, {"po": "4500000002", "amount": D("400.00")}])
    ex = exports([po_line(), po_line(po="4500000002", delivered="500.00", net="500.00")])
    assert not run([inv], ex)[inv.id].ready


def test_a_bare_line_is_no_po_and_never_ready():
    inv = invoice(lines=[{"po": "4500000001", "amount": D("1000.00")}, {"amount": D("0.00")}])
    r = run([inv], exports([po_line()]))[inv.id]
    assert not r.ready and F.NO_PO in codes(r) and "Line 2" in r.flags[0].note


def test_mixed_no_po_needed_and_po_lines_wait_for_a_person():
    inv = invoice(lines=[{"po": "4500000001", "amount": D("600.00")},
                         {"no_po_needed": True, "amount": D("400.00")}])
    r = run([inv], exports([po_line()]))[inv.id]
    assert not r.ready and codes(r) == [F.NO_GR] and r.result is None


def test_pr_on_a_line():
    inv = invoice(pr_po=None, lines=[{"pr": "2000000001", "amount": D("1000.00")}])
    ex = exports([po_line()], conversions=[PrConversion(company="1391", pr="2000000001")])
    r = run([inv], ex)[inv.id]
    assert codes(r) == [F.PR_PENDING_APPROVAL]


def test_1320_lines_are_net_of_gst_and_qst():
    # 1320's POs exclude GST and QST: the lines must add up to the amount less those
    inv = invoice(company="1320", amount="1149.75", gst="50.00", qst="99.75", currency="CAD",
                  lines=[{"po": "4500000001", "amount": D("600.00")},
                         {"po": "4500000002", "amount": D("400.00")}])
    ex = exports([po_line(company="1320", currency="CAD", delivered="600.00", net="600.00"),
                  po_line(po="4500000002", company="1320", currency="CAD", delivered="400.00",
                          net="400.00")])
    assert run([inv], ex)[inv.id].ready


# --- missing or unreadable input: Pending, never Ready -----------------------------------------

@pytest.mark.parametrize("ex", [
    exports([po_line()], modified=datetime(2026, 11, 22, 8, 0)),       # yesterday's
    exports([po_line()], kinds=["po_list", "material_documents"]),      # files missing
    exports([po_line()], problems=["PO list file could not be read"]),  # unreadable
    exports(kinds=[]),                                                  # nothing at all
])
def test_stale_or_incomplete_exports_never_ready(ex):
    inv = invoice()
    r = run([inv], ex)[inv.id]
    assert not r.ready and codes(r) == [F.NO_GR]


def test_mixed_po_lines_never_ready():
    inv = invoice()
    ex = exports([po_line(), po_line(item="20", supplier="555555")])
    run_ = work_out([inv], ex, COMPANIES, RULES, TODAY)
    assert not run_.fresh and run_.po_problem and not run_.results[inv.id].ready


@pytest.mark.parametrize("change", [{"amount": None}, {"company": None}, {"company": "9999"}])
def test_missing_invoice_fields_never_ready(change):
    inv = invoice(**change)
    r = run([inv], exports([po_line()]))[inv.id]
    assert not r.ready and F.NO_GR in codes(r) and r.result is None


def test_credit_memo_without_receipt_is_no_gr():
    inv = invoice(amount="-200.00")
    r = run([inv], exports([po_line()]))[inv.id]
    assert not r.ready and codes(r) == [F.NO_GR]


def test_credit_memo_with_cancellation_receipt_is_ready():
    inv = invoice(amount="-200.00")
    ex = exports([po_line(delivered="800.00", invoiced="1000.00")], gr_lines=[
        GrLine(company="1391", po="4500000001", movement_type="102", amount=D("-200.00"),
               posting_date=date(2026, 11, 2), currency="USD")])
    r = run([inv], ex)[inv.id]
    assert r.ready, r.reasons


# --- kept flags and statuses -------------------------------------------------------------------

@pytest.mark.parametrize("flag", [
    FlagFields(code=F.MANUAL, note="Onboarding documents missing", manual=True),
    FlagFields(code=F.VENDOR_NOT_SET_UP, note="W-9 missing", manual=True),
    FlagFields(code=F.PDF_NOT_FOUND), FlagFields(code=F.NOT_REVIEWED),
    FlagFields(code=F.STATUS_DIFFERS), FlagFields(code=F.UNREADABLE),
    FlagFields(code=F.PDF_AMBIGUOUS),
])
def test_kept_flags_stay_and_block_ready(flag):
    inv = invoice(flags=[flag])
    r = run([inv], exports([po_line()]))[inv.id]
    assert not r.ready and r.kept == (flag,) and r.flags == ()
    assert r.all_flags == (flag,)


def test_old_computed_flags_are_not_kept():
    inv = invoice(flags=[FlagFields(code=F.NO_GR, note="old")])
    r = run([inv], exports([po_line()]))[inv.id]
    assert r.ready and r.all_flags == ()
    assert kept_flags(inv.flags) == ()


@pytest.mark.parametrize("status", [Status.RECORDED, Status.PAID, Status.VOID])
def test_other_statuses_are_not_worked_out(status):
    inv = invoice(status=status)
    assert inv.id not in run([inv], exports([po_line()]))


def test_ready_goes_back_to_pending():
    inv = invoice(status=Status.READY)
    r = run([inv], exports([po_line(delivered="0.00")]))[inv.id]
    assert r.status == Status.PENDING


def test_recorded_credit_memo_uses_its_receipt_first():
    done = invoice(amount="-200.00", status=Status.RECORDED, invoice_date=date(2026, 11, 3))
    new = invoice(amount="-200.00", invoice_date=date(2026, 11, 4))
    ex = exports([po_line(delivered="800.00", invoiced="1000.00")], gr_lines=[
        GrLine(company="1391", po="4500000001", movement_type="102", amount=D("-200.00"),
               posting_date=date(2026, 11, 2), currency="USD")])
    assert not run([done, new], ex)[new.id].ready


def test_flag_notes_are_stable_between_runs():
    inv = invoice()
    ex = exports([po_line(delivered="0.00")])
    assert run([inv], ex)[inv.id].flags == run([inv], ex)[inv.id].flags


# --- the guarantee: no case produces a wrong Ready --------------------------------------------

def _cases():
    deliveries = ["0.00", "500.00", "994.99", "995.00", "1000.00", "1500.00"]
    statuses = ["Approved", "Awaiting Aproval", "Hold", "Without release strategy"]
    vendors = ["100200", None, "999999"]
    currencies = ["USD", "CAD"]
    pr_pos = ["4500000001", "No", "PR 2000000001", "4500000009", "junk", "4500000001 / 4500000002"]
    freshness = [NOW, datetime(2026, 11, 22, 23, 0)]
    yield from itertools.product(deliveries, statuses, vendors, currencies, pr_pos, freshness)


def test_no_case_produces_a_wrong_ready():
    """Every combination: Ready only when the GR calculation, done here independently,
    covers the invoice on an approved PO of its own vendor and currency, from today's exports."""
    checked = ready_count = 0
    for d, s, v, c, p, m in _cases():
        inv = invoice(vendor_id=v, currency=c, pr_po=p)
        ex = exports([po_line(delivered=d, status=s), po_line(po="4500000002", delivered=d)],
                     conversions=[PrConversion(company="1391", pr="2000000001")], modified=m)
        r = run([inv], ex)[inv.id]
        net, open_gr = D("1000.00"), D(d)
        allowed = min(net * D("0.005"), D("25.00"))
        should = (m.date() == TODAY and v == "100200" and c == "USD" and p == "4500000001"
                  and s in ("Approved", "Without release strategy") and net - open_gr <= allowed)
        assert r.ready == should, (d, s, v, c, p, m, r.reasons)
        assert r.ready == (r.status == Status.READY)
        if not r.ready:
            assert r.flags or r.kept, "a Pending invoice always says why"
        assert all(f.code in COMPUTED for f in r.flags)
        checked += 1
        ready_count += r.ready
    assert checked > 1000 and ready_count > 0


def test_one_flag_per_po_and_per_pr_with_its_number_first():
    inv = invoice(amount="1500.00", lines=[
        {"po": "4500000001", "amount": D("1000.00")}, {"po": "4500000002", "amount": D("500.00")}])
    ex = exports([po_line(delivered="0.00"), po_line(po="4500000002", delivered="0.00",
                                                     net="500.00", status="Hold")])
    r = run([inv], ex)[inv.id]
    notes = [(f.code, f.note.split(":")[0]) for f in r.flags]
    assert (F.NO_GR, "PO 4500000001") in notes
    assert (F.PO_PENDING_APPROVAL, "PO 4500000002") in notes
    two = invoice(pr_po="PR 2000000001 / PR 2000000002")
    ex = exports(conversions=[PrConversion(company="1391", pr="2000000001"),
                              PrConversion(company="1391", pr="2000000002")])
    r = run([two], ex)[two.id]
    assert [f.note for f in r.flags] == ["PR 2000000001: not a PO yet.",
                                         "PR 2000000002: not a PO yet."]


# --- review fixes: an invoice that cannot be worked out, or was recorded after the export, still
#     holds back its share of the open GR ---------------------------------------------------------

def test_mixed_lines_invoice_still_claims_its_po():
    # A (older): 900.00 on PO X + 100.00 No PO Needed; B: 900.00 on PO X; open GR 900.00
    a = invoice(amount="1000.00", received=date(2026, 10, 1), invoice_date=date(2026, 9, 30),
                lines=[{"po": "4500000001", "amount": D("900.00")},
                       {"no_po_needed": True, "amount": D("100.00")}])
    b = invoice(amount="900.00")
    res = run([a, b], exports([po_line(delivered="900.00", net="5000.00")]))
    assert not res[a.id].ready and not res[b.id].ready


def test_mixed_lines_younger_invoice_does_not_block_an_older_one():
    a = invoice(amount="1000.00", lines=[{"po": "4500000001", "amount": D("900.00")},
                                         {"no_po_needed": True, "amount": D("100.00")}])
    b = invoice(amount="900.00", received=date(2026, 10, 1), invoice_date=date(2026, 9, 30))
    res = run([a, b], exports([po_line(delivered="900.00", net="5000.00")]))
    assert res[b.id].ready and not res[a.id].ready


@pytest.mark.parametrize("change", [{"amount": None}, {"company": "9999"}, {"company": None}])
def test_an_invoice_that_cannot_be_asked_blocks_ready_on_its_pos(change):
    a = invoice(received=date(2026, 10, 1), invoice_date=date(2026, 9, 30), **change)
    b = invoice()
    res = run([a, b], exports([po_line(delivered="1000.00", net="5000.00")]))
    assert not res[b.id].ready
    assert any("cannot be worked out" in f.note for f in res[b.id].flags)


def test_an_unaskable_invoice_on_another_po_does_not_block():
    a = invoice(amount=None, pr_po="4500000009")
    b = invoice()
    assert run([a, b], exports([po_line()]))[b.id].ready


def test_recorded_after_the_export_still_takes_its_gr():
    # A was recorded today: SAP's Invoiced in this morning's export does not hold it yet
    a = invoice(status=Status.RECORDED, recorded=TODAY, invoice_date=date(2026, 11, 20),
                received=date(2026, 11, 21))
    b = invoice()
    assert not run([a, b], exports([po_line(delivered="1000.00", net="5000.00")]))[b.id].ready


def test_recorded_without_a_date_counts_too():
    a = invoice(status=Status.PAID, recorded=None)
    b = invoice()
    assert not run([a, b], exports([po_line(delivered="1000.00", net="5000.00")]))[b.id].ready


def test_recorded_before_the_export_is_already_in_invoiced():
    a = invoice(status=Status.RECORDED, recorded=date(2026, 11, 20))
    b = invoice()
    assert run([a, b], exports([po_line(delivered="1000.00", net="5000.00")]))[b.id].ready
