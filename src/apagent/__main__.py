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
    others = source.other_entries()
    print(f"Other entries in the inbox folder (not emails, not read): {len(others)}")
    for name in others:
        print(f"    {name[:80]}")
    return 0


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
    args = parser.parse_args(argv)
    if args.command == "collect":
        return _collect(args.config, args.list, args.keep)
    if args.command == "check":
        return _check(args.config)
    if args.command == "match":
        return _match(args.config, args.today or date.today(), args.all)
    parser.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
