"""Copy S4 Orion's built files into ui/vendor/orion/ from a checkout at a pinned commit.

Usage:
    python scripts/update_orion.py --orion <path to s4-orion checkout> --commit <sha>

It refuses to run unless the checkout's HEAD is that commit. It copies orion.css, orion.js,
icons.js, m3color.js (for Medium contrast), inter-variable.woff2 (to assets/, where orion.css
looks for it), shell-bridge.js and the LICENSES, regenerates brand.css with Orion's brand
script (seed #ce0057, fidelity), and writes VERSION. The copied files are never edited
afterwards (CLAUDE.md hard rule 9).
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from datetime import date
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
DEST = REPO / "ui" / "vendor" / "orion"
SEED = "#ce0057"
VARIANT = "fidelity"

# (source inside the checkout, destination inside ui/vendor/orion)
FILES = [
    ("components/orion.css", "orion.css"),
    ("components/orion.js", "orion.js"),
    ("components/assets/icons.js", "icons.js"),
    # Colour engine, loaded by orion.js only for Medium contrast (not in brand.css)
    ("components/assets/m3color.js", "m3color.js"),
    ("components/assets/inter-variable.woff2", "assets/inter-variable.woff2"),
    ("examples/shell-bridge.js", "shell-bridge.js"),
]


def head_of(checkout: Path) -> str:
    out = subprocess.run(
        ["git", "-C", str(checkout), "rev-parse", "HEAD"],
        check=True, capture_output=True, text=True,
    )
    return out.stdout.strip()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--orion", required=True, type=Path, help="path to an s4-orion checkout")
    ap.add_argument("--commit", required=True, help="the pinned commit (full or short sha)")
    args = ap.parse_args(argv)

    checkout = args.orion.resolve()
    head = head_of(checkout)
    if not head.startswith(args.commit.lower()):
        print(f"Refusing: the checkout is at {head[:12]}, not {args.commit}.", file=sys.stderr)
        return 1

    DEST.mkdir(parents=True, exist_ok=True)
    for src, dst in FILES:
        target = DEST / dst
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(checkout / src, target)
        print(f"copied  {src} -> {target.relative_to(REPO)}")
    licences = DEST / "LICENSES"
    licences.mkdir(exist_ok=True)
    for f in sorted((checkout / "LICENSES").iterdir()):
        if f.is_file():
            shutil.copyfile(f, licences / f.name)
            print(f"copied  LICENSES/{f.name}")

    brand = DEST / "brand.css"
    # The skill folder was skill/s4-orion up to 1.1.0 and skill/orion afterwards.
    skill = next(
        (checkout / "skill" / n for n in ("orion", "s4-orion")
         if (checkout / "skill" / n / "scripts" / "brand.mjs").is_file()),
        None,
    )
    if skill is None:
        print("brand.mjs not found under skill/orion or skill/s4-orion", file=sys.stderr)
        return 1
    subprocess.run(
        ["node", str(skill / "scripts" / "brand.mjs"),
         "--seed", SEED, "--variant", VARIANT, "--out", str(brand)],
        check=True,
    )
    text = brand.read_text(encoding="utf-8")
    if f"--md-sys-color-primary-container:{SEED}" not in text:
        print(f"brand.css does not give primary-container {SEED}", file=sys.stderr)
        return 1

    package = json.loads((checkout / "package.json").read_text(encoding="utf-8"))
    (DEST / "VERSION").write_text(
        f"S4 Orion {package.get('version', '?')}\n"
        f"commit {head}\n"
        f"copied {date.today().isoformat()} by scripts/update_orion.py\n"
        f"brand.css: brand.mjs --seed '{SEED}' --variant {VARIANT}\n",
        encoding="utf-8",
    )
    print(f"Orion {package.get('version')} at {head[:7]} is in {DEST.relative_to(REPO)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
