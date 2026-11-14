# Build status

Living file. Claude updates it at the end of every session; keep it short
and current, and delete what is no longer true.

## Now

- **Phase:** Local Phase, Stage A (sandbox).
- **Milestone:** M0 and M1 done (M1: November 14, 2026). Next is M2.
- **Next action:** M2 (exports and matching) once Arko has provided the
  SAP exports (input 2) and the entity and AWS maps (input 6). The open
  questions at the end of this file are best answered before M2 starts.

## Milestones

| | Milestone | State |
|---|---|---|
| M0 | Foundations | Done |
| M1 | Contracts and the safe core | Done (synthetic data only; see below) |
| M2 | Exports and matching | Blocked on inputs 2, 6 |
| M3 | Intake | Blocked on input 3 |
| M4 | Review spreadsheet, stamps, moves | Blocked on input 5 |
| M5 | Reminders and the run loop | Blocked on inputs 5, 6 |
| M6 | Backtest | Blocked on input 7 |

## M1: what was built (November 14, 2026)

No real data was used; every test value is made up. 185 tests.

- **Answer formats** (`answers.py`): triage (seven email types), read
  (every field with a confidence and the page it was read from) and
  exception (one PO, a split, or "cannot tell"). Anything outside the
  format is rejected, not repaired. No format has a GR or file-name
  field. Amounts must be text such as `"13428.00"` in whole cents.
- **Question/answer files** (`questions.py`): `questions\<id>.question.json`
  and `answers\<id>.answer.json` under `_agent`. The id is a fingerprint of
  the question, so the same question is never asked twice and a changed
  one is new. A rejected answer is corrected in `…answer.2.json`; nothing
  is overwritten. Answers are checked against the question's own facts
  (attachment names, shortlisted POs, net amount).
- **Ledger** (`ledger.py`): each action is logged before and after. The
  action comes with a check of the real file that says *not there*,
  *finished* or *something else*. The action only runs after "not there";
  "finished" is marked done without redoing; "something else" is left
  alone and goes to a person. Tested with a real process killed at three
  points and with the ledger file cut off at every byte.
- **File store** (`io/files.py`): for the program's own state only. It can
  create a new file or add a line to a `.jsonl`/`.log` file; it cannot
  overwrite, delete, move or rename, and refuses anything outside its
  folder (including through a junction).
- **Naming** (`naming.py`, `rules/naming.toml`): the tracker's File Name
  formula, then `\ / : * ? " < > |` to a hyphen, plus `.pdf`.
- **GR calculation** (`match_rules.py`, `rules/matching.toml`): Ace example
  $13,428.00 vs $13,409.60 gives Yes, GR Variance (18.40), note "GR short
  $18.40 (0.14%) on PO 4500952118, within tolerance".
- **Independent reviews** (two subagents, given the code and the plan, not
  the conclusion). GR: no wrong Yes found in 8 million cases against a
  whole-cents calculation; guard rails added. Ledger: the kill path held;
  the findings about failed steps, an empty ledger and the file store led
  to the "not there / finished / something else" design above.
- **Left for later, on purpose:** two runs at the same moment are not
  locked out (M5, run loop); the Read answer's amounts are "as printed"
  and the credit-memo sign is applied by the M3 checks; sharing one PO's
  open GR between invoices is M2.

## Inputs from Arko

Numbers refer to the table in `HANDOFF.md`. Checked in the sandbox on
November 13, 2026.

| # | Input | Received |
|---|---|---|
| 1 | Tracker copy | Yes: `1391 - Emovis US, Inc\Accounts Payable\2026 Accounts Payable.xlsx`, plus the Beta tracker made from it (see below) |
| 2 | SAP exports | No. Goes in `Automation\SAP Exports` (not created yet) |
| 3 | Sample emails | No. Goes in `Automation\00 Inbox` (not created yet) |
| 4 | AP folder copies | Yes: all four companies, three folders each, 1,576 files |
| 5 | Stamping code, reminder macro and layout | Partly: the two "apply SAP number" skills are installed on this laptop (not read yet). Macro and paste layout: no |
| 6 | Entity map, AWS map, email directory | No (the tracker's *AWS PO Tracker* sheet may cover part of the AWS map) |
| 7 | Backtest set and answer key | No |

## Environment

- Python 3.15.2 (Windows Python install manager), venv in `.venv`. All
  libraries install and import on it: openpyxl 3.1.5, pandas 3.1.1,
  PyMuPDF 1.28.2, extract-msg 0.58.2, pydantic 2.14.3. Install with plain
  `pip install -e ".[dev]"`; `--only-binary` breaks extract-msg because
  one of its dependencies ships as source only.
- git 2.56.1. Repo is under the user profile in `dev\ap-agent` (not
  `C:\dev\ap-agent`); still outside OneDrive.
- `config/local.toml` created from the example.
- Windows long paths are enabled (`LongPathsEnabled = 1`). Windows
  PowerShell 5.1 on this PC moves files on paths over 260 characters.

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

Missing compared with §6.2: `00 Inbox`, `SAP Exports`, `_agent`,
`Scoring`, `AP Review.xlsx`. All files are downloaded (none cloud-only,
none zero-byte).

Created by Claude on November 13, 2026: `1391 - Emovis US, Inc\Accounts
Payable\Automation\Smoke test\` (dummy files, a batch file, a script).

How the sandbox was built (Arko's *Copy AP Sandbox* script, read with his
OK): robocopy recreated every folder empty, then copied only the files
whose name matches a tracker File Name, then the tracker. 1,576 copied,
109 tracker rows had no file on disk.

## Beta tracker (the file the program reads)

`1391 - Emovis US, Inc\Accounts Payable\2026 Accounts Payable Beta.xlsx`,
made November 13, 2026 from the sandbox tracker copy, which is left
untouched beside it. Changed through Excel itself (COM), never openpyxl,
so the slicer, 3 slicer caches and 2 pivots survived (checked).

- 37 columns, A–AK: … PR/PO, GR, **GR Variance** (P), Follow-Up Date …
  Payment Date, Paid By, **Reviewed By** (AE), **SAP Doc #** (AF),
  **SAP Payment #** (AG), Age, Aging Range, Status, File Name (AH–AK).
  Column M is **Requestor**.
- Reviewed By = Legacy on all 1,643 rows (§3.2), dropdown = the Recorder
  names plus Legacy. GR Variance: format `#,##0.00;(#,##0.00)`, light gray
  fill when filled.
- Status uses the §3.3 formula: Paid 1,470, Pending 105, Recorded 38,
  Ready 30. Before: Recorded 1,505, Pending 107, Ready to Record 31. The
  difference is 3 rows that have a Date Recorded and now count as
  Recorded.
- The agent columns (Agent Notes … Last Agent Check) were not added; in
  the Local Phase they live on the review spreadsheet (§3.2).
- A filter that was active in the copy was cleared before the changes.

## Tracker profile (original sandbox copy; column names only)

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
  deeper than §6.2, mirroring the live folders, and the tracker copy sits
  in 1391's `Accounts Payable`. Decided: keep it (Decisions 2).
- **The §3 tracker changes are not in the live tracker.** They are in the
  Beta tracker in the sandbox (Decisions 7). The program must still read
  columns by header name, because the live tracker differs.
- Column M's header was a person's name in the copy. Arko fixed the live
  tracker; the Beta tracker says Requestor (Decisions 3).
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
  Design chosen (Decisions 5): one file that is a .bat launcher plus
  PowerShell, `\\?\` paths, robocopy as the fallback.
- Paid folders are not uniform: 1280 uses `Vendor\YYYY\MM`, the others
  `Vendor\YYYY\MM YYYY` (confirmed, Decisions 4); 46 files sit in
  `Vendor\MM YYYY` or `Vendor\YYYY` or directly under the vendor.
- In 1391, 21 vendor folders (43 files) sit inside the *ISR Recruitment
  Limited* vendor folder, in the sandbox and in the live folder. Arko: a
  mistake. Investigated November 13, 2026 (live: listing only): all 21
  were created together on October 22, 2026 at 14:38; every one of the 43
  files has a same-named, same-size file at the same place under the
  top-level vendor folder (sandbox copies are byte-identical); no file
  exists only in the nested folders; ISR's own `2026` folder holds 1 file
  and is not part of the mistake. Arko deletes them (Decisions 8).
- For 386 of 1,417 paid files the vendor in the file name differs from the
  vendor folder name, so the vendor folder directory (§12.1 #6) is needed,
  not a name match.
- Folder vs. Status in the sandbox agrees: Not Recorded holds Pending and
  Ready to Record, Awaiting holds Recorded. 109 tracker rows have no file
  in the sandbox (101 Recorded, 7 Pending, 1 Ready to Record).
- 44 file names appear more than once across the sandbox.
- §3.2 shows the GR Variance example as **($18.40)** but gives the number
  format `#,##0.00;(#,##0.00)`, which shows (18.40) with no dollar sign.
  The code stores -18.40, which that format shows as (18.40).
- §6.2 puts question/answer files, ledger and logs in `_agent`; the
  ledger is `_agent\ledger.jsonl`.

## Smoke tests

Both live in the sandbox at `1391 - Emovis US, Inc\Accounts
Payable\Automation\Smoke test\`.

- **Moves batch file: PASSED** (Arko double-clicked it in the sandbox,
  November 13, 2026: 4 MOVED, 2 SKIPPED, 0 failed, all six as expected).
  Six dummy files: names with `&` `%` `(` `'`
  `,` `^` `!` `€` `é`, targets up to 392 characters, one target that
  already exists and one source that is missing. Expected: 4 MOVED,
  2 SKIPPED. The same file passed twice in a temp folder when Claude ran
  it (second run changed nothing). Check with
  `python scripts/smoke_moves_bat.py --verify`.
- **Cowork runs the program: FAILED** (November 13, 2026). Cowork found
  the folder and read the script, but it cannot run commands on the
  laptop: it can only list, copy in and write back files, and run Python
  in its own cloud workspace, which does not have the AP folders. So the
  §6.1 run model (a Cowork scheduled task running the program against the
  synced folders) does not work as written. The same script run from a
  local Claude Code session passed (Python 3.15, both libraries, read a
  PDF, wrote the result file). Run model decided: Decisions 6.

## Decisions

Answers from Arko to questions raised during the build, with the date.

1. (Nov 13, 2026) Python: build on the installed 3.15; no 3.12 install.
2. (Nov 13, 2026) Layout: **one** `Automation` folder, under 1391's
   `Accounts Payable` next to the tracker, holds everything the agent
   needs (`00 Inbox`, `SAP Exports`, `_agent`, `AP Review.xlsx`). No
   per-company Automation folders. Claude's reading, not yet confirmed:
   the per-company `Moves - <company>.bat` files stay in each company's
   AP folder as in §6.3.
3. (Nov 13, 2026) Column M holds requestor names; its header should be
   **Requestor** and not gray.
4. (Nov 13, 2026) Paid month folder: `Vendor\YYYY\MM` for 1280,
   `Vendor\YYYY\MM YYYY` for 1279, 1320, 1391. In `rules/companies.toml`.
5. (Nov 13, 2026) Moves batch design follows Arko's read-write skill: a
   .bat launcher that runs PowerShell from the same file, file names
   base64-encoded, robocopy when a path is too long. Lesson from the
   trial: never name a PowerShell helper after a built-in alias (`LP` is
   Out-Printer and silently returned nothing).
6. (Nov 13, 2026) Run model: the program runs from the Claude desktop
   app's **Code tab** on the laptop, not Cowork. Arko starts each run by
   hand during the test phase; scheduling is revisited later. Wherever
   the plan (§6.1, §8) and `HANDOFF.md` say "Cowork", read "a local
   Claude Code session".
7. (Nov 13, 2026) The §3 tracker changes go into a **Beta** spreadsheet in
   the sandbox, which the program reads from now on. Arko asked for the
   sandbox copy to be renamed; Claude made a new file instead and left
   the old copy, because the program does not rename or delete files.
8. (Nov 14, 2026) The 21 duplicate vendor folders inside *ISR Recruitment
   Limited* (1391): Arko deletes them himself, in the live folder and the
   sandbox. Claude deletes nothing. Until he has, the sweep will see them.

9. (Nov 14, 2026) **Claude's readings in M1, not yet confirmed by Arko**
   (each is the cautious choice; none can produce a wrong GR = Yes). The
   Partial / No reading that stood here is settled in Decisions 10.
   - A PO invoiced beyond what was delivered counts as no open GR: GR =
     No, variance = the whole net amount, and the note says by how much
     the PO is over-invoiced.
   - Credit memos and zero amounts get GR = **Unclear** (a person
     decides); the tolerance is not applied to them.
   - No open GR is never Yes, even if the tolerance in the rule file were
     set very high by mistake.
   - The tolerance is not rounded: 0.5% of $10.01 is $0.05005, so 5 cents
     short passes and 6 cents does not.
   - File names: a blank vendor, invoice number, date or amount means no
     PDF name is built (the row goes to For You) rather than a file called
     MISSING INFORMATION. A tab or line break inside a name is refused
     rather than replaced.

10. (Nov 14, 2026) **GR short by more than the tolerance** is Arko's
    call, not the program's. He looks at it: if the open GR is meant for
    this invoice it is **Partial**, if not it is **No**. The program
    proposes Partial when some GR is open (No when none is), marks the
    row for review (`needs_review`) and shows the open GR and the
    shortfall; it goes on For You.
    - If the PO has no funds left for the full invoice (the GRs used up
      the PO), a **new PO** is needed. M2 must flag this from the PO's
      remaining amount.
    - Several POs on one invoice are normal, not only AWS: also a labor
      vendor (requestors Ramona and Dina), A-LIGN and others. M2 must
      handle an invoice split across POs for any vendor.
11. (Nov 14, 2026) **Tolerance on a shared PO:** each invoice may be up to
    the tolerance ($25) short on its own; Arko makes the manual
    adjustment per invoice. Ace's variance comes from one PO line with
    the wrong quantity or unit price.
12. (Nov 14, 2026) **What the PO / GR has to cover:** for 1279, 1280 and
    1391 the full invoice amount including tax. For 1320 the amount
    without GST and QST, because 1320's POs are made without them; tax
    on an invoice from a vendor in another country stays in. In
    `rules/companies.toml` (`po_excludes_gst_qst`), calculated by
    `gr_amount`. Confirmed by Arko (Nov 14, 2026): the tracker's Amount
    is the invoice total including tax. Still Claude's reading, to check
    on real 1320 rows in M2: a foreign vendor's tax sits in the Tax
    column, not in GST or QST.

## Open questions for Arko

1. Inputs 2, 3, 5, 6: Arko will provide them next session.
2. The remaining readings in Decisions 9 (over-invoiced PO, credit memos
   Unclear, file names with a blank field): any objection?
