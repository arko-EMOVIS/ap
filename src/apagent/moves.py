# ruff: noqa: E501  (the PowerShell lines of the batch file are long on purpose)
"""Moves: which PDFs move where, and the batch file a person runs (plan §4.1 #10-11,
§6.3).

Four steps, kept apart so the logic can be tested without any disk:

``plan_moves`` is pure. For every tracker row that is Recorded or Paid it finds
the PDF by its file name, checks the stamp on it, and either plans one move or
raises an item for a person. Nothing is planned when anything is unclear.

``render_batch`` turns one company's moves into the text of a batch file. The
batch file is the only thing that ever moves a PDF: the program itself moves,
renames, deletes and overwrites nothing (CLAUDE.md hard rule 2). The batch file
moves only, never overwrites, never deletes, never creates a vendor folder.

``write_batches`` writes each batch file as a NEW file through the ledger. It
never overwrites one (hard rule 2), so every run gets its own dated file.

``read_log`` and ``log_items`` read what the batch file wrote in its log, so a
skipped or failed move comes back to a person. Log text is data: nothing in it
is ever executed or used as a place to act on.

Hard rules: CLAUDE.md 1, 2 and 8.
"""

from __future__ import annotations

import base64
import hashlib
import re
from collections.abc import Callable, Mapping, Sequence
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict

from apagent.filing import ExistingFile
from apagent.io.files import FileBusyError, FileStore
from apagent.io.tracker import TrackerRow
from apagent.ledger import (
    ABSENT,
    PRESENT,
    UNCLEAR,
    ActionBlockedError,
    ActionNotVerifiedError,
    Ledger,
    LedgerConflictError,
    LedgerCorruptError,
    LedgerUnavailableError,
    State,
)
from apagent.moves_rules import MoveRules
from apagent.naming import UnsafeNameError, safe_name
from apagent.review_items import ForYouItem
from apagent.rules import Company, CompanyRules, NamingRules
from apagent.stamp import StampInfo
from apagent.vendor_folders import FolderDirectory

Reason = Literal["recorded", "paid"]
KIND = "moves_batch"
MAX_SHOWN = 3

_PLACE: dict[str, str] = {
    "not_recorded": "Not Recorded",
    "awaiting_payment": "Awaiting Payment",
    "vendor_files": "Vendors' Files",
}


# --- the models ----------------------------------------------------------------------


class Move(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    company: str  # four-digit code
    base: str  # the company's AP folder, relative to the AP store's root
    source: str  # relative to the AP store's root, "/" separators
    target: str  # the same
    name: str  # the file name (the same at both ends)
    reason: Reason
    tracker_row: int
    # The folder that has to be there already: the batch file never makes it. For a
    # paid invoice it is the vendor's folder; for a recorded one, the target folder.
    must_exist: str
    # The folders the batch file may make below ``must_exist``: the year and the month.
    create_folders: tuple[str, ...] = ()
    # The source file's size and LastWriteTimeUtc (in .NET ticks) as seen when the plan was
    # made. The batch file skips the move if either differs now, and refuses a move that has
    # none. Empty in pure tests; ``with_signatures`` fills them from a read-only look.
    source_size: int | None = None
    source_ticks: int | None = None


class MovePlan(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    moves: tuple[Move, ...]
    items: tuple[ForYouItem, ...]
    waiting_for_stamp: int = 0  # a move is due but the PDF is not stamped yet
    already_done: int = 0  # the PDF is already where it belongs
    left_alone: int = 0  # paid by someone else (N/A), or the paid details are incomplete
    without_sap_doc: int = 0  # Recorded or Paid rows with no SAP Doc # (the old rows)

    def moves_for(self, company: str) -> tuple[Move, ...]:
        return tuple(m for m in self.moves if m.company == company)

    def count(self, reason: Reason) -> int:
        return sum(1 for m in self.moves if m.reason == reason)


class BatchResult(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    company: str
    path: str  # relative to the AP store's root
    outcome: Literal[
        "would_write", "written", "already_written", "recovered", "name_taken", "busy", "blocked"
    ]
    moves: int
    detail: str


class BatchReport(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    results: tuple[BatchResult, ...]
    stopped: str = ""  # set when the ledger could not be used and the run stopped early


# --- the plan ------------------------------------------------------------------------


def _norm(text: str | None) -> str:
    return " ".join((text or "").split())


def _shown(paths: Sequence[str]) -> str:
    listed = "; ".join(paths[:MAX_SHOWN])
    more = len(paths) - MAX_SHOWN
    return listed + (f"; and {more} more" if more > 0 else "")


def _places(files: Sequence[ExistingFile]) -> str:
    return _shown([f"{_PLACE[f.folder]}: {f.path}" for f in files])


def _plain_folder(name: str) -> bool:
    return (
        bool(name.strip())
        and name == name.strip()
        and not any(ch in name for ch in '/\\:*?"<>|')
        and not any(ord(ch) < 32 for ch in name)
        and name not in (".", "..")
    )


def plan_moves(
    rows: Sequence[TrackerRow],
    files: Sequence[ExistingFile],
    directory: FolderDirectory,
    stamps: Mapping[str, StampInfo],
    companies: CompanyRules,
    naming: NamingRules,
    rules: MoveRules,
) -> MovePlan:
    """Decide the moves. Pure: no disk, no clock. Unsure means no move and an item."""
    recorded = rules.recorded_status.casefold()
    paid = rules.paid_status.casefold()
    ignored = {_norm(x).casefold() for x in rules.paid_by_ignored}

    by_stem: dict[str, list[ExistingFile]] = {}
    for f in files:
        if f.name.lower().endswith(".pdf"):
            by_stem.setdefault(f.name[:-4].casefold(), []).append(f)
    taken_paths = {f.path.casefold() for f in files}

    # Rows by (company, safe name): two rows with one name make the owner of the file unclear.
    groups: dict[tuple[str, str], list[TrackerRow]] = {}
    keyed: dict[int, tuple[str, str] | None] = {}
    bad_name: dict[int, str] = {}
    for row in rows:
        keyed[row.row] = None
        if row.company is None or not (row.file_name or "").strip():
            continue
        try:
            key = (row.company, safe_name(row.file_name or "", naming).casefold())
        except UnsafeNameError as exc:
            bad_name[row.row] = str(exc)
            continue
        keyed[row.row] = key
        groups.setdefault(key, []).append(row)

    moves: list[Move] = []
    items: list[ForYouItem] = []
    planned_targets: dict[str, int] = {}
    counts = {"waiting": 0, "done": 0, "alone": 0, "no_doc": 0}
    reported_groups: set[tuple[str, str]] = set()

    def item(
        kind: str,
        row: TrackerRow,
        text: str,
        path: str | None = None,
        subject: str | None = None,
    ) -> None:
        items.append(
            ForYouItem(
                source="moves",
                kind=kind,
                company=row.company,
                subject=subject or row.file_name or f"tracker row {row.row}",
                text=text,
                tracker_row=row.row,
                path=path,
            )
        )

    for row in rows:
        status = _norm(row.status).casefold()
        if status not in (recorded, paid):
            continue
        sap_doc = _norm(row.sap_doc)
        if not sap_doc:
            counts["no_doc"] += 1
            continue
        reason: Reason = "recorded" if status == recorded else "paid"
        if row.company is None:
            item(
                "moves_row_incomplete",
                row,
                f"Tracker row {row.row} has an SAP Doc # but its company is not one of the "
                "four. No PDF is moved; please check the Company column.",
            )
            continue
        if row.row in bad_name:
            item(
                "moves_name_unsafe",
                row,
                f"The File Name of tracker row {row.row} holds a character that cannot be in a "
                "file name, so its PDF cannot be found. No PDF is moved.",
            )
            continue
        key = keyed[row.row]
        if key is None:
            item(
                "moves_row_incomplete",
                row,
                f"Tracker row {row.row} has an SAP Doc # but no File Name. No PDF is moved.",
            )
            continue
        company = companies.by_code(row.company)
        label = row.file_name or ""

        if len(groups[key]) > 1:
            if key not in reported_groups:
                reported_groups.add(key)
                numbers = ", ".join(str(r.row) for r in groups[key])
                item(
                    "moves_duplicate_row",
                    row,
                    f"Tracker rows {numbers} have the same File Name, so it is not clear which "
                    "invoice the PDF belongs to. The PDF is not moved for any of them.",
                )
            continue

        if reason == "paid":
            if _norm(row.paid_by).casefold() in ignored:
                counts["alone"] += 1
                continue
            if not (row.payment_date and _norm(row.paid_by) and _norm(row.sap_payment)):
                counts["alone"] += 1  # not fully paid in the tracker yet
                continue

        found = by_stem.get(key[1], [])
        own = [f for f in found if f.company == row.company]
        other = [f for f in found if f.company != row.company]
        if other:
            item(
                "moves_other_company",
                row,
                f"A PDF named {label} is in another company's folder ({_places(other)}), "
                f"but tracker row {row.row} is for company {row.company}. Nothing is moved; "
                "please check which company it is.",
                path=other[0].path,
            )
            continue
        if not own:
            item(
                "moves_file_missing",
                row,
                f"Tracker row {row.row} is {row.status} but no PDF named {label} is in the "
                "company's invoice folders. Nothing is moved.",
            )
            continue
        if len(own) > 1:
            item(
                "moves_file_in_several_places",
                row,
                f"The PDF {label} is in more than one place ({_places(own)}). Nothing is "
                "moved; please keep one copy.",
                path=own[0].path,
            )
            continue
        file = own[0]
        if reason == "recorded" and file.folder != "not_recorded":
            counts["done"] += 1  # already in Awaiting Payment (or beyond)
            continue
        if reason == "paid" and file.folder == "vendor_files":
            counts["done"] += 1
            continue

        # --- the stamp must show this row's numbers
        stamp = stamps.get(file.path)
        if stamp is None or not stamp.readable:
            item(
                "moves_stamp_unreadable",
                row,
                f"The PDF {label} could not be opened to read its stamp. It is not moved.",
                path=file.path,
            )
            continue
        if stamp.sap_doc is None or (reason == "paid" and stamp.sap_payment is None):
            counts["waiting"] += 1  # stamping comes first (plan §6.3)
            continue
        if _norm(stamp.sap_doc) != sap_doc:
            item(
                "moves_stamp_mismatch",
                row,
                f"The stamp on {label} shows SAP {_norm(stamp.sap_doc)} but the tracker says "
                f"{sap_doc} (row {row.row}). It is not moved.",
                path=file.path,
            )
            continue
        if reason == "paid" and _norm(stamp.sap_payment) != _norm(row.sap_payment):
            item(
                "moves_stamp_mismatch",
                row,
                f"The stamp on {label} shows payment {_norm(stamp.sap_payment)} but the tracker "
                f"says {_norm(row.sap_payment)} (row {row.row}). It is not moved.",
                path=file.path,
            )
            continue

        # --- where it goes
        base = f"{company.folder}/{companies.folders.ap}"
        if reason == "recorded":
            folder = f"{base}/{companies.folders.awaiting_payment}"
            must = folder
            create: tuple[str, ...] = ()
        else:
            if row.invoice_date is None:
                item(
                    "moves_no_invoice_date",
                    row,
                    f"{label} is paid but the tracker has no Invoice Date, so the month folder "
                    "is not known. It is not moved.",
                    path=file.path,
                )
                continue
            match = directory.lookup(row.company, row.vendor_id, row.vendor_name)
            if match is None or match.how == "none" or match.folder is None:
                item(
                    "moves_vendor_folder_unknown",
                    row,
                    f"{label} is paid but the vendor folder for {row.vendor_name or 'this vendor'}"
                    " is not known. It is not moved; please say which folder it goes to.",
                    path=file.path,
                )
                continue
            if not match.usable:
                item(
                    "moves_vendor_folder_confirm",
                    row,
                    f"{label} is paid. The folder '{match.folder}' may be this vendor's, but it "
                    "has not been confirmed. It is not moved until you confirm it.",
                    path=file.path,
                )
                continue
            if not _plain_folder(match.folder):
                item(
                    "moves_vendor_folder_unknown",
                    row,
                    f"The vendor folder name for {label} is not a plain folder name. It is not "
                    "moved.",
                    path=file.path,
                )
                continue
            year = f"{row.invoice_date.year:04d}"
            month = f"{row.invoice_date.month:02d}"
            if company.paid_month_folder == "MM YYYY":
                month = f"{month} {year}"
            must = f"{base}/{companies.folders.vendor_files}/{match.folder}"
            create = (f"{must}/{year}", f"{must}/{year}/{month}")
            folder = create[-1]

        target = f"{folder}/{file.name}"
        if target.casefold() in taken_paths:
            item(
                "moves_target_taken",
                row,
                f"A file named {file.name} is already in the target folder, so {label} is not "
                f"moved ({target}). Nothing is overwritten; please look at both.",
                path=file.path,
            )
            continue
        clash = planned_targets.get(target.casefold())
        if clash is not None:
            item(
                "moves_target_taken",
                row,
                f"Tracker row {clash} is already moving a file to the same name in the same "
                f"folder ({target}); {label} is not moved.",
                path=file.path,
            )
            continue
        planned_targets[target.casefold()] = row.row
        moves.append(
            Move(
                company=row.company,
                base=base,
                source=file.path,
                target=target,
                name=file.name,
                reason=reason,
                tracker_row=row.row,
                must_exist=must,
                create_folders=create,
            )
        )

    order = {c.code: i for i, c in enumerate(companies.company)}
    moves.sort(key=lambda m: (order.get(m.company, 99), m.source.casefold()))
    return MovePlan(
        moves=tuple(moves),
        items=tuple(items),
        waiting_for_stamp=counts["waiting"],
        already_done=counts["done"],
        left_alone=counts["alone"],
        without_sap_doc=counts["no_doc"],
    )


# --- the batch file ------------------------------------------------------------------

# A run id is the UTC time the batch file was made, as it is also written in its name.
_RUN_ID = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2} [0-9]{4}Z")


def run_id_for(now: datetime) -> str:
    """The run id for ``now``, a UTC time: ``2026-11-16 1430Z``."""
    return now.strftime("%Y-%m-%d %H%MZ")

# The launcher is a batch file and a PowerShell script in one: cmd runs the lines up to
# "#>", then leaves; PowerShell reads the whole file as a script. Names are base64, so no
# character of a name ever reaches cmd or a PowerShell string.
_LAUNCHER = r"""<# :
@echo off
setlocal
title AP Agent moves
set "AP_SELF=%~f0"
powershell.exe -NoProfile -ExecutionPolicy Bypass -Command "try { $t=[IO.File]::ReadAllText($env:AP_SELF,[Text.Encoding]::UTF8); & ([ScriptBlock]::Create($t)) } catch { Write-Host ('Unexpected error: ' + $_) -ForegroundColor Red }"
echo.
if not defined @@NOPAUSE@@ pause
exit /b
#>
"""

# Moves only. Never overwrites, never deletes. Paths are relative to this file's folder.
# Helper names start with "Ap" so none can be the name of a built-in alias.
# Any error from a move is FAILED with the error's message; source and target stay as they are.
_ENGINE = r"""
$ErrorActionPreference = 'Stop'
function ApDecode([string]$b) { [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($b)) }
function ApExt([string]$p) { if ($p.StartsWith('\\')) { '\\?\UNC\' + $p.Substring(2) } else { '\\?\' + $p } }
function ApFile([string]$p) { [IO.File]::Exists((ApExt $p)) }
function ApDir([string]$p) { [IO.Directory]::Exists((ApExt $p)) }
function ApChanged([string]$p, [string]$size, [string]$ticks) { $fi = New-Object IO.FileInfo((ApExt $p)); ($fi.Length -ne [long]$size) -or ($fi.LastWriteTimeUtc.Ticks -ne [long]$ticks) }
$Here = [IO.Path]::GetDirectoryName([IO.Path]::GetFullPath($env:AP_SELF))
function ApPath([string]$rel) { [IO.Path]::Combine($Here, $rel.Replace('/', '\')) }
$LogFile = [IO.Path]::Combine($Here, $LogName)
$Utf8 = New-Object Text.UTF8Encoding($false)
function ApLog([string]$line) { [IO.File]::AppendAllText($LogFile, $line + "`r`n", $Utf8) }
# Is this the right file in the right place? An old or copied batch file must not run.
$refuse = ''
$expect = (ApDecode $ExpectBase).Replace('/', '\')
$own = [IO.Path]::GetFileName($env:AP_SELF)
$pat = '^' + [regex]::Escape($BatPrefix) + '(\d{4}-\d\d-\d\d \d{4}Z)\.bat$'
$mine = [regex]::Match($own, $pat, 'IgnoreCase')
$runAge = $null
try { $runAge = ([datetime]::UtcNow - [datetime]::ParseExact($RunId.TrimEnd('Z'), 'yyyy-MM-dd HHmm', [Globalization.CultureInfo]::InvariantCulture)).TotalDays } catch { }
if (-not $Here.EndsWith('\' + $expect, [StringComparison]::OrdinalIgnoreCase)) {
    $refuse = 'this batch file is not in the folder ' + $expect + ', which it was made for'
} elseif (-not $mine.Success) {
    $refuse = 'the name of this batch file was changed; run the newest Moves file of this company under its own name'
} elseif ($mine.Groups[1].Value -ne $RunId) {
    $refuse = 'the date and time in the name of this batch file are not the ones it was made with (' + $RunId + '); it was renamed or copied; run the newest Moves file of this company'
} elseif (($null -eq $runAge) -or ($runAge -gt $MaxAgeDays) -or ($runAge -lt -1)) {
    $refuse = 'this batch file was made on ' + $RunId + ' (UTC) and is too old (more than ' + $MaxAgeDays + ' days) or its date cannot be trusted; run apagent moves --write again and use the new file'
} else {
    foreach ($f in [IO.Directory]::GetFiles($Here)) {
        $n = [IO.Path]::GetFileName($f)
        $o = [regex]::Match($n, $pat, 'IgnoreCase')
        if ($o.Success -and ([string]::CompareOrdinal($o.Groups[1].Value, $mine.Groups[1].Value) -gt 0)) {
            $refuse = 'a newer batch file is next to this one (' + $n + '); run the newest one instead'
            break
        }
    }
}
$moved = 0; $skipped = 0; $failed = 0
if ($refuse) {
    Write-Host ('NOT RUN: ' + $refuse) -ForegroundColor Red
    try { ApLog ('# ' + $RunId + ' refused, nothing moved: ' + $refuse) } catch { Write-Host 'Could not write to the log.' -ForegroundColor Red }
} else {
foreach ($m in $Moves) {
    $rs = ApDecode $m[0]; $rd = ApDecode $m[1]; $reason = $m[2]; $must = ApDecode $m[3]
    $src = ApPath $rs; $dst = ApPath $rd
    $status = ''; $why = ''
    try {
        if (-not (ApFile $src)) {
            $status = 'SKIPPED'
            if (ApFile $dst) { $why = 'already moved' } else { $why = 'file not found where expected' }
        } elseif ((ApFile $dst) -or (ApDir $dst)) {
            $status = 'SKIPPED'; $why = 'a file with this name is already in the target folder'
        } elseif (($must -ne '') -and -not (ApDir (ApPath $must))) {
            $status = 'SKIPPED'; $why = 'the folder ' + $must + ' is not there; a folder like that is never created'
        } elseif (($m[4] -eq '') -or ($m[5] -eq '')) {
            $status = 'SKIPPED'; $why = 'the size and date of this file were not recorded when the plan was made, so it is not moved'
        } elseif (ApChanged $src $m[4] $m[5]) {
            $status = 'SKIPPED'; $why = 'file changed since the plan'
        } else {
            # Last check before any folder is made: nobody else may have the file open.
            [IO.File]::Open((ApExt $src), [IO.FileMode]::Open, [IO.FileAccess]::Read, [IO.FileShare]::None).Close()
            [IO.Directory]::CreateDirectory((ApExt ([IO.Path]::GetDirectoryName($dst)))) | Out-Null
            [IO.File]::Move((ApExt $src), (ApExt $dst))
            if ((ApFile $dst) -and -not (ApFile $src)) { $status = 'MOVED' }
            else { $status = 'FAILED'; $why = 'file is not where it should be after the move' }
        }
    } catch { $status = 'FAILED'; $why = ('' + $_.Exception.Message).Replace("`t", ' ').Replace("`r", ' ').Replace("`n", ' ') }
    switch ($status) { 'MOVED' { $moved++ } 'SKIPPED' { $skipped++ } default { $failed++ } }
    $when = Get-Date -Format 'yyyy-MM-dd HH:mm:ss'
    try { ApLog ($when + "`t" + $RunId + "`t" + $status + "`t" + $reason + "`t" + $rs + "`t" + $rd + "`t" + $why) } catch { Write-Host 'Could not write to the log.' -ForegroundColor Red }
    $color = 'Green'; if ($status -eq 'SKIPPED') { $color = 'Yellow' } elseif ($status -eq 'FAILED') { $color = 'Red' }
    Write-Host ($status + '  ' + [IO.Path]::GetFileName($rs) + $(if ($why) { '  (' + $why + ')' })) -ForegroundColor $color
}
try { ApLog ('# ' + $RunId + ' summary: moved ' + $moved + ', skipped ' + $skipped + ', failed ' + $failed) } catch { }
Write-Host ''
Write-Host ('Moved ' + $moved + ', skipped ' + $skipped + ', failed ' + $failed + '.  Log: ' + $LogName)
}
"""


TICKS_AT_1970 = 621_355_968_000_000_000  # .NET ticks (100 ns since 0001) at 1970-01-01 UTC


def ticks_from_ns(mtime_ns: int) -> int:
    """A file's modified time (ns since 1970, as ``os.stat`` gives it) as .NET ticks, the
    unit of PowerShell's ``LastWriteTimeUtc.Ticks``."""
    return mtime_ns // 100 + TICKS_AT_1970


def with_signatures(
    plan: MovePlan, lookup: Callable[[str], tuple[int, int] | None]
) -> MovePlan:
    """Fill in each move's source size and modified time. ``lookup(path)`` is a read-only
    look at the file: (size, ticks), or None when it cannot be seen (then the batch file
    will refuse that move)."""
    out = []
    for m in plan.moves:
        seen = lookup(m.source)
        if seen is not None:
            m = m.model_copy(update={"source_size": seen[0], "source_ticks": seen[1]})
        out.append(m)
    return plan.model_copy(update={"moves": tuple(out)})


def _b64(text: str) -> str:
    return base64.b64encode(text.encode("utf-8")).decode("ascii")


def _relative(move: Move, path: str) -> str:
    prefix = move.base + "/"
    # The company folder's spelling may differ in case from rules/companies.toml: compare
    # without case, then take the rest of the path as it is.
    if path[: len(prefix)].casefold() != prefix.casefold():
        raise ValueError(f"{path!r} is not inside {move.base!r}")
    rel = path[len(prefix) :]
    parts = rel.split("/")
    if (
        not rel
        or any(p in ("", ".", "..") for p in parts)
        or "\\" in rel
        or ":" in rel
        or any(ord(ch) < 32 for ch in rel)
    ):
        raise ValueError(f"not a plain relative path: {path!r}")
    return rel


def render_batch(company: str, moves: Sequence[Move], run_id: str, rules: MoveRules) -> str:
    """The text of one company's batch file (ASCII, CRLF line ends)."""
    if not moves:
        raise ValueError("a batch file needs at least one move")
    if not _RUN_ID.fullmatch(run_id):
        raise ValueError(f"not a usable run id: {run_id!r}")
    if any(m.company != company for m in moves):
        raise ValueError("every move in a batch file must be for its company")
    if len({m.base for m in moves}) != 1:
        raise ValueError("every move in a batch file must be in one company folder")
    if not re.fullmatch(r"[0-9]{4}", company):
        raise ValueError(f"not a company code: {company!r}")
    lines = []
    for m in moves:
        must = _relative(m, m.must_exist) if m.must_exist != m.base else ""
        size = "" if m.source_size is None else str(int(m.source_size))
        ticks = "" if m.source_ticks is None else str(int(m.source_ticks))
        lines.append(
            "$Moves.Add(@('"
            + "', '".join(
                (
                    _b64(_relative(m, m.source)),
                    _b64(_relative(m, m.target)),
                    m.reason,
                    _b64(must),
                    size,
                    ticks,
                )
            )
            + "'))"
        )
    plan = (
        f"$LogName = '{rules.log_name}'\n"
        f"$RunId = '{run_id}'\n"
        f"$MaxAgeDays = {int(rules.max_age_days)}\n"
        f"$ExpectBase = '{_b64(moves[0].base)}'\n"
        f"$BatPrefix = '{rules.batch_prefix}{company} '\n"
        "$Moves = New-Object System.Collections.Generic.List[object]\n" + "\n".join(lines) + "\n"
    )
    text = _LAUNCHER.replace("@@NOPAUSE@@", rules.no_pause_variable) + plan + _ENGINE.lstrip("\n")
    if not text.isascii():
        raise ValueError("the batch file text is not plain ASCII")
    return text.replace("\r\n", "\n").replace("\n", "\r\n")


# --- writing the batch files ---------------------------------------------------------


def batch_file_name(company: str, now: datetime, rules: MoveRules) -> str:
    """``now`` is a UTC time (naive); the name says so with a Z."""
    return f"{rules.batch_prefix}{company} {run_id_for(now)}.bat"


def batch_action_id(company: str, now: datetime) -> str:
    return f"moves-batch-{company}-{now.strftime('%Y%m%d%H%M')}"


def _probe(store: FileStore, path: str, data: bytes) -> State:
    if not store.exists(path):
        return ABSENT
    try:
        return PRESENT if store.read_bytes(path) == data else UNCLEAR
    except FileNotFoundError:
        return ABSENT


def write_batches(
    plan: MovePlan,
    ap_store: FileStore,
    ledger: Ledger,
    companies: CompanyRules,
    now: datetime,
    write: bool,
    rules: MoveRules | None = None,
) -> BatchReport:
    """One NEW batch file per company that has moves. Never overwrites a file. A trial
    (``write=False``) writes nothing, not even to the ledger."""
    if rules is None:
        from apagent.moves_rules import load_moves_rules

        rules = load_moves_rules()
    run_id = run_id_for(now)
    results: list[BatchResult] = []
    stopped = ""
    for company in companies.company:
        moves = plan.moves_for(company.code)
        if not moves:
            continue
        results.append(_write_one(company, moves, ap_store, ledger, companies, now, run_id, rules,
                                  write))
        if results[-1].detail.startswith("STOP:"):
            stopped = results[-1].detail.removeprefix("STOP:").strip()
            results[-1] = results[-1].model_copy(update={"detail": stopped})
            break
    return BatchReport(results=tuple(results), stopped=stopped)


def _write_one(
    company: Company,
    moves: Sequence[Move],
    ap_store: FileStore,
    ledger: Ledger,
    companies: CompanyRules,
    now: datetime,
    run_id: str,
    rules: MoveRules,
    write: bool,
) -> BatchResult:
    folder = f"{company.folder}/{companies.folders.ap}"
    path = f"{folder}/{batch_file_name(company.code, now, rules)}"

    def result(outcome: str, detail: str) -> BatchResult:
        return BatchResult(
            company=company.code,
            path=path,
            outcome=outcome,  # type: ignore[arg-type]
            moves=len(moves),
            detail=detail,
        )

    try:
        data = render_batch(company.code, moves, run_id, rules).encode("ascii")
    except ValueError as exc:
        return result("blocked", f"the batch file could not be built: {exc}")
    if not ap_store.is_dir(folder):
        return result("blocked", f"the folder {folder} is not there; no folder is ever created")
    sha = hashlib.sha256(data).hexdigest()
    action_id = batch_action_id(company.code, now)

    try:
        state = _probe(ap_store, path, data)
    except FileBusyError:
        return result("busy", f"{path} is locked; try again later")
    if not write:
        if state == ABSENT:
            return result("would_write", f"would be written to {path}")
        if state == PRESENT:
            return result("already_written", "this very batch file is already there")
        return result("name_taken", "a different file of that name is already there")

    def check() -> State:
        return _probe(ap_store, path, data)

    def do() -> dict[str, object]:
        ap_store.write_new(path, data)
        return {"path": path, "size": len(data)}

    try:
        outcome = ledger.run(
            action_id,
            KIND,
            {"company": company.code, "path": path, "sha256": sha},
            do,  # type: ignore[arg-type]
            check,
        )
    except ActionBlockedError:
        return result("name_taken", "a different file of that name is already there; not touched")
    except ActionNotVerifiedError:
        return result("blocked", "written but did not check out afterwards")
    except FileExistsError:
        return result("name_taken", "a file of that name appeared while it was being written")
    except LedgerConflictError:
        return result(
            "blocked",
            "a batch file for this minute was already made from a different plan; run again "
            "in a minute",
        )
    except (LedgerUnavailableError, LedgerCorruptError) as exc:
        return result("blocked", f"STOP: the ledger could not be used ({exc})")
    except FileBusyError:
        return result("busy", f"{path} or the ledger is locked; try again later")
    except OSError as exc:
        return result("blocked", f"could not be written ({type(exc).__name__}: {exc})")
    if outcome.status == "done":
        return result("written", f"written to {path}")
    if outcome.status == "recovered":
        return result("recovered", "this very batch file was already there; recorded as written")
    return result("already_written", "written by an earlier run")


# --- reading the log -----------------------------------------------------------------

_WHEN = re.compile(r"\d{4}-\d\d-\d\d \d\d:\d\d:\d\d")
_STATUSES = ("MOVED", "SKIPPED", "FAILED")
MAX_WHY = 300


class LogEntry(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    when: str
    run_id: str
    status: Literal["MOVED", "SKIPPED", "FAILED"]
    reason: str
    source: str  # relative to the AP store's root once ``base`` is given
    target: str
    why: str = ""


class LogRead(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    entries: tuple[LogEntry, ...]
    unreadable: int = 0  # lines that could not be read (never fatal)


def _clean(text: str) -> str:
    return "".join(ch for ch in text if ord(ch) >= 32 and ord(ch) != 127)[:MAX_WHY]


def _joined(base: str, rel: str) -> str | None:
    parts = rel.split("/")
    if (
        not rel
        or "\\" in rel
        or ":" in rel
        or rel.startswith("/")
        or any(p in ("", ".", "..") for p in parts)
        or any(ord(ch) < 32 for ch in rel)
    ):
        return None
    return f"{base}/{rel}" if base else rel


def read_log_full(text: str, base: str = "") -> LogRead:
    """Read a log. ``base`` is the company's AP folder (relative to the AP store's root);
    the paths in the log are relative to it. A line that cannot be read is counted."""
    entries: list[LogEntry] = []
    bad = 0
    for raw in text.removeprefix("\ufeff").split("\n"):
        line = raw.rstrip("\r")
        if not line.strip() or line.startswith("#"):
            continue
        parts = line.split("\t")
        if len(parts) not in (6, 7) or not _WHEN.fullmatch(parts[0]) or parts[2] not in _STATUSES:
            bad += 1
            continue
        source, target = _joined(base, parts[4]), _joined(base, parts[5])
        if source is None or target is None:
            bad += 1
            continue
        entries.append(
            LogEntry(
                when=parts[0],
                run_id=_clean(parts[1]),
                status=parts[2],  # type: ignore[arg-type]
                reason=_clean(parts[3]),
                source=source,
                target=target,
                why=_clean(parts[6]) if len(parts) == 7 else "",
            )
        )
    return LogRead(entries=tuple(entries), unreadable=bad)


def read_log(text: str, base: str = "") -> tuple[LogEntry, ...]:
    return read_log_full(text, base).entries


def _outstanding(
    entries: Sequence[LogEntry], files: Sequence[ExistingFile]
) -> list[tuple[LogEntry, ExistingFile]]:
    """The moves whose latest log line is SKIPPED or FAILED and whose PDF is still where it
    was. MOVED lines tick a move off. A move skipped because the target name is taken is
    left to ``plan_moves``, which names it too."""
    by_path = {f.path.casefold(): f for f in files}
    latest: dict[tuple[str, str], LogEntry] = {}
    for e in entries:  # the log is in time order: the last line for a move wins
        latest[(e.source.casefold(), e.target.casefold())] = e
    out: list[tuple[LogEntry, ExistingFile]] = []
    for (source, target), e in latest.items():
        if e.status == "MOVED":
            continue
        there = by_path.get(source)
        if there is None or target in by_path:
            continue
        out.append((e, there))
    return out


def _is_planned(there: ExistingFile, planned: Sequence[Move] | None) -> bool:
    return planned is None or any(m.source.casefold() == there.path.casefold() for m in planned)


def log_unreported(
    entries: Sequence[LogEntry], files: Sequence[ExistingFile], planned: Sequence[Move] | None
) -> int:
    """How many outstanding log lines are not reported because this run does not plan that
    PDF's move any more (the tracker or the stamp changed): they are only counted."""
    return sum(1 for _, there in _outstanding(entries, files) if not _is_planned(there, planned))


def log_items(
    entries: Sequence[LogEntry],
    files: Sequence[ExistingFile],
    unreadable: int = 0,
    planned: Sequence[Move] | None = None,
) -> tuple[ForYouItem, ...]:
    """An item for every outstanding SKIPPED or FAILED log line (see ``_outstanding``) whose
    source is still among this run's ``planned`` moves (None: all of them). Nothing in the log
    is acted on: it is only compared with the folder listing."""
    items: list[ForYouItem] = []
    for e, there in _outstanding(entries, files):
        if not _is_planned(there, planned):
            continue
        word = "failed" if e.status == "FAILED" else "was skipped"
        items.append(
            ForYouItem(
                source="moves",
                kind="move_failed" if e.status == "FAILED" else "move_skipped",
                company=there.company,
                subject=there.name,
                text=(
                    f"The last batch file that touched {there.name} reported on {e.when} that "
                    f"the move {word}: {e.why or 'no reason given'}. The PDF is still in "
                    f"{_PLACE[there.folder]}. The program looks at it again on every run; "
                    "nothing is moved until a batch file is run."
                ),
                path=there.path,
            )
        )
    if unreadable:
        items.append(
            ForYouItem(
                source="moves",
                kind="move_log_unreadable",
                company=None,
                subject="_Moves log.txt",
                text=(
                    f"{unreadable} line(s) of a moves log could not be read. Nothing was done "
                    "with them; please have a look at the log."
                ),
            )
        )
    return tuple(items)


__all__ = [
    "BatchReport",
    "BatchResult",
    "LogEntry",
    "LogRead",
    "Move",
    "MovePlan",
    "batch_action_id",
    "batch_file_name",
    "log_items",
    "log_unreported",
    "plan_moves",
    "read_log",
    "read_log_full",
    "render_batch",
    "ticks_from_ns",
    "with_signatures",
    "write_batches",
]
