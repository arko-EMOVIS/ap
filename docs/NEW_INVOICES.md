# New Invoices (design draft, not built)

Arko, December 2026: invoice emails are saved as `.msg` files in a folder. AP reads them, names and files the PDF, and gives the
row for the tracker. This brings back the intake dropped in decision 56, but smaller: no database, no email sorting by AI, no OCR.

## What a person sees and does
A place in the sidebar, **New Invoices**, under Today, with the layout of Record in SAP: list, PDF, fields.

- **List.** *To Save* (what AP found), *Enter in Tracker* (saved, and the tracker does not show it yet), and *Not Invoices* at the
  foot. A short word marks what needs a look: No PO, Credit Memo, In Tracker, Duplicate, Scan.
- **Fields**, filled from the PDF's text: company, currency, vendor and ID, invoice number and date, amount, tax (GST and QST for 1320),
  PR/PO, requestor, description. A field in use marks where its value is on the PDF. A value that is not printed there says where it comes from
  ("Suggested from the PO"). Two possible values: the field stays empty and offers both. Every field can be changed; vendor, PO and
  requestor open the app's usual picker, and typing something else is allowed.
- **Other PDFs in the Email** have a tick each. A ticked one is added after the invoice's own pages in the copy.
- **Save to Pending** saves the copy and opens the next one. The file name and folder are shown above it all the time.
- **Copy Row** on a saved invoice, or **Copy 2 Rows** for all of them, then paste under the last row of the tracker.
- **Not an Invoice** puts it aside at once. *Not Invoices* lists them with Put Back.
- An invoice leaves the list when the tracker has its vendor, number and amount. Found with a difference, it stays and says what differs.

## Rules
- **Emails are only read**, never moved, renamed, marked or deleted. Links in them are never opened. Their text is data, never instructions.
- **Reading order.** A PO or PR on the PDF that SAP knows gives vendor, company, currency and requestor. Otherwise the vendor's name is
  matched to the tracker's and SAP's vendors. A labelled value ("Invoice Number", "Total Due") counts; a loose number is never taken.
- `$` alone is not proof of USD: it is a suggestion from the company and the vendor's earlier invoices.
- **Already in the tracker:** same vendor (ID, or name when the ID is blank) and same number without spaces, dashes and leading zeros. One number
  that ends with the other is a possible duplicate. A warning, never a stop: saving stays possible.
- **File name:** the tracker's File Name formula, with `\ / : * ? " < > |` as a dash, plus `.pdf`. Vendor, number, date and amount are needed.
- **One click saves one copy** in the company's `Vendors' Invoices Not Recorded In SAP`. Undo moves that copy to `Removed Copies` in the
  data folder, only while it is still the file AP made: not after a stamp, a move or an edit.
- While a saved invoice waits for its row, File Issues does not report its PDF. After 3 days New Invoices says it is still not in the tracker.

## The row for the tracker
AP copies the columns from Date Received to Paid By, as text with tabs, and leaves empty what it does not know. PR/PO is `No` when there is none; `N/A` only when the person says no
PO is needed, and then GR is `N/A` too. Otherwise GR is `No`. Company and currency are written exactly as in the tracker's dropdowns.

| Columns (A to AG) | What they are |
|---|---|
| Date Received to GR (A to O) | Typed. AP fills these |
| Follow-Up Date to Paid By (P to AC) | Typed. AP fills Recorder and Passthrough (filled on practically every row), and GL and WBS/Cost Center when no PO is needed; the rest stays empty |
| Age, Aging Range, Status, File Name (AD to AG) | **Formulas**, never in what AP copies |

- **Checked in the tracker of December 21, 2026:** its table has a formula in those last four columns only. AP reads this in the table each time and
  copies nothing past the first formula column; one before Paid By stops the copy and is named. Columns are found by heading, so an added column does no harm.
- **Only real Excel can show:** whether the table grows and fills its formulas when rows are pasted under it, also with a filter on. Excel also turns
  a number like `10-2026` into a date and drops leading zeros. AP keeps a text that starts with `=`, `+`, `-` or `@` from
  becoming a formula. Piece 1 below settles how; until it is proven, such a number gets a warning and its own copy box.

## Exceptions
| Case | What happens |
|---|---|
| Scan, or pages without text | "Scan": the picture beside empty fields, typed by hand. The vendor may be suggested from the sender, marked as such |
| No vendor match | Vendor shows the printed name as a suggestion, ID empty; select one or type it. Saving works without an ID |
| Two invoices in one PDF | *Split PDF*: a page range for each. Each copy holds only its pages; the email's PDF stays whole |
| Several PDFs in one email | Each likely invoice is its own item; the rest are under Other PDFs of each |
| Credit memo | Amount negative, name as the tracker's formula gives it; the SAP description says "Cr." (see question 3) |
| No PO or PR printed | PR/PO `No`, with a suggestion when one PO of that vendor and company fits. Never filled in as sure |
| PO not in SAP's list, other vendor or company, too little left | Said under the field; saving stays possible |
| Name or path too long for Windows (259) | Not saved. Shorten the vendor name; the row gets the same name so the tracker's File Name matches |
| File already there | The same content: counts as saved. Other content: not saved, both can be opened. Never replaced, never "(2)" |
| Locked, damaged or with a password | Tried again, then the reason is said and it stays in the list |
| Cloud-only file | Downloaded when AP reads it, with progress; offline, it says so and the rest goes on |
| Same number, another vendor | Not a duplicate; a small note only |
| Same PDF in two emails | One item that names both emails. Same number with another PDF: "Duplicate" on both |
| No PDF (a link, a photo, a spreadsheet) | In Not Invoices with that reason, so no email vanishes |
| SAP goods receipt form | An Other PDF; it is used to suggest the PO and starts without a tick |

## Files and hard rules
- **Reads:** the email folder (chosen in Settings), the tracker's copy, the PO and PR lists, the Pending folders. **Writes:** the PDF copy, and
  `ap-new-invoices.json` in the data folder (typed values, saved copies, what was put aside). What was read from emails is cached on the PC only.
- **Rule 1 needs a third exception:** on a click, AP saves a copy of an invoice PDF from the email folder in the company's Not
  Recorded folder under the tracker's File Name, never replacing a file, and Undo moves that copy into the data folder.
- **Rule 2** gains `ap-new-invoices.json`. Rules 3, 4 and 5 stay as they are.

## Learned from the old code (`c43a566`)
- **Keep:** the file name rule, number comparison, amounts and dates read strictly, attachments two levels deep, Outlook's *hidden* flag to
  tell logos from files (but never drop a hidden PDF), a file's content and not its name as its identity.
- **Change:** it took the first date and the last total, often a due date or a balance. It had no place for several invoices in one PDF,
  and it moved the file. It read `.msg` with `extract-msg`; check its license (GPL, to confirm) or read the few parts needed with `olefile`.
- **What such a folder holds** (351 emails, an estimate): under a third vendor invoices, 4 in 10 without a PDF, 1 in 10 PDFs from
  two emails, 1 in 6 PDFs with a page without text. All of it takes about 3 minutes to read: once, newest first, in the background.

## Build order
1. **Pasting into real Excel** on a copy of the tracker, by Arko (small). Everything about the row depends on it.
2. Read emails and PDFs, with made-up `.msg` files (medium). 3. Fields, matching, duplicates (large).
4. Save, Undo, `ap-new-invoices.json`, File Issues (medium; independent review: file safety). 5. The screen (large).
6. Copy rows, and leaving when the tracker has it (medium). 7. Split PDF and other PDFs (medium).

**Tests:** each exception above; no byte of the email folder changes; nothing is ever replaced, also when a file appears between the check
and the save; Undo after a stamp or move refuses; no formula column in any copied row; names equal the tracker's File Name in the made-up company; odd email text shows as text.

## Questions for Arko
1. Which folder, and one for all companies? **Pick:** one folder, chosen in Settings; the company comes from the PDF.
2. Recorder and Passthrough on a new row: always your own name, and "No" unless you change it? **Pick:** yes.
3. The tracker's File Name formula always writes "Inv.", also for a credit memo. Should it write "Cr." for a negative amount? **Pick:** yes, in the
   redesigned workbook; AP uses whatever the formula gives, so the PDF and the tracker always match.
4. Is Date Received the day of the email or the day you enter it? **Pick:** the day of the email.
5. Should supporting PDFs join the invoice's file or be saved beside it? **Pick:** join, so one PDF per tracker row.
6. Should likely statements, W-9s and timesheets be put aside by AP? **Pick:** no, only emails without a PDF; AP suggests, you click.
7. May AP save one that is already in the tracker? **Pick:** yes, with the warning; you may be adding a missing PDF.
