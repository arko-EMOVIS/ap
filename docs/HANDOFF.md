# Handoff: building AP

Build order and done criteria for the AP app. The spec is `AP_Plan.md`;
progress and decisions are in `STATUS.md`. The milestones M0 to M6 of the
earlier AP Agent are done and their handoff is in
`history/HANDOFF_agent_M0-M6.md`. Their modules are the engine this app
runs on.

## Milestones

Each milestone is one or more pieces; each piece is one branch and one
PR. "Done" means the tests pass on the branch head and Arko has seen it
work, on made-up data or on the sandbox (hard rule 1). Nothing touches
the live folders until P10.

**P0. Realign the repo.** (November 22, 2026)
- `CLAUDE.md`, `README.md`, this file and `STATUS.md` describe AP.
- `AP_Plan.md` written; older plans moved to `history/`.

Done: merged.

**P1. The shell, in Orion.**
- Rename the Python package `apagent` to `ap`, keeping the CLI working as
  `ap`. This is a mechanical change and its own PR first.
- `pywebview` window; the pinned Orion files in `ui/vendor/orion/`; the
  Desktop App shell (title bar, nav rail with every screen of §3 as an
  empty view, light and dark); the PDF.js viewer showing a made-up PDF.
- An Inno Setup installer built by GitHub Actions on Windows, uploaded as
  a run artifact.

Before the first screen, write down how Orion builds a desktop app (its
`desktop-app.html` template, components, tokens, wording rules) and agree
the shell with Arko. Every later screen follows the screens already
built, and a separate checker compares each new screen with them before
its PR.

Done: Arko installs it on his laptop, and it looks and feels like the
Windows app he wants.

**P2. The database and the tracker import.**
- Tables and history; store interface (SQLite now, SQL Server later);
  migrations; daily backup.
- Import of the Beta tracker copy (all 1,643 rows), linked to the PDFs in
  the sandbox folders.
- Invoices screen (list, search, filters, invoice page with the PDF).
- *Make AP Spreadsheet* (new dated workbook in the tracker's layout).

Done: counts and statuses equal the tracker's; the exported spreadsheet
matches the tracker column by column; independent review (the record).

**P3. Intake.**
- Intake folder watcher; intake screen (PDF viewer and form, §4.2,
  fields settled with Arko first); suggestions; duplicate and sanity
  checks; naming and moving into *Not Recorded In SAP* (sandbox), via the
  ledger.

Done: 20 sandbox invoices taken in from start to finish; no file
overwritten; independent review (file moves).

**P4. SAP exports, flags and Match.**
- Load the day's exports (M2 loaders); work out flags for every open
  invoice (§5), including lines for several POs or requestors and the AWS
  map; vendor list for *Vendor Not Set Up*.
- The Match view (PO lines, receipts, PRs, GR check).
- Dashboard counts.

Done: on the sandbox, the flags agree with the team's PR/PO and GR
columns, with **no wrong Ready to Record**; independent review (GR).

**P5. Ready to Record and recording.**
- SAP entry helper (copy boxes, PO lines, non-PO GL lines). SAP's invoice
  screens are mapped with Arko in live SAP first (`AP_Plan.md` §13, item 5).
- SAP Document box, *Confirm Recorded*: stamp, check, move to *Awaiting
  Payment*, ledger, undo.
- Batch paste of SAP's posted list. *Pending Match* / *Matched* against
  Vendor Items.

Done: a recorded cycle on 10 sandbox invoices, every stamp and file
checked; 5 PO and 5 non-PO invoices entered from the helper without
retyping; independent review (stamps, moves).

**P6. Payments.**
- Pay by hand and from a batch payment file (sample from Arko first);
  second stamp; file in the vendor folder; vendor folder approvals.

Done: a paid cycle on the same 10 invoices; independent review (stamps,
moves).

**P7. Reminders.**
- The reminder tool's behaviour and approved wording through classic
  Outlook (`AP_Plan.md` §6): Test, Draft and Send modes, Confirm Sent,
  spam guard, Directory, send log; per-line people; managers copied.

Done: Test mode sends to Arko only; the drafts match what the macro would
send for the same invoices; independent review (who gets emailed).

**P8. Metrics and checkpoints.**
- Metrics screen (§10); automatic daily checkpoint; month-end register and
  accrual list; parity check report.

Done: Arko and his manager agree the numbers with the tracker's pivots.

**P9. Updates.**
- Releases built by GitHub Actions on tags; update check with the
  read-only token; *Update Now* with a database backup; roll back.

Done: an update and a roll back on Arko's laptop, with the database
untouched; independent review (updates). *This can move earlier, after
P2, if Arko wants updates without reinstalling.*

**P10. Going live.**
- Side by side with the tracker on live data (with Arko's OK, hard rule
  1), then the day the app becomes the record and the tracker is
  archived.

Done: Arko decides.

**Later:** SQL Server and two editors; collecting from the mailbox;
Claude pre-fill (`AP_Plan.md` §12).

## How to work

- **One piece per session.** The orchestrating session settles shared
  contracts (models, the store interface, screen patterns) first, then
  hands clear pieces to builders. How subagents are used, and on which
  model, is in `CLAUDE.md` under "How sessions work".
- **Independent review before merge** for anything with arithmetic, file
  safety, stamps, moves, the record, reminders or updates. Give the
  reviewer the code and the plan section, not your conclusion.
- **Start a session with:** "Read CLAUDE.md, docs/STATUS.md and
  docs/HANDOFF.md, then continue with the next action in STATUS."
- **End of every session:** update `STATUS.md`, commit, push.

## Known risks to settle early

- **PyMuPDF is AGPL.** Installing it inside an app given to colleagues
  needs a licence check, or a switch to another PDF library for stamping
  (for example `pypdf` with `reportlab`). Settle in P1, before the first
  installer is shared.
- **WebView2** must be present (it is on Windows 11). The installer
  checks it.
- **Classic Outlook** may be replaced by the new Outlook (§11 of the plan);
  reminders then fall back to saved drafts.
- **OneDrive** can lock files or leave them cloud-only; every file
  action retries, then shows the problem.
- The tracker's columns are read by header name, never by letter.
