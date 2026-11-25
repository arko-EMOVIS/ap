"""What Record in SAP and Payments need in the demo world, on top of the invoices already there.

* The vendor folders the Recorded invoices will be filed in when they are paid exist, except for
  two vendors that have none (their invoices show *Folder Needed* and wait), and one vendor whose
  folder is spelled a little differently (a "close name" for a person to confirm).
* The Vendor Items export that shows the SAP numbers of about half of the Recorded invoices (so
  some read *Matched* and the rest *Pending Match*) is written by ``seed_30_sapdata``, in SAP
  Data's naming, so the three screens read one export.

Only the demo sandbox is written. Vendors, numbers and people are invented.
"""

from __future__ import annotations

from ap.app.demo import DemoContext
from ap.naming import safe_name
from ap.record import Status
from ap.rules import load_naming

NO_FOLDER = {"Specimen Software GmbH", "Pretend Power & Light"}
CLOSE_NAME = {"Demo Telecom": "Demo Telecom Inc"}


def _folder_name(vendor: str) -> str:
    return safe_name(vendor, load_naming()).rstrip(". ")


def seed(ctx: DemoContext) -> None:
    recorded = ctx.store.list_invoices(statuses=[Status.RECORDED])
    for inv in recorded:
        if not inv.company or not inv.vendor_name or inv.vendor_name in NO_FOLDER:
            continue
        base = ctx.vendor_files_dir(inv.company)
        exact = base / _folder_name(inv.vendor_name)
        if inv.vendor_name in CLOSE_NAME and not exact.exists():
            (base / CLOSE_NAME[inv.vendor_name]).mkdir(parents=True, exist_ok=True)
        else:
            exact.mkdir(parents=True, exist_ok=True)

