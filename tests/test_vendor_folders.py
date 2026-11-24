"""The vendor folder directory: exact / history / confirm / none, approvals, items."""

from datetime import date
from decimal import Decimal

import pytest

from ap.filing import ExistingFile
from ap.io.files import LocalFileStore
from ap.io.tracker import TrackerRow
from ap.rules import load_companies, load_naming
from ap.vendor_folders import (
    APPROVALS_FILE,
    approve,
    build_directory,
    folder_items,
    list_vendor_folders,
    load_approvals,
    match_key,
)

NAMING = load_naming()
COMPANIES = load_companies()
CO = COMPANIES.by_code("1391").folder
VF = f"{CO}/{COMPANIES.folders.ap}/{COMPANIES.folders.vendor_files}"
TODAY = date(2026, 11, 16)


def row(n, vendor, vid="100200", number="1", status="Paid", company="1391", **kw):
    name = f"{vendor} Inv. {number} 3-4-2026 $10.00"
    return TrackerRow(row=n, company=company, vendor_id=vid, vendor_name=vendor,
                      invoice_number=number, status=status, file_name=name,
                      amount=Decimal("10"), **kw)


def pdf(rowobj, top, company="1391", ext=".pdf", folder="vendor_files", sub="2026/03 2026"):
    from ap.naming import safe_name
    name = safe_name(rowobj.file_name, NAMING) + ext
    base = f"{CO}/{COMPANIES.folders.ap}/{COMPANIES.folders.vendor_files}"
    return ExistingFile(company=company, folder=folder, name=name,
                        path=f"{base}/{top}/{sub}/{name}")


def build(rows, files=(), folders=(), approvals=()):
    return build_directory(rows, files, {"1391": tuple(folders)}, approvals, naming=NAMING)


def only(d):
    assert len(d.matches) == 1
    return d.matches[0]


# --- the match kinds ---------------------------------------------------------------


def test_exact_ignores_case_and_repeated_spaces():
    r = row(2, "Acme  Tools")
    m = only(build([r], folders=["ACME tools", "Other"]))
    assert (m.how, m.folder, m.usable) == ("exact", "ACME tools", True)


def test_exact_stays_when_history_agrees():
    rs = [row(2, "Beta & Sons, Inc", number="1"), row(3, "Beta & Sons, Inc", number="2")]
    files = [pdf(r, "Beta & Sons, Inc") for r in rs]
    m = only(build(rs, files, folders=["Beta & Sons, Inc", "Gamma (US)"]))
    assert (m.how, m.folder) == ("exact", "Beta & Sons, Inc")


def test_exact_name_but_history_points_elsewhere_needs_confirmation():
    r = row(2, "Beta & Sons, Inc")
    m = only(build([r], [pdf(r, "Gamma (US)")], folders=["Beta & Sons, Inc", "Gamma (US)"]))
    assert (m.how, m.folder, m.usable) == ("confirm", "Beta & Sons, Inc", False)
    assert "Gamma (US)" in m.detail


def test_a_mistyped_spelling_never_gives_an_exact_folder():
    rows = [row(n, "Alpha Holdings", number=str(n)) for n in range(2, 7)]
    rows.append(row(7, "Beta Corp", number="9"))
    files = [pdf(r, "Alpha Holdings LLC") for r in rows[:5]]
    m = only(build(rows, files, folders=["Alpha Holdings LLC", "Beta Corp"]))
    assert m.vendor_name == "Alpha Holdings"
    assert (m.how, m.folder, m.usable) == ("confirm", "Alpha Holdings LLC", False)
    assert "Beta Corp" in m.detail or "less common" in m.detail
    # and without any history: the odd spelling's folder is only a proposal
    m = only(build(rows, [], folders=["Beta Corp"]))
    assert (m.how, m.folder, m.usable) == ("confirm", "Beta Corp", False)


def test_tied_spellings_are_never_exact():
    rows = [row(2, "Alpha Holdings"), row(3, "Beta Corp", number="2")]
    m = only(build(rows, [], folders=["Alpha Holdings"]))
    assert m.how == "confirm" and not m.usable


def test_two_folders_with_the_exact_name_are_not_exact():
    m = only(build([row(2, "Acme")], folders=["ACME", "acme"]))
    assert m.how == "confirm" and m.folder is None and "ACME" in m.detail


def test_nested_duplicate_folder_does_not_make_a_second_top_folder():
    # "Delta" also exists nested inside "Gamma": only top-level names are listed.
    r = row(2, "Delta")
    nested = pdf(r, "Gamma/Delta")
    m = only(build([r], [nested], folders=["Delta", "Gamma"]))
    assert (m.how, m.folder) == ("exact", "Delta")


def test_files_at_other_depths_do_not_count_as_history():
    rs = [row(2, "Zeta", number="1"), row(3, "Zeta", number="2")]
    shallow = [pdf(r, "Zed Folder", sub="") for r in rs]
    deep = [pdf(r, "Zed Folder", sub="Inner/2026/03 2026") for r in rs]
    wrong_month = [pdf(r, "Zed Folder", sub="2026/March") for r in rs]
    wrong_style = [pdf(r, "Zed Folder", sub="2026/03") for r in rs]  # 1391 uses "MM YYYY"
    for files in (shallow, deep, wrong_month, wrong_style):
        assert only(build(rs, files, folders=["Zed Folder"])).how == "none"


def test_month_folder_style_follows_the_company():
    r = row(2, "Zeta", company="1280")
    r2 = row(3, "Zeta", company="1280", number="2")
    files = [pdf(x, "Zed Folder", company="1280", sub="2026/03") for x in (r, r2)]
    d = build_directory([r, r2], files, {"1280": ("Zed Folder",)}, (), naming=NAMING)
    assert only(d).how == "history"


def test_history_when_all_paid_files_sit_in_one_folder():
    r1, r2 = row(2, "O'Neil Foods (US)", number="a/b"), row(3, "O'Neil Foods (US)", number="c")
    files = [pdf(r1, "ONeil Group"), pdf(r2, "ONeil Group", ext=".PDF")]
    m = only(build([r1, r2], files, folders=["ONeil Group", "Zed"]))
    assert (m.how, m.folder, m.usable) == ("history", "ONeil Group", True)
    assert "2" in m.detail


def test_history_name_with_slash_in_invoice_number_and_case():
    r = row(2, "Müller & Söhne", number="12/34")
    r2 = row(3, "Müller & Söhne", number="5")
    f = pdf(r, "Muller Soehne")
    f = f.model_copy(update={"name": f.name.upper().replace(".PDF", ".pdf")})
    assert "-" in f.name and "/" not in f.name
    m = only(build([r, r2], [f, pdf(r2, "Muller Soehne")], folders=["Muller Soehne"]))
    assert m.how == "history"


def test_a_single_file_is_only_a_proposal():
    r = row(2, "Acme")
    m = only(build([r], [pdf(r, "Acme X")], folders=["Acme X"]))
    assert (m.how, m.folder, m.usable) == ("confirm", "Acme X", False)


def test_a_tie_between_folders_proposes_none():
    rs = [row(2, "Acme", number="1"), row(3, "Acme", number="2")]
    files = [pdf(rs[0], "Acme A"), pdf(rs[1], "Acme B")]
    m = only(build(rs, files, folders=["Acme A", "Acme B"]))
    assert (m.how, m.folder, m.usable) == ("confirm", None, False)
    assert "'Acme A' (1 file(s))" in m.detail and "'Acme B' (1 file(s))" in m.detail


def test_files_in_several_folders_need_confirmation_and_name_them():
    rs = [row(2, "Acme", number="1"), row(3, "Acme", number="2"), row(4, "Acme", number="3")]
    files = [pdf(rs[0], "Acme A"), pdf(rs[1], "Acme A"), pdf(rs[2], "Acme B")]
    m = only(build(rs, files, folders=["Acme A", "Acme B"]))
    assert (m.how, m.folder, m.usable) == ("confirm", "Acme A", False)
    assert "'Acme A' (2 file(s))" in m.detail and "'Acme B' (1 file(s))" in m.detail


def test_close_name_without_files_is_confirm():
    r = row(2, "Widgets, Inc.")
    m = only(build([r], folders=["Widgets LLC", "Zed"]))
    assert (m.how, m.folder, m.usable) == ("confirm", "Widgets LLC", False)


@pytest.mark.parametrize("vendor,folder", [
    ("Acme", "Acme Tools"), ("Acme Tools Corp.", "Acme"), ("Beta & Sons", "Beta and Sons Ltd"),
])
def test_close_names(vendor, folder):
    assert only(build([row(2, vendor)], folders=[folder])).how == "confirm"


def test_not_close_when_only_part_of_a_word_matches():
    assert only(build([row(2, "Acme")], folders=["Acmefoods"])).how == "none"


def test_none():
    m = only(build([row(2, "Nobody")], folders=["Something Else"]))
    assert (m.how, m.folder, m.usable) == ("none", None, False)


def test_files_of_other_company_and_other_folders_do_not_count():
    r = row(2, "Acme")
    wrong_company = pdf(r, "Acme X", company="1279")
    not_paid = pdf(r, "Acme Y", folder="not_recorded")
    assert only(build([r], [wrong_company, not_paid], folders=["Acme X"])).how == "confirm"


def test_one_match_per_vendor_even_with_two_spellings_and_missing_id():
    rs = [row(2, "Acme Tools"), row(3, "ACME TOOLS", number="2"),
          row(4, "Acme Tools", vid=None, number="3")]
    d = build(rs, folders=["Acme Tools"])
    assert len(d.matches) == 1


def test_vendor_without_id_gets_its_own_match():
    d = build([row(2, "No Id Co", vid=None)], folders=["No Id Co"])
    assert only(d).supplier_id is None and d.lookup("1391", None, "no id co") is not None


# --- approvals ---------------------------------------------------------------------


def confirm_match():
    return only(build([row(2, "Widgets, Inc.")], folders=["Widgets LLC"]))


def test_approve_once_not_twice(tmp_path):
    store = LocalFileStore(tmp_path)
    m = confirm_match()
    assert approve(store, m, TODAY) is True
    assert approve(store, m, TODAY) is False
    lines = store.read_bytes(APPROVALS_FILE).decode().splitlines()
    assert len(lines) == 1
    approvals, problems = load_approvals(store)
    assert problems == () and len(approvals) == 1
    d = build([row(2, "Widgets, Inc.")], folders=["Widgets LLC"], approvals=approvals)
    assert only(d).approved and only(d).usable


def test_approval_for_a_folder_that_is_gone_does_not_count(tmp_path):
    store = LocalFileStore(tmp_path)
    approve(store, confirm_match(), TODAY)
    approvals, _ = load_approvals(store)
    d = build([row(2, "Widgets, Inc.")], folders=["Widgets Ltd"], approvals=approvals)
    assert not only(d).approved
    d = build([row(2, "Widgets, Inc.")], folders=["Zed"], approvals=approvals)
    assert only(d).how == "none"


def test_approval_names_the_folder_and_holds_while_it_exists(tmp_path):
    store = LocalFileStore(tmp_path)
    approve(store, confirm_match(), TODAY)
    approvals, _ = load_approvals(store)
    rows = [row(2, "Widgets, Inc.")]
    d = build(rows, folders=["Widgets Corp", "Widgets LLC"], approvals=approvals)
    assert only(d).folder == "Widgets LLC" and only(d).approved and only(d).usable


def test_approve_a_named_folder_for_a_tie_or_a_none(tmp_path):
    store = LocalFileStore(tmp_path)
    rs = [row(2, "Acme", number="1"), row(3, "Acme", number="2")]
    files = [pdf(rs[0], "Acme A"), pdf(rs[1], "Acme B")]
    tie = only(build(rs, files, folders=["Acme A", "Acme B"]))
    with pytest.raises(ValueError):
        approve(store, tie, TODAY)  # nothing proposed
    assert approve(store, tie, TODAY, folder="Acme B") is True
    assert approve(store, tie, TODAY, folder="acme b") is False
    approvals, _ = load_approvals(store)
    d = build(rs, files, folders=["Acme A", "Acme B"], approvals=approvals)
    assert (only(d).how, only(d).folder, only(d).approved) == ("confirm", "Acme B", True)
    # a vendor with no folder at all
    none = only(build([row(4, "Nobody")], folders=["Other"]))
    assert approve(store, none, TODAY, folder="Other") is True
    d = build([row(4, "Nobody")], folders=["Other"], approvals=load_approvals(store)[0])
    assert only(d).usable and only(d).folder == "Other"
    # an exact match has nothing to approve
    exact = only(build([row(5, "Acme")], folders=["Acme"]))
    with pytest.raises(ValueError):
        approve(store, exact, TODAY, folder="Acme")


def test_resolve_folder_uses_the_disks_spelling():
    from ap.vendor_folders import resolve_folder
    assert resolve_folder("acme  tools", ("Acme Tools", "Other")) == "Acme Tools"
    assert resolve_folder("nope", ("Acme Tools",)) is None
    assert resolve_folder("ACME", ("ACME", "acme")) == "ACME"  # exact spelling wins
    assert resolve_folder("Acme", ("ACME", "acme")) is None  # ambiguous


def test_damaged_line_is_reported_and_skipped(tmp_path):
    store = LocalFileStore(tmp_path)
    approve(store, confirm_match(), TODAY)
    store.append_text(APPROVALS_FILE, "{not json\n\n{\"company\": 1}\n")
    approvals, problems = load_approvals(store)
    assert len(approvals) == 1 and len(problems) == 2
    assert "line 2" in problems[0] and "line 4" in problems[1]
    assert "not json" not in " ".join(problems)


def test_only_confirm_matches_can_be_approved(tmp_path):
    store = LocalFileStore(tmp_path)
    for m in build([row(2, "Acme")], folders=["Acme"]).matches + \
            build([row(2, "Nobody")]).matches:
        with pytest.raises(ValueError):
            approve(store, m, TODAY)
    assert not store.exists(APPROVALS_FILE)


def test_approval_matches_by_name_when_there_is_no_supplier_id(tmp_path):
    store = LocalFileStore(tmp_path)
    r = row(2, "Widgets, Inc.", vid=None)
    m = only(build([r], folders=["Widgets LLC"]))
    assert match_key(m) == "1391:Widgets, Inc."
    approve(store, m, TODAY)
    approvals, _ = load_approvals(store)
    assert only(build([r], folders=["Widgets LLC"], approvals=approvals)).approved


def test_nothing_but_the_one_jsonl_file_is_written(tmp_path):
    root = tmp_path / "state"
    store = LocalFileStore(root)
    approve(store, confirm_match(), TODAY)
    written = sorted(p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file())
    assert written == [APPROVALS_FILE]
    # the store cannot be used to write anything else
    from ap.io.files import NotALogError
    with pytest.raises(NotALogError):
        store.append_text("other.txt", "x")


# --- list_vendor_folders ---------------------------------------------------------------


def test_list_vendor_folders_reads_top_level_names_only(tmp_path):
    store = LocalFileStore(tmp_path)
    store.write_new(f"{VF}/Acme & Sons, Inc/2026/x.pdf", b"x")
    store.write_new(f"{VF}/Acme & Sons, Inc/Nested Vendor/y.pdf", b"x")
    store.write_new(f"{VF}/O'Neil (US)/z.pdf", b"x")
    found = list_vendor_folders(store, COMPANIES)
    assert found["1391"] == ("Acme & Sons, Inc", "O'Neil (US)")
    assert found["1279"] == ()


# --- the For You items -----------------------------------------------------------------


def test_items_only_for_open_vendors_and_unsettled_matches():
    rows = [
        row(2, "Widgets, Inc.", vid="1", status="Review"),       # confirm, open
        row(3, "Nobody", vid="2", status="Pending"),             # none, open
        row(4, "Paid Only", vid="3", status="Paid"),             # none, but only paid
        row(5, "Not Needed", vid="4", status="N/A"),             # none, N/A
        row(6, "Acme", vid="5", status="Review"),                # exact
        row(7, "Widgets, Inc.", vid="1", status="Paid", number="2"),
    ]
    d = build(rows, folders=["Widgets LLC", "Acme"])
    items = folder_items(d, rows)
    assert [(i.kind, i.subject, i.source) for i in items] == [
        ("vendor_folder_confirm", "Widgets, Inc.", "folders"),
        ("vendor_folder_none", "Nobody", "folders"),
    ]
    assert "Widgets LLC" in items[0].text and "ap folders --approve 1391:1" in items[0].text


def test_approved_match_has_no_item():
    rows = [row(2, "Widgets, Inc.", vid="1", status="Review")]
    m = only(build(rows, folders=["Widgets LLC"]))
    from ap.vendor_folders import Approval
    ap = Approval(company="1391", supplier_id="1", vendor_name=m.vendor_name,
                  folder="Widgets LLC", approved_on=TODAY)
    assert folder_items(build(rows, folders=["Widgets LLC"], approvals=[ap]), rows) == ()


def _two_close(tmp_path):
    return LocalFileStore(tmp_path), [row(2, "Widgets, Inc.")]


def test_only_the_latest_approval_counts(tmp_path):
    store, rows = _two_close(tmp_path)
    m = only(build(rows, folders=["Widgets LLC", "Widgets Ltd"]))
    assert approve(store, m, TODAY, folder="Widgets LLC") is True
    assert approve(store, m, TODAY, folder="Widgets Ltd") is True
    assert approve(store, m, TODAY, folder="Widgets Ltd") is False
    assert approve(store, m, TODAY, folder="Widgets LLC") is True  # back to A: a new line
    assert len(store.read_bytes(APPROVALS_FILE).decode().splitlines()) == 3
    approvals, _ = load_approvals(store)
    d = build(rows, folders=["Widgets LLC", "Widgets Ltd"], approvals=approvals)
    assert only(d).folder == "Widgets LLC" and only(d).approved


def test_latest_approval_with_a_gone_folder_never_falls_back(tmp_path):
    store, rows = _two_close(tmp_path)
    m = only(build(rows, folders=["Widgets LLC", "Widgets Ltd"]))
    approve(store, m, TODAY, folder="Widgets LLC")
    approve(store, m, TODAY, folder="Widgets Ltd")
    approvals, _ = load_approvals(store)
    d = build(rows, folders=["Widgets LLC"], approvals=approvals)
    assert not only(d).approved and not only(d).usable


def test_approvals_must_carry_the_same_supplier_id(tmp_path):
    from ap.vendor_folders import Approval
    def ap(**kw):
        base = dict(company="1391", supplier_id="1", vendor_name="Widgets, Inc.",
                    folder="Widgets LLC", approved_on=TODAY)
        base.update(kw)
        return Approval(**base)
    with_id = [row(2, "Widgets, Inc.", vid="1")]
    no_id = [row(2, "Widgets, Inc.", vid=None)]
    # same name, another supplier ID: does not apply
    other_id = [ap(supplier_id="9")]
    assert not only(build(with_id, folders=["Widgets LLC"], approvals=other_id)).approved
    # a name-only approval does not apply to a vendor that has an ID
    name_only = [ap(supplier_id=None)]
    assert not only(build(with_id, folders=["Widgets LLC"], approvals=name_only)).approved
    assert only(build(with_id, folders=["Widgets LLC"], approvals=[ap()])).approved
    # a name-only approval applies to a vendor with no ID; one with an ID does not
    assert only(build(no_id, folders=["Widgets LLC"], approvals=name_only)).approved
    assert not only(build(no_id, folders=["Widgets LLC"], approvals=[ap()])).approved


def test_a_trailing_dot_is_ignored_as_windows_drops_it():
    from ap.vendor_folders import _name_key, resolve_folder

    assert _name_key("Example Freight Co.") == _name_key("Example Freight Co")
    folders = ["Example Freight Co", "Other"]
    assert resolve_folder("Example Freight Co.", folders) == "Example Freight Co"
