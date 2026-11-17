"""Check folders against the tracker and report files out of place (plan §4.1 #14).

Pure: takes the tracker rows and the list of PDFs (``filing.list_existing``) and
returns plain data. It reads no file and changes nothing. Every PDF's folder must
match its row's status (rules/sweep.toml).
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Collection, Sequence

from pydantic import BaseModel, ConfigDict

from apagent.filing import ExistingFile
from apagent.io.tracker import TrackerRow
from apagent.naming import UnsafeNameError, safe_name
from apagent.review_items import ForYouItem
from apagent.rules import CompanyRules, NamingRules
from apagent.sweep_rules import SweepRules


class SweepReport(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    items: tuple[ForYouItem, ...]
    files_checked: int = 0
    rows_checked: int = 0  # distinct (company, file name) with a status the sweep knows
    in_place: int = 0
    waiting: int = 0  # in the wrong folder, but a move is already prepared
    rows_left_alone: int = 0  # N/A
    rows_unknown_status: int = 0  # a status that rules/sweep.toml does not list
    rows_unusable: int = 0  # no company, or no file name to look for
    closed_rows_without_file: int = 0  # Recorded or Paid, no file anywhere
    vendor_files_without_row: int = 0
    paid_month_not_checked_legacy: int = 0
    paid_month_not_checked_no_date: int = 0
    recorded_in_vendor_files: int = 0  # card purchases filed under their vendor (1280)

    def count(self, kind: str) -> int:
        return sum(1 for i in self.items if i.kind == kind)


def _key(name: str) -> str:
    return name.strip().casefold()


def _stem(name: str) -> str:
    return _key(name[:-4] if name.lower().endswith(".pdf") else name)


def month_folder(day, style: str) -> str:
    return f"{day.month:02d} {day.year}" if style == "MM YYYY" else f"{day.month:02d}"


def sweep(
    rows: Sequence[TrackerRow],
    files: Sequence[ExistingFile],
    companies: CompanyRules,
    naming: NamingRules,
    rules: SweepRules,
    waiting: Collection[str] = (),
) -> SweepReport:
    labels = {
        "not_recorded": companies.folders.not_recorded,
        "awaiting_payment": companies.folders.awaiting_payment,
        "vendor_files": companies.folders.vendor_files,
    }
    expected_by_status = {_key(k): v for k, v in rules.expected.items()}
    left_alone = {_key(s) for s in rules.left_alone}
    paid = _key(rules.paid_status)
    legacy = _key(rules.legacy_reviewed_by)
    waiting_set = set(waiting)

    known: set[tuple[str, str]] = set()  # (company, name) of every row, any status
    companies_of: dict[str, set[str]] = defaultdict(set)  # name -> companies with a row
    groups: dict[tuple[str, str], list[TrackerRow]] = {}
    left = unknown = unusable = 0
    seen_left: set[tuple[str, str]] = set()
    seen_unknown: set[tuple[str, str]] = set()
    for row in rows:
        if not row.company or not row.file_name or not row.file_name.strip():
            unusable += 1
            continue
        try:
            name = _key(safe_name(row.file_name, naming))
        except UnsafeNameError:
            unusable += 1
            continue
        key = (row.company, name)
        known.add(key)
        companies_of[name].add(row.company)
        status = _key(row.status or "")
        if status in left_alone:
            if key not in seen_left:
                seen_left.add(key)
                left += 1
        elif status in expected_by_status:
            groups.setdefault(key, []).append(row)
        elif key not in seen_unknown:
            seen_unknown.add(key)
            unknown += 1

    by_key: dict[tuple[str, str], list[ExistingFile]] = defaultdict(list)
    unique: dict[str, ExistingFile] = {}
    for f in files:
        unique.setdefault(f.path, f)
    for f in unique.values():
        by_key[(f.company, _stem(f.name))].append(f)

    items: list[ForYouItem] = []
    in_place = waiting_n = closed_no_file = legacy_n = no_date_n = card_n = 0

    def where(f: ExistingFile) -> str:
        label = labels[f.folder]
        if f.folder == "vendor_files":
            parts = f.path.split("/")
            sub = "/".join(parts[3:-1])
            return f"{label}/{sub}" if sub else label
        return label

    for (company, _), group in groups.items():
        first = group[0]
        file_name = first.file_name or ""
        wanted = {expected_by_status[_key(r.status or "")] for r in group}
        wanted_text = " or ".join(sorted(labels[w] for w in wanted))
        found = by_key.get((company, _key(safe_name(file_name, naming))), [])
        if len(wanted) > 1:
            rows_text = ", ".join(f"{r.row} ({r.status})" for r in group)
            there = "; ".join(where(f) for f in found) if found else "no PDF was found"
            items.append(ForYouItem(
                source="sweep", kind="duplicate_file_name", company=company,
                subject=file_name, tracker_row=first.row,
                path=found[0].path if found else None,
                text=(f"Tracker rows {rows_text} have the same File Name but their statuses "
                      f"call for different folders ({wanted_text}). The PDF: {there}. "
                      "Fix the duplicate row; the folder was not checked."),
            ))
            continue
        if not found:
            if "not_recorded" in wanted:
                items.append(ForYouItem(
                    source="sweep", kind="row_without_file", company=company,
                    subject=file_name, tracker_row=first.row,
                    text=(f"Tracker row {first.row} ({first.status}) has no PDF in any of "
                          f"the folders. It belongs in {wanted_text}. Find the invoice and "
                          "file it, or check the File Name."),
                ))
            else:
                closed_no_file += 1
            continue
        if len(found) > 1:
            places = "; ".join(f"{where(f)} ({f.path})" for f in found)
            items.append(ForYouItem(
                source="sweep", kind="file_in_two_places", company=company,
                subject=file_name, tracker_row=first.row, path=found[0].path,
                text=(f"This invoice's PDF is in {len(found)} places: {places}. It belongs "
                      f"in {wanted_text} only. A person has to decide which copy to keep."),
            ))
            continue
        f = found[0]
        if f.path in waiting_set:
            waiting_n += 1
        elif (f.folder == "vendor_files" and wanted == {"awaiting_payment"}
              and company in rules.recorded_in_vendor_files):
            card_n += 1
            in_place += 1
        elif f.folder not in wanted:
            items.append(ForYouItem(
                source="sweep", kind="file_out_of_place", company=company,
                subject=file_name, tracker_row=first.row, path=f.path,
                text=(f"Tracker row {first.row} is {first.status}, so its PDF belongs in "
                      f"{wanted_text}, but it is in {where(f)}."),
            ))
        elif f.folder == "vendor_files" and any(_key(r.status or "") == paid for r in group):
            row = next(r for r in group if _key(r.status or "") == paid)
            if _key(row.reviewed_by or "") == legacy:
                legacy_n += 1
                in_place += 1
            elif row.invoice_date is None:
                no_date_n += 1
                in_place += 1
            else:
                day = row.invoice_date
                month = month_folder(day, companies.by_code(company).paid_month_folder)
                parts = f.path.split("/")
                ok = (len(parts) >= 7 and parts[-3] == str(day.year)
                      and _key(parts[-2]) == _key(month))
                if ok:
                    in_place += 1
                else:
                    items.append(ForYouItem(
                        source="sweep", kind="paid_month_folder", company=company,
                        subject=file_name, tracker_row=row.row, path=f.path,
                        text=(f"This paid invoice is dated {day:%Y-%m-%d}, so it belongs in "
                              f"the vendor's folder under {day.year}/{month}, but it is in "
                              f"{where(f)}."),
                    ))
        else:
            in_place += 1

    without_row_vendor_files = 0
    for f in unique.values():
        name = _stem(f.name)
        if (f.company, name) in known:
            continue
        others = sorted(companies_of.get(name, set()) - {f.company})
        if others:
            items.append(ForYouItem(
                source="sweep", kind="file_in_other_company", company=f.company,
                subject=f.name, path=f.path,
                text=(f"This PDF is in {f.company}'s {where(f)}, but the tracker has the "
                      f"invoice in company {', '.join(others)}. Check which company it "
                      "belongs to."),
            ))
        elif f.folder == "vendor_files":
            without_row_vendor_files += 1
        else:
            items.append(ForYouItem(
                source="sweep", kind="file_without_row", company=f.company,
                subject=f.name, path=f.path,
                text=(f"This PDF is in {where(f)} but no tracker row has this File Name. "
                      "Add the row, or check the file's name."),
            ))

    return SweepReport(
        items=tuple(items),
        files_checked=len(unique),
        rows_checked=len(groups),
        in_place=in_place,
        waiting=waiting_n,
        rows_left_alone=left,
        rows_unknown_status=unknown,
        rows_unusable=unusable,
        closed_rows_without_file=closed_no_file,
        vendor_files_without_row=without_row_vendor_files,
        paid_month_not_checked_legacy=legacy_n,
        paid_month_not_checked_no_date=no_date_n,
        recorded_in_vendor_files=card_n,
    )
