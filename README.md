# AP

AP is a Windows app for accounts payable at Emovis NA (company codes 1279, 1280, 1320, 1391). It
works beside the AP tracker, the Excel workbook that stays the record. Each morning it shows what to
change in the tracker, with the proof from SAP beside it, so you can copy the value, jump to the
cell and mark it done. It also shows purchase orders, misplaced PDFs, shared invoices, all open
invoices and a few charts.

AP never changes the tracker, a PDF or an SAP export, and it never sends an email.

## Install

Two ways, both for one person with no administrator rights:

- **Try it without installing:** download
  [AP-Beta.exe](https://github.com/arko-EMOVIS/ap/releases/download/beta/AP-Beta.exe) and
  double-click it. It takes a few seconds longer to open than the installed app.
- **Install it:** run `AP-Setup-<version>.exe` from the latest build. AP appears in the Start menu.

The app is not signed, so Windows may say it "protected your PC": choose *More info*, then
*Run anyway*. It draws its window with Microsoft Edge WebView2, which Windows 11 already has.

## First start

1. Make sure OneDrive has the *Finance NA - General* folders synced to this computer.
2. Open AP. It looks for the 1391 *Accounts Payable* folder (the one with the tracker). If it does
   not find it, choose it yourself; AP remembers it.
3. Download the four SAP exports into `SAP Exports\<month day year>` as usual, and press Refresh.

To look around with made-up data first, open *AP (Demo, Made-Up Data)* from the Start menu, or run
the exe with `--demo`.

AP keeps its own notes (what you marked done or wrong) in the *AP Matching Data* folder. Settings,
cache and logs are in `%LOCALAPPDATA%\AP`; if something goes wrong, send the files in its `logs`
folder.

## For whoever works on the code

Python 3.12 or later:

```
py -m venv .venv
.venv\Scripts\python -m pip install -e ".[dev,e2e]"
.venv\Scripts\python -m ruff check .
.venv\Scripts\python -m pytest -q -n auto
.venv\Scripts\python -m ap --demo
```

Read `CLAUDE.md` (the rules), `docs/STATUS.md` (where things stand) and `docs/PLAN.md` (what it
does). The made-up world used by `--demo` and the tests is described in `src/ap/demo/CASES.md`.
No real invoices, exports, tracker data, names or numbers belong in this repository.
