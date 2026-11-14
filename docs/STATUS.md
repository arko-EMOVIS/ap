# Build status

Living file. Claude updates it at the end of every session; keep it short
and current, and delete what is no longer true.

## Now

- **Phase:** Local Phase, Stage A (sandbox).
- **Milestone:** M0 in progress. Checklist steps 1–4 done (November 13,
  2026); steps 5–6 (scaffold, two smoke tests) not started.
- **Next action:** Arko answers the open questions below (Python version
  first), then scaffold (step 5) and the smoke tests (step 6).
- Branch: `m0-foundations`.

## Milestones

| | Milestone | State |
|---|---|---|
| M0 | Foundations | In progress: inventory and profile done |
| M1 | Contracts and the safe core | Not started (needs no real data) |
| M2 | Exports and matching | Blocked on inputs 2, 6 |
| M3 | Intake | Blocked on input 3 |
| M4 | Review spreadsheet, stamps, moves | Blocked on input 5 |
| M5 | Reminders and the run loop | Blocked on inputs 5, 6 |
| M6 | Backtest | Blocked on input 7 |

## Inputs from Arko

Numbers refer to the table in `HANDOFF.md`. Checked in the sandbox on
November 13, 2026.

| # | Input | Received |
|---|---|---|
| 1 | Tracker copy | Yes: `1391 - Emovis US, Inc\Accounts Payable\2026 Accounts Payable.xlsx` (not in `Reference\`) |
| 2 | SAP exports | No: there is no `SAP Exports` folder |
| 3 | Sample emails | No: there is no `00 Inbox` folder and no .msg file |
| 4 | AP folder copies | Yes: all four companies, three folders each, 1,576 files |
| 5 | Stamping code, reminder macro and layout | No |
| 6 | Entity map, AWS map, email directory | No (the tracker's *AWS PO Tracker* sheet may cover part of the AWS map) |
| 7 | Backtest set and answer key | No |

## Environment

- Python 3.12 is **not installed**; only 3.15.2 is. No venv yet. See open
  question 1.
- git 2.56.1. Repo is at `C:\Users\Arko Saha\dev\ap-agent` (not
  `C:\dev\ap-agent`); still outside OneDrive.
- `config/local.toml` created from the example; the sandbox path in it is
  correct.
- Windows long paths are enabled (`LongPathsEnabled = 1`).

## Sandbox inventory (November 13, 2026)

```
AP Folders\
  1279 - Emovis Technologies US\Accounts Payable\
  1280 - Emovis Operations NA (Puerto Rico)\Accounts Payable\
  1320 - Emovis Technologies Quebec\Accounts Payable\
  1391 - Emovis US, Inc\Accounts Payable\      (+ the tracker copy)
```

Each `Accounts Payable` holds the three live-named folders. Files per
company (Not Recorded / Awaiting Payment / Vendors' Files):

| Company | Not Recorded | Awaiting | Vendors' Files | Vendor folders (empty) |
|---|---|---|---|---|
| 1279 | 22 | 6 | 318 | 153 (103) |
| 1280 | 3 | 4 | 144 | 53 (4) |
| 1320 | 16 | 0 | 100 | 47 (25) |
| 1391 | 89 | 19 | 855 | 103 (41) |

Missing compared with §6.2: `00 Inbox`, `SAP Exports`, `Reference`,
`_agent`, `Scoring`, `AP Review.xlsx`. Nothing was created or moved.
All files are downloaded (none cloud-only, none zero-byte).

## Tracker profile (sandbox copy; column names only)

- Sheets: *AP Invoices* (table `APInvoices`, header in row 2, title in
  row 1, 1,643 data rows), *Zach Invoices & POs* (pivot), *AWS PO Tracker*
  (table: Item, Owner, PO, then month and GR columns), *# of Follow-Up
  Attempts* (pivot); three hidden sheets of removed or voided rows.
- `APInvoices` columns A–AG: Date Received, Company, Vendor ID, Vendor
  Name, Invoice #, Invoice Date, Currency, Tax, GST, QST, Amount,
  Description, *(M: see Plan vs. data)*, PR/PO, GR, Follow-Up Date,
  # of Follow-Up Attempts, Last Update, Recorder, Date Recorded, Notes, GL,
  WBS/Cost Center, Service Period, Passthrough, Project, Passthrough Month,
  Payment Date, Paid By, Age, Aging Range, Status, File Name. The last four
  are formulas.
- Dropdowns (typed lists, not ranges): Company `1279 - Tech US`,
  `1280 - Puerto Rico`, `1320 - Quebec`, `1391 - US`; Currency CAD, EUR,
  GBP, USD; PR/PO `N/A`, `No` (warning only, so PO numbers are typed); GR
  Yes, Partial, No, N/A; Recorder three names; Service Period Annual,
  Multi-Year, Other; Passthrough Yes, Verify, No; Project FTE, CTIO; Paid
  By four names plus AUTOPAY, Paid, N/A. The lists stop short of the last
  rows in several columns (for example Recorder to row 1130).
- File Name formula: `Vendor Name & " Inv. " & Invoice # & " " &
  TEXT(Invoice Date,"m-d-yyyy") & " " & prefix & TEXT(Amount,
  "#,##0.00;(#,##0.00)")`, prefix `CAD$`, `€`, `£`, otherwise `$`;
  `MISSING INFORMATION` if any of the four fields is blank.
- 1 slicer with 3 slicer caches, 2 pivots, 4,618 defined names (4,615
  hidden, 512 broken).

## Plan vs. data

Where the real files differ from `AP_Automation_Plan.md`. One line each,
with what was decided.

- Sandbox folder is *Claude Automation\AP Folders*, not *Claude Automation
  Test*. Use the real name.
- Sandbox layout is `<company>\Accounts Payable\<three folders>`, one level
  deeper than §6.2, and the tracker copy sits in the 1391 folder instead of
  `Reference\`. *Not decided: question 2.*
- **The §3 tracker changes have not been made.** No GR Variance, Reviewed
  By, SAP Doc # or SAP Payment #; the table still ends at AG with the
  formulas in AD–AG. Status values are Pending / Ready to Record /
  Recorded / N/A (no Review, Ready, Paid). The program must read columns
  by header name. *Not decided: question 3.*
- Column M's header is a person's name, not a role such as Requestor.
  *Not decided: question 4.*
- Tracker has 1,643 rows (plan: 1,561); open now: 107 Pending, 31 Ready to
  Record (plan: 86 Pending).
- About 51 rows carry several POs in PR/PO (plan: 11), written three ways:
  `/`, `, ` and ` - `. Also seen: `PR <number>`, `Minor PR <number>`, and
  PO and PR mixed in one cell.
- Typed values are not always clean: `yes` (11 rows) and `usd`, `no`,
  `No ` with a trailing space, a Project value outside its list, 3 blank
  Vendor IDs, 2 five-digit Vendor IDs, 1 blank Currency. Compare
  case-insensitively and trimmed.
- 3 company + vendor + invoice # keys appear twice in the tracker; the
  duplicate check must expect existing duplicates.
- File names: all 1,576 sandbox files fit `<Vendor> Inv. <no> <M-D-YYYY>
  <amount>` and all match a tracker File Name once `/` becomes `-`
  (7 rows, as in §2.3) and case is ignored (1 file). Credit memos are
  `$(n)`; 10 files end in `.PDF`; 6 are `.xlsx` expense reports (1280);
  17 names have non-ASCII characters; 6 have double spaces.
- Batch-file characters in real names: `&` in 53 file names and 14 vendor
  folders, `(` `)` in 158 and 11, `,` in 974; the folder names themselves
  contain `'`, `&`, `(` and `,`. No `%`, `^` or `!` today.
- **Paths are too long for a plain batch `move`.** In the sandbox 1,575 of
  1,576 files have a full path over 250 characters (longest 354). Live
  paths are about 68 shorter, so the longest would still be near 286.
  The Moves.bat smoke test must use real-length paths; the likely answer
  is a .bat that calls PowerShell or uses `\\?\` paths. *Settle in step 6.*
- Paid folders are not uniform: 1280 uses `Vendor\YYYY\MM`, the others
  `Vendor\YYYY\MM YYYY`; 46 files sit in `Vendor\MM YYYY` or `Vendor\YYYY`
  or directly under the vendor, and 43 files in 1391 sit one level deeper
  (`Group\Vendor\...`). *Not decided: question 5.*
- For 386 of 1,417 paid files the vendor in the file name differs from the
  vendor folder name, so the vendor folder directory (§12.1 #6) is needed,
  not a name match.
- Folder vs. Status in the sandbox agrees: Not Recorded holds Pending and
  Ready to Record, Awaiting holds Recorded. 109 tracker rows have no file
  in the sandbox (101 Recorded, 7 Pending, 1 Ready to Record).
- 44 file names appear more than once across the sandbox.

## Smoke tests

- Cowork runs the program against the sandbox: not tested
- Moves.bat with special characters on Windows: not tested (must also
  cover paths over 260 characters, see above)

## Decisions

Answers from Arko to questions raised during the build, with the date.

- (none yet)

## Open questions for Arko

1. Python: install 3.12 (`py install 3.12`) as the plan says, or build on
   the installed 3.15?
2. Sandbox layout: keep it as it is (company folder, then `Accounts
   Payable`) and add `00 Inbox`, `SAP Exports`, `Reference`, `_agent` at
   the sandbox root? Should the tracker copy stay where it is?
3. Tracker columns: will the §3 changes be made to the sandbox copy before
   M4, or should New Rows follow today's A–AC layout for now?
4. Column M: is the header meant to be a person's name, and what does the
   column hold (requestor)?
5. Paid folders: for new moves, is `Vendor\YYYY\MM` right for 1280 and
   `Vendor\YYYY\MM YYYY` for the rest? What are the group folders in 1391?
6. The folder above the sandbox (*Claude Automation*) holds *Copy AP
   Sandbox* scripts, a log and two CSVs. Claude listed their names only.
   May it read them to learn how the sandbox was built?
