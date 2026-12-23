# AP: the plan

AP is a Windows app that works **beside** the AP tracker (`2026 Accounts Payable.xlsx`). The tracker stays the
record. Each weekday morning Arko downloads four SAP exports; a scheduled Claude run matches every open invoice to
its PR, PO and GR and reads the PDFs that matter. AP shows the result: what to change in the tracker, with the proof
beside it, then lets Arko copy the value, jump to the cell and mark it done.

It replaces the *AP Matching* workbook, not the tracker.

## 1. Who does what

| Part | Reads | Writes |
|---|---|---|
| Claude's daily run | tracker, exports, PDFs, `ap-marks.json`, `ap-lines.json` | `ap-results.json` (and, for now, `AP Matching.xlsx`) |
| The app | all of the above | `ap-marks.json`, `ap-history.json`, `ap-reminders.json`, `ap-lines.json`, `ap-activity.json`, `ap-progress.json`, `Exports/` in the data folder; its cache in `%LOCALAPPDATA%\AP` |
| Arko | the app | the tracker, by hand |

- The data folder is `AP Matching Data`, inside the 1391 `Accounts Payable` folder. One writer per file.
- **Same rules in both.** The app runs the same matching engine as the daily run (`src/ap/engine`), fed with what
  Claude read on the PDFs. So Refresh can bring facts up to date in seconds.
- **Facts now, judgments from Claude.** Refresh shows new facts (a GR posted, a PO approved, a PR that became a PO, a
  Done mark checked). A *suggestion* is shown only if Claude's run offered it; ones only the rules found are held and
  counted (`run.held_suggestions`), and logged in `ap-history.json` so the two can be compared.
- With no `ap-results.json` yet, the app reads the hidden `_data` sheet and the marks of `AP Matching.xlsx`.
- The app never writes the tracker, an export or a PDF. Copies are read, never the file Excel has open.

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

`src/ap/model.py` is the contract: the page draws a `Snapshot`. Order: Today, Purchase Orders, Files, Shared Invoices,
Invoices, Metrics; Settings at the bottom. `docs/mockups/ap-helper/` shows the intent Arko liked. It is a starting
point, not a spec: improve on it.

1. **Today.** A queue: *Update the Tracker* (sure) and *Suggestions to Check*. Beside it the open item: now and new
   value, *Copy and Go to Cell*, Done, Wrong (with a note Claude reads); **the proof**: which PO, which GR document,
   its amount, who posted it; *Does It Match?* line by line; every GR on the PO and which invoice it counts for; the
   invoice and its PDF. Values people copy are copy boxes. Done items leave the queue with Undo; ones that did not
   reach the tracker come back under *Not in the Tracker Yet*. A person can work the queue from the keyboard.
   The same vendor and invoice number twice in the tracker is warned about at the top of the queue.
2. **Purchase Orders.** What needs action first: not enough, running low, in approval, PRs to convert, closed project.
   One PO: its facts, how much is left, its GRs, the invoices waiting on it.
3. **Files.** PDFs in the wrong folder, missing, misnamed or unexplained: what was found and the right name or folder
   to copy. The app never moves a file.
4. **Shared Invoices.** A searchable list that holds up with many. One invoice is one table: each person with their
   lines, what was billed, the GR in SAP and the GR to post. Tracking first; a person's table can still be copied.
5. **Invoices.** Everything open until it is paid, by stage; paid ones by search. A page for one invoice.
6. **Metrics.** Open by stage, days to record and to pay, aging, who invoices wait on, the trend. Made to be shared.

Search (Ctrl+K) finds an invoice, vendor, PO, PR or GR document anywhere. *Export to Excel* writes a new dated file.

**Words.** "Existing GR" and "GR to post", never "GR'd". Plain, short, no jargon a new AP person would not know.

## 3. Go to Cell

Find the row in the tracker **that is open in Excel** by invoice number and vendor ID, not by a remembered row number:
rows move when people sort. Match the value in the vendor column too; if it is not found exactly once, say so and
select nothing. Never write a cell, never save, never change a filter; if a filter hides the row, say so.

## 4. The build

1. The engine, the services, the page and the platform, in parallel on the contract.
2. Put together; checked against the daily run's own output on real files (outside git).
3. Independent review of the engine, the write paths and Go to Cell; then QA of every screen.
4. Arko tries it beside the daily run for two weeks. Then the workbook can retire.

## 5. Later, not now

- PDF stamping and filing (the SAP number skill does it today).
- Reminder emails: being designed now, for all pending invoices (`docs/STATUS.md`, 63).
- A fill-in for Arko; several people at once.
- Claude writing only the data file, and the workbook retiring.

The first app (its own database, email intake, SAP entry, payments, reminders, stamping) was removed on December 22,
2026. Its last version is commit `aaba62b`; its documents are in `docs/archive/app_v1/`.
