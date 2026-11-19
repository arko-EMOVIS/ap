# AP App: plan (draft for Arko, November 19, 2026)

**Status: direction agreed, nothing built** (Arko, November 19, 2026:
"no need to start building yet"). Revised the same day with his answers
1 to 4, 10 to 18 (§12). It replaces the
Production Phase of `AP_Automation_Plan.md` (§7), which is off: no Azure
hosting and no Claude API for now (Arko, November 19, 2026). The Local Phase
engine (M1 to M6) is kept and becomes the engine under the app.

**Built in two stages** (§10):

- **Stage 1** is a helper app beside the spreadsheet, which stays the
  record: paste rows in, match visually, get the SAP entry and the tracker
  values as copy boxes (§14, §15).
- **Stage 2** moves the record into the app (§3 to §9, §16).

Sections 1 to 9 describe the end state. What stage 1 builds is in §14.
Why this shape, and the alternatives weighed, are in `AP_App_Options.md`.
Open questions are in §12, each with Claude's pick.

---

## 1. What the app is

One program on Arko's laptop that takes over the work done today in the
tracker spreadsheet, the AP folders and the reminder workbook:

1. **Inbox:** every incoming invoice lands in one place, named and checked.
2. **Three-way match:** the PDF and the SAP candidates side by side. You
   pick the PR, PO and goods receipt; the program does the arithmetic.
3. **The AP book:** the record of every invoice from received to paid,
   replacing the tracker (after a period running side by side, §9).
4. **Recording and payments:** you type the SAP number when you record or
   pay; the app stamps the PDF and moves it to the right folder at once.
5. **Reminders:** the chase list, the emails and the send log, sent
   through Outlook on the laptop. This replaces the *AP Reminder Emails*
   macro.
6. **Several people:** Arko or his manager edits, one at a time; anyone
   with the app views (§3).
7. **A Windows app** in Arko's S4 Orion design language, installed and
   updated from GitHub releases (§2, §13).

What it never does (unchanged from the plan's §1.3): post in SAP, pay,
invent an SAP number, or decide GR = Yes any way except by the calculation.

### 1.1 Compared with the agent idea

| | AP Agent (Cowork / Claude Code runs) | AP App |
|---|---|---|
| Who does the matching | Claude suggests, you check a spreadsheet | You pick on screen, the program checks the math |
| Needs Claude to run | Yes, every run | No. Claude is an optional "pre-fill" button (§8) |
| Speed | A run takes minutes; then review | Instant; the exports are loaded once |
| Same answer twice | Not always | Always |
| Where the record lives | The tracker (the program never writes it) | The app's AP book |
| Several people | Through the tracker | Built in: one editor at a time, anyone views |
| What the backtest says | Reading invoices: good. PR/PO: 42% | Puts you on PR/PO, the weak spot |

### 1.2 What carries over from M1 to M6

Most of the engine is kept; the app is a new front end and a new store.

| Kept as is | Changes | Retired (kept in the repo, not used by the app) |
|---|---|---|
| SAP export loaders, PR/PO reading, GR calculation and tolerance (`exports`, `match_rules`, `money`) | Intake (`collect`, `filing`): files into the Inbox first (§5.1) | *AP Review.xlsx* and the planned "one review workbook" (the app replaces it) |
| Naming, duplicate and sanity checks (`naming`, `check`) | Moves: done by the app on your click, not by batch files (§6) | *Moves - <company>.bat* (kept as a fallback only) |
| Stamping and its checks (`stamp`) | Reminders: sent by the app (§7) | Production Phase §7 (Graph, Azure, AP Agent account) |
| Vendor folder directory, sweep, "posted in SAP" check (`vendor_folders`, `sweep`, `posted`) | The tracker reader becomes a one-time importer (§9) | |
| Ledger and run lock (`ledger`, `run_lock`) | | |
| Scorecard (`scorecard`), to keep measuring | | |

---

## 2. How it is built: a Windows app drawn in S4 Orion

Arko's wishes (November 19, 2026): a **native Windows app**, not a generic
web app, in **his own design language, S4 Orion**
(`github.com/4RK0S4H4/s4-orion`). The two pull in different directions, so
the choice is written out here.

### 2.1 What S4 Orion is, technically

S4 Orion is Material 3 Expressive with Arko's own layer on top: Inter, Solar
icons, monochrome by default, glass on floating chrome only, and springy
motion. It is **written in HTML, CSS and JavaScript**: about 80 components
(`orion.css`, `orion.js`), with its values kept as platform-neutral design
tokens (`tokens/src/*.tokens.json`). It already has a **desktop layer** for
exactly this case (decision 0043, `components/desktop`, template
`desktop-app.html`): the window never scrolls as a page, a title bar drags
the window, controls are mouse-sized (`data-density="auto"`), rows have
right-click menus and actions have keyboard shortcuts. Its own docs name
installed desktop apps as a target.

### 2.2 The three ways to make it a Windows app

| | **A. Windows app shell, Orion inside (pick)** | B. Fully native controls (WinUI 3, C#) | C. Qt / QML (Python) |
|---|---|---|---|
| What you get | An installed app with its own window, icon, Start menu entry, taskbar, installer and updater. The inside is drawn by WebView2, the Edge engine built into Windows 11 (how the new Outlook, Teams and VS Code are built) | Windows' own Fluent controls | Qt's own controls, drawn by Qt |
| Looks like S4 Orion | **Exactly**: the real `orion.css` and `orion.js`, with every component, motion and glass | No. Fluent controls look like Windows. Orion would have to be redrawn control by control in XAML, fighting Fluent | Only after rebuilding all ~80 components in QML. A second copy of Orion that drifts from the first |
| The Python engine (M1 to M6) | Runs inside the app, as is | Rewritten in C#, or run as a separate helper program | Runs inside the app, as is |
| Cost | Lowest | Highest (engine rewrite plus Orion rebuild) | High (Orion rebuild) |
| Runs offline, no browser, no web address | Yes | Yes | Yes |

**Claude's pick: A.** It is the only way to get S4 Orion as it is, because
Orion *is* CSS and JavaScript, and it keeps the engine we already tested.
"Native" here means everything you touch as a Windows user:
- its own window and icon, pinned to the taskbar, in the Start menu;
- installed and updated like any program;
- no browser, no tabs and no address bar, and it works offline;
- Windows' own file dialogs, notifications and Credential Manager;
- Outlook on the same laptop;
- the Windows title bar (or Orion's own title bar, `.s4-titlebar`, which
  makes room for the window buttons).

What it does not do is use Windows' Fluent controls. Those would make it
look like Windows instead of Orion. (Confirmed by Arko, November 19,
2026; §12, question 10.)

### 2.3 The pieces

- **Shell:** `pywebview`, a Python library that opens a real Windows
  window with WebView2 inside and lets the page call Python functions
  directly. There is no web server for anyone to reach and nothing on the
  network. The app is packaged with PyInstaller and installed with an Inno
  Setup installer, per user, so no admin rights are needed (§13).
- **Screens:** plain HTML with S4 Orion's built files (`orion.css`,
  `orion.js`, `icons.js`, `m3color.js`, `inter-variable.woff2`), copied
  into the app at a pinned Orion version (`ui/vendor/orion/`, with the
  version and the licences: Inter OFL, Solar icons CC BY 4.0, credited on
  the About screen). They are **never edited for this app.** The app's own
  CSS uses Orion's tokens only. A change Orion needs is made in the Orion
  repo, and the app takes the new version.
- **Look:** Orion's Desktop App template (`data-window`,
  `data-density="auto"`, title bar, nav rail, panes that scroll on their
  own), monochrome unless Arko picks a seed colour, light and dark
  following Windows.
- **PDFs:** shown by WebView2's built-in PDF viewer inside the match
  screen.
- **The AP book is a SQLite database:** one file, no server, read by the
  Python standard library. Every change is a transaction with an entry in
  a history table: who, when, which field, old value, new value. Nothing is
  ever deleted: a voided invoice gets status N/A.
- **Business logic stays plain data (pydantic) with no I/O,** as today.
  The store, the files, Outlook, the SAP exports and the updater each sit
  behind a small interface in `apagent/io/`, so the future SAP integration
  or a shared server can replace one piece without rewriting the rest.
- **The engine and the CLI stay.** Every action a screen performs is a
  tested Python function first, so it can be tested without the window.
  The screens are checked with Playwright against WebView2's engine
  (Chromium), the way Orion checks its own pages.

---

## 3. Two editors, one at a time; anyone can view

*Stage 2.* If IT provides a shared database (§16), it replaces the file
publishing and hand-over below. The editing rules stay the same.

Arko (November 19, 2026): **one editor at a time.** Arko is the main
editor; **his manager must be able to edit and view readily** too. IT
allows installing the app on their laptops.

### 3.1 Why not just put the database on SharePoint

A database file that OneDrive syncs while two laptops write to it gets
damaged or split into "conflicted copies". That is the main risk to the
whole design, so the app never writes a database inside a synced folder.

### 3.2 The design

```
Editing laptop (outside OneDrive)            SharePoint (synced to everyone)
  AP Book\ap-book.sqlite   ── publish ──▶    AP App\Published\ap-book.sqlite
  (the only copy anyone writes)                        \published.json   (version, who, when, editing lock)
                                                       \AP Status.xlsx   (Excel view, §3.5)
                                             AP App\Requests\            (edit requests, §3.3)
                                             AP App\Backups\ap-book <date>.sqlite (one a day)
```

- **The editor** works on the AP book on their own laptop, outside
  OneDrive.
- **Publishing:** after every saved change, the app makes a consistent
  copy of the book (SQLite's backup function), writes it under a
  temporary name in `AP App\Published`, and only then renames it into
  place. A half-synced file is never presented as the book.
  `published.json` records the version number, who holds editing, and a
  heartbeat the editor's app updates every minute.
- **Everyone else** opens the app in view mode (the default when someone
  else holds editing). It copies the published book to a temporary
  folder, opens it read-only, and shows the same screens with the edit
  buttons greyed out and a line saying who is editing. It refreshes when a
  newer version arrives.

### 3.3 Passing editing between Arko and his manager

| Situation | What happens |
|---|---|
| Nobody is editing | *Start Editing* takes it at once. |
| Arko is editing; his manager wants to | Manager clicks *Ask to Edit*. Arko's app shows "<name> asks to edit" with *Hand Over* and *Not Now*. *Hand Over* saves, publishes and releases; the manager's app takes editing as soon as that version has synced (usually under a minute; the app waits for the exact version, never an older copy). |
| Arko's app is idle | Editing is released by itself after **15 minutes** without use, and when the app closes. A waiting request is answered by this. |
| Arko's laptop is asleep or off with the app open | The heartbeat stops. After **15 minutes** without one, the manager can *Take Over*, with a confirmation, written to the history. |
| Arko's app wakes after a take-over | It sees a newer version by someone else and switches to view mode. Because every change is published as it is saved, there is normally nothing left over. Anything that is left over is saved to a separate file for review, never merged by itself. |

Only people on the editors list (Arko and his manager, kept in the book)
can edit. Anyone else with the app only views. Recorder, Paid By and
Reviewed By are filled from whoever is editing, for them to confirm (§11).

**What the manager's laptop needs:** the app, and the AP folders synced
by OneDrive as on Arko's laptop, because stamping and moving PDFs happens
on the editing laptop (§12, question 11).

### 3.4 Backups

One dated copy a day in `AP App\Backups`, never deleted, plus the full
change history inside the book. Any invoice can be shown as it was on any
day. A copy is also taken before every app update (§13).

### 3.5 The Excel view

`AP Status.xlsx`, written fresh with each publish, for anyone without the
app and for Excel work. It has the tracker's columns in the tracker's order
plus Status, SAP Doc #, SAP Payment # and a link to the PDF, with one sheet
each for All, Pending, Ready to Record, Awaiting Payment and Chase List. It
is a *view*: changes typed into it are ignored, and a banner row says so.
Arko agreed on November 19, 2026 that the published book and this file may
be replaced on each publish, with the daily backup kept.

**Make AP Spreadsheet** (Arko, November 19): at any time, a button makes a
**new, dated** workbook in the tracker's own layout. It has the
`APInvoices` table, columns A to AK in order, the same dropdown lists,
the Status, Age, Aging Range and File Name formulas, and the GR Variance
format. It is a full copy of the record to open, filter, send or keep.
Slicers and pivots cannot be created by a file library, so the workbook is
made from a template that already has them, filled in through Excel, and
saved as a new file. It never overwrites anything.
---

## 4. What the AP book holds

| Record | What it is | Replaces |
|---|---|---|
| **Invoice** | One row per invoice: every tracker column (Date Received to Paid By), plus Status, Reviewed By, SAP Doc #, SAP Payment #, GR Variance, Agent Notes, file path | A tracker row |
| **Match** | The PO line(s) and the receipt(s) an invoice is matched to, with the amounts and the GR calculation as it stood when you matched it | The PR/PO and GR cells |
| **Document** | Each PDF: where it is, a fingerprint of its content, which stamps it carries | Finding files by name |
| **Email** | Each email collected: sender, subject, date, attachments, what it was (invoice, statement, reminder, not AP) | `00 Inbox` and `_agent` records |
| **Reminder** | Each reminder sent: when, to whom, which invoices, result | # of Follow-Up Attempts, Follow-Up Date, the macro's Send Log |
| **Vendor** | Vendor master from SAP, the team's short names, the vendor folder | The vendor folder directory and the learned names |
| **People** | Names, role (editor / viewer), email; the reminder Directory | Dropdown lists, `tblDirectory` |
| **SAP exports** | Which exports were loaded, of which day | `SAP Exports` folder checks |
| **History** | Every change: who, when, old, new | Nothing (the tracker has none) |

Status flow as in the plan's §3.1, set by the app from what is filled in,
never typed:

```
Inbox ─accept─▶ Review ─reviewed─▶ Pending ──GR = Yes / PO N/A──▶ Ready ─SAP Doc #─▶ Recorded ─SAP Payment #─▶ Paid
                                                                                              (any) ─void─▶ N/A
```

Inbox items that are not invoices (statements, remittances, portal links,
reminders from vendors, not AP) are kept with what they were. They never
become an invoice unless you choose so.

Employee email addresses and vendor bank details are in the book, which is
on the laptop and in SharePoint like the tracker today. **Never in git**
(hard rule 7).

---

## 5. The screens

Each screen is described by what it shows and what you do. The exact
layout is agreed with Arko before it is built (§10, "Before the first
screen").

### 5.1 Inbox

- **Shows:** every new email and PDF since the last intake: sender,
  subject, what the program thinks it is, the company, vendor, invoice #,
  amount and any flag (possible duplicate, wrong Emovis entity, bank
  details changed, portal link only).
- **Intake:** `00 Inbox` .msg files as today (M3's collect). Reading the
  mailbox directly through Outlook comes later (§7.3).
- **You:** *Accept* (it becomes an invoice in Review; the PDF is named
  and copied into the company's *Not Recorded In SAP*), *Not an invoice*
  (with the reason), *Duplicate of …*, or *Split* (one email, several
  invoices).
- This click is the review step from Decisions 19: nothing reaches *Not
  Recorded In SAP* until a person accepts it.

### 5.2 Invoices (the tracker's replacement)

- **Shows:** the full list, like the tracker, with filters (status,
  company, vendor, requestor, age) and saved views: *Pending*, *Ready to
  Record*, *Awaiting Payment*, *30+ days*, *My reviews*.
- **You:** open any row in the match screen; export what you see to
  Excel.

### 5.3 Match (the three-way match screen)

The screen where most of the work happens. (The sketch uses the
AceApplications 5787 case from the scorecard, where the team used a newer PO
than the printed one. The amounts are made up for the illustration.)

```
┌──────────────────────────────┬──────────────────────────────────────────┐
│                              │ Invoice  AceApplications  Inv. 5787       │
│                              │ 1391 · USD · 11/02/2026 · net 18,400.00   │
│        the invoice PDF       ├──────────────────────────────────────────┤
│                              │ PO lines for this vendor (open first)     │
│                              │  PO 4500921521/10  printed on invoice     │
│                              │     ordered 50,000  delivered 50,000      │
│                              │     invoiced 50,000  open GR 0.00     ✗   │
│                              │  PO 4500943389/10                         │
│                              │     ordered 60,000  delivered 18,400      │
│                              │     invoiced 0      open GR 18,400.00 ✓   │
│                              ├──────────────────────────────────────────┤
│                              │ GR check: open 18,400.00 − net 18,400.00  │
│                              │ = 0.00 → GR Yes (tolerance 25.00)         │
│                              ├──────────────────────────────────────────┤
│                              │ Requestor · Notes · Reviewed by           │
└──────────────────────────────┴──────────────────────────────────────────┘
```

- **Shows:** the PDF on the left. On the right: the invoice fields
  (editable), then the candidates from the SAP exports: the vendor's PO
  lines (ordered, delivered, invoiced, open GR, status), any requisition
  printed on the invoice with the PO it became, the goods receipts on the
  chosen PO, and other open invoices already on that PO.
- **You:** click the PO line(s) that go with the invoice. The GR result
  appears at once: Delivered − Invoiced vs. net amount, tolerance 0.5%
  capped at $25 (§12.1 #5), with the over-invoiced, shared-PO and
  "new PO needed" rules already built in M2. **GR = Yes comes only from the
  calculation** (hard rule 4); you can set No, Partial or N/A, never Yes by
  hand. Then *Mark reviewed*.
- **AWS invoices:** the account-to-PO map is in the app (from the
  tracker's *AWS PO Tracker* sheet). It splits the invoice per account as
  M3 does.
- When the SAP exports are older than today, a banner says so and the GR
  result is marked as of that date.

### 5.4 Record (Ready to Record)

- **Shows:** every Ready invoice, oldest first, with the PDF one click
  away.
- **You:** record in SAP as today, then type the SAP Doc # (55000…) on
  the row, or paste the lines SAP lists after posting (the same text the
  *apply SAP number* skill takes, for example `5500000758 RE 08/03/2026
  AceApplications Inv. 5674`). The app matches each line to its invoice
  and shows the pairs. You confirm.
- **Then the app:** checks the number's shape and that no other invoice
  has it; sets Recorder (you) and Date Recorded (today) for you to
  confirm or change; stamps "SAP 5500…" with the blank payment line;
  checks the stamp; moves the PDF to *Recorded in SAP Awaiting Payment*
  (§6). Each step is in the ledger. A failure stops that invoice only and
  says why.
- **Help from SAP:** when the Vendor Items export is loaded, the app
  suggests SAP Doc #s it can see are already posted (M2's `posted`), for
  you to confirm. It never fills one in by itself.

### 5.5 Payments

- **Shows:** Recorded invoices awaiting payment.
- **You:** load the batch payment file (as the *apply SAP number
  payments* skill reads it) or type the SAP Payment # (1500…), Payment
  Date and Paid By. The app shows each payment matched to its invoices;
  you confirm.
- **Then the app:** adds the payment number on the stamp's second line,
  checks it, and moves the PDF to *Vendors' Files\<Vendor>\YYYY\MM YYYY*
  (1280: `YYYY\MM`, Decisions 4), creating the year or month folder if
  missing. It never creates a vendor folder: an unknown vendor waits on
  *For You* until you pick or approve the folder.

### 5.6 Reminders

- **Shows:** the chase list (M5's rules: missing PO goes to the
  requestor, missing GR to the PO's receptor, last chased 2+ days ago,
  credit memos and "Check" owners never sent), one draft per owner with
  the invoices and their PDFs attached.
- **You:** look at the drafts, untick any row, then *Save as drafts* or
  *Send*, from the shared AP mailbox, in Test mode (to yourself) until
  you trust it.
- **Then the app:** sends through Outlook on the laptop (§7), writes the
  send log, and adds a follow-up attempt to each invoice. Nobody is
  chased twice in one cycle.
- The reminder Directory (names and emails) is kept in the app and looked
  up in Outlook when a name is missing, as the macro does.

### 5.7 For You

Everything that needs a person: possible duplicates, bank detail changes,
unknown vendor folders, files not where the book says, a move or stamp that
failed, stale exports, PO in doubt (on Hold, other supplier, company or
currency), credit memos without a cancellation receipt.

### 5.8 Set-up

Load SAP exports (the newest of each kind in `SAP Exports`, with their
date shown), vendor folders and short names, people and roles, the
reminder wording. Rules that Arko may change (tolerance, intervals, naming)
stay in `rules/` files as today.

### 5.9 History

Per invoice: every change, stamp, move and reminder, with who and when.

---

## 6. Moving and stamping files safely

The app moves files itself, on your click (Decisions 19). The batch
files retire. The safety rules from §6.3 carry over, now checked by the app
before each move:

1. **Stamp first, then move,** as today. The stamp is checked before and
   after (§4.1 #12). A PDF that is signed or cannot be stamped safely is
   not touched and goes to *For You*.
2. **Before a move:** the file is where the book says and its fingerprint
   matches; the target folder exists (except year/month folders, which
   are created); no file of that name is already there.
3. **The move is a rename on the same drive.** Windows refuses it if the
   target exists, so it can never overwrite. Nothing is deleted.
4. **Ledger before and after.** If the app stops mid-way, the next start
   finishes or reports the half-done step. Every move can be undone from
   the history (*Move back*).
5. **OneDrive:** a locked or cloud-only file is retried, then put on
   *For You*. It never crashes the app.
6. **Only inside the configured root:** the sandbox in Stage A, the live
   AP folders only after the criteria in §9.

The original of every PDF is kept, unstamped, in `AP App\Originals`
(never deleted), so a bad stamp can always be undone (§12, question 5).

---

## 7. Email

### 7.1 How

The reminder macro already sends through **classic desktop Outlook**
on the laptop. The app uses the same route from Python (`pywin32`): no
Azure and no app registration, and it sends as whatever the laptop's
Outlook can send as (the shared AP mailbox, as the macro does). **The
"new Outlook" for Windows has no such route.** If the laptop moves to it,
sending falls back to saving `.msg` drafts in a folder for you to send
(§12, question 6).

### 7.2 Sending reminders (stage 2, S2.4)

As in §5.6. Test mode and Draft mode first, Send only after you have seen
it work.

### 7.3 Reading the mailbox (later)

The app can read the AP mailbox's folder through the same Outlook route,
so no one saves `.msg` files by hand. Each email is read once (remembered
by its Outlook ID) and the app never deletes or moves mail in Outlook.
This needs IT's OK first.

---

## 8. Claude (wish list)

- **Without Claude** the app does everything in §5. The invoice fields are
  pre-filled where rules can do it: vendor from the sender and the vendor
  master, PO numbers and invoice # from the PDF text, the amount when the
  PDF states it clearly. The rest you type with the PDF beside you.
- **With Claude, now:** an optional *Pre-fill with Claude* step uses the
  question/answer files already built (§4.2 of the plan). The app writes
  the questions for the new Inbox items; you run a Claude Code or Cowork
  session to answer them; the app checks the answers (pydantic plus the
  §4.1 #4 checks) and shows them as suggestions. Claude's PO ideas still
  go to Agent Suggestion, never into PR/PO.
- **With the Claude API, if allowed later:** the same slot, called
  directly. Nothing else changes.

---

## 9. From the tracker to the app

1. **Stage A, sandbox (as now).** The app works on the sandbox copies of
   the AP folders. The book is first filled from the Beta tracker copy:
   all 1,643 rows with their status. The import is checked by count and
   status against the tracker, and each row is linked to its PDF the way
   the sweep finds it. The tracker is read, never written (hard rule 3).
2. **Running side by side.** Arko works in the app on the sandbox while
   the team keeps the real tracker. The scorecard compares the two. The
   criteria to go live are those of §6.6, plus: no wrong stamp or move in
   the sandbox, hand-over tested, Excel view seen by the team.
3. **Live (Stage B), with Arko's OK.** The book is refreshed from the
   live tracker (read with his OK) and pointed at the live AP folders.
   From that day the app is the record:
   - the tracker is kept, renamed "… (archived <date>)", and nobody
     types in it any more;
   - the team views the Excel view or the app;
   - the reminder macro is no longer used.
4. **Anyone who wants Excel** has `AP Status.xlsx`, and every screen can
   export what it shows.

---

## 10. Build order

**Two stages** (Arko, November 19, 2026; `AP_App_Options.md` §5).

- **Stage 1:** a helper app beside the spreadsheet, which stays the record
  (§14).
- **Stage 2:** the move to the app as the record, with the spreadsheets as
  backups to view quickly.

Stage 2 is decided after stage 1 has been in daily use. One piece per
session, branch and PR, tests first for arithmetic and file safety, and an
independent review for anything that touches money, stamps, moves, the
record or updates.

### Stage 1: the helper app

| # | Piece | Done when | Review |
|---|---|---|---|
| **S1.0** | **Shell prototype:** an app window with the pinned Orion files, the Desktop App shell (title bar, nav rail, light and dark), made-up invoices and a PDF beside them, built into an installer | Arko installs it and says it feels like the Windows app he wants. If not, §2 is decided again | no (made-up data) |
| **S1.1** | **Paste and Work List:** paste tracker rows, load the SAP exports, find each row's PDF (read only), the laptop database, daily backup | Arko pastes the sandbox Beta tracker's open rows; every row shows with its PDF, or says why not | yes (reading the tracker's columns right) |
| **S1.2** | **Installer and updates** (§13), so later pieces reach the laptop by *Update Now* | An update from 0.1 to 0.2 and a roll back on Arko's laptop | yes (updates) |
| **S1.3** | **Match screen** with *Copy for Tracker* | Arko matches 20 Pending invoices and agrees with every GR result and every copied block | yes (GR) |
| **S1.4** | **SAP entry helper** (§15): PO copy boxes; non-PO lines with suggestions and *Remember This* | Starts only after the screens are mapped in live SAP (question 19). Done when 5 PO and 5 non-PO invoices are entered in SAP from it without retyping | yes (amounts, layout) |
| **S1.5** | **Dashboard** from the last full paste, with Excel export | Arko and his manager agree the numbers with the tracker's pivots | no |
| **S1.6** | *Optional, with Arko's OK:* **stamp and move on the SAP number** (§14.4), sandbox first | A recorded → paid cycle on 10 sandbox invoices, every file checked | yes (stamps, moves) |

### Stage 2: the app becomes the record

Built only if Arko decides to go on after stage 1. The design is in §3 to
§9, §13 and §16 of this plan.

| # | Piece |
|---|---|
| **S2.0** | The AP book: tables, history, migrations, import of the whole tracker; on the shared database (§16) if IT provides one, otherwise the laptop with the OneDrive publishing in §3 |
| **S2.1** | Viewing and the manager: every screen in view mode, *Make AP Spreadsheet* (§3.5) |
| **S2.2** | Inbox (§5.1): email intake, accept, name and file |
| **S2.3** | Record and Payments inside the app (§5.4, §5.5), replacing the tracker typing |
| **S2.4** | Reminders through Outlook (§5.6, §7), replacing the macro |
| **S2.5** | Two editors: Ask to Edit, Hand Over, Take Over (§3.3) |
| **S2.6** | Go-live (§9): side by side, then the tracker archived |

**Before the first screen (S1.0):** the repo has no screens yet. The
pattern for every screen is S4 Orion itself: its Desktop App template, its
components and its rules (the `s4-orion` skill). The bank rec app shows
how Arko works with copy boxes, the SAP Document box and *Remember This*:
its behaviour is followed, but drawn in Orion. Its look is not copied,
since it uses S4 Glass. The first UI piece starts by writing down how Orion
builds that kind of page and agreeing the page with Arko before any screen
code. A separate checker compares each new screen with the ones already
built before its PR.

**What pauses:** the "one review workbook" piece (STATUS, Next action 1)
is replaced by the helper app. The reminder macro change (Next action 2)
stays drafted for Arko to try, since the macro keeps sending in stage 1.
The M6 open questions 1-6 still matter: their answers become the app's
rules.

---

## 11. Hard rules: what changes

These need Arko's OK before `CLAUDE.md` changes:

| Rule | Today | With the app |
|---|---|---|
| 2. Never overwrite | Only stamps and (later) *AP Review.xlsx* | Also the published book and `AP Status.xlsx` in `AP App\Published`, each kept as a dated daily backup (agreed November 19, 2026) |
| 2. Moves | Batch files; program moves only after the review-folder design | The app moves on a person's click (Accept, Record, Pay), with the checks in §6 |
| 3. The tracker | Read, never written | Unchanged; at go-live it is archived and the book is the record |
| 8. Never automate Recorder, Date Recorded, Paid By, Payment Date, SAP numbers | The program leaves them blank | The person types the SAP numbers; the app pre-fills Recorder / Paid By with the editor's name and today's date, and nothing is saved until they confirm |
| Updates (new) | n/a | The app updates only from this repo's releases, only when a person clicks, after a backup, never while editing is held with unsaved work (§13) |
| 7. No secrets in git (new detail) | n/a | The GitHub key lives in Windows Credential Manager on each laptop, never in the code, the repo, the book or a log |
| Production §7 | Planned | Off. The app is the product; storage and email sit behind interfaces for a later SAP integration or server |

---

## 12. Questions for Arko

### Answered (November 19, 2026)

1. **Stack:** the bank rec app is plain HTML. Arko wants a native Windows
   app in his S4 Orion design language; Claude to recommend how (§2).
2. **Editors:** one at a time; Arko is the main editor, his manager must
   be able to edit and view readily (§3.3).
3. **Installing:** IT allows installing the app on their laptops.
4. **Overwritten published files:** yes. And Arko would like the app to
   update itself from GitHub releases using a key (§13).
10. **Native:** yes, option A (§2.2).
11. **Manager's laptop:** yes, the AP folders are saved in
   SharePoint and synced by OneDrive, as on Arko's laptop.
12. **Code signing:** not needed; don't worry about it. The
   app checks each download against its published checksum (§13.2).
13. **Release builds:** GitHub Actions.
14. **SAP's AP integration** (`AP_App_Options.md` question 14): no date;
    a future idea for management to explore. Stage 2 is decided after
    stage 1, not by that date.
15. **Power Apps:** Arko asked what it would add; see §17.
16. **A shared database:** most likely possible from IT, "but let's see
    how this goes first". Designed in §16; asked for when stage 2 starts.
17. **Scheduled SAP exports:** no. Arko downloads the four exports by hand.
18. **Stages:** agreed, with one change: stage 1 never writes the
    spreadsheet (writing it would overwrite the file). Stage 1 is a helper
    beside the spreadsheet; stage 2 moves to the app, with spreadsheets as
    backups to view quickly (§10, §14). Also agreed: the SAP entry helper
    (§15), *Make AP Spreadsheet* on demand (§3.5) and the dashboard.

Questions 5 to 9 are below; 10 to 18 were added and answered on the same
day (14 to 18 come from `AP_App_Options.md`).

### Still open (each with Claude's pick)

5. **Originals.** Keep an unstamped copy of every PDF in `AP App\Originals`?
   It roughly doubles the space the PDFs take. *Pick:* yes, because it
   makes every stamp undoable.
6. **Outlook.** Do you and your manager use classic desktop Outlook (the
   one the reminder macro needs), and are you likely to be moved to the
   new Outlook? *Pick:* build on classic Outlook as the macro does, with a
   "save drafts to a folder" fallback.
7. **Recorder and Date Recorded.** May the app pre-fill the editor's name
   and today's date when an SAP number is entered, for them to confirm?
   *Pick:* yes, nothing is saved without the click.
8. **Inbox review step.** Is the *Accept* click in the Inbox the review
   step from Decisions 19 (new invoices reach *Not Recorded In SAP* only
   once accepted), or do you want a separate review folder as well?
   *Pick:* the click is enough.
9. **Going live.** Is the plan in §9 right: side by side on the sandbox
   first, then one day the app becomes the record and the tracker is
   archived? *Pick:* yes, because two records kept by hand drift apart.

19. **SAP invoice entry screens.** Which screens do you use: for PO
    invoices (MIRO, or Fiori's *Create Supplier Invoice*) and for
    invoices without a PO? *Pick:* before S1.4, we map them together in
    live SAP: a screenshot of each screen with made-up values, the field
    order, the line grid's columns, then a test paste. That is how the
    bank rec app's FB50 layout was confirmed.
20. **Stamp and move in stage 1** (§14.4). Should the helper stamp and
    move PDFs when you type an SAP number, or should that wait for stage
    2? *Pick:* include it as S1.6, the last stage 1 piece, sandbox first.
    The engine is built and reviewed (M4).
21. **Colour.** S4 Orion is monochrome unless a seed colour is set; the
    bank rec app uses Emovis pink (#ce0057). Should the AP app use the
    Emovis pink as its seed? *Pick:* yes, so the two apps read as one
    family; Orion generates every shade from it.
22. **The bank rec Windows app.** Its Electron installer was finished and
    then parked on November 5 (branch `windows-app`). Why was it parked?
    *Pick:* if the reason (IT, SmartScreen, updating, or preference)
    applies here too, tell me before S1.0.
23. **Name.** What should the app be called on the Start menu and title
    bar? *Pick:* "AP Helper" for stage 1, renamed "Accounts Payable" in
    stage 2.
24. **Live folders, read only.** Once stage 1 is in daily use it reads
    the live *Not Recorded In SAP* folders to show PDFs. May it do that
    under a standing OK (read only, never writing)? *Pick:* yes, after
    S1.1 passes on the sandbox.
25. **Power Automate** (§17). Is it allowed in your Microsoft 365? If so,
    one flow could save AP mailbox attachments to `00 Inbox` by itself.
    *Pick:* ask IT. It needs no Azure and helps both stages.
---

## 13. Installing and updating

### 13.1 Installing

- **A per-user installer** (Inno Setup): it goes into
  `%LOCALAPPDATA%\Programs\AP App`, needs no admin rights, and adds a
  Start menu entry and an uninstaller. The book and settings live
  separately (`%LOCALAPPDATA%\AP App`), so reinstalling or updating never
  touches them.
- **First start:** asks for the SharePoint `AP App` folder, each
  company's synced AP folder, and the GitHub key, then opens in view mode.

### 13.2 Self-update from GitHub releases

The repo is private, so the app needs a key to see its releases.

- **The key:** a GitHub *fine-grained personal access token* that can
  only **read** the contents of `arko-EMOVIS/ap-agent`: no other repo, no
  writing, with an expiry date. Arko makes it once and types it into each
  laptop's app. The app stores it in **Windows Credential Manager**, never
  in a file, the repo or the book. Thirty days before it expires the app
  says so. Replacing it is a paste in Settings.
- **Releases:** each version is a GitHub release (tag `v0.3.0`) with the
  installer and its SHA-256 checksum attached, and release notes in plain
  words. Built by GitHub Actions on a clean Windows machine after all
  tests and ruff pass (§12, question 13).
- **Checking:** at start and once a day the app asks GitHub for the
  newest release. If there is one, a banner says "Version 0.3.0 is ready:
  <what's new>" with *Update Now* and *Later*. It never updates by itself.
- **Updating:**
  1. the app saves, publishes and releases editing;
  2. it backs up the book;
  3. it downloads the installer and checks its checksum (and its
     signature, once signed);
  4. it runs the installer and starts the new version.

  A failed check stops the update and changes nothing.
- **The book's version:** the new version upgrades the book on its first
  start (after the backup). An older app that finds a newer book opens it
  view-only and asks to be updated, so Arko's and his manager's apps never
  write the book in two different ways.
- **Roll back:** the previous installer is kept, and *Go Back to 0.2.0*
  restores it together with the book backup taken before the update. Any
  change made after the update is listed so it can be entered again (the
  older version cannot read the newer book).
- **Without the key or offline:** the app works normally and just doesn't
  offer updates.

---

## 14. Stage 1: the helper app (decided November 19, 2026)

**The spreadsheet stays the record.** The app is a helper beside it: you
paste rows in, it shows the PDF and the SAP candidates, does the
arithmetic, and gives you the values to type into SAP and to paste back into
the tracker. **It never writes the tracker** (hard rule 3 unchanged): Arko,
November 19, "writing to Excel will overwrite the file".

### 14.1 What goes in

- **Tracker rows, pasted.** Copy rows from the tracker (columns A to AK,
  any number of rows, or all of them) and paste into the app, the way the
  reminder tool takes them. The app reads the columns by the header row
  when one is pasted, otherwise by the tracker's order. It keeps the last
  paste, so the dashboard and the duplicate check see every row you gave
  it.
- **The four SAP exports,** downloaded by Arko as today (question 17:
  SAP cannot save them by itself). The app takes the newest of each kind
  from `SAP Exports` and shows their date on every screen. When they are
  older than today, every GR result says "as of <date>".
- **The PDFs, read only.** For each row, the app finds the PDF in the
  company's *Not Recorded In SAP* folder by the tracker's File Name, then
  by invoice number (as the reminder macro does), and shows it.

### 14.2 What it does

| Screen | What you see | What you get out |
|---|---|---|
| **Work List** | The pasted rows: status, age, vendor, amount, PR/PO, GR, with filters. A dot on rows where the exports now say something different from the tracker (GR now covers it, a PR has become a PO) | A list of what to work on |
| **Match** (§5.3) | The PDF beside the vendor's PO lines, open GR, receipts and the GR check | A **"Copy for Tracker"** box holding PR/PO, GR and GR Variance as three cells. Paste it into column N of that row, since those three columns sit side by side. Notes as its own copy box |
| **SAP Entry** (§15) | Everything SAP's invoice entry asks for, as copy boxes; for invoices without a PO, the GL lines like the bank rec app's JE helper | What to type or paste into SAP |
| **Dashboard** | From the last full paste: open invoices by status and age, pending by owner, oldest, GR variances, received-not-recorded total | A picture for Arko and his manager (also exportable to Excel) |

### 14.3 What it keeps

A small database **on Arko's laptop, outside OneDrive**: the last paste,
the matches made, coding rules learned with *Remember This* (§15.2), notes
and the history of what was copied when. One person, one laptop, so nothing
is passed through OneDrive. Each day a dated backup goes to `AP App\Backups`
in SharePoint (a new file each day, never overwriting).

### 14.4 Later in stage 1, each only with Arko's OK

- **Stamp and move on the SAP number:** you type the SAP Doc # or Payment
  # in the helper; the app stamps the PDF and moves it (§6, M4's engine).
  You still type the number into the tracker yourself. This writes to the
  AP folders, so it is tested in the sandbox first and comes to the live
  folders only after the criteria in the first plan's §6.6 are met
  (question 20).
- **Chase List:** the reminder rows from the pasted tracker rows, in the
  reminder tool's paste layout. The macro still sends.

### 14.5 Safety in stage 1

- Reads pasted text, the SAP exports and the PDFs; **writes only its own
  database and its daily backup.** Until 14.4 is approved, it moves and
  stamps nothing.
- Live data: once stage 1 is used for real work, it reads the live *Not
  Recorded In SAP* folders to show PDFs. Hard rule 1 says reading live
  folders needs Arko's OK each time, so a standing OK is asked for (read
  only, question 24).

---

## 15. The SAP entry helper

The same principles as the bank rec app's JE helper, applied to SAP's
**invoice** entry screens, whose fields and column placements differ from the
JE screen and are mapped first (question 19). Built on the bank rec app's pattern (`bank-reconciliation-app`,
`src/core/je.ts`, `JeSection.tsx`): you fill in the entry in two steps, *Fill
In the Entry* and then *Copy It into SAP*. The *SAP Document* box sits under
the entry; a typed number stays grey as *Pending Match* until an export
shows it posted (M2's `posted` check on the Vendor Items export), and then
turns *Matched*. The copy boxes look and behave the same.

### 15.1 Invoices with a PO

One copy box per field, in the order SAP's invoice entry asks for them:
company code, vendor ID, invoice date, reference (invoice #), amount,
currency, tax, and text. Then **the PO numbers with their line items and
the amount for each line**, one copy box each, for the PO reference in
SAP. Amounts are copied without signs or currency symbols, as `1,234.56`,
the same format as the bank rec app. Credit memos say so in large type,
since the transaction differs.

The exact screen and order are confirmed against live SAP before this is
built (question 19), the way the bank rec app's FB50 layout was confirmed
(its `OPEN-ITEMS.md` item 1).

### 15.2 Invoices without a PO

Like the bank rec app's JE helper:

- **Lines:** GL, amount, text, cost center **or** WBS (never both),
  assignment, and tax jurisdiction where the GL needs it. *Add Line*
  splits the invoice, and the bar shows Invoice Total / Allocated / Left to
  Allocate. It cannot be copied until it adds up.
- **Copy into SAP:** one row per line in the column layout SAP's line grid
  accepts, so it pastes in one go. This is the bank rec app's approach,
  but **not its layout**. The bank rec's 29 columns are for the JE entry
  screen (FB50); the invoice entry screen is different (Arko, November 19).
  Before this piece is built, Arko and Claude map the invoice screen's
  columns in live SAP: which column holds GL, amount, text, cost center,
  WBS, assignment and tax, whether a header row or Dr/Cr is needed, and
  which fields go on the header rather than the lines. Then a test paste
  of one line, and of a split invoice. The result is recorded the way the
  bank rec app records its FB50 layout (question 19).
- **Suggested coding, never silent:** the app proposes GL and cost center
  or WBS from that vendor's earlier rows in the pasted tracker (its GL and
  WBS/Cost Center columns). It also uses rules Arko made with *Remember
  This*. Anything a suggestion filled in carries a mark and a tint until
  you change or accept it, as in the bank rec app. Nothing is applied by
  itself.
- The same checks as the bank rec app: an expense GL needs a cost
  object; the lines must add up to the invoice amount including tax.

---

## 16. A shared database for stage 2

Arko, November 19, 2026: IT can most likely provide one, but stage 1
comes first (question 16). This section is the design to ask IT for when
the time comes.

### 16.1 Options

| Option | Several people | Who runs it | Verdict |
|---|---|---|---|
| **SQL Server database on a company server** | Real multi-user, locks, transactions | IT (backups, access) | **Pick.** Most companies on SAP and Microsoft already run SQL Server; one small database is a routine request |
| PostgreSQL on a company server | Same | IT | Equal technically; take whichever IT already runs |
| The book passed through OneDrive (§3 of this plan) | One editor, by hand-over | Nobody | The fallback if IT says no. Works, with the sync risk in `AP_App_Options.md` §2.2 |
| SQLite or Access on a network file share | Unreliable over a network for writes | IT (the share) | No: these files are not built for being written over a network |
| SharePoint lists or Dataverse | Real multi-user | Microsoft | Out for the app: reaching them from a program needs an Azure app registration. Only through Power Apps (§17) |
| A cloud database outside Azure | Real multi-user | A third party | Out: the same approval problem as Azure, with AP data outside the company |

### 16.2 How the app would use SQL Server

- **The store interface** (§2.3) gets a second implementation. Tables,
  history and rules are written once (SQLAlchemy Core), so the same code
  runs on the laptop's SQLite in stage 1 and on SQL Server in stage 2, and
  the tests run on SQLite. Moving stage 1's data across is one import.
- **Who can do what:** two database roles, *AP editor* (Arko, his
  manager) and *AP viewer*. The single-editor rule becomes one row in the
  database (who holds editing, since when, heartbeat). Ask to Edit and
  Hand Over work as in §3.3, with no files to sync.
- **Sign-in:** with their Windows sign-in if the laptops can use it to
  reach the server (IT will know). Otherwise a database login whose
  password is kept in Windows Credential Manager, never in a file.
- **Away from the office:** through the VPN. With no connection the app
  opens the last copy it saw, view only, and says so.
- **Backups:** IT's nightly backups, plus the app's own daily export to
  `AP App\Backups`, so Arko always holds a copy he can open.
- **PDFs** stay in the SharePoint AP folders. Only the record moves to the
  database.

### 16.3 What to ask IT (draft, for when stage 2 starts)

> We are building a small accounts-payable app for the AP team. Could we
> have one database on a company SQL Server (or PostgreSQL), under 1 GB,
> reachable from two or three AP laptops in the office and over VPN? We
> need two access groups, editors (two people) and viewers, ideally with
> Windows sign-in. Your normal nightly backups would be enough. The data
> is our AP tracker: vendor, invoice and PO details, with no bank account
> details.

---

## 17. What Power Apps would add (question 15)

Power Apps and Power Automate are Microsoft's low-code tools inside
Microsoft 365. What they would bring:

- **A shared record run by Microsoft:** a SharePoint list or Dataverse
  table that several people edit at once, with permissions, version
  history and nothing to install or update.
- **Phone and browser access** for the manager anywhere.
- **Robots that run in the cloud even when the laptops are off**
  (Power Automate):
  - save every attachment that arrives in the AP mailbox into a
    SharePoint folder;
  - send reminders on a schedule;
  - send approval buttons in Outlook or Teams to requestors ("Approve" /
    "Give a PO");
  - notify someone when an invoice becomes Ready.
- **IT support and continuity:** if Arko is away or leaves, it is a
  platform IT and others know.

What it would cost here:

- not a native Windows app and not Orion;
- the tested Python engine would be rewritten in Power Fx;
- stamping PDFs needs a paid add-on;
- Power Apps handles large lists (9,000 PO lines, 19,000 receipts) awkwardly;
- Claude cannot build in the Power Apps studio for you.

Microsoft has been adding ways to run custom web code inside Power Apps,
which could in principle carry Orion. Those need premium licences; check
with IT before counting on them.

**Where it could help anyway:** one Power Automate flow, "save AP mailbox
attachments to `00 Inbox`", would end the hand-saving of emails for both
stages. It only needs Microsoft's standard connectors, which most
Microsoft 365 plans include, but IT must allow Power Automate (question
25).
