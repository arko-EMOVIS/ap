"""An invoice for a month that has not started waits: a GR now is a cost of this month."""

from __future__ import annotations

from datetime import date

import pytest

from ap.future_month import future_month
from ap.reminders import starts_unticked

from .test_reminders import ROW, inv, listed, snap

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
])  # fmt: skip
def test_which_invoices_are_for_a_later_month(dated, text, month):
    assert future_month(inv(invoice_date=dated, description=text), DEC) == month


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
