"""Command line entry point: ``python -m apagent``."""

from __future__ import annotations

import argparse
from datetime import date
from pathlib import Path

from apagent import __version__
from apagent.config import DEFAULT_CONFIG, load_config
from apagent.rules import load_companies


def _check(config_path: Path) -> int:
    """Read-only: show the folders the program expects and whether they exist."""
    cfg = load_config(config_path)
    rules = load_companies()
    rows: list[tuple[str, Path]] = [
        ("Sandbox root", cfg.sandbox_root),
        ("Tracker copy", cfg.tracker_path),
        ("Automation folder", cfg.automation_dir),
        ("00 Inbox", cfg.inbox_dir),
        ("SAP Exports", cfg.sap_exports_dir),
    ]
    for c in rules.company:
        ap = cfg.sandbox_root / c.folder / rules.folders.ap
        rows += [
            (f"{c.code} Not Recorded", ap / rules.folders.not_recorded),
            (f"{c.code} Awaiting Payment", ap / rules.folders.awaiting_payment),
            (f"{c.code} Vendors' Files", ap / rules.folders.vendor_files),
        ]
    missing = 0
    for label, path in rows:
        found = path.exists()
        missing += not found
        print(f"{'found  ' if found else 'MISSING'}  {label}")
    print(f"\nMode: {cfg.run.mode}. {missing} of {len(rows)} missing.")
    return 0


def _match(config_path: Path, today: date, show_all: bool) -> int:
    """Read-only: match the tracker's open rows to the exports; compare with the GR column."""
    from collections import Counter

    from apagent.io.export_files import load_exports
    from apagent.io.tracker import read_tracker
    from apagent.match_run import run_match
    from apagent.rules import RULES_DIR, load_export_rules, load_matching

    cfg = load_config(config_path)
    companies = load_companies()
    exports = load_exports(cfg.sap_exports_dir, load_export_rules(), companies)
    tracker = read_tracker(cfg.tracker_path, companies)
    rules_text = (RULES_DIR / "exception.md").read_text(encoding="utf-8")
    run = run_match(tracker.rows, exports, companies, load_matching(), today, rules_text)

    print(f"Tracker: {cfg.tracker_path.name}, saved {tracker.modified:%Y-%m-%d %H:%M}, "
          f"{len(tracker.rows)} rows")
    for f in exports.files:
        print(f"Export:  {f.file_name}, saved {f.modified:%Y-%m-%d %H:%M}: {f.rows_read} rows, "
              f"{f.rows_kept} of our companies, {f.duplicates_dropped} duplicates dropped, "
              f"{len(f.rejected)} rejected")
    for problem in exports.problems:
        print(f"PROBLEM: {problem}")
    if not run.fresh:
        print(f"The exports are not all from {today:%Y-%m-%d}: NO GR calls were made.")
    if run.not_matched:
        print(f"Open rows without a company or amount (not matched): {list(run.not_matched)}")

    print(f"\n{len(run.compared)} open rows. Team GR -> program GR:")
    table = Counter((c.team_gr or "(blank)", c.result.gr, c.verdict) for c in run.compared)
    for (team, ours, verdict), n in sorted(table.items()):
        print(f"  {n:4d}  {team:8s} -> {ours:8s} {verdict}")
    print(f"  {sum(c.has_question for c in run.compared):4d}  rows would get a question "
          f"for Claude (a PO suggestion)")

    order = ["new yes", "stricter", "differs", "for review", "same"]
    for c in sorted(run.compared, key=lambda c: (order.index(c.verdict), c.row.row)):
        if c.verdict == "same" and not show_all:
            continue
        r, res = c.row, c.result
        print(f"\n[{c.verdict}] row {r.row}: {r.vendor_name}, invoice {r.invoice_number}, "
              f"{r.invoice_date}, {r.currency} {r.amount}, PR/PO {r.pr_po}")
        print(f"    team GR {c.team_gr or '(blank)'} -> program GR {res.gr}"
              + (f", variance {res.variance}" if res.variance is not None else "")
              + (", NEW PO NEEDED" if res.new_po_needed else ""))
        for p in res.pos:
            if p.open_gr is not None:
                print(f"    PO {p.po}: open GR {p.open_gr}, older invoices take "
                      f"{p.taken_by_older}, left to invoice {p.funds_left}")
        for reason in res.reasons:
            print(f"    - {reason}")
    return 0


def _collect_keep(config_path: Path) -> int:
    """Read the emails in 00 Inbox (read-only) and keep them in _agent."""
    from apagent.io.files import LocalFileStore
    from apagent.io.mail import MsgFolderSource
    from apagent.io.pdf import read_pdf
    from apagent.keep import keep_all
    from apagent.ledger import Ledger
    from apagent.rules import load_intake

    cfg = load_config(config_path)
    rules = load_intake()
    source = MsgFolderSource(cfg.inbox_dir, max_embedded_depth=rules.collect.max_embedded_depth)
    store = LocalFileStore(cfg.agent_state_dir)
    ledger = Ledger(store)
    total = len(source.list_ids())
    print(f"Reading {total} emails from {cfg.inbox_dir.name} and keeping them in "
          f"{cfg.agent_state_dir.name} (the inbox is only read)...")
    report = keep_all(source, rules, read_pdf, store, ledger)

    print(f"\nEmails found: {report.emails_found}")
    print(f"  kept now: {report.emails_kept}")
    print(f"  already kept: {report.emails_known}")
    print(f"  the same email saved twice (among the already kept): {report.repeats}")
    print(f"  blocked, a person needs to look: {report.emails_blocked}")
    for k in report.kept:
        if k.status == "blocked":
            print(f"    {k.source_id[:60]}: {k.detail}")
    print(f"  busy, will be tried on the next run: {report.emails_busy}")
    for k in report.kept:
        if k.status == "busy":
            print(f"    {k.source_id[:60]}: {k.detail}")
    print(f"  could not be read: {report.emails_unread}")
    for u in report.unread:
        print(f"    {u.source_id[:60]}: {u.reason} ({u.detail[:80]})")
    print(f"Documents written now: {report.documents_written}")
    print(f"Documents already there: {report.documents_already_there}")
    noted = [k for k in report.kept if k.notes]
    print(f"Emails kept with a note (something in them could not be opened or is empty): "
          f"{len(noted)}")
    for k in noted:
        print(f"    {k.source_id[:60]}: {'; '.join(k.notes)[:160]}")
    others = source.other_entries()
    print(f"Other entries in the inbox folder (not emails, not read): {len(others)}")
    for name in others:
        print(f"    {name[:80]}")
    if report.stopped:
        print(f"\nSTOPPED EARLY, the ledger could not be used: {report.stopped}")
        print("The emails after that point were not looked at. Nothing was overwritten.")
    return 1 if report.stopped or report.emails_blocked else 0


def _collect(config_path: Path, show_list: bool, keep: bool = False) -> int:
    """Read-only unless ``keep``: read the emails in 00 Inbox and report what was found."""
    if keep:
        return _collect_keep(config_path)
    from collections import Counter

    from apagent.collect import collect_all
    from apagent.io.mail import MsgFolderSource
    from apagent.io.pdf import read_pdf
    from apagent.rules import load_intake

    cfg = load_config(config_path)
    rules = load_intake()
    source = MsgFolderSource(cfg.inbox_dir, max_embedded_depth=rules.collect.max_embedded_depth)
    ids = source.list_ids()
    print(f"Reading {len(ids)} emails from {cfg.inbox_dir.name} (this takes a few minutes)...")
    result = collect_all(source, rules, read_pdf)
    emails = result.emails

    def status(s: str) -> int:
        return sum(1 for e in emails if e.status == s)

    print(f"\nEmails found: {len(ids)}")
    print(f"  read: {len(emails)}")
    print(f"  could not be read: {len(result.unread)}")
    for u in result.unread:
        print(f"    {u.source_id[:60]}: {u.reason} ({u.detail[:80]})")
    print(f"  repeats of another email (same Message-ID): {status('duplicate')}")
    print(f"  not mail (skipped): {status('not_mail')}")
    mail = [e for e in emails if e.status != "not_mail"]
    internal = sum(e.internal for e in mail)
    print(f"  internal senders: {internal}, external senders: {len(mail) - internal}")

    print("\nMost frequent sender domains:")
    for domain, n in Counter(e.sender_domain or "(none)" for e in mail).most_common(15):
        print(f"  {n:4d}  {domain}")

    atts = [a for e in emails for a in e.attachments]
    by_kind = Counter(a.kind for a in atts)
    print(f"\nReal attachments: {len(atts)}")
    for kind in ("pdf", "image", "spreadsheet", "other"):
        print(f"  {kind}: {by_kind.get(kind, 0)}")
    print(f"Inline images dropped: {sum(e.inline_images for e in emails)}")
    print(f"Emails with an attached email: {sum(1 for e in emails if e.embedded)}")

    pdfs = [a for a in atts if a.kind == "pdf" and a.pdf is not None]
    distinct = {a.sha256: a for a in pdfs}
    facts = [a.pdf for a in distinct.values() if a.pdf is not None]
    print(f"\nPDFs: {len(pdfs)} in total, {len(distinct)} distinct")
    print(f"  SAP goods-receipt forms: {sum(a.goods_receipt_form for a in pdfs)}")
    print(f"  distinct PDFs with no text on any page: "
          f"{sum(1 for f in facts if f.state == 'ok' and f.pages_without_text == f.pages)}")
    print(f"  distinct PDFs with some pages without text: "
          f"{sum(1 for f in facts if f.state == 'ok' and 0 < f.pages_without_text < f.pages)}")
    print(f"  encrypted: {sum(1 for f in facts if f.state == 'encrypted')}")
    print(f"  damaged: {sum(1 for f in facts if f.state == 'damaged')}")
    emails_per_pdf: dict[str, set[str]] = {}
    for e in emails:
        for a in e.attachments:
            if a.kind == "pdf":
                emails_per_pdf.setdefault(a.sha256, set()).add(e.source_id)
    print(f"  distinct PDFs that arrive in more than one email: "
          f"{sum(1 for s in emails_per_pdf.values() if len(s) > 1)}")
    per_email = Counter(min(sum(a.kind == 'pdf' for a in e.attachments), 3) for e in emails)
    print("Emails by number of PDFs: "
          + ", ".join(f"{label}: {per_email.get(n, 0)}"
                      for n, label in ((0, "0"), (1, "1"), (2, "2"), (3, "3+"))))

    if show_list:
        print("\nOne line per email (sent, status, domain, PDFs, goods-receipt forms, file):")
        for e in emails:
            n_pdf = sum(a.kind == "pdf" for a in e.attachments)
            n_form = sum(a.goods_receipt_form for a in e.attachments)
            sent = f"{e.sent:%Y-%m-%d}" if e.sent else "no date  "
            print(f"  {sent}  {e.status:9s} {'internal' if e.internal else 'external'}  "
                  f"{e.sender_domain or '(none)'}  pdfs {n_pdf}  forms {n_form}  "
                  f"{e.source_id[:60]}")
    return 0


def _triage(config_path: Path, show_list: bool) -> int:
    """Write a question file for each kept email that has none, and read the answers."""
    from collections import Counter

    from apagent.io.files import LocalFileStore
    from apagent.io.pdf import read_pdf
    from apagent.ledger import Ledger
    from apagent.questions import QuestionDesk
    from apagent.rules import load_intake, load_triage_rules_text
    from apagent.triage import distinct_documents, documents_to_read, invoice_flags, run_triage

    cfg = load_config(config_path)
    store = LocalFileStore(cfg.agent_state_dir)
    ledger = Ledger(store)
    desk = QuestionDesk(store, ledger)
    report = run_triage(
        store, ledger, desk, read_pdf, load_intake(), load_triage_rules_text()
    )
    state = cfg.agent_state_dir.name
    out = report.items
    answered = report.with_outcome("answered")
    waiting = report.needs_answer
    rejected = report.with_outcome("rejected")
    unavailable = report.with_outcome("unavailable")

    print(f"Emails kept: {len(out)}")
    not_mail = len(report.with_outcome("not_mail"))
    print(f"  not mail (settled by the program, no question): {not_mail}")
    print(f"  answered: {len(answered)}")
    for label, counter in (
        ("type", Counter(i.answer.email_type.value for i in answered if i.answer)),
        ("confidence", Counter(i.answer.confidence.value for i in answered if i.answer)),
    ):
        for name, n in sorted(counter.items()):
            print(f"    by {label} {name}: {n}")
    print(f"  waiting for an answer: {len(waiting)} "
          f"({len(report.with_outcome('asked'))} questions written now)")
    if waiting:
        print(f"    question files are in {state}/questions, answers go in {state}/answers")
    for i in waiting:
        print(f"    {i.question_id}  {i.question_file}")
    print(f"  rejected answers: {len(rejected)}")
    for i in rejected:
        print(f"    {i.question_id}: {'; '.join(i.problems)[:300]}")
        print(f"      write a corrected answer as {i.retry_file}")
    print(f"  unavailable: {len(unavailable)}")
    for i in unavailable:
        print(f"    {i.record_id[:60]}: {i.reason}")

    to_read = documents_to_read(report, report.records)
    docs = distinct_documents(report, report.records)
    print(f"\nInvoice attachments to read: {len(to_read)} "
          f"({len(docs)} distinct documents)")
    flags = invoice_flags(report, report.records)
    print(f"Flags, a person must look: {len(flags)}")
    for f in flags:
        print(f"    {f.record_id[:60]}: '{f.label[:60]}' {f.reason}")

    if show_list:
        print("\nOne line per email (sent, type, confidence, invoices, subject):")
        for i in out:
            sent = i.sent[:10] if i.sent else "no date  "
            if i.answer:
                kind = f"{i.answer.email_type.value:19s} {i.answer.confidence.value:6s} "
                kind += f"invoices {len(i.answer.invoice_attachments)}"
            else:
                kind = f"{i.outcome:19s}"
            print(f"  {sent}  {kind}  {i.subject[:60]}")
    return 0


def _read(config_path: Path, show_list: bool) -> int:
    """Write a question file for each invoice document that has none, and read the answers."""
    from apagent.io.files import LocalFileStore
    from apagent.io.pdf import read_pdf
    from apagent.io.tracker import read_tracker
    from apagent.ledger import Ledger
    from apagent.questions import QuestionDesk
    from apagent.read import answer_line, run_read
    from apagent.rules import (
        load_intake,
        load_read_rules_text,
        load_triage_rules_text,
    )
    from apagent.triage import run_triage

    cfg = load_config(config_path)
    store = LocalFileStore(cfg.agent_state_dir)
    ledger = Ledger(store)
    desk = QuestionDesk(store, ledger)
    rules = load_intake()
    # Triage first: its question files must exist and its answers are what say
    # which attachments are invoices.
    triage_report = run_triage(store, ledger, desk, read_pdf, rules, load_triage_rules_text())
    waiting_triage = len(triage_report.needs_answer)
    try:
        tracker_rows = read_tracker(cfg.tracker_path, load_companies()).rows
    except Exception as exc:  # no tracker means no examples, not a failed run
        tracker_rows = ()
        print(f"The tracker could not be read, so no vendor examples are given "
              f"({type(exc).__name__}: {str(exc)[:100]}).")
    report = run_read(store, desk, read_pdf, rules, load_read_rules_text(), triage_report,
                      tracker_rows)
    state = cfg.agent_state_dir.name

    waiting = report.needs_answer
    answered = report.with_outcome("answered")
    rejected = report.with_outcome("rejected")
    unavailable = report.with_outcome("unavailable")
    flagged = report.with_outcome("flagged")

    print(f"Triage: {len(triage_report.with_outcome('answered'))} of "
          f"{len(triage_report.items)} emails answered, {waiting_triage} still waiting "
          f"for a triage answer (those emails' invoices are not read yet).")
    print(f"\nDistinct invoice documents: {len(report.items)}")
    print(f"  answered: {len(answered)}")
    print(f"  waiting for an answer: {len(waiting)} "
          f"({len(report.with_outcome('asked'))} questions written now)")
    if waiting:
        print(f"    question files are in {state}/questions, answers go in {state}/answers")
    for i in waiting:
        print(f"    {i.question_id}  {i.question_file}")
    print(f"  rejected answers: {len(rejected)}")
    for i in rejected:
        print(f"    {i.question_id}: {'; '.join(i.problems)[:300]}")
        print(f"      write a corrected answer as {i.retry_file}")
    print(f"  unavailable, will be tried again on the next run: {len(unavailable)}")
    for i in unavailable:
        print(f"    {i.sha256[:12]}: {i.reason}")
    print(f"  not asked, a person must look: {len(flagged)}")
    for i in flagged:
        where = i.carriers[0].record_id[:50] if i.carriers else ""
        print(f"    {i.sha256[:12]} ({where}): {i.reason}")
    asked = [i for i in report.items if i.question_id is not None]
    print(f"Vendor recognised in the PDF's text: {report.vendor_recognised} of {len(asked)} "
          f"documents with a question")

    if show_list and answered:
        print("\nOne line per answered document (type, vendor, invoice no., date, total, "
              "currency, lowest confidence):")
        for i in answered:
            line = answer_line(i)
            print(f"  {line.document_type:11s} {line.vendor_name[:40]}  {line.invoice_number}  "
                  f"{line.invoice_date}  {line.total} {line.currency}  "
                  f"confidence {line.lowest_confidence}")
    return 0


def _posted(config_path: Path, show_all: bool) -> int:
    """Read-only: which tracker rows SAP's Vendor Items export already shows as posted."""
    from apagent.io.export_files import load_vendor_items
    from apagent.io.tracker import read_tracker
    from apagent.posted_run import run_posted
    from apagent.rules import load_export_rules

    cfg = load_config(config_path)
    companies = load_companies()
    items = load_vendor_items(cfg.sap_exports_dir, load_export_rules(), companies)
    tracker = read_tracker(cfg.tracker_path, companies)
    run = run_posted(tracker.rows, items)

    print(f"Tracker: {cfg.tracker_path.name}, saved {tracker.modified:%Y-%m-%d %H:%M}, "
          f"{len(tracker.rows)} rows")
    for f in items.files:
        print(f"Vendor Items: {f.file_name}, saved {f.modified:%Y-%m-%d %H:%M}: {f.rows_read} "
              f"rows, {f.rows_kept} invoices and credit memos of our companies, "
              f"{len(f.rejected)} rejected")
    for problem in items.problems:
        print(f"NOTE: {problem}")
    if run.saved is None:
        print("No Vendor Items export was found: nothing was checked (that says nothing "
              "about any invoice).")
        return 0

    def line(name: str, c) -> str:
        return (f"  {name}: {c.posted} posted in SAP, {c.probable} probably, "
                f"{c.none} not found")

    print(f"\n{run.checked} rows checked ({len(run.skipped)} without company, vendor ID or "
          f"invoice number were skipped).")
    print(line("open rows (not recorded according to the tracker)", run.open))
    print(line("other rows (recorded, paid, ...)", run.closed))
    print("A row that is not found says nothing: the export covers 12 months and numbers are "
          "typed differently.")

    def show(rows, title: str) -> None:
        print(f"\n{title}: {len(rows)}")
        for r in rows:
            amount = "" if r.amount is None else f"{r.amount:,.2f}"
            print(f"  row {r.row}  {r.company}  {(r.vendor_name or '')[:28]:28s}  "
                  f"{r.invoice_number}  {amount} {r.currency or ''}  [{r.status}]")
            for f in r.findings:
                cleared = f"cleared {f.clearing_date}" if f.clearing_date else "not cleared"
                print(f"      {f.strength}: SAP doc {f.document_number} ({f.document_type}), "
                      f"posted {f.posting_date}, {cleared}. {f.reason}")

    show([r for r in run.rows if r.is_open], "Open rows that SAP already shows")
    probable = [r for r in run.rows if not r.is_open and r.strength == "probable"]
    if show_all:
        show(probable, "Recorded rows found only as probable")
    else:
        print(f"\nRecorded rows found only as probable: {len(probable)} (--all lists them)")
    return 0


def _print_stops(items) -> None:
    """The stops grouped by flag code. A tracker duplicate is one line per tracker row
    (with the number of documents), not one per document."""
    import re
    from collections import defaultdict

    by_code: dict[str, list] = defaultdict(list)
    for i in items:
        for f in i.flags:
            if f.severity == "stop":
                by_code[f.code].append((i, f))
    print(f"\nStops: {sum(len(v) for v in by_code.values())}")
    for code, found in sorted(by_code.items(), key=lambda kv: (-len(kv[1]), kv[0])):
        print(f"\n{code} ({len(found)})")
        if code == "duplicate_tracker":
            rows: dict[int | None, list] = defaultdict(list)
            status: dict[int | None, str] = {}
            for i, f in found:
                m = re.search(r"row (\d+) \(status: ([^)]*)\)", f.text)
                key = i.tracker_row if i.tracker_row is not None else (
                    int(m.group(1)) if m else None)
                rows[key].append(i)
                if m and int(m.group(1)) == key:
                    status[key] = m.group(2)
            for key, docs in sorted(rows.items(), key=lambda kv: (kv[0] is None, kv[0] or 0)):
                first = docs[0]
                n = len({d.sha256 for d in docs})
                print(f"  row {key} ({status.get(key, '?')}): "
                      f"{(first.vendor_name or '(no vendor)')[:30]} "
                      f"{first.invoice_number or '(no number)'}, "
                      f"{n} document{'s' if n != 1 else ''}")
            continue
        for i, f in found:
            print(f"  {i.sha256[:12]}  {(i.vendor_name or '(no vendor)')[:30]}  "
                  f"{i.invoice_number or '(no number)'}  {f.text}")


def _checked(config_path: Path):
    """Read everything the checks need and run them; returns (ReadReport, ChecksReport,
    pos_read), where ``pos_read`` says whether SAP's PO list could be read (without it the
    PO's company is not used, so a company may be wrong).

    Like ``read`` it first makes sure the triage and read question files exist (the only
    thing written); the checks themselves are pure.
    """
    from apagent.check_run import run_checks
    from apagent.io.export_files import load_vendor_items
    from apagent.io.files import LocalFileStore
    from apagent.io.pdf import read_pdf
    from apagent.io.tracker import read_aws_map, read_tracker
    from apagent.ledger import Ledger
    from apagent.questions import QuestionDesk
    from apagent.read import _load_pages, run_read
    from apagent.rules import (
        load_checks,
        load_export_rules,
        load_intake,
        load_read_rules_text,
        load_triage_rules_text,
    )
    from apagent.triage import run_triage

    cfg = load_config(config_path)
    store = LocalFileStore(cfg.agent_state_dir)
    ledger = Ledger(store)
    desk = QuestionDesk(store, ledger)
    rules = load_intake()
    companies = load_companies()
    triage_report = run_triage(store, ledger, desk, read_pdf, rules, load_triage_rules_text())
    try:
        tracker_rows = read_tracker(cfg.tracker_path, companies).rows
    except Exception as exc:
        tracker_rows = ()
        print(f"The tracker could not be read, so no history is used "
              f"({type(exc).__name__}: {str(exc)[:100]}).")
    report = run_read(store, desk, read_pdf, rules, load_read_rules_text(), triage_report,
                      tracker_rows)
    records = {r.record_id: r for r in triage_report.records}
    answered = report.with_outcome("answered")
    pages: dict[str, tuple[str, ...] | None] = {}
    for i in answered:
        try:
            pages[i.sha256] = _load_pages(store, read_pdf, i.sha256)
        except Exception:
            pages[i.sha256] = None
    try:
        aws_map = read_aws_map(cfg.tracker_path)
    except Exception as exc:
        aws_map = None
        print(f"The AWS account map could not be read ({type(exc).__name__}); AWS invoices "
              f"will be stopped.")
    try:
        vendor_items = load_vendor_items(cfg.sap_exports_dir, load_export_rules(), companies)
    except Exception as exc:
        vendor_items = None
        print(f"Vendor Items could not be read ({type(exc).__name__}); no 'already posted' "
              f"check.")
    if vendor_items is not None and not vendor_items.files:
        vendor_items = None
    try:
        from apagent.exports import summarize_pos
        from apagent.io.export_files import load_exports

        exports = load_exports(cfg.sap_exports_dir, load_export_rules(), companies)
        pos = summarize_pos(exports.po_lines)
        pos_read = True
    except Exception as exc:
        pos = None
        pos_read = False
        print(f"The PO list could not be read ({type(exc).__name__}); the PO's company is "
              f"not used.")

    from apagent.aliases import ALIAS_FILE, AliasMemory, parse_memory

    memory = AliasMemory()
    try:
        if store.exists(ALIAS_FILE):
            memory = parse_memory(store.read_bytes(ALIAS_FILE).decode("utf-8", errors="replace"))
    except Exception as exc:
        print(f"The remembered vendor names could not be read ({type(exc).__name__}); none "
              f"are used.")
    result = run_checks(report, records, pages, tracker_rows, load_checks(), companies,
                        aws_map, vendor_items, pos=pos, alias_memory=memory)
    return report, result, pos_read


def _print_aliases(config_path: Path, result) -> None:
    """Show the vendor names remembered this run and add them to the memory file
    (the only thing written; the file is only ever added to)."""
    from apagent.aliases import ALIAS_FILE, append_text
    from apagent.io.files import LocalFileStore

    used = sum(1 for i in result.items if any(f.code == "vendor_remembered" for f in i.flags))
    print(f"\nInvoices that used a remembered vendor name: {used}")
    for problem in result.alias_problems:
        print(f"  {problem}")
    for c in result.alias_conflicts:
        print(f"  Not used: '{c.printed}' points to different suppliers "
              f"({', '.join(c.supplier_ids)}); a person decides.")
    print("Vendor names remembered this run:")
    if not result.learned:
        print("  (none)")
    for p in result.learned:
        print(f"  {p.printed} = {p.team_name} (supplier {p.supplier_id}), from tracker row "
              f"{p.row}, invoice {p.invoice_number}")
    if not result.learned:
        return
    store = LocalFileStore(load_config(config_path).agent_state_dir)
    try:
        existing = (store.read_bytes(ALIAS_FILE).decode("utf-8", errors="replace")
                    if store.exists(ALIAS_FILE) else "")
        store.append_text(ALIAS_FILE, append_text(existing, result.learned))
    except Exception as exc:
        print(f"The remembered names could not be saved ({type(exc).__name__}); try again.")


def _checks(config_path: Path, show_list: bool) -> int:
    """Check what Claude read from each invoice document. Writes nothing itself."""
    from collections import Counter

    report, result, _ = _checked(config_path)
    items = result.items
    print(f"Documents checked: {len(items)} (of {len(report.items)} distinct documents; only "
          f"answered ones are checked)")
    print("  by status: " + ", ".join(
        f"{s} {n}" for s, n in sorted(Counter(i.status for i in items).items())))
    print("  by confidence: " + ", ".join(
        f"{c} {n}" for c, n in sorted(Counter(i.confidence.value for i in items).items())))

    order = {"stop": 0, "flag": 1, "note": 2}
    codes: Counter[tuple[str, str]] = Counter(
        (f.severity, f.code) for i in items for f in i.flags)
    print("\nFlags by code (stops first):")
    for (severity, code), n in sorted(codes.items(), key=lambda kv: (order[kv[0][0]],
                                                                    -kv[1], kv[0][1])):
        print(f"  {severity:5s} {code}: {n}")
    _print_stops(items)
    _print_aliases(config_path, result)

    if show_list:
        print("\nOne line per document (status, company, vendor, number, date, amount, "
              "currency, confidence, flags):")
        for i in items:
            amount = "" if i.amount is None else f"{i.amount:,.2f}"
            print(f"  {i.status:6s} {i.company or '----'}  {(i.vendor_name or '')[:28]:28s}  "
                  f"{i.invoice_number or ''}  {i.invoice_date or ''}  {amount} "
                  f"{i.currency or ''}  {i.confidence.value}  "
                  f"{','.join(f.code for f in i.flags)}")
    return 0


def _file(config_path: Path, write: bool, show_list: bool) -> int:
    """Name each new invoice PDF and copy it into its company's Not Recorded folder.

    Without ``--write`` it is a trial run: it prints what would be copied and copies
    nothing. Like ``checks`` it first makes sure the question files exist.
    """
    from apagent.filing import file_invoices, list_existing, plan_filing, report_lines
    from apagent.io.files import FileBusyError, LocalFileStore, OutsideRootError
    from apagent.ledger import Ledger, LedgerCorruptError, LedgerUnavailableError
    from apagent.rules import load_naming

    cfg = load_config(config_path)
    companies = load_companies()
    agent_store = LocalFileStore(cfg.agent_state_dir)
    # This store never makes a folder: a PDF goes only into a folder that is already there.
    ap_store = LocalFileStore(cfg.sandbox_root, make_folders=False)
    try:
        _, result, pos_read = _checked(config_path)
        existing = list_existing(ap_store, companies)
        ledger = Ledger(agent_store)
    except (OutsideRootError, FileBusyError) as exc:
        print(f"A folder could not be listed just now ({type(exc).__name__}: {exc}); nothing "
              "was copied. Try again.")
        return 1
    except (LedgerUnavailableError, LedgerCorruptError) as exc:
        print(f"The ledger could not be used ({exc}); nothing was copied. A person needs "
              "to look at the ledger in the _agent folder.")
        return 1

    stop = False
    for folder in existing.missing:
        print(f"This folder is not there (or is not a folder): {folder}")
    if existing.missing:
        print("The check for copies the team already has would be incomplete.")
        stop = write
    if not pos_read:
        print("Warning: the PO list decides the company, and it could not be read, so a "
              "company may be wrong.")
        stop = stop or write
    if stop:
        print("REAL RUN REFUSED: nothing was copied. Fix the above, or leave out --write for "
              "a trial run.")
        return 1

    plan = plan_filing(result.items, existing.files, companies, load_naming())
    report = file_invoices(plan, agent_store, ap_store, ledger, companies, write=write)
    print(f"PDFs already in the companies' AP folders: {len(existing.files)}")
    print("REAL RUN: new invoice PDFs are copied into Not Recorded." if write else
          "TRIAL RUN: nothing is copied. Add --write to copy.")
    for line in report_lines(report, show_list):
        print(line)
    return 1 if report.stopped else 0


def _command_modules():
    """The M4 commands that live in their own module (``add_parser`` and ``run``)."""
    from apagent import cli_folders, cli_moves, cli_sweep

    return (cli_folders, cli_sweep, cli_moves)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="apagent", description="AP Agent (Local Phase, Stage A)")
    parser.add_argument("--version", action="version", version=__version__)
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG, help="path to local.toml")
    sub = parser.add_subparsers(dest="command")
    sub.add_parser("check", help="show which sandbox folders are present (read-only)")
    match = sub.add_parser(
        "match",
        help="match the tracker's open rows to the SAP exports and compare with the GR "
        "column (read-only, writes nothing)",
    )
    match.add_argument("--today", type=date.fromisoformat, default=None,
                       help="the day the exports must be from, YYYY-MM-DD (default: today)")
    match.add_argument("--all", action="store_true", help="also list the rows that agree")
    collect = sub.add_parser(
        "collect",
        help="read the emails in 00 Inbox and report what was found (read-only, writes "
        "nothing unless --keep is given)",
    )
    collect.add_argument("--list", action="store_true", help="also list one line per email")
    collect.add_argument(
        "--keep",
        action="store_true",
        help="WRITES into _agent: keep each distinct PDF and a record of each email there "
        "(never overwrites; a rerun adds only what is new; the inbox is only read)",
    )
    triage = sub.add_parser(
        "triage",
        help="WRITES question files into _agent for each kept email that has none (never "
        "overwrites) and reads the answer files; nothing else is written",
    )
    triage.add_argument("--list", action="store_true", help="also list one line per email")
    read = sub.add_parser(
        "read",
        help="WRITES question files into _agent for each invoice document that has none "
        "(never overwrites; it runs triage first, which writes its own question files) and "
        "reads the answer files; the tracker is only read",
    )
    read.add_argument("--list", action="store_true",
                      help="also list one line per answered document")
    posted = sub.add_parser(
        "posted",
        help="compare the tracker's rows with SAP's Vendor Items export and list the open "
        "rows SAP already shows as posted (read-only, writes nothing)",
    )
    posted.add_argument("--all", action="store_true",
                        help="also list the recorded rows found only as probable")
    checks = sub.add_parser(
        "checks",
        help="check what Claude read from each invoice document: vendor, company, totals, "
        "dates, duplicates, bank wording, AWS (it runs triage and read first, which write "
        "question files; the checks themselves write nothing)",
    )
    checks.add_argument("--list", action="store_true", help="also list one line per document")
    file = sub.add_parser(
        "file",
        help="name each new invoice PDF and copy it into its company's Not Recorded folder "
        "in the sandbox (a trial run that copies nothing unless --write is given; never "
        "overwrites; it runs triage, read and the checks first)",
    )
    file.add_argument("--write", action="store_true",
                      help="WRITES: really copy the PDFs (in the ledger before and after)")
    file.add_argument("--list", action="store_true",
                      help="also list the invoices that are already in the tracker or filed")
    commands = {}
    for module in _command_modules():
        commands[module.add_parser(sub).prog.rsplit(" ", 1)[-1]] = module
    args = parser.parse_args(argv)
    if args.command in commands:
        return commands[args.command].run(args)
    if args.command == "file":
        return _file(args.config, args.write, args.list)
    if args.command == "checks":
        return _checks(args.config, args.list)
    if args.command == "posted":
        return _posted(args.config, args.all)
    if args.command == "read":
        return _read(args.config, args.list)
    if args.command == "collect":
        return _collect(args.config, args.list, args.keep)
    if args.command == "triage":
        return _triage(args.config, args.list)
    if args.command == "check":
        return _check(args.config)
    if args.command == "match":
        return _match(args.config, args.today or date.today(), args.all)
    parser.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
