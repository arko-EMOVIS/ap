"""The bridge's reminder calls, with the real message, on a stand-in for Outlook."""

from __future__ import annotations

import json
import threading
from datetime import timedelta
from pathlib import Path

import pytest

from ap import outlook
from ap.model import Attachment

from .conftest import HALDEN, NOW, pdf, tree
from .test_bridge import Window, failed, make_api, refreshed  # noqa: F401 - make_api: a fixture
from .test_outlook import ComError, world  # noqa: F401 - world: a fixture
from .test_reminder_import import line, workbook

ROW = "77120|900001"
BOSS = {"manager": "Dana Whitlock", "manager_email": "dana@example.com"}


def person(**kw) -> dict:
    return {"name": "Priya Nair", "email": "priya@example.com", **kw}


@pytest.fixture
def api(make_api, world):  # noqa: F811
    api = make_api()
    refreshed(api)
    assert not priya(api.reminders())["rows"][0]["on"]  # Today has its GR
    api.set_ticks([ROW], True)
    return api


def priya(answer: dict) -> dict:
    (one,) = answer["reminders"]["people"]
    return one


def the_tag(world) -> str:  # noqa: F811
    return next(d[1] for d in reversed(world.did) if d[0] == "tag.Value")


def sent_at(minutes: int):
    return (NOW + timedelta(minutes=minutes)).astimezone().replace(tzinfo=None)


def test_the_way_to_a_reminder(api, world, home):  # noqa: F811
    before = tree(home)
    assert priya(api.reminders())["problem"] and [
        r["id"] for r in priya(api.reminders())["rows"]
    ] == [ROW]
    assert failed(api.open_reminder("Priya Nair")) == "no_address"
    api.save_person(person(**BOSS))
    assert api.reminder_message("Priya Nair")["message"]["cc"] == ""
    assert api.reminder_message("Priya Nair", True)["message"]["cc"] == "dana@example.com"
    api.save_person(person(**BOSS, cc_manager=True), "Priya Nair")
    assert api.reminder_message("Priya Nair")["message"]["cc"] == "dana@example.com"
    assert api.reminder_message("Priya Nair", False)["message"]["cc"] == ""
    assert world.did == []

    answer = api.open_reminder("priya nair")
    assert answer["ok"] and answer["warnings"] == [] and priya(answer)["opened"]
    did = {d[0]: d[1] for d in world.did if len(d) > 1}
    assert did["mail.To"] == "priya@example.com" and did["mail.CC"] == "dana@example.com"
    assert Path(did["Attach"]).name == f"{HALDEN}.pdf" and "Missing GR" in did["mail.Subject"]

    assert api.check_sent()["found"] == 0
    world.own = [world.email(sent_at(1), the_tag(world))]
    answer = api.check_sent()
    assert answer["found"] == 1 and answer["complete"]
    assert priya(answer)["recent"] and not priya(answer)["opened"]
    assert priya(answer)["rows"][0]["last_sent"]
    looked = len(world.did)
    assert api.check_sent()["found"] == 0 and len(world.did) == looked  # nothing left to look for
    assert not priya(api.mark_sent("Priya Nair", False))["recent"]
    assert priya(api.mark_sent("Priya Nair"))["recent"]

    changed = {name for name, _ in tree(home).items() ^ before.items()}
    assert all("AP Matching Data" in name for name in changed)


def test_an_email_without_the_mark_is_only_probably_the_one(api, world):  # noqa: F811
    api.set_reminder_settings({"sender": "payables@example.com"})
    api.save_person(person())
    api.open_reminder("Priya Nair")
    subject = api.reminder_message("Priya Nair")["message"]["subject"]
    email = world.email(sent_at(2), None, to=("priya@example.com",), subject=subject)
    world.shared = {"payables@example.com": [email]}  # sent from the shared mailbox
    answer = api.check_sent()
    assert (answer["found"], answer["probably"]) == (0, 1)
    assert priya(answer)["probably_sent"] and not priya(answer)["recent"]
    assert priya(answer)["last_sent"] is None
    answer = api.mark_sent("Priya Nair", False)  # it was another email
    assert priya(answer)["probably_sent"] is None and priya(answer)["opened"]
    assert api.check_sent()["probably"] == 0
    assert priya(api.mark_sent("Priya Nair"))["recent"]


def test_a_message_sent_by_hand_after_copy_counts(api, world):  # noqa: F811
    api.save_person(person())
    assert failed(api.mark_sent("Priya Nair")) == "not_found"  # nothing opened, nothing copied
    answer = api.mark_sent("Priya Nair", True, True)
    assert priya(answer)["last_sent"] and priya(answer)["recent"] and not priya(answer)["opened"]
    answer = api.mark_sent("Priya Nair", False)
    assert priya(answer)["last_sent"] is None and not priya(answer)["opened"]
    assert failed(api.mark_sent("Priya Nair")) == "not_found"


def test_a_mailbox_that_cannot_be_read_is_said(api, world):  # noqa: F811
    api.set_reminder_settings({"sender": "payables@example.com"})
    api.save_person(person())
    api.open_reminder("Priya Nair")
    answer = api.check_sent()
    assert not answer["complete"] and "payables@example.com" in answer["problems"][0]


def test_a_closed_outlook_matters_only_when_somebody_asked(api, world):  # noqa: F811
    api.save_person(person())
    api.open_reminder("Priya Nair")
    world.running = False
    assert failed(api.check_sent()) == "outlook_closed"
    answer = api.check_sent(True)
    assert answer["found"] == 0 and not answer["complete"] and priya(answer)["opened"]


def test_a_pdf_that_is_gone_is_said_before_the_email_opens(api, world, root):  # noqa: F811
    api.save_person(person())
    next(root.rglob(f"{HALDEN}.pdf")).unlink()
    message = api.reminder_message("Priya Nair")["message"]
    assert message["attachments"] == [] and "not attached" in message["warnings"][0]
    assert api.open_reminder("Priya Nair")["warnings"] and "Attach" not in world.steps


def test_attachments_get_the_names_the_email_gives_them(api, world, root, monkeypatch):  # noqa: F811
    import ap.message

    ws = api._current()
    paths = [pdf(root / "Inbox" / name) for name in ("scan 1.pdf", "scan 2.pdf", "Memo.pdf")]
    ws._paths.update(a=str(paths[0]), b=str(paths[1]), c=str(paths[2]))
    real = ap.message.compose

    def compose(*args, **kw):  # a credit memo comes along too: it is not a row of the list
        files = [
            Attachment(file_id=f, name=n, invoice_id="")
            for f, n in (("a", "Bill.pdf"), ("b", "BILL.pdf"), ("c", "Memo.pdf"), ("x", "No.pdf"))
        ]
        return real(*args, **kw).model_copy(update={"attachments": files})

    monkeypatch.setattr(ap.message, "compose", compose)
    seen = []
    monkeypatch.setattr(
        outlook, "open_message", lambda m, f, t: seen.extend((p, p.read_bytes()) for p in f)
    )
    api.save_person(person())
    before = tree(root)
    answer = api.open_reminder("Priya Nair")
    assert [p.name for p, _ in seen] == ["Bill.pdf", "BILL (2).pdf", "Memo.pdf"]
    assert [data for _, data in seen] == [p.read_bytes() for p in paths]
    assert seen[2][0] == paths[2] and not seen[0][0].exists()  # the copies are gone again
    assert ["No.pdf" in w for w in answer["warnings"]] == [True]
    changed = {name for name, _ in tree(root).items() ^ before.items()}
    assert all("AP Matching Data" in name for name in changed)


def test_nothing_ticked_nothing_opened(api, world):  # noqa: F811
    api.save_person(person())
    assert not priya(api.set_ticks([ROW], False))["rows"][0]["on"]
    refreshed(api)
    assert not priya(api.reminders())["rows"][0]["on"]
    answer = api.open_reminder("Priya Nair")
    assert failed(answer) == "nothing_ticked"
    assert answer["error"]["message"] == "No invoice is ticked."
    assert "No invoice is ticked." in api.reminder_message("Priya Nair")["message"]["warnings"]
    assert failed(api.reminder_message("Nobody")) == "not_found" and world.did == []


def test_two_clicks_open_one_email(api, monkeypatch):
    api.save_person(person())
    inside, go, opened, answers = threading.Event(), threading.Event(), [], []

    def slow(*args):
        opened.append(args)
        inside.set()
        assert go.wait(10)

    monkeypatch.setattr(outlook, "open_message", slow)
    first = threading.Thread(target=lambda: answers.append(api.open_reminder("Priya Nair")))
    first.start()
    assert inside.wait(10)
    assert failed(api.open_reminder("Priya Nair")) == "outlook_busy"
    assert priya(api.reminders())  # the rest of the app goes on meanwhile
    go.set()
    first.join(10)
    assert answers[0]["ok"] and len(opened) == 1


def test_outlook_that_fails_leaves_no_trace(api, world):  # noqa: F811
    api.save_person(person())
    world.fail["CreateItem"] = [ComError()]
    assert failed(api.open_reminder("Priya Nair")) == "outlook_error"
    assert priya(api.reminders())["opened"] is None
    assert api.open_reminder("Priya Nair")["ok"]


def test_the_demo_does_not_open_outlook(api, world):  # noqa: F811
    api.set_demo(True)
    refreshed(api)
    api.save_person(person())
    assert api.reminder_message("Priya Nair")["message"]["to"] == "priya@example.com"
    assert failed(api.open_reminder("Priya Nair")) == "demo"
    assert api.check_sent()["found"] == 0 and world.did == []
    api.set_demo(False)
    assert api.reminders()["reminders"]["directory"] == []


def test_bad_input_saves_nothing(api, home):
    before = tree(home)
    assert failed(api.save_person(person(email="a@example.com\nBcc: b@example.com")))
    assert failed(api.save_person({"name": "Priya Nair", "phone": "1"}))
    assert failed(api.set_reminder_settings({"cc": "a@example.com\r\nBcc: b@example.com"}))
    assert failed(api.set_reminder_settings({"colour": "red"}))
    assert failed(api.set_ticks([ROW], "yes"))
    assert failed(api.mark_sent("Priya Nair"))
    assert {n for n in tree(home) if n.endswith(".json")} == {
        n for n in before if n.endswith(".json")
    }


def test_the_old_workbook(make_api, tmp_path):  # noqa: F811
    path, bare = tmp_path / "Old Reminders.xlsm", tmp_path / "Bare.xlsx"
    people = [["Priya Nair", "old@example.com", "", None]]
    workbook(path, people=people, log=[line(name="Priya Nair")])
    workbook(bare, people=people, drop=("Settings",))
    was = path.read_bytes()
    picked = [path, bare, None, tmp_path / "notes.txt"]
    api = make_api(pick_workbook=lambda w, s: picked.pop(0))
    refreshed(api)
    assert failed(api.import_reminders()) == "no_window"
    api._attach(Window())
    api.set_reminder_settings({"days_between": 1})
    got = api.import_reminders()
    json.dumps(got)
    assert (got["people"], got["sent"]) == (1, 1) and got["settings"]
    settings = got["reminders"]["settings"]
    assert settings["sender"] == "payables@example.com" and settings["days_between"] == 1
    assert priya(got)["person"]["email"] == "old@example.com" and priya(got)["last_sent"]
    assert path.read_bytes() == was
    assert not list((tmp_path / "local").rglob("reminder workbook*"))
    got = api.import_reminders()
    assert got["warnings"] and got["reminders"]["settings"]["sender"] == "payables@example.com"
    assert got["people"] == got["sent"] == 0
    assert api.import_reminders() == {"cancelled": True}
    assert failed(api.import_reminders()) == "invalid_input"


def acts(api) -> list[str]:
    return [a["text"] for a in api.activity()["acts"] if a["kind"] == "reminder"]


def test_several_open_at_once_and_one_failing_does_not_stop_the_others(api, monkeypatch):
    api.save_person(person())
    answer = api.open_reminders(["Priya Nair", "Nobody", "Priya Nair"])
    assert answer["opened"] == ["Priya Nair"]
    assert [f["name"] for f in answer["failed"]] == ["Nobody"] and answer["failed"][0]["message"]
    assert priya(answer)["opens"] and acts(api) == ["Opened a reminder to Priya Nair, 1 invoice"]

    def broken(*args):
        raise outlook.APError("outlook_error", "Outlook said no.")

    monkeypatch.setattr(outlook, "open_message", broken)
    answer = api.open_reminders(["Priya Nair"])
    assert answer["opened"] == [] and answer["failed"] == [
        {"name": "Priya Nair", "message": "Outlook said no."}
    ]
    assert len(acts(api)) == 1  # nothing opened, nothing written down


def test_many_opened_are_one_line_of_history(api):
    ws = api._current()
    api._opened_act(ws, [("A", 1, []), ("B", 2, [])])
    assert acts(api) == ["Opened 2 reminders"]


def test_open_reminders_copies_the_manager_when_told(api, world):  # noqa: F811
    api.save_person(person(**BOSS))
    api.open_reminders(["Priya Nair"], {"Priya Nair": True})
    assert {d[0]: d[1] for d in world.did if len(d) > 1}["mail.CC"] == "dana@example.com"
    assert failed(api.open_reminders([])) == "invalid_input"
    assert failed(api.open_reminders(["Priya Nair"], {"Priya Nair": "yes"})) == "invalid_input"


def test_the_demo_opens_none_of_them(api, world):  # noqa: F811
    api.set_demo(True)
    refreshed(api)
    assert failed(api.open_reminders(["Priya Nair"])) == "demo" and world.did == []
