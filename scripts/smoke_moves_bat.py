"""M0 smoke test: does a double-clicked batch file move files with awkward names?

    python scripts/smoke_moves_bat.py            build the test in the sandbox
    python scripts/smoke_moves_bat.py --verify   check the result after Arko ran it

Builds ``<Automation>\\Smoke test`` with dummy files (not real invoices) whose
names contain & % ( ) ' , ^ ! and accents, plus ``Moves - smoke test.bat``.
Targets are deeper than 260 characters, like the real vendor folders.
The batch file only moves: it never overwrites and never deletes.

This is a throwaway for the smoke test; the real generator is apagent.moves (M4).
"""

from __future__ import annotations

import base64
import sys
from pathlib import Path

from apagent.config import load_config

BAT_NAME = "Moves - smoke test.bat"
LOG_NAME = "_Moves log.txt"
DUMMY = b"AP Agent smoke test dummy. Not a real invoice.\r\n"
DEEP = (
    Path("Target")
    / "Vendors' Files (Invoices & Payments)"
    / "Smith & Sons (Test), Inc"
    / "2026"
    / "11 2026"
    / "Padding folder so that this path is well over 260 characters long"
)

# (source, target, create source?, create target beforehand?, expected result)
CASES: list[tuple[Path, Path, bool, bool, str]] = [
    (Path("Source") / n, DEEP / n, True, False, "MOVED")
    for n in (
        "Smith & Sons Inv. 100% (A) 1-2-2026 $1,234.56.pdf",
        "O'Brien's Caf\u00e9 Inv. 7 3-4-2026 CAD$(50.00).pdf",
        "Test Vendor Inv. A&B^!%TEMP% 5-6-2026 \u20ac9.99.PDF",
    )
] + [
    (
        Path("Source") / "Short Path Inv. 1 1-1-2026 $1.00.pdf",
        Path("Target") / "Short Path Inv. 1 1-1-2026 $1.00.pdf",
        True,
        False,
        "MOVED",
    ),
    (
        Path("Source") / "Already There Inv. 2 1-1-2026 $2.00.pdf",
        Path("Target") / "Already There Inv. 2 1-1-2026 $2.00.pdf",
        True,
        True,
        "SKIPPED",
    ),
    (
        Path("Source") / "Not Here Inv. 3 1-1-2026 $3.00.pdf",
        Path("Target") / "Not Here Inv. 3 1-1-2026 $3.00.pdf",
        False,
        False,
        "SKIPPED",
    ),
]

LAUNCHER = r"""<# :
@echo off
setlocal
title AP Agent moves
set "AP_SELF=%~f0"
powershell.exe -NoProfile -ExecutionPolicy Bypass -Command "try { $t=[IO.File]::ReadAllText($env:AP_SELF,[Text.Encoding]::UTF8); & ([ScriptBlock]::Create($t)) } catch { Write-Host ('Unexpected error: ' + $_) -ForegroundColor Red }"
echo.
pause
exit /b
#>
"""

ENGINE = r"""
# Moves only. Never overwrites, never deletes. Paths are relative to this file's folder.
$ErrorActionPreference = 'Stop'
function D([string]$b) { [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($b)) }
function Ext([string]$p) { '\\?\' + $p }
function IsFile([string]$p) { [IO.File]::Exists((Ext $p)) }
$Here = [IO.Path]::GetDirectoryName([IO.Path]::GetFullPath($env:AP_SELF))
$out = New-Object System.Collections.Generic.List[string]
$out.Add('=== Run ' + (Get-Date -Format 'yyyy-MM-dd HH:mm:ss') + ' ===')
$moved = 0; $skipped = 0; $failed = 0
foreach ($m in $Moves) {
    $rs = D $m[0]; $rd = D $m[1]
    $src = [IO.Path]::Combine($Here, $rs); $dst = [IO.Path]::Combine($Here, $rd)
    $status = ''; $why = ''
    try {
        if (-not (IsFile $src)) {
            $status = 'SKIPPED'
            if (IsFile $dst) { $why = 'already moved' } else { $why = 'file not found where expected' }
        } elseif ((IsFile $dst) -or [IO.Directory]::Exists((Ext $dst))) {
            $status = 'SKIPPED'; $why = 'a file with this name is already in the target folder'
        } else {
            $dir = [IO.Path]::GetDirectoryName($dst)
            try {
                [IO.Directory]::CreateDirectory((Ext $dir)) | Out-Null
                [IO.File]::Move((Ext $src), (Ext $dst))
            } catch {
                $first = $_.Exception.Message
                if ([IO.Path]::GetFileName($src) -ne [IO.Path]::GetFileName($dst)) { throw }
                $null = & robocopy.exe ([IO.Path]::GetDirectoryName($src)) $dir ([IO.Path]::GetFileName($src)) /MOV /R:3 /W:2 /NP /NJH /NJS /NDL /NFL
                if ($LASTEXITCODE -ge 8) { throw ($first + ' (robocopy ' + $LASTEXITCODE + ')') }
                $why = 'moved with robocopy'
            }
            if ((IsFile $dst) -and -not (IsFile $src)) { $status = 'MOVED' }
            else { $status = 'FAILED'; $why = 'file is not where it should be after the move' }
        }
    } catch { $status = 'FAILED'; $why = ('' + $_.Exception.Message) }
    switch ($status) { 'MOVED' { $moved++ } 'SKIPPED' { $skipped++ } default { $failed++ } }
    $line = $status + "`t" + $rs + "`t->`t" + $rd
    if ($why) { $line += "`t(" + $why + ')' }
    $out.Add($line)
    $color = 'Green'; if ($status -eq 'SKIPPED') { $color = 'Yellow' } elseif ($status -eq 'FAILED') { $color = 'Red' }
    Write-Host ($status + '  ' + [IO.Path]::GetFileName($rs) + $(if ($why) { '  (' + $why + ')' })) -ForegroundColor $color
}
$out.Add('Summary: moved ' + $moved + ', skipped ' + $skipped + ', failed ' + $failed)
[IO.File]::AppendAllLines([IO.Path]::Combine($Here, $LogName), $out, (New-Object Text.UTF8Encoding($false)))
Write-Host ''
Write-Host ('Moved ' + $moved + ', skipped ' + $skipped + ', failed ' + $failed + '.  Log: ' + $LogName)
"""


def b64(p: Path) -> str:
    return base64.b64encode(str(p).encode("utf-8")).decode("ascii")


def bat_text() -> str:
    rows = ",\n".join(f"    @('{b64(s)}', '{b64(d)}')" for s, d, *_ in CASES)
    plan = f"$LogName = '{LOG_NAME}'\n$Moves = @(\n{rows}\n)\n"
    text = LAUNCHER + plan + ENGINE.lstrip("\n")
    assert text.isascii()
    return text.replace("\r\n", "\n").replace("\n", "\r\n")


def build(base: Path) -> None:
    if base.exists():
        sys.exit(f"Already there, nothing written: {base}")
    for src, dst, make_src, make_dst, _ in CASES:
        for rel, make in ((src, make_src), (dst, make_dst)):
            if make:
                (base / rel).parent.mkdir(parents=True, exist_ok=True)
                with (base / rel).open("xb") as fh:  # "x": never overwrite
                    fh.write(DUMMY)
    with (base / BAT_NAME).open("xb") as fh:
        fh.write(bat_text().encode("ascii"))
    longest = max(len(str(base / d)) for _, d, *_ in CASES)
    print(f"Built: {base}\nLongest target path: {longest} characters")


def verify(base: Path) -> int:
    log = base / LOG_NAME
    if not log.exists():
        print("No log yet: the batch file has not been run.")
        return 1
    lines = log.read_text(encoding="utf-8").splitlines()
    first_run = lines[1 : 1 + len(CASES)]
    bad = 0
    for (src, dst, make_src, make_dst, want), line in zip(CASES, first_run, strict=True):
        status, logged_src = line.split("\t")[:2]
        if want == "MOVED":
            on_disk = (base / dst).is_file() and not (base / src).exists()
        else:  # nothing may have changed
            on_disk = (base / src).exists() == make_src and (base / dst).exists() == make_dst
        ok = status == want and logged_src == str(src) and on_disk
        bad += not ok
        print(f"{'PASS' if ok else 'FAIL'}  expected {want}, log says {status}: {src.name}")
    print(lines[-1])
    return 1 if bad else 0


def main() -> int:
    args = [a for a in sys.argv[1:] if a != "--verify"]
    if args:  # a scratch folder, for trying the batch file outside the sandbox
        base = Path(args[0]) / "Smoke test"
    else:
        cfg = load_config()
        base = cfg.guard(cfg.automation_dir / "Smoke test")
    if "--verify" in sys.argv:
        return verify(base)
    build(base)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
