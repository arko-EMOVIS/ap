"""An invoice for a month that has not started waits: a GR now is a cost of this month."""

from __future__ import annotations

from datetime import date

import pytest

from ap.future_month import future_month
from ap.reminders import build_list, for_later, starts_unticked

from .test_reminders import NOW, ROW, inv, listed, make, snap

DEC = date(2026, 12, 25)


@pytest.mark.parametrize(("dated", "text", "month"), [
    (date(2027, 1, 1), "Office rent", "January 2027"),
    (date(2026, 12, 31), "Office rent", ""),
    (date(2026, 11, 30), "Office rent", ""),
    (None, "Office rent", ""),
    # dated this month, for the next
    (date(2026, 12, 15), "January rent", "January 2027"),
    (date(2026, 12, 15), "RENT JANUARY", "January 2027"),
    (date(2026, 12, 15), "Rent Jan 2027", "January 2027"),
    (date(2026, 12, 15), "Rent Jan '27", "January 2027"),
    (date(2026, 12, 15), "Rent January 1 - January 31, 2027", "January 2027"),
    (date(2026, 12, 15), "Rent 1/1/2027 - 1/31/2027", "January 2027"),
    (date(2026, 12, 15), "Licenses March 2027", "March 2027"),
    # it has begun, or it is over
    (date(2026, 12, 15), "December 15 - January 14, 2027", ""),
    (date(2026, 12, 15), "December and January rent", ""),
    (date(2026, 12, 15), "Hosting Dec 2026 - Nov 2027", ""),
    (date(2026, 12, 15), "Services January 2026", ""),
    (date(2026, 12, 15), "November services", ""),
    (date(2026, 1, 5), "January rent", ""),  # last January's, still unpaid
    (date(2025, 12, 20), "January rent", ""),
    (date(2026, 12, 15), "Rent 12/1/2026 - 12/31/2026", ""),
    # a name, a word, a number
    (date(2026, 12, 15), "Training by Jan Koller", ""),
    (date(2026, 12, 15), "Costs that may change", ""),
    (date(2026, 12, 15), "March brochure", ""),
    (date(2026, 12, 15), "Unit 4/12, order 1/2", ""),
    (date(2026, 12, 15), "january rent", "January 2027"),
    (date(2026, 12, 15), "January", "January 2027"),
    # the start is written short, so only the end has a year
    (date(2026, 12, 15), "Hosting Dec-Nov 2027", ""),
    (date(2026, 12, 15), "Rent Dec/Jan 2027", ""),
    (date(2026, 12, 15), "12/15 - 1/14/2027", ""),
    (date(2026, 12, 15), "Services 12/1-1/31/2027", ""),
    (date(2026, 12, 15), "Services 12/15/2026 - 1/14/2027", ""),
    (date(2026, 12, 15), "Services 1/1/2027 - 12/31/2027", ""),
    # a day to pay, an end, a year or a day
    (date(2026, 12, 15), "Due January 5", ""),
    (date(2026, 12, 15), "Rent, net 30 due 1/14/2027", ""),
    (date(2026, 12, 15), "Support through January 2027", ""),
    (date(2026, 12, 15), "Annual subscription, expires 11/30/2027", ""),
    (date(2026, 12, 15), "Rent Jan-26", ""),
    (date(2026, 12, 15), "Services January 26", ""),
    (date(2026, 12, 15), "Rent Jan", ""),
    (date(2026, 12, 15), "Fees February", ""),
])  # fmt: skip
def test_which_invoices_are_for_a_later_month(dated, text, month):
    assert future_month(inv(invoice_date=dated, description=text), DEC) == month


@pytest.mark.parametrize("text", [
    "Subscription Jan-Dec 2026", "Subscription 1/1-12/31/2026", "SaaS Mar - May 2026",
    "Rent 3/1 - 4/1/2026", "April Jones training", "Fees that may apply", "Q2 April services",
])  # fmt: skip
def test_a_period_that_has_begun_is_never_held(text):
    march = date(2026, 3, 10)
    assert future_month(inv(invoice_date=march, description=text), march) == ""


def test_clearing_everyone_does_not_leave_it_out_when_its_month_comes(rent, tmp_path):
    (tmp_path / "AP").mkdir()
    store = make(tmp_path / "AP" / "AP Matching Data", tmp_path / "cache")
    s = snap(rent)
    held, later = starts_unticked(s), for_later(s)
    store.set_ticks([ROW], True, unticked=held, later=later)
    saved = store.load()
    assert build_list(s, saved, DEC, NOW).people[0].rows[0].on
    store.set_ticks([ROW], False, unticked=held, later=later)
    saved = store.load()
    assert not build_list(s, saved, DEC, NOW).people[0].rows[0].on
    s.run.today = date(2027, 1, 4)
    assert build_list(s, saved, s.run.today, NOW).people[0].rows[0].on
    store.set_ticks([ROW], False, unticked=starts_unticked(s), later=for_later(s))
    assert not build_list(s, store.load(), s.run.today, NOW).people[0].rows[0].on


def test_next_month_in_the_middle_of_the_year():
    assert future_month(inv(description="May rent"), date(2026, 4, 20)) == "May 2026"
    assert future_month(inv(description="May rent"), date(2026, 5, 1)) == ""


@pytest.fixture
def rent():
    return inv(invoice_date=date(2027, 1, 1), description="Office rent")


def test_it_starts_unticked_and_a_person_can_tick_it(rent):
    s = snap(rent, inv("INV-2"))
    assert starts_unticked(s) == {ROW}
    [person] = listed(s).people
    rows = {r.id: r for r in person.rows}
    assert not rows[ROW].on and rows[ROW].held
    assert rows[ROW].warning == "For January 2027, a future month."
    assert rows["INV-2|900001"].on
    # an old tick from before does not count, one made on it does
    assert not listed(s, ticks={ROW: True}).people[0].rows[0].on
    again = listed(s, ticks={ROW: True}, insisted=[ROW]).people[0].rows
    assert next(r for r in again if r.id == ROW).on


def test_choosing_who_is_asked_does_not_tick_it(rent):
    s = snap(rent)
    [person] = listed(s, assigned={ROW: "Marcus Hale"}, agreed={ROW: "GR|"}).people
    assert person.person.name == "Marcus Hale" and not person.rows[0].on


def test_when_the_month_comes_it_is_ticked(rent):
    s = snap(rent)
    s.run.today = date(2027, 1, 4)
    assert listed(s).people[0].rows[0].on and starts_unticked(s) == set()
