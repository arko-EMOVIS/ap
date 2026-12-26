"""Which invoice a choice was about.

The id of an invoice is its number and vendor ID, with "|2" and so on when a pair repeats, so it
moves when the tracker is sorted, a row is deleted or a vendor gets its ID. A choice therefore keeps
what the invoice was, and is looked up by that. The company, vendor and number are enough when only
one invoice has them, then and now. Else, and without a number, all that was kept has to be the
same. Of two invoices alike in everything, nobody can tell which one is left when one goes.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import date

from ap.accrual import not_entered
from ap.duplicates import plain_number
from ap.engine.util import as_date, cell_text, company_code, currency, money, same_vendor_name
from ap.model import Invoice, M, Money
from ap.new_invoice_model import NewInvoice

CENT = 0.005


class Who(M):
    """An invoice as it was when a person chose."""

    id: str = ""
    company: str = ""
    vendor_id: str = ""
    vendor: str = ""
    number: str = ""
    amount: Money = 0
    currency: str = ""
    invoice_date: date | None = None
    prpo: str = ""
    alone: bool = True  # no other invoice had its company, vendor and number
    twin: bool = False  # another was alike in everything


def _number(number: str) -> str:
    return plain_number(number) or number.strip()


def _name(vendor: str) -> str:
    return " ".join(vendor.split()).casefold()


def may_be(a: Who, b: Who) -> bool:
    """The same company, vendor and number."""
    if _number(a.number) != _number(b.number) or a.company != b.company:
        return False
    if a.vendor_id == b.vendor_id and any(c.isdigit() for c in a.vendor_id):
        return True
    return _name(a.vendor) == _name(b.vendor) or same_vendor_name(a.vendor, b.vendor)


def _alike(a: Who, b: Who) -> bool:
    """And everything else that was kept."""
    return (
        abs(a.amount - b.amount) < CENT
        and a.currency == b.currency
        and a.invoice_date == b.invoice_date
        and a.prpo.strip() == b.prpo.strip()
    )


def same_one(a: Who, b: Who) -> bool:
    return may_be(a, b) and _alike(a, b)


class Invoices:
    """The invoices as they are now."""

    def __init__(self, tracker: Iterable[Invoice], new: Iterable[NewInvoice] = ()) -> None:
        self._by_id: dict[str, Invoice | NewInvoice] = {}
        self._by_number: dict[str, list[str]] = {}
        for i in tracker:
            self._add(i.id, i.number, i)
        for n in not_entered(new):
            self._add(f"new|{n.id}", cell_text(n.number.value), n)

    def _add(self, key: str, number: str, i: Invoice | NewInvoice) -> None:
        self._by_id[key] = i
        self._by_number.setdefault(_number(number), []).append(key)

    def get(self, key: str) -> Who | None:
        if key not in self._by_id:
            return None
        who = self._who(key)
        others = [self._who(k) for k in self._by_number[_number(who.number)] if k != key]
        return who.model_copy(update={
            "alone": not any(may_be(who, x) for x in others),
            "twin": any(same_one(who, x) for x in others),
        })  # fmt: skip

    def _who(self, key: str) -> Who:
        i = self._by_id[key]
        if isinstance(i, Invoice):
            return Who(id=key, company=i.company, vendor_id=i.vendor_id, vendor=i.vendor,
                       number=i.number, amount=i.amount, currency=i.currency,
                       invoice_date=i.invoice_date, prpo=i.prpo)  # fmt: skip
        return Who(
            id=key, company=str(company_code(i.company.value) or ""),
            vendor_id=cell_text(i.vendor_id.value), vendor=cell_text(i.vendor.value).strip(),
            number=cell_text(i.number.value).strip(), amount=money(i.amount.value),
            currency=currency(i.currency.value), invoice_date=as_date(i.invoice_date.value),
            prpo=cell_text(i.prpo.value),
        )  # fmt: skip

    def find(self, was: Who) -> tuple[str, list[str]]:
        """The id it has now, or "" and the ids of those that it may have been."""
        there = [self._who(k) for k in self._by_number.get(_number(was.number), [])]
        fit = [x for x in there if may_be(was, x)]
        if not fit:  # its company or vendor was corrected, or another row has its id now
            return "", [x.id for x in there if x.id == was.id]
        if len(fit) == 1 and was.alone and plain_number(was.number):
            return fit[0].id, []
        same = [x for x in fit if _alike(was, x)]
        if len(same) > 1:  # nothing but their place tells them apart
            same = [x for x in same if x.id == was.id]
        elif was.twin:
            same = []
        return (same[0].id, []) if same else ("", [x.id for x in fit])
