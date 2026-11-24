# Handoff: building AP

Build order and done criteria for the AP app. The spec is `AP_Plan.md`;
progress and decisions are in `STATUS.md`. The earlier AP Agent (M0 to M6)
is in `archive/`; its modules are the engine this app uses.

## Current build order: the demo first (Decisions 48)

The next build is a bare-minimum end-to-end demo that Arko can click
through: an email arrives, becomes an invoice, is matched, recorded in SAP
(by hand, with copy boxes), paid by hand, and the PDF moves through folders
as it goes. It runs on a **demo folder area** the person picks: AP creates
`Inbox`, `Pending Invoices`, `Recorded Invoices` and `Paid Invoices` there.
A picked folder inside live AP data is refused. Every move is a rename
that cannot overwrite, logged before and after, undoable, never a delete,
and happens only on a person's confirm (hard rules 1 and 2).

Each piece is one or more PRs; "done" means the tests pass and Arko has
clicked it through on made-up data.

**D1. The demo folder area and the email Inbox.**
- Settings: pick the demo folder area; AP creates the four folders; refuse a
  folder inside live AP data.
- Inbox reads Outlook `.msg` emails and their attachments; each attachment
  is flagged as invoice or statement (a person can change the flag).
- The intake form (`AP_Design.md` §5.2); *Add Invoice* names the PDF and
  moves it from `Inbox` to `Pending Invoices`; Undo.

**D2. Match in the Inbox; statuses by hand.**
- The Match view: PO lines, receipts, GR. Selecting a GR that covers the
  invoice marks it Ready to Record automatically.
- Mark Ready to Record, Mark Paid and the other statuses set by hand from
  the Invoices list; every one written to History with the person's name
  and shown as "set by hand".

**D3. Record in SAP and Payments, on the demo folders.**
- Record in SAP: copy boxes, the SAP Document box, *Confirm Recorded*:
  stamp (checked before and after), move to `Recorded Invoices`, ledger,
  undo.
- Payments: a placeholder list of recorded invoices and *Mark Paid* by hand
  (who, date, SAP payment number typed or pasted): stamp, move to `Paid
  Invoices`.

**D4. Reminders, a rough draft.**
- The Reminders screen with the approved wording, per requestor, as drafts
  only (nothing sent); Test mode to Arko only comes with P7.

## The milestones after the demo

The demo uses the real pieces where they exist (the store, the Invoices
screen, editing, demo mode). What follows is the full build; P0 to P3 are
done or partly done (see `STATUS.md`).

## Milestones (P0 to P10)

Each milestone is one or more pieces; each piece is one branch and one
PR. "Done" means the tests pass on the branch head and Arko has seen it
work, on made-up data or on the sandbox (hard rule 1). Nothing touches
the live folders until P10.

**P0. Realign the repo.** (November 22, 2026)
- `CLAUDE.md`, `README.md`, this file and `STATUS.md` describe AP.
- `AP_Plan.md` written; older plans moved to `archive/`.

Done: merged.

**P1. The shell, in Orion.**
- Rename the Python package `apagent` to `ap`, keeping the CLI working as
  `ap`. This is a mechanical change and its own PR first.
- `pywebview` window; the pinned Orion files in `ui/vendor/orion/`; the
  Desktop App shell (title bar, nav rail with every screen of §3 as an
  empty view, light and dark); the PDF.js viewer showing a made-up PDF.
- An Inno Setup installer built by GitHub Actions on Windows, uploaded as
  a run artifact.

The design is `AP_Design.md` (§3 the window, §14 what P1 draws, §15 the
picks Arko confirms first). Every later screen follows the screens already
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
  ledger. (The demo's D1 to D3 do this on the demo folders first.)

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

- **WebView2** must be present (it is on Windows 11). The installer
  checks it.
- **Classic Outlook** may be replaced by the new Outlook (§11 of the plan);
  reminders then fall back to saved drafts.
- **OneDrive** can lock files or leave them cloud-only; every file
  action retries, then shows the problem.
- The tracker's columns are read by header name, never by letter.
