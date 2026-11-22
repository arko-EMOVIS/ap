"""Copy a pinned PDF.js build (npm package pdfjs-dist) into ui/vendor/pdfjs/.

Usage:
    python scripts/update_pdfjs.py --version 5.7.284 [--work <scratch dir outside the repo>]

It runs `npm pack pdfjs-dist@<version>` in a scratch folder (never inside the repo), unpacks it,
and copies the standard (modern) build: pdf.min.mjs, pdf.worker.min.mjs, LICENSE, the standard
fonts (for PDFs whose fonts are not embedded) and the wasm image decoders (JPEG 2000 and JBIG2,
common in scanned invoices). Then it writes VERSION. The copied files are never edited.
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import tarfile
import tempfile
from datetime import date
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
DEST = REPO / "ui" / "vendor" / "pdfjs"
FILES = ["build/pdf.min.mjs", "build/pdf.worker.min.mjs", "LICENSE"]
DIRS = ["standard_fonts", "wasm"]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--version", required=True, help="pdfjs-dist version, e.g. 5.7.284")
    ap.add_argument("--work", type=Path, help="scratch folder (default: a new temp folder)")
    args = ap.parse_args(argv)

    work = (args.work or Path(tempfile.mkdtemp(prefix="pdfjs-"))).resolve()
    if work == REPO or REPO in work.parents:
        print("Refusing: the scratch folder must be outside the repo.", file=sys.stderr)
        return 1
    work.mkdir(parents=True, exist_ok=True)
    npm = shutil.which("npm") or "npm"
    out = subprocess.run(
        [npm, "pack", f"pdfjs-dist@{args.version}"],
        cwd=work, check=True, capture_output=True, text=True,
    )
    tgz = work / out.stdout.strip().splitlines()[-1]
    unpacked = work / "unpacked"
    with tarfile.open(tgz) as t:
        t.extractall(unpacked, filter="data")
    pkg = unpacked / "package"

    DEST.mkdir(parents=True, exist_ok=True)
    for f in FILES:
        shutil.copyfile(pkg / f, DEST / Path(f).name)
    for d in DIRS:
        shutil.copytree(pkg / d, DEST / d, dirs_exist_ok=True)
    (DEST / "VERSION").write_text(
        f"pdfjs-dist {args.version} (standard build)\n"
        f"copied {date.today().isoformat()} by scripts/update_pdfjs.py\n"
        "files: pdf.min.mjs, pdf.worker.min.mjs, LICENSE (Apache-2.0), standard_fonts/, wasm/\n",
        encoding="utf-8",
    )
    print(f"PDF.js {args.version} is in {DEST.relative_to(REPO)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
