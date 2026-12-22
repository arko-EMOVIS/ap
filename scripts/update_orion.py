"""Copy Orion's built files into ui/vendor/orion/ from an unpacked Orion skill (``orion.skill``).

Usage:
    python scripts/update_orion.py --skill <folder with SKILL.md and assets/>

It copies the minified full bundle, the icons, the colour engine (for the contrast settings) and
the font, regenerates brand.css with that version's own brand script, and writes VERSION. The
copied files are never edited afterwards (CLAUDE.md hard rule 8).
"""

from __future__ import annotations

import argparse
import re
import shutil
import subprocess
import sys
from datetime import date
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
DEST = REPO / "ui" / "vendor" / "orion"
SEED = "#ce0057"
VARIANT = "fidelity"
FILES = [
    "orion.min.css",
    "orion.min.js",
    "icons-solar.js",
    "m3color.js",  # fetched only for the contrast settings
    "inter-variable.woff2",
]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--skill", required=True, type=Path, help="the unpacked Orion skill")
    skill = ap.parse_args(argv).skill.resolve()

    banner = (skill / "assets" / "orion.js").read_text("utf-8")
    found = re.search(r"\bOrion (\d+\.\d+\.\d+)", banner)
    if found is None:
        print("No Orion version found in assets/orion.js", file=sys.stderr)
        return 1
    version = found.group(1)

    DEST.mkdir(parents=True, exist_ok=True)
    for name in FILES:
        shutil.copyfile(skill / "assets" / name, DEST / name)
        print(f"copied  {name}")

    brand = DEST / "brand.css"
    subprocess.run(
        ["node", str(skill / "scripts" / "brand.mjs"),
         "--seed", SEED, "--variant", VARIANT, "--out", str(brand)],
        check=True,
    )
    if f"--md-sys-color-primary-container:{SEED}" not in brand.read_text(encoding="utf-8"):
        print(f"brand.css does not give primary-container {SEED}", file=sys.stderr)
        return 1

    (DEST / "VERSION").write_text(
        f"Orion {version}\n"
        f"copied {date.today().isoformat()} by scripts/update_orion.py from the skill's assets\n"
        f"brand.css: brand.mjs --seed '{SEED}' --variant {VARIANT}\n",
        encoding="utf-8",
    )
    print(f"Orion {version} is in {DEST.relative_to(REPO)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
