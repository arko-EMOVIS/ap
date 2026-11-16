"""Run summary (plan §4.1 #16): the plain-words report of one ``apagent run``.

``build_report`` is pure: it takes what each step found and returns text. Writing the text
to a file is done by ``run.py`` (always a new file, never over an old one).
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any, NamedTuple

from apagent.review_items import ForYouItem


class Collected(NamedTuple):
    """What a step hands the run: its own report object, the items for the For You sheet and
    the lines it would print. ``code`` is 0 when it did its work, 1 when it refused or stopped."""

    report: Any
    items: tuple[ForYouItem, ...]
    lines: list[str]
    code: int = 0


@dataclass(frozen=True)
class StepOutcome:
    """One step of a run.

    ``status``: ``ok``; ``note`` (done, but a person should read the lines); ``failed``;
    ``stopped`` (the run chose to stop here, e.g. questions without answers); ``skipped``
    (never started because an earlier step stopped the run).
    ``facts`` (all optional): ``documents``, ``waiting_questions``, ``questions_dir``,
    ``stamped``, ``would_stamp``, ``moves_by_company`` (dict), ``batch_files``,
    ``new_rows``, ``updates``, ``ready_rows``, ``chase_rows``, ``for_you_rows``,
    ``items_by_source`` (dict), ``asked``, ``waiting``, ``export_lines`` (list).
    """

    name: str
    label: str
    status: str
    summary: str = ""
    facts: dict[str, Any] = field(default_factory=dict)
    lines: tuple[str, ...] = ()


def _fact(steps: Sequence[StepOutcome], key: str) -> Any:
    for s in steps:
        if key in s.facts and s.facts[key] is not None:
            return s.facts[key]
    return None


def _count(value: Any, unknown: str = "not known (that step did not run)") -> str:
    return unknown if value is None else str(value)


_STATUS_WORDS = {
    "ok": "done",
    "note": "done, please read the note",
    "failed": "FAILED",
    "stopped": "STOPPED HERE",
    "skipped": "not run",
}


def build_report(
    steps: Sequence[StepOutcome],
    *,
    run_id: str,
    at: str,
    write: bool,
    today: str,
    outcome: str,
) -> str:
    """The report, in plain words for an AP clerk."""
    out: list[str] = []
    out.append(f"AP Agent run report ({run_id})")
    out.append(f"Started (UTC): {at}")
    out.append(f"Exports must be from: {today}")
    out.append("Mode: REAL RUN (--write)" if write else
               "Mode: TRIAL RUN (nothing copied, stamped or written to the AP folders; "
               "no workbook; question files and the run log may be written in _agent)")
    out.append(f"Outcome: {outcome}")
    out.append("")

    out.append("What this run found")
    out.append(f"  New invoices read and checked: {_count(_fact(steps, 'documents'))}")
    out.append(f"  New Rows waiting for review: {_count(_fact(steps, 'new_rows'))}")
    out.append(f"  Updates proposed to existing rows: {_count(_fact(steps, 'updates'))}")
    out.append(f"  Tracker rows with Status Ready: {_count(_fact(steps, 'ready_rows'))}")
    out.append(f"  Chase list rows: {_count(_fact(steps, 'chase_rows'))}")
    # The For You sheet's own count by source when the workbook was built; otherwise what the
    # steps handed over.
    by_source: Counter[str] = Counter(_fact(steps, "for_you_by_source") or {})
    if not by_source:
        for s in steps:
            for source, n in (s.facts.get("items_by_source") or {}).items():
                by_source[source] += n
    total_for_you = _fact(steps, "for_you_rows")
    out.append(f"  Items for you (For You sheet): {_count(total_for_you)}")
    for source, n in sorted(by_source.items()):
        out.append(f"    from {source}: {n}")
    if _fact(steps, "stamped") is None and _fact(steps, "would_stamp") is None:
        out.append("  Stamps made: not known (that step did not run)")
    elif write:
        out.append(f"  Stamps made: {_fact(steps, 'stamped') or 0}")
    else:
        out.append(f"  Stamps made: 0 (trial run; {_fact(steps, 'would_stamp') or 0} would be "
                   "stamped)")
    moves = _fact(steps, "moves_by_company")
    if moves is None:
        out.append("  Moves prepared: not known (that step did not run)")
    else:
        verb = "batch files written" if write else "trial, none written"
        out.append(f"  Moves prepared ({verb}): {sum(moves.values())}")
        for company, n in sorted(moves.items()):
            out.append(f"    {company}: {n}")
    asked, waiting = _fact(steps, "asked"), _fact(steps, "waiting")
    if any(s.name == "exceptions" for s in steps):
        exc = next(s for s in steps if s.name == "exceptions")
        if exc.facts.get("stale"):
            out.append("  Exception questions: not asked: the SAP exports are not today's")
        elif exc.status == "skipped" or (asked is None and waiting is None):
            out.append(f"  Exception questions: {exc.summary or 'not run'}")
        else:
            out.append(f"  Exception questions: {asked or 0} asked, {waiting or 0} waiting for "
                       "an answer")
    out.append("")

    exports = _fact(steps, "export_lines")
    out.append("SAP exports")
    if exports:
        out.extend(f"  {line}" for line in exports)
    else:
        out.append("  (not known)")
    out.append("")

    out.append("Steps")
    for s in steps:
        word = _STATUS_WORDS.get(s.status, s.status)
        out.append(f"  {s.label}: {word}" + (f". {s.summary}" if s.summary else ""))
        for line in s.lines:
            out.append(f"      {line}")
    errors = [s for s in steps if s.status == "failed"]
    if errors:
        out.append("")
        out.append("Errors")
        for s in errors:
            out.append(f"  {s.label}: {s.summary}")
        out.append("  The run stopped there. No later step that writes was started.")
    return "\n".join(out) + "\n"
