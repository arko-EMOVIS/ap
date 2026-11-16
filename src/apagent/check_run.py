"""Run the checks over every read document (plan §4.1 #4). Pure: takes loaded data.

Documents are checked in the order of their earliest email's sent time (then
sha256), so "an earlier document" means earlier in that order. With
``as_of_email`` (the sandbox default) history is taken as it stood before the
email: the tracker and SAP already hold these invoices, and counting them
would make every invoice its own duplicate.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date

from apagent.aliases import (
    AliasBook,
    AliasMemory,
    Evidence,
    alias_key,
    learn,
    plan_aliases,
)
from apagent.answers import ReadAnswer
from apagent.check import (
    CheckedInvoice,
    ChecksReport,
    Flag,
    Prior,
    _cut,
    _note,
    answer_pages,
    check_aws,
    check_bank_wording,
    check_company,
    check_confidence,
    check_currency,
    check_dates,
    check_document_duplicates,
    check_pdf_text,
    check_po_company,
    check_posted,
    check_remit_to,
    check_sender,
    check_status,
    check_totals,
    check_tracker_duplicates,
    check_vendor,
    lowest_read_confidence,
)
from apagent.exports import PoSummary
from apagent.io.tracker import AwsMapRead, TrackerRow
from apagent.keep import EmailRecord
from apagent.read import ReadItem, ReadReport, _sent_date, normalise
from apagent.rules import CheckRules, CompanyRules
from apagent.triage import Carrier, _when
from apagent.vendor_items import VendorItem, VendorItems
from apagent.vendors import Vendor, _supplier_key, vendor_master


@dataclass(frozen=True)
class _History:
    rows: tuple[TrackerRow, ...]
    master: dict[str, Vendor]
    items: tuple[VendorItem, ...]


def _history(
    sent: date | None,
    as_of_email: bool,
    rows: Sequence[TrackerRow],
    items: Sequence[VendorItem],
) -> _History:
    if as_of_email:
        if sent is None:
            return _History((), {}, ())
        rows = [r for r in rows if r.date_received is not None and r.date_received < sent]
        items = [i for i in items if i.posting_date is not None and i.posting_date < sent]
    return _History(tuple(rows), vendor_master(rows), tuple(items))


def _domains(carriers: Sequence[Carrier], records: Mapping[str, EmailRecord]) -> frozenset[str]:
    found: set[str] = set()
    for c in carriers:
        record = records.get(c.record_id)
        if record is None:
            continue
        domain = record.email.get("sender_domain")
        if domain and not record.email.get("internal"):
            found.add(str(domain).strip().lower())
    return frozenset(found)


def _check_one(
    item: ReadItem,
    answer: ReadAnswer,
    carriers: tuple[Carrier, ...],
    records: Mapping[str, EmailRecord],
    pages: tuple[str, ...] | None,
    hist: _History,
    priors: Sequence[Prior],
    rules: CheckRules,
    aws_map: AwsMapRead | None,
    sent: date | None,
    as_of_email: bool,
    pos: Mapping[str, PoSummary] | None = None,
    ours: frozenset[str] = frozenset(),
    book: AliasBook | None = None,
) -> tuple[CheckedInvoice, Prior]:
    flags: list[Flag] = []
    if as_of_email and sent is None:
        flags.append(
            _note(
                "history_not_used",
                "The date the email was sent is not known, so no earlier tracker or SAP "
                "history was used.",
            )
        )

    printed_name = answer.vendor_name.value
    number = answer.invoice_number.value
    inv_date = answer.invoice_date.value
    total = answer.total.value

    # 1. vendor
    supplier_id, found = check_vendor(
        item.supplier_id, printed_name, hist.master, rules.vendor
    )
    remembered = None
    if (supplier_id is None and book is not None and printed_name
            and [f.code for f in found] == ["vendor_new"]):
        remembered = book.lookup(alias_key(printed_name), sent, as_of_email)
        if remembered is not None:
            supplier_id = remembered.supplier_id
            found = (
                _note(
                    "vendor_remembered",
                    f"Known as {_cut(remembered.team_name)} (remembered from invoice "
                    f"{_cut(remembered.invoice_number)}).",
                ),
            )
    flags += found
    rows = [r for r in hist.rows if supplier_id and r.vendor_id
            and _supplier_key(r.vendor_id) == supplier_id]
    vendor_name = printed_name
    if supplier_id in hist.master:
        vendor_name = hist.master[supplier_id].names[0]
    elif remembered is not None:
        vendor_name = remembered.team_name

    # 2. company
    company, found = check_company(
        answer.billed_entity.value,
        {r.company for r in rows if r.company},
        rules.bill_to,
        rules.vendor.legal_words,
    )
    company, found = check_po_company(
        company, found, [p.value for p in answer.po_numbers if p.value is not None],
        supplier_id, pos, ours,
    )
    flags += found

    # 3. totals
    totals = check_totals(
        answer.document_type,
        total,
        answer.tax.value,
        answer.gst.value,
        answer.qst.value,
        [c.amount for c in answer.account_charges],
        rules.totals,
    )
    flags += totals.flags

    # 4. dates, 5. text
    flags += check_dates(inv_date, sent, rules.dates)
    flags += check_pdf_text(
        number, answer.invoice_number.page, total, answer.total.page, answer_pages(answer), pages
    )

    # 6. currency
    printed_currency = answer.currency.value.value if answer.currency.value else None
    currency, currency_source, found = check_currency(
        printed_currency, {r.currency for r in rows if r.currency}
    )
    flags += found

    # 7. duplicates
    vendor_key = supplier_id or (normalise(printed_name) if printed_name else None) or None
    found, tracker_row = check_tracker_duplicates(
        supplier_id, number, totals.amount, inv_date, hist.rows,
        rules.duplicates.near_days,
    )
    flags += found
    found, repeat_root = check_document_duplicates(
        vendor_key, number, totals.amount, inv_date, priors, rules.duplicates.near_days,
        answer.document_type,
    )
    flags += found
    flags += check_posted(company, supplier_id, number, totals.amount, currency, hist.items)

    # 8. remit-to and bank wording
    remit_to = answer.remit_to.value
    flags += check_remit_to(remit_to, supplier_id, priors)
    flags += check_bank_wording(
        [" ".join(pages) if pages else None, remit_to, answer.notes], rules.bank
    )

    # 9. sender
    first = carriers[0] if carriers else None
    record = records.get(first.record_id) if first else None
    sender_domain = record.email.get("sender_domain") if record else None
    internal = record.email.get("internal") if record else None
    flags += check_sender(
        None if sender_domain is None else str(sender_domain),
        None if internal is None else bool(internal),
        supplier_id,
        priors,
    )

    # 10. AWS
    aws = check_aws(
        [printed_name, vendor_name],
        [(c.account, c.amount) for c in answer.account_charges],
        answer.account_number.value,
        total,
        rules.aws,
        aws_map,
        answer.document_type,
    )
    flags += aws.flags

    # 11. status
    missing = [
        label
        for label, value in (
            ("company", company),
            ("vendor name", vendor_name),
            ("invoice number", number),
            ("invoice date", inv_date),
            ("amount", totals.amount),
        )
        if value is None
    ]
    status, found = check_status(tracker_row, repeat_root, missing)
    flags += found

    # 12. confidence
    confidence = check_confidence(lowest_read_confidence(answer), flags)

    checked = CheckedInvoice(
        sha256=item.sha256,
        carriers=carriers,
        document_type=answer.document_type,
        status=status,
        company=company,
        supplier_id=supplier_id,
        vendor_name=vendor_name,
        invoice_number=number,
        invoice_date=inv_date,
        currency=currency,
        currency_source=currency_source,
        amount=totals.amount,
        tax=totals.tax,
        gst=totals.gst,
        qst=totals.qst,
        pr_po=aws.pr_po,
        aws=aws.aws,
        printed_pos=tuple(p.value for p in answer.po_numbers if p.value is not None),
        description=answer.suggested_description,
        service_period=answer.service_period.value,
        read_notes=answer.notes,
        tracker_row=tracker_row if status == "known" else None,
        repeat_of=repeat_root if status == "repeat" else None,
        flags=tuple(flags),
        confidence=confidence,
    )
    prior = Prior(
        sha256=item.sha256,
        vendor_key=vendor_key,
        supplier_id=supplier_id,
        invoice_number=number,
        abs_total=None if totals.amount is None else abs(totals.amount),
        invoice_date=inv_date,
        remit_to=remit_to,
        sender_domains=_domains(carriers, records),
        repeat_of=repeat_root,
        document_type=answer.document_type,
        printed_vendor=printed_name,
    )
    return checked, prior


def run_checks(
    read_report: ReadReport,
    records: Mapping[str, EmailRecord],
    page_texts: Mapping[str, tuple[str, ...] | None],
    tracker_rows: Sequence[TrackerRow],
    rules: CheckRules,
    companies: CompanyRules,
    aws_map: AwsMapRead | None,
    vendor_items: VendorItems | None,
    as_of_email: bool = True,
    pos: Mapping[str, PoSummary] | None = None,
    alias_memory: AliasMemory | None = None,
    learned_on: date | None = None,
) -> ChecksReport:
    """Check every answered document. Only ReadItems with outcome "answered" count.

    ``alias_memory`` is what the vendor_aliases file holds. All pairs are worked out
    from all documents first, then applied, so the result does not depend on order."""
    ours = {c.code for c in companies.company}
    unknown = sorted(set(rules.bill_to.company) - ours)
    if unknown:
        raise ValueError(f"the bill-to rules name companies that are not ours: {unknown}")

    answered: list[tuple[ReadItem, tuple[Carrier, ...]]] = []
    for item in read_report.items:
        if item.outcome != "answered" or item.answer is None:
            continue
        carriers = tuple(sorted(item.carriers, key=lambda c: (_when(c.sent), c.record_id,
                                                             c.label)))
        answered.append((item, carriers))
    answered.sort(key=lambda p: (_when(p[1][0].sent if p[1] else None), p[0].sha256))

    memory = alias_memory or AliasMemory()
    full_master = vendor_master(tracker_rows)
    evidence: list[Evidence] = []
    for item, _ in answered:
        a = item.answer
        assert a is not None
        name, number = a.vendor_name.value, a.invoice_number.value
        when, total = a.invoice_date.value, a.total.value
        if not (name and number and when and total is not None):
            continue
        sid, vflags = check_vendor(None, name, full_master, rules.vendor)
        if sid is None and [f.code for f in vflags] == ["vendor_new"]:
            evidence.append(Evidence(name, number, when, total))
    plan = plan_aliases(memory, learn(evidence, tracker_rows, learned_on or date.today()))

    sap = tuple(vendor_items.items) if vendor_items is not None else ()
    cache: dict[date | None, _History] = {}
    priors: list[Prior] = []
    out: list[CheckedInvoice] = []
    for item, carriers in answered:
        assert item.answer is not None
        sent = _sent_date(carriers[0].sent) if carriers else None
        key = sent if as_of_email else None
        if key not in cache:
            cache[key] = _history(sent, as_of_email, tracker_rows, sap)
        checked, prior = _check_one(
            item, item.answer, carriers, records, page_texts.get(item.sha256),
            cache[key], priors, rules, aws_map, sent, as_of_email,
            pos, frozenset(ours), plan.book,
        )
        out.append(checked)
        priors.append(prior)
    return ChecksReport(
        items=tuple(out),
        learned=plan.learned,
        alias_conflicts=plan.conflicts,
        alias_problems=memory.problems,
    )
