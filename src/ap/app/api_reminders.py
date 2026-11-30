"""The bridge for Reminders (AP_Design.md 5.7):
the reminder emails to requestors through Outlook.

In the skeleton nothing is sent and Outlook is not touched: *Save Drafts* writes one ``.eml``
per person into ``<automation>/AP App/Reminder Drafts/<date>/`` and records the lines as
drafted. Sending comes after Arko's OK (P7). The logic is in ``ap.app.reminders_service``.
"""

from __future__ import annotations

import logging
from typing import Any, Literal

from pydantic import BaseModel, Field, ValidationError

from ap.app import reminders_service as rs
from ap.app.bridge_base import ApiParts, _api, _invalid, error
from ap.io.store import PROGRAM
from ap.remind_rules import RemindRules, load_remind

# Calls recorded for the browser preview by ``scripts/make_mock_data.py``: (method, args), each
# run on the demo world and written to ``ui/app/mock/recorded/reminders.js``. The first call of a
# method also answers that method when the page passes other arguments.
RECORD: list[tuple[str, tuple]] = [
    ("reminders_overview", ("test",)),
    ("reminders_overview", ("draft",)),
    ("reminders_overview", ("send",)),
    *[("reminders_preview", (name, mode, []))
      for mode in ("test", "draft", "send")
      for name in ("Alex Placeholder", "Jordan Demo", "Pat Example", "Robin Testcase",
                   "Riley Retired", "Sam Sample", "Taylor Mockup", rs.CHECK_NAME)],
    ("reminder_history", (1,)),
]

log = logging.getLogger(__name__)
NAME_MAX = 120
SEND_LATER = (
    "Sending from AP is not switched on yet. For now, save the drafts and send them from Outlook.")
KEY = r"^[0-9]+:[0-9]+:[a-z_]+$"


class _OverviewIn(BaseModel):
    mode: Literal["test", "draft", "send"] = "draft"


class _PreviewIn(_OverviewIn):
    person: str = Field(min_length=1, max_length=200)
    skipped: list[str] = Field(default_factory=list, max_length=500)


class _DraftsIn(_OverviewIn):
    skipped: list[str] = Field(default_factory=list, max_length=500)
    people: list[str] | None = Field(default=None, max_length=500)


class _HistoryIn(BaseModel):
    invoice_id: int = Field(ge=1, strict=True)


def _valid_keys(keys: list[str]) -> bool:
    import re

    return all(re.fullmatch(KEY, k) for k in keys)


class RemindersApi(ApiParts):
    """Reminders (AP_Design.md 5.7). Every public method is decorated ``@_api()``."""

    def _reminder_world(self, mode: str) -> dict[str, Any]:
        store = self._store
        assert store is not None
        rules: RemindRules = load_remind()
        today = self._today()
        people = rs.directory(store.records("settings", "person"))
        recs = (store.records(rs.AREA, "sent", latest_only=False)
                + store.records(rs.AREA, "drafted", latest_only=False))
        sent = rs.sent_records(recs)
        items = rs.build_items(store.list_invoices(), rs.receptors(
            store.records(rs.AREA, "receptor")), sent, today,
            count_drafts=rules.app.drafts_count_as_sent)
        bundles = rs.group_by_person(items, people, sent, today, rules, mode)
        me = people.get(self._config.user_name.casefold()) if self._config else None
        return {"rules": rules, "today": today, "people": people, "bundles": bundles,
                "user_email": me.email if me else None}

    @_api()
    def reminders_overview(self, mode: str = "draft") -> dict[str, Any]:
        """The people due a reminder, with counts and a status word each."""
        try:
            args = _OverviewIn(mode=mode)
        except ValidationError as exc:
            return _invalid(exc)
        if self._store is None or self._config is None:
            return error("no_database", "There is no database yet.")
        w = self._reminder_world(args.mode)
        rules, bundles = w["rules"], w["bundles"]
        people_out = []
        for b in bundles:
            counts = rs.counts_by_kind(b.items)
            people_out.append({
                "person": b.person, "status": b.status, "note": b.status_note,
                "has_email": bool(b.email), "manager": b.manager,
                "counts": counts, "lines": len(b.items),
                "invoices": len({i.invoice_id for i in b.items}),
                "last_emailed": b.last_emailed.isoformat() if b.last_emailed else None,
                "manager_copy": (args.mode != "test" and bool(b.manager_email)
                                 and bool(rs.manager_copy(b.items, rules))),
            })
        ready = [p for p in people_out if p["status"] == "Ready"]
        return {
            "mode": args.mode, "people": people_out,
            "summary": {"people": len(people_out), "ready": len(ready),
                        "held": sum(p["status"] == "Held" for p in people_out),
                        "check": sum(p["status"] == "Check" for p in people_out),
                        "lines": sum(p["lines"] for p in people_out)},
            "days_between": rules.rules.days_between,
            "wording_placeholder": not rules.app.wording_approved,
            "test_address": bool(w["user_email"]),
            "send": {"enabled": False, "reason": SEND_LATER},
            "kinds": {k: rs._heading(rules, k) for k in rs.KINDS},
        }

    @_api()
    def reminders_preview(self, person: str, mode: str = "draft",
                          skipped: list[str] | None = None) -> dict[str, Any]:
        """The email for one person as it would be sent, and their lines (each skippable)."""
        try:
            args = _PreviewIn(person=person, mode=mode, skipped=skipped or [])
        except ValidationError as exc:
            return _invalid(exc)
        if not _valid_keys(args.skipped):
            return error("invalid_input", "That skipped line is not valid.")
        if self._store is None or self._config is None:
            return error("no_database", "There is no database yet.")
        w = self._reminder_world(args.mode)
        wanted = args.person.casefold()
        bundle = next((b for b in w["bundles"] if b.person.casefold() == wanted), None)
        if bundle is None:
            return error("not_found", "Nobody due a reminder has that name.")
        rules, today = w["rules"], w["today"]
        email = rs.render_email(bundle, args.skipped, rules, today, mode=args.mode,
                                user_email=w["user_email"], user_name=self._config.user_name)
        skip = set(args.skipped)
        lines = [{
            "key": i.key, "invoice_id": i.invoice_id, "kind": i.kind,
            "kind_label": rs._heading(rules, i.kind), "vendor": i.vendor,
            "invoice_number": i.invoice_number, "po": i.po,
            "amount": rs.money_text(i.amount), "invoice_amount": rs.money_text(i.invoice_amount),
            "currency": i.currency, "days_waiting": i.days_waiting, "reminder_no": i.sent_count + 1,
            "last_sent": i.last_sent.isoformat() if i.last_sent else None,
            "skipped": i.key in skip, "attachments": [] if i.kind == "pending_approval" else
            [p.rsplit("/", 1)[-1] for p in i.pdfs],
        } for i in bundle.items]
        out: dict[str, Any] = {
            "person": bundle.person, "status": bundle.status, "note": bundle.status_note,
            "email_address": bundle.email, "manager": bundle.manager, "lines": lines,
            "warnings": bundle.warnings,
            "placeholder_wording": not rules.app.wording_approved, "mode": args.mode,
        }
        if email is None:
            out.update(email=None)
        else:
            out["email"] = {
                "subject": email.subject, "to": email.to or None, "cc": list(email.cc),
                "html": email.html, "attachments": list(email.attachment_names),
                "manager_reason": email.manager_reason,
                "manager_missing": bool(email.manager_reason is None and bundle.manager is None
                                        and rs.manager_copy(bundle.items, rules)),
            }
            if args.mode == "test" and not w["user_email"]:
                out["note"] = "Test emails go to you, and your own email is not in the Directory."
        return out

    @_api()
    def reminders_save_drafts(self, mode: str = "draft", skipped: list[str] | None = None,
                              people: list[str] | None = None) -> dict[str, Any]:
        """Write one ``.eml`` per person (new files, never overwritten) and record the lines as
        drafted. Test mode writes them to the user, marked TEST, and records nothing."""
        try:
            args = _DraftsIn(mode=mode, skipped=skipped or [], people=people)
        except ValidationError as exc:
            return _invalid(exc)
        if args.mode == "send":
            return error("send_not_ready", SEND_LATER)
        if not _valid_keys(args.skipped):
            return error("invalid_input", "That skipped line is not valid.")
        if self._store is None or self._config is None:
            return error("no_database", "There is no database yet.")
        w = self._reminder_world(args.mode)
        today = w["today"]
        if args.mode == "test" and not w["user_email"]:
            return error("no_test_address", "Test emails go to you: add your own email to the "
                         "Directory first.")
        want = {p.casefold() for p in args.people} if args.people is not None else None
        folder = rs.drafts_folder(self._config, today)
        saved: list[dict[str, Any]] = []
        left_out: list[dict[str, str]] = []
        for b in w["bundles"]:
            if want is not None and b.person.casefold() not in want:
                continue
            if b.status != "Ready":
                left_out.append({"person": b.person, "reason": b.status_note or b.status})
                continue
            try:
                done = self._save_one(b, args, w, folder)
            except Exception:
                log.exception("could not save the draft for one person")
                left_out.append({"person": b.person, "reason":
                                 "AP could not save this draft; the others went on."})
                continue
            if isinstance(done, str):
                left_out.append({"person": b.person, "reason": done})
            else:
                saved.append(done)
        return {"mode": args.mode, "saved": saved, "left_out": left_out,
                "folder": folder.relative_to(self._config.sandbox_root).as_posix(),
                "recorded": args.mode == "draft"}

    def _save_one(self, b: rs.Bundle, args: _DraftsIn, w: dict[str, Any],
                  folder: Any) -> dict[str, Any] | str:
        """One person's draft file and records. Returns the saved row, or the reason it was
        left out."""
        assert self._config is not None and self._store is not None
        rules, today, store = w["rules"], w["today"], self._store
        email = rs.render_email(b, args.skipped, rules, today, mode=args.mode,
                                user_email=w["user_email"], user_name=self._config.user_name)
        if email is None:
            return "Every line is skipped."
        data = rs.eml_bytes(email, rules.app.sender, self._config)
        stem = f"{rs.clean_header(b.person)[:NAME_MAX]} {today:%Y-%m-%d}"
        path = rs.save_draft(self._config, folder, stem, data,
                             "TEST " if args.mode == "test" else "")
        rel = path.relative_to(self._config.sandbox_root).as_posix()
        if args.mode == "draft":
            with store.transaction():
                for item in b.items:
                    if item.key not in email.lines:
                        continue
                    store.add_record(
                        rs.AREA, "drafted", f"{today.isoformat()}|{item.key}",
                        {"item_key": item.key, "person": b.person, "to": email.to,
                         "cc": list(email.cc), "kind": item.kind, "line_no": item.line_no,
                         "reminder_no": item.sent_count + 1, "mode": "drafted",
                         "sent_on": today.isoformat(), "amount": rs.money_text(item.amount),
                         "currency": item.currency, "file": path.name},
                        by=self._config.user_name or PROGRAM, invoice_id=item.invoice_id)
        return {"person": b.person, "file": rel, "lines": len(email.lines), "to": email.to,
                "cc": list(email.cc)}

    @_api()
    def reminders_send(self) -> dict[str, Any]:
        """Sending through Outlook: not built until Arko says so."""
        return error("send_not_ready", SEND_LATER)

    @_api()
    def reminders_confirm_sent(self) -> dict[str, Any]:
        """Counting follow-ups from Outlook's Sent Items: not built until Arko says so."""
        return error("send_not_ready", SEND_LATER)

    @_api()
    def reminder_history(self, invoice_id: int) -> dict[str, Any]:
        """Every reminder recorded for one invoice (sent or only drafted), newest first."""
        try:
            args = _HistoryIn(invoice_id=invoice_id)
        except ValidationError as exc:
            return _invalid(exc)
        if self._store is None:
            return error("no_database", "There is no database yet.")
        recs = (self._store.records(rs.AREA, "sent", invoice_id=args.invoice_id, latest_only=False)
                + self._store.records(rs.AREA, "drafted", invoice_id=args.invoice_id,
                                      latest_only=False))
        rows = [rs.history_row(r) for r in recs]
        rows.sort(key=lambda r: r["at"], reverse=True)
        return {"invoice_id": args.invoice_id, "reminders": rows}
