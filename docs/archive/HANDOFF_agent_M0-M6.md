# Handoff: building the AP Agent locally

Written November 14, 2026, at the handoff from the planning session to
local Claude Code sessions on Arko's laptop. The spec is
`AP_Automation_Plan.md` in this folder; this file says in what order to
build it and how to know each step is done. Progress is tracked in
`STATUS.md`.

> **Read with `STATUS.md`.** This file was written before the first
> local session. Where they differ, `STATUS.md` (Decisions) wins. Known
> differences: the repo is at `%USERPROFILE%\dev\ap-agent` on Python
> 3.15; runs happen from a local Claude Code session, not Cowork; all
> agent files live in one `Automation` folder under 1391's *Accounts
> Payable* (no `Reference` folder; the program reads the Beta tracker);
> M0 and M1 are done.

## Starting point

- Repo: `C:\dev\ap-agent`, empty apart from these documents.
- Sandbox: `C:\Users\Arko Saha\Emovis Operations Ireland\Finance NA - General\1391 - Emovis US, Inc\Accounts Payable\Claude Automation\AP Folders`
  - The plan calls the sandbox *Claude Automation Test*; the real folder is
    *Claude Automation\AP Folders*. Use the real name.
  - Its contents have not been inspected yet. It sits inside the live 1391
    *Accounts Payable* folder: everything above and beside it is live.
- Existing assets to reuse, not rewrite: Arko's SAP stamping code (the
  "apply SAP number" skills) and the AP Reminder Emails tool
  (SendInvoiceEmails macro). Ask Arko for the source of both.

## First session checklist (M0)

Do these in order; stop and report after step 4.

1. **Environment.** Confirm `py -3.12 --version` and `git --version`.
   Copy `config/local.example.toml` to `config/local.toml` and fill in the
   sandbox path.
2. **Inventory the sandbox, read-only.** List what is there and compare it
   with the layout in §6.2 (00 Inbox, per-company AP folder copies, SAP
   Exports, Reference). Report what is present and what is missing; do not
   create or move anything yet.
3. **Check the inputs below** and tell Arko exactly which are still needed.
4. **Profile the real files** that are present: tracker columns and
   dropdown values, each export's headers and row counts per company code,
   a sample of .msg files. Write the findings (headers, quirks, anything
   that contradicts §2.3) into `STATUS.md` under "Plan vs. data". Column
   names only; no row data in the repo.
5. **Scaffold.** `pyproject.toml` (Python 3.12; openpyxl, pandas, PyMuPDF,
   extract-msg, pydantic; dev: pytest, ruff), `src/apagent/` skeleton per
   `CLAUDE.md`, config loader, one passing test.
6. **Two smoke tests that can change the design:**
   - *Cowork can run the program.* In Cowork, connected to the sandbox,
     run a ten-line script that imports PyMuPDF and extract-msg, reads one
     PDF and writes one file. If Cowork cannot do this, the Local Phase
     run model (§6.1) needs rethinking before more is built.
   - *Moves.bat works on real names.* Generate a batch file that moves
     three dummy files whose names contain `&`, `%`, `(`, `'` and a space
     into a nested folder, have Arko double-click it, and check the log.

## Inputs needed from Arko

| # | Input | Goes in | Unblocks |
|---|---|---|---|
| 1 | Copy of *2026 Accounts Payable.xlsx* | `Reference\` | Everything: columns, vendor history, answer key |
| 2 | One day's PO list, Material Documents, Requisition to Procurement, Minor Purchasing | `SAP Exports\` | M2 |
| 3 | 20–30 original emails (.msg) covering §6.5: standard PO, AUTOPAY, CAD/EUR, credit memo, AWS multi-PO, 1280, a statement, a remittance, a portal link, a duplicate | `00 Inbox\` | M3 |
| 4 | Copies of (a slice of) each company's three AP folders | per-company folders | M4 |
| 5 | Stamping code source; SendInvoiceEmails macro and its paste layout | shown to Claude | M4, M5 |
| 6 | Billed-entity → company map; AWS account → PO map; reminder email directory | `rules\` (directory stays out of git) | M1, M2, M5 |
| 7 | Later: 150–200 backtest emails and their tracker rows as the answer key, kept outside the sandbox until scoring | `Backtest Inbox\` | M6 |

## Milestones

Each milestone is one branch and one PR. "Done" means the tests pass and
Arko has seen the output on real sandbox data.

**M0. Foundations.** The checklist above.
Done: inventory and profile in `STATUS.md`, package installs, both smoke
tests answered.

**M1. Contracts and the safe core.** No real data needed.
- pydantic answer formats for triage, read and exception (§5)
- question/answer file protocol (§4.2)
- ledger with crash recovery (§4.1 #17)
- naming, matching the tracker's File Name formula, forbidden characters
  → hyphen (§12.1 #4)
- GR calculation with tolerance and GR Variance (§3.2, §12.1 #5); test the
  Ace example: $13,428.00 vs $13,409.60 → Yes, variance (18.40)
Done: unit tests cover each, including a run killed halfway.

**M2. Exports and matching.** Needs inputs 1, 2, 6.
- export loaders: four companies only, exact duplicates dropped, freshness
  check, stale → no GR calls (§4.1 #6)
- vendor master from tracker history (name ↔ SAP supplier ID)
- rule matching: PR → PO, PO status, open GR shared oldest-first, AWS
  split; result Yes / No / Partial / Unclear (§4.1 #7)
- exception shortlist and question files (§4.1 #8)
Done: reproduces the plan's check, the team's GR column on the pending
invoice/PO lines in the exports (§2.3), with zero wrong GR = Yes.

**M3. Intake.** Needs input 3.
- collect from .msg, triage and read question files, rules text
- checks (§4.1 #4): totals, dates, entity → company, vendor → ID,
  duplicates, remit-to change, sender domain
- file the PDF into *Not Recorded In SAP* (sandbox copy), never overwriting
Done: the sample emails run end to end; every email is accounted for; the
trap emails are classified and not filed as invoices.

**M4. Review spreadsheet, stamps, moves.** Needs inputs 4, 5.
- *AP Review.xlsx* with New Rows (A–AG in exact tracker order), Updates,
  Variances, For You, Chase List, Run Log (§6.4)
- stamping in place plus verification (§4.1 #10–12)
- vendor folder directory with exact / "confirm" matches (§12.1 #6)
- *Moves - <company>.bat* generator, log reader, sweep (§6.3, §4.1 #14)
Done: Arko pastes New Rows into a tracker *copy* and the formulas fill;
a full recorded → paid cycle runs in the sandbox with correct stamps,
moves and log.

**M5. Reminders and the run loop.**
- chase list in the AP Reminder Emails paste layout (§6.7)
- report (§4.1 #16) and the Cowork task instructions for a full run (§6.1)
Done: a complete run from Cowork on the sandbox; the Chase List pastes
into the reminder tool and produces correct drafts.

**M6. Backtest.** Needs input 7.
- scorecard (§4.1 #18), 150–200 invoices spread over several days (§6.5)
- fix rules until the §6.6 criteria are met
Done: §6.6 criteria met; Arko decides on Stage B.

Stage B (live folders) and production (§7) are separate later handoffs.

## How to work

- **The orchestrating session splits each milestone into pieces** that
  stand on their own, settles the shared contracts first, and has the
  independent pieces built in parallel. How subagents and side sessions
  are used, and on which model, is in `CLAUDE.md` under "How sessions
  work".
- **Each piece is a branch and a PR.** A milestone is done when all its
  pieces are merged, the tests pass, and Arko has seen the output on
  real sandbox data.
- **Independent review before merge** for anything with arithmetic, file
  safety, or that touches stamps, moves or tracker rows. Give the
  reviewer the code and the plan section, not your own conclusion.
- **Start a session with:** "Read CLAUDE.md, docs/STATUS.md and
  docs/HANDOFF.md, then continue with the next action in STATUS."
- **End of every session:** update `STATUS.md`, commit, push.

## Known risks to settle early

- Cowork may not be able to run Python with these libraries against the
  synced folders (smoke test in M0).
- The plan's tracker changes (§3) may not have been made yet; the program
  must read column positions from the header row, never by letter.
- The PO list has no currency column yet (§2.3); currency checks are
  "Unclear" until Arko adds it.
- PyMuPDF's AGPL licence needs a confirmation before production (§4.3);
  not a blocker for the Local Phase.
