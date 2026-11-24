# AP: the plan

The spec for **AP**, a Windows app for Emovis NA's accounts payable (company
codes 1279, 1280, 1320, 1391). Decided by Arko on November 22, 2026. The
build order and done criteria are in `HANDOFF.md`; how each screen is
drawn in S4 Orion is in `AP_Design.md`; progress is in
`STATUS.md`.

This replaces the AP Agent plan (`AP_Automation_Plan.md`), which stays
the reference for the engine rules already built and reviewed (GR
calculation, PR/PO reading, naming, stamps, folders). Earlier drafts and
the options weighed are in `history/`.

Details marked **(to settle)** are discussed with Arko when that piece
is built (§13).

---

## 1. Why the app exists

- **Every invoice needs a PO and a GR before it can be posted in SAP.**
  A PR becomes a PO automatically under $5k; over $5k it is converted by
  hand and approved again. Approval takes about a week. Then the
  requestor must post a GR.
- Until then the invoice exists only outside SAP. It must not be lost,
  and the list of invoices received but not recorded is the basis for
  month-end **accruals**.
- Today that list is the AP spreadsheet, kept in step by hand with three
  folders (*Not Recorded In SAP*, *Recorded in SAP Awaiting Payment*,
  *Vendors' Files*) and with SAP. Every step is typed and checked three
  times. GRs and PO approvals are looked up one by one, and requestors
  are chased with the AP Reminder Emails tool.

**AP is the one record of every incoming invoice.** It names and files
the PDFs, works out each invoice's status from the daily SAP exports,
chases the right people, helps enter the invoice in SAP, stamps and files
the PDF when it is recorded and paid, and exports the AP spreadsheet
whenever it is wanted (for checkpoints, accruals and anyone who prefers
Excel).

What it never does: post in SAP, pay, invent an SAP number, or decide
GR = Yes any way other than by the calculation.

---

## 2. The workflow

```
 Outlook ──drag PDF──▶ Intake folder ──▶ Intake screen ──▶ AP database ◀── daily SAP exports
                                          (PDF + form)        │              (PO, GR, PR, vendors)
                                                              ▼
                           Pending (with flags) ──▶ Reminders to requestors (Outlook)
                                   │
                                   ▼  GR in place
                           Ready to Record ──▶ SAP entry helper (2nd monitor) ──▶ SAP number typed / pasted
                                                                                   │ confirm
                                                              stamp "SAP 5500…", move to Awaiting Payment
                                                                                   │
                           Paid (manual or batch payment file) ──▶ stamp "SAP 1500…", file in Vendors' Files
                                                              │
                       Metrics · Make AP Spreadsheet · month-end register and accrual list
```

1. **Intake.** Arko drags invoice PDFs from the AP emails into the
   **intake folder**. A later version may collect them from the mailbox by
   itself (§12).
2. **Intake screen.** The app lists everything in the intake folder. Each
   PDF opens in a full PDF viewer beside the intake form, holding the
   fields of today's AP spreadsheet (§4). On *Add Invoice* the PDF is
   named by the house rule and moved to the company's *Not Recorded In
   SAP* folder, and the invoice is in the database as **Pending**.
3. **Status and flags.** Each time the day's SAP exports are loaded, every
   open invoice's flags are worked out again: no PO, PR or PO pending
   approval, no GR, partial GR, vendor not set up, ready to record (§5).
   Nobody types a status.
4. **Reminders.** Per requestor, as the AP Reminder Emails tool does today,
   upgraded for invoices with several requestors or POs (AWS) (§6).
5. **Ready to Record.** Arko works down the list with the app on his
   second monitor: the PDF and copy boxes for everything SAP asks for
   (§7). He types the SAP document number. On *Confirm Recorded* the app
   stamps the PDF and moves it to *Recorded in SAP Awaiting Payment*. In a
   batch, he pastes SAP's list of documents posted.
6. **Paid.** Payment entered by hand (who, date, SAP payment number) or
   from a batch payment file. The app stamps the payment number and files
   the PDF in the vendor's folder (§8).
7. **Metrics and checkpoints.** Who has the most invoices without a PO,
   aging, the accrual list, *Make AP Spreadsheet* (§10).

Steps 5 and 6 are what Arko's two SAP skills do today (*apply SAP number*
and *apply SAP number payments*). The app takes them over.

---

## 3. Screens

The app is drawn entirely in **S4 Orion** (§11). Screens, in the nav rail:

| Screen | What it shows | What you do |
|---|---|---|
| **Dashboard** | Counts by status and flag, aging bands, oldest invoices, export dates, anything needing attention | Click through to any list |
| **Intake** | The intake folder's PDFs. One opens in the viewer with the intake form beside it | Fill in, *Add Invoice*, or mark *Not an Invoice* / *Duplicate* |
| **Invoices** | Every invoice: search, filters (status, flag, company, vendor, requestor, age), saved views | Open one: PDF, details, match, history |
| **Match** (in an invoice) | The PDF beside the SAP candidates: the vendor's PO lines (ordered, delivered, invoiced, open), receipts, the PRs and what they became, other invoices on the same PO, the GR check | Pick the PO line(s); the GR result follows from the calculation |
| **Reminders** | The chase list grouped by person, with drafts | Review, *Save Drafts* or *Send*, *Confirm Sent* |
| **Ready to Record** | Ready invoices, oldest first | Open the SAP entry helper; type or paste SAP numbers |
| **Payments** | Recorded invoices awaiting payment | Enter payments by hand or from a batch file |
| **Metrics** | Invoices without PO / GR by requestor, department and manager; days to approval and to GR; accrual totals | Export to Excel |
| **SAP Exports** | The loaded exports and their dates; vendor list | Load the day's exports |
| **Settings** | Folders, people and their emails (the Directory), managers, reminder wording, vendor folders, rules | |

The **PDF viewer** is a real one (PDF.js, the viewer inside Firefox):
pages, zoom, fit, rotate, search text, select and copy text. Copying from
the PDF straight into the form is the normal way to fill it.

---

## 4. Intake

### 4.1 The intake folder

One folder in the synced AP area, for example
`Accounts Payable\AP App\Intake` (location **to settle**). Arko drags PDFs
into it from Outlook; nothing else writes there. The app watches it and
lists new files at once. A file still syncing or locked by OneDrive waits
and is retried; it never crashes the app.

### 4.2 The intake form

The fields of today's AP spreadsheet that are known at intake. The exact
list, order and defaults are **to settle**:

- **Company**, **Vendor**, picked from the vendor list (SAP supplier ID and
  name). A vendor not in SAP can still be added; the invoice is flagged
  *Vendor Not Set Up* (§5).
- **Invoice #**, **Invoice Date**, **Currency**, **Tax**, **GST**, **QST**,
  **Amount** (credit memos as negative).
- **Description**, **Service Period**, **Requestor**.
- **PO / PR**: one or several numbers. Or, for an invoice that needs no PO,
  **GL** and **Cost Center or WBS** lines (never both on one line).
- **Passthrough**, **Project**, **Passthrough Month** and **Notes**, as in
  the spreadsheet.
- Date Received defaults to the day the PDF was added to the intake folder.

**Help while filling it in, never filled in silently:**
- the vendor is suggested from the PDF's text and the vendor list;
- PO numbers printed on the PDF are offered;
- the requestor comes from the PO's receptor, or from that vendor's last
  invoice;
- GL and cost center for non-PO invoices come from the vendor's earlier
  invoices.

A suggested value is marked until you accept or change it, as in the bank
rec app.

**Checks on *Add Invoice*:**
- a possible duplicate (same vendor and invoice number, or same vendor,
  amount and date);
- an invoice date in the future;
- a vendor whose remit-to differs from earlier invoices;
- the amount compared with tax plus net.

These are the checks already built (`check`).

### 4.3 Filing

The PDF is named by the house rule (`Vendor Inv. <#> m-d-yyyy $1,234.56`,
already built in `naming`) and moved from the intake folder to the
company's *Not Recorded In SAP*. It is never overwritten; a clash is shown
for you to resolve. The move is in the ledger before and after (§9.3).

---

## 5. Status and flags

**Status** is the stage: *Pending* → *Ready to Record* → *Recorded* →
*Paid*, or *Void*. **Flags** say why an invoice is still pending. All are
worked out from the invoice and the latest exports, never typed. A person
can add a manual flag with a note.

| Flag | When | Who is chased |
|---|---|---|
| **Vendor Not Set Up** | The vendor has no SAP supplier ID in the vendor list, or is marked as missing onboarding documents | Requestor (send the vendor form). The vendor list export, or a manual flag, decides **(to settle)** |
| **No PO** | No PR or PO given, and the invoice is not marked *No PO Needed* | Requestor |
| **PR Pending Approval** | A PR that has not become a PO yet (Requisition exports) | Requestor, to follow up with the approver |
| **PO Pending Approval** | A PO not yet released ("Awaiting Approval", or `-PA` in today's spreadsheet) | Requestor, to follow up with the approver |
| **No GR** | The PO's open GR (Delivered − Invoiced) does not cover the invoice | The PO's receptor, else the requestor |
| **Partial GR** | Some, but not enough, is received | Receptor |
| **PO Over-Invoiced** / **New PO Needed** | The rules already built (Decisions 19) | Requestor; listed for Arko |
| **Ready to Record** | Every line has its PO approved and its GR in place (within the tolerance: 0.5% of net, at most $25), or needs no PO | Nobody: it moves to the Ready list |

**The GR calculation is the engine already built and reviewed** (M2):
- PR → PO through the requisition exports;
- open GR shared oldest invoice first;
- the tolerance;
- GR Variance;
- receipts in the PO's currency.

**Several POs or requestors on one invoice (AWS and others).** An invoice
can have **lines**, each with its own PO, amount and requestor. For AWS,
the account → PO → owner map comes from the tracker's *AWS PO Tracker*
sheet, kept in the app. Each line gets its own flags. The invoice is Ready
only when every line is. Reminders go to each line's own person (§6).

---

## 6. Reminders

An upgrade of the AP Reminder Emails tool (`arko-EMOVIS/ap-reminder-emails`).
Its behaviour and wording are kept; Arko approved them and they work.

**Kept as they are:**
- one email per person, sent from the shared AP mailbox through classic
  Outlook, with the team signature;
- tables for Missing PO, Pending Approval and Missing GR, with the approved
  wording, placeholders and GR deadline line;
- invoice PDFs attached; none for pending approval;
- **Test / Draft / Send** modes, and **Confirm Sent**, which counts a
  follow-up only when Outlook's Sent Items shows it was sent;
- the spam guard: nobody is emailed twice within the set number of days,
  2 by default;
- the Directory (names to emails, looked up in Outlook when missing) and
  the send log.

**New:**
- **Several requestors or POs on one invoice:** each person gets only
  their lines, with the line amount and the full invoice for reference.
  No more "Check" because a row has two requestors.
- **The right person for each flag:** GR to the PO's receptor; PO and
  approval to the requestor; vendor setup to the requestor.
- **Managers copied** after a set number of reminders, or after a set
  number of days. The rule and the wording are **to settle**; managers are
  kept with the people in Settings.
- **No pasting:** the chase list comes from the database, and the
  follow-up count and date are kept per invoice and line.
- **History per invoice:** every reminder sent, to whom, and when.

Wording changes follow the reminder tool's rule: proposed with variations,
approved by Arko, then built.

---

## 7. Ready to Record and the SAP entry helper

Made for the second monitor while Arko enters invoices in SAP.

- **Left:** the invoice PDF.
- **Right:** copy boxes, one per value, in the order SAP's invoice screen
  asks for them:
  - company code, vendor ID;
  - invoice date, invoice # (reference), amount, currency, tax;
  - **text**: the subledger text convention, `<Vendor> Inv. <#>`, for
    example `AWS Inv. 82737`;
  - for PO invoices: **the PO numbers with their line items and the amount
    per line**;
  - for non-PO invoices: the GL lines (GL, amount, text, cost center or
    WBS, assignment, tax). *Add Line* splits an invoice; it cannot be
    copied until the lines add up.

  Amounts are copied as `1,234.56`, without currency signs.
- **The SAP Document box** under the entry: type the number (5500…) and
  click *Confirm Recorded*. The app sets Recorder and Date Recorded (you
  and today, which you can change) and stamps the PDF. It checks the
  stamp, moves the PDF to *Recorded in SAP Awaiting Payment*, and moves
  on to the next invoice.
- **Batch:** paste SAP's list of documents posted (for example `5500000758
  RE 08/03/2026 AceApplications Inv. 5674`). The app pairs each line with
  its invoice, shows the pairs, and after *Confirm* records them all as
  above. Anything it can't pair is listed, never guessed.
- **One at a time from anywhere:** the same box sits on every invoice's
  page, so an invoice found by search can be recorded there.
- **Checked against SAP:** when the Vendor Items export is loaded, a
  recorded number SAP doesn't show yet is greyed out as *Pending Match*,
  and turns *Matched* once it appears. This is the bank rec app's pattern,
  and the posted check is already built (M2).

**SAP's invoice screens differ from the JE screen** that the bank rec
app's helper serves (Arko, November 19). Before the helper is built, the
fields, their order and any pasteable line grid are mapped with Arko in
live SAP, with a test paste. The layout is then recorded the way the bank
rec app records its FB50 layout. **(to settle, needed for P5)**

---

## 8. Payments

- **By hand:** on an invoice or a selection, enter Payment Date, Paid By
  and the SAP payment number (1500…). Confirm.
- **From a batch payment file:** load it. The app pairs each payment with
  its invoices, shows the pairs, and confirms them all, as Arko's *apply
  SAP number payments* skill does today. The file layout is the one that
  skill reads.
- **Then the app:**
  1. writes the payment number on the stamp's second line;
  2. checks it;
  3. files the PDF in `Vendors' Files (Invoices & Payments)\<Vendor>\YYYY\MM YYYY`
     (1280: `YYYY\MM`), creating the year or month folder when missing.

  It never creates a vendor folder: a vendor with no folder waits for you
  to pick or approve one (built in M4: the vendor folder directory). 1280
  card purchases stay in their vendor folder (Decisions 32).
- AUTOPAY bills and voids (Paid By = N/A) are handled as in the
  spreadsheet.

---

## 9. Data

### 9.1 The database

One **SQLite** database on the editing laptop, **outside OneDrive**: a
database file that OneDrive syncs while it is written can be damaged.
Only the lock files and published snapshots go to SharePoint (§9.4).

It holds:
- invoices and their lines;
- documents (each PDF: path, fingerprint, stamps);
- matches;
- flags and statuses as last worked out;
- reminders sent;
- vendors and vendor folders;
- people (Directory, managers, editors);
- export loads;
- settings;
- a **history** of every change: who, when, field, old, new.

**Nothing is deleted:** a voided invoice is status Void.

The code reaches the database only through one store interface
(`ap/io/`), written so the same code runs on **Azure SQL Database** later
(§9.4).

### 9.2 Checkpoints and backups

- **Make AP Spreadsheet**: any time, a **new, dated** workbook in the
  tracker's own layout, with the `APInvoices` table, columns A to AK, the
  dropdown lists, the Status, Age, Aging Range and File Name formulas, and
  the GR Variance format. Slicers and pivots come from a template filled
  in through Excel, because a file library cannot create them. It never
  overwrites anything.
- **Automatic checkpoint:** the same workbook saved daily to SharePoint,
  so the manager and the team can view the state on any device.
- **Month-end register:** a frozen workbook at the cut-off date. It holds
  every invoice received by then and not yet recorded, with GL and cost
  center: the accrual list, kept as evidence.
- **Database backup:** a dated copy each day to SharePoint, never
  overwritten.

### 9.3 Files

PDFs stay in the SharePoint AP folders, which OneDrive syncs to the
laptop. The app moves and stamps them on a person's confirm only:
- the stamp is checked before and after;
- every move is a rename on the same drive (it can never overwrite);
- every file action is in the ledger before and after, so a stop halfway
  is finished or reported on the next start, and any move can be undone;
- a locked or cloud-only file is retried, then shown.

A daily **parity check** compares the database with the folders and with
SAP's Vendor Items export, and lists any mismatch (the sweep and the
posted check, already built). Keeping the folders, the database and SAP in
step becomes a report, not a chore.

### 9.4 Several people

Two stages. Both use the **same editing lock** behind one small interface
(`ap/io/`: who holds editing, take, heartbeat, release, take over), so
the screens do not change between them. Only one person edits at a time;
everyone else views the saved record. Every lock event (taken, released,
expired, taken over) goes in the history.

**Stage 1, now: a lock folder and published snapshots (no IT).**
- The live database stays on the editor's laptop, outside OneDrive (§9.1).
  The shared SharePoint folder `AP App\Shared` holds only the lock files
  and the published snapshots.
- **Settings → Editing:** *My Name* (default: the Windows user name) and
  *I Can Edit* on or off. A person with it off only ever views.
- **Lock files:** `AP App\Shared\Lock\editing.<name>.json` holds the name,
  machine, start time and a heartbeat refreshed every minute. Each person
  writes only their own file, so OneDrive never makes conflict copies.
- **Opening the app:** it reads the lock folder. Another person's fresh
  flag means view only, with the banner "Arko is editing since 9:42" and
  *Ask to Edit*. No fresh flag means *Start Editing* is offered.
- **Start Editing:** write the flag, wait a few seconds, read the folder
  again. If another fresh flag appeared meanwhile, the earlier time wins
  (a tie goes to the name that sorts first) and the other app returns to
  view only. Then it loads the newest snapshot as the working database.
- **Publishing:** while editing, the app publishes a new **dated
  snapshot** every few minutes and on *Done Editing*. Never overwritten
  (hard rule 2). Viewers open the newest snapshot, read only.
- **Done Editing / closing the app** publishes a last snapshot and removes
  the flag. *Hand Over* is the same, then the next person takes it.
- **A crash or a closed laptop:** the heartbeat stops and the flag is stale
  after about 5 minutes. Another editor may then *Take Over* (a confirm).
  They start from the last snapshot; the first editor's unpublished work
  stays on their laptop and is offered to them when they return.
- **No connection to SharePoint, or a lock that cannot be read:** view
  only, and the app says so. Unsure means no editing.
- **Honest limits:**
  - a flag takes seconds, sometimes a minute or two, to reach another
    laptop (OneDrive sync), so two people pressing *Start Editing* inside
    that window could both win. The recheck makes it rare; with two
    editors it is accepted. Stage 2 has no such gap;
  - viewers see the last published snapshot, not every keystroke;
  - the name is a setting, not a sign-in, so it stops accidents, not
    misuse.
- A daily checkpoint workbook (§9.2) still goes to SharePoint for anyone
  without the app.

**Stage 2, when the first version has proved itself: Azure SQL Database
with Microsoft Entra ID sign-in** (Arko, November 24, 2026: Azure is in
for the app; the November 19 "no Azure" decision, Decisions 34, was for
the AP Agent).
- **One small Azure SQL database** (under 1 GB). It is reachable from
  anywhere with the company Microsoft account (SSO and MFA): no VPN and
  no office. The app connects with Microsoft's SQL driver using Entra
  sign-in; no database password in a file.
- **Access by Entra group:** *AP Editors* (Arko, his manager) and *AP
  Viewers*. Viewers have read-only database rights, so they cannot write
  even by mistake. IT manages membership.
- **Viewers are never blocked.** Any number read at once; each sees only
  saved data, because every save is one transaction. The app refreshes
  every 15 to 30 seconds and when the window regains focus (live within
  seconds, not instant).
- **The lock is a row in the database:** who, since when, heartbeat
  (about every 30 seconds; stale after about 2 minutes). *Start Editing*
  is one atomic step, so two clicks at once give exactly one winner and
  the other sees "Arko is editing since 9:42". Hand Over, Ask to Edit and
  Take Over work as in stage 1.
- **The database enforces it:** every save checks "do I still hold the
  lock?" in the same transaction, so a bug, an old app version or a second
  window cannot write without it. The same lock gates file moves and
  stamps (not database changes). A refused save keeps the person's entry
  on screen: "You're no longer the editor."
- **No connection:** the app opens the last copy it saw, view only, and
  says so.
- **PDFs stay in the SharePoint AP folders.** OneDrive syncs them
  separately, so a viewer may see an invoice Recorded a moment before its
  stamped PDF arrives; the app shows "file syncing", not an error.
- **Backups:** Azure SQL's point-in-time restore, plus the app's own daily
  export to `AP App\Backups`, so Arko always holds a copy he can open.
- **Moving across:** stage 1's database is imported once; the code is
  written once (SQLAlchemy Core) and runs on SQLite and Azure SQL, and
  the tests run on SQLite.
- **What IT does:** create the database; create the two Entra groups and
  database roles; decide the network rule (usually a public endpoint
  limited to the company's sign-ins; a firewall allowlist or private
  endpoint brings the VPN back); probably a one-time Entra app
  registration for the desktop sign-in. The request is drafted in
  `docs/history/AP_App_Plan_2026-11-19.md` §16.3 (written for SQL Server;
  reword it for Azure SQL).
- **What Arko does:** send IT that request, run the one-time import, and
  assign the roles. Rough cost is the small serverless or basic tier;
  IT confirms it.
- **If IT says no:** stay on stage 1.

---

## 10. Metrics

From the database at any time, each exportable to Excel:
- open invoices by flag, **by requestor, by department and by manager**:
  who has the most invoices without a PO, or without a GR;
- aging bands (0–9, 10–19, 20–29, 30+ days, as in the reminder tool);
- days from receipt to PO approval, to GR, to recording, to payment;
- reminders sent per person and how long they took to act;
- received-not-recorded total per company, GL and cost center (accruals);
- invoices per vendor and per month.

---

## 11. Technology

- **A native Windows app:** its own window, icon, Start menu entry and
  installer, with no browser or address bar, and it works offline.
  `pywebview` opens a Windows window with WebView2 (the Edge engine built
  into Windows 11) inside, and the screens call the Python engine
  directly. Nothing listens on the network.
- **S4 Orion, fully** (`github.com/4RK0S4H4/s4-orion`):
  - its built files (`orion.css`, `orion.js`, `icons.js`, `m3color.js`,
    Inter), pinned to one Orion version in `ui/vendor/orion/`, **never
    edited for this app**;
  - its Desktop App shell (`data-window`, `data-density="auto"`, title
    bar, nav rail, panes that scroll on their own), with light and dark
    following Windows;
  - Title Case labels and the `s4-orion` skill's rules.

  The app's own CSS uses Orion tokens only. A change Orion needs is made
  in the Orion repo, and the app takes the new version. The accent is the
  bank rec app's Emovis pink, seed `#ce0057`, variant `fidelity`, as an
  Orion brand file (Arko, November 22). How every screen is drawn is in
  `AP_Design.md`.
- **PDF.js** for the viewer, inside the WebView, styled with Orion.
- **Python engine:** the M1 to M6 modules (exports, matching, GR, naming,
  checks, stamps, vendor folders, sweep, posted, ledger), kept and tested.
  Business logic stays plain data, with no I/O.
- **Outlook:** classic desktop Outlook, through `pywin32`, as the reminder
  macro does. The new Outlook has no such route; if the laptop moves to
  it, reminders fall back to drafts saved as files.
- **Installer and updates:** an Inno Setup installer, per user, with no
  admin rights. Releases are built by GitHub Actions on a clean Windows
  machine after the tests pass. The app checks this repo's releases with
  a read-only GitHub token kept in Windows Credential Manager, offers *Update
  Now*, backs up the database first, and can go back to the previous
  version. There is no code signing (Arko, November 19); each download is
  checked against its published checksum.

---

## 12. Later

- **Collecting from the mailbox:** read the AP mailbox through Outlook,
  or a Power Automate flow if IT allows it, that saves attachments to the
  intake folder.
- **Azure SQL Database** with Entra sign-in, for several people from
  anywhere (§9.4 stage 2).
- **Claude pre-fill:** the question/answer files already built (M3) used
  as an optional "read this invoice" step at intake, answered in a Claude
  Code or Cowork session. Claude's answers are suggestions, checked, never
  trusted.
- **Approvers:** if an export shows who must approve a PR or PO, remind
  the approver directly.

---

## 13. Open details (to settle with Arko, each before its piece)

1. **Intake fields:** the exact list, order and defaults (§4.2). Before P3.
2. **Intake folder location** (§4.1). Before P3. *Pick:* `Accounts
   Payable\AP App\Intake` in 1391's synced area, beside the other AP
   folders.
3. **Vendor list:** a vendor master export from SAP for *Vendor Not Set
   Up*, plus a manual "onboarding documents missing" flag (§5). Before
   P4. *Pick:* both.
4. **Managers copied on reminders:** after how many reminders or days,
   and the wording (§6). Before P7. *Pick:* from the third reminder, or
   from 20 days.
5. **SAP entry screens:** map them in live SAP with a test paste (§7).
   Before P5.
6. **Batch payment file:** a sample with made-up numbers, for the layout
   (§8). Before P6.
7. ~~Seed colour~~ **Settled** (November 22): the bank rec app's pink,
   `#ce0057`, variant `fidelity` (`AP_Design.md` §2.1).
8. **Originals:** keep an unstamped copy of each PDF before its first
   stamp? Before P5. *Pick:* yes, in `AP App\Originals`, never deleted.
9. **Going live:** from which day the app is the record and the
   spreadsheet is archived (after a period side by side). Before P10.
10. **Editing lock (§9.4):** the numbers to confirm: heartbeat every
    minute, stale after 5 minutes, snapshot every few minutes while
    editing. Before P2 ships to a second person. *Pick:* as written.
11. **Azure SQL request to IT (§9.4 stage 2):** who asks, whether IT
    allows a public endpoint limited to company sign-ins, and the Entra
    app registration. After the first version has proved itself.
