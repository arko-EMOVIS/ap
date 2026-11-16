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
    file_action_id,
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
        self.ap = Recording(LocalFileStore(self.ap_root, make_folders=False))

    def keep(self, data: bytes) -> str:
        """Put a document into the agent store the way keep does; returns its sha256."""
        self.agent.write_new(document_path(sha_of(data)), data)
        return sha_of(data)

    def put(self, rel: str, data: bytes) -> None:
        path = self.ap_root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)

    def plan(self, items):
        return plan_filing(items, list_existing(self.ap, COMPANIES).files, COMPANIES, NAMING)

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
        ("intent", file_action_id(item.sha256, target_of(item))),
        ("done", file_action_id(item.sha256, target_of(item))),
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
        "AWS Inv. 2884258973 11-1-2026 $26,758.45.pdf",  # all three equal, other spelling
        "AWS Inv. 0002884258973 11-1-2026 $26,758.45.PDF",  # leading zeros
        "Amazon Inv. 2884258973 11-1-2026 $99.00.pdf",  # same first word, date equal only
        "Amazon Web Inv. 2884258973 11-2-2026 $26,758.45.pdf",  # same first word, amount only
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
        "AWS Inv. 2884258973 11-1-2026 $99.00.pdf",  # date only, and other vendor
        "AWS Inv. 2884258973 11-2-2026 $26,758.45.pdf",  # amount only, and other vendor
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
    neither = ex("ASAP Courier Service Inv. 66957777 3-9-2026 $51.00.pdf")
    assert decide(item, neither).decision == "file"


def test_an_empty_normalised_number_never_matches():
    item = invoice(pdf(1), vendor="V", number="--", day=date(2026, 3, 1), amount="5.00")
    assert decide(item, ex("W Inv. -- 3-1-2026 $5.00.pdf")).decision == "file"


def test_a_credit_memo_is_not_taken_for_its_invoice():
    item = invoice(pdf(1), vendor="Vee Co", number="55", day=date(2026, 3, 1), amount="-69.87")
    assert decide(item, ex("Vee Inv. 55 3-5-2026 $69.87.pdf")).decision == "file"
    assert decide(item, ex("Vee Inv. 55 3-5-2026 $(69.87).pdf")).decision == "probably_there"


def test_a_tail_of_the_number_matches_only_with_date_and_amount_both():
    item = invoice(pdf(1), vendor="Acme", number="INV-2025-142844-555726", amount="80.00")
    both = ex("Acme Inv. 142844-555726 3-1-2026 $80.00.pdf")
    assert decide(item, both).decision == "probably_there"
    only_date = ex("Acme Inv. 142844-555726 3-1-2026 $81.00.pdf")
    assert decide(item, only_date).decision == "file"
    only_amount = ex("Acme Inv. 142844-555726 3-2-2026 $80.00.pdf")
    assert decide(item, only_amount).decision == "file"
    short = invoice(pdf(1), vendor="Acme", number="INV-12345", amount="80.00")
    assert decide(short, ex("Acme Inv. 12345 3-1-2026 $80.00.pdf")).decision == "file"


def test_the_same_number_with_one_equal_needs_the_same_first_word_of_the_vendor():
    north = invoice(
        pdf(1), vendor="Northern Power", number="1001", day=date(2026, 3, 1), amount="250.00"
    )
    assert decide(north, ex("Zed Cleaning Inv. 1001 3-9-2024 $250.00.pdf")).decision == "file"
    osnet = invoice(
        pdf(1), vendor="Osnet Wireless", number="INV-28840-3024191", day=date(2026, 10, 6),
        amount="2177.42",
    )
    other = ex("Osnet Wireless Inv. INV-28840-3024191 10-20-2026 $2,177.42.pdf")
    assert decide(osnet, other).decision == "probably_there"
    # a one-letter first word proves nothing
    one = invoice(pdf(1), vendor="A Co", number="1001", day=date(2026, 3, 1), amount="250.00")
    assert decide(one, ex("A Inv. 1001 3-9-2024 $250.00.pdf")).decision == "file"
    # capitals and punctuation do not matter
    big = invoice(
        pdf(1), vendor="ACME, Inc.", number="1001", day=date(2026, 3, 1), amount="250.00"
    )
    theirs = ex("acme parts Inv. 1001 3-9-2024 $250.00.pdf")
    assert decide(big, theirs).decision == "probably_there"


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
    action = file_action_id(sha, path)
    line = {"seq": seq, "at": "2026-11-14T09:30:00", "action": action, "phase": phase}
    if phase in ("intent", "blocked"):
        line.update(kind="file_invoice", params={"sha256": sha, "path": path})
    line.update(extra)
    return json.dumps(line) + "\n"


def test_ledger_done_with_the_same_path_is_filed_earlier_before_the_plan_decides(env):
    data = pdf(1)
    item = invoice(data)
    env.keep(data)
    env.put(f"{folder_of('1391', 'awaiting_payment')}/{house(item)}", b"team")
    text = ledger_line(1, "intent", item.sha256, target_of(item)) + ledger_line(
        2, "done", item.sha256, target_of(item), result={}
    )
    env.agent.append_text("ledger.jsonl", text)
    assert outcomes(env.run([item])) == ["filed_earlier"]


def renamed(item, vendor):
    return item.model_copy(update={"vendor_name": vendor})


def test_name_taken_by_someones_file_then_the_name_changes_files_under_the_new_name(env):
    data = pdf(1)
    first = invoice(data, vendor="Old Name")
    env.keep(data)
    env.put(target_of(first), b"somebody else's")
    assert outcomes(env.run([first])) == ["name_taken"]
    assert env.ledger_lines()[-1]["phase"] == "blocked"
    # a person corrects the date and the amount, so the name changes (and the other
    # person's file no longer looks like this invoice)
    second = first.model_copy(update={"invoice_date": date(2026, 4, 2), "amount": D("101.00")})
    assert outcomes(env.run([second])) == ["filed"]
    assert (env.ap_root / target_of(second)).read_bytes() == data
    assert (env.ap_root / target_of(first)).read_bytes() == b"somebody else's"


def test_filed_as_a_and_the_name_becomes_b_is_not_copied_again(env):
    data = pdf(1)
    first = invoice(data, vendor="Old Name")
    env.keep(data)
    assert outcomes(env.run([first])) == ["filed"]
    second = renamed(first, "New Name")
    before = (snapshot(env.ap_root), snapshot(env.agent_root))
    (result,) = env.run([second]).results
    assert result.outcome == "filed_earlier"
    assert target_of(first) in result.detail and house(second) in result.detail
    assert "a person decides which name is right" in result.detail
    assert (snapshot(env.ap_root), snapshot(env.agent_root)) == before
    assert not (env.ap_root / target_of(second)).exists()


def kill_first_file(env, item, *, write_number, partial):
    clock = Clock(write_number, partial)
    agent, ap = Dying(env.agent, clock), Dying(env.ap, clock)
    with pytest.raises(Killed):
        env.run([item], agent=agent, ap=ap, ledger=Ledger(agent))


def test_killed_mid_write_of_a_then_the_name_becomes_b_is_blocked(env):
    data = pdf(1)
    first = invoice(data, vendor="Old Name")
    env.keep(data)
    kill_first_file(env, first, write_number=2, partial=True)  # 1 = intent, 2 = the PDF
    partial_bytes = (env.ap_root / target_of(first)).read_bytes()
    assert 0 < len(partial_bytes) < len(data)
    second = renamed(first, "New Name")
    before = (snapshot(env.ap_root), snapshot(env.agent_root))
    (result,) = env.run([second]).results
    assert result.outcome == "blocked"
    assert "cut-off copy" in result.detail and target_of(first) in result.detail
    assert (snapshot(env.ap_root), snapshot(env.agent_root)) == before
    assert env.ap.writes == [target_of(first)]


def test_killed_after_the_intent_before_any_bytes_then_the_name_becomes_b_files_as_b(env):
    data = pdf(1)
    first = invoice(data, vendor="Old Name")
    env.keep(data)
    kill_first_file(env, first, write_number=2, partial=False)
    assert not (env.ap_root / target_of(first)).exists()
    second = renamed(first, "New Name")
    assert outcomes(env.run([second])) == ["filed"]
    assert (env.ap_root / target_of(second)).read_bytes() == data
    assert not (env.ap_root / target_of(first)).exists()


def test_killed_after_the_whole_copy_but_before_done_then_a_new_name_is_not_copied_again(env):
    data = pdf(1)
    first = invoice(data, vendor="Old Name")
    env.keep(data)
    kill_first_file(env, first, write_number=3, partial=False)  # 3 = the "done" line
    assert (env.ap_root / target_of(first)).read_bytes() == data
    second = renamed(first, "New Name")
    (result,) = env.run([second]).results
    assert result.outcome == "filed_earlier" and "a person decides" in result.detail
    assert not (env.ap_root / target_of(second)).exists()


def test_a_cut_off_copy_under_the_same_name_is_blocked_with_its_own_wording(env):
    data = pdf(1)
    item = invoice(data)
    env.keep(data)
    kill_first_file(env, item, write_number=2, partial=True)
    before = (snapshot(env.ap_root), snapshot(env.agent_root))
    for write in (False, True, True):
        (result,) = env.run([item], write=write).results
        assert result.outcome == "blocked"
        assert "a cut-off copy from a stopped run may be there under this name" in result.detail
        assert "a person removes it, then the next run copies it" in result.detail
    assert (snapshot(env.ap_root), snapshot(env.agent_root)) == before
    # the person removes it; the next run copies it
    (env.ap_root / target_of(item)).unlink()
    assert outcomes(env.run([item])) == ["filed"]
    assert (env.ap_root / target_of(item)).read_bytes() == data


def test_a_file_that_appears_while_writing_after_an_intent_uses_the_cut_off_wording(env):
    data = pdf(1)
    item = invoice(data)
    env.keep(data)
    ap = FailsOn(env.ap, target_of(item), FileExistsError("appeared"))
    (result,) = env.run([item], ap=ap).results
    assert result.outcome == "blocked" and "cut-off copy" in result.detail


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
        (FileExistsError("appeared"), "blocked"),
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
    got = {(e.company, e.folder, e.name) for e in list_existing(env.ap, COMPANIES).files}
    assert got == {
        ("1391", "not_recorded", "a.pdf"),
        ("1391", "not_recorded", "b.PDF"),
        ("1279", "awaiting_payment", "d.pdf"),
        ("1320", "vendor_files", "e.Pdf"),
    }
    one = next(e for e in list_existing(env.ap, COMPANIES).files if e.name == "e.Pdf")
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

    assert len(list_existing(NoRead(env.ap), COMPANIES).files) == 1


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


# --- review round: stops, invisible characters, missing folders, forgiving names ----------


def test_a_stopped_invoice_is_filed_and_listed_for_review(env):
    data = pdf(1)
    env.keep(data)
    stop = Flag(code="bank_change", severity="stop", text="the bank details look changed")
    note = Flag(code="n", severity="note", text="only a note")
    stopped = invoice(data, vendor="Stopped Vendor", number="S-1", flags=(note, stop))
    blank_and_stopped = invoice(pdf(2), vendor="", flags=(stop,))
    fine = invoice(pdf(3), number="F-1", flags=(note, Flag(code="f", severity="flag", text="x")))
    env.keep(pdf(3))
    plan = env.plan([stopped, blank_and_stopped, fine])
    assert [p.decision for p in plan] == ["file", "not_named", "file"]
    assert plan[0].target == target_of(stopped)
    assert plan[0].stop_texts == ("the bank details look changed",)
    assert plan[2].stop_texts == ()
    report = env.run([stopped, blank_and_stopped, fine])
    assert outcomes(report) == ["filed", "not_named", "filed"]
    assert env.ap.writes == [target_of(stopped), target_of(fine)]
    text = "\n".join(report_lines(report, show_list=False))
    assert "Stopped by a check, to review" in text
    assert "Stopped Vendor" in text and "S-1" in text and "the bank details look changed" in text
    assert "only a note" not in text
    counted = [x for x in text.split("\n") if "stopped by a check" in x
               and x.strip().startswith("2")]
    assert counted


@pytest.mark.parametrize(
    "over",
    [
        {"number": " "},
        {"number": " "},
        {"number": "​"},
        {"number": "​  "},
        {"vendor": "​"},
        {"vendor": "  "},
        {"vendor": "Ac‮me"},
        {"vendor": "Ac me"},
        {"vendor": "Ac me"},
        {"vendor": "Ac​me"},
        {"number": "1​2"},
        {"number": "1 2"},
    ],
)
def test_blank_looking_or_invisible_characters_are_not_named(env, over):
    data = pdf(1)
    env.keep(data)
    report = env.run([invoice(data, **over)])
    assert outcomes(report) == ["not_named"]
    assert "blank" in report.results[0].detail or "invisible" in report.results[0].detail
    assert env.ap.writes == []


def test_a_plain_space_inside_a_name_is_fine(env):
    assert env.plan([invoice(pdf(1), vendor="Two Words Ltd")])[0].decision == "file"


def test_list_existing_reports_the_folders_that_are_missing_or_not_folders(tmp_path):
    env = Env(tmp_path)
    assert list_existing(env.ap, COMPANIES).missing == ()
    shutil.rmtree(env.ap_root / folder_of("1279", "awaiting_payment"))
    shutil.rmtree(env.ap_root / folder_of("1320", "vendor_files"))
    (env.ap_root / folder_of("1320", "vendor_files")).write_bytes(b"a file, not a folder")
    shutil.rmtree(env.ap_root / COMPANIES.by_code("1280").folder)
    got = list_existing(env.ap, COMPANIES).missing
    assert set(got) == {
        folder_of("1279", "awaiting_payment"),
        folder_of("1320", "vendor_files"),
        *(folder_of("1280", w) for w in ("not_recorded", "awaiting_payment", "vendor_files")),
    }
    assert len(got) == 5


def test_a_folder_that_vanishes_between_the_check_and_the_write_is_blocked_not_made(env):
    data = pdf(1)
    item = invoice(data)
    env.keep(data)
    shutil.rmtree(env.ap_root / folder_of("1391"))

    class Lying:
        def __init__(self, inner):
            self._inner = inner

        def __getattr__(self, name):
            return getattr(self._inner, name)

        def exists(self, path):
            return True if path == folder_of("1391") else self._inner.exists(path)

    report = env.run([item], ap=Lying(env.ap))
    assert outcomes(report) == ["blocked"]
    assert not (env.ap_root / folder_of("1391")).exists()


def test_an_unexpected_error_does_not_claim_nothing_was_done(env):
    data = pdf(1)
    env.keep(data)

    class Odd:
        def __init__(self, inner):
            self._inner = inner

        def __getattr__(self, name):
            return getattr(self._inner, name)

        def exists(self, path):
            raise RuntimeError("odd")

    (result,) = env.run([invoice(data)], ap=Odd(env.ap)).results
    assert result.outcome == "blocked"
    assert "unexpected error (RuntimeError)" in result.detail
    assert "may or may not have been copied" in result.detail
    assert "the next run will tell" in result.detail


@pytest.mark.parametrize(
    ("name", "vendor", "number", "amount"),
    [
        ("Acme inv. 9 1-5-2026 $5.00.pdf", "Acme", "9", D("5.00")),
        ("Acme Inv 9 1-5-2026 $5.00.pdf", "Acme", "9", D("5.00")),
        ("Acme INV. 9 1-5-2026 $5.00.PDF", "Acme", "9", D("5.00")),
        ("Acme Inv. 9 1-5-2026 $5.00 (2).pdf", "Acme", "9", D("5.00")),
        ("Acme Inv. 9 1-5-2026 $5.00 - Copy.pdf", "Acme", "9", D("5.00")),
        ("Acme Inv. 9 1-5-2026 $5.00 - Copy (2).pdf", "Acme", "9", D("5.00")),
        ("Acme Inv. 9 1-5-2026 $5.00   .pdf", "Acme", "9", D("5.00")),
        ("Acme Inv. 9 1-5-2026 USD100.00.pdf", "Acme", "9", D("100.00")),
        ("Acme Inv. 9 1-5-2026 USD$100.00.pdf", "Acme", "9", D("100.00")),
        ("Acme Inv. 9 1-5-2026 $(69.87).pdf", "Acme", "9", D("-69.87")),
        ("Big Inv Co inv. 9 1-5-2026 $5.00.pdf", "Big Inv Co", "9", D("5.00")),
    ],
)
def test_parse_house_name_forgives_hand_typed_names(name, vendor, number, amount):
    got = parse_house_name(name)
    assert got is not None
    day = date(2026, 1, 5)
    assert (got.vendor, got.number, got.day, got.amount) == (vendor, number, day, amount)


# --- the command ---------------------------------------------------------------------


@pytest.fixture
def cli(tmp_path, monkeypatch):
    from tests.test_keep import write_config

    from apagent.check import ChecksReport

    cfg = write_config(tmp_path)
    ap_root = tmp_path / "AP"
    for code in CODES:
        for which in ("not_recorded", "awaiting_payment", "vendor_files"):
            (ap_root / folder_of(code, which)).mkdir(parents=True)
    state = {"pos_read": True}
    monkeypatch.setattr(
        "apagent.__main__._checked",
        lambda config_path: (None, ChecksReport(items=()), state["pos_read"]),
    )

    def run(*args):
        from apagent.__main__ import main

        return main(["--config", str(cfg), "file", *args])

    return run, ap_root, state, tmp_path / "AP" / "Co" / "Auto" / "_agent"


def test_the_command_runs_clean_when_everything_is_there(cli, capsys):
    run, *_ = cli
    assert run() == 0
    assert run("--write") == 0
    assert "Traceback" not in capsys.readouterr().out


def test_the_command_with_a_missing_folder_warns_and_never_copies_for_real(cli, capsys):
    run, ap_root, _, _ = cli
    shutil.rmtree(ap_root / folder_of("1279", "awaiting_payment"))
    assert run() == 0
    out = capsys.readouterr().out
    assert "not there" in out and folder_of("1279", "awaiting_payment") in out
    assert "incomplete" in out
    assert run("--write") == 1
    out = capsys.readouterr().out
    assert "nothing was copied" in out and "would be incomplete" in out
    assert not (ap_root / folder_of("1279", "awaiting_payment")).exists()


def test_the_command_without_the_po_list_warns_and_never_copies_for_real(cli, capsys):
    run, _, state, _ = cli
    state["pos_read"] = False
    assert run() == 0
    assert "PO list" in capsys.readouterr().out
    assert run("--write") == 1
    out = capsys.readouterr().out
    assert "the PO list decides the company, and it could not be read" in out
    assert "nothing was copied" in out


def test_the_command_says_so_plainly_when_the_ledger_cannot_be_opened(cli, capsys):
    run, _, _, state_dir = cli
    state_dir.mkdir(parents=True)
    (state_dir / "ledger.jsonl").write_bytes(b"")  # a placeholder that reads as empty
    assert run("--write") == 1
    out = capsys.readouterr().out
    assert "nothing was copied" in out and "Traceback" not in out


def test_the_command_says_so_plainly_when_a_folder_is_locked(cli, capsys, monkeypatch):
    run, *_ = cli

    def busy(self, folder):
        raise FileBusyError(folder)

    monkeypatch.setattr(LocalFileStore, "list_tree", busy)
    assert run("--write") == 1
    out = capsys.readouterr().out
    assert "nothing was copied" in out and "Traceback" not in out
