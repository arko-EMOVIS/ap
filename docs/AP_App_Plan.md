# AP App: plan (draft for Arko, November 19, 2026)

**Status: proposal. Nothing in it is built or approved.** It replaces the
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
6. **Several people:** one person edits at a time, everyone else views
   (§3).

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
| Several people | Through the tracker | Built in: one editor, many viewers |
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

## 2. How it is built

- **A local web app.** A small Python server on the laptop
  (`apagent app`) that opens in the browser at `http://127.0.0.1:<port>`.
  It listens on the laptop only; nobody on the network can reach it.
  The screens are web pages, so a PDF shows in the browser's own viewer
  and the tables can sort and filter.
  - Server: FastAPI. Pages: server-rendered HTML with htmx for the live
    parts, plus one table library (Tabulator) saved in the repo. No
    Node.js, no build step, nothing to install beyond Python packages.
  - **If the bank rec app uses another stack,** we use that one instead,
    so the two apps look and work alike (§12, question 1). Its screens are
    also the pattern the new screens follow (§10, "Before the first
    screen").
- **The AP book is a SQLite database:** one file, no server, the
  Python standard library reads it. Every change is a transaction with an
  entry in a history table: who, when, which field, old value, new value.
  Nothing is ever deleted: a voided invoice gets status N/A.
- **Business logic stays plain data (pydantic) with no I/O,** as today.
  The store, the files, Outlook and the SAP exports each sit behind a small
  interface in `apagent/io/`, so the future SAP integration or a shared
  server can replace one piece without rewriting the rest.
- **The engine and the CLI stay.** Every action the app performs is also a
  tested function, so it can be tested without a browser.

---

## 3. Several people: one editor, many viewers

### 3.1 Why not just put the database on SharePoint

A database file that OneDrive syncs while two laptops write to it gets
damaged or split into "conflicted copies". That is the main risk to the
whole design, so the app never writes a database inside a synced folder.

### 3.2 The design

```
Editor's laptop (outside OneDrive)          SharePoint (synced to everyone)
  AP Book\ap-book.sqlite   ── publish ──▶   AP App\Published\ap-book.sqlite
  (the only copy anyone writes)                       \published.json  (who, when, version)
                                                      \AP Status.xlsx  (Excel view, §3.4)
                                            AP App\Backups\ap-book <date>.sqlite (one a day)
```

- **The editor** (Arko, or whoever holds editing) works on the AP book on
  their own laptop, outside OneDrive.
- **Publishing:** within a minute of a change, and when the app closes,
  the app makes a consistent copy of the book (SQLite's backup function),
  writes it under a temporary name in `AP App\Published`, and only then
  renames it into place. A half-synced file is never presented as the
  book. `published.json` records the version number, the time and who
  published it.
- **Viewers** run the same app in view mode (`apagent app --view`). It copies
  the published book to a temporary folder, opens it read-only and shows
  the same screens without the edit buttons. It checks `published.json`
  every 30 seconds and refreshes when there is a newer version. PDFs open
  from each viewer's own synced copy of the AP folders.
- **Handing over editing** (vacation, sick day):
  - *Release editing* on the editor's laptop publishes a final version
    marked "released".
  - *Take editing* on another laptop copies that version to its own
    laptop and becomes the editor. The app refuses to take editing from a
    book that is not released, unless the person chooses *Take over
    anyway* and confirms. That is for a laptop that died; it is written
    to the history.
  - If an old editor's app starts after a take-over, it sees a newer
    version by someone else, switches to view mode, and saves any changes
    it never published to a separate file for review. It never merges
    them by itself.
- **Backups:** one dated copy a day in `AP App\Backups`, never deleted,
  plus the full change history inside the book. Any invoice can be shown
  as it was on any day.

### 3.3 What viewers need

- **Option A (Claude's pick to start):** nothing to install. Viewers open
  `AP Status.xlsx` (§3.4) from SharePoint. It has the invoice list with
  links to the PDFs.
- **Option B (later):** the app in view mode on their laptops: the same
  screens, PDFs side by side, live refresh. This needs Python and the app
  installed, or a packaged `.exe` that IT may need to approve (§12,
  question 3).
- **Option C (if IT offers a machine that stays on):** the editor's app
  is served on the office network so viewers use a browser. This needs
  IT's OK for the firewall, and the laptop must be on. Not planned unless
  IT offers it.

### 3.4 The Excel view

`AP Status.xlsx`, written fresh with each publish. It has the tracker's
columns in the tracker's order plus Status, SAP Doc #, SAP Payment # and a
link to the PDF, with one sheet each for All, Pending, Ready to Record,
Awaiting Payment and Chase List. It is a *view*: changes typed into it are
ignored, and a banner row says so. It is overwritten on each publish, which
needs an exception to hard rule 2 like the one for *AP Review.xlsx* (§12,
question 4).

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
anything that touches money, stamps, moves or the record.

| # | Piece | Done when | Review |
|---|---|---|---|
| **A0** | **Foundations:** decisions in §12 settled; the book's tables, history, migrations; store interface; importer from the tracker copy | The sandbox book holds all 1,643 rows; counts and statuses equal the tracker's; tests pass | yes (the record) |
| **A1** | **Viewing:** app shell, Invoices list, invoice page with PDF, publish and view mode, Excel view | Arko browses the sandbox book; a second laptop (or a second window in view mode) sees each change within a minute | yes (publishing) |
| **A2** | **Match screen:** candidates, pick PO lines, GR check live, edit fields, mark reviewed, history | Arko matches 20 Pending invoices in the app and agrees with every GR result | yes (GR) |
| **A3** | **Inbox:** intake from `00 Inbox`, checks, Accept / Not an invoice / Duplicate / Split, naming and copy into *Not Recorded* | The 350 sandbox emails all accounted for; accepted PDFs named and copied, never overwriting | yes (files) |
| **A4** | **Record:** Ready list, SAP Doc # typed or pasted, stamp, check, move, undo | A recorded → awaiting payment cycle on 10 sandbox invoices, every file checked | yes (stamps, moves) |
| **A5** | **Payments:** batch file or typed numbers, second stamp, move to vendor folder, folder approvals | A paid cycle on the same 10 invoices | yes (stamps, moves) |
| **A6** | **Reminders:** chase list, drafts, Outlook send, log, Directory | Test mode sends to Arko only; drafts match what the macro would send | yes (who gets emailed) |
| **A7** | **Several people:** release / take editing, take over anyway, old-editor switch to view mode, daily backups | Hand-over tested between two laptops (or two folders standing in for them) | yes (the record) |
| **A8** | **Later:** reading the Outlook mailbox; viewer `.exe`; Claude pre-fill button; go-live (§9 step 3) | One at a time, each with Arko's OK | as needed |

A1 comes before the match screen on purpose: a read-only app is safe to
put in front of the team early, and it tests publishing on real laptops
before anything depends on it.

**Before the first screen (A1):** the repo has no screens yet, so there
is nothing in it to copy a look from. The bank rec app's screens are
the pattern: their layout, tables, buttons, colours and wording. Claude
reads it (with Arko's OK), writes down how its pages are built, and agrees
the A1 page layout with Arko before any screen code.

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
| 2. Never overwrite | Only stamps and (later) *AP Review.xlsx* | Also the published book and `AP Status.xlsx` in `AP App\Published`, each kept as a dated daily backup |
| 2. Moves | Batch files; program moves only after the review-folder design | The app moves on a person's click (Accept, Record, Pay), with the checks in §6 |
| 3. The tracker | Read, never written | Unchanged; at go-live it is archived and the book is the record |
| 8. Never automate Recorder, Date Recorded, Paid By, Payment Date, SAP numbers | The program leaves them blank | The person types the SAP numbers; the app pre-fills Recorder / Paid By with the person's name and today's date, and nothing is saved until they confirm |
| Production §7 | Planned | Off. The app is the product; storage and email sit behind interfaces for a later SAP integration or server |

---

## 12. Questions for Arko

Each with Claude's pick and why. Only 1 to 4 are needed before A0 starts;
the rest can wait for their milestone.

1. **The bank rec app.** What is it built with, and where is its code
   (a GitHub repo I can be given access to, or a folder)? *Pick:* use its
   stack and its look, so the team learns one style. If it is not Python,
   say so: the engine is Python, so we may keep Python and copy only the
   look.
2. **Who edits and who views.** Who are the viewers, and does anyone
   besides you ever need to edit (for example when you are away)? *Pick:*
   you edit; the others view; hand-over (§3.2) for absences.
3. **What viewers install.** Is it OK to start viewers on the Excel view
   (nothing to install) and add the app's view mode later? Would IT allow
   Python or a packaged `.exe` on their laptops? *Pick:* Excel view first.
4. **Overwritten published files.** May the app replace the published
   book and `AP Status.xlsx` each time it publishes, with a dated backup
   kept each day? *Pick:* yes, because without it viewers would face a
   pile of dated files.
5. **Originals.** Keep an unstamped copy of every PDF in `AP App\Originals`?
   It roughly doubles the space the PDFs take. *Pick:* yes, because it
   makes every stamp undoable.
6. **Outlook.** Do you use classic desktop Outlook (the one the reminder
   macro needs), and is the team likely to be moved to the new Outlook?
   *Pick:* build on classic Outlook as the macro does, with a "save
   drafts to a folder" fallback.
7. **Recorder and Date Recorded.** May the app pre-fill your name and
   today's date when you enter an SAP number, for you to confirm? *Pick:*
   yes, nothing is saved without your click.
8. **Inbox review step.** Is the *Accept* click in the Inbox the review
   step from Decisions 19 (new invoices reach *Not Recorded In SAP* only
   once accepted), or do you want a separate review folder as well?
   *Pick:* the click is enough.
9. **Going live.** Is the plan in §9 right: side by side on the sandbox
   first, then one day the app becomes the record and the tracker is
   archived? *Pick:* yes, because two records kept by hand drift apart.
