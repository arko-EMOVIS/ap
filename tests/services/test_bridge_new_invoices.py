"""New Invoices through the bridge, on emails in a folder AP only reads."""

from __future__ import annotations

import base64
import json
from pathlib import Path

import pytest

from ap.demo.tracker import FORMULAS, HEADERS
from tests.msg_file import File, Mail

from .conftest import NOT_RECORDED, ROWS, save_tracker, tree
from .paper import pdf
from .test_bridge import Window, failed, make_api, refreshed  # noqa: F401
from .test_tracker_row import tracker_file

PAPER = pdf(
    "Halden Fiber  INVOICE\nInvoice Number: HF-1001\nInvoice Date: December 1, 2026\n"
    "Total Due  USD 1,000.00"
)
SAVED = "Halden Fiber Inv. HF-1001 12-1-2026 $1,000.00.pdf"


@pytest.fixture
def emails(tmp_path) -> Path:
    out = tmp_path / "Emails"
    out.mkdir()
    (out / "one.msg").write_bytes(Mail(attached=[File("scan 1.pdf", PAPER)]).bytes())
    return out


@pytest.fixture
def chosen(make_api, emails, root, monkeypatch):  # noqa: F811
    save_tracker(root / "2026 Accounts Payable.xlsx", ROWS[:3])
    for module in ("ap.new_invoices", "ap.io.invoice_pdfs"):  # the tests' folders are deep
        monkeypatch.setattr(f"{module}.LONGEST", 1000)
    opened = []
    api = make_api(pick_folder=lambda w, s: emails, opened=opened)
    api._attach(Window())
    api.opened = opened
    refreshed(api)
    assert api.choose_email_folder() == {"folder": str(emails), "found": True}
    assert api._current().inbox.wait(20)
    return api


def only(answer) -> dict:
    json.dumps(answer, allow_nan=False)
    (one,) = answer["list"]["items"]
    return one


def test_without_a_folder_there_is_only_that_to_say(make_api):  # noqa: F811
    api = make_api()
    assert api.new_invoices() == {"folder": "", "found": False}
    assert failed(api.choose_email_folder()) == "no_window"


def test_the_choice_is_kept_on_this_computer(chosen, make_api, emails, tmp_path, root):  # noqa: F811
    settings = json.loads((tmp_path / "local" / "settings.json").read_text(encoding="utf-8"))
    assert settings["emails"] == str(emails) and settings["folder"] == str(root)
    again = make_api()
    refreshed(again)
    assert again._current().inbox.wait(20)
    assert again.new_invoices()["folder"] == str(emails)
    # OneDrive is off: the choice stays, and the page can say it is not there
    emails.rename(emails.with_name("away"))
    assert make_api().email_folder() == {"folder": str(emails), "found": False}


def test_a_folder_of_ap_itself_is_refused(chosen, root):
    mine = root / "AP Matching Data"
    mine.mkdir(exist_ok=True)
    chosen._pick_folder = lambda w, s: mine
    assert failed(chosen.choose_email_folder()) == "no_emails"
    chosen._pick_folder = lambda w, s: None
    assert chosen.choose_email_folder() == {"cancelled": True}


def test_type_save_and_undo(chosen, root, emails):
    before = tree(emails)
    one = only(chosen.new_invoices())
    assert one["file_name"] == SAVED and one["state"] == "to_save"
    got = only(chosen.type_new_invoice(one["id"], {"amount": 12.5, "requestor": "Marcus Hale"}))
    assert got["amount"]["origin"] == "typed" and "$12.50" in got["file_name"]
    # the page shows the old name: nothing is saved
    assert failed(chosen.save_new_invoice(one["id"], SAVED, "1391 - US")) == "changed"
    chosen.type_new_invoice(one["id"], {"amount": None})
    assert failed(chosen.save_new_invoice(one["id"], SAVED, "1279 - Tech US")) == "changed"
    done = chosen.save_new_invoice(one["id"], SAVED, "1391 - US")
    assert (root / NOT_RECORDED / SAVED).read_bytes() == PAPER and done["act"]
    page = chosen.new_invoices()
    assert only(page)["state"] == "enter"
    chosen.undo_act(done["act"])
    assert only(chosen.new_invoices())["state"] == "to_save"
    assert tree(emails) == before


def test_another_vendor_does_not_keep_the_id_of_the_first(chosen):
    one = only(chosen.new_invoices())
    assert one["vendor_id"]["value"] == "900001"
    chosen.type_new_invoice(one["id"], {"vendor_id": "123"})
    got = only(chosen.type_new_invoice(one["id"], {"vendor": "Tessera Print"}))
    assert got["vendor_id"]["value"] == "900003"
    got = only(chosen.type_new_invoice(one["id"], {"vendor": "Nobody Knows", "vendor_id": ""}))
    assert got["vendor"]["value"] == "Nobody Knows" and not got["vendor_id"]["value"]


def test_nothing_of_several_fields_is_kept_when_one_is_wrong(chosen):
    one = only(chosen.new_invoices())
    bad = chosen.type_new_invoice(one["id"], {"requestor": "X", "invoice_date": "tomorrow"})
    assert failed(bad) == "invalid_input"
    assert only(chosen.new_invoices())["requestor"]["value"] != "X"
    assert failed(chosen.type_new_invoice(one["id"], {"path": "x"})) == "invalid_input"


def test_not_an_invoice_and_back(chosen):
    one = only(chosen.new_invoices())
    assert only(chosen.set_not_invoice(one["id"]))["state"] == "aside"
    assert only(chosen.set_not_invoice(one["id"], False))["state"] == "to_save"


def test_the_pdf_and_its_email(chosen, emails, root):
    one = only(chosen.new_invoices())
    got = chosen.pdf("mail-" + one["id"])
    assert got["name"] == "scan 1.pdf" and base64.b64decode(got["data"]) == PAPER
    assert chosen.open_file("mail-" + one["id"]) == {"ok": True}
    assert chosen.open_email("one.msg") == {"ok": True}
    chosen.show_in_folder("mail-" + one["id"])
    assert chosen.opened == [emails / "one.msg"] * 2 + [("folder", emails / "one.msg")]
    chosen.save_new_invoice(one["id"], SAVED, "1391 - US")
    chosen.show_in_folder("mail-" + one["id"])
    assert chosen.opened[-1] == ("folder", root / NOT_RECORDED / SAVED)
    assert failed(chosen.open_email("../one.msg")) == "not_found"
    assert failed(chosen.open_email("two.msg")) == "not_found"
    assert failed(chosen.pdf("mail-" + "0" * 64)) == "not_found"
    assert failed(chosen.pdf("mail-../x")) == "invalid_input"


def test_the_row_of_a_saved_one(chosen, root):
    """The tests' tracker is no table: AP says so instead of copying."""
    one = only(chosen.new_invoices())
    assert chosen.new_invoices()["rows"] == {}
    chosen.save_new_invoice(one["id"], SAVED, "1391 - US")
    page = chosen.new_invoices()
    assert page["rows"] == {} and "not an Excel table" in page["row_problem"]
    ws = chosen._current()
    table = tracker_file(root.parent / "table.xlsx", HEADERS, FORMULAS)
    ws._read_from = (table, *ws._read_from[1:])
    # what is typed after the save is not in the PDF's name, so it is not in the row either
    chosen.type_new_invoice(one["id"], {"amount": 5})
    row = chosen.new_invoices()["rows"][one["id"]]
    assert "HF-1001\t12/01/2026\tUSD\t\t\t\t1000.00" in row["text"]


def test_what_can_be_selected(chosen):
    got = chosen.new_invoice_choices()
    assert {"name": "Halden Fiber", "id": "900001"} in got["vendors"]
    assert "Priya Nair" in got["people"]
    assert {p["kind"] for p in got["pos"]} <= {"PO", "PR"} and got["pos"]


def test_the_sample_data_has_emails_and_keeps_its_folder(make_api, tmp_path):  # noqa: F811
    from ap.demo import build_world
    from ap.workspace import run_engine

    api = make_api(build_world=build_world, engine=run_engine, demo=True)
    api._attach(Window())
    refreshed(api)
    assert api._current().inbox.wait(30)
    page = api.new_invoices()
    assert page["found"] and len(page["list"]["items"]) >= 8
    assert failed(api.choose_email_folder()) == "demo"
