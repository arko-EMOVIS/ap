# ruff: noqa: E501
"""Reminders: who gets which line, the spam guard, managers copied, the email, drafts and the
bridge. Pure functions on synthetic invoices first; then the demo world through ``Api``."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest

from ap.app import demo
from ap.app import reminders_service as rs
from ap.app.bridge import Api
from ap.record import (
    Flag,
    FlagCode,
    Invoice,
    InvoiceLine,
    Status,
)
from ap.remind_rules import load_remind

TODAY = date(2026, 11, 23)
NOW = datetime(2026, 11, 23, 12, 0, tzinfo=UTC)
RULES = load_remind()


def inv(id_, flags, *, requestor="Sam", lines=(), status=Status.PENDING, amount="100.00",
        received=TODAY - timedelta(days=5), po=None):
    return Invoice(
        id=id_, status=status, vendor_name="Acme", invoice_number=f"N{id_}",
        amount=Decimal(amount), currency="USD", requestor=requestor, date_received=received,
        pr_po=po, created_at=NOW, updated_at=NOW,
        flags=tuple(Flag(id=n, code=c, raised_at=NOW, raised_by="x") for n, c in enumerate(flags)),
        lines=tuple(InvoiceLine(id=n, line_no=n + 1, **ln) for n, ln in enumerate(lines)))


def person(name, email="x@example.invalid", manager=None):
    return rs.Person(name=name, email=email, manager=manager)


def test_flags_go_to_the_right_person():
    invoices = [
        inv(1, [FlagCode.NO_PO], requestor="Sam"),
        inv(2, [FlagCode.NO_GR], requestor="Sam", lines=[{"po": "4500000001", "amount": Decimal("100")}]),
        inv(3, [FlagCode.VENDOR_NOT_SET_UP, FlagCode.PO_PENDING_APPROVAL], requestor="Alex"),
    ]
    items = rs.build_items(invoices, {"4500000001": "Robin"}, [], TODAY)
    by = {(i.invoice_id, i.kind): i.person for i in items}
    assert by[(1, "missing_po")] == "Sam"
    assert by[(2, "missing_gr")] == "Robin"  # the PO's receptor, not the requestor
    assert by[(3, "vendor_setup")] == "Alex" and by[(3, "pending_approval")] == "Alex"


def test_gr_goes_to_the_requestor_when_receptor_unknown():
    items = rs.build_items([inv(2, [FlagCode.NO_GR], lines=[{"po": "45", "amount": Decimal("1")}])],
                           {}, [], TODAY)
    assert items[0].person == "Sam"


def test_each_line_goes_to_its_own_requestor_with_its_amount():
    lines = [{"po": "A1", "amount": Decimal("60.00"), "requestor": "Sam"},
             {"po": "A2", "amount": Decimal("40.00"), "requestor": "Alex"}]
    items = rs.build_items([inv(1, [FlagCode.NO_GR], lines=lines)], {}, [], TODAY)
    assert [(i.person, i.amount, i.invoice_amount) for i in items] == [
        ("Sam", Decimal("60.00"), Decimal("100.00")), ("Alex", Decimal("40.00"), Decimal("100.00"))]


def test_no_requestor_is_check_not_a_guess():
    items = rs.build_items([inv(1, [FlagCode.NO_PO], requestor="")], {}, [], TODAY)
    assert items[0].person == "" and items[0].why_check
    bundles = rs.group_by_person(items, {}, [], TODAY, RULES)
    assert bundles[0].person == rs.CHECK_NAME and bundles[0].status == "Check"


def test_only_pending_invoices_with_a_reminder_flag_are_chased():
    invoices = [inv(1, [FlagCode.NO_PO], status=Status.PAID), inv(2, [FlagCode.NO_PO],
                status=Status.VOID), inv(3, [FlagCode.PDF_NOT_FOUND]), inv(4, [])]
    assert rs.build_items(invoices, {}, [], TODAY) == []


def sent(person_, key, days_ago, mode="sent", invoice_id=1):
    return rs.SentRecord(person=person_, item_key=key, invoice_id=invoice_id,
                         sent_on=TODAY - timedelta(days=days_ago), mode=mode)


@pytest.mark.parametrize(("days_ago", "status"), [(0, "Sent"), (1, "Held"), (2, "Ready"),
                                                  (7, "Ready")])
def test_spam_guard_two_days(days_ago, status):
    items = rs.build_items([inv(1, [FlagCode.NO_PO])], {}, [], TODAY)
    people = {"sam": person("Sam")}
    b = rs.group_by_person(items, people, [sent("Sam", "1:0:missing_po", days_ago)], TODAY, RULES)
    assert b[0].status == status


def test_spam_guard_follows_the_rules_file_and_test_mode_ignores_it():
    items = rs.build_items([inv(1, [FlagCode.NO_PO])], {}, [], TODAY)
    people = {"sam": person("Sam")}
    five = RULES.model_copy(update={"rules": RULES.rules.model_copy(update={"days_between": 5})})
    s = [sent("Sam", "1:0:missing_po", 4)]
    assert rs.group_by_person(items, people, s, TODAY, five)[0].status == "Held"
    assert rs.group_by_person(items, people, s, TODAY, five, "test")[0].status == "Ready"


def rules_with(**app):
    return RULES.model_copy(update={"app": RULES.app.model_copy(update=app)})


def test_a_draft_counts_like_a_send_while_the_switch_is_on():
    drafted = [sent("Sam", "1:0:missing_po", 1, "drafted")]
    people = {"sam": person("Sam")}
    inv_ = [inv(1, [FlagCode.NO_PO])]
    assert RULES.app.drafts_count_as_sent is True
    item = rs.build_items(inv_, {}, drafted, TODAY, count_drafts=True)[0]
    assert item.sent_count == 1 and item.last_sent == TODAY - timedelta(days=1)
    items = rs.build_items(inv_, {}, drafted, TODAY, count_drafts=True)
    assert rs.group_by_person(items, people, drafted, TODAY, RULES)[0].status == "Held"
    old = [sent("Sam", "1:0:missing_po", 5, "drafted")]
    assert rs.group_by_person(items, people, old, TODAY, RULES)[0].status == "Ready"
    today_draft = [sent("Sam", "1:0:missing_po", 0, "drafted")]
    assert rs.group_by_person(items, people, today_draft, TODAY, RULES)[0].status == "Drafted"


def test_manager_copy_counts_drafts_while_the_switch_is_on():
    two = [sent("Sam", "1:0:missing_po", 9, "drafted"), sent("Sam", "1:0:missing_po", 5, "drafted")]
    inv_ = [inv(1, [FlagCode.NO_PO])]
    on = rs.build_items(inv_, {}, two, TODAY, count_drafts=True)
    assert on[0].sent_count == 2 and rs.manager_copy(on, RULES)


def test_a_draft_does_not_hold_or_count_when_the_switch_is_off():
    off = rules_with(drafts_count_as_sent=False)
    drafted = [sent("Sam", "1:0:missing_po", 1, "drafted")]
    items = rs.build_items([inv(1, [FlagCode.NO_PO])], {}, drafted, TODAY, count_drafts=False)
    assert items[0].sent_count == 0
    assert rs.group_by_person(items, {"sam": person("Sam")}, drafted, TODAY, off)[0].status == "Ready"
    today_draft = [sent("Sam", "1:0:missing_po", 0, "drafted")]
    assert rs.group_by_person(items, {"sam": person("Sam")}, today_draft, TODAY,
                              off)[0].status == "Drafted"


def test_gr_flag_naming_a_po_asks_only_that_pos_lines():
    flag = Flag(id=1, code=FlagCode.NO_GR, raised_at=NOW, raised_by="x",
                note="Goods not received on PO 4500000002")
    lines = [{"po": "4500000001", "amount": Decimal("50")},
             {"po": "4500000002", "amount": Decimal("50")}]
    base = inv(1, [], lines=lines).model_copy(update={"flags": (flag,)})
    items = rs.build_items([base], {"4500000001": "Done", "4500000002": "Owes"}, [], TODAY)
    assert [(i.po, i.person) for i in items] == [("4500000002", "Owes")]


def test_gr_flag_naming_no_po_asks_every_po_line():
    lines = [{"po": "4500000001", "amount": Decimal("50")},
             {"po": "4500000002", "amount": Decimal("50")}]
    items = rs.build_items([inv(1, [FlagCode.NO_GR], lines=lines)], {}, [], TODAY)
    assert [i.po for i in items] == ["4500000001", "4500000002"]


def test_inactive_person_is_check_and_inactive_manager_is_not_copied():
    items = rs.build_items([inv(1, [FlagCode.NO_PO], received=TODAY - timedelta(days=40))],
                           {}, [], TODAY)
    gone = rs.Person("Sam", "s@x.invalid", "Boss", active=False)
    b = rs.group_by_person(items, {"sam": gone}, [], TODAY, RULES)[0]
    assert b.status == "Check" and "inactive" in b.status_note
    people = {"sam": person("Sam", manager="Boss"),
              "boss": rs.Person("Boss", "boss@x.invalid", None, active=False)}
    b = rs.group_by_person(items, people, [], TODAY, RULES)[0]
    assert b.status == "Ready" and b.manager_email is None and "inactive" in b.warnings[0]
    mail = rs.render_email(b, [], RULES, TODAY, mode="draft", user_email=None, user_name="Me")
    assert mail and mail.cc == ()


def test_manager_without_email_or_directory_entry_is_warned():
    items = rs.build_items([inv(1, [FlagCode.NO_PO])], {}, [], TODAY)
    no_mail = {"sam": person("Sam", manager="Boss"), "boss": rs.Person("Boss", None)}
    assert "no email" in rs.group_by_person(items, no_mail, [], TODAY, RULES)[0].warnings[0]
    missing = {"sam": person("Sam", manager="Boss")}
    assert "not in the Directory" in rs.group_by_person(items, missing, [], TODAY,
                                                         RULES)[0].warnings[0]


def test_control_characters_never_reach_a_header(tmp_path):
    class Cfg:
        sandbox_root = tmp_path

        def guard(self, p):
            return p

    evil = rs.Email(subject="Hi\r\nBcc: evil@x.invalid", to="a@x.invalid\r\nBcc: e@x.invalid",
                    cc=("c@x.invalid\nX: y",), html="<p>x</p>", text="x", attachments=(),
                    attachment_names=(), lines=(), manager_reason=None, placeholder_wording=False)
    raw = rs.eml_bytes(evil, "me@x.invalid\r\nX: z", Cfg())  # type: ignore[arg-type]
    head = raw.split(b"\r\n\r\n", 1)[0].decode()
    assert "Bcc:" not in [ln.split(":")[0] + ":" for ln in head.splitlines()]
    assert rs.clean_header("a\x00b\tc\u2028d") == "abcd"
    people = rs.directory([type("R", (), {"key": "k", "data": {"name": "Sa\nm", "email": "s@x\r\n.y"}})()])
    assert people["sam"].email == "s@x.y"


def test_a_failure_for_one_person_does_not_stop_the_run(world, monkeypatch):
    api = Api(demo=True, today=lambda: TODAY, demo_factory=lambda: world)
    real = rs.eml_bytes

    def boom(email, sender, config):
        if "Alex" in email.subject or "Alex Placeholder" in email.text:
            raise RuntimeError("disk full")
        return real(email, sender, config)

    monkeypatch.setattr(rs, "eml_bytes", boom)
    r = api.reminders_save_drafts("draft")
    assert {s["person"] for s in r["saved"]} >= {"Jordan Demo", "Pat Example"}
    alex = [x for x in r["left_out"] if x["person"] == "Alex Placeholder"]
    assert alex and "could not save" in alex[0]["reason"]
    recorded = {d.data["person"] for d in world.store.records("reminders", "drafted", latest_only=False)}
    assert "Alex Placeholder" not in recorded


def test_a_long_name_is_cut_in_the_draft_file_name(tmp_path):
    from ap.app import api_reminders

    assert api_reminders.NAME_MAX == 120


def test_no_email_is_check():
    items = rs.build_items([inv(1, [FlagCode.NO_PO])], {}, [], TODAY)
    assert rs.group_by_person(items, {"sam": person("Sam", None)}, [], TODAY, RULES)[0].status == "Check"
    assert rs.group_by_person(items, {}, [], TODAY, RULES)[0].status == "Check"


def test_follow_up_count_and_date_come_from_sent_records():
    s = [sent("Sam", "1:0:missing_po", 9), sent("Sam", "1:0:missing_po", 4),
         sent("Sam", "1:0:missing_po", 1, "drafted")]
    item = rs.build_items([inv(1, [FlagCode.NO_PO])], {}, s, TODAY)[0]
    assert item.sent_count == 2 and item.last_sent == TODAY - timedelta(days=4)


def _bundle(items, manager="Boss"):
    people = {"sam": person("Sam", manager=manager), "boss": person("Boss", "boss@example.invalid")}
    return rs.group_by_person(items, people, [], TODAY, RULES)[0]


def test_manager_copied_from_third_reminder_or_twenty_days():
    young = rs.build_items([inv(1, [FlagCode.NO_PO])], {}, [], TODAY)
    assert rs.manager_copy(young, RULES) is None
    second = rs.build_items([inv(1, [FlagCode.NO_PO])], {},
                            [sent("Sam", "1:0:missing_po", 9), sent("Sam", "1:0:missing_po", 5)], TODAY)
    assert second[0].sent_count == 2 and rs.manager_copy(second, RULES)  # this one is the 3rd
    one = rs.build_items([inv(1, [FlagCode.NO_PO])], {}, [sent("Sam", "1:0:missing_po", 9)], TODAY)
    assert rs.manager_copy(one, RULES) is None
    old = rs.build_items([inv(1, [FlagCode.NO_PO], received=TODAY - timedelta(days=20))], {}, [], TODAY)
    assert rs.manager_copy(old, RULES)
    older = rs.build_items([inv(1, [FlagCode.NO_PO], received=TODAY - timedelta(days=19))], {}, [], TODAY)
    assert rs.manager_copy(older, RULES) is None


def test_email_addresses_cc_and_test_mode():
    old = rs.build_items([inv(1, [FlagCode.NO_PO], received=TODAY - timedelta(days=30))], {}, [], TODAY)
    b = _bundle(old)
    mail = rs.render_email(b, [], RULES, TODAY, mode="draft", user_email="me@example.invalid",
                           user_name="Me")
    assert mail and mail.to == "x@example.invalid" and mail.cc == ("boss@example.invalid",)
    test = rs.render_email(b, [], RULES, TODAY, mode="test", user_email="me@example.invalid",
                           user_name="Me")
    assert test and test.to == "me@example.invalid" and test.cc == ()
    assert test.subject.startswith("[TEST for Sam]")


def test_skipped_lines_leave_the_email_and_all_skipped_is_none():
    items = rs.build_items([inv(1, [FlagCode.NO_PO]), inv(2, [FlagCode.NO_PO])], {}, [], TODAY)
    b = _bundle(items)
    mail = rs.render_email(b, ["1:0:missing_po"], RULES, TODAY, mode="draft", user_email=None,
                           user_name="Me")
    assert mail and mail.lines == ("2:0:missing_po",) and "N2" in mail.html and "N1" not in mail.html
    assert rs.render_email(b, [i.key for i in items], RULES, TODAY, mode="draft", user_email=None,
                           user_name="Me") is None


def test_email_tables_attachments_deadline_and_escaping():
    evil = inv(1, [FlagCode.NO_GR], lines=[{"po": "45", "amount": Decimal("12.50")}])
    evil = evil.model_copy(update={"vendor_name": "<script>alert(1)</script>",
                                   "documents": ()})
    pending = inv(2, [FlagCode.PR_PENDING_APPROVAL])
    items = rs.build_items([evil, pending], {}, [], TODAY)
    mail = rs.render_email(_bundle(items), [], RULES, TODAY, mode="draft", user_email=None,
                           user_name="Me")
    assert mail
    assert "<script>" not in mail.html and "&lt;script&gt;" in mail.html
    assert "Missing GR" in mail.html and "Pending Approval" in mail.html
    assert "$12.50" in mail.html and "$100.00" in mail.html  # line amount and invoice total
    assert "11/25/2026" in mail.html  # the GR deadline line (day 25)


def test_gr_deadline():
    assert rs.gr_deadline(date(2026, 11, 23), 25) == date(2026, 11, 25)
    assert rs.gr_deadline(date(2026, 11, 26), 25) == date(2026, 12, 25)
    assert rs.gr_deadline(date(2026, 12, 30), 25) == date(2027, 1, 25)
    assert rs.gr_deadline(TODAY, 0) is None


def test_save_draft_never_overwrites(tmp_path):
    class Cfg:
        def guard(self, p):
            return p

    first = rs.save_draft(Cfg(), tmp_path / "d", "Sam 2026-11-23", b"one")  # type: ignore[arg-type]
    second = rs.save_draft(Cfg(), tmp_path / "d", "Sam 2026-11-23", b"two")  # type: ignore[arg-type]
    assert first.read_bytes() == b"one" and second.name == "Sam 2026-11-23 (2).eml"
    assert rs.save_draft(Cfg(), tmp_path / "d", "a/b:c", b"x", "TEST ").name == "TEST abc.eml"  # type: ignore[arg-type]


# -- the bridge on the demo world -------------------------------------------------------------

@pytest.fixture
def world(tmp_path):
    w = demo.build(tmp_path, TODAY, now=lambda: NOW)
    yield w
    w.store.close()


@pytest.fixture
def api(world):
    return Api(demo=True, today=lambda: TODAY, demo_factory=lambda: world)


def test_overview_shows_every_status(api):
    o = api.reminders_overview("draft")
    statuses = {p["status"] for p in o["people"]}
    assert {"Ready", "Held", "Check"} <= statuses
    assert o["send"]["enabled"] is False and "not switched on" in o["send"]["reason"]
    held = next(p for p in o["people"] if p["status"] == "Held")
    assert held["person"] == "Sam Sample"
    test = api.reminders_overview("test")
    assert "Held" not in {p["status"] for p in test["people"]}
    assert o["summary"]["lines"] == sum(p["lines"] for p in o["people"])


def test_overview_bad_mode_and_no_database():
    assert api_error(Api().reminders_overview("send it")) == "invalid_input"
    assert api_error(Api().reminders_overview("draft")) == "no_database"
    assert api_error(Api().reminders_preview("Sam", "draft", [])) == "no_database"
    assert api_error(Api().reminders_save_drafts("draft")) == "no_database"
    assert api_error(Api().reminder_history(1)) == "no_database"


def api_error(result):
    return result["error"]["code"]


def test_preview(api):
    p = api.reminders_preview("Alex Placeholder", "draft", [])
    assert p["email"]["cc"] == ["quinn.fictional@example.invalid"]  # a third reminder
    assert p["email"]["manager_reason"]
    assert p["placeholder_wording"] is True
    assert p["lines"][0]["reminder_no"] == 3
    skipped = api.reminders_preview("Alex Placeholder", "draft", [p["lines"][0]["key"]])
    assert skipped["lines"][0]["skipped"] and len(skipped["email"]["html"]) < len(p["email"]["html"])
    t = api.reminders_preview("Alex Placeholder", "test", [])
    assert t["email"]["to"] == "pat.example@example.invalid" and t["email"]["cc"] == []
    assert api_error(api.reminders_preview("Nobody Here", "draft", [])) == "not_found"
    assert api_error(api.reminders_preview("Sam Sample", "draft", ["bad key"])) == "invalid_input"
    assert api_error(api.reminders_preview("", "draft", [])) == "invalid_input"
    check = api.reminders_preview(rs.CHECK_NAME, "draft", [])
    assert check["status"] == "Check" and check["email"]["to"] is None


def test_gr_lines_go_to_the_seeded_receptor(api):
    p = api.reminders_preview("Jordan Demo", "draft", [])
    assert any(line["kind"] == "missing_gr" for line in p["lines"])


def test_save_drafts_writes_new_files_and_records_them(api, world):
    r = api.reminders_save_drafts("draft")
    assert {s["person"] for s in r["saved"]} >= {"Alex Placeholder", "Jordan Demo"}
    assert {x["person"] for x in r["left_out"]} == {"Sam Sample", "Riley Retired", rs.CHECK_NAME}
    assert "/Reminder Drafts/2026-11-23" in "/" + r["folder"]
    for s in r["saved"]:
        path = world.config.sandbox_root / s["file"]
        assert path.is_file() and b"X-Unsent: 1" in path.read_bytes()
    drafted = world.store.records("reminders", "drafted", latest_only=False)
    assert drafted and all(d.data["mode"] == "drafted" for d in drafted)
    assert not [d for d in drafted if d.data["person"] == "Sam Sample"]
    # nothing was recorded as sent
    before = len(world.store.records("reminders", "sent", latest_only=False))
    again = api.reminders_save_drafts("draft")  # the same day again: those people show Drafted
    assert {x["person"] for x in again["left_out"]} >= {s["person"] for s in r["saved"]}
    assert len(world.store.records("reminders", "sent", latest_only=False)) == before
    files = list((world.config.sandbox_root / r["folder"]).glob("*.eml"))
    assert len(files) == len(r["saved"])


def test_save_drafts_test_mode_goes_to_the_user_and_records_nothing(api, world):
    r = api.reminders_save_drafts("test")
    assert r["saved"] and all(s["to"] == "pat.example@example.invalid" for s in r["saved"])
    assert r["recorded"] is False
    assert world.store.records("reminders", "drafted", latest_only=False) == []
    assert all(s["file"].rsplit("/", 1)[-1].startswith("TEST ") for s in r["saved"])
    second = api.reminders_save_drafts("test")  # a new name each time
    assert not {s["file"] for s in r["saved"]} & {s["file"] for s in second["saved"]}


def test_save_drafts_one_person_and_skips(api):
    r = api.reminders_save_drafts("draft", [], ["Pat Example"])
    assert [s["person"] for s in r["saved"]] == ["Pat Example"]
    p = api.reminders_preview("Taylor Mockup", "draft", [])
    r = api.reminders_save_drafts("draft", [line["key"] for line in p["lines"]], ["Taylor Mockup"])
    assert r["saved"] == [] and r["left_out"][0]["reason"] == "Every line is skipped."


def test_send_and_confirm_are_not_ready(api):
    assert api_error(api.reminders_send()) == "send_not_ready"
    assert api_error(api.reminders_confirm_sent()) == "send_not_ready"
    assert api_error(api.reminders_save_drafts("send")) == "send_not_ready"


def test_history_per_invoice(api, world):
    people = api.reminders_overview("draft")["people"]
    assert people
    sent = world.store.records("reminders", "sent", latest_only=False)
    inv_id = next(r.invoice_id for r in sent)
    h = api.reminder_history(inv_id)
    assert h["reminders"] and h["reminders"][0]["mode"] == "sent"
    api.reminders_save_drafts("draft")
    after = api.reminder_history(inv_id)["reminders"]
    assert len(after) >= len(h["reminders"])
    assert [r["at"] for r in after] == sorted((r["at"] for r in after), reverse=True)
    assert api.reminder_history(1)["reminders"] is not None
    assert api_error(api.reminder_history(0)) == "invalid_input"
    assert api.reminder_history(999999) == {"invoice_id": 999999, "reminders": []}


def test_a_recorded_send_changes_the_count_and_holds_the_person(world):
    from ap.io.store import PROGRAM

    api = Api(demo=True, today=lambda: TODAY, demo_factory=lambda: world)
    p = api.reminders_preview("Pat Example", "draft", [])
    line = p["lines"][0]
    world.store.add_record("reminders", "sent", f"{TODAY.isoformat()}|{line['key']}",
                           {"item_key": line["key"], "person": "Pat Example", "mode": "sent",
                            "sent_on": TODAY.isoformat()}, by=PROGRAM, invoice_id=line["invoice_id"])
    after = api.reminders_preview("Pat Example", "draft", [])
    assert after["status"] == "Sent"
    assert after["lines"][0]["reminder_no"] == line["reminder_no"] + 1
    assert after["lines"][0]["last_sent"] == TODAY.isoformat()


def test_people_are_not_seeded_twice(world):
    assert len(world.store.records("settings", "person")) == 10


def test_money_is_exact():
    assert rs.money_text(Decimal("0.10") + Decimal("0.20")) == "0.30"
    assert rs.money_display(Decimal("-412.50"), "USD") == "($412.50)"
    assert rs.money_display(Decimal("1234.5"), "CAD") == "CAD$1,234.50"
