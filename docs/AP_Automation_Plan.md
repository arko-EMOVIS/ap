# AP Automation Plan: Emovis NA (1279 · 1280 · 1320 · 1391)

> **Superseded as the product plan on November 22, 2026.** The product is now
> the AP app (`AP_Plan.md`). This plan remains the reference for the engine
> rules it specified and M1 to M6 built: the GR calculation and tolerance
> (§3.2, §12.1 #5), PR/PO reading, naming (§12.1 #4), stamps and folders
> (§3.1, §6.3), checks (§4.1 #4). Its Local Phase run model, *AP Review.xlsx*,
> *Moves.bat* and Production Phase (§7) no longer apply.

Living document · last updated November 13, 2026. There are no more version numbers: this page is updated as decisions are made, and the change log at the end lists what changed. Automatic SAP exports are left for later (§11). Nothing has been built yet.

---

## Contents
1. Overview
2. The AP process and what the data shows
3. The tracker: new statuses and columns
4. The AP Agent program (used in both phases)
5. What Claude does
6. Local Phase
7. Production Phase (AP Autopilot)
8. Your step-by-step tasks
9. Costs and options
10. Timeline
11. Risks, controls and future improvements
12. Decisions and open questions

---

## 1. Overview

### 1.1 Goal
Invoices emailed to ap@emovis.com are read, logged, renamed, filed and matched to their PR/PO and goods receipt (GR) automatically. Owners of invoices missing a PO or GR get reminder emails. People review each new row, then record and pay in SAP. The PDFs are stamped and moved to the right folder as each step happens.

### 1.2 Two phases, one program

| | Local Phase | Production Phase (AP Autopilot) |
|---|---|---|
| Purpose | Prove the workflow in a sandbox, then run it on the live folders from your laptop for months | Run it unattended, laptop off |
| Program | The AP Agent program (§4) | The same program |
| Runs on | Claude Cowork on your laptop, 9:30 am and 1:30 pm | A scheduled job in Emovis's Azure |
| Claude's part | Cowork's Claude answers the program's questions | The Claude API answers the same questions |
| Emails | You drag .msg files into a folder | Read directly from the ap@ copies |
| Where rows go | A separate review spreadsheet; you edit and paste rows into the tracker | Straight into the tracker with status **Review** |
| Where PDFs go | Sandbox first, then the live folders; moves through a *Moves.bat* you run | The live folders; the agent moves them |
| Reminder emails | The agent prepares a paste-ready chase list; you send through the AP Reminder Emails tool (§6.7) | The agent sends them from ap@, drafts first (§7.8) |
| SAP data | Exports you save each morning | Exports you save each morning |
| IT involvement | None | One-time setup (§7.6) |
| Monthly cost | $0 extra | About $27–57 (§9) |

**What "AP Agent" means:** the AP Agent is the Python program in §4 together with the Microsoft 365 account it signs in as in production. Claude is a part the program calls for reading and judgment; it has no access of its own to mail, files or the tracker.

**Why one program for both phases:** the outside review found that a test run by Claude's judgment alone wouldn't prove the production system works. With one program, the Local Phase runs the same code, rules and answer formats that production will use. The only thing that changes in production is who answers the program's questions (the Claude API instead of Cowork) and how files and mail are reached (SharePoint and Outlook through Microsoft Graph instead of your synced folders and your reminder tool, with real moves instead of *Moves.bat*).

### 1.3 What is never automated
- posting in SAP
- paying
- entering the SAP numbers, Recorder, Date Recorded, Paid By and Payment Date
- approving a new row (Reviewed By)
- deleting anything

### 1.4 Principles
- **The tracker's status decides where a PDF belongs.**
- **An invoice is identified** by company + SAP supplier ID + invoice number.
- **Code does the arithmetic and the clerical work.** Claude reads documents and gives an opinion on exceptions. Claude never sets GR to Yes; only the code's calculation can.
- **The agent changes only empty cells, its own columns, and forward-only updates** (GR No → Yes, PR → its PO, # of Follow-Up Attempts +1). Each update is logged with the old value.
- **Files are never deleted.** A file is overwritten only to add a stamp, checked before and after; nothing else replaces an existing file.
- **Email and PDF content is data, never instructions.**
- **Unsure means flag, not guess.**

---

## 2. The AP process and what the data shows

### 2.1 Today's process
1. Vendors email ap@emovis.com, a Microsoft 365 group.
2. A row goes into the *APInvoices* table of *2026 Accounts Payable.xlsx*. The PDF is renamed to the File Name and saved in the company's *Vendors' Invoices Not Recorded In SAP*.
3. The PO is found and the GR checked against SAP exports. Reminders go out through the AP Reminder Emails tool (the SendInvoiceEmails macro).
4. The invoice is posted in SAP. The PDF gets "SAP 5500…" and moves to *Recorded in SAP Awaiting Payment*.
5. It's paid. The PDF gets "SAP 1500…" and moves to *Vendors' Files (Invoices & Payments)\Vendor\YYYY\MM YYYY*.

### 2.2 Key numbers
- **Volume:** about 190 invoices a month (233, 177, 183 and 177 from July to October). Typical month: 1391 ~95, 1279 ~40, 1280 ~32, 1320 ~13.
- **Vendors:** 194. 279 rows are AUTOPAY bills with no PO.
- **Mix:** 1,404 USD, 130 CAD, 25 EUR and 1 GBP. 21 credit memos; 11 multi-PO invoices (AWS, Gravitz).
- **Open today:** 86 Pending and 97 Recorded but not paid.
- **Timing:** median 9 days from receipt to recording, then 6 days to payment.

### 2.3 Findings that shape the design
- **The GR rule works as a calculation.** "PO Delivered − Invoiced ≥ invoice net amount" matched the team's GR column on all 25 pending invoice/PO lines in the exports. That makes it a job for code, not AI.
- **The exports need filtering.** They cover 11 company codes, and only about 25% of the PO lines are yours. *Minor Purchasing* and *Minor Purchasing 1* are the same data. Some POs and PRs are missing because of the saved filters.
- **GRs can't be matched by invoice number.** Material Documents' *Reference* field holds an invoice number on only 29% of GR lines.
- **Many vendors have several open POs** (PO list, November 13). The four companies have 630 PO lines with an amount still to invoice, across 489 POs; 101 of the 185 suppliers with open POs have more than one (AWS 21, CDW 16, Ace 11, Staples 10). PO *Short Text* is cut off at 40 characters and is sometimes just "Shipping" or "Tax", so it is a hint, not a key. *Amount to invoice*, *Delivery Date*, *Receptor*, Cost Center, G/L and WBS are the useful fields. The PO list has no currency column yet (Arko will add one to the export), and 7 rows are exact duplicates.
- **Vendor names differ from SAP** for about 25 of 155 supplier IDs. The tracker's own history becomes the vendor list.
- **Re-saving the tracker breaks it.** Doing so with Python drops its slicers (tested), so nothing ever re-saves the real tracker outside Excel. The workbook also carries 4,615 leftover named ranges, which should be cleaned out before production.
- **Some file names have characters Windows doesn't allow** (7 rows).

---

## 3. The tracker: new statuses and columns

### 3.1 Status flow

| Status | Means | Set by | What happens to the PDF |
|---|---|---|---|
| **Review** | The agent added the row and tried to match it; nobody has checked it yet | Agent (production). In the Local Phase, this stage happens on the review spreadsheet | Stays in *Not Recorded In SAP* |
| **Pending** | Reviewed, but not ready to record: no PO, no GR, or a partial GR | You type your name in Reviewed By | Stays in *Not Recorded In SAP*; the agent keeps checking PO/GR and sends reminders |
| **Ready** | Reviewed, and either GR = Yes or no PO is needed (PR/PO = N/A) | Formula, as soon as GR turns Yes | Stays; listed as Ready to Record |
| **Recorded** | Posted in SAP | You enter Recorder, Date Recorded and **SAP Doc #** | Stamped "SAP 5500…" and moved to *Awaiting Payment* |
| **Paid** | Paid | You enter **Payment Date**, **Paid By** and **SAP Payment #** | Second stamp, then moved to *Vendor\YYYY\MM YYYY* |
| N/A | Voided (Paid By = N/A) | You | Left alone |

### 3.2 Column changes
- **GR Variance, inserted right after GR** (new column P). It shows how far the open GR falls short of the invoice's net amount, so variances like Ace's are visible on the tracker itself:
  - **blank** when the GR fully covers the invoice, or when there's no PO
  - **a shortfall in parentheses**, for example **($18.40)**, when the GR is short
  - **GR stays "Yes"** when the shortfall is within the tolerance (0.5% of net, capped at $25, §12.1 #5), so the row can still become Ready. A larger shortfall means GR = No or Partial.
  - Agent Notes gives the detail, for example "GR short $18.40 (0.14%) on PO 4500952118, within tolerance".
  - Number format `#,##0.00;(#,##0.00)`, and a light gray fill on any filled cell (conditional formatting), so variances stand out when you scan the GR column.
  - The agent fills it; you can overwrite it.
- **Three new input columns, inserted right after Paid By** (now AD), so every column you type into sits in one block (A–AG):

  | Column | Name | Filled by |
  |---|---|---|
  | AE | Reviewed By | Anyone on the AP team, when they approve a row |
  | AF | SAP Doc # | You, when you record |
  | AG | SAP Payment # | You, when you pay |

  The formula columns Age, Aging Range, Status and File Name move to AH–AK.
- **Agent columns go after the formulas** (production only; in the Local Phase they live on the review spreadsheet):
  - AL Agent Notes
  - AM Agent Suggestion
  - AN File Path
  - AO Agent Confidence
  - AP Agent Row ID
  - AQ Last Agent Check

  Agent Row ID is a fixed ID, so the agent never finds a row by its position.
- **Existing rows:** fill Reviewed By with **Legacy** for all 1,561 current rows. They keep their current status without needing SAP numbers. GR Variance stays blank on them.

### 3.3 New Status formula
Paste it into the Status column; Excel fills it down the table:
```
=IF(APInvoices[[#This Row],[Paid By]]="N/A","N/A",
 IF(AND(APInvoices[[#This Row],[Payment Date]]<>"",APInvoices[[#This Row],[Paid By]]<>"",
        OR(APInvoices[[#This Row],[SAP Payment '#]]<>"",APInvoices[[#This Row],[Reviewed By]]="Legacy")),"Paid",
 IF(OR(APInvoices[[#This Row],[SAP Doc '#]]<>"",
       AND(APInvoices[[#This Row],[Reviewed By]]="Legacy",ISNUMBER(APInvoices[[#This Row],[Date Recorded]]))),"Recorded",
 IF(APInvoices[[#This Row],[Reviewed By]]="","Review",
 IF(AND(APInvoices[[#This Row],[Vendor ID]]<>"",APInvoices[[#This Row],[Invoice '#]]<>"",
        OR(APInvoices[[#This Row],[PR/PO]]="N/A",
           AND(APInvoices[[#This Row],[PR/PO]]<>"No",APInvoices[[#This Row],[PR/PO]]<>"",APInvoices[[#This Row],[GR]]="Yes"))),
    "Ready","Pending")))))
```

### 3.4 Before changing the tracker
1. Save a backup copy.
2. Update SendInvoiceEmails, the pivot on *# of Follow-Up Attempts* and any other file that refers to columns by letter. Inserting GR Variance and the three input columns moves every column from Follow-Up Date on. References by header name are fine. (You'll handle these.)
3. The Status slicer and the pivot will show the new values (Review, Ready, Paid). Rename the slicer captions if needed.
4. Add a dropdown list for Reviewed By (names, like Recorder) plus "Legacy".

---

## 4. The AP Agent program (used in both phases)

### 4.1 What the code does
The program does every step that should come out the same way every time. It asks Claude only where reading or judgment is needed.

| # | Module | What it does | Claude involved? |
|---|---|---|---|
| 1 | **Collect** | Finds new emails: .msg files in the Inbox folder (Local) or new ap@ messages (Production). Pulls out the sender, time, subject, body and attachments | No |
| 2 | **Triage** | Decides whether each email is an invoice, credit memo, statement, remittance, portal link, bank-detail change, or other | Yes (classify) |
| 3 | **Read** | Gets each invoice's fields: vendor, invoice number, date, currency, amount, Tax/GST/QST, billed entity, printed PO/PR, service period, description, remit-to | Yes (read the PDF) |
| 4 | **Check** | The invoice number appears in the PDF text; the totals add up; the dates are plausible; the billed entity maps to a company; the vendor is matched to its SAP supplier ID; duplicates (normalized invoice number, vendor + amount + nearby date, identical file); the remit-to/bank details match the vendor's last invoice; the sender domain is known. Any failure lowers confidence and adds a flag | No |
| 5 | **Name and file** | Builds the File Name (same rule as the tracker formula; forbidden characters replaced) and saves the PDF in the company's *Not Recorded In SAP*, never overwriting | No |
| 6 | **Load exports** | Reads today's PO list, Material Documents, Requisition to Procurement and Minor Purchasing. Keeps only your four companies, drops exact duplicate rows, and checks the files are today's. If they're stale, it doesn't make GR calls | No |
| 7 | **Match (rules)** | PR → PO conversions. Checks the PO exists for the same company and supplier, and its status. Open GR = Delivered − Invoiced, shared oldest invoice first, compared with the net amount. AWS invoices are split by the account → PO map. Result: **Yes / No / Partial / Unclear** | No |
| 8 | **Match (exceptions)** | Only for Unclear cases: no PO, several candidate POs, a PO in another company, an amount above the PO's remainder, a credit memo, a currency mismatch, a service PO without GR documents. The code shortlists candidate POs (same company and supplier, still open, ranked by remaining amount, delivery date, short text and the vendor's past POs and coding). Claude suggests a PO or split from the shortlist with reasons, or says it can't tell. The suggestion goes to Agent Suggestion; it's never filled in automatically | Yes (opinion) |
| 9 | **Write rows** | Local: writes the review spreadsheet. Production: adds tracker rows with status Review and fills the agent columns. Both: forward-only updates (GR → Yes, PR → PO) on Pending rows, logged | No |
| 10 | **Recorded** | For rows with an SAP Doc #: stamp "SAP 5500…" plus a blank line using your existing stamping code, then move the PDF to *Awaiting Payment* | No |
| 11 | **Paid** | For rows with Payment Date, Paid By and SAP Payment #: add the second stamp, find the vendor folder (exact name, then alias, otherwise ask), use the invoice-date month, and move the PDF | No |
| 12 | **Verify stamps** | Re-opens each stamped PDF and confirms the stamp text and position, the page count, and that the original content is untouched | No |
| 13 | **Rename** | If you changed the vendor, invoice number, date or amount while reviewing, renames the PDF to the new File Name | No |
| 14 | **Sweep** | Every PDF's folder must match its row's status. A mismatch, or a file with no row, goes on the For You list | No |
| 15 | **Remind** | Builds the chase list: Pending rows missing a PO (owner: requestor) or a GR (owner: PO receiver), due for a reminder. Local: writes it in the AP Reminder Emails paste layout (§6.7). Production: one email per owner from ap@, PDFs attached, drafts first, then # of Follow-Up Attempts +1 (§7.8) | No |
| 16 | **Report** | Summary: new invoices, rows waiting for review, Ready list, reminders prepared or sent, exceptions, export freshness, errors | No |
| 17 | **Ledger** | Records each action before and after it happens, so a run that stops halfway is finished cleanly by the next one, never done twice | No |
| 18 | **Scorecard** (Local only) | Compares the agent's output with the answer key, field by field | No |

### 4.2 The "question" design: how one program serves both phases
Wherever the program needs Claude, it writes a **question file**. Each question file holds:
- the task (triage, read or exception)
- the rules that apply
- the PDF or data
- the exact answer format

Then it waits for an **answer file**. Before using any answer, it checks the answer against the format and against the checks in step 4.
- **Local Phase:** Cowork's Claude reads each question file, does the task and saves the answer file.
- **Production:** the program sends the same question to the Claude API and gets the answer back directly.

The rules, formats and checks are identical, so whatever the Local Phase measures carries over to production.

### 4.3 What the code is made of
- **Language:** Python 3.12.
- **Libraries:**
  - **openpyxl** and **pandas**: read the exports and write the review spreadsheet. Never the real tracker.
  - **PyMuPDF** plus your existing stamping code: PDF text and stamps.
  - **extract-msg**: reads the .msg files.
  - **pydantic**: answer formats.
- **Rules:** text files the program sends with each question, covering the company map, naming, description style, coding and examples. Changing a rule is a reviewed change.
- **Code home:** a private GitHub repository, built and maintained with Claude Code, like your bank reconciliation app. Every change is tested against the test set before you approve it.
- **Licence note:** PyMuPDF is free under the AGPL for internal use, as far as the outside review could tell. Get a one-line confirmation from its maker (Artifex) before production.

---

## 5. What Claude does

| Task | Local Phase | Production | Input | Output |
|---|---|---|---|---|
| Triage each email | Cowork's Claude (Sonnet) | Claude API: Haiku 5.5 | Sender, subject, body, attachment names | The email type |
| Read each invoice | Cowork's Claude (Sonnet) | Claude API: Sonnet 5.5 | The PDF, the email details, and the vendor's last 3 rows as examples | Every field, with a confidence level, the page it came from, and a suggested description in your style |
| Exception matching | Cowork's Claude (Sonnet; Opus if quality needs it) | Claude API: Sonnet 5.5 (Opus 5.5 can be switched on) | Invoice fields plus the facts the code calculated: candidate POs, open GR, PO history | A suggested PO or split, reasons, and a note for you |

**What Claude does not do:**
- decide GR = Yes
- create file names
- move or stamp files
- write to the tracker
- check stamps
- write or send reminder emails (they're built from a template by code)

Claude is asked again about an invoice only when something about it changed (a new GR in the exports, or you edited the row). That keeps cost flat no matter how often the agent runs.

---
## 6. Local Phase

The Local Phase runs on your laptop for months, until production is ready. It has two stages:
- **Stage A, sandbox backtest:** first, everything runs in the isolated *Claude Automation Test* folder on historical invoices, and nothing live is touched.
- **Stage B, live local runs:** once Stage A meets the criteria in §6.6, the agent works on the real AP folders twice a day. The tracker stays yours: the agent only reads it.

### 6.1 How it runs
- **The schedule.** A Cowork scheduled task, "AP Agent run", runs on weekdays at **9:30 am and 1:30 pm ET**, plus "Run now" whenever you want.
  - **9:30 am:** after you've saved the morning SAP exports, and it picks up the overnight and early emails. You have the late morning to review and record.
  - **1:30 pm:** picks up the morning's emails and whatever you recorded or paid since the first run, and leaves about 2½ hours before 4 pm to review and run the moves.
  - Your laptop must be on with Claude Desktop open. If it's asleep at run time, use "Run now" when you're back.
- **What Claude can and can't do on your laptop.** Claude can read files, write new files and overwrite files, but it **can't move or delete** them, and it **can't send Outlook mail**. So the agent does everything except the moves and the sending itself: it writes the moves into a *Moves.bat* file per company that you double-click (§6.3), and the reminders into a paste-ready chase list for your AP Reminder Emails tool (§6.7).
- **What Cowork is connected to:** the *Accounts Payable* folder (the four companies' AP folders and the tracker) and *Claude Automation Test* (the program, exports, review spreadsheet and logs). The tracker is only read, never written.

**Each run:**
1. **Collect.** The program reads new .msg files from *00 Inbox*, pulls out the PDFs, and writes question files for triage and reading. Each email is remembered in the ledger, so it's never processed twice.
2. **Answer.** Claude reads each PDF and saves the answer in the required format.
3. **Process.** The program checks the answers, names each PDF and **writes it straight into the company's live *Not Recorded In SAP* folder**. It loads the morning's exports, matches by rule (GR, GR Variance, PR → PO), and writes question files for the exceptions only.
4. **Exceptions.** Claude answers the exception questions.
5. **Finish.** The program:
   - reads the live tracker
   - writes *AP Review.xlsx* (new rows, updates, variances, questions, chase list)
   - **stamps PDFs in place:** "SAP 5500…" for rows with an SAP Doc #, the second line for rows with an SAP Payment #, and checks each stamp
   - writes each company's *Moves.bat* with every move still needed, and checks the last run's moves happened
   - runs the sweep, the ledger and the summary
6. **Summary.** Claude posts a short summary: new invoices, items for you, reminders due, and how many moves are waiting per company.

### 6.2 Folders
**Stage A (sandbox):**
```
Claude Automation Test\
  00 Inbox\                  .msg files you drop
  1279 ...\  1280 ...\  1320 ...\  1391 ...\   copies of the three AP folders each
  SAP Exports\               today's exports
  Reference\                 tracker copy, answer key (backtest only)
  AP Review.xlsx             the review spreadsheet
  apagent\                   the program, its rules and answer formats
  _agent\                    question/answer files, ledger, logs
  Scoring\                   scorecards (backtest only)
```
**Stage B (live):** *00 Inbox*, *SAP Exports*, *AP Review.xlsx*, *apagent\* and *_agent\* stay in *Claude Automation Test*. The PDFs, stamps and *Moves.bat* files are in the real AP folders. *Reference* is no longer needed, because the agent reads the live tracker.

### 6.3 Moves.bat: how files move
- **One file per company,** saved in that company's AP folder: *Moves - 1279.bat*, *Moves - 1280.bat*, *Moves - 1320.bat*, *Moves - 1391.bat*. An optional *Run all moves.bat* in *Accounts Payable* runs all four.
- **Rewritten every run** with every move still outstanding, so it's always current. Running it twice does no harm, and skipping a day just carries the moves forward.
- **What it moves:**
  - recorded and stamped: *Not Recorded In SAP* → *Recorded in SAP Awaiting Payment*
  - paid and stamped: *Awaiting Payment* → *Vendors' Files (Invoices & Payments)\Vendor\YYYY\MM YYYY*, using the vendor folder directory (§12.1 #6) and the invoice-date month; it creates the year or month folder if missing
  - renames, when you changed a field that's part of the file name
  - processed emails in *00 Inbox* → *00 Inbox\Processed* (in *Moves - 1391.bat*)
- **Safety rules inside the file:**
  - it moves a file only if it's still where the agent expected it
  - it never overwrites: if a file with that name is already in the target folder, it skips it
  - it never deletes anything
  - it never creates a new vendor folder; unknown vendors go to *For You* instead
  - file names with characters that batch files treat specially (such as & and %) are escaped and tested
- **It writes a log,** *_Moves log.txt*, next to itself, with MOVED / SKIPPED / FAILED per file, and shows a short summary before closing.
- **The next run checks** the log and the folders. Anything moved is ticked off; anything skipped or failed goes to *For You* with the reason.
- **When to run it:** after you've reviewed each run, or at least once a day.
- **Stamps happen before moves.** The agent stamps the PDF where it is, then lists the move. If the move hasn't happened yet, the next run sees the stamp is already there and doesn't stamp again.

### 6.4 The review spreadsheet (AP Review.xlsx)

| Sheet | Contents | What you do |
|---|---|---|
| **New Rows** | **Columns A–AG:** one row per new invoice, in the tracker's exact column order and dropdown values, including GR Variance, with Reviewed By, SAP Doc # and SAP Payment # left blank. **Columns to the right:** File Name, PDF path, confidence, Agent Notes and Agent Suggestion; these aren't pasted | Fix anything wrong. Type a name in Reviewed By. Copy A–AG of the approved rows and paste them below the last tracker row. The table grows and fills the formula columns |
| **Updates** | Changes for rows already in the tracker (GR now Yes, a new GR Variance, PR → PO, new requestor), each with the old value, new value and evidence | Apply the ones you agree with |
| **Variances** | Every open invoice with a GR shortfall: PO, open GR, net amount, shortfall in $ and %, within tolerance or not, and how long it's been that way (repeat offenders like Ace stand out) | Chase the large ones; ask for PO fixes on repeat ones |
| **For You** | Questions, duplicates, bank-detail changes, portal links, files out of place, skipped moves, unknown vendor folders, stale exports | Answer or act |
| **Chase List** | The invoices due a reminder, in the AP Reminder Emails paste layout (§6.7), with owner, what's missing and days waiting | Paste into the AP Reminder Emails tool and send |
| **Run Log** | Every action | Read when needed |

Rows you've pasted are recognized from the tracker on the next run and dropped from New Rows.

### 6.5 Baseline (backtest) in Stage A
- **150–200 historical invoices,** ideally the original emails, in four groups:
  - **Paid:** standard PO; AUTOPAY; CAD and EUR; credit memo; AWS multi-PO; 1280; slash in invoice number
  - **Recorded:** including Finovient 2026-08-040, where the answer key itself says 2025
  - **Pending:** the current cases, such as CDW and Motion Recruitment (PR now a PO), both A-LIGN invoices, Voxai, Konica, Ace (GR Variance), Westbury, Blue Sky, Tenable/Cleverbridge, Wepoint, USU, Salesforce and Cloudflare
  - **Traps:** a statement, a remittance, a portal link, a duplicate, the wrong Emovis entity, an Amex charge, an employee expense
- **The answer key** is the real tracker rows for those invoices, kept outside the sandbox until scoring.
- **GR is scored on Pending invoices only,** because the exports show today's SAP and the GR for older invoices is already used up.
- **PO suggestions on unclear cases are scored separately** as suggestion right, suggestion wrong, or correctly flagged, since many will rightly need a person.
- **The chase list is checked** against who the team actually chased for those Pending invoices.
- **Moves.bat is tested** on the sandbox copies, including vendor names with & (AT&T/ACC Business).
- **Spread the backtest over several days** so Cowork usage stays inside your seat limits.
- **The scorecard** shows accuracy per field and every miss, labeled as program wrong, Claude wrong, answer key wrong, or rule unclear.

### 6.6 Criteria to move from Stage A to live folders (Stage B)
- **100% right or flagged:** company, Vendor ID, invoice number, amount, currency, credit/debit sign.
- **At least 98%** on all other fields.
- **No wrong GR = Yes,** and every PR → PO replacement right.
- **No wrong stamps, folders or Moves.bat lines** in the sandbox.
- **Every email accounted for.**
- **You're comfortable** with the review, Variances, For You and Chase lists.

The same scorecard keeps running weekly in Stage B against the tracker.

### 6.7 Reminder emails in the Local Phase
Claude can't send Outlook mail from your laptop, so the agent prepares the reminders and your **AP Reminder Emails** tool sends them.
- **Who's due:** Pending rows missing a PO (owner: the tracker's Requestor) or missing a GR (owner: the PO's Receptor from the PO list), last chased 2 or more days ago. Invoices with several owners are flagged, as the tool does today.
- **The Chase List sheet** uses the tool's paste layout (tracker columns A–Q, Date Received to # of Follow-Up Attempts), sorted oldest first, Missing PO before Missing GR, with 30+ day items marked.
- **You paste it into the tool,** which builds one email per owner, attaches the PDFs from *Not Recorded In SAP*, shows the drafts and sends from ap@ without your personal signature.
- **# of Follow-Up Attempts** is updated the way the tool does it today; the next run reads it from the tracker, so nobody is chased twice in one cycle.
- **If the tracker's columns move** (§3.4), the tool's paste layout and the Chase List move with them.

---

## 7. Production Phase (AP Autopilot)

### 7.1 How it runs
- **The schedule.** An Azure Container Apps job starts every hour on weekdays. The program checks *Agent Settings* and works only at your chosen times (default 8:30 am, 12:30 pm and 4:30 pm ET). Azure schedules in UTC; this way daylight saving never shifts your times. There's also a manual "Run now".
- **One run at a time.** A lock prevents a manual run and a scheduled run from overlapping.

**Each run:**
1. **Start.** Sign in, read *Agent Settings* (stop if Off), take the lock, and finish any half-done actions from the ledger.
2. **Collect** new ap@ messages from AP Agent's inbox, and archive each email and attachment.
3. **Triage** each email (Claude API, Haiku), then **read** each invoice (Claude API, Sonnet).
4. **Check, name and upload** each PDF to the company's *Not Recorded In SAP*.
5. **Add tracker rows** with status **Review**, plus the agent columns: File Path link, confidence, notes, suggestion.
6. **Load today's exports** from the *SAP Exports* SharePoint folder, match by rule, and send exceptions to the Claude API. Update Review and Pending rows forward-only.
7. **Rename** PDFs whose name fields you changed during review.
8. **Recorded rows:** stamp and move to *Awaiting Payment*. **Paid rows:** second stamp, then move to the vendor folder.
9. **Reminders:** on reminder days, prepare or send the owner emails (§7.8).
10. **Sweep,** write the audit log, save the state, and release the lock.
11. **Email you the summary** once a day (or after each run, your choice).

### 7.2 Tools
The real work goes through two services the program *calls*: the Claude API (reading and judgment) and Microsoft Graph (mail, files, tracker). Azure is the computer the program itself runs on, on schedule, with your laptop off. An always-on Emovis PC or GitHub Actions could do the same job; Azure is the tidiest for IT to manage.

- **Azure Container Apps job:** hosting.
- **Python:** the same AP Agent program.
- **Microsoft Graph, signed in as AP Agent:**
  - mail: reads AP Agent's copies of ap@, and sends reminder emails as ap@
  - files: upload, new versions, true moves
  - tracker: Excel Online edits that keep slicers and co-authoring
- **Claude API:** Haiku 5.5, Sonnet 5.5, optional Opus 5.5.
- **Azure Key Vault:** secrets.
- **Azure Storage:** ledger, state, email archive.
- **Log Analytics:** errors and alerts.
- **GitHub and GitHub Actions:** tested deployments that need your approval.

### 7.3 Tracker safety in production
- **The agent writes only:**
  - new rows (status Review)
  - empty cells
  - forward-only updates on Review/Pending rows, including # of Follow-Up Attempts +1 after a reminder is sent
  - its own columns
- **It never writes** Reviewed By, Recorder, Date Recorded, the SAP numbers, Payment Date or Paid By.
- **It finds rows by Agent Row ID** and re-reads each cell right before writing. If a person filled it in the meantime, the agent skips it.
- **All writes go in one batch per run,** in one Excel session, one call at a time. Throttling is handled.
- **Before go-live:** clean out the 4,615 leftover named ranges, and test row adds on a copy to confirm the formula columns fill and the slicers survive.

### 7.4 The AP Agent account
- **A licensed Microsoft 365 user.** Microsoft Graph only allows Excel edits for a signed-in account. It needs a mailbox, SharePoint access and Excel Online, which **Business Basic** (about $5.40 a month) or **Office 365 E1** (about $10) covers. **E5 is not needed.** If IT uses a Conditional Access rule to limit where it can sign in, the account also needs **Entra ID P1** (about $6) unless its licence includes it.
- **Subscribed to the ap@ group** so copies land in its inbox. Check for the first week that its message count matches the group's.
- **Allowed to send as ap@** (a Send As permission on the group, set by IT), so reminders come from the shared address.
- **Its rights are narrow:** edit access only to the four companies' *Accounts Payable* folders and the tracker.
- **It signs in once with MFA,** and the program keeps it signed in. That stays valid as long as it's used at least every 90 days, unless IT revokes it. If the sign-in ever lapses, you and IT get a "sign-in needed" email.

### 7.5 Monitoring
- **Alert emails** go to you and IT for:
  - a failed run
  - no successful run in 26 hours
  - "sign-in needed"
  - stale exports
  - reminders that failed to send
- **Daily summary email** to you.
- **Spend limit and alerts** on the Claude Console workspace.
- **A one-page runbook:** how to pause the agent, what each alert means, how to process manually while it's off.

### 7.6 IT checklist
1. **AP Agent account:** Business Basic or E1 licence (not E5), plus Entra ID P1 if Conditional Access is used, subscribed to the ap@ group, **Send As permission on ap@**, rights limited to the AP folders and the tracker.
2. **App registration** with delegated Graph permissions for mail (read and send) and files, and the one-time sign-in.
3. **Azure:** a resource group, the Container Apps job, a container registry, Key Vault, Storage, Log Analytics and alert emails.
4. **The GitHub → Azure connection** for deployments.
5. **A named IT owner** for the job.
6. **Sign-off on sending invoices to the Claude API:** Anthropic's commercial terms, and a Quebec privacy-law (Law 25) check for 1320's invoices.

### 7.7 Going live
1. **Port the code:** the Local Phase code gets the production connections (Graph and the Claude API). About 2–3 weeks.
2. **Shadow, 2 weeks:** production reads live mail and exports but writes only to a shadow folder and a shadow copy of the tracker, and sends no reminders. A daily comparison with what you actually did.
3. **Go live by company:** 1391 first, then 1279, 1280 and 1320. Within each company, in this order:
   1. rows and filing
   2. stamping and moves
   3. matching updates
   4. reminder emails (drafts, then sending; §7.8)

### 7.8 Reminder emails in production
The AP Agent sends the reminders itself, replacing the AP Reminder Emails tool. Claude isn't involved; the emails are built by code from a template.
- **Who's due:** the same rule as §6.7. Missing PO goes to the tracker's Requestor, Missing GR to the PO's Receptor; 2 or more days since the last reminder; invoices with several owners are flagged, not sent.
- **One email per owner,** from ap@ without a personal signature, with a Missing PO table (first) and a Missing GR table, oldest first, 30+ day items marked, and the PDFs attached from *Not Recorded In SAP*.
- **Wording and settings** live in an *Agent Settings* reminders section (subject, intro, closing, days between reminders, CC), so they change without a code edit. Tables in Aptos Narrow, body in Aptos, as in the current tool.
- **Owner email addresses** come from an email directory (the reminder tool's directory, moved to SharePoint). An owner not in the directory goes to For You.
- **Drafts first:** for the first weeks the agent saves each email as a draft in its own mailbox and lists them in the summary; you approve, and it sends. Once you're comfortable, *Agent Settings* switches to automatic sending.
- **After sending,** it adds 1 to # of Follow-Up Attempts on each invoice emailed and logs the email.

---
## 8. Your step-by-step tasks

### 8.1 Local Phase: one-time setup
1. **Back up the tracker,** then make the changes in §3:
   - insert GR Variance after GR
   - insert Reviewed By, SAP Doc # and SAP Payment # after Paid By
   - fill Reviewed By with "Legacy" on existing rows
   - paste the new Status formula, and add the GR Variance format and gray fill
   - add the Reviewed By dropdown
   - update SendInvoiceEmails, the pivot and anything else that uses column letters
2. **Create the sandbox folders** (§6.2) in *Claude Automation Test*, and set it and *Accounts Payable* to *Always keep on this device*.
3. **Connect Cowork** to *Claude Automation Test* (Stage A), and later also to *Accounts Payable* (Stage B).
4. **Let Claude build the vendor folder directory** from the four companies' folders, and confirm the close matches once.
5. **Pick the backtest invoices** (§6.5):
   - drag their original emails from Outlook into a *Backtest Inbox* folder Claude names
   - save a copy of their tracker rows as the answer key, outside the sandbox
6. **Save today's exports and a tracker copy** into *SAP Exports* and *Reference*.
7. **Run the backtest with Claude,** go through the scorecard together, and agree the rule fixes. Try a *Moves.bat* on the sandbox, and paste a Chase List into the AP Reminder Emails tool (drafts only).
8. **Switch to Stage B** once the criteria in §6.6 are met: Claude points the program at the live folders and turns on the 9:30 / 1:30 schedule.

### 8.2 Local Phase: daily (Stage B, for months)
1. **Morning, before 9:30 (about 5 minutes):** save the PO list, Material Documents, Requisition to Procurement and Minor Purchasing into *SAP Exports*.
2. **Before each run:** select new ap@ emails in Outlook and drag them into *00 Inbox*.
3. **After each run:** open *AP Review.xlsx*:
   1. **New Rows:** check each row against its PDF (already in *Not Recorded In SAP*), fix anything wrong, and type a name in Reviewed By.
   2. **Paste:** copy columns A–AG of the approved rows and paste them below the last row of the tracker.
   3. **Updates** and **Variances:** apply the updates you agree with; chase large variances.
   4. **For You:** act on it.
4. **On reminder days (every 2 days):** paste the Chase List into the AP Reminder Emails tool, review the drafts and send.
5. **As usual,** record in SAP (Recorder, Date Recorded, SAP Doc #) and pay (Payment Date, Paid By, SAP Payment #). You no longer stamp: the next run stamps them.
6. **After you've reviewed the run (at least once a day):** double-click each company's *Moves.bat* (or *Run all moves.bat*) and glance at the summary.
7. **Once a week:** ask Claude for the scorecard and note any rule fixes.

### 8.3 Production: before and during the build
1. **Send IT the checklist** (§7.6) and agree a named owner.
2. **Set up the Claude Console** (or ask your Team admin):
   - an organization linked to the Team plan for the monthly API credit
   - an "AP Automation" workspace with a spend limit
   - its API key handed to IT for Key Vault
3. **Get the data sign-off** (Anthropic terms, Law 25 check).
4. **Confirm the Vendor Master** the program builds: the tracker name, SAP supplier ID and folder name per vendor.
5. **Move the reminder email directory** to SharePoint and set the reminder wording in *Agent Settings*.
6. **During shadow:** read the daily comparison and approve each go-live stage.

### 8.4 Production: daily
1. **Morning (about 5 minutes):** save the same exports into the SharePoint *SAP Exports* folder, from any computer.
2. **Filter the tracker to Status = Review.** For each row:
   - open the PDF from File Path
   - fix fields if needed
   - type your name in Reviewed By (the row becomes Pending or Ready)
3. **Read the summary email,** and handle the exceptions. While reminders are on drafts, approve them there.
4. **Record Ready invoices** in SAP and enter Recorder, Date Recorded and SAP Doc #. The PDF moves itself.
5. **When you pay,** enter Payment Date, Paid By and SAP Payment #. The PDF moves itself.
6. **To pause the agent,** set *Agent Settings* to Off; work continues manually.

---

## 9. Costs and options

### 9.1 Local Phase
**$0 extra:** two runs a day on your Claude Team seat, for as long as the Local Phase lasts.
- The backtest is spread over several days so it stays inside your usage limits.
- If you hit limits regularly, upgrading one seat to Premium is the fix.

### 9.2 Production, recommended setup
**Assumptions:**
- 200 invoices and 300 emails a month.
- Haiku triages, Sonnet reads, and code does matching, stamp checks and reminders.
- Claude is asked about roughly 90–150 exceptions a month, only when something changed.
- Prices: Haiku 5.5 at $0.10/$0.50, Sonnet 5.5 at $2/$10, and Opus 5.5 at $4/$20 per million input/output tokens.

| Item | Month |
|---|---|
| Triage (Haiku) | ~$0.10 |
| Invoice reading (Sonnet, ~$0.03–0.05 each) | ~$6–10 |
| Exception opinions (Sonnet) | ~$8–15 |
| **Claude API** | **~$15–30** |
| Azure (compute within the free allowance; registry ~$5; Key Vault, Storage, logs) | ~$6–11 |
| AP Agent licence (Business Basic or E1, plus Entra ID P1 if IT needs it) | ~$5–16 |
| **Total** | **~$27–57** |

Reminder emails add no cost: they're sent through Microsoft Graph with no Claude call. Your Team plan's monthly API credit ($20 per Standard seat, $100 per Premium seat) may cover most or all of the Claude part.

### 9.3 Options and what they cost

| Option | Monthly total | Notes |
|---|---|---|
| Runs 1×/day | ~$27–46 | Same cost; invoices wait up to a day |
| Runs 3×/day (default) | ~$27–46 | |
| Runs hourly, 8–5 weekdays | ~$27–46 | Compute stays within the free allowance |
| Opus for exceptions | ~$35–60 | Better reasoning on hard cases |
| Opus for every match decision (the v9 design) | ~$95–120 | Not recommended |
| 2× invoice volume | ~$42–78 | Grows with the number of documents |
| **No change detection** (re-ask about every pending invoice each run) | ~$1,200 (3×/day); ~$3,600 (hourly) | The design prevents this |

**One-time:** about $20–60 of API usage to replay the test set during the production build and shadow. Claude Code build work uses your Team seat.

---

## 10. Timeline

| # | Step | Duration |
|---|---|---|
| 1 | Tracker changes, sandbox, program v1 (collect, read, check, name, review spreadsheet) | ~1–2 weeks |
| 2 | Matching rules, chase list, stamping, ledger; backtest 150–200 invoices; fix rules | ~1–2 weeks |
| 3 | Local Phase Stage B: live folders, 9:30 and 1:30 runs | Months, until production is ready |
| 4 | IT setup (can start any time) | IT's lead time |
| 5 | Production connections (Graph, Claude API, Azure), including reminder sending | ~2–3 weeks |
| 6 | Shadow | 2 weeks |
| 7 | Go live by company | ~2 weeks |

---

## 11. Risks, controls and future improvements

### 11.1 Risks and controls

| Risk | Control |
|---|---|
| Changed bank details or a lookalike sender (fraud) | Never acted on; always on For You; call the vendor at a known number |
| Duplicate invoice | Normalized invoice-number check, a vendor + amount + nearby-date check, and an identical-file check |
| Misread field | Code checks on every answer, confidence levels, and human review of every row (the Review status) |
| Wrong GR = Yes | Only the code's calculation sets GR; stale exports mean no GR calls; zero tolerance in testing |
| Wrong PO suggested | Suggestions are never filled in automatically; scored separately in the backtest |
| Reminder sent to the wrong person or too often | Owners come from the tracker and PO list plus a directory; several owners means flag, not send; drafts first; minimum days between reminders |
| Tracker edited at the same time as the agent | Row IDs, re-reading before writes, and empty cells and agent columns only |
| AP Agent sign-in lapses | "Sign-in needed" alert, then a one-time re-sign-in |
| The agent stops silently | Alert if there's no successful run in 26 hours |
| Key-person dependency | A runbook, a named IT owner, and "agent off" as a normal, safe state |
| Unexpected cost | Change detection, a spend limit and alerts |

### 11.2 Future improvements (not in this plan)
- **Automatic SAP exports,** scheduled to SharePoint or through SAP's standard APIs, removing the morning export step.
- **Parking invoices in SAP for a person to post,** only after a clean quarter.

---

## 12. Decisions and open questions

### 12.1 Decided (v11, November 3, 2026)
1. **Paid rule, AUTOPAY included:** every row gets a Payment Date and an SAP payment document. Paid = Payment Date + Paid By + SAP Payment #. AUTOPAY gets no special case.
2. **Reviewed By:** kept. Anyone on the AP team (Arko, Valentina, Mina) can sign off a row.
3. **Column layout:** the new columns go where §3.2 places them. Arko will update SendInvoiceEmails, the pivot and other files that refer to columns by letter.
4. **Characters Windows doesn't allow in file names:** replaced with a hyphen (Tenable/Cleverbridge → Tenable-Cleverbridge).
5. **GR tolerance:** GR counts as covered when the open GR (Delivered − Invoiced) falls short of the net amount by no more than **0.5% of the net amount, capped at $25**. The gap is written in Agent Notes. Example: Ace Applications PO 4500952118, a weekly invoice of $13,428.00 against GR of $4,630.40 + $4,389.60 + $4,389.60 = $13,409.60. The gap is $18.40 (0.14%), within tolerance. An exact match would need lines 20 and 30 at $4,398.80.
6. **Paid folders:** all four companies use Vendor\YYYY\MM YYYY. **Vendor Folder Directory:** at the start of the Local Phase, once Arko's computer is connected, Claude scans the existing vendor folders in all four companies and builds a directory mapping supplier ID and tracker name to the real folder name in each company. Exact matches are added automatically. Close matches are marked "confirm" for Arko to approve once, for example "ACC Business" → "AT&T/ACC Business". The agent checks the directory before filing and never creates a vendor folder without approval.
7. **Scope:** the agent skips Amex charges and employee expenses. Intercompany invoices and all other real invoices are in scope.
8. **Claude API:** the Team plan is believed not to include API access. Option A: a Team plan admin links a Claude Console organization, which may give monthly API credits (to be confirmed). Option B: a separate pay-as-you-go Console account, about $15–30 a month (§9.2). The Local Phase needs neither.

9. **Local Phase (November 6):** the Test Phase becomes the Local Phase. It's tested first in the isolated sandbox, then runs on the live AP folders from your laptop twice a day, for months. Runs at 9:30 am and 1:30 pm ET (you work 8–4).
10. **Moving files:** Claude can write and overwrite files on the laptop but can't move or delete them, so each company gets a *Moves.bat* that you run (§6.3).
11. **GR Variance on the tracker:** a new column after GR, plus a Variances sheet on the review spreadsheet (§3.2, §6.4).
12. **AP Agent licence:** Business Basic or E1; E5 isn't needed.
13. **Name (November 13):** "AP Bot" is renamed **AP Agent** (the program plus its M365 account).
14. **Reminder emails (November 13):** both are in the plan. Local Phase: the agent prepares a paste-ready Chase List and the AP Reminder Emails tool sends it (§6.7). Production: the agent sends the reminders from ap@, drafts first, then automatically (§7.8).
15. **Send As on ap@ (November 13):** expected to be granted by IT; it stays on the IT checklist (§7.6).
16. **PO currency (November 13):** Arko will add a currency column to the PO list export, so the agent can check the invoice currency against the PO.

Earlier decisions still stand.

### 12.2 Open questions
- Who is the Team plan admin, and can they link a Console organization?
- Should Ace Applications GR lines 20 and 30 be corrected in SAP to $4,398.80?

---

## Change log
- **November 13, 2026:** AP Bot renamed AP Agent (columns, settings and folders too). Reminder emails added: Chase List for the AP Reminder Emails tool in the Local Phase (§6.7), agent-sent reminders from ap@ in production (§7.8), Send As on the IT checklist, removed from future improvements. Send As expected from IT; currency column to be added to the PO export. PO list findings added (§2.3) and the exception shortlist described (§4.1 #8). PO suggestions scored separately in the backtest.
- **November 6, 2026:** Test Phase renamed Local Phase (sandbox first, then live folders for months). Runs at 9:30 am and 1:30 pm. Moves.bat per company. GR Variance column and Variances sheet. Azure explained. AP Bot licence: Business Basic or E1, not E5. Plan becomes a living document with no version numbers.
- **November 3, 2026:** Answers to the eight open questions (§12.1 #1–8).
- **October 31, 2026 and earlier:** v7–v10 (tracker statuses, one program for both phases, code-first matching, costs).
