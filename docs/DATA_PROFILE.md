# Data profile

What the real files look like, and where they differ from the plan. Column
names and counts only; no row data. Read the part you need when a task
touches real files. Claude keeps it current: when the data contradicts the
plan, add a line under "Plan vs. data" and ask Arko.

## Sandbox inventory (November 13, 2026)

```
AP Folders\
  1279 - Emovis Technologies US\Accounts Payable\
  1280 - Emovis Operations NA (Puerto Rico)\Accounts Payable\
  1320 - Emovis Technologies Quebec\Accounts Payable\
  1391 - Emovis US, Inc\Accounts Payable\      (+ the tracker copy)
```

Each `Accounts Payable` holds the three live-named folders. Files per
company (Not Recorded / Awaiting Payment / Vendors' Files):

| Company | Not Recorded | Awaiting | Vendors' Files | Vendor folders (empty) |
|---|---|---|---|---|
| 1279 | 22 | 6 | 318 | 153 (103) |
| 1280 | 3 | 4 | 144 | 53 (4) |
| 1320 | 16 | 0 | 100 | 47 (25) |
| 1391 | 89 | 19 | 855 | 103 (41) |

Missing compared with §6.2: `00 Inbox`, `SAP Exports`, `_agent`,
`Scoring`, `AP Review.xlsx`. All files are downloaded (none cloud-only,
none zero-byte).

Created by Claude on November 13, 2026: `1391 - Emovis US, Inc\Accounts
Payable\Automation\Smoke test\` (dummy files, a batch file, a script).

How the sandbox was built (Arko's *Copy AP Sandbox* script, read with his
OK): robocopy recreated every folder empty, then copied only the files
whose name matches a tracker File Name, then the tracker. 1,576 copied,
109 tracker rows had no file on disk.

## Beta tracker (the file the program reads)

`1391 - Emovis US, Inc\Accounts Payable\2026 Accounts Payable Beta.xlsx`,
made November 13, 2026 from the sandbox tracker copy, which is left
untouched beside it. Changed through Excel itself (COM), never openpyxl,
so the slicer, 3 slicer caches and 2 pivots survived (checked).

- 37 columns, A–AK: … PR/PO, GR, **GR Variance** (P), Follow-Up Date …
  Payment Date, Paid By, **Reviewed By** (AE), **SAP Doc #** (AF),
  **SAP Payment #** (AG), Age, Aging Range, Status, File Name (AH–AK).
  Column M is **Requestor**.
- Reviewed By = Legacy on all 1,643 rows (§3.2), dropdown = the Recorder
  names plus Legacy. GR Variance: format `#,##0.00;(#,##0.00)`, light gray
  fill when filled.
- Status uses the §3.3 formula: Paid 1,470, Pending 105, Recorded 38,
  Ready 30. Before: Recorded 1,505, Pending 107, Ready to Record 31. The
  difference is 3 rows that have a Date Recorded and now count as
  Recorded.
- The agent columns (Agent Notes … Last Agent Check) were not added; in
  the Local Phase they live on the review spreadsheet (§3.2).
- A filter that was active in the copy was cleared before the changes.

## Tracker profile (original sandbox copy; column names only)

- Sheets: *AP Invoices* (table `APInvoices`, header in row 2, title in
  row 1, 1,643 data rows), *Zach Invoices & POs* (pivot), *AWS PO Tracker*
  (table: Item, Owner, PO, then month and GR columns), *# of Follow-Up
  Attempts* (pivot); three hidden sheets of removed or voided rows.
- `APInvoices` columns A–AG: Date Received, Company, Vendor ID, Vendor
  Name, Invoice #, Invoice Date, Currency, Tax, GST, QST, Amount,
  Description, *(M: see Plan vs. data)*, PR/PO, GR, Follow-Up Date,
  # of Follow-Up Attempts, Last Update, Recorder, Date Recorded, Notes, GL,
  WBS/Cost Center, Service Period, Passthrough, Project, Passthrough Month,
  Payment Date, Paid By, Age, Aging Range, Status, File Name. The last four
  are formulas.
- Dropdowns (typed lists, not ranges): Company `1279 - Tech US`,
  `1280 - Puerto Rico`, `1320 - Quebec`, `1391 - US`; Currency CAD, EUR,
  GBP, USD; PR/PO `N/A`, `No` (warning only, so PO numbers are typed); GR
  Yes, Partial, No, N/A; Recorder three names; Service Period Annual,
  Multi-Year, Other; Passthrough Yes, Verify, No; Project FTE, CTIO; Paid
  By four names plus AUTOPAY, Paid, N/A. The lists stop short of the last
  rows in several columns (for example Recorder to row 1130).
- File Name formula: `Vendor Name & " Inv. " & Invoice # & " " &
  TEXT(Invoice Date,"m-d-yyyy") & " " & prefix & TEXT(Amount,
  "#,##0.00;(#,##0.00)")`, prefix `CAD$`, `€`, `£`, otherwise `$`;
  `MISSING INFORMATION` if any of the four fields is blank.
- 1 slicer with 3 slicer caches, 2 pivots, 4,618 defined names (4,615
  hidden, 512 broken).

## What M2 found in the Beta tracker (November 14, 2026)

Counts and formats only, read from the sandbox Beta tracker.

- **PR/PO cell, all 1,643 rows.** Every PO is 10 digits starting with 45;
  every requisition is 10 digits starting with 20. 1,197 rows hold one PO,
  331 `N/A`, 38 `No`, 13 `Minor PR <number>`, 13 `PR <number>` (2 with a
  trailing space), 51 several numbers: 31 with `/` (8 of them with spaces
  around it), 12 with `, `, 2 with ` - `, and 2 mixing POs and a PR. The
  longest cell has six POs and a PR. No other wording occurs. The reading
  is in `rules/matching.toml` (`[pr_po]`).
- **Open rows and their GR** (what M2 has to reproduce): Pending with one
  PO and GR No 40; Pending `No` 38; Ready with one PO and GR Yes 23;
  Pending `Minor PR` 13; Pending `PR` 11; Ready `N/A` 7; three Pending rows
  with several numbers (two No, one Partial).
- **1320 tax columns** (145 rows): 118 CAD rows with GST and QST, 3 CAD
  with QST only, 18 CAD and 5 USD with no tax, 1 USD with GST and QST.
  **The Tax column is empty on every 1320 row**, so "a foreign vendor's
  tax sits in Tax" (Decisions 12) cannot be checked from history.
- **AWS PO Tracker sheet** covers the AWS account to PO map: Item is
  `<account name> (<12-digit account number>)`, then Owner and PO, then a
  month column and a GR column per month. Of 18 accounts, 11 have a PO, 2
  a `PR <number>`, 5 nothing. The title row names the payer account and
  invoice numbers.
- `Automation\SAP Exports` was created empty by Claude on November 14,
  2026, for input 2.

## SAP exports (November 14, 2026)

Profiled read-only by a subagent; column names and counts only. Files in
`Automation\SAP Exports`, named `<kind> 11-14-2026.xlsx`: *Purchase Order
list*, *Material Documents*, *Requisition to Procurement*, *Minor
Purchasing*. The column names the loader uses are in `rules/exports.toml`.

- **All four:** one sheet `SAPUI5 Export`, header in row 1, no title or
  total rows. Every ID is text; amounts are numbers with at most two
  decimals; dates are real dates. 11 company codes; ours are four.

| File | Rows | Columns | Our four | Exact duplicates |
|---|---|---|---|---|
| Purchase Order list | 9,006 | 19 | 2,197 (1279: 688, 1280: 495, 1320: 250, 1391: 764) | 7, of which 5 in ours |
| Material Documents | 19,472 | 19 | 5,967 | 0 |
| Requisition to Procurement | 3,570 | 20 | 1,312 | 0 |
| Minor Purchasing | 5,865 | 19 | 1,047 | 0 |

- **PO list** (one row per PO line): `Purchase Order` is PO and item
  together (`45…/10`), `Purchasing Document` the PO alone. Money columns:
  `Net Order Value`, `Delivered amount`, `Invoiced amount`, `Amount to
  deliver`, `Amount to invoice`; one `Currency` per row (ours: USD 1,897,
  CAD 174, EUR 125, GBP 1). Also `Receptor`, `Short Text`, `Delivery
  Date`, `Status of document` (Approved, Without release strategy,
  "Awaiting Aproval", Hold), `Vendor Name`, `Company Code`, `Cost Center`,
  `G/L Account`, `Order Quantity`, `Supplier`, `WBS Element`. The file
  saved at 15:07 on November 14 has 21 columns: Arko added `Deletion
  Indicator` and `Special Gen. Block`, and both are empty on all 9,006
  rows, so they tell nothing yet (not in `rules/exports.toml`). Still no
  closed ("delivery completed", "final invoice") flag. Ours: 1,467 POs, 328 suppliers; no PO mixes currency,
  supplier or company. 644 lines on 497 POs have Amount to invoice above
  zero; 52 lines are invoiced beyond what was delivered.
- **Material Documents** (one row per goods-receipt line): no company
  column; `Plant` gives it (2791 = 1279, 2801 = 1280, 3201 = 1320,
  3911 = 1391; the loader takes this map from the requisition files).
  `Mov. Type` is 101 (receipt) or 102 (reversal, negative). `Amount DC`
  is in `Document currency`. No PO item column; `Pos.` looks like the
  item divided by 10. `Reference` is filled on 28% of our lines (plan:
  29%). Per PO, the receipts add up to the PO list's Delivered amount on
  98.4% of the POs in both files.
- **Requisition files** (one row per requisition line, same layout):
  `Purchase Requisition / Pos` (`20…/10`), `Purchase Order` (`45…/10`,
  blank = not a PO yet), `Status of document` (adds Cancelled), `Plant`,
  `Company Code`. Supplier columns are empty in Requisition to
  Procurement. The two files share no requisition. Ours: 1,540
  requisitions, 47 not converted; none maps to more than one PO.
- **Across files:** 92% of the POs in Material Documents and 96-99% of
  the POs that requisitions became are in the PO list; the rest are
  missing from it (saved filter, as §2.3 says).

## GL and vendor subledger exports (November 14, 2026)

Profiled read-only by a subagent. Eight files in `Automation\SAP Exports`,
one sheet `Data` each: `<company> GL 11-14-2026.xlsx` and `Vendor Items`
per company. The export loader picks files by words in the name and
ignores them; `apagent match` is unchanged. No code reads them yet.

- **Window:** the last 12 months only (posting dates 2025-11-14 to
  2026-11-13), not the whole ledger. Rows: GL 19,984 / 10,432 / 4,108 /
  25,620 (1279 / 1280 / 1320 / 1391); Vendor Items 1,243 / 978 / 383 /
  2,125.
- **GL columns (20):** G/L Account, Short Text, Clearing Document,
  Document Number, Posting Date, Amount in Local Currency, Text,
  Reference, Profit Center, Cost Center, WBS Element, Trading Partner
  No., Document Header Text, Assignment, Posting Period, Fiscal Year,
  Entry Date, Time of Entry, User Name, and an empty Cleared/Open
  symbol. **Missing:** company, document type, document-currency
  amount, vendor, Material Document number, clearing date.
- **Vendor Items columns (17):** Company Code, Supplier, Vendor
  Description, Posting Date, Document Number, Document Type, Document
  Date, Text, Amount in Doc. Curr., Document Currency, Amount in Local
  Currency, Local Currency, Clearing Date, Clearing Document, Payment
  Date (the due date on invoices), Entry Date, User Name. **Missing:**
  the vendor's invoice number (Reference) and the PO. The invoice
  number is only inside Text ("<vendor> Inv. <number>, <amount>") and
  cannot be parsed on about 18% of invoice rows. Types: RE invoice, KZ
  payment, FF / FM manual invoice, PN expense, AB clearing. Invoices
  are negative, credit memos positive.
- **Account 40810010** (GR/IR clearing, 5,651 rows, 99% cleared; 57
  open, the oldest of 2026-08-05). By document number: 5000… goods
  receipt (negative; a cancellation is positive, often with reference
  "CANCEL GR"), 5500… invoice (positive; a credit memo negative), 6000…
  clearing document, 1000… manual journal.
- **Assignment:** 15 digits = PO (10) + line (5, `00010` = Pos. 1) on
  94% of 1279 and 1391 rows, 90% of 1320, but only 2% of 1280 (free
  text there). 99% of the parsed POs are in the PO list.
- **Goods receipt to invoice:** the two share a clearing document.
  Same assignment + same clearing document + equal amount finds a
  receipt for 87% of invoice rows, exactly one for 72%. 35% of clearing
  documents hold several receipts and invoices of one PO line. The
  invoice row's Reference is the vendor's invoice number (always
  filled); on 61% the same number is also typed on the receipt.
- **To Material Documents:** no shared key; PO + Pos. + posting date +
  amount matches 81% of GL receipt rows.
- **Open GR, GL against PO list:** of 33 POs open in the GL, 31 agree
  with Delivered − Invoiced to the cent. Of 124 POs the PO list shows
  as not zero, only 31 agree: about half have receipts older than the
  window, and some the GL shows fully cleared (not explained: PO
  4500950649, 12,960.00 open in the PO list, cleared in the GL). The
  GL is in local currency only, so 1320's USD POs cannot be compared.
- **Vendor Items against the tracker** (company + vendor ID + invoice
  number from Text): 96% of the Paid rows are found, 99% of those with
  the same amount. One open row is already posted and paid (row 79,
  CASI-11995). No unreversed duplicate invoice.
- **Examples.** The rent credit (PO 4500937585): the invoice of
  24,405.25 was posted as 13,363.64 on line 1 (against the receipt of
  13,363.64) and 11,041.61 on line 2, where the credit memo reverses
  it. The telecom credit of 706.72 clears with its cancellation receipt
  in one large clearing document. The AWS credit of 69.87 is still open
  on 40810010 with that PO line's receipt and invoice part.
- **Offsetting accounts of receipts,** by count: 60434000, 60435000,
  61328000, 61520000, 62110000.

**Re-exported with more columns (November 14, 2026, 23:00; same file
names, same 12 months, same row counts).**

- **GL, new and always filled:** Company Code, Local Currency, Amount
  in Doc. Curr., Document Currency, Document Type. On 40810010: WE
  2,796 (goods receipt negative, cancellation positive), RE 2,535
  (invoice positive, credit memo negative), AB 306 (clearing), SA 14
  (manual). Tell a cancellation or credit memo by the sign; the
  Reference says "CANCEL" or "-CR" on few of them.
- **Vendor Items, new:** Reference, filled on every invoice row (RE,
  FF, FM, PN), on 21% of payments. It equals the GL invoice row's
  Reference on all 1,599 documents found in both.
- **Tracker join with Reference** (company + vendor ID + invoice
  number): 94.2% of Paid rows exact, 95.9% ignoring spaces, dashes and
  leading zeros; 99.3% of those with the same amount. No better than
  parsing Text, because the misses are differences in how the number is
  written, not missing numbers: a prefix (INV-2025-142844-555726 in the
  tracker, 142844-555726 in SAP), slashes for dashes (FAC/2024/00138),
  a two-digit year (about 20 FPL rows), one posting for several tracker
  rows. So the check needs a normalised comparison plus the amount, and
  a miss proves nothing.
- **Posted twice without a reversal** (RE rows): two. 1280 vendor
  185266 reference 30677 with two amounts (probably a rebooking); 1391
  vendor 187170 reference vcgemv2025100, two postings of 3,750.00
  (documents 5500000007 and 5500000008). Checked November 15: not a
  duplicate. **The Reference field is cut at 16 characters**, so
  invoices …-1008 and …-1009 both read "VCG-EMV-2025-100"; the Text
  column has the full numbers.
- **Open GR against the PO list:** unchanged with document-currency
  amounts (31 of 124), also for 1320. The gap is cleared POs and
  receipts older than the window, not currency.
- **Still no key** from a GL receipt row to Material Documents; Vendor
  Items has no PO, so the link to a PO line goes through the GL by
  document number.

## AP Reminder Emails workbook (November 14, 2026)

Profiled read-only by a subagent (sheet layout and the macro's source;
nothing was run). `AP Reminder Emails.xlsm` sits in the sandbox next to
the trackers (`1391 - Emovis US, Inc\Accounts Payable`). Its Directory
sheet holds employee email addresses: it never goes into git.

- **Reminders** sheet, table `tblReminders`, header in row 8. Column A is
  `Skip`. **The paste layout is the tracker's columns A:Q, in tracker
  order, pasted into B:R:** Date Received, Company, Vendor ID, Vendor
  Name, Invoice #, Invoice Date, Currency, Tax, GST, QST, Amount,
  Description, Requestor, PR/PO, GR, Follow-Up Date, # of Follow-Up
  Attempts. Then columns the workbook fills itself: Days, Missing, Email,
  Status, PDF, Result, Sent On. Above the table: Mode (Test / Send),
  Draft (On / Off), GR deadline day.
- **Settings**: sender (shared mailbox), CC, test address, days between
  reminders (2), the PDF rule, each company's *Not Recorded In SAP*
  folder, day colour thresholds (10, 20, 30) and all the email wording.
- **Directory**, table `tblDirectory`: Name (the requestor exactly as in
  the tracker), Email, Source, Added On. About 20 names.
- **Send Log**: Sent On, Mode, Requestor, Sent To, Missing PO, Missing
  GR, Invoices, Attachments, Result.
- **What the macro does** (`RunReminders`; also PasteRows, CheckRows,
  ConfirmSent, ClearRows, LookUpEmails):
  - Missing = PO when PR/PO is blank or "No"; Missing = GR when PR/PO
    holds a PO and GR is blank or "No". A row is left out when PR/PO is
    N/A or contains "PR", when GR is Yes, N/A or Partial, or on Skip.
  - One email per requestor, looked up by exact name in Directory (then
    Outlook); several requestors, none, or no email = "Check".
  - It attaches the invoice PDFs from the company's *Not Recorded In
    SAP* folder, found by the house file name, then by invoice number.
  - Draft On saves drafts; Draft Off sends. In Send mode it adds 1 to
    # of Follow-Up Attempts and holds back a requestor emailed in the
    last 2 days. Needs classic desktop Outlook.

## Inbox emails (November 15, 2026)

Profiled read-only by a subagent: all 351 `.msg` files in
`Automation\00 Inbox`, each opened with extract-msg and every PDF with
PyMuPDF, nothing written to the sandbox. The classes below are from
keyword rules, corrected by reading all subjects and about 60 emails;
they are estimates (right on roughly 85 to 90%), not the program's
triage. Senders are given by domain only.

- **Files:** 351, all `.msg`, all open cleanly; no cloud placeholders,
  no locked or empty files. 60 KB to 17.9 MB, median 179 KB. Reading
  all of them takes about 3 minutes. File names are the subject with
  characters replaced and often an Outlook `(n)` suffix: not a key.
- **Dates:** October 18 to November 13, 2026, about 90 emails a week,
  13 to 25 a working day. Every email has a date with a US Eastern
  offset.
- **Identity:** every email has an internet Message-ID. One pair shares
  one (the same email saved twice); no two files are identical.
- **Senders:** 137 internal (emovis.com 111, emovis.ca 14, emovis-pr.com
  7, abertis-ams.com 5) and 214 external from 82 domains. Vendors often
  send through a billing platform (Intuit, Billtrust, Xero, FreshBooks,
  Sidetrade), so the sender's domain is often not the vendor's. `ap@`
  is in To on 263 emails and in CC on 88. 41 are forwards, 80 replies;
  on every forward the original sender is in the quoted `From:` line
  (19 times the SAP notification sender at abertis.com).
- **Bodies:** plain text on 350 (one is empty). Median 1,800
  characters; 10 are over 20,000 (long reply threads, the new message
  on top).
- **Attachments** (counted by `apagent collect`; the subagent's first
  count was higher and did not add up): 1,146 files and 13 attached
  emails. 740 files are inline signature images. Outlook's `hidden`
  flag tells them apart; size and content-id do not (42 logos are over
  50 KB, and many PDFs carry a content-id). The 406 real ones: 383
  PDFs (12 of them inside attached emails), 12 spreadsheets (11 xlsx,
  1 csv), 11 photos. PDFs per email: none 139, one 142, two 40, three
  or more 30.
  The same name twice in one email: 57 emails (`image001.png`), 4 among
  real attachments. 13 short (8.3) names have a clipped extension, so
  the long name is the one to use. No zip, no `.eml`, no S/MIME, no
  `winmail.dat` left over.
- **Attached emails:** 13 in 12 emails, all without a file name. 11 are
  the original SAP goods-receipt mail, each holding the receipt PDF.
- **PDFs:** 383 (371 loose, 12 inside attached emails), 345 different
  files. 1 page 171, 2 pages 128, 3 to 5 pages 53, 6 or more 19 (up to
  60). None encrypted or damaged. Of the 345 different files, **17
  have no text on any page and 36 have some pages without text** (a
  scanned timesheet behind an invoice): whole invoices of one regular
  vendor are image-only. No PDF holds several invoices; long
  ones (AWS, telecom) are one invoice with detail pages.
- **Emails with several PDFs (46):** the team's own chase mails with
  many different invoices (30 in one, 14 in another); goods-receipt
  forwards with one to three invoices; an invoice plus supporting files
  (timesheets, hotel and meal receipts, a brochure, a W-9); a statement
  plus its invoices; travel receipts.
- **The same PDF in two emails:** 37 PDFs, 34 emails. 23 times a
  goods-receipt forward and a chase mail, 9 times two invoice emails
  (the vendor's and an internal forward), 5 times two chase mails. A
  reminder series re-sends the same PDF each time (7 and 8 reminders
  from two vendors).
- **What the emails are** (estimate):

  | Kind | Emails |
  |---|---|
  | Vendor invoice | 100 |
  | Vendor reminder / past due, usually with the invoice copy | 40 |
  | Forwarded SAP goods receipt | 35 |
  | Marketing, account notices, verification codes | 30 |
  | Internal conversation | 30 |
  | Receipts, expenses, travel | 24 |
  | Statement | 22 |
  | The AP team's own chase mails ("Invoices Awaiting GR / PO") | 17 |
  | PO / PR / vendor-setup mail | 15 |
  | "Your bill is ready" with a link, no PDF | 14 |
  | Remittance / payment notice | 12 |
  | Vendor conversation | 9 |
  | Credit memo | 1, plus 2 under an "invoice" subject |
  | Bank-detail change | 0 |
  | Not mail (mailbox warm-up items) | 2 |

- **Confusing cases found:** a credit memo under "Your Invoice Is
  Attached"; a statement email whose PDFs are invoices; a past-due
  notice whose PDF is the notice, next to reminders whose PDF is the
  invoice; "your payment was processed, invoice attached" (already
  paid); a receipt that exists only as a photo.
- **Forwarded SAP goods receipts (Decisions 17).** The form is always a
  2-page PDF, nearly always named `Data for Invoicing.PDF`; 40 found
  by their text (one is named after its receipt number). Page 1: our
  company, the vendor, and a row "Goods receipt: Date | Nº Order |
  Vendor code" (receipt number and date, PO, supplier ID). Page 2: a
  line table "PO./Pos. | Quantity | Description | Unit price | Amount"
  and "Total amount to be invoiced" with the currency. **It never
  holds the invoice number.** The invoice is attached beside it in 32
  of the 35 emails; 14 forwards start with a short Vendor / GR# / PO# /
  INV# note. Subjects: mostly "Goods Receipt 2026/50026…", but the
  Puerto Rico forwards keep the vendor's subject. The Quebec team
  forwards the SAP mail as an attached email. Dates are written two
  ways (dd.mm.yyyy and mm/dd/yyyy).
- **Company and currency on the page** (344 PDFs): 1391's name on 118,
  1279 on 56, 1320 on 31, 1280 on 6, two names on 4, no full name on
  129. 249 show only `$`: USD or CAD has to come from the company and
  the vendor. 28 PDFs are in French, about 5 in Spanish.
- **AWS:** four invoice emails from aws.com, one PDF each, one invoice
  per PDF (2 to 50 pages), for two different accounts. The account
  number is in the subject and at the top of page 1, the invoice
  number equals the file name, and one of the four is a credit memo.
  Also three "no remittance" collection mails, a credit-memo summary,
  and internal mails re-attaching the same 50-page invoice under two
  project charge names.
- **Sensitive items in the mailbox:** a vendor's ACH / wire
  instructions as a PDF, one-time verification codes, a W-9 and an
  insurance certificate.
- **No text addressed to an AI** was found in any email or PDF.
- **Limits:** four weeks of mail. Credit memos, bank-detail changes
  and PDFs with several invoices are barely or not in it; that does
  not mean they do not happen.

## Plan vs. data

Where the real files differ from `AP_Automation_Plan.md`. One line each,
with what was decided.

- **The inbox is not only vendor mail** (§4.1 #2 has seven email types).
  39% is internal: goods-receipt forwards, the team's own chase mails,
  conversations. Decided (November 15): three more types (goods
  receipt, reminder, the AP team's own outgoing mail), and an invoice
  to read can come with a statement, a reminder or a goods receipt.
- **An email is not the unit for duplicates** (§4.1 #4). The same
  invoice PDF arrives in forwards, chase mails and reminder series, so
  duplicates are found per PDF (identical file) and per invoice
  (vendor and normalised number), and the email only by its Message-ID.
- **About one PDF in six has pages without text**, so "the invoice
  number appears in the PDF text" (§4.1 #4) cannot run on them. Claude
  reads the page image; the check is skipped with a flag and lower
  confidence, never passed silently.

- **Amount to invoice is not always Delivered minus Invoiced.** On 1,526
  of our 2,197 PO lines the two agree; on 660 Amount to invoice is higher
  (mostly lines not fully delivered, where it is what is left of the
  order); on 41 it is lower (36 of them zero). Arko (November 14): open GR
  is how much more Amount to invoice is than Amount to deliver. The code
  takes the lower of that and Delivered minus Invoiced as the open GR, and
  the lower of ordered minus invoiced and Amount to invoice as the funds
  left.
- The PO list has the currency column (§12.1 #16 done), and *Minor
  Purchasing 1* is no longer exported.

- Sandbox folder is *Claude Automation\AP Folders*, not *Claude Automation
  Test*. Use the real name.
- Sandbox layout is `<company>\Accounts Payable\<three folders>`, one level
  deeper than §6.2, mirroring the live folders, and the tracker copy sits
  in 1391's `Accounts Payable`. Decided: keep it (Decisions 2).
- **The §3 tracker changes are not in the live tracker.** They are in the
  Beta tracker in the sandbox (Decisions 7). The program must still read
  columns by header name, because the live tracker differs.
- Column M's header was a person's name in the copy. Arko fixed the live
  tracker; the Beta tracker says Requestor (Decisions 3).
- Tracker has 1,643 rows (plan: 1,561); open now: 107 Pending, 31 Ready to
  Record (plan: 86 Pending).
- About 51 rows carry several POs in PR/PO (plan: 11), written three ways:
  `/`, `, ` and ` - `. Also seen: `PR <number>`, `Minor PR <number>`, and
  PO and PR mixed in one cell.
- Typed values are not always clean: `yes` (11 rows) and `usd`, `no`,
  `No ` with a trailing space, a Project value outside its list, 3 blank
  Vendor IDs, 2 five-digit Vendor IDs, 1 blank Currency. Compare
  case-insensitively and trimmed.
- 3 company + vendor + invoice # keys appear twice in the tracker; the
  duplicate check must expect existing duplicates.
- File names: all 1,576 sandbox files fit `<Vendor> Inv. <no> <M-D-YYYY>
  <amount>` and all match a tracker File Name once `/` becomes `-`
  (7 rows, as in §2.3) and case is ignored (1 file). Credit memos are
  `$(n)`; 10 files end in `.PDF`; 6 are `.xlsx` expense reports (1280);
  17 names have non-ASCII characters; 6 have double spaces.
- Batch-file characters in real names: `&` in 53 file names and 14 vendor
  folders, `(` `)` in 158 and 11, `,` in 974; the folder names themselves
  contain `'`, `&`, `(` and `,`. No `%`, `^` or `!` today.
- **Paths are too long for a plain batch `move`.** In the sandbox 1,575 of
  1,576 files have a full path over 250 characters (longest 354). Live
  paths are about 68 shorter, so the longest would still be near 286.
  Design chosen (Decisions 5): one file that is a .bat launcher plus
  PowerShell, `\\?\` paths, robocopy as the fallback.
- Paid folders are not uniform: 1280 uses `Vendor\YYYY\MM`, the others
  `Vendor\YYYY\MM YYYY` (confirmed, Decisions 4); 46 files sit in
  `Vendor\MM YYYY` or `Vendor\YYYY` or directly under the vendor.
- In 1391, 21 vendor folders (43 files) sit inside the *ISR Recruitment
  Limited* vendor folder, in the sandbox and in the live folder. Arko: a
  mistake. Investigated November 13, 2026 (live: listing only): all 21
  were created together on October 22, 2026 at 14:38; every one of the 43
  files has a same-named, same-size file at the same place under the
  top-level vendor folder (sandbox copies are byte-identical); no file
  exists only in the nested folders; ISR's own `2026` folder holds 1 file
  and is not part of the mistake. Arko deletes them (Decisions 8).
- For 386 of 1,417 paid files the vendor in the file name differs from the
  vendor folder name, so the vendor folder directory (§12.1 #6) is needed,
  not a name match.
- Folder vs. Status in the sandbox agrees: Not Recorded holds Pending and
  Ready to Record, Awaiting holds Recorded. 109 tracker rows have no file
  in the sandbox (101 Recorded, 7 Pending, 1 Ready to Record).
- 44 file names appear more than once across the sandbox.
- §3.2 shows the GR Variance example as **($18.40)** but gives the number
  format `#,##0.00;(#,##0.00)`, which shows (18.40) with no dollar sign.
  The code stores -18.40, which that format shows as (18.40).
- §6.2 puts question/answer files, ledger and logs in `_agent`; the
  ledger is `_agent\ledger.jsonl`.

## Smoke tests

Both live in the sandbox at `1391 - Emovis US, Inc\Accounts
Payable\Automation\Smoke test\`.

- **Moves batch file: PASSED** (Arko double-clicked it in the sandbox,
  November 13, 2026: 4 MOVED, 2 SKIPPED, 0 failed, all six as expected).
  Six dummy files: names with `&` `%` `(` `'`
  `,` `^` `!` `€` `é`, targets up to 392 characters, one target that
  already exists and one source that is missing. Expected: 4 MOVED,
  2 SKIPPED. The same file passed twice in a temp folder when Claude ran
  it (second run changed nothing). Check with
  `python scripts/smoke_moves_bat.py --verify`.
- **Cowork runs the program: FAILED** (November 13, 2026). Cowork found
  the folder and read the script, but it cannot run commands on the
  laptop: it can only list, copy in and write back files, and run Python
  in its own cloud workspace, which does not have the AP folders. So the
  §6.1 run model (a Cowork scheduled task running the program against the
  synced folders) does not work as written. The same script run from a
  local Claude Code session passed (Python 3.15, both libraries, read a
  PDF, wrote the result file). Run model decided: Decisions 6.
