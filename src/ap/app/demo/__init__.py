"""Demo mode: the real Python on made-up data (Help, Show Demo Data).

``build(base, today)`` makes a NEW folder ``base / "Demo <date> <HHMMSS>"`` (a counter is added
if that name is taken; a folder is never reused, emptied or deleted) holding:

- ``AP Folders/``: a made-up sandbox laid out like the real one (``layout``): one folder per
  company in ``rules/companies.toml``, each with its AP folders, and the 1391 ``Automation``
  folder with ``SAP Exports``. The demo ``Config``'s ``sandbox_root`` is this folder.
- ``AP Demo.sqlite``: a fresh database, beside the sandbox and not in it (the real rule that a
  database is never inside the sandbox, ``Config.check_database_path``, holds unchanged).

Seeding is plug-in: every module here named ``seed_<NN>_<area>.py`` that defines
``seed(ctx: DemoContext) -> None`` runs, in name order, each in one transaction. A screen
builder adds its own module; nobody edits another's.

Everything made is invented (vendors, people, numbers) and every PDF says so on every page.
Nothing here reads ``config/local.toml``, the real database or the real folders.
"""

from __future__ import annotations

import hashlib
import importlib
import logging
import pkgutil
import random
import re
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time
from decimal import Decimal
from pathlib import Path

from ap.app.demo import layout
from ap.app.sample import invoice_pdf
from ap.config import Config, OutsideSandboxError, Paths, StoreSettings, User
from ap.io.store_sqlite import SQLiteStore
from ap.naming import safe_name
from ap.rules import CompanyRules, load_companies, load_naming

log = logging.getLogger(__name__)

DEFAULT_USER = "Pat Example"
SEED = 2026
_SEED_MODULE = re.compile(r"^seed_\d{2}_[a-z0-9_]+$")


class DemoClock:
    """The demo store's clock: a set moment while seeding (so history reads as if it happened
    over the past weeks), then ``now()``."""

    def __init__(self, now: Callable[[], datetime] | None = None) -> None:
        self._now = now or (lambda: datetime.now(UTC))
        self.fixed: datetime | None = None

    def __call__(self) -> datetime:
        return self.fixed or self._now()


@dataclass
class DemoWorld:
    """A built demo: its folder, the ``Config`` and fresh store on it, and its day."""

    root: Path
    config: Config
    store: SQLiteStore
    today: date
    user: str


@dataclass
class DemoContext:
    """What a ``seed_<NN>_<area>.seed(ctx)`` gets. ``rng`` is ``random.Random(2026)``, fresh for
    each seed module, so one module's data does not change when another is added. ``user`` is
    the demo's person (the config's ``user_name``); the store's ``by`` for code is ``PROGRAM``."""

    config: Config
    store: SQLiteStore
    today: date
    user: str
    rng: random.Random
    companies: CompanyRules
    clock: DemoClock = field(repr=False)

    # -- where things go ---------------------------------------------------------------
    def company_dir(self, code: str) -> Path:
        """``<sandbox>/<company folder>``."""
        return self.config.guard(self.config.sandbox_root / self.companies.by_code(code).folder)

    def ap_dir(self, code: str) -> Path:
        """``<company folder>/Accounts Payable``."""
        return self.config.guard(self.company_dir(code) / self.companies.folders.ap)

    def inbox_dir(self, code: str) -> Path:
        return self.config.guard(self.ap_dir(code) / layout.AP_INBOX)

    def to_record_dir(self, code: str) -> Path:
        return self.config.guard(self.ap_dir(code) / layout.TO_RECORD)

    def awaiting_dir(self, code: str) -> Path:
        return self.config.guard(self.ap_dir(code) / layout.AWAITING_PAYMENT)

    def vendor_files_dir(self, code: str) -> Path:
        return self.config.guard(self.ap_dir(code) / self.companies.folders.vendor_files)

    def paid_dir(self, code: str, vendor: str, paid_on: date) -> Path:
        """``Vendors' Files…/<Vendor>/YYYY/<month folder>`` in the company's month style."""
        style = self.companies.by_code(code).paid_month_folder
        month = f"{paid_on:%m}" if style == "MM" else f"{paid_on:%m %Y}"
        vendor_folder = safe_name(vendor, load_naming()).rstrip(". ")
        return self.config.guard(
            self.vendor_files_dir(code) / vendor_folder / f"{paid_on:%Y}" / month)

    def rel(self, path: Path) -> str:
        """``path`` relative to the sandbox root with ``/``, as ``DocumentFields.path`` wants."""
        full = self.config.guard(path)
        return full.relative_to(self.config.sandbox_root).as_posix()

    # -- making things ----------------------------------------------------------------
    def make_pdf(
        self,
        path: Path,
        *,
        vendor: str,
        invoice_no: str,
        invoice_date: date,
        amount: Decimal,
        currency: str = "USD",
        po: str | None = None,
        lines: Sequence[tuple[str, Decimal]] | None = None,
    ) -> Path:
        """Write a made-up invoice PDF at ``path`` (inside the demo sandbox; folders are made).
        Never overwrites: an existing file raises ``FileExistsError``."""
        full = self.config.guard(path)
        full.parent.mkdir(parents=True, exist_ok=True)
        data = invoice_pdf(vendor=vendor, invoice_no=invoice_no, invoice_date=invoice_date,
                           amount=amount, currency=currency, po=po, lines=lines,
                           bill_to="Sample Company (made up)")
        with full.open("xb") as fh:
            fh.write(data)
        return full

    @staticmethod
    def sha256(path: Path) -> str:
        return hashlib.sha256(path.read_bytes()).hexdigest()

    @contextmanager
    def at(self, when: date | datetime) -> Iterator[None]:
        """Changes made inside are stamped ``when`` (a date means 09:00 UTC that day)."""
        moment = when if isinstance(when, datetime) else datetime.combine(
            when, time(9, 0), tzinfo=UTC)
        before, self.clock.fixed = self.clock.fixed, moment
        try:
            yield
        finally:
            self.clock.fixed = before


def _new_folder(base: Path, stamp: datetime) -> Path:
    base.mkdir(parents=True, exist_ok=True)
    name = f"Demo {stamp:%Y-%m-%d %H%M%S}"
    for n in range(1, 1000):
        candidate = base / (name if n == 1 else f"{name} ({n})")
        try:
            candidate.mkdir()  # atomic: fails if it exists, so a folder is never reused
        except FileExistsError:
            continue
        return candidate
    raise FileExistsError(f"no free demo folder name under {base}")


def demo_config(root: Path, companies: CompanyRules, user: str) -> Config:
    """The demo's ``Config``: its sandbox is ``root/AP Folders``, its database beside it."""
    auto = companies.by_code(layout.AUTOMATION_COMPANY)
    ap = Path(auto.folder) / companies.folders.ap
    return Config(
        paths=Paths(sandbox_root=root / layout.SANDBOX, automation=ap / layout.AUTOMATION,
                    tracker=ap / layout.TRACKER),
        store=StoreSettings(database=root / layout.DATABASE),
        user=User(name=user),
    )


def _make_folders(ctx: DemoContext) -> None:
    for company in ctx.companies.company:
        for folder in (ctx.inbox_dir(company.code), ctx.to_record_dir(company.code),
                       ctx.awaiting_dir(company.code), ctx.vendor_files_dir(company.code)):
            folder.mkdir(parents=True, exist_ok=True)
    ctx.config.sap_exports_dir.mkdir(parents=True, exist_ok=True)


def seed_modules() -> list[str]:
    """The ``seed_<NN>_<area>`` modules of this package, in name order."""
    names = [m.name for m in pkgutil.iter_modules(__path__) if _SEED_MODULE.match(m.name)]
    return sorted(names)


def build(
    base: Path,
    today: date,
    user: str = DEFAULT_USER,
    *,
    now: Callable[[], datetime] | None = None,
) -> DemoWorld:
    """Make a new demo world under ``base`` (see the module's docstring). ``now`` is the store's
    clock after seeding (tests and ``scripts/make_mock_data.py`` fix it)."""
    clock = DemoClock(now)
    root = _new_folder(Path(base), clock())
    companies = load_companies()
    config = demo_config(root, companies, user)
    db = config.database_path  # refused if it were synced or in the sandbox
    if db.exists():
        raise FileExistsError(f"the demo database is already there: {db}")
    try:
        config.guard(db)
    except OutsideSandboxError:
        pass
    else:  # pragma: no cover - demo_config never does this
        raise RuntimeError("the demo database must not be inside the demo sandbox")
    store = SQLiteStore.open(db, clock=clock)
    ctx = DemoContext(config=config, store=store, today=today, user=user,
                      rng=random.Random(SEED), companies=companies, clock=clock)
    try:
        _make_folders(ctx)
        for name in seed_modules():
            module = importlib.import_module(f"{__name__}.{name}")
            seed = getattr(module, "seed", None)
            if not callable(seed):
                log.warning("demo seed module %s has no seed(ctx)", name)
                continue
            ctx.rng = random.Random(SEED)  # each module its own, so adding one changes no other
            with store.transaction():
                seed(ctx)
            clock.fixed = None
    except BaseException:
        store.close()  # a half-built world is left as it is (nothing deleted), but not held open
        raise
    log.info("demo world built in %s", root)
    return DemoWorld(root=root, config=config, store=store, today=today, user=user)
