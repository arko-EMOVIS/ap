"""Read the inputs of the invoice checks and run them (plan §4.1 #4).

Moved out of ``__main__._checked`` so the review can call it with the tracker it has already
read. Everything that could not be read comes back in ``problems`` (plain words); nothing is
printed. The only thing written is the triage and read question files, as before.
"""

from __future__ import annotations

from pathlib import Path

from apagent.config import load_config
from apagent.io.tracker import TrackerRead
from apagent.rules import load_companies


def gather_checks(config_path: Path, tracker: TrackerRead | None = None):
    """Read everything the checks need and run them; returns (ReadReport, ChecksReport,
    pos_read, problems). ``problems`` says in plain words what could not be read (nothing is
    printed here). ``tracker``: the tracker the caller has already read; when None it is read
    here, and a failed read is a problem and the checks run without tracker history.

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

    problems: list[str] = []
    cfg = load_config(config_path)
    store = LocalFileStore(cfg.agent_state_dir)
    ledger = Ledger(store)
    desk = QuestionDesk(store, ledger)
    rules = load_intake()
    companies = load_companies()
    triage_report = run_triage(store, ledger, desk, read_pdf, rules, load_triage_rules_text())
    if tracker is not None:
        tracker_rows = tracker.rows
    else:
        try:
            tracker_rows = read_tracker(cfg.tracker_path, companies).rows
        except Exception as exc:
            tracker_rows = ()
            problems.append(
                f"The tracker could not be read, so no history is used "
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
        problems.append(
            f"The AWS account map could not be read ({type(exc).__name__}); AWS invoices "
            f"will be stopped.")
    try:
        vendor_items = load_vendor_items(cfg.sap_exports_dir, load_export_rules(), companies)
    except Exception as exc:
        vendor_items = None
        problems.append(
            f"Vendor Items could not be read ({type(exc).__name__}); no 'already posted' "
            f"check.")
    if vendor_items is not None and not vendor_items.files:
        vendor_items = None
        problems.append(
            "No Vendor Items file was found, so the 'already posted' check was not run.")
    try:
        from apagent.exports import summarize_pos
        from apagent.io.export_files import load_exports

        exports = load_exports(cfg.sap_exports_dir, load_export_rules(), companies)
        pos = summarize_pos(exports.po_lines)
        pos_read = True
    except Exception as exc:
        pos = None
        pos_read = False
        problems.append(
            f"The PO list could not be read ({type(exc).__name__}); the PO's company is "
            f"not used.")

    from apagent.aliases import ALIAS_FILE, AliasMemory, parse_memory

    memory = AliasMemory()
    try:
        if store.exists(ALIAS_FILE):
            memory = parse_memory(store.read_bytes(ALIAS_FILE).decode("utf-8", errors="replace"))
    except Exception as exc:
        problems.append(
            f"The remembered vendor names could not be read ({type(exc).__name__}); none "
            f"are used.")
    result = run_checks(report, records, pages, tracker_rows, load_checks(), companies,
                        aws_map, vendor_items, pos=pos, alias_memory=memory)
    return report, result, pos_read, tuple(problems)
