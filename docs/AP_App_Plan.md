# AP App: plan (draft for Arko, November 19, 2026)

**Status: proposal, revised the same day with Arko's answers 1 to 4
(§12). Nothing in it is built or approved.** It replaces the
Production Phase of `AP_Automation_Plan.md` (§7), which is off: no Azure
hosting and no Claude API for now (Arko, November 19, 2026). The Local Phase
engine (M1 to M6) is kept and becomes the engine under the app.

Questions for Arko are at the end (§12), each with Claude's pick.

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
look like Windows instead of Orion. (Claude's reading, not confirmed; §12,
question 10.)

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

### 7.2 Sending reminders (milestone A6)

As in §5.6. Test mode and Draft mode first, Send only after you have seen
it work.

### 7.3 Reading the mailbox (later, milestone A8)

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

One milestone per piece; each piece in its own session, branch and PR,
tests first for arithmetic and file safety, independent review for
anything that touches money, stamps, moves, the record or updates.

| # | Piece | Done when | Review |
|---|---|---|---|
| **A0** | **Foundations:** the book's tables, history, migrations; store interface; importer from the tracker copy | The sandbox book holds all 1,643 rows; counts and statuses equal the tracker's; tests pass | yes (the record) |
| **A0b** | **Shell prototype**, in parallel with A0: an app window with the pinned Orion files, the Desktop App shell (title bar, nav rail, light and dark), a list of made-up invoices and a PDF beside it, built into an installer | Arko installs it on his laptop and says whether it feels like the Windows app he wants. If not, §2 is decided again before A1 | no (made-up data, writes nothing) |
| **A1** | **Viewing:** Invoices list, invoice page with PDF, publish and view mode, Excel view | Arko browses the sandbox book; a second laptop (or a second copy of the app on a stand-in folder) sees each change within a minute | yes (publishing) |
| **A1b** | **Installer and updates** (§13): release build, update check with the GitHub key, install, roll back | An update from version 0.1 to 0.2 on Arko's laptop, then a roll back, with the book untouched | yes (updates) |
| **A2** | **Match screen:** candidates, pick PO lines, GR check live, edit fields, mark reviewed, history | Arko matches 20 Pending invoices in the app and agrees with every GR result | yes (GR) |
| **A3** | **Inbox:** intake from `00 Inbox`, checks, Accept / Not an invoice / Duplicate / Split, naming and copy into *Not Recorded* | The 350 sandbox emails all accounted for; accepted PDFs named and copied, never overwriting | yes (files) |
| **A4** | **Record:** Ready list, SAP Doc # typed or pasted, stamp, check, move, undo | A recorded → awaiting payment cycle on 10 sandbox invoices, every file checked | yes (stamps, moves) |
| **A5** | **Payments:** batch file or typed numbers, second stamp, move to vendor folder, folder approvals | A paid cycle on the same 10 invoices | yes (stamps, moves) |
| **A6** | **Reminders:** chase list, drafts, Outlook send, log, Directory | Test mode sends to Arko only; drafts match what the macro would send | yes (who gets emailed) |
| **A7** | **Two editors:** Ask to Edit, Hand Over, idle release, Take Over, the old editor switching to view mode, daily backups | Hand-over tested both ways between Arko's and his manager's laptops | yes (the record) |
| **A8** | **Later:** reading the Outlook mailbox; Claude pre-fill button; go-live (§9 step 3) | One at a time, each with Arko's OK | as needed |

A0b comes first so Arko can judge the look and feel within days, before
anything depends on it. A1 comes before the match screen on purpose: a
read-only app is safe to put in front of his manager early, and it tests
publishing on real laptops.

**Before the first screen (A0b):** the repo has no screens yet. The
pattern for every screen is S4 Orion itself: its Desktop App template, its
components and its rules (the `s4-orion` skill). The first UI piece starts
by writing down how Orion builds that kind of page (layout, components,
tokens, wording) and agreeing the page with Arko before any screen code.
Each later screen follows the screens already built, and a separate
checker compares each new screen with them before its PR.

**What pauses:** the "one review workbook" piece (STATUS, Next action 1)
is replaced by the app; the reminder macro change (Next action 2) is
replaced by A6. Neither is built further unless Arko wants them as a
stop-gap. The M6 open questions 1-6 still matter: their answers become
the app's rules.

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
10. **"Native" (§2.2).** Is option A what you mean: a real installed
    Windows app whose inside is drawn by S4 Orion, rather than Windows'
    own Fluent controls? *Pick:* A. Only A shows Orion exactly, and A0b
    lets you try it before anything else depends on it.
11. **Your manager's laptop.** Does it sync the same four AP folders
    through OneDrive (needed when they edit, since stamping and moving
    happen on the editing laptop)? *Pick:* set it up so it does. If it
    can't, your manager can still edit the book, and the app holds that
    invoice's stamp and move for your laptop to finish.
12. **Code signing.** Does IT have a code-signing certificate to sign the
    installer? *Pick:* yes if they have one, so Windows trusts each update
    without warnings. Until then the app checks every download against
    its published checksum.
13. **Where releases are built.** On a clean Windows machine in GitHub
    Actions when a version is tagged (it also runs all the tests, which
    the repo has never had on GitHub; on a private repo it uses some of
    the free monthly Actions minutes), or on your laptop with a script?
    *Pick:* GitHub Actions.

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
