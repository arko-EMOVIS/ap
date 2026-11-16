"""Name and file: a copy of each new invoice PDF in Not Recorded, never beside or over
an existing one (everything here is made up; a "PDF" is just bytes)."""

from __future__ import annotations

import hashlib
import json
import shutil
from datetime import date
from decimal import Decimal as D
from pathlib import Path

import pytest

from apagent.answers import Confidence
from apagent.check import CheckedInvoice, Flag
from apagent.filing import (
    ExistingFile,
    file_invoices,
    list_existing,
    parse_house_name,
    plan_filing,
    report_lines,
)
from apagent.io.files import FileBusyError, LocalFileStore
from apagent.keep import document_path
from apagent.ledger import Ledger
from apagent.naming import pdf_file_name
from apagent.rules import load_companies, load_naming
from apagent.triage import Carrier

COMPANIES = load_companies()
NAMING = load_naming()
FOLDERS = COMPANIES.folders
CODES = [c.code for c in COMPANIES.company]


def folder_of(code: str, which: str = "not_recorded") -> str:
    return f"{COMPANIES.by_code(code).folder}/{FOLDERS.ap}/{getattr(FOLDERS, which)}"


def sha_of(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def pdf(n: int) -> bytes:
    return b"%PDF-1.4 made up invoice number " + str(n).encode() + b"\n" + b"x" * 400


def invoice(
    data: bytes,
    vendor="Acme Parts Ltd",
    number="INV-1",
    day=date(2026, 3, 1),
    amount="100.00",
    company="1391",
    status="new",
    currency="USD",
    **over,
) -> CheckedInvoice:
    fields = dict(
        sha256=sha_of(data),
        carriers=(Carrier("r1", "a1", None),),
        document_type="invoice",
        status=status,
        company=company,
        supplier_id="100",
        vendor_name=vendor,
        invoice_number=number,
        invoice_date=day,
        currency=currency,
        currency_source="printed",
        amount=None if amount is None else D(amount),
        tax=None,
        gst=None,
        qst=None,
        pr_po=None,
        aws=None,
        printed_pos=(),
        description="Parts",
        service_period=None,
        read_notes="",
        tracker_row=7 if status == "known" else None,
        repeat_of="b" * 64 if status == "repeat" else None,
        flags=(),
        confidence=Confidence.HIGH,
    )
    fields.update(over)
    return CheckedInvoice(**fields)


def house(item: CheckedInvoice) -> str:
    return pdf_file_name(
        item.vendor_name, item.invoice_number, item.invoice_date, item.currency, item.amount, NAMING
    )


def target_of(item: CheckedInvoice) -> str:
    return f"{folder_of(item.company)}/{house(item)}"


def snapshot(root: Path) -> dict[str, bytes]:
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*") if p.is_file()}


class Recording:
    """Wraps a store and remembers every path written with write_new."""

    def __init__(self, inner):
        self._inner = inner
        self.writes: list[str] = []

    def __getattr__(self, name):
        return getattr(self._inner, name)

    def write_new(self, path, data):
        self.writes.append(path)
        self._inner.write_new(path, data)


class Env:
    def __init__(self, root: Path):
        self.agent_root = root / "_agent"
        self.ap_root = root / "sandbox"
        self.agent_root.mkdir(parents=True)
        for code in CODES:
            for which in ("not_recorded", "awaiting_payment", "vendor_files"):
                (self.ap_root / folder_of(code, which)).mkdir(parents=True)
        self.agent = Recording(LocalFileStore(self.agent_root))
        self.ap = Recording(LocalFileStore(self.ap_root))

    def keep(self, data: bytes) -> str:
        """Put a document into the agent store the way keep does; returns its sha256."""
        self.agent.write_new(document_path(sha_of(data)), data)
        return sha_of(data)

    def put(self, rel: str, data: bytes) -> None:
        path = self.ap_root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)

    def plan(self, items):
        return plan_filing(items, list_existing(self.ap, COMPANIES), COMPANIES, NAMING)

    def run(self, items, *, write=True, agent=None, ap=None, ledger=None):
        agent = agent or self.agent
        ap = ap or self.ap
        plan = self.plan(items)
        ledger = ledger or Ledger(agent)
        return file_invoices(plan, agent, ap, ledger, COMPANIES, write=write)

    def ledger_lines(self) -> list[dict]:
        path = self.agent_root / "ledger.jsonl"
        if not path.exists():
            return []
        return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]


@pytest.fixture
def env(tmp_path):
    e = Env(tmp_path)
    yield e
    # Whatever a test did, a PDF is only ever created in one of the four Not Recorded folders.
    allowed = tuple(folder_of(c) + "/" for c in CODES)
    assert all(w.startswith(allowed) for w in e.ap.writes), e.ap.writes


def outcomes(report) -> list[str]:
    return [r.outcome for r in report.results]


# --- 1 to 3: creating, never overwriting --------------------------------------------


def test_a_new_invoice_is_created_at_the_right_path_with_the_right_bytes(env):
    data = pdf(1)
    item = invoice(data)
    env.keep(data)
    before = snapshot(env.agent_root)
    report = env.run([item])
    assert outcomes(report) == ["filed"]
    target = target_of(item)
    assert target.endswith("/Acme Parts Ltd Inv. INV-1 3-1-2026 $100.00.pdf")
    assert (env.ap_root / target).read_bytes() == data
    assert env.ap.writes == [target]
    assert [(e["phase"], e["action"]) for e in env.ledger_lines()] == [
        ("intent", f"file-{item.sha256}"),
        ("done", f"file-{item.sha256}"),
    ]
    after = snapshot(env.agent_root)
    assert after[document_path(item.sha256)] == before[document_path(item.sha256)] == data
    assert report.results[0].target == target


@pytest.mark.parametrize("other", [b"somebody else's bytes", b""])
def test_a_file_of_that_name_with_other_content_is_never_overwritten(env, other):
    data = pdf(1)
    item = invoice(data)
    env.keep(data)
    env.put(target_of(item), other)
    before = snapshot(env.ap_root)
    report = env.run([item])
    assert outcomes(report) == ["name_taken"]
    assert snapshot(env.ap_root) == before
    assert env.ap.writes == []


def test_same_name_and_same_content_is_already_filed_and_nothing_is_written(env):
    data = pdf(1)
    item = invoice(data)
    env.keep(data)
    env.put(target_of(item), data)
    before = snapshot(env.ap_root)
    report = env.run([item])
    assert outcomes(report) == ["already_filed"]
    assert snapshot(env.ap_root) == before
    assert env.ap.writes == []


# --- 4: a rerun writes nothing -------------------------------------------------------


def test_a_rerun_after_a_full_run_writes_nothing(env):
    items = []
    for n in range(3):
        data = pdf(n)
        env.keep(data)
        items.append(invoice(data, number=f"INV-{n}"))
    assert outcomes(env.run(items)) == ["filed"] * 3
    both = (snapshot(env.agent_root), snapshot(env.ap_root))
    before_ap_writes = len(env.ap.writes)
    again = env.run(items)
    assert outcomes(again) == ["filed_earlier"] * 3
    assert (snapshot(env.agent_root), snapshot(env.ap_root)) == both
    assert len(env.ap.writes) == before_ap_writes


def test_filed_earlier_says_when_it_has_moved_on(env):
    data = pdf(1)
    item = invoice(data)
    env.keep(data)
    env.run([item])
    moved = env.ap_root / folder_of("1391", "awaiting_payment") / house(item)
    (env.ap_root / target_of(item)).rename(moved)  # a person moved it on: normal
    (report,) = env.run([item]).results
    assert report.outcome == "filed_earlier"
    assert "no longer in that folder" in report.detail
    assert not (env.ap_root / target_of(item)).exists()


# --- 5: killed at every write --------------------------------------------------------


class Killed(BaseException):
    """Stands in for the process dying: nothing after it runs."""


class Clock:
    def __init__(self, die_at: int | None, partial: bool):
        self.count, self.die_at, self.partial = 0, die_at, partial

    def tick(self) -> bool:
        self.count += 1
        return self.count == self.die_at


class Dying:
    """The N-th write call (write_new or append_text, across both stores) dies."""

    def __init__(self, inner, clock: Clock):
        self._inner, self._clock = inner, clock

    def __getattr__(self, name):
        return getattr(self._inner, name)

    def write_new(self, path, data):
        if self._clock.tick():
            if self._clock.partial:
                self._inner.write_new(path, data[: len(data) // 2])
            raise Killed
        self._inner.write_new(path, data)

    def append_text(self, path, text):
        if self._clock.tick():
            if self._clock.partial:
                self._inner.append_text(path, text[: len(text) // 2])
            raise Killed
        self._inner.append_text(path, text)


def kill_scenario(tmp_path):
    env = Env(tmp_path)
    items = []
    for n in (1, 2):
        data = pdf(n)
        env.keep(data)
        items.append(invoice(data, number=f"INV-{n}"))
    # One the team already has under its own spelling elsewhere, one known, one by the
    # same number as a file in another folder.
    third = pdf(3)
    env.keep(third)
    items.append(invoice(third, number="INV-3"))
    env.put(f"{folder_of('1391', 'awaiting_payment')}/{house(items[2])}", b"team copy")
    items.append(invoice(pdf(4), number="INV-4", status="known"))
    env.put(f"{folder_of('1391')}/old invoice.pdf", b"old")
    return env, items


@pytest.mark.parametrize("partial", [False, True])
def test_killed_at_every_write_then_rerun_ends_right(tmp_path, partial):
    died_somewhere = False
    for n in range(1, 40):
        env, items = kill_scenario(tmp_path / f"n{n}")
        docs = {i.sha256: snapshot_doc(env, i) for i in items}
        pre_agent = snapshot(env.agent_root)
        pre_ap = snapshot(env.ap_root)
        clock = Clock(n, partial)
        agent, ap = Dying(env.agent, clock), Dying(env.ap, clock)
        died = False
        try:
            env.run(items, agent=agent, ap=ap, ledger=Ledger(agent))
        except Killed:
            died = True
        if not died:
            assert n > 1 and died_somewhere
            break
        died_somewhere = True

        report = env.run(items)  # fresh Ledger on plain stores, as the next real run
        assert "not_attempted" not in outcomes(report)
        check_invariants(env, items, docs, pre_agent, pre_ap, report)

        settled = (snapshot(env.agent_root), snapshot(env.ap_root))
        env.run(items)
        assert (snapshot(env.agent_root), snapshot(env.ap_root)) == settled
    else:
        pytest.fail("the run never completed")


def snapshot_doc(env, item):
    path = env.agent_root / document_path(item.sha256)
    return path.read_bytes() if path.exists() else None


def check_invariants(env, items, docs, pre_agent, pre_ap, report):
    now_agent, now_ap = snapshot(env.agent_root), snapshot(env.ap_root)
    for path, data in pre_ap.items():
        assert now_ap[path] == data
    for path, data in pre_agent.items():
        if path != "ledger.jsonl":
            assert now_agent[path] == data
    by_sha = {r.sha256: r for r in report.results}
    new_files = {p: d for p, d in now_ap.items() if p not in pre_ap}
    document_of = {house(i): docs[i.sha256] for i in items if docs[i.sha256]}
    for path, data in new_files.items():
        assert path.startswith(tuple(folder_of(c) + "/" for c in CODES))
        name = path.rsplit("/", 1)[1]
        full = document_of[name]
        if data != full:  # the single partial file the kill left
            assert full.startswith(data) and 0 < len(data) < len(full)
            (item,) = [i for i in items if house(i) == name]
            assert by_sha[item.sha256].outcome in ("name_taken", "blocked")
    names = [p.rsplit("/", 1)[1].casefold() for p in new_files]
    assert len(names) == len(set(names))  # no invoice has two files
    for item in items:
        if item.status == "new":
            assert sum(1 for n in now_ap if n.rsplit("/", 1)[1] == house(item)) <= 1
        else:
            assert not any(n.endswith("/" + house(item)) for n in now_ap)


# --- 6: dry run ----------------------------------------------------------------------


def test_a_dry_run_writes_nothing_at_all_not_even_the_ledger(env):
    data = pdf(1)
    item = invoice(data)
    env.keep(data)
    both = (snapshot(env.agent_root), snapshot(env.ap_root))
    report = env.run([item], write=False)
    assert outcomes(report) == ["would_file"]
    assert (snapshot(env.agent_root), snapshot(env.ap_root)) == both
    assert not (env.agent_root / "ledger.jsonl").exists()
    env.put(target_of(item), data)
    assert outcomes(env.run([item], write=False)) == ["already_filed"]
    other = invoice(pdf(2), number="INV-2")
    env.keep(pdf(2))
    env.put(target_of(other), b"different")
    assert outcomes(env.run([other], write=False)) == ["name_taken"]
    assert not (env.agent_root / "ledger.jsonl").exists()


# --- 7: statuses that give no file ---------------------------------------------------


def test_known_repeat_and_hold_never_produce_a_file(env):
    held = invoice(
        pdf(3),
        status="hold",
        vendor="Hold Vendor",
        number="H-1",
        flags=(
            Flag(code="x", severity="stop", text="the company could not be told"),
            Flag(code="y", severity="note", text="only a note"),
        ),
        company=None,
    )
    items = [invoice(pdf(1), status="known"), invoice(pdf(2), status="repeat"), held]
    before = snapshot(env.ap_root)
    report = env.run(items)
    assert outcomes(report) == ["not_new"] * 3
    assert snapshot(env.ap_root) == before
    assert "tracker (row 7)" in report.results[0].detail
    assert "another PDF of this run" in report.results[1].detail
    assert "held for a person" in report.results[2].detail
    lines = "\n".join(report_lines(report, show_list=False))
    assert "Hold Vendor" in lines and "H-1" in lines and "the company could not be told" in lines
    assert "only a note" not in lines
    assert report.results[0].planned.name is None


# --- 8: names that cannot be built ---------------------------------------------------


@pytest.mark.parametrize(
    "over",
    [
        {"vendor": ""},
        {"vendor": None},
        {"number": ""},
        {"number": None},
        {"day": None},
        {"amount": None},
        {"vendor": "Acme\x07 Ltd"},
        {"vendor": "A" * 250},
        {"vendor": " Leading Space Ltd"},
        {"company": None},
        {"company": "9999"},
    ],
)
def test_a_name_that_cannot_be_built_is_not_named_and_no_file(env, over):
    data = pdf(1)
    env.keep(data)
    before = snapshot(env.ap_root)
    report = env.run([invoice(data, **over)])
    assert outcomes(report) == ["not_named"]
    assert report.results[0].detail
    assert snapshot(env.ap_root) == before


# --- 9: folders are never created ----------------------------------------------------


@pytest.mark.parametrize("which", ["folder", "company"])
def test_a_missing_folder_blocks_and_is_not_created(tmp_path, which):
    env = Env(tmp_path)
    company = env.ap_root / COMPANIES.by_code("1391").folder
    shutil.rmtree(env.ap_root / folder_of("1391") if which == "folder" else company)
    data = pdf(1)
    env.keep(data)
    report = env.run([invoice(data)])
    assert outcomes(report) == ["blocked"]
    assert "not there" in report.results[0].detail
    assert not (env.ap_root / folder_of("1391")).exists()
    assert company.exists() == (which == "folder")
    assert env.ap.writes == []


# --- 10: the stored PDF ---------------------------------------------------------------


def test_a_missing_damaged_or_empty_stored_pdf_blocks_and_writes_nothing(env):
    missing, damaged, empty = pdf(1), pdf(2), pdf(3)
    env.agent.write_new(document_path(sha_of(damaged)), b"other bytes")
    env.agent.write_new(document_path(sha_of(empty)), b"")
    items = [
        invoice(missing, number="1"),
        invoice(damaged, number="2"),
        invoice(empty, number="3"),
    ]
    before = snapshot(env.ap_root)
    report = env.run(items)
    assert outcomes(report) == ["blocked"] * 3
    assert "damaged or not synced" in report.results[1].detail
    assert "damaged or not synced" in report.results[2].detail
    assert snapshot(env.ap_root) == before
    assert env.ap.writes == []


# --- 11: the same name anywhere else -------------------------------------------------


@pytest.mark.parametrize(
    "where",
    [
        lambda i: f"{folder_of('1391', 'awaiting_payment')}/{house(i)}",
        lambda i: f"{folder_of('1391', 'vendor_files')}/Acme/2026/03 2026/{house(i)}",
        lambda i: f"{folder_of('1279')}/{house(i)}",
        lambda i: f"{folder_of('1391')}/sub/{house(i).upper().replace('.PDF', '.pdf')}",
        lambda i: f"{folder_of('1391', 'awaiting_payment')}/{house(i).replace('.pdf', '.PDF')}",
    ],
)
def test_the_same_name_elsewhere_is_not_filed_again(env, where):
    data = pdf(1)
    item = invoice(data)
    env.keep(data)
    env.put(where(item), b"the team's own copy")
    before = snapshot(env.ap_root)
    report = env.run([item])
    assert outcomes(report) == ["same_name_elsewhere"]
    assert len(report.results[0].found) == 1
    assert snapshot(env.ap_root) == before
    assert env.ap.writes == []


# --- 12: probably there, and the parser ----------------------------------------------


def ex(name: str, folder="awaiting_payment", company="1391") -> ExistingFile:
    return ExistingFile(
        company=company, folder=folder, path=f"{folder_of(company, folder)}/{name}", name=name
    )


def decide(item, *existing):
    return plan_filing([item], list(existing), COMPANIES, NAMING)[0]


ITEM = invoice(
    pdf(1), vendor="Amazon Web Services, Inc.", number="2884258973", day=date(2026, 11, 1),
    amount="26758.45",
)


@pytest.mark.parametrize(
    "name",
    [
        "AWS Inv. 2884258973 11-1-2026 $26,758.45.pdf",  # other spelling, same number+date+amount
        "AWS Inv. 2884258973 11-1-2026 $99.00.pdf",  # same date, other amount
        "AWS Inv. 2884258973 11-2-2026 $26,758.45.pdf",  # other date, same amount
        "AWS Inv. 0002884258973 11-1-2026 $1.00.PDF",  # leading zeros
    ],
)
def test_probably_there(name):
    plan = decide(ITEM, ex(name))
    assert plan.decision == "probably_there"
    assert plan.found == (ex(name).path,)


@pytest.mark.parametrize(
    "name",
    [
        "AWS Inv. 2884258973 11-2-2026 $99.00.pdf",  # same number, date and amount both differ
        "AWS Inv. 2884258974 11-1-2026 $26,758.45.pdf",  # other number, same date and amount
        "AWS 2884258973 11-1-2026 $26,758.45.pdf",  # does not parse
        "notes.pdf",
    ],
)
def test_not_probably_there(name):
    assert decide(ITEM, ex(name)).decision == "file"


def test_a_number_written_with_other_punctuation_still_matches():
    item = invoice(pdf(1), vendor="ASAP Courier Service", number="6695-7777", amount="50.00")
    other = ex("ASAP Courier Service Inv. 66957777 3-9-2026 $50.00.pdf")
    assert decide(item, other).decision == "probably_there"
    nodate = ex("ASAP Courier Service Inv. 66957777 3-9-2026 $51.00.pdf")
    assert decide(item, nodate).decision == "file"


def test_an_empty_normalised_number_never_matches():
    item = invoice(pdf(1), vendor="V", number="--", day=date(2026, 3, 1), amount="5.00")
    assert decide(item, ex("W Inv. -- 3-1-2026 $5.00.pdf")).decision == "file"


def test_a_credit_memo_is_not_taken_for_its_invoice():
    item = invoice(pdf(1), vendor="V", number="55", day=date(2026, 3, 1), amount="-69.87")
    assert decide(item, ex("W Inv. 55 3-5-2026 $69.87.pdf")).decision == "file"
    assert decide(item, ex("W Inv. 55 3-5-2026 $(69.87).pdf")).decision == "probably_there"


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("Acme Inv. 1 3-1-2026 $1,234.50.pdf", ("Acme", "1", date(2026, 3, 1), D("1234.50"))),
        ("Acme Inv. 77 3-1-2026 $1,234.50.PDF", ("Acme", "77", date(2026, 3, 1), D("1234.50"))),
        ("Acme Inv. 9 12-31-2026 CAD$15,340.12.pdf",
         ("Acme", "9", date(2026, 12, 31), D("15340.12"))),
        ("Acme Inv. 9 1-5-2026 $(69.87).pdf", ("Acme", "9", date(2026, 1, 5), D("-69.87"))),
        ("Acme Inv. 9 1-5-2026 (69.87).pdf", ("Acme", "9", date(2026, 1, 5), D("-69.87"))),
        ("Acme Inv. 9 1-5-2026 €198,056.01.pdf", ("Acme", "9", date(2026, 1, 5), D("198056.01"))),
        ("Acme Inv. 9 1-5-2026 £5.00.pdf", ("Acme", "9", date(2026, 1, 5), D("5.00"))),
        ("Acme Inv. 9 1-5-2026 12.5.pdf", ("Acme", "9", date(2026, 1, 5), D("12.5"))),
        ("Inv. Inv. 3 1-5-2026 $5.00.pdf", ("Inv.", "3", date(2026, 1, 5), D("5.00"))),
        ("Big Inv. Co Inv. A-1 1-5-2026 $5.00.pdf",
         ("Big Inv. Co", "A-1", date(2026, 1, 5), D("5.00"))),
        ("Acme Inv. two words 1-5-2026 $5.00.pdf",
         ("Acme", "two words", date(2026, 1, 5), D("5.00"))),
    ],
)
def test_parse_house_name(name, expected):
    got = parse_house_name(name)
    assert got is not None
    assert (got.vendor, got.number, got.day, got.amount) == expected


@pytest.mark.parametrize(
    "name",
    [
        "notes.pdf",
        "Acme 1 3-1-2026 $5.00.pdf",
        "Acme Inv. 1 3-1-2026 $5.00.txt",
        "Acme Inv. 1 13-45-2026 $5.00.pdf",
        "Acme Inv. 1 2-30-2026 $5.00.pdf",
        "Acme Inv. 1 3-1-2026 five.pdf",
        "Acme Inv. 1 3-1-2026 $5,00.pdf",
        "Acme Inv. 1 3-1-2026.pdf",
        " Inv. 1 3-1-2026 $5.00.pdf",
        "Acme Inv.  3-1-2026 $5.00.pdf",
        "Acme Inv. 1 3-1-2026 $.pdf",
        "Acme Inv. 1 3-1-2026 $1.2.3.pdf",
    ],
)
def test_parse_house_name_none(name):
    assert parse_house_name(name) is None


# --- 13: two of a name in one run ----------------------------------------------------


def test_two_new_invoices_with_one_name_the_first_is_filed(env):
    one, two = pdf(1), pdf(2)
    env.keep(one)
    env.keep(two)
    items = [invoice(one), invoice(two)]  # same fields, different bytes
    report = env.run(items)
    assert outcomes(report) == ["filed", "clash_in_run"]
    assert (env.ap_root / target_of(items[0])).read_bytes() == one
    assert len(env.ap.writes) == 1
    assert env.ap.writes[0] == target_of(items[0])


def test_a_clash_with_a_name_case_differing_is_still_a_clash(env):
    one, two = pdf(1), pdf(2)
    items = [invoice(one, vendor="ACME"), invoice(two, vendor="acme")]
    assert [p.decision for p in env.plan(items)] == ["file", "clash_in_run"]


def test_a_second_one_after_a_blocked_first_is_judged_on_its_own(env):
    # the first is not filed because the team has it; the second is the same name again
    one, two = pdf(1), pdf(2)
    first = invoice(one)
    env.put(f"{folder_of('1391', 'awaiting_payment')}/{house(first)}", b"team")
    plan = env.plan([first, invoice(two)])
    assert [p.decision for p in plan] == ["same_name_elsewhere", "same_name_elsewhere"]


# --- 14: the ledger knows the PDF under another path ----------------------------------


def ledger_line(seq, phase, sha, path=None, **extra):
    line = {"seq": seq, "at": "2026-11-14T09:30:00", "action": f"file-{sha}", "phase": phase}
    if phase in ("intent", "blocked"):
        line.update(kind="file_invoice", params={"sha256": sha, "path": path})
    line.update(extra)
    return json.dumps(line) + "\n"


@pytest.mark.parametrize("phases", [("intent", "done"), ("intent",)])
def test_the_ledger_has_it_under_another_path_blocks_and_writes_nothing(env, phases):
    data = pdf(1)
    item = invoice(data)
    env.keep(data)
    old = f"{folder_of('1391')}/Old Vendor Name Inv. INV-1 3-1-2026 $100.00.pdf"
    text = "".join(
        ledger_line(n, p, item.sha256, old, **({"result": {}} if p == "done" else {}))
        for n, p in enumerate(phases, start=1)
    )
    env.agent.append_text("ledger.jsonl", text)
    before = snapshot(env.ap_root)
    ledger_before = (env.agent_root / "ledger.jsonl").read_bytes()
    report = env.run([item])
    assert outcomes(report) == ["blocked"]
    detail = report.results[0].detail
    assert old in detail and target_of(item) in detail and "a person decides" in detail
    assert snapshot(env.ap_root) == before
    assert (env.agent_root / "ledger.jsonl").read_bytes() == ledger_before


def test_ledger_done_with_the_same_path_is_filed_earlier_before_the_plan_decides(env):
    data = pdf(1)
    item = invoice(data)
    env.keep(data)
    env.put(f"{folder_of('1391', 'awaiting_payment')}/{house(item)}", b"team")
    text = ledger_line(1, "intent", item.sha256, target_of(item)) + ledger_line(
        2, "done", item.sha256, result={}
    )
    env.agent.append_text("ledger.jsonl", text)
    assert outcomes(env.run([item])) == ["filed_earlier"]


# --- 15 and 18: the path is always safe; odd characters ------------------------------


@pytest.mark.parametrize(
    "vendor",
    ["..\\..\\evil", "../../evil", "a/b\\c", "..", "C:\\Windows\\x", "\\\\server\\share"],
)
def test_a_vendor_with_path_pieces_gives_a_plain_name_or_none(env, vendor):
    data = pdf(1)
    env.keep(data)
    report = env.run([invoice(data, vendor=vendor)])
    (result,) = report.results
    assert result.outcome in ("filed", "not_named")
    if result.target:
        assert result.target.count("/") == folder_of("1391").count("/") + 1
        assert "\\" not in result.name
    assert not (env.ap_root.parent / "evil").exists()
    for written in env.ap.writes:
        assert written.rsplit("/", 1)[0] == folder_of("1391")


def test_names_with_odd_characters_are_filed(env):
    vendors = [
        ("Smith & Sons", "USD"),
        ("O'Brien (Montreal) Ltd", "CAD"),
        ("100% Pure %20 Co", "USD"),
        ("Café Société Générale", "EUR"),
        ("Müller GmbH", "EUR"),
        ("Pounds Ltd", "GBP"),
        ("Tenable/Cleverbridge", "USD"),
    ]
    items = []
    for n, (vendor, currency) in enumerate(vendors):
        data = pdf(n)
        env.keep(data)
        items.append(invoice(data, vendor=vendor, currency=currency, number=f"X{n}"))
    report = env.run(items)
    assert outcomes(report) == ["filed"] * len(items)
    for item in items:
        assert (env.ap_root / target_of(item)).read_bytes() == pdf(items.index(item))
    assert any("€" in i for i in snapshot(env.ap_root))
    assert any("Tenable-Cleverbridge" in i for i in snapshot(env.ap_root))


# --- 16: locked files ----------------------------------------------------------------


class LockedRead:
    def __init__(self, inner, path):
        self._inner, self._path = inner, path

    def __getattr__(self, name):
        return getattr(self._inner, name)

    def read_bytes(self, path):
        if path == self._path:
            raise FileBusyError(path)
        return self._inner.read_bytes(path)


def test_a_locked_stored_document_is_busy_then_filed_next_run(env):
    data = pdf(1)
    item = invoice(data)
    env.keep(data)
    locked = LockedRead(env.agent, document_path(item.sha256))
    report = env.run([item], agent=locked)
    assert outcomes(report) == ["busy"]
    assert snapshot(env.ap_root) == {}
    assert env.ap.writes == []
    assert outcomes(env.run([item])) == ["filed"]


def test_a_locked_target_is_busy_and_nothing_is_written(env):
    data = pdf(1)
    item = invoice(data)
    env.keep(data)
    env.put(target_of(item), data)
    locked = LockedRead(env.ap, target_of(item))
    before = snapshot(env.ap_root)
    assert outcomes(env.run([item], ap=locked)) == ["busy"]
    assert outcomes(env.run([item], ap=locked, write=False)) == ["busy"]
    assert snapshot(env.ap_root) == before
    assert env.ap.writes == []
    assert not env.ledger_lines()  # a lock is not logged as a block
    assert outcomes(env.run([item])) == ["already_filed"]


# --- 17: the ledger fails --------------------------------------------------------------


class LedgerLocksAfter:
    def __init__(self, inner, n):
        self._inner, self._left = inner, n

    def __getattr__(self, name):
        return getattr(self._inner, name)

    def append_text(self, path, text):
        if self._left <= 0:
            raise FileBusyError(path)
        self._left -= 1
        self._inner.append_text(path, text)


def test_a_failing_ledger_stops_the_run_and_nothing_is_written_after(env):
    items = []
    for n in range(4):
        data = pdf(n)
        env.keep(data)
        items.append(invoice(data, number=f"N{n}"))
    ledger_store = LedgerLocksAfter(env.agent, 4)  # two items fully logged, the third fails
    report = env.run(items, agent=ledger_store)
    got = outcomes(report)
    assert got[:2] == ["filed", "filed"]
    assert got[3] == "not_attempted"
    assert report.stopped and "Ledger" in report.stopped
    assert len(env.ap.writes) == 2
    for item in items[2:]:
        assert not (env.ap_root / target_of(item)).exists()
    assert "stopped" in " ".join(report_lines(report, show_list=False)).lower()
    # the next run finishes the rest
    assert outcomes(env.run(items)) == ["filed_earlier", "filed_earlier", "filed", "filed"]


def test_a_ledger_that_fails_after_the_copy_does_not_call_it_unattempted(env):
    data = pdf(1)
    item = invoice(data)
    env.keep(data)
    report = env.run([item], agent=LedgerLocksAfter(env.agent, 1))  # intent ok, done fails
    (result,) = report.results
    assert (env.ap_root / target_of(item)).read_bytes() == data
    assert result.outcome == "blocked" and "next run" in result.detail
    assert outcomes(env.run([item])) == ["already_filed"]


# --- other failures per item -----------------------------------------------------------


class FailsOn:
    def __init__(self, inner, path, error):
        self._inner, self._path, self._error = inner, path, error

    def __getattr__(self, name):
        return getattr(self._inner, name)

    def write_new(self, path, data):
        if path == self._path:
            raise self._error
        self._inner.write_new(path, data)


@pytest.mark.parametrize(
    ("error", "outcome"),
    [
        (OSError(28, "No space left on device"), "blocked"),
        (FileExistsError("appeared"), "name_taken"),
        (FileBusyError("locked"), "busy"),
        (RuntimeError("odd"), "blocked"),
    ],
)
def test_one_failing_item_does_not_stop_the_others(env, error, outcome):
    one, two = pdf(1), pdf(2)
    env.keep(one)
    env.keep(two)
    items = [invoice(one, number="A"), invoice(two, number="B")]
    ap = FailsOn(env.ap, target_of(items[0]), error)
    report = env.run(items, ap=ap)
    assert outcomes(report) == [outcome, "filed"]
    assert (env.ap_root / target_of(items[1])).read_bytes() == two
    if isinstance(error, RuntimeError):
        assert "RuntimeError" in report.results[0].detail
    assert report.stopped == ""


class VanishAfterWrite:
    """write_new says nothing but the file is not there afterwards (a sync that dropped it)."""

    def __init__(self, inner):
        self._inner = inner

    def __getattr__(self, name):
        return getattr(self._inner, name)

    def write_new(self, path, data):
        return None


def test_a_copy_that_does_not_check_out_is_blocked(env):
    data = pdf(1)
    env.keep(data)
    report = env.run([invoice(data)], ap=VanishAfterWrite(env.ap))
    assert outcomes(report) == ["blocked"]
    assert "did not check out" in report.results[0].detail


# --- list_existing ----------------------------------------------------------------------


def test_list_existing_finds_pdfs_in_the_three_folders_by_name_only(env):
    env.put(f"{folder_of('1391')}/a.pdf", b"1")
    env.put(f"{folder_of('1391')}/b.PDF", b"1")
    env.put(f"{folder_of('1391')}/c.txt", b"1")
    env.put(f"{folder_of('1279', 'awaiting_payment')}/d.pdf", b"1")
    env.put(f"{folder_of('1320', 'vendor_files')}/V/2026/03 2026/e.Pdf", b"1")
    env.put(f"{COMPANIES.by_code('1391').folder}/{FOLDERS.ap}/Other folder/f.pdf", b"1")
    got = {(e.company, e.folder, e.name) for e in list_existing(env.ap, COMPANIES)}
    assert got == {
        ("1391", "not_recorded", "a.pdf"),
        ("1391", "not_recorded", "b.PDF"),
        ("1279", "awaiting_payment", "d.pdf"),
        ("1320", "vendor_files", "e.Pdf"),
    }
    one = next(e for e in list_existing(env.ap, COMPANIES) if e.name == "e.Pdf")
    assert one.path == f"{folder_of('1320', 'vendor_files')}/V/2026/03 2026/e.Pdf"


def test_list_existing_reads_no_contents(env):
    env.put(f"{folder_of('1391')}/a.pdf", b"1")

    class NoRead:
        def __init__(self, inner):
            self._inner = inner

        def __getattr__(self, name):
            return getattr(self._inner, name)

        def read_bytes(self, path):
            raise AssertionError("a file was read")

    assert len(list_existing(NoRead(env.ap), COMPANIES)) == 1


# --- the text for the clerk ---------------------------------------------------------------


def test_report_lines_in_plain_words(env):
    a, b, c, d = pdf(1), pdf(2), pdf(3), pdf(4)
    for x in (a, b, c, d):
        env.keep(x)
    filed = invoice(a, number="F1")
    taken = invoice(b, number="T1")
    env.put(target_of(taken), b"other")
    elsewhere = invoice(c, number="E1")
    env.put(f"{folder_of('1391', 'awaiting_payment')}/{house(elsewhere)}", b"team")
    unnamed = invoice(d, vendor="")
    known = invoice(pdf(5), status="known", vendor="Known Vendor", number="K1")
    report = env.run([filed, taken, elsewhere, unnamed, known])
    short = report_lines(report, show_list=False)
    text = "\n".join(short)
    assert "sha256" not in text.lower() and "Traceback" not in text
    assert house(filed) in text and house(taken) in text
    assert house(elsewhere) in text and "Awaiting Payment" in text
    assert "Known Vendor" not in text
    full = "\n".join(report_lines(report, show_list=True))
    assert "Known Vendor" in full
    env.keep(pdf(9))
    dry = report_lines(env.run([invoice(pdf(9), number="Z")], write=False), show_list=False)
    assert any("would" in line.lower() for line in dry)
