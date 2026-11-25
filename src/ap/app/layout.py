"""Where an invoice's PDF lives at each step, as ONE interface (``FolderLayout``).

The screens ask the layout for a folder instead of building paths themselves:

- ``CompanyLayout``: the real per-company tree (Decisions 40): ``<company>/Accounts Payable/``
  ``AP Inbox``, ``1 To Record``, ``2 Awaiting Payment`` and
  ``Vendors' Files…/<Vendor>/YYYY/MM YYYY`` (1280: ``YYYY/MM``).
- ``FlatLayout``: a demo folder Arko picks (Decisions 50): ``Inbox``, ``Pending Invoices``,
  ``Recorded Invoices`` and ``Paid Invoices`` directly under the picked folder, no vendor
  folders, and AP's own files under ``AP App``.

``layout_of(config)`` gives the one the config names (``Paths.layout``). Every path a layout
returns has passed ``Config.guard`` (inside the sandbox root); a layout never makes a folder.
"""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import NamedTuple, Protocol

from ap.app.demo import layout as names
from ap.config import Config
from ap.rules import CompanyRules, load_companies

APP_FOLDER = "AP App"  # AP's own files (Originals, drafts, exports, the ledger), as filing_ops

# The demo folder's four folders (Arko, November 24, 2026), in the order an invoice moves.
FLAT_INBOX = "Inbox"
FLAT_PENDING = "Pending Invoices"
FLAT_RECORDED = "Recorded Invoices"
FLAT_PAID = "Paid Invoices"
FLAT_FOLDERS = (FLAT_INBOX, FLAT_PENDING, FLAT_RECORDED, FLAT_PAID)
FLAT_INBOX_KEY = "inbox"  # the inbox's key in file ids (a company code in CompanyLayout)


class MissingFolder(Exception):
    """A folder that must already be there is not (a layout never makes one)."""


class InboxDir(NamedTuple):
    """One folder where PDFs are dropped: its ``key`` (used in file ids), the company it is
    for (``None`` when the person picks the company on the form) and its path."""

    key: str
    company: str | None
    path: Path


class FolderLayout(Protocol):
    """What the screens need to know about where PDFs are."""

    kind: str
    # True when a paid PDF goes into a vendor's own folder that a person must confirm first.
    needs_vendor_folder: bool

    def inbox_dirs(self) -> list[InboxDir]: ...

    def pending_dir(self, company: str | None) -> Path:
        """Pending and Ready to Record invoices (made on first need by the Inbox's move)."""
        ...

    def recorded_dir(self, company: str | None) -> Path:
        """Recorded invoices waiting for payment, as it is on disk now; ``MissingFolder``
        when it is not there."""
        ...

    def paid_dir(self, company: str | None, vendor_folder: str | None, paid_on: date) -> Path:
        """Where a paid PDF is filed. With ``needs_vendor_folder`` the vendor folder must be
        given (a name under the company's vendor files) and the year and month below it may
        not exist yet; otherwise this is one folder that must exist."""
        ...

    def not_invoices_dir(self, inbox: Path) -> Path: ...

    def app_dir(self) -> Path:
        """AP's own files: ``Originals``, drafts, exports, metrics."""
        ...

    def plan(self) -> list[dict]:
        """For Settings: ``[{"company", "label", "folders": [{"key", "name", "path"}]}]``."""
        ...


class CompanyLayout:
    """The real per-company folders (today's behaviour, unchanged)."""

    kind = "company"
    needs_vendor_folder = True

    def __init__(self, config: Config, companies: CompanyRules | None = None) -> None:
        self.config = config
        self.companies = companies or load_companies()

    def ap_dir(self, company: str) -> Path:
        c = self.companies
        return self.config.guard(self.config.sandbox_root / c.by_code(company).folder
                                 / c.folders.ap)

    def inbox_dirs(self) -> list[InboxDir]:
        return [InboxDir(c.code, c.code, self.config.guard(self.ap_dir(c.code) / names.AP_INBOX))
                for c in self.companies.company]

    def pending_dir(self, company: str | None) -> Path:
        return self.config.guard(self.ap_dir(_code(company)) / names.TO_RECORD)

    def recorded_dir(self, company: str | None) -> Path:
        ap = self.ap_dir(_code(company))
        for name in (names.AWAITING_PAYMENT, self.companies.folders.awaiting_payment):
            if (ap / name).is_dir():
                return self.config.guard(ap / name)
        raise MissingFolder("This company's Awaiting Payment folder is not there, and AP does "
                            "not make folders here.")

    def vendor_files_dir(self, company: str) -> Path:
        return self.config.guard(self.ap_dir(company) / self.companies.folders.vendor_files)

    def paid_dir(self, company: str | None, vendor_folder: str | None, paid_on: date) -> Path:
        code = _code(company)
        if not vendor_folder:
            raise MissingFolder("This vendor has no confirmed folder yet.")
        vendor_dir = self.config.guard(self.vendor_files_dir(code) / vendor_folder)
        style = self.companies.by_code(code).paid_month_folder
        year = vendor_dir / f"{paid_on:%Y}"
        return self.config.guard(year / (f"{paid_on:%m}" if style == "MM" else f"{paid_on:%m %Y}"))

    def not_invoices_dir(self, inbox: Path) -> Path:
        from ap.app.inbox_service import NOT_INVOICES

        return self.config.guard(inbox / NOT_INVOICES)

    def app_dir(self) -> Path:
        return self.config.guard(self.config.automation_dir / APP_FOLDER)

    def plan(self) -> list[dict]:
        out = []
        for c in self.companies.company:
            ap = self.ap_dir(c.code)
            rows = [("inbox", names.AP_INBOX), ("to_record", names.TO_RECORD),
                    ("awaiting", names.AWAITING_PAYMENT),
                    ("vendor_files", self.companies.folders.vendor_files)]
            out.append({"company": c.code, "label": c.tracker_label, "folder": c.folder,
                        "folders": [{"key": k, "name": n, "path": self.config.guard(ap / n)}
                                    for k, n in rows]})
        return out


class FlatLayout:
    """A demo folder: four folders directly under the root, no companies, no vendor folders."""

    kind = "flat"
    needs_vendor_folder = False

    def __init__(self, config: Config) -> None:
        self.config = config

    def _dir(self, name: str) -> Path:
        return self.config.guard(self.config.sandbox_root / name)

    def inbox_dirs(self) -> list[InboxDir]:
        return [InboxDir(FLAT_INBOX_KEY, None, self._dir(FLAT_INBOX))]

    def pending_dir(self, company: str | None) -> Path:
        return self._dir(FLAT_PENDING)

    def recorded_dir(self, company: str | None) -> Path:
        path = self._dir(FLAT_RECORDED)
        if not path.is_dir():
            raise MissingFolder(f"The {FLAT_RECORDED} folder is not there, and AP does not make "
                                "folders here. Use Create Missing Folders in Settings.")
        return path

    def paid_dir(self, company: str | None, vendor_folder: str | None, paid_on: date) -> Path:
        return self._dir(FLAT_PAID)

    def not_invoices_dir(self, inbox: Path) -> Path:
        from ap.app.inbox_service import NOT_INVOICES

        return self.config.guard(inbox / NOT_INVOICES)

    def app_dir(self) -> Path:
        return self.config.guard(self.config.automation_dir / APP_FOLDER)

    def plan(self) -> list[dict]:
        keys = ("inbox", "pending", "recorded", "paid")
        return [{"company": "", "label": "Demo Folder", "folder": self.config.sandbox_root.name,
                 "folders": [{"key": k, "name": n, "path": self._dir(n)}
                             for k, n in zip(keys, FLAT_FOLDERS, strict=True)]}]


def _code(company: str | None) -> str:
    if not company:
        raise MissingFolder("This invoice has no company, so AP cannot tell where its PDF goes.")
    return company


def layout_of(config: Config, companies: CompanyRules | None = None) -> FolderLayout:
    """The layout ``config`` names."""
    if config.paths.layout == "flat":
        return FlatLayout(config)
    return CompanyLayout(config, companies)
