# Build status

Living file. Claude updates it at the end of every session; keep it short
and current, and delete what is no longer true. What the real files look
like (sandbox inventory, tracker profile, plan vs. data, smoke tests) is
in `DATA_PROFILE.md`.

## Now

- **November 22, 2026: the product is AP, a Windows app** (Decisions 37).
  - It is drawn in S4 Orion and is the one record of every incoming
    invoice: intake folder and PDF viewer, flags from the daily SAP exports,
    reminders, the SAP entry helper, stamping and filing on record and pay,
    metrics, and the AP spreadsheet exported as checkpoints.
  - Spec: `docs/AP_Plan.md`. Build order: `docs/HANDOFF.md` (P0 to P10).
  - The repo has been realigned (P0) and renamed on GitHub to `arko-EMOVIS/ap`.
  - The AP Agent work below (M1 to M6) is the engine the app runs on. Its
    agent-only parts (AP Review workbook, Moves.bat, question-file runs) are
    no longer the plan.

- **P1 built (November 22, PRs 64 to 67).** Not done until Arko has
  installed it and it feels like the Windows app he wants (`HANDOFF.md`).
  - PR 64: the package is `ap` (CLI `ap`, `python -m ap`).
  - PR 65: Arko's answers on a static rough draft (Decisions 40: names,
    editing in Record in SAP, PO lines, 1080p and 1440p).
  - PR 66: the shell in `ui/` (Orion 1.1.0 at `3de4c64` via
    `scripts/update_orion.py`, brand #ce0057 fidelity; PDF.js 5.7.284 via
    `scripts/update_pdfjs.py`), every destination as an empty view,
    Settings → Appearance and About, the status bar, the PDF viewer on a
    made-up PDF (Help → Show Sample PDF), and `src/ap/app/` (pywebview
    window, bridge `app_info` / `window_action` / `pdf` / `open_external`,
    events, `ui_root()`). `ap app` opens it; `ap app --framed` is the
    fallback with Windows' title bar. In a browser, `ui/index.html` runs on
    the mock (`ui/app/mock/`). Orion's page checker: 0 errors on every view.
  - PR 67: `.github/workflows/windows-installer.yml` runs ruff and pytest
    on Windows, builds `AP.exe` with PyInstaller (`packaging/ap.spec`) and a
    per-user Inno Setup installer (`packaging/ap.iss`, WebView2 check), and
    uploads `AP-Setup-<version>` as the run's artifact (30 days). It runs on
    every PR and push to `main`. It also found a wrong test fixture (the
    "all-dark" stamp page left a white band at the top); fixed, stamp code
    unchanged.
  - The page keeps its own settings (theme, pane widths) in
    `%LOCALAPPDATA%\AP\webview`, per user, outside the repo and the data
    folders.

  **Arko to try** (install `AP-Setup-0.0.1.exe` from the Actions run
  artifact of `main`):
  1. dragging by the empty title bar, and menus opening without moving the
     window;
  2. snapping (drag to an edge, Win+arrows), double-click to maximize;
  3. resizing from the edges (pywebview's frameless window may have no
     resize border; if so, the fallback is `--framed`, made the default
     with one small change);
  4. minimize, maximize, close; theme kept after a restart;
  5. selecting text in the sample PDF; Ctrl+= / Ctrl+− zoom;
  6. any white flash on start in dark mode.

  P1 feedback is fixed (PRs 74, 76; Decisions 42). P2 was built
  meanwhile (below).

- **Next (Arko, November 23, 2026): build the skeleton of P3 onwards.**
  - A new orchestrator session builds as much of P3 to P10 as it can
    without his input:
    - every screen and its Python side, on made-up data;
    - the engine wiring the M1 to M6 modules already provide.
  - It **holds off on major decisions** and on what needs Arko or live
    systems:
    - mapping SAP's entry screens (P5);
    - the batch payment file layout (P6);
    - sending real email (P7);
    - updates against real releases (P9);
    - anything live (P10).
  - It builds the cautious reading, lists it under Decisions as "Claude's
    reading, not confirmed", and asks Arko numbered questions together.
  - Arko tells it changes as he tries the portable beta.
  - **Portable beta:** every push to `main` replaces the rolling
    pre-release "AP Beta" (tag `beta`), downloaded from
    `https://github.com/arko-EMOVIS/ap/releases/download/beta/AP-Beta.exe`.
    Help → Show Demo Data shows the made-up invoices.

- **Skeleton session (November 23).**
  - PR 78: Orion at `77d3c86` (Arko's sidebar wrapping and title bar
    fixes). `update_orion.py` finds `brand.mjs` under `skill/orion`; the
    viewer's page boxes use `data-pdf-page`; no "All Invoices" chip pressed
    at rest (Orion 0070). Checker 0 errors, 0 warnings on every view.
  - Foundation PR (Decisions 43):
    - **Demo mode runs the real Python** on a made-up world
      (`ap.app.demo`): a new folder `%LOCALAPPDATA%\AP\Demo\Demo <date>
      <time>` each time, with its own sandbox (`AP Folders`), PDFs and
      database beside it. The real config and database are never read
      in demo.
    - **One file set per screen:** `src/ap/app/api_<area>.py` (a mixin of
      `Api`), `seed_<NN>_<area>.py`, `ui/app/views/<area>.js`,
      `ui/app/css/<area>.css`, `ui/app/mock/recorded/<area>.js` (made by
      `scripts/make_mock_data.py` from each module's `RECORD`), and
      `tests/test_app_<area>.py`. Shared files are not edited by screen
      builders (`ui/README.md`, "Adding a screen").
  - **P3 editing** (PR 81, Decisions 45): every spreadsheet field
    editable on the invoice page with history and Undo (status, SAP
    numbers, recorder, payment fields and GR stay read-only); lines edited
    as a set, split only when the amounts add up exactly; Void with a
    reason (Recorded/Paid need a confirming tick), Undo Void; Settings →
    Folders (Present/Missing, Show in Explorer, Create Missing Folders,
    never through a link) and Settings → People (the Directory).
    Independent review: 1 must-fix (folders through a link), fixed;
    second pass clean.
  - **P3 Inbox** (PR 86, Decisions 49): each company's `AP Inbox` PDFs
    beside the intake form; suggestions from the PDF text; checks; Add
    Invoice names and moves the PDF to `1 To Record` with Undo; Not an
    Invoice with Undo; "Needs a Look" for a file moved without its
    invoice. Independent review: 2 must-fix (an orphaned PDF while the
    screen said nothing moved; a silent failed roll-back), fixed; second
    pass clean.
  - **P7 Reminders and P8 Metrics** (PR 82, Decisions 46): the chase list
    by person from the database (each person only their lines; GR to the
    PO's receptor), spam guard, manager copy, Test / Draft modes writing
    `.eml` drafts into `AP App/Reminder Drafts/<date>/`; **nothing is
    sent, Outlook is not touched**; the email wording is a marked
    placeholder. Metrics tables with a dated Excel export. Independent
    review: 1 must-fix (the spam guard ignored drafts), fixed.
  - **P4 SAP Data, flags, Match, Overview** (PR 83, Decisions 47):
    `ap.flags` works out the §5 flags per PO/PR and Ready to Record from
    the M2 GR calculation; *Load Today's Exports* recomputes Pending and
    Ready invoices only; the Match page; Overview. Independent review: 3
    must-fix (ways to a wrong Ready), fixed; second pass clean.

- **P2 built (November 22, PRs 69 to 72), on made-up data only.** The
  cloud container has no sandbox; the run on the real Beta tracker is
  Arko's (below). Not done until the counts are equal on his laptop.
  - PR 69, **the store:**
    - `ap.record` holds the shared models (invoice, lines, flags,
      documents, history, imports; Status Pending, Ready to Record,
      Recorded, Paid, Void);
    - `ap.io.store` is the interface; `ap.io.store_sqlite` the SQLite
      store;
    - money is stored as exact text, dates as ISO dates;
    - one history entry per changed field, in the same transaction;
    - triggers refuse every DELETE and any change to the history;
    - numbered migrations, with a backup before migrating a database
      that holds data;
    - daily backup `AP Backup YYYY-MM-DD.sqlite`, checked, renamed into
      place, never overwritten;
    - the database is `%LOCALAPPDATA%\AP\AP.sqlite` (refused inside
      OneDrive, SharePoint, the sandbox or the profile outside
      AppData\Local); backups go to `Automation\AP App\Backups`;
    - `ap db status`, `ap db backup`.
    - Independent review: 3 must-fix problems (a failed save looking
      saved, a half-written backup counting as today's, nested changes),
      fixed; second pass clean.
  - PR 70, **Make AP Spreadsheet** (`ap make-spreadsheet`): a new dated
    workbook in `Automation\AP App\Checkpoints`, in the tracker's
    layout:
    - `APInvoices`, A to AK, dropdown lists, formats;
    - the Status and File Name formulas;
    - Age and Aging Range as Claude's reading (Decisions 41);
    - checked in LibreOffice, not yet in Excel.
  - PR 71, **the tracker import** (`ap import-tracker`): read-only, one
    invoice per row.
    - Status comes from the tracker, checked against its own formula.
    - PDFs are linked by File Name.
    - Whatever cannot be read is flagged, never guessed.
    - A round-trip test (made-up tracker → import → spreadsheet) gives
      back every input column.
    - Independent review: 4 must-fix problems (one PDF on two invoices,
      MISSING INFORMATION matched as a file, Excel dates in ID cells,
      unknown columns dropped), fixed; second pass clean.
  - PR 72, **the Invoices screen and the invoice page** (AP_Design
    §5.3, §5.4):
    - **the register:** views, search, filters, and the table with
      status words and flags; money as the tracker shows it (`$`,
      `CAD$`, `€`, credits in brackets);
    - **the inspector, and the invoice page:** the PDF beside Details
      and History; Notes is the only field that can be changed (Decisions
      41);
    - **the bridge:**
      - one lock, because pywebview calls from several threads;
      - PDFs opened only if they are a regular `.pdf` inside the sandbox
        once links are followed;
      - plain sentences on errors;
    - **packaging:** `rules/` is shipped in the installer
      (`rules_root()`);
    - **the browser mock:** 59 made-up invoices.
    - Orion's checker: 0 errors on every view. A UI consistency check
      against P1 was made and its fixes applied.
    - Independent review of the Python side: 3 must-fix problems
      (concurrent calls, opening non-PDFs or links out of the sandbox,
      errors reaching the page), fixed; second pass clean.
    - **Not yet:** Match, Reminders, Mark Paid, Void, Show in Folder, bulk
      actions, the PDF thumbnail.
    - **To explore with Arko** after he uses it: document tabs or a
      Compare page (Decisions 39).

  **Arko runs on his laptop** (PowerShell in the repo, after `git pull`
  and `.venv\Scripts\python -m pip install -e ".[dev]"`):
  1. `.venv\Scripts\python -m ap import-tracker` (a trial run, writes
     nothing). It reads the Beta copy named in `config\local.toml`
     and the PDFs in the sandbox folders and prints the report.
  2. If the report lists no unknown columns:
     `.venv\Scripts\python -m ap import-tracker --write`. It fills
     `%LOCALAPPDATA%\AP\AP.sqlite` in one step, then prints COUNTS EQUAL
     or COUNTS DIFFER.
  3. `.venv\Scripts\python -m ap db backup`, then
     `.venv\Scripts\python -m ap make-spreadsheet`. Open the new
     workbook in `Automation\AP App\Checkpoints` in Excel.
  4. `.venv\Scripts\python -m ap app`: the Invoices screen shows the
     1,643 invoices; open a few, check the PDF and the History tab.

  **What "counts equal" means:**
  - **Rows:** 1,643 rows read and 1,643 invoices added (nothing
    skipped).
  - **Statuses:** the database's counts equal the tracker's own Status
    column: Paid 1,470, Pending 105, Recorded 38, Ready to Record 30
    (the tracker's "Ready"), Void 0.
  - **PDFs:** about 1,534 linked. The sandbox copy has 1,576 files and
    109 rows had no file when it was made (DATA_PROFILE), so roughly
    109 *PDF Not Found* flags are expected. *Several PDFs Match* and
    *Could Not Read* should be few; each is a row to look at.
  - **The exported spreadsheet:** matches the Beta copy column by column
    (by header, same values in A to AG for every row). IDs typed as
    numbers come back as the same digits stored as text; compare what
    the cells show.
  - **Formulas:** Status and File Name show the same as the tracker's
    once Excel calculates. Age and Aging Range are to be compared and
    corrected (Decisions 41).
  If anything differs, the report names the rows; send Claude the
  printed report, never the files.
- **The engine (AP Agent phase, M1 to M6, November 13 to 17):** built,
  reviewed and on `main` (PRs 1 to 60). It covers:
  - SAP export loaders, PR/PO reading, GR calculation (M2);
  - email collection, checks, naming and filing (M3);
  - vendor folders, sweep, stamping, moves (M4);
  - chase list (M5);
  - the backtest scorecard (M6).

  Its sections below record what was built and decided; the scorecard's
  open questions 1 to 6 (at the end) still matter for the app's rules.
- **Arko's to-dos carried over:**
  - the reminder macro change (drafted November 17, in the sandbox at
    `Automation\Reminder macro update\`) stays his to try while the macro
    is in use;
  - the merged `m2-*` to `m5-*` branches can be deleted on GitHub.
- **Tests:** pass on Arko's laptop as of PR 60. In the Linux cloud
  container, 5 Windows-specific tests fail on `main` (backslash paths,
  case-insensitive folders). Since PR 67, GitHub Actions runs the whole
  suite on Windows on every PR: all pass there.

## History: weekend plan (November 14-15, 2026)

What can be built depends on what Arko has put in the sandbox. Each line
is one piece of work with its own branch and PR; pieces on the same line
of dependency are built in that order, the rest in parallel.

| Piece | Needs from Arko | Can start |
|---|---|---|
| Vendor folder directory (exact / "confirm") | nothing new (AP folder copies are in) | now |
| Moves batch-file generator, log reader | nothing new (design decided, smoke test passed) | now |
| Sweep (folder vs. status) | nothing new (Beta tracker is in) | now |
| Tracker reader (columns by header name) | nothing new | now |
| Review spreadsheet writer (*AP Review.xlsx*) | nothing new | now |
| Stamping and stamp check | OK to read the two "apply SAP number" skills on this laptop | on his OK |
| Export loaders, vendor master, rule matching (M2) | input 2: one day of the four SAP exports | built (see M2 below) |
| AWS split, entity to company | AWS map: the tracker's *AWS PO Tracker* sheet (confirmed). The amount per account comes from the invoice, so the split is built with the read step (M3) | with M3 |
| Collect, triage, read, checks, filing (M3) | input 3: 20-30 sample emails (.msg) | when dropped |
| Chase list (M5) | nothing new (the reminder workbook with its layout and directory is in the sandbox) | now |
| Run loop and report (M5) | all of the above built | last |
| Backtest (M6) | input 7: 150-200 emails and their tracker rows | when dropped |

What only Arko can do, in the order that unblocks the most:

1. Done November 14: the four SAP exports are in `Automation\SAP Exports`.
   For a later run, save that day's four files there (same names with
   the new date); the program takes the newest of each kind.
2. Done November 14: emails (351 in `Automation\00 Inbox`), the AWS
   map (the tracker's *AWS PO Tracker* sheet), the company names, and
   the reminder workbook with its layout and directory.
3. Done November 14: OK to read the two "apply SAP number" skills;
   the backtest answer key is worked out by Claude (Decisions 18).
5. Look at each piece's output on the sandbox when Claude shows it. A
   milestone is only done when he has seen it on real data.
6. Answer the open questions at the end of this file.

Honest limits: the code through M5 fits in a weekend if inputs 2, 3, 5
and 6 arrive on Saturday. The backtest (M6) is paced by how fast the
emails and answer key can be picked and by fixing what it finds; it may
run past the weekend. Stage B (live folders) is a separate decision
after the §6.6 criteria are met.

## Milestones

| | Milestone | State |
|---|---|---|
| M0 | Foundations | Done |
| M1 | Contracts and the safe core | Done (synthetic data only; see below) |
| M2 | Exports and matching | Built; run on the sandbox; seen by Arko |
| M3 | Intake | Done; seen by Arko (Decisions 28, 29) |
| M4 | Review spreadsheet, stamps, moves | Built, reviewed, on `main`. Not yet seen by Arko; the recorded → paid cycle waits for SAP numbers typed into the Beta tracker |
| M5 | Reminders and the run loop | Built, reviewed, on `main`; first real run done. Not yet seen by Arko; the Chase List not yet pasted into the reminder tool |
| M6 | Backtest | Scorecard built, reviewed, on `main` (PR 59); first score: not yet (8 criteria fail, no wrong GR = Yes) |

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

## M2: what was built (November 14, 2026)

PRs 10-15. Run it with `python -m ap match` (read-only; it writes
nothing). No real data is in git; the result below is from the sandbox.

- **Loaders** (`exports.py`, `io/tables.py`, `io/export_files.py`,
  `rules/exports.toml`): the newest file of each kind in `SAP Exports`,
  read-only. Our four companies only, exact duplicates dropped (5 in the
  PO list), amounts as exact cents. A PO line that cannot be read takes
  its whole PO out of the matching. Fresh means all four files saved
  today and no problems; otherwise no GR call is made.
- **Tracker reader and vendor list** (`io/tracker.py`, `vendors.py`):
  reads the Beta tracker read-only, columns by header name; the vendor
  list (supplier ID, names used, companies) and each vendor's past POs
  come from the tracker's own rows.
- **Rule matching** (`match_rules.py`, `rules/matching.toml`): reads the
  PR/PO cell, turns requisitions into POs, checks company, supplier,
  currency and PO status, shares each PO's open GR and funds across the
  open invoices oldest first, and gives Yes / Partial / No / N/A or
  Unclear with reasons in plain words. Only the M1 calculation gives Yes.
- **Exception shortlist** (`match_exceptions.py`, `rules/exception.md`):
  the open POs of the same company and supplier, ranked, and the question
  for Claude. The question files are not written yet (that is the run
  loop); 41 open rows would get one today.
- **Independent review** (a subagent on the orchestrator's model, given
  the code and the plan, three passes, about a million made-up cases
  each): it found one wrong Yes, fixed: on an invoice split over several
  POs the $25 cap was applied per PO instead of per invoice. Also fixed
  from it: PO status as a list of accepted statuses, the funds tolerance
  once per invoice, a requisition converted only in part, an invoice
  without a currency.
- **Result on the sandbox** (Beta tracker of November 13, exports of
  November 14; 135 open rows):
  - 127 rows get the team's GR (97 No, 23 Yes, 7 N/A).
  - 1 row is Yes where the team has No: a goods receipt was posted on
    November 13 and the invoice is $5.32 short, within the tolerance.
    Arko confirmed it is a real Yes (Decisions 16).
  - 7 rows are Unclear or Partial where the team has No or Partial: a
    credit memo; a PO awaiting approval that also belongs to
    another supplier ID; two invoices with several POs; a PO plus a
    requisition not converted yet; a PO with no funds left for the
    invoice (new PO needed).
  - **Wrong GR = Yes: none.**
- **Exact-amount rule** (PR 19, Decisions 16): of three invoices of
  November 5 on one PO with $2,502.50 open, the one for $2,502.50 now
  gets Yes and the other two No, as the team has them (PR 20).
- **Credit memos** (PR 26, Decisions 20): checked against cancellation
  goods receipts. On the sandbox the one open credit memo with a PO
  (a credit of $250.00, no cancellation receipt on its PO) is now No,
  as the team has it: 128 rows agree, 6 are for review, 1 new Yes.
- **Not built in M2, on purpose:** the AWS split (needs the amount per
  account from the invoice: M3); writing question files and forward-only
  updates (run loop, M5); "a service PO without GR documents" (§4.1 #8)
  is not recognised as its own case, such a PO simply has no open GR;
  goods-receipt lines are loaded but the calculation uses the PO list.

## M6: where it stands (November 17, 2026)

`ap score [--write] [--today YYYY-MM-DD] [--list]`. Without
`--write` it prints the summary; with it, a NEW workbook
`Automation\Scoring\Scorecard <date> <time>.xlsx` (Summary, Misses,
Unpaired). The tracker is only read.

- **Answer key** (Decisions 18): the Beta tracker rows received in the
  emails' date range (October 18 to November 13, 2026): 157 rows.
- **The program's side:** the checked invoices, the filing plan and New
  Rows, built on the tracker *as it was before the first email* (1,486
  rows), so a new invoice does not compete with its own team row for
  the goods receipt.
- **Pairing:** by invoice number; then a probable number with the same
  amount; then vendor, amount and date. One team row, one document.
  When an invoice came first as new and again later in a reminder, the
  first arrival is paired and the later copy is listed. Ambiguous
  groups are listed and not scored.
- **Verdicts per field:** right, flagged (wrong or missing but a flag
  put it before a person; codes per field in `rules/scorecard.toml`),
  wrong, missing. Every miss has a first-guess cause (program wrong,
  Claude wrong, answer key wrong, rule unclear) Arko can overwrite.
- **Read unaided:** 4 pairs saw their own team row among the vendor
  examples (3 Cole Schotz, 1 VLP); their read fields are not scored.

**First score** (exports of November 14; workbook `Scorecard
2026-11-17 0938.xlsx`): 350 emails, 174 documents, 100 team rows
paired, 1 ambiguous (CASI-11995: two team rows, rows 79 and 648).

| Criterion (§6.6) | Result |
|---|---|
| Company, Vendor ID, Invoice #, Currency, Sign: 100% right or flagged | pass (invoice number 96 of 96 right) |
| Amount: 100% right or flagged | **fail**: 1 of 96 (Batteries Plus P95666286: team 82.80, invoice 802.76; 82.80 is its tax) |
| Vendor name 80%, Invoice date 97%, Tax 93%, PR/PO 42%, File name 67%, GR 98% (40 of 41) right | **fail** (98% needed) |
| GST, QST | pass |
| No wrong GR = Yes | pass (41 scored) |
| Every invoice found and paired | **fail**: 13 team rows an email mentions but no document; 6 new invoices with no team row (not entered yet?) |
| Every email accounted for | pass (350) |
| PR → PO, stamps, Moves | not measured (no SAP numbers typed yet) |

What the misses say (details on the Misses sheet):
- **PR/PO** (37 missing, 8 wrong): the program writes "No" when the
  invoice prints no PO or only a requisition the team writes as
  "PR 2000…"; 8 times it took the PO printed on the invoice where the
  team used a newer one (AceApplications 5787: printed 4500921521, team
  4500943389).
- **Vendor name / ID** (19 / 18 flagged, none wrong): the printed name
  differs from the team's spelling (SICK Ltd. = Sick Sensor
  Intelligence, Commercial Design Services = CDS). All flagged, so safe;
  short names learned would make them right.
- **File name** (18 wrong): follows the vendor name, or keeps the
  printed dashes (ASAP 6695-7777 vs 66957777).
- **Tax** (7 wrong): the team typed 0 where the invoice prints US sales
  tax (Lumen 257.95, CDS 314.72, FedEx 1.30).
- **Invoice date** (3 wrong): AceApplications 5793 and Cornerstone
  printed November 2, team November 1.
- **GR** (1): AWS 2884258973, team Partial, program No.
- **Unpaired team rows:** 42 no email in the sample mentions (their
  emails are not in the sample); 13 are mentioned, 9 of them only in
  AP's own chase mails ("Invoices Awaiting Goods Receipt").
- **Reviews** (top model, two passes): found ways to a wrong pass (a
  wrong GR = Yes hidden when the team's GR is blank or the pair was set
  aside; unpaired invoices counting toward nothing; Claude's notes text
  deciding whether GR was checked; a hold hiding a wrong amount); all
  fixed with tests.

## M5: where it stands (November 16, 2026)

`ap run [--write] [--today YYYY-MM-DD]` does a whole run: collect,
triage and read (it stops when question files wait for answers: answer
them as in "Answering question files" below, then run again), checks,
sweep, filing, stamp, moves, folders, exception questions, the review
workbook, and a report (saved with `--write` in `_agent\reports`).
Without `--write` it copies, stamps and moves nothing and makes no
workbook. Also `ap exceptions` on its own.

| Piece | PR | On the sandbox |
|---|---|---|
| Exception questions (§4.1 #8) | 52, rules fix 53 | 40 questions; Sonnet answered all: 23 suggest a PO, 17 "cannot tell", 5 rows had no open PO to suggest from. The first round had 17 rejected (a PO named only in the reasons): the rules text now says how to fill `allocations` |
| Chase List (§6.7) | 54 | 72 invoices due a reminder |
| Run loop and report (§4.1 #16) | 54 | first real run (November 16, exports of Nov 14): 174 invoices checked, 1 PDF copied (ADP 734497468, 1280), 85 New Rows, 3 Updates, 72 chase rows, 112 For You items; workbook `AP Review 2026-11-16 1744.xlsx` |

- **Chase List.** Pending rows only, due when the Follow-Up Date is blank
  or 2+ days old. Owner: Requestor for Missing PO, PR not yet a PO, New
  PO needed; the PO's receiver (Receptor in the PO list) for Missing GR
  and GR Partial; "Check" when there is no single owner, for a credit
  memo, and for anything that could not be checked against today's SAP.
  Rows the calculation already says are received are not chased. One
  plain sentence of what to do, with the amount and PO. The paste
  columns are read from the reminder workbook's own table header
  (`tblReminders`, read-only), then Owner, Owner is, Missing, What to
  do, Days waiting, 30+ days, Tracker row.
- **One writer at a time.** Every command that can write takes an OS
  lock on `_agent\run.lock` (created once, never deleted; Windows lets
  go of it when the program ends, even on Ctrl-C or a crash). A second
  writer is refused with a plain message. `_agent\runs.jsonl` records
  each run's start and end.
- **Reviews.** First pass: the old lock could be lost or wedged, a
  credit memo and unchecked requisitions were chased wrongly, the paste
  block shifted if the table did not start with Skip; fixed. Second
  pass on the lock: closed; found other commands writing the ledger
  without the lock; fixed and checked by hand.
- **Known limits.** The checks are worked out three times in one run
  (slow, about 2-3 minutes in all, but correct). The lock does not reach
  across two laptops on the same OneDrive folder. Exception questions
  cover tracker rows only, not new invoices.

## M4: where it stands (November 16, 2026)

Shared models first (PR 43: `review_items.ForYouItem`, `vendor_folders.FolderMatch` /
`FolderDirectory`, `stamp.StampInfo`), then five pieces built side by side.

| Piece | State | On the sandbox |
|---|---|---|
| Vendor short names (Decisions 29) | merged, PR 44 | 41 pairs learned ("Amazon Web Services, Inc." = AWS, "A.S.N. INC." = Alliance Solutions Network, ...); 15 invoices use one; "vendor not known" 34 → 19 |
| Vendor folder directory (§12.1 #6) | merged, PR 45 | vendors: 159 exact, 35 history, 6 confirm, 7 none |
| Sweep (§4.1 #14) | merged, PR 45 | 1,509 of 1,535 PDFs in place; 33 findings (below) |
| Moves batch files (§6.3) | merged, PR 46 | nothing to move yet: no row has an SAP Doc # |
| Stamping (§4.1 #10-12) | merged, PR 49 | nothing to stamp yet: no row has an SAP Doc # |
| Review spreadsheet (§6.4) | merged, PR 48 | written: 85 new rows (all GR No: their receipts are already used in SAP), 3 updates, 3 variances, 38 For You |

Commands: `ap folders` (`--list`, `--approve KEY [--folder NAME]`),
`ap sweep` (`--list`), `ap stamp` (`--write`, `--list`),
`ap moves` (`--write`, `--list`), `ap review` (`--write`,
`--today`). Order of a run: checks / file, stamp, moves, sweep, review.

- **Vendor short names.** `_agent\vendor_aliases.jsonl`, added to by
  `ap checks` only. A pair is learned only when exactly one tracker
  row has the same invoice number, date and amount; one printed name
  for two suppliers is not used and is reported. In the backtest a pair
  helps only emails after the teaching row's Date Received. A line
  `{"strike": "<name>"}` takes a pair out for good. To look at: "Regus"
  was learned as *Regus CTIO*; *Scopes Facility Services* is one
  supplier that the team writes as *Building Maintenance (Metro)* or
  *(Tampa)*.
- **Folder directory.** exact = a folder named as the vendor's most
  used spelling, the only one, and its paid history agrees; history =
  2 or more paid invoices in one `<vendor>\<YYYY>\<month>` folder;
  otherwise "confirm" (Arko approves once) or none. Approvals in
  `_agent\vendor_folders.jsonl`; only the latest per vendor counts.
- **Sweep findings worth Arko's eye:** 10 rows of 1280 are Recorded but
  their PDFs already sit in vendor folders (one Home Depot invoice is
  under *Visa*): is that how card-paid 1280 invoices are filed? 8 PDFs
  in Not Recorded have no row: the 8 copies filed in M3.
- **Moves.** One NEW batch file per run and company, `Moves - <code>
  <YYYY-MM-DD HHMM>Z.bat` (UTC) in its AP folder. It only moves; never
  overwrites, deletes or creates a vendor folder (year/month yes); it
  refuses outside its own company folder, when renamed, when a newer
  one sits beside it, or when more than 3 days old; it skips a file
  whose size or time changed since the plan. The robocopy fallback of
  the smoke test is gone (review: it could leave a copy or overwrite);
  `\\?\` paths handle the long names.
- **Stamping.** Plain text "SAP 5500…" and a "SAP" line under it in the
  top-left of page 1 (position from Arko's skills; Helvetica 12),
  added as an incremental revision so the original bytes stay intact;
  the untouched original is also kept in `_agent\stamp_backups`. Then
  checked: same pages, nothing else changed, the stamp visible and
  readable. A PDF with a stamp in a comment, an SAP number elsewhere on
  page 1, a signature, or damage is not stamped: it goes to For You.
- **Review spreadsheet.** One NEW file per run, `AP Review <date>
  <time>.xlsx`, next to the configured path. New Rows follow the
  tracker's own header order up to "Age"; Recorder, Date Recorded,
  Paid By, Payment Date, Reviewed By, the SAP numbers and Requestor are
  always empty. A new invoice gets GR = Yes only when it is alone on
  its PO (no other unrecorded tracker row or new invoice touches it)
  and no check stopped it; otherwise No with the reason. Updates come
  from the tracker rows alone, forward only. GR Variance is blank when
  nothing at all is received on the PO.
- **Reviews** (independent, on the top model). Folders, sweep, moves:
  first pass found a mistyped vendor spelling could pick another
  vendor's folder, and the robocopy fallback; second pass confirmed
  closed. Stamping: first pass found no way to lose an original but
  stamps it could not see (second, different stamp), stamps hidden
  under a white box, and the full rewrite dropping a password and old
  revisions; fixed with the incremental save. Review spreadsheet: first
  pass found two wrong GR = Yes (a new invoice taking a receipt a
  tracker row counts on; a stopped invoice); the second found more
  ways round the fix, so the stricter "alone on its PO" rule replaced
  it.

## M3: contracts and build order (November 15, 2026)

What the inbox looks like is in `DATA_PROFILE.md`, "Inbox emails". In
short: of 351 emails only about 100 are plain vendor invoices; 137 are
internal (goods-receipt forwards, the team's own chase mails,
conversations); the same invoice PDF often arrives in several emails;
one PDF in six has pages without text.

**Contracts (settled; later pieces build on them).**

- **Mail interface** (`io/mail.py`): a `MailSource` lists emails and
  reads one as a `RawMail` (sender, To, CC, time, subject, text,
  attachments, attached emails). `MsgFolderSource` reads `.msg` files,
  read-only; production supplies one over Graph.
- **Collected email** (`collect.py`): the email's key is its internet
  Message-ID (not the file name). Inline signature images are dropped
  by Outlook's `hidden` flag. An attached email is opened and its
  attachments listed with the email's own. Each attachment gets a
  label that is unique in its email (names repeat), a kind (PDF, image,
  spreadsheet, other), its fingerprint (sha256) and, for a PDF, the
  page count, how many pages have no text, and whether it is the SAP
  goods-receipt form.
- **Three units, three keys.** An *email* is known by its Message-ID.
  A *document* is one distinct PDF, known by its fingerprint: the same
  PDF in five emails is one document. An *invoice* is known by company,
  supplier ID and normalised invoice number.
- **Normalised invoice number** (for duplicates and "already posted"):
  upper case, letters and digits only, leading zeros dropped. Equal
  after that = the same number. One being the tail of the other, six
  characters or more (INV-2025-142844-555726 and 142844-555726) = a
  probable match, only ever a flag.
- **Triage answer** (`answers.py`): three new email types, *goods
  receipt*, *reminder* and *AP's own outgoing mail*. An invoice to
  read can come with an invoice, credit memo, statement, reminder or
  goods-receipt email; never with AP's own mail. Attachments are named
  by their label.
- **Read answer** (`answers.py`): new fields *account number* (the
  customer account printed on the invoice) and *charges per account*
  (only when the invoice itself splits its total by account: the AWS
  payer invoice). Claude reads them; the code looks up the PO in the
  tracker's *AWS PO Tracker* sheet and checks the parts add up.
- **Rules** (`rules/intake.toml`): the internal domains, the Outlook
  items that are not mail, how deep attached emails are opened, where
  the email text is cut for triage, attachment kinds, and the phrases
  that identify the goods-receipt form. To come with their pieces:
  `rules/triage.md`, `rules/read.md` (the rules text sent with each
  question).
- **State in `_agent`** (piece 2): `documents\<fingerprint>.pdf`, each
  distinct PDF once, created and never overwritten; `emails\<key>.json`,
  what was collected without the file contents; one ledger entry per
  email, so an email is never taken twice. The inbox itself is only
  read.
- **Goods-receipt form** (Decisions 17): recognised by the code from
  the PDF's text, and read by the code (receipt number and date, PO,
  supplier ID, lines, total to invoice, currency): the layout is
  fixed. It is evidence of which invoice a receipt is for (the invoice
  travels in the same email in 32 of 35) and an early sign of a GR. It
  never sets GR = Yes.
- **"Already posted" check** (Decisions 22): a loader for the Vendor
  Items exports (optional, not part of the "exports are fresh" test).
  Same company, supplier ID and normalised invoice number with the
  same amount in document currency = a flag on For You with the SAP
  document number, posting date and clearing date. Same number with
  another amount, or a probable number match with the same amount = a
  weaker flag. No match = nothing is said. SAP's Reference is cut at
  16 characters, so the number in the Text column is compared too,
  and a cut-off Reference is only a probable match (Decisions 24).
- **PDFs without text:** Claude reads the page image when it answers
  the read question (no OCR step in the program). The check "the
  invoice number appears in the PDF text" cannot run on such a page:
  the row is flagged and its confidence lowered.

**Build order.** Each piece is its own branch, tests and PR, in a
fresh session. Pieces 2b, 5a and 5b touch files of their own and can
be built beside the others.

| | Piece | What it does | Review |
|---|---|---|---|
| 1 | Collect | Reads the emails and attachments, read-only; `ap collect` prints what is there | built (below) |
| 2a | Keep what was collected | Writes documents, email records and ledger entries into `_agent`; a rerun adds only what is new | file safety |
| 2b | Goods-receipt form reader | PO, receipt number, lines and total from the form's text | arithmetic (lines add up to the total) |
| 3 | Triage | Code settles what needs no question (not mail, the same email again); question files with `rules/triage.md`; answered by a Haiku subagent; run on all 351 | none (no arithmetic, no files moved) |
| 4 | Read | One question per new document, with the email and the vendor's last three rows; `rules/read.md`; answered by a Sonnet subagent | none |
| 5a | Vendor Items loader and "already posted" | as above | arithmetic |
| 5b | AWS map reader | account to PO from the *AWS PO Tracker* sheet | none |
| 5c | Checks (§4.1 #4) | totals add up, credit-memo sign, dates, billed entity to company, vendor to supplier ID, duplicates (file, number, vendor + amount + near date), remit-to against the vendor's last invoice, sender domain, AWS charges to POs | arithmetic |
| 6 | Name and file | The house file name; the PDF is created in the company's *Not Recorded In SAP* in the sandbox, never overwriting, in the ledger | file safety |

M3 is done when the 351 emails run end to end, every email is
accounted for, and Arko has seen the result.

## M3: where it stands (November 15, 2026, evening)

Commands, in the order of a run: `ap collect --keep`, `ap
triage`, `ap read`, `ap checks`, `ap file` (a trial run;
`--write` copies); and, on its own, `ap posted`.

| Piece | State | Result on the sandbox |
|---|---|---|
| 1 Collect | built (PR 29) | 351 emails read |
| 2a Keep | built (PR 31) | 350 email records and 345 PDFs in `_agent`; 1 email was saved twice; nothing blocked |
| 2b Goods-receipt form | built (PR 33) | 40 of 40 forms read; all agree with Material Documents on PO, date and amount |
| 3 Triage | built (PR 31) | 348 questions, all answered by Haiku, none rejected (below) |
| 4 Read | built (PR 35) | 174 questions, all answered by Sonnet, none rejected (below) |
| 5a Already posted | built (PR 34, command PR 36) | 1 open row is posted in SAP (row 79); 1,429 of 1,505 closed rows found, 62 probable, 14 not found |
| 5b AWS map | built (PR 32) | 18 accounts: 11 with a PO, 2 with a requisition only, 5 with nothing |
| 5c Checks | built (PR 38) | 174 checked: 84 new, 67 already in the tracker, 3 the same invoice in another PDF, 20 held for a person (below) |
| 6 Name and file | built (PRs 40, 41) | 88 new invoices: 8 copied into *Not Recorded*, 80 already held by the team; 7 of the 88 are stopped by a check and listed for review (below) |

**Piece 6, name and file: built (November 15, PR 40).** `filing.py`
(a pure plan, then the copying), `ap file` (trial run) and
`ap file --write`.

- **What it does.** For each invoice with status "new" it builds the
  house file name (`naming.py`) and copies the stored PDF
  (`_agent\documents`) into that company's *Not Recorded In SAP*
  folder. Known, repeat and hold invoices give no file. An invoice a
  check has stopped is filed like any other and listed for review
  (Arko, Decisions 28). It only ever
  creates a new file: no overwrite, no delete, no move, no new folder.
  Each copy is in the ledger before and after and is compared with the
  stored PDF once written.
- **The sandbox already holds these invoices** (it is a copy of the
  live folders), never as the same file: the team's PDFs differ in
  content from the emailed ones. So "already there" is told by name:
  1. a file of the same name in the target folder with the same
     content: already filed; with other content: left alone, reported;
  2. the same name anywhere else in the four companies' AP folders
     (Awaiting Payment, a vendor's folder, another company): not
     copied, reported with the place;
  3. another name for the same invoice (same invoice number with the
     same date and amount; or the same number with one of the two and
     the same first word of the vendor): not copied, reported as
     "probably there".
- **Result on the sandbox** (174 documents; 88 new now that the PO
  decides the company, 16 held):
  - 8 copied: Staples 7011994114, Cologix 1792052, AceApplications
    5793, Sofina SOF-IMO 26-007, CDW Direct AL7RF5T, Microsoft Canada
    G198081757, A.S.N. CASI-12186, and Checkr 2656203 (stopped by a
    check; copied in a second run after Decisions 28). Checked after
    each run: the new files equal their stored PDFs, no other file
    changed or gone; a rerun copied nothing.
  - 35 left alone: the team's file of exactly that name is in the same
    *Not Recorded* folder.
  - 18 the same name elsewhere: in *Awaiting Payment*, in a vendor's
    folder, and 1 in another company (CDW Direct AL5BP1W: the program
    says 1279, the team filed it in 1391).
  - 27 probably there under the team's spelling (AWS for Amazon Web
    Services, Inc.; Alliance Solutions Network for A.S.N. INC.; ASAP
    66957777 for 6695-7777). Some differ in more than spelling: Osnet
    INV-28840-3024191 (invoice date October 6 read, October 20 in the
    team's name), Batteries Plus P95666286 (802.76 read, 82.80 in the
    team's name), Present 227176 and 227870 ($ read, CAD$ in the
    team's name). To look at in the backtest.
  - 7 of the 88 are stopped by a check and listed for review: 5 AWS
    invoices with accounts that have no PO in the map and SICK
    6020095384 (all six probably there already), and Checkr 2656203
    (copied). Checkr is not in the folders or the tracker because it
    was paid by Amex, kept as a receipt elsewhere and taken off the
    spreadsheet (Arko).
- **The PO's company decides** (Decisions 26, built here): a PO
  printed on the invoice (10 digits starting 45) that is in SAP's PO
  list sets the company. 4 invoices that were held for "company cannot
  be told" now have one. A PO of another supplier does not decide
  (flag); POs in two companies stop the invoice; a bill-to naming
  another group company still stops it.
- **Independent review** (one pass, made-up files): no file-safety
  fault (nothing overwritten, lost, written outside, or reported as
  filed when it was not). Found and fixed, each with a test: a missing
  AP folder silently switched off the look for the team's copies (now
  `--write` refuses); with the PO list unreadable it would have filed
  by the bill-to's company (now refuses); a name once refused was tied
  to the PDF for good; "probably there" missed a number written
  shorter and withheld on a number shared by two vendors; a number
  made only of invisible
  characters gave a name; the file store could create a folder; a
  cut-off copy was reported as somebody else's file.
- **Known limits.**
  - A run killed in the middle of writing a PDF leaves a cut-off file.
    The program never deletes: the next run reports it and a person
    removes it; then it is copied.
  - Files under a link or junction inside an AP folder are not seen.
  - Two runs at the same moment are not protected against (the ledger
    takes no lock until production).
  - The trial run writes nothing to the AP folders, but like `checks`
    it may write missing question files into `_agent`.
  - The 8 copies stay in the sandbox *Not Recorded* folders. Their
    tracker rows are older than the copies, so the sweep (M4) will see
    them as extra files there.

**Piece 5c, the checks: built (November 15, PR 38).** `check.py` (one
pure function per check), `check_run.py`, `rules/checks.toml`, command
`ap checks` (`--list`). It reads only; nothing is written.

- **What comes out, per invoice document** (`CheckedInvoice`): company,
  supplier ID, the tracker's spelling of the vendor, number, date,
  currency, signed amount and taxes, the AWS POs when the map gives
  them, a list of flags, a confidence and a status: **new**, **known**
  (its number is already in the tracker; no second row), **repeat**
  (the same invoice in another PDF of this run), **hold** (company,
  vendor, number, date or amount is missing: it cannot be named).
- **Flags have three weights.** A *note* says where a value came from
  and lowers nothing. A *flag* lowers the confidence to medium at most.
  A *stop* makes it low. Every weight and every word list is in
  `rules/checks.toml`.
- **History "as of the email"** (the sandbox default): the tracker and
  SAP already hold these invoices, so only tracker rows received
  before the email's date and SAP items posted before it count as
  history. Otherwise every invoice would be its own duplicate. In
  production the switch is off (`as_of_email=False`).
- **Result on the sandbox** (174 documents): confidence high 18,
  medium 60, low 96 (67 of the low are simply "already in the
  tracker"). Company agrees with the invoice's own tracker row for 131
  of 138 that have one; the 7 that differ are all flagged (A-LIGN and
  CDW Direct billed to the 1279 name but booked in 1391; Computacenter
  booked in 1280).
  - Stops: already in the tracker 67 (9 of them also posted in SAP
    before the email); company cannot be told 19; AWS accounts without
    a PO in the map 7 (all the AWS invoices that are not repeats);
    another vendor's name found in the PDF 5 (Checkr / Rippling, SICK /
    Lumin8, IBM España / AMS x3); billed to a group company that is
    not ours 4 (IBM España x3, Solarwinds).
  - Flags: vendor not known 34 (29 printed names have no tracker
    spelling at all: an alias list is needed, Open questions); vendor
    in several companies 23; currency not printed and not in the
    history 16; scans whose number cannot be checked 16; same amount
    and date under another number 11 (AceApplications' weekly batch,
    IBM's three of 198,056.01); bank-change wording 5 (all Motion
    Recruitment); remit-to differs from the vendor's last 4.
  - The invoice number was found in the PDF text of every text PDF;
    one total was not (TEAMFlorida 10962, 2,500.00).
- **Independent review** (one pass, made-up data): no arithmetic fault
  and no crash. Found and fixed, each with a test: an AWS credit memo
  printed without a minus got plus amounts per PO; a credit memo with
  an invoice's number and amount counted as a copy; a bill-to that
  only starts like one of our names was taken as ours ("Emovis
  Operations Ireland"); the same invoice under another vendor spelling
  raised nothing; the "number is in the PDF" test passed by accident
  on short numbers and on pieces of other numbers; legal-form words
  were dropped anywhere in a vendor name; free text from the invoice
  could reach a flag text.
- **Known limits.**
  - The as-of date is the date in the email's own timestamp (the
    sandbox emails carry local time). In production Graph gives UTC:
    convert to local time first, or an evening email is dated a day
    late.
  - "Totals add up" can only compare the taxes with the total: the
    read answer has no subtotal and no lines.
  - Remit-to and sender domain have no history but the program's own
    earlier documents, so the first invoice of each vendor is only a
    note ("first seen").
  - A vendor whose printed name has no spelling in the tracker is "not
    known", even when the tracker has the vendor under a short name
    (AWS, A.S.N.). Then the company falls back on the bill-to name.
  - When the tracker's short name is only part of the printed name
    ("A-LIGN" in "A-LIGN Compliance and Security, Inc.") the vendor is
    taken with a flag (34 documents): safe, but it keeps those at
    medium confidence.
  - The GST test fires wrongly if Tax also holds the GST (an extra
    flag only). QST without GST is not tested.

**Triage result** (Haiku, rules text `rules/triage.md`; 254 high, 89
medium, 5 low confidence): invoice 99, other 104, goods receipt 38,
reminder 38, statement 19, AP's own mail 17, portal link 16, remittance
15, credit memo 2; 2 not mail. 182 invoice attachments, 174 different
PDFs. One flag: a photo of a breakfast receipt named as an invoice.
Not yet compared with the tracker (that is the backtest, M6).

**Read result** (Sonnet, rules text `rules/read.md`): 2 credit memos,
the rest invoices; on vendor, number, date, total and currency 142
documents have high confidence throughout, 31 have a medium, none a
low. A first look against the tracker by a scratch script, not the
scorecard (173 answers): **157 have a tracker row with the same
invoice number, amount and invoice date**; 3 the same number and
amount with another date; 2 the same number with another amount; 11
have no row under that number (an invoice for a group company abroad,
invoices of November 9 and 10 not entered yet, a PDF that holds
several invoices, and others to look at in the backtest).
Seen by the readers, for the checks to catch: the same AWS invoice in
two different PDFs; one PDF with two invoices and one that is a
summary of 14; an invoice billed to a group company that is not one of
our four; "updated banking info" printed on a recruiter's invoices
(remit-to check); a receipt number used as the invoice number.
When a reminder or chase mail is the first email that carries a PDF,
the invoice's own tracker row can be among the vendor examples (it was
received before that email): harmless in production, but the backtest
must not count those as read unaided.

**What changed against the contracts above.**

- An email record is `emails\<record id>.json`, where the record id is
  the email's key plus a short fingerprint of its attachments (the same
  Message-ID with other attachments is its own record).
- The ledger saying "done" is not trusted on its own: each kept PDF and
  record is looked at on every run. A file that is gone or damaged
  blocks that email and is reported; the program does not put it back
  (it never overwrites), a person does.
- A triage question holds the email, each PDF's first-page text (1,500
  characters) and attaches up to 6 scanned PDFs. A read question holds
  the PDF, the earliest email that carried it, and up to 3 earlier
  tracker rows of the vendor when exactly one known vendor name is in
  the PDF's text (120 of 174). Only rows received before the email's
  date are shown, so the invoice's own row is never its example.
- "Already posted": a number that only appears in SAP's Text next to a
  different Reference is "probable", not "posted" (40 closed rows:
  mostly a PO number or a date typed into Reference). An invoice posted
  and reversed is "probable". Claude's reading, not confirmed; both
  kinds go to For You either way.
- AWS map: a PO must be 10 digits starting 45; a zero charge on an
  account that is not in the map is allowed with a note (Claude's
  reading, not confirmed); a charge with money on such an account is
  Unclear.
- Goods-receipt form: numbers in US or Quebec style with exactly two
  decimals; a quantity printed with three decimals would be refused
  (none of the 40 has one).

**Independent reviews.** Keep (file safety, two passes): found an email
called kept while its PDF was not on disk, a ledger conflict that could
stop every later run, one odd email stopping the run; fixed; the second
pass (kill at each of 27 writes, 300 random sequences) found no
violation. Form reader, posted check, AWS map (arithmetic, one pass):
found two ways to a wrong "posted" (a reversed invoice; a number
somewhere in another item's Text), look-alike digits and a swallowed
row in the form reader, a PO cell of any length in the AWS map; fixed
by the builders with a test for each.

**Answering question files** (how this session did it; no code).

- Split the unanswered `<task>-*.question.json` files into lists of
  about 15 (triage) and hand each list to one subagent on the model
  production will use (Haiku for triage, Sonnet for read), with Read
  and Write only. The brief: follow only the question's `task`,
  `notice`, `rules` and `answer_format`; write
  `_agent\answers\<id>.answer.json` once; change nothing else.
- Then run `ap triage` / `ap read`: it validates every
  answer and names the retry file for a rejected one.
- Seen: one answerer wrote an answer file twice with the same content,
  one corrected its own file in place. The program cannot stop a
  subagent's Write tool from doing that; in production the answer
  comes from the API, not a file.

**Known limits, for the next pieces.**

- An invoice PDF that is encrypted or damaged is flagged by read, not
  by triage.
- The read question changes (and is asked again) if the vendor's
  earlier tracker rows are edited later.
- `collect --keep` reads every `.msg` on every run (about 3 minutes
  for 351); only the writing is skipped.
- Not opened: an attached `.eml`, a signed attached email. None in the
  inbox.

**Piece 1, collect: built (November 15, PR 29).**

- `ap collect` (add `--list` for one line per email) reads the
  inbox and prints counts; it writes nothing. `io/mail.py`, `io/pdf.py`,
  `collect.py`, `rules/intake.toml`.
- **Result on the sandbox inbox** (about 3 minutes): 351 emails
  found, 351 read, none unreadable; 1 is the same email saved twice,
  2 are not mail. 135 internal senders, 214 external. 406 real
  attachments (383 PDFs, 12 spreadsheets, 11 photos); 740 signature
  images dropped; 12 emails hold an attached email. The 383 PDFs are
  345 different files: 40 SAP goods-receipt forms, 17 with no text on
  any page, 36 with some pages without text, none encrypted or
  damaged; 37 arrive in more than one email.
- Fixed while checking the build: a file name with `..` in it (a
  subject ending "...") would have stopped the run; an attached email
  too deep to open is now listed as an empty attachment, not skipped.
- **Independent review** (one pass, with made-up `.msg` files built
  by the mail library's own writer): nothing in the code can write,
  move or delete. Found and fixed: a sender whose display name has a
  comma ("Last, First") lost its address and counted as external; a
  PDF that Outlook marks hidden was dropped with the signature images
  (now kept, with a note); a tiny text file named `.msg` made the
  mail library open the file it named (now refused before the library
  sees it); the same Message-ID with different attachments counted as
  a repeat (now kept, with a note); attachment names with spaces
  around them did not match answers. The real inbox gives the same
  numbers after the fixes.
- **Known limits, for the next pieces:**
  - The tests feed made-up emails in the library's shape, not real
    `.msg` files. The review showed the library can write `.msg`
    files, so piece 2a should add a few made-up ones built that way.
  - Which of two copies of one email is "the first" can change when a
    new file arrives; the key does not. Piece 2a's ledger works by
    key.
  - Not opened: an attached `.eml`, a signed attached email (listed as
    an attachment, with a note when it cannot be opened). None in the
    inbox.
  - One attachment the library cannot read at all makes its whole
    email "could not be read" (it is listed, not lost).
  - Files in the inbox that are not `.msg` (a loose PDF) and files in
    subfolders are not listed. Piece 2a should report them.
  - All PDFs of a run are held in memory (fine for 351 emails; piece
    2a writes each as it goes).
  - A PDF that merges an invoice with the goods-receipt form counts
    as a form; "internal" rests on the From line and proves nothing
    about where a mail came from.
  - For the checks (5c): charges per account may be negative or
    zero, and must add up to the total; the page number is not
    checked against the page count yet.

## Inputs from Arko

Numbers refer to the table in `history/HANDOFF_agent_M0-M6.md`. Checked in the sandbox on
November 13, 2026.

| # | Input | Received |
|---|---|---|
| 1 | Tracker copy | Yes: `1391 - Emovis US, Inc\Accounts Payable\2026 Accounts Payable.xlsx`, plus the Beta tracker made from it (see below) |
| 2 | SAP exports | Yes (November 14): four files, all with a currency column, in `Automation\SAP Exports`. The PO list of 15:07 has two new columns, both empty (a deleted PO just does not show: Decisions 18) |
| 3 | Sample emails | Yes (November 14): 351 `.msg` files in `Automation\00 Inbox`, October 18 to November 13; profiled November 15 (`DATA_PROFILE.md`, "Inbox emails") |
| 4 | AP folder copies | Yes: all four companies, three folders each, 1,576 files |
| 5 | Stamping code, reminder macro and layout | Macro and paste layout: yes (November 14), `AP Reminder Emails.xlsm` next to the trackers in the sandbox, profiled in `DATA_PROFILE.md`. Stamping: the two "apply SAP number" skills are installed on this laptop, not read yet (needs Arko's OK) |
| 6 | Entity map, AWS map, email directory | AWS map: the tracker's *AWS PO Tracker* sheet (Arko, November 14). Entity map: the four company names (Decisions 14); bill-to patterns to be found from history in M3. Email directory: yes, the reminder workbook's Directory sheet (stays out of git) |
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

13. (Nov 14, 2026) **M2 rules. Confirmed by Arko** unless marked.
    - PR/PO cell: 10 digits starting 45 is a PO; `PR` / `Minor PR` plus
      10 digits starting 20 is a requisition; `/`, `,` and ` - `
      separate; `N/A` = no PO needed; `No` or empty = none yet. Anything
      else is not guessed: Unclear, For You.
    - Oldest first on a shared PO uses the Invoice Date ("generally").
      Then Date Received, then invoice number, only to fix the order in
      which the GR is offered.
    - 1320: GST and QST come off; a foreign vendor's tax is typed in Tax
      and stays in. People make mistakes there, so the read step (M3)
      checks the tax against the PDF.
    - Several POs on one invoice: the amount per PO comes from the
      invoice lines (the labor vendor Dina and Ramona share), is known
      (AWS), or follows the project. A nearly used-up PO can take its
      last few hundred dollars and a continuation PO the rest. Without
      amounts per PO the code makes no GR call.
    - Open GR: Arko sees it as Amount to invoice minus Amount to deliver.
      The code takes the lower of that and Delivered minus Invoiced.
    - New PO needed: the invoice needs more than is left to invoice on
      the PO (the lower of ordered minus invoiced and Amount to invoice,
      after older open invoices) by more than the tolerance, counted once
      per invoice. Such a PO never gives Yes.
    - **Claude's reading, not confirmed:** invoices of the same date (or
      with no date) on one PO whose open GR cannot cover them all get no
      Yes; all of them are Unclear (found on the sandbox: three invoices
      of one day, the goods receipt equal to the third).
    - **Claude's reading, not confirmed:** an open GR no bigger than the
      invoice's tolerance (a leftover of cents) is No, not Partial.
    - **Claude's reading, not confirmed:** a PO whose status is not
      Approved or Without release strategy (today: Hold, Awaiting
      Aproval) is Unclear. A PO for another supplier ID than the row's
      Vendor ID, a blank Vendor ID, another company or another currency:
      Unclear. A PO missing from the PO list: Unclear.
    - **Claude's reading, not confirmed:** an older invoice takes the
      open GR before a younger one even when the older one is only
      Partial; an invoice with several POs and no amounts holds back its
      full amount on each of them.
    - No PO yet, or a requisition that is not a PO yet: GR = No. Stale
      exports: no GR call at all.
14. (Nov 14, 2026) **Company names** (Arko): 1279 Emovis Technologies
    US, 1391 Emovis US, 1320 Emovis Technologies Quebec, 1280 Emovis
    Operations NA. An invoice can be billed to one name and still belong
    to another company because of the project; M3 looks for these
    patterns in the tracker history and never decides on the bill-to
    name alone.
15. (Nov 14, 2026) Arko can add columns to each SAP export and save
    presets. Claude's wish list is under Open questions.

16. (Nov 14, 2026) **Arko on the M2 result.**
    - CNP Agro 042-2023: the Yes is right; the tracker was not updated
      yet. The $5.32 comes from SAP rounding: the PO line has quantity 1
      with the whole amount as unit price, and a goods receipt can only
      be entered as a quantity to three decimals. The team debits the
      variance in SAP to the same expense account. Such a receipt counts
      as the GR for the invoice and matches automatically (this is what
      the tolerance does).
    - Same-date invoices on one PO: when the open GR cannot cover them
      all, the invoice whose amount equals the open GR exactly gets the
      Yes ("I would say so"). Background: Cole Schotz has a general
      bucket PO with irregular amounts, and the receptor posts a goods
      receipt for exactly the invoice amount. **Built (PR 19):** exact
      to the cent, exactly one such invoice, the others stay for review.
      Switch: `rules/matching.toml`, `same_date_exact_amount`.
      **Claude's readings, not confirmed** (each the cautious one):
      - "The open GR" is what is open when that date's turn comes, after
        older invoices took theirs.
      - The rule only steps in when the usual order would leave someone
        of that date short. It needs every invoice of that date on the
        PO to be clean (amount on the PO known, right supplier, company,
        currency, PO approved); otherwise nobody gets a Yes, as before.
        The same goes for every older invoice on the PO, because what
        is open at that date's turn depends on them.
      - An invoice with no date on the same PO still blocks the Yes.
      - Nobody gets the Yes when something else explains the open GR as
        well: another invoice of that date is within its tolerance of
        it (300.00 and 300.01), equals the PO's whole open GR, or some
        of the others add up to it (1,000 open; 1,000, 600 and 400).
      - Only a whole invoice counts, not one PO's part of an invoice
        split over several POs.
      - The others come out **No** with a note naming the invoice the
        open GR was offered to (Arko, Decisions 18: "a clear no"). If
        an undated invoice puts the exact one in doubt, they are
        Unclear with it.
      Review: the first pass found one wrong Yes (an older invoice with
      an uncertain share), fixed. The second pass, on the fix, found a
      narrow rest of it (an older zero-amount invoice or credit memo
      with several POs and no amounts), fixed too and re-run through
      the reviewer's 100,000 made-up cases: every new Yes passed, no
      Yes of before was lost.
    - The goods receipt document carries the invoice number in its
      Header Text ("inv: 042-2023" on the CNP Agro receipt Arko showed).
      If that field can be added to the Material Documents export it is
      the best evidence of which invoice a receipt is for.
    - Wish: fill GL and Cost Center / WBS on the row from the PO. The PO
      list has G/L Account, Cost Center and WBS Element; build it with
      the review spreadsheet (M4).
    - Requisition exports cannot carry a supplier ID for major PRs (the
      vendor is typed as a name while negotiating); maybe for minor PRs.
    - Material Documents: Plant is the company code with its first digit
      moved to the end (1280 = 2801); Pos. is the PO line (/10 = Pos. 1).
      Both agree with the profile.
    - Arko added columns to the PO export preset; the file in the sandbox
      is still the one saved at 09:09, so they are not seen yet. Later he
      may export every column once so the unused ones can be dropped.

17. (Nov 14, 2026) **Arko, later the same day.**
    - USU Solutions, invoices INV19803 and INV19843: the program's flag
      was right. The major PR named USU Solutions but was not linked to
      a vendor (major PRs, over 5,000 in any currency, are typed by name
      and converted by hand), and the PO 4500974214 was raised under the
      wrong vendor (Voxai, 184592). The team cancels it. Lesson for the
      matching: "PO belongs to another supplier" is a real finding, keep
      it Unclear.
    - SAP has no export column for a goods receipt's header or delivery
      text. Instead the team asks everyone to forward the email SAP sends
      when a goods receipt is created (the receipt as a PDF), with the
      invoice attached or at least its number. These emails are in the
      inbox. Idea to build with M3: triage recognises them, and the
      program uses them as evidence of which invoice a receipt is for,
      and as an early sign of a GR before the next export. They are
      evidence only: GR = Yes still comes from the calculation on the
      exports. Claude's reading, to confirm when M3 is designed.
    - Working mode: the orchestrator stays on the top model; the
      usage rules are in `CLAUDE.md`, "Keep usage down".


18. (Nov 14, 2026, evening) **Arko's answers to the open questions.**
    - A deleted PO simply does not show in the PO list. So the new
      Deletion Indicator column stays empty and unused, and "PO not in
      the PO list" can mean deleted.
    - Same-date invoices behind the exact one are a clear **No** when
      nothing else is open on the PO. Built (PR 20).
    - Credit memos need a **cancellation goods receipt**: a negative
      receipt that cancels part of a normal one; in the exports it is a
      normal receipt line with a negative amount (Material Documents,
      movement 102). No cancellation receipt = GR **No**. Built (PR
      26, Decisions 20).
    - Confirmed as built: no PDF name when the vendor, invoice number,
      date or amount is blank (For You); a foreign vendor's tax on a
      1320 invoice sits in Tax; an older Partial invoice takes the GR
      first and an invoice with several POs and no amounts holds back
      its full amount on each. On that last one: the program should
      still try to work it out by logic, and what stays tricky goes to
      Claude (the exception question; the Claude API in production).
    - Stamping: OK to read the two "apply SAP number" skills on this
      laptop and reuse their layout ("ideal").
    - Moves: one batch file per company is fine, but Arko would rather
      the program moved the files itself. That would change hard rule
      2 in `CLAUDE.md` (plan §6.3), so it is asked back (Open
      questions 3). Until he confirms, batch files.
    - Reminders: the macro leaves out "PR pending" and "GR Partial"
      rows only because it cannot yet say what those requestors must
      do. Wanted: the email explains the action (fix the variance,
      follow up for the approval, and so on). So the Chase List lists
      those rows too, with a column saying what to do; how the macro
      takes that column is to design in M5 with Arko.
    - Backtest answer key: Claude works it out. The emails are roughly
      the last month, so the key is the tracker rows whose Date
      Received falls in the emails' date range, read from the Beta
      tracker at scoring time and not shown to the reading steps.
    - No GUI is planned: the program is started from a Claude Code
      session and its output is *AP Review.xlsx* (Arko asked).

19. (Nov 14, 2026, late evening) **Arko's second round of answers.**
    - A PO in doubt (on Hold or awaiting approval, another supplier ID,
      company or currency, or not in the PO list): Unclear, on For You
      with the reason. Confirmed.
    - **Over-invoiced PO** (SAP shows more invoiced than delivered):
      usually a manual adjustment. GR stays No, and the row is flagged
      for review with a note saying by how much. Built (PR 21). No open
      row in the sandbox is on such a PO today.
    - **Moves by the program.** Arko is fine with the program moving
      files itself as long as it is clear and has review steps: new
      invoices go to a review folder on their own; once he has reviewed
      them, the program moves them to the right places. Hard rule 2 in
      `CLAUDE.md` now says so. To design in M4 before any code moves a
      file (Claude's reading, to confirm then): the review folder sits
      in `Automation`; "reviewed" is a mark Arko sets per row in *AP
      Review.xlsx*; every move is checked before, never overwrites, is
      in the ledger and can be undone from it; sandbox only. Until that
      is built and reviewed, batch files.
    - (Nov 14, 2026, night) **Leftover cents of GR** (all but a few
      cents of what was received on a PO is already invoiced): **No**,
      not Partial. Confirmed. Normally it does not arise: when Arko
      applies a receipt to an invoice he uses up the cents and credits
      the expense account; if he did not, he adjusts on the next one.
    - (Nov 14, 2026, night) **GR covers the invoice but the PO has no
      money left for it** (example: ordered 10,000, received 10,400,
      invoiced 9,000, invoice of 1,400): GR = Unclear with "new PO
      needed", on For You. Confirmed as built; such a PO never gives
      Yes.

20. (Nov 14, 2026) **Credit memos and cancellation goods receipts**
    (PR 26). Arko's rule: no cancellation receipt = No. What the data
    shows: 476 lines of movement 102 on 243 POs against 23 credit memos
    in the tracker, so most 102 lines are plain corrections; where the
    team has Yes and a 102 exists, one line equals the credit to the
    cent in 11 of 12 rows (the twelfth: five lines of one day, $1.25
    off). The PO list's Delivered is net of the 102 lines.
    **Claude's readings, not confirmed** (each the cautious one; the
    switches are in `rules/matching.toml`, `[credit_memo]`):
    - The rule is used only for a credit memo that names one PO and
      whose PO is in order. Several POs, a PO in doubt or a zero amount
      stay Unclear.
    - A receipt *fits* when one 102 line is for exactly the credit, or
      the 102 lines of one posting date add up to it within the
      tolerance. No fit = **No**.
    - A fit gives **Yes** only when the PO list still shows it as open
      (Delivered below Invoiced by the credit, within the tolerance)
      and the receipt is posted on or after the credit memo's date.
      Otherwise **Unclear**, on For You: the receipt may be a
      correction or belong to an earlier credit memo (see Decisions
      21 on the date).
    - Several open credit memos on one PO: each needs its own receipt
      line and the PO must be open for all of them together; if not,
      all that have a fit are Unclear.
    - A PO without a currency in the PO list: Unclear, not No.
    Review (one pass, 1.2 million made-up runs against the reviewer's
    own calculation): no wrong Yes, no positive invoice changed. Known
    limits, left as they are: a receipt is not tied to its credit memo
    by a number (the Reference field is free text), so the PO balance
    and the date are what protect; one line of a larger same-day
    cancellation can fit on its own.

21. (Nov 14, 2026, night) **Arko on credit memos, and what was built
    from it (PR 27).**
    - The posting date of a receipt is whatever the person typed, so do
      not lean on it; look at the PO. And: when an invoice and a credit
      memo are for one PO, the person may post one goods receipt for
      the total of the two instead of a cancellation.
    - In the data: all 12 past credit memos with a cancellation receipt
      had it posted after the credit memo's date (days to nine months),
      so the date check stays as a flag (it never says No). The rent
      credit shows the second practice to the cent: invoice 24,405.25,
      credit 11,041.61, receipt 13,363.64. The AWS credit of 69.87
      shows in no receipt (the team has Yes; the program says No).
    - **Built: used receipts.** A cancellation receipt that fits a
      credit memo already recorded on the PO (a tracker row that is no
      longer open) is not offered to an open one; that one is No with
      a note naming the recorded credit memo.
    - **Built: one receipt for an invoice and its credit memo.** When
      what is open for the invoice equals the invoice less the credit
      memo within the tolerance, both are Yes. Switch:
      `rules/matching.toml`, `net_with_invoice`. **Claude's readings,
      not confirmed** (each takes a Yes away and flags the rows
      instead): only one pairing may be possible on the PO; not when
      the receipt would cover the invoice on its own but for older
      invoices; not when another open invoice on the PO is for what is
      open; not when another credit memo on the PO cannot be checked;
      not when the credit memo's cancellation receipt belongs to a
      recorded one; not for a leftover within the invoice's tolerance;
      only a credit memo that names this one PO. The credit memo is
      Yes only if the invoice is.
    - Review: 1.28 million made-up runs, no wrong Yes against the rule
      as written; the cases where it was too sure are the list above,
      fixed and checked in a short second pass. A crash the tests had
      missed was found by running on the sandbox (the PO after an
      exact-amount PO) and fixed with a test.
    - Known limits: nothing ties an invoice to its credit memo but the
      PO and the amounts (a credit memo of March can pair with an
      invoice of November); a recorded credit memo takes the latest
      receipt that fits, not necessarily the one it really used; a
      closed row with a blank status counts as recorded.
22. (Nov 14, 2026, night) **GL and vendor subledger exports** (Arko
    added them; profile in `DATA_PROFILE.md`). Not meant as a daily
    input. Claude's recommendation: the PO list stays the source of the
    GR call; Vendor Items weekly for an "already posted / duplicate"
    check (build with M3); the GL monthly for the receipt-to-invoice
    link and the vendor's usual account and cost center (build with
    M4), and once as an answer key for the backtest. Nothing reads
    them yet. Found: tracker row 79 (CASI-11995, 1320) is Pending but
    posted October 29 and paid November 10.
    (Nov 15) Arko re-exported them with the columns Claude asked for
    (Vendor Items: Reference; GL: Document Type, document-currency
    amount, Company Code). The invoice number is now a real column,
    but the tracker join stays at about 96%: the misses are numbers
    written differently in SAP and the tracker. So the "already
    posted" check compares normalised numbers plus the amount, treats
    a hit as a flag for a person, and a miss as no information.
23. (Nov 15, 2026) **M3 intake: Claude's readings** (each is the
    cautious one). Arko confirmed the first, third and sixth, and the
    reminder case, in Decisions 24; the rest are not confirmed.
    - The AP team's own outgoing mails are not read for invoices.
    - Whichever email brings a PDF first (the vendor's, a forward, a
      reminder, a goods receipt), the invoice in it is new unless it is
      already known by its file or its number. A known one gives no
      second row.
    - Only the invoice PDF is filed; supporting files (timesheets,
      receipts) are named in Agent Notes and stay in the email.
    - Receipts, travel and expense mails, marketing and account notices
      are "other": counted in the run report, not filed.
    - A goods-receipt form is evidence only (Decisions 17).
    - For AWS the PO from the *AWS PO Tracker* sheet goes into PR/PO,
      because the map is the team's own and the code applies it; an
      account with no PO in the map makes the row Unclear. Claude's
      suggestions still go only to Agent Suggestion.
    - The email text sent with a triage question is cut at 6,000
      characters. Vendor bank details and one-time codes found in
      emails are never copied into logs, notes or git.

24. (Nov 15, 2026) **Arko's answers to the M3 questions.**
    - **The team's own chase mails are not read for invoices.**
      Confirmed. It is possible that one carries an invoice AP has not
      seen, "but that's on us": the procedure will be that anything the
      team receives on its own is emailed to ap@.
    - **A vendor's reminder** for an invoice already in the tracker
      gives no new row and one line on For You (who is chasing, which
      invoice, how many reminders, its status and GR). Not in the
      tracker: a new invoice with the note "arrived as a reminder".
      Confirmed.
    - **Supporting files:** only the invoice PDF is filed. Confirmed.
    - **AWS:** one tracker row per invoice, the POs of its accounts in
      PR/PO, the amounts per account in Agent Notes, the GR checked
      per PO, Unclear when an account has no PO in the *AWS PO Tracker*
      sheet. Confirmed.
    - **Credit memos the receipts do not show** (the AWS credit of
      69.87): a special case. The team asked for one goods receipt for
      several invoices and had the credit memo factored into its
      amount. Where there is doubt the program says Unclear or No; it
      stays as built (No). No rule for small credits.
    - **The two 3,750.00 postings of 1391 vendor 187170** (Verity
      Consulting Group) are not a duplicate. They are invoices
      VCG-EMV-2025-1008 (October 31, 2025) and VCG-EMV-2025-1009
      (November 7, 2025), both paid on January 20, 2026. SAP's
      Reference field holds 16 characters, so both read
      "VCG-EMV-2025-100". **For the "already posted" check (piece
      5a):** a Reference of 16 characters may be the cut-off start of
      a longer number, so the invoice number in the Text column is
      compared too, and a cut-off match is only ever a probable one.
    - **Tracker row 79** (1320, CASI-11995, 1,746.61, Pending in the
      tracker, posted October 29 and paid November 10 in SAP): Arko
      thinks he forgot to update the tracker; he checks it.
    - **No GUI for now** (as in Decisions 18): Arko asked how he will
      use the program; Claude explained that *AP Review.xlsx* is the
      screen and recommended deciding on a GUI after he has used the
      workbook on real data (M4).

25. (Nov 15, 2026) **The checks (piece 5c): Claude's readings, not
    confirmed** (each is the cautious one; all in `rules/checks.toml`).
    - **Company.** The vendor's earlier rows decide, not the bill-to
      name: one company in the history = that company (a bill-to
      naming another of ours is a flag). A vendor in several companies:
      the bill-to's company if it is one of them, with a flag. A new
      vendor: the bill-to's company, with a flag. "Emovis" alone names
      no company. Only legal-form words may follow one of our names.
      Not ours: Emovis SAS, Abertis Mobility Services, Emovis
      Operations Ireland.
    - **Vendor.** The printed name must match a tracker spelling
      (exactly, or after dropping "Inc", "LLC" and the like at the end
      and the spaces), or the tracker name must be part of it. A known
      vendor's name merely appearing somewhere in the PDF is a stop.
    - **Sign.** A credit memo is negative whatever is printed; taxes
      follow. An invoice printed negative is a stop.
    - **Currency.** Not printed: the vendor's single earlier currency,
      as a note; no history: left empty with a flag. No company
      default (USD or CAD) is assumed.
    - **Dates.** A flag when the invoice is dated more than 7 days
      after its email or more than 365 days before it.
    - **Duplicates.** Same vendor and number in the tracker = known.
      Same vendor, number and amount in another PDF = repeat. Same
      number with another amount, or as invoice and credit memo = stop.
      Same amount under another number: a flag on the same date, a
      note within 7 days.
    - **GST / QST.** A flag when QST is not about twice the GST (1.95
      to 2.05) or the GST is above 5.05% of the net.
    - **Bank wording.** Phrases such as "new bank" or "updated
      banking" anywhere on the invoice = a flag to call the vendor.
      The remit-to text itself is never printed or logged.

26. (Nov 15, 2026) **Arko's answers on the checks.**
    - **The PO's company decides the company.** Usually the project
      decides, and the PO carries it: "We can't book an invoice under
      1279 if the PO is under a different company." So when the
      invoice's PO is known and found in the SAP exports, the PO's
      company is the invoice's company, whatever the bill-to says (a
      bill-to naming another of our companies is then only a note).
      Without a PO the rule of Decisions 25 stays (bill-to's company,
      with a flag). **Not built yet:** the checks do not look at the
      PO's company today. Claude's reading, not confirmed: a printed PO
      that is not in the exports changes nothing and keeps the flag.
    - **Other group companies:** the list is complete (Emovis SAS,
      Abertis Mobility Services, Emovis Operations Ireland). Their
      invoices are not filed and not forwarded by the program; they are
      listed for Arko to look at (today in `ap checks`, later on
      For You in the review workbook, M4).
    - **Vendor aliases:** agreed (Claude proposes "printed name =
      supplier ID" pairs, Arko confirms them once), but later.
    - **AWS accounts without a PO in the map:** Unclear is the right
      outcome. The checks stay as built.

27. (Nov 15, 2026) **Name and file (piece 6): Claude's readings, not
    confirmed** (each is the cautious one: when in doubt, no copy).
    - An invoice a check has stopped (a "stop" flag) is not copied; it
      is listed for a person. **Changed by Arko: Decisions 28.**
    - A file that looks like the same invoice under another name (same
      number, date and amount; or same number, one of the two, and the
      same first word of the vendor; or a number that is the tail of
      the other with the same date and amount) means "probably there":
      not copied, listed with the place. **Confirmed by Arko:
      Decisions 29.**
    - `ap file --write` refuses to copy anything when one of the
      twelve AP folders is missing or the PO list cannot be read.
    - A PDF is filed once. If its name would later be different (a
      corrected read), it is not copied again; a person decides.
    - When the vendor is not known, a PO in SAP's PO list still decides
      the company, with a flag (the PO could not be checked against
      the vendor).

28. (Nov 15, 2026, night) **Arko: stopped invoices are filed.** "Yes
    stopped invoices should be filed, at the very least for review."
    Built (PR 41): a new invoice with a "stop" flag is named and
    copied like any other, and listed under "Stopped by a check, to
    review" with the reason. Until the review folder of M4 exists
    (Decisions 19) the copy goes into *Not Recorded*. Hold invoices
    (no company, vendor, number, date or amount) still give no file:
    no name can be built.
    - **Checkr 2656203** (6,170.22): paid by Amex, so the team kept it
      as a receipt elsewhere and removed it from the spreadsheet. That
      is why neither the tracker nor the AP folders have it. The
      program cannot know this from the email; it files it and a
      person takes it out. (Claude's note: a "paid by card" mark could
      be a later rule; not asked for.)

29. (Nov 15, 2026, night) **Arko: "probably there" stays, and the
    program should remember the team's short vendor names.** Asked
    with the AWS example ("Amazon Web Services, Inc." 2884258973 in
    the email, "AWS Inv. 2884258973 ..." in *Not Recorded*): no second
    copy, listed, is right. And: "I want the app to be smart with
    this. Usually we just shorten some vendor names like AWS, ideally
    the app would just remember this after the first time."
    - **To build (its own piece, not built):** a remembered list
      "name as printed = the team's vendor" (the plan's Vendor Master,
      §8.3 #4; Decisions 26 "vendor aliases", now wanted). Once the
      program has seen a printed name together with the team's name
      for the same invoice, it uses the team's name from then on: the
      vendor is known (supplier ID, company from its history), the
      file name is the team's ("AWS Inv. ..."), and the 34 "vendor not
      known" flags and most of the 27 "probably there" go away.
    - **Claude's reading, not confirmed:** Arko's "just remember"
      replaces "Arko confirms each pair once" of Decisions 26. The
      cautious way to do that: a pair is learned on its own only from
      strong evidence (the same invoice number, date and amount under
      the team's name in the tracker or the folders), every newly
      learned pair is shown in the run's output so a wrong one can be
      struck, and the list is a file a person can edit. It holds real
      vendor names, so it lives in the sandbox, not in git.

30. (Nov 16, 2026) **M4: Claude's readings, not confirmed** (each the
    cautious one; questions 1-4 below ask about them).
    - Each run writes a NEW review workbook and NEW batch files (dated
      names) instead of rewriting *AP Review.xlsx* and *Moves -
      <company>.bat*, because the program never overwrites (hard rule
      2) and a rewrite would wipe what Arko typed in the workbook.
    - A new invoice gets GR = Yes only when it is alone on its PO;
      shared POs go to For You. GR Variance is left blank when nothing
      has been received on the PO.
    - New Rows never fill Requestor (the PO's receiver is a different
      person; it is shown in Agent Notes) and never write N/A in PR/PO.
    - A printed PO goes into PR/PO only when SAP's PO list has it for
      the same company and supplier; otherwise "No" and a note.
    - The stamp is plain page text, not an Acrobat Fill & Sign box; the
      skills can still read and fill it.
    - A trial stamping run makes its scratch copy in Windows' temp
      folder and removes it: the only file the program ever deletes,
      and only its own.

31. (Nov 16, 2026) **M5: Claude's readings, not confirmed** (questions
    5-6 ask about them).
    - The Chase List also lists "PR not yet a PO", "New PO needed", "GR
      Partial" and credit memos (Decisions 18), which the macro skips
      today; and for GR rows the owner is the PO's receiver, not the
      tracker's Requestor (§6.7). The macro reads only the Requestor
      column, so it needs a change to use the Owner column.
    - A "New PO needed" row is chased even when the tracker says GR Yes
      or N/A (the text says so).
    - Only Pending rows are chased; a row the calculation says is
      received is left off (the Updates sheet proposes GR Yes for it).

32. (Nov 16, 2026) **Arko's answers to questions on M4 and M5.**
    - **One review workbook, updated each run.** "Ideally one file
      that's updated. The program should read what I wrote
      beforehand." This changes Decisions 30 and needs an exception to
      hard rule 2 (never overwrite) for *AP Review.xlsx*, added to
      `CLAUDE.md`. **Not built yet:** its own piece (to design: what
      Arko types where, how the program carries it forward, the
      previous version kept before each update). Until then each run
      writes a new dated workbook.
    - **1280 card purchases** are filed under their own vendor once
      recorded. Built: the sweep counts a 1280 Recorded PDF in Vendors'
      Files and does not report it (`rules/sweep.toml`,
      `recorded_in_vendor_files`). On the sandbox the findings went from
      33 to 25.
    - **GR Variance when nothing is received:** blank. Confirmed as built.
    - **New invoices sharing a PO** get GR = No and a For You line.
      Confirmed as built.
    - **The reminder macro reads Owner and What to do.** Confirmed. The
      macro is Arko's (`AP Reminder Emails.xlsm`); Claude can draft the
      change for him to paste in. Not done yet.
    - **Extra Chase List kinds** (PR not yet a PO, New PO needed, GR
      Partial, credit memos): keep them; a "New PO needed" row is chased
      even when the tracker says GR Yes. Confirmed as built.
    - **ADP 734497468** (copied into 1280's *Not Recorded* by the first
      run): "don't worry about it for now". Left as it is.
    - **Learned vendor names** (Regus → *Regus CTIO*; Scopes Facility
      Services → *Building Maintenance*): keep as they are for now.
    - **Tracker row 79:** SAP is the true books; the tracker is probably
      wrong. Arko corrects the tracker (the program never writes it).

33. (Nov 17, 2026) **M6 scorecard: Claude's readings, not confirmed.**
    - "At least 98%" counts only right values; a flagged one does not
      (the stricter reading). The 100% fields count right or flagged,
      as §6.6 says.
    - A team GR left blank on a Pending row counts as "No" (missing GR).
    - An ordinary new invoice (not held, no stop) with no team row at
      all fails "every invoice found": it may be misread.
    - The scorecard never says "ready for Stage B": the PR → PO /
      stamps / Moves criterion and Arko's own call stay open.

34. (Nov 19, 2026) **No Azure hosting and no Claude API for now** (Arko).
    A deeper SAP integration for AP is planned by the company later.
    Production (§7) is off. Arko proposes an AP App (GUI) instead; plan
    drafted in `docs/history/AP_App_Plan_2026-11-19.md`, since replaced by `docs/AP_Plan.md`. `CLAUDE.md` and
    the hard rules are unchanged until he approves it (the changes it
    would need are in its §11).

35. (Nov 19, 2026) **Arko's answers on the AP App plan (§12, 1 to 4).**
    - **A native Windows app** in his own design language, S4 Orion
      (`github.com/4RK0S4H4/s4-orion`, public; the bank rec app is plain
      HTML). Claude's reading, not confirmed (plan §2.2, question 10): an
      installed Windows app (pywebview + WebView2, PyInstaller, Inno
      Setup) that draws S4 Orion's own CSS and JS unchanged, rather than
      Fluent controls or a rebuild of Orion in another toolkit. A0b, a
      shell prototype, lets him try it first.
    - **One editor at a time.** Arko is the main editor; his manager can
      edit and view readily (Ask to Edit, Hand Over, 15-minute idle
      release, Take Over; plan §3.3).
    - **IT allows installing the app** on their laptops.
    - **Published book and Excel view may be replaced on each publish,**
      with a dated daily backup. He would also like **self-update from
      GitHub releases with a key**: planned as a read-only fine-grained
      token kept in Windows Credential Manager (plan §13).
    - Later the same day (plan §12, 10 to 13): **option A confirmed**;
      his manager's laptop syncs the same AP folders through OneDrive;
      **no code signing** (checksum check only); **releases built by
      GitHub Actions**. Not to start building yet: Arko asked first for
      an analysis of whether the plan meets the end goal, with
      alternatives (`docs/history/AP_App_Options_2026-11-19.md`).

36. (Nov 19, 2026) **Arko's answers to the options analysis** (plan §12,
    14 to 18).
    - **Two stages, agreed,** with one change: **stage 1 never writes the
      spreadsheet** ("that will overwrite the file"). Stage 1 is a helper
      where he pastes tracker rows and matches visually; stage 2 moves to
      the app, with the spreadsheets as backups to view quickly. Hard
      rule 3 stays as it is.
    - **SAP entry helper: yes.** On the bank rec app's JE helper
      principles (`arko-EMOVIS/bank-reconciliation-app`, `src/core/je.ts`),
      but SAP's invoice screens differ from the JE screen. Their exact
      fields and column placements are mapped with Arko in live SAP
      first (plan §15, question 19). PO invoices: copy boxes plus the PO
      numbers.
    - **Make AP Spreadsheet** on demand (a new dated workbook in the
      tracker's layout) and **a dashboard: yes.**
    - SAP's AP integration: no date ("a future idea"). Shared database:
      "most likely" from IT, but after stage 1 (designed in plan §16).
      SAP exports: Arko downloads them by hand; no schedule.
    - Power Apps: Arko asked what it would add; answered in plan §17.
    - Found while reading the bank rec app: it is React + TypeScript built
      into one HTML file, styled with S4 Glass and Emovis pink, and its
      Electron Windows installer was finished then parked on November 5
      (branch `windows-app`; reason not recorded, question 22).


37. (Nov 22, 2026) **AP, the app, decided.** After weighing commercial tools
    (Yooz and Stampli roughly $3k to $18k a year at our volume; Medius and
    up much more; estimates only) and software alternatives, Arko chose his
    own app: "Ok let's go with my plan."
    - **Name:** AP. The repo is to be renamed by Arko; Claude realigned
      the docs (P0).
    - **Design:** fully S4 Orion (`4RK0S4H4/s4-orion`).
    - **Intake:** Arko drags invoice PDFs from the emails into an intake
      folder. The app lists them in a real PDF viewer with an intake form
      holding the AP spreadsheet's fields (details later). *Add Invoice*
      puts it in the database as Pending.
    - **Flags:** no GR, PR/PO pending approval, ready to record (GR in
      place), no vendor onboarding documents, and so on. They are worked out
      from the daily SAP exports, which are also used to match POs, GRs and
      pending PRs visually.
    - **Reminders:** per requestor, upgrading the AP Reminder Emails tool
      (`arko-EMOVIS/ap-reminder-emails`, read for its behaviour and approved
      wording), including several requestors and POs per invoice (AWS).
    - **Ready to Record:** a helper on the second monitor with the PDF and
      copy boxes (invoice date, invoice #, text such as `AWS Inv. 82737`,
      PO numbers). Typing the SAP number and confirming stamps and moves
      the PDF. A batch works from SAP's pasted list of posted documents, as
      do single invoices found by search.
    - **Payments:** by hand (who paid, date, SAP payment number) or by
      batch. The PDF is stamped and filed in its vendor folder. This and
      recording are what Arko's two SAP skills do today.
    - **Metrics:** for example who has the most invoices without a PO.
    - **Database:** SQLite on the editing laptop with dated checkpoints
      (*Make AP Spreadsheet*), SQL Server later (Decisions 36). The
      spreadsheet stays a GR-before-posting necessity for accruals, so the
      app keeps the full list (Arko, November 20: "we have to have a GR
      before we can post").
    - The two-stage helper-first plan of November 19 is replaced by this.
      The app is the record from its first version, with a side-by-side
      period before go-live (P10). Earlier drafts are in `docs/history/`.


38. (Nov 22, 2026) **Arko's answers before P1.**
    - **PyMuPDF's AGPL licence:** "Don't worry about the risk." PyMuPDF
      stays for stamping; the risk is dropped from `HANDOFF.md`.
    - **Repo renamed** on GitHub to `arko-EMOVIS/ap`. The old address
      still works through GitHub's redirect.
    - **Accent:** the bank rec app's colour. It is drawn as an Orion brand
      file with seed `#ce0057` and variant `fidelity`, which keeps #ce0057
      exactly as `primary-container`, with `primary` #a10042 in light mode
      and #ffb2bf in dark. The default variant would shift it to #af1e4e.
    - **Design plan:** Arko asked for a detailed design plan from the
      latest Orion (read at `3de4c64`, November 22, decisions up to 0064).
      Written as `docs/AP_Design.md`. Its picks (§15) are Claude's
      readings, not confirmed:
      - a frameless window;
      - firm corners, calm motion, tonal buttons, neutral grey;
      - the intake queue in the sidebar;
      - invoices as pages;
      - no editing inside the register table;
      - the whole app on the second monitor at first.


39. (Nov 22, 2026) **Design picks confirmed** (`AP_Design.md` §15, all
    seven):
    - a frameless window with Orion's title bar;
    - firm corners, calm motion, tonal buttons, neutral grey;
    - the intake queue in the sidebar;
    - invoices as pages;
    - no editing in the register table;
    - the whole app on the second monitor;
    - dark mode following Windows.

    On pages Arko added: "something to explore regarding tabs or a quick
    button to view it in adobe and multiple at once in case I need to
    compare stuff." Planned in `AP_Design.md` §3.2:
    - **Open in Acrobat** everywhere (Ctrl+Shift+O);
    - **Open Selected in Acrobat** for several invoices;
    - document tabs or a Compare page, to explore with Arko after P2.

40. (Nov 22, 2026) **Arko on the rough draft** (static mockup of Intake and
    Ready to Record, made-up data, screenshots in light and dark):
    - Copy boxes, numbered with "Next": "this is great". He also wants to
      **edit values in Ready to Record** "just in case": each box gets an
      Edit button, in place, with history and Undo (`AP_Design.md` §5.5).
    - Suggested fields tinted with a "Suggested" tag: right as drawn.
    - PDF at about 60% of the width: yes; **optimise for 1080p and 1440p**
      (`AP_Design.md` §1 #10, §13).
    - **PO lines:** only the PO number and the amount are copy boxes; the
      PO item number is shown beside the PO number, not copyable ("what I
      actually input into SAP is only the PO number and amount").
    - **Names:** "feel free to decide all the names from scratch", for the
      screens and the AP folders. Claude's choice:
      - screens: **Overview** (was Dashboard), **Inbox** (was Intake),
        Invoices, **Record in SAP** (was Ready to Record), Payments,
        Reminders, Metrics, **SAP Data** (was SAP Exports), Settings; the
        sidebar group of waiting PDFs is **Inbox Files**. The flag/status
        "Ready to Record" keeps its name (it is the tracker's word).
      - folders, per company, numbered so Explorer sorts them in the order
        an invoice moves: **`AP Inbox`** (where PDFs are dropped),
        **`1 To Record`** (was *Not Recorded In SAP*), **`2 Awaiting
        Payment`** (was *Recorded in SAP Awaiting Payment*); paid invoices
        stay in the vendor folders under *Vendors' Files*, unchanged.
      - The folder names apply in the sandbox when the app first files
        (P3, rules in `rules/` as data, the engine's old names kept as
        recognised aliases). The live folders are renamed only at go-live
        (P10), with Arko's OK, by a checked rename that cannot overwrite.

41. (Nov 22, 2026) **P2: Claude's readings, not confirmed.**
    - **Status:**
      - In the record, the tracker's Status is kept as it is (Ready →
        Ready to Record, N/A → Void, Review → Pending with *Not
        Reviewed*). It is checked against the tracker's own formula; a
        difference is flagged, never changed.
      - P4 recomputes status from the SAP exports.
    - **Lines:** one per PO or PR in the PR/PO cell, carrying the row's
      requestor, GL and cost center. A single line gets the invoice
      amount; several lines are left unsplit until a person splits
      them.
    - **PDFs:**
      - A PDF claimed by two rows, or two PDFs for one row, is linked to
        none and flagged.
      - A locked or zero-byte PDF is linked and flagged.
    - **Unread cells:** a cell AP cannot read (including an invoice
      number Excel turned into a date) is kept as typed and flagged.
    - **Unknown columns:** the import refuses a tracker that has columns
      it does not know, rather than drop them.
    - **Age and Aging Range** in *Make AP Spreadsheet*: their real
      formulas are not documented. Written as days since Date Received,
      banded 0-9 / 10-19 / 20-29 / 30+; one constant each in
      `src/ap/ap_spreadsheet.py`, to be matched to the tracker's.
    - **Void in the spreadsheet:** a Void invoice is written as it is;
      the command lists any whose Paid By is not N/A (the tracker's
      formula shows N/A only from Paid By).
    - **Editing in P2:** only Notes, on the invoice page (with history
      and Undo). Every other field is edited from P3/P4, with intake's
      checks.
    - **Database:** in `%LOCALAPPDATA%\AP` (AP's own app folder, like
      the page's settings since P1): outside the data folders, so hard
      rule 1 holds. The backups and checkpoints go inside the sandbox.
    - The window opens an existing database and makes the daily backup;
      it never creates a database (the import does).

42. (Nov 22, 2026) **Arko on P2 and the first install.**
    - **The app:** "looks great". The viewer did not start in the
      installed app, because Windows served PDF.js's `.mjs` files with the
      wrong type. Fixed in PR 74.
    - **To try it:**
      - Open PDF… (Ctrl+O) and drag and drop, view only.
      - A Start menu entry "AP (Demo, Made-Up Data)" (`AP.exe --demo`).
      - Adding invoices from the window, the intake folder, and Settings →
        Folders (intake folder, each company's folders) come in P3, as
        planned.
    - **Aging:** the 0-9 / 10-19 / 20-29 / 30+ bands are the reminder
      tool's colours, kept for the reminder emails (P7). An invoice's age
      uses 0-30 / 31-60 / 61-90 / 90+, in the register and in *Make AP
      Spreadsheet*. Replaces Decisions 41's Age reading.
    - **Void:**
      - A plain Void action in the app (P3, with editing).
      - In the spreadsheet, a Void invoice is written with Paid By = N/A
        (Claude's choice; the database is not changed).
      - Odd rows are looked at case by case during the import.
    - **The import is the one-time migration** into the app's own
      structure. Keeping the tracker's status (Decisions 41) applies to
      those migrated rows only; from P4, AP works statuses out itself.
    - **Confirmed as built:** several PDFs or a shared PDF are flagged,
      never linked; only Notes is editable in P2.
    - **For P3:**
      - Intake fields are the tracker's input columns in its order (Date
        Received defaulting to today).
      - One `AP Inbox` folder per company, made in the sandbox first.
    - **Orion is a work in progress** (Arko): he may ask many times to move
      AP to Orion's latest version. That is `scripts/update_orion.py` at the
      new commit, then Orion's checker and screenshots on every screen (a
      PR of its own each time).
    - **Glitches found in the first install:**
      - maximize covered the taskbar;
      - a window-level scroll bar beside the title bar;
      - the PDF showed behind the top bar.

      Fixed in the window-fixes PR. The maximize fix is untested on Windows
      until Arko installs it.

43. (Nov 23, 2026) **Demo mode runs the real Python** (Claude's reading,
    not confirmed; technical, no business rule).
    - Help → Show Demo Data (and `--demo`) builds a made-up world: a NEW
      folder under `%LOCALAPPDATA%\AP\Demo` each time (never reused,
      emptied or deleted), holding a made-up sandbox with every company's
      AP folders and PDFs, and a fresh database beside it. Every screen's
      Python side then works on it, so the beta shows the real code.
    - The real `local.toml`, database and folders are not read in demo;
      Show My Data switches back to them untouched.
    - Old demo folders stay (hard rule 2); each is a few MB. Arko can
      delete them by hand.
    - The browser preview (cloud checks, screenshots) answers from
      recordings made from the same demo world.

45. (Nov 24, 2026) **P3 editing: Claude's readings, not confirmed.**
    - GR, GR Variance and Last Update are read-only on the invoice page
      (GR comes only from the calculation).
    - Voiding a Recorded or Paid invoice needs a ticked sentence ("this
      invoice is in SAP; voiding it here does not change SAP").
    - Undo Void puts back the earlier status, except Ready to Record,
      which comes back as Pending until the next SAP Data load works it
      out again (hard rule 4).
    - Changing Amount is refused while split line amounts would no longer
      add up; fix the lines first.
    - Typed money: commas only as thousands separators (`12,50` is
      refused, not read as 1,250.00); brackets mean a credit.
    - A person's name is the Directory key (no rename); removing someone
      marks them inactive. A manager must be in the Directory; no loops.
    - Fields stay editable at every status, including Paid and Void
      (question for Arko, below).

46. (Nov 24, 2026) **P7/P8: Claude's readings, not confirmed.**
    - Managers are copied when the email would be the 3rd reminder for a
      line, or the invoice has waited 20 days since Date Received
      (`rules/remind.toml`, `[app]`).
    - Until Confirm Sent reads Outlook's Sent Items, a saved draft counts
      as a send for the 2-day guard, the reminder number and the manager
      rule (`drafts_count_as_sent = true`).
    - Each PO's receptor comes from the PO export (SAP Data writes it);
      without one, goods receipt requests go to the requestor.
    - Vendor setup gets its own table; New PO Needed goes in Missing PO.
    - Drafts and exports are new files only; they are not moves, so they
      are not in the ledger.
    - The email wording, the GR deadline day and the AP mailbox address
      are placeholders (questions for Arko).

47. (Nov 24, 2026) **P4: Claude's readings, not confirmed.**
    - A load is refused unless all four exports are present, readable and
      dated today.
    - A manual or import flag (including Not Reviewed on migrated rows)
      blocks Ready until a person clears it.
    - Vendor Not Set Up is raised only when the invoice has no SAP vendor
      ID (no vendor master export yet).
    - Several PO lines need every line's amount, adding up to the net
      amount (for 1320, the amount less GST and QST).
    - An invoice that cannot be worked out claims its whole amount on each
      of its POs; Recorded or Paid invoices recorded on or after the
      exports' date (or with no Date Recorded) claim their GR first.
    - Ready invoices stay Ready while the exports are old ("Ready at the
      time"); Overview says so.
    - The program does not write GR or GR Variance into the record yet.
    - Arko's Decisions 48 (a GR picked in Match marks Ready; statuses by
      hand) comes on top of this engine in the demo.

49. (Nov 24, 2026) **P3 Inbox: Claude's readings, not confirmed.**
    - A kept check warning becomes a flag with the note "Check at
      intake: …"; a possible duplicate never blocks Add Invoice.
    - Add Invoice counts as accepting the suggestions still marked; the
      history note names them.
    - GL lines for No PO Needed must add up to the amount (or the amount
      less taxes); one Cost Center/WBS field.
    - Add Invoice refuses a name clash; Not an Invoice adds "(2)".
    - Undo is refused if the invoice moved on, the PDF is not where AP put
      it, or the old name is taken again.
    - A very long vendor name is cut so the file name stays within 150
      characters.

## Open questions for Arko

**AP app (current):** the open details are in `docs/AP_Plan.md` §13, each
to settle before its piece. The questions of the November 19 drafts
(`docs/history/AP_App_Plan_2026-11-19.md` §12) are answered or carried into
§13.

From the first scorecard (M6). Each with Claude's pick.

1. **Tax on US invoices.** The team typed Tax 0 where the invoice
   prints sales tax (Lumen 808059005: 257.95; CDS 25603: 314.72). Should
   the program also leave US sales tax out of Tax? Pick: follow the team
   if that is the rule, since Amount already includes it.
2. **Batteries Plus P95666286, row 504:** Amount 82.80, but the invoice
   total is 802.76 and 82.80 is its tax. Pick: a typo in the tracker;
   Arko corrects it.
3. **PR/PO.** 37 times the program wrote "No" where the team wrote a
   PO or "PR 2000…". Should the program write "PR <number>" when the
   invoice prints a requisition the Requisition export confirms? Pick:
   yes. And when the printed PO is used up and the vendor has a newer
   open PO (AceApplications 5787), suggest the newer one in Agent
   Suggestion only, never in PR/PO.
4. **Invoice date.** AceApplications 5793 and Cornerstone EMOVIS-1126
   print November 2; the team typed November 1. Pick: the printed date
   is right unless the team's rule is the first of the month.
5. **Vendor short names.** 19 printed names differ from the team's
   spelling (SICK Ltd. = Sick Sensor Intelligence, Commercial Design
   Services = CDS, NCC Group Software Resilience = NCC Group Escrow).
   Pick: Arko approves the list once; the scorecard then counts them
   right.
6. **AP's own chase mails.** 9 of the 13 team rows "an email mentions"
   are mentioned only in AP's own "Invoices Awaiting Goods Receipt"
   mails, not in an invoice email. Pick: those mails should not count
   as mentions (the invoice email is simply not in the sample).

Other next steps that need Arko: paste the Chase List into the reminder
tool once the macro reads Owner (M5's done test), and type SAP numbers
on a few Beta tracker rows for a recorded → paid cycle (M4's done test).
