"""M0 smoke test: can Cowork run Python with our libraries against the synced folders?

Lives in <Automation>\\Smoke test. Reads one PDF from 1391's Not Recorded folder
(page count only, no content) and writes one new result file next to itself.
"""

import platform
import sys
from datetime import datetime
from pathlib import Path

import extract_msg  # noqa: F401  (import is the test)
import pymupdf

here = Path(__file__).resolve().parent
pdf = sorted((here.parents[1] / "Vendors' Invoices Not Recorded In SAP").glob("*.pdf"))[0]
with pymupdf.open(pdf) as doc:
    pages, has_text = doc.page_count, bool(doc[0].get_text().strip())
out = here / f"Cowork smoke result {datetime.now():%Y-%m-%d %H%M%S}.txt"
with out.open("x", encoding="utf-8") as fh:  # "x": never overwrite
    fh.write(
        f"OK\npython {sys.version.split()[0]} on {platform.system()}\n"
        f"pymupdf {pymupdf.__version__}, extract-msg {extract_msg.__version__}\n"
        f"read a PDF with {pages} page(s), text layer: {has_text}\n"
        f"path length of the PDF: {len(str(pdf))}\n"
    )
print("OK, wrote", out.name)
