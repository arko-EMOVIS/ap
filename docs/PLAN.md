# AP: the plan

AP is a Windows app that works **beside** the AP tracker (`2026 Accounts Payable.xlsx`). The tracker stays the
record. Each weekday morning Arko downloads four SAP exports; a scheduled Claude run matches every open invoice to
its PR, PO and GR and reads the PDFs that matter. AP shows the result: what to change in the tracker, with the proof
beside it, then lets Arko update the cell in the open tracker with one click, or copy the value and enter it by hand.

It replaces the *AP Matching* workbook, not the tracker.

## 1. Who does what

| Part | Reads | Writes |
|---|---|---|
| Claude's daily run | tracker, exports, PDFs, `ap-marks.json`, `ap-lines.json` | `ap-results.json` (`AP Matching.xlsx` only when Arko asks for it) |
| The app | all of the above | `ap-marks.json`, `ap-history.json`, `ap-reminders.json`, `ap-lines.json`, `ap-activity.json`, `ap-progress.json`, `Exports/` in the data folder; its cache in `%LOCALAPPDATA%\AP` |
| Arko | the app | the tracker, by hand or one cell at a time with *Update Cell* |

- The data folder is `AP Matching Data`, inside the 1391 `Accounts Payable` folder. One writer per file.
- **Same rules in both.** The app runs the same matching engine as the daily run (`src/ap/engine`), fed with what
  Claude read on the PDFs. So Refresh can bring facts up to date in seconds.
- **Facts now, judgments from Claude.** Refresh shows new facts (a GR posted, a PO approved, a PR that became a PO, a
  Done mark checked). A *suggestion* is shown only if Claude's run offered it; ones only the rules found are held and
  counted (`run.held_suggestions`), and logged in `ap-history.json` so the two can be compared.
- With no `ap-results.json` yet, the app reads the hidden `_data` sheet and the marks of `AP Matching.xlsx`.
- The app never writes the tracker file or an export; *Update Cell* (section 3) enters one value in the workbook open in Excel. Copies are read, never the file Excel has open.

### Files in the data folder

- `ap-results.json`: `{version, run_at, state, suggestions, review}`. `state` is what `_data` holds today (refs,
  keywords, items and AWS splits read on PDFs, feedback, wrong keys, last rows); `suggestions` the keys Claude offered.
- `ap-marks.json`: `{version, marks: {key: Mark}}`. Written whole, to a temporary file, then swapped in.
- `ap-reminders.json` and `ap-lines.json`: `docs/REMINDERS.md`.
- `ap-activity.json`: what was done in AP, for History and Undo.
- `ap-progress.json`: when AP first saw each invoice, its PO and its GR, for Metrics.
- `ap-history.json`: `{version, days: [{day, open, by_stage, held}]}`, one entry a day.
- `ap-setup.json`: `model.Setup`: who owns which cloud account, closed projects. Real names and PO numbers live here,
  never in the code.

**Mark keys** (the same as the workbook's hidden column): `invoice|vendor id|field|value` with the value upper case,
no spaces, commas as slashes. Field is `PR/PO`, `GR`, `FILE`, `GRREQ` or
`DUP`.

## 2. The screens

`src/ap/model.py` is the contract: the page draws a `Snapshot`. The design Arko chose is in `docs/REDESIGN.md`. Order:
Today, Reminders, Shared Invoices, Purchase Orders, Record in SAP, Invoice Filing (with the File Issues tab), Metrics; History and Settings at the bottom.

1. **Today.** A list, the open change and its PDF. Old value, arrow, new value; *Update* (Ctrl+Enter) enters the new
   value in the open tracker and marks the change done; *Go to Cell* (Enter) copies it and never marks anything. Done and Dismiss stand far from them. Below: what SAP shows, and the PO. *Done Today* at the foot, with Undo. One that did
   not reach the tracker comes back under *Not in the Tracker Yet*. The same invoice twice is warned about at the top.
2. **Reminders.** `docs/REMINDERS.md`.
3. **File Issues** (a tab in Invoice Filing). PDFs in the wrong folder, missing, misnamed or unexplained. A wrong folder shows
   the current and the correct one, and both open with one click. *Move PDF* puts it in the folder the tracker says, and *Move N
   PDFs* does all the certain ones (`src/ap/moving.py`), with Undo. *Rename PDF* gives one
   misnamed PDF the tracker's File Name, old and new name shown first (`src/ap/renaming.py`), with Undo; never several at once.
4. **Shared Invoices.** One invoice is one table: each person with their lines, what was billed, the GR in SAP and the GR
   to post. A person's table can be copied.
5. **Purchase Orders.** What needs action first. One PO: what to do, one bar, its months (and how many more it
   covers, when it is billed monthly), and everything on it in order.
6. **Record in SAP.** What the tracker calls Ready to Record, by company, then with or without a PO. The PDF, and beside it a
   box to copy for each field, in SAP's order; then GST and QST with their GLs (CAD invoices of 1320), and what the PO has in SAP
   as GL and WBS or cost center, for a manual adjustment. The person types it in SAP and says *Recorded*; the invoice then
   needs its SAP number, then its date in the tracker, and leaves when the tracker has that date. What Today still wants
   changed, a double entry or a missing GL is said before the boxes. *Add Invoice* takes any open invoice, ready or not.
7. **Invoice Filing.** One box for recorded invoices (5500) and payments (1500; the person picks the company and the invoices each one paid). Paste the lines from SAP; AP stamps the ticked PDFs and moves them to their next folder. The person can pick
   the stamp's spot on page 1, and make it white; when AP finds no clear space it says so and asks for a spot. An
   invoice, PDF or vendor folder AP did not suggest can be selected by hand.
8. **Metrics.** One screen of charts: who follows the purchasing process, then the invoices and the vendors. A name opens
   that person's page. A number about a person counts only
   what is known.
9. **History.** Everything done in AP, with Undo.

There is no Invoices screen: the search in the title bar (Ctrl+F) opens any invoice, vendor, PO, PR or person; Ctrl+K lists
the commands. *Export to Excel* asks where, and replaces its own file only while nobody changed it.

**Words.** "Existing GR" and "GR to post", never "GR'd". Plain, short, no jargon a new AP person would not know.

## 3. Go to Cell and Update Cell

Find the row in the tracker **that is open in Excel** by invoice number and vendor ID, not by a remembered row number:
rows move when people sort. Match the value in the vendor column too; if it is not found exactly once, say so and
select nothing. Never save. If a filter hides
the row, clear that table's filter (Arko, December 25); its sorting and every other filter stay.

**Update Cell** (`src/ap/entering.py`, `src/ap/excel.py`) enters one value per click: PR/PO or GR on Today, Date Recorded in
Record in SAP, and both dates in Invoice Filing. It finds the row the same way, then:

- enters nothing if the tracker is closed, read-only or protected, Excel is busy, the row or column is hidden, the cell has a
  formula, it no longer holds what AP read, the row's amount or dates differ, or the tracker has the invoice twice; and says which. The value is already there: it only marks the change done.
- writes the old value in the history first, selects the cell, brings Excel to the front, checks both, pastes the value with Ctrl+V (or types it, when Excel could split it over two cells) as a
  person would (Excel's automation would empty Excel's Undo), reads the cell back, goes back to AP, and puts the old one back if Excel made
  something else of it. If Excel does not answer, it says that it is not confirmed.
- never saves. With AutoSave on, Excel does; without it, AP reminds the person.
- *Undo* or *Restore* in History puts back exactly what was there, unless the cell was changed since.

## 4. The build

1. The engine, the services, the page and the platform, in parallel on the contract.
2. Put together; checked against the daily run's own output on real files (outside git).
3. Independent review of the engine, the write paths and Go to Cell; then QA of every screen.
4. Arko uses it for real from December 28, 2026. The workbook is made only on request.

## 5. Later, not now

- A fill-in for Arko; several people at once.
- PDFs that follow the tracker by themselves, without a click (needs hard rule 1 changed; asked).

The first app (its own database, email intake, SAP entry, payments, reminders, stamping) was removed on December 22,
2026. Its last version is commit `aaba62b`; its documents are in git history only.
