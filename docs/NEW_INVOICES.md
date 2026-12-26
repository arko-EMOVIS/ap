# New Invoices (being built)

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
- **File name:** the tracker's File Name formula, with `\ / : * ? " < > |` as a dash, plus `.pdf`. Vendor, number, date, currency and amount are needed.
- **One click saves one copy** in the company's `Vendors' Invoices Not Recorded In SAP`. Undo moves that copy to `Removed Copies` in the
  data folder, only while it is still the file AP made: not after a stamp, a move or an edit.
- While a saved invoice waits for its row, File Issues does not report its PDF. After 3 days both say it is still not in the tracker.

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
- **Rule 1 has a third exception** (Arko approved it on December 25, 2026): on a click, AP saves a copy of an invoice PDF from the email folder in the company's Not
  Recorded folder under the tracker's File Name, never replacing a file, and Undo moves that copy into the data folder
  (`Removed Copies`) instead of deleting it. The email stays as it is.
- **Rule 2** gains `ap-new-invoices.json`, written by the app only (approved the same day). Rules 3, 4 and 5 stay as they are.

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

**State (December 25, 2026):** pieces 2 to 6 are built and tested with made-up emails and PDFs only, never on real ones. Pasting into real Excel (piece 1) is not tried yet; piece 7 is not built.
`src/ap/msg.py` reads an email (with `olefile`, BSD license), `src/ap/invoice_text.py` what a PDF prints, `src/ap/new_invoices.py` makes the
fields, marks and file name, and `src/ap/inbox.py` reads the folder in the background and keeps what it read on the PC. `src/ap/saving.py` holds Save, Undo, what was typed
or put aside, and `ap-new-invoices.json`. Piece 4 had two file-safety reviews; Save and Undo were
then made simpler and reviewed again: no file lost, replaced or wrongly moved.
The screen is `ui/app/new.js` with `src/ap/app/bridge_new_invoices.py`; `src/ap/tracker_row.py` makes the row for the tracker. The email folder is chosen
on the screen or in Settings, Folder, and kept in the app's own settings on this computer. The made-up company has such a folder (`ap.demo.emails`).

**Confirmed by Arko (December 25, 2026):** the look of the screen; Passthrough is left empty, with a note, when an earlier 1391 invoice of the vendor
was one; a number Excel would change (like 10-2026, which is rare) is left out of the row and has its own copy box.

**The screen, Claude's reading, not confirmed by Arko:**
- An invoice that the tracker has with the same amount is under Already in Tracker, folded at the foot, and not in the count. With another amount it stays in To Save.
- The row holds the values as they were when the PDF was saved. To change one, Undo Save comes first.
- Recorder is the name that is most frequent in the tracker's newest 30 rows.
- With PR/PO `N/A`, GL and WBS/Cost Center come from the vendor's last invoices without a PO in that company, only when those all agree.
- A number Excel would change is left out of the row. Its copy box holds an apostrophe before the number, to paste inside the cell.
- GST and QST show for 1320 and Tax for the other companies, unless AP found a value.

**How it reads, not confirmed by Arko:**
- `12/1/2026` can be December 1 or January 12. Unless another date on the PDF shows the order, both are offered. With dots the day comes first.
- "Balance Due" alone is offered, never filled in. With a previous balance or a payment on the PDF, "Amount Due" is only offered too.
- Two totals that differ by the printed taxes: the larger one is the invoice's. A document with both headings, Invoice and Credit Memo, offers both signs.
- GST and QST are filled in for 1320 only; on another company's invoice they are offered. Sales tax is filled in when net plus tax gives the total.
- The company comes from the PO, or from the vendor's earlier invoices when they are all of one company. The printed "Bill To" name counts only once
  the setup file has our companies' names.
- A vendor whose name is not printed but whose email address or sender name fits a known vendor is suggested from the sender, not only on a scan.
- A statement, quote, packing slip or the like is an item only when the email has no better PDF. A scan beside an invoice is an Other PDF, unless its
  file name says invoice.
- "Similar number" means that the shorter one has 4 characters or more. A credit memo and its invoice with one number are no duplicate.
- One saved copy per PDF: with another name or company after the save, Undo comes first. A copy found already there has no Undo: AP did not make it.
- An identical PDF that someone puts by hand where AP's copy was is taken for AP's copy, also by Undo.
- AP writes a save down only once its file is there. If AP is closed in between, the PDF stays without an Undo, and the next Save finds it.
- In `Removed Copies` a PDF's name ends with a code, by which AP knows a copy it moved.
- File Issues stays quiet about a saved PDF for 3 days at most, and only while it is as AP saved it, its email is in the folder, and the tracker
  has no invoice of that vendor with its number.
- An invoice typed or put aside is known by the content of its PDF, so the same PDF in a later email stays put aside.
- "Inv." or "Cr." in the file name follows the newest credit memo in the tracker.

## Answers (Arko, December 25, 2026)
One email folder for all companies. Supporting PDFs that are ticked join the invoice's PDF. The redesigned workbook writes "Cr." for a negative amount; AP uses
what the formula gives. Recorder is Arko, Passthrough is "No" unless it is a passthrough invoice of 1391 (`docs/PASSTHROUGH.md`).

Claude's reading, not confirmed: Date Received is the day of the email; AP puts aside by itself only emails without a PDF; an invoice already in the tracker can
be saved, with a warning.
