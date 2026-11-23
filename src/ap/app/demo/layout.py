"""The made-up sandbox's folder names, in ONE place.

Names that ``rules/companies.toml`` holds (each company's folder, ``Accounts Payable``, the
vendor folders) are read from there. The names below are not in the rules yet (Decisions 40:
``AP Inbox``, ``1 To Record`` and ``2 Awaiting Payment`` apply from P3); when the rules gain
them, read them from the rules here and nowhere else.
"""

from __future__ import annotations

from pathlib import PurePosixPath

from ap.io.pdf_index import NEW_FOLDER_NAMES

# Where PDFs are dropped, one per company (Decisions 40, 42). Not in rules/ yet.
AP_INBOX = "AP Inbox"
# Pending and Ready to Record invoices (was "Not Recorded In SAP"). Shared with pdf_index.
TO_RECORD = NEW_FOLDER_NAMES[0]
# Recorded invoices waiting for payment (was "Recorded in SAP Awaiting Payment").
AWAITING_PAYMENT = NEW_FOLDER_NAMES[1]

# The one company that holds the Automation folder (SAP exports, backups), as in the real
# sandbox (config/local.example.toml).
AUTOMATION_COMPANY = "1391"
AUTOMATION = "Automation"
# The demo's own sandbox folder name inside the demo folder, and its database file (a sibling
# of the sandbox, never inside it: Config.check_database_path refuses that).
SANDBOX = "AP Folders"
DATABASE = "AP Demo.sqlite"
TRACKER = "2026 Accounts Payable Demo.xlsx"  # named in the config only; never made


def ap_folder(company_folder: str, ap: str) -> PurePosixPath:
    """``<company folder>/Accounts Payable``, relative to the sandbox root."""
    return PurePosixPath(company_folder) / ap
