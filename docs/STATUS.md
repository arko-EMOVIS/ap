# Build status

Living file. Claude updates it at the end of every session; keep it short
and current, and delete what is no longer true. What the real files look
like (sandbox inventory, tracker profile, plan vs. data, smoke tests) is
in `DATA_PROFILE.md`.

## Now

- **Phase:** Local Phase, Stage A (sandbox).
- **Milestone:** M0, M1 done. M2 built, run on the sandbox and seen by
  Arko (November 14, 2026), including the exact-amount rule for
  same-date invoices (Decisions 16).
- **Goal:** the program built through M5 over the weekend of November
  14-15, 2026, with the backtest (M6) started as soon as its emails are
  in. See "Weekend plan" below.
- **Next action, each in its own fresh session:**
  0. Done (PRs 26, 27): credit memos against cancellation goods
     receipts, and one receipt for an invoice and its credit memo
     (Decisions 20, 21). Nothing else is open in M2.
  1. M3 intake: 351 emails are in `Automation\00 Inbox` (a month of ap@
     mail). Start by profiling them with a cheap subagent (types of
     attachment, senders, how many look like invoices), then build
     collect, triage, read, checks and filing. The forwarded SAP
     goods-receipt emails (Decisions 17) are in there too.
  2. M4 pieces that need no new input (review spreadsheet, vendor folder
     directory, moves, sweep); fill GL and Cost Center / WBS from the PO.
     Stamping can start too: Arko said OK to reading his two "apply
     SAP number" skills (Decisions 18).
  3. M5 chase list: the reminder workbook is in the sandbox and its
     paste layout is known (`DATA_PROFILE.md`, "AP Reminder Emails
     workbook"). The Chase List sheet is the tracker's columns A:Q,
     plus what the requestor has to do (Decisions 18).
- **How to work from here:** `CLAUDE.md`, "Keep usage down": one piece
  per session, one review pass per piece, builders on Sonnet.
- **State of the repo:** everything is on `main` (PRs 1-27), 661 tests
  and ruff pass, nothing is in progress on any branch. The `m2-*`
  branches on GitHub are merged and can be deleted by Arko.

## Weekend plan (November 14-15, 2026)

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
| M3 | Intake | Can start (emails are in) |
| M4 | Review spreadsheet, stamps, moves | Most pieces can start now; stamping needs Arko's OK to read his skills |
| M5 | Reminders and the run loop | Chase list can start; the run loop comes last |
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

## M2: what was built (November 14, 2026)

PRs 10-15. Run it with `python -m apagent match` (read-only; it writes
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

## Inputs from Arko

Numbers refer to the table in `HANDOFF.md`. Checked in the sandbox on
November 13, 2026.

| # | Input | Received |
|---|---|---|
| 1 | Tracker copy | Yes: `1391 - Emovis US, Inc\Accounts Payable\2026 Accounts Payable.xlsx`, plus the Beta tracker made from it (see below) |
| 2 | SAP exports | Yes (November 14): four files, all with a currency column, in `Automation\SAP Exports`. The PO list of 15:07 has two new columns, both empty (a deleted PO just does not show: Decisions 18) |
| 3 | Sample emails | Yes (November 14): 351 `.msg` files in `Automation\00 Inbox`, a month of ap@ mail; not opened yet |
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

## Open questions for Arko

1. **Two things the vendor subledger shows, for Arko to look at.**
   Tracker row 79 (1320, CASI-11995, 1,746.61) is Pending but posted
   October 29 and paid November 10. 1391 vendor 187170, reference
   vcgemv2025100: two postings of 3,750.00 (documents 5500000007 and
   5500000008) with no reversal: a duplicate, or two real invoices?
2. **Credit memos the receipts do not show** (the AWS credit of 69.87:
   no cancellation, no netted receipt, the team has Yes). Today the
   program says No. Is Yes there a judgment call for small amounts, or
   is there a rule the program should follow?
