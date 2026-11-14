# Build status

Living file. Claude updates it at the end of every session; keep it short
and current, and delete what is no longer true. What the real files look
like (sandbox inventory, tracker profile, plan vs. data, smoke tests) is
in `DATA_PROFILE.md`.

## Now

- **Phase:** Local Phase, Stage A (sandbox).
- **Milestone:** M0 and M1 done (M1: November 14, 2026).
- **Goal:** the program built through M5 over the weekend of November
  14-15, 2026, with the backtest (M6) started as soon as its emails are
  in. See "Weekend plan" below.
- **Next action:** build the M4 pieces that need no new input, in
  parallel (see the plan), while Arko drops inputs 2, 3, 5, 6.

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
| Export loaders, vendor master, rule matching (M2) | input 2: one day of the four SAP exports | when dropped |
| AWS split, entity to company | input 6: AWS account to PO map, billed-entity map | when dropped |
| Collect, triage, read, checks, filing (M3) | input 3: 20-30 sample emails (.msg) | when dropped |
| Chase list (M5) | input 5: the reminder macro's paste layout; input 6: email directory | when dropped |
| Run loop and report (M5) | all of the above built | last |
| Backtest (M6) | input 7: 150-200 emails and their tracker rows | when dropped |

What only Arko can do, in the order that unblocks the most:

1. Save today's PO list, Material Documents, Requisition to Procurement
   and Minor Purchasing into `Automation\SAP Exports` (create the folder).
2. Drag 20-30 original emails into `Automation\00 Inbox`, covering the
   list in `HANDOFF.md` input 3.
3. Send the AWS account to PO map and the billed-entity to company map
   (a pasted table is enough).
4. Show the reminder macro's paste layout (a screenshot or the header
   row) and say where the email directory is.
5. Pick the backtest emails and save their tracker rows as the answer
   key, outside the sandbox.
6. Look at each piece's output on the sandbox when Claude shows it. A
   milestone is only done when he has seen it on real data.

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
| M2 | Exports and matching | Blocked on inputs 2, 6 |
| M3 | Intake | Blocked on input 3 |
| M4 | Review spreadsheet, stamps, moves | Most pieces can start now; stamping needs input 5 |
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
| 2 | SAP exports | No (checked November 14). Goes in `Automation\SAP Exports`, which Claude created empty |
| 3 | Sample emails | No. Goes in `Automation\00 Inbox` (not created yet) |
| 4 | AP folder copies | Yes: all four companies, three folders each, 1,576 files |
| 5 | Stamping code, reminder macro and layout | Partly: the two "apply SAP number" skills are installed on this laptop (not read yet). Macro and paste layout: no |
| 6 | Entity map, AWS map, email directory | Entity map and directory: no. AWS map: the tracker's *AWS PO Tracker* sheet has account, owner and PO (see `DATA_PROFILE.md`); waiting for Arko to say it is the source to trust |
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

13. (Nov 14, 2026) **Claude's readings in M2, not yet confirmed by Arko**
    (asked the same day; each is the cautious choice and none can
    produce a wrong GR = Yes). The first two are settings in
    `rules/matching.toml`.
    - PR/PO cell: 10 digits starting 45 is a PO; `PR` / `Minor PR` plus
      10 digits starting 20 is a requisition; `/`, `,` and ` - `
      separate; `N/A` = no PO needed; `No` or empty = none yet. Anything
      else is not guessed: Unclear, For You.
    - Oldest first on a shared PO: Invoice Date, then Date Received,
      then invoice number. An invoice with no date goes last.
    - An older invoice takes the open GR before a younger one even when
      the older one is only Partial. The younger row says so and is
      marked for review ("the GR would cover this invoice alone").
    - Several POs on one invoice and no amount per PO: the code makes
      no GR call (Unclear, For You); Claude's suggested split goes to
      Agent Suggestion. Until Arko decides, such an invoice holds back
      its full amount on each of its POs from younger invoices.
    - New PO needed: the invoice needs more than the PO's *Amount to
      invoice* (after older open invoices) by more than the GR
      tolerance. A PO flagged like this never gives Yes.
    - No PO yet, or a requisition that is not a PO yet: GR = No (as the
      team writes it). PO missing from the exports, in another company,
      for another supplier (or a blank Vendor ID), or in another
      currency: Unclear.
    - PO open GR is Delivered minus Invoiced over all lines of the PO.
    - Stale exports: every row with a PO is Unclear; no GR call at all.

## Open questions for Arko

Asked November 14, 2026, in one message; Claude's choice is built
(Decisions 13) and each answer changes a setting, not the design.

- PO list currency column: named "Currency", three-letter code, amounts
  in that currency?
- PR/PO cell reading as in Decisions 13: correct? Do POs always start
  with 45 and requisitions with 20?
- Oldest first: Invoice Date (built) or Date Received?
- 1320: is the Tax column where a foreign vendor's tax would be typed?
- Several POs on one invoice (not AWS): where does the amount per PO
  come from today?
- Is the PO list's *Amount to invoice* the right column for "no funds
  left"?
- Is the *AWS PO Tracker* sheet the AWS account to PO map to trust?
- Still needed: the four SAP exports (best: those of November 13, the
  day of the Beta tracker) and the billed-entity to company map.

Earlier:

1. Inputs 2, 3, 5, 6: Arko will provide them next session.
2. The remaining readings in Decisions 9 (over-invoiced PO, credit memos
   Unclear, file names with a blank field): any objection?
