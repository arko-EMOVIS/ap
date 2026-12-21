# Build status

Living file. Claude updates it at the end of every session; keep it short
and current. What the real files look like is in `DATA_PROFILE.md`. The
agent-era status (milestones M1 to M6, Decisions 1 to 36, the scorecard
questions) is in `archive/STATUS_agent_era.md`.

## Now

- **December 21, 2026: the pivot** (Decisions 55). AP becomes a helper that
  works beside the AP spreadsheet; it no longer replaces it. Only mockups
  exist (`docs/mockups/ap-helper/`, made-up data, Orion 2.2.1). **Do not
  build until Arko has approved the screens.** `CLAUDE.md`, `AP_Plan.md`,
  `AP_Design.md` and `HANDOFF.md` still describe the earlier app; rewriting
  them is the first step after approval, then the build goes to subagents.
  Everything below this entry is from before the pivot.

- **December 1, 2026: UX review and the Invoices list drafts** (Decisions
  54).
  - **Merged:** PR 99, `docs/UX_REVIEW.md` (every page at 1080p/1440p,
    light and dark, 18 fixes ranked) and Decisions 54.
  - **In PR 100:** three drafts of the Invoices list behind View → Show
    Invoice List Drafts (A: Details Beside, B: PDF Beside, C: Three Panes),
    each with copy boxes; click selects, Enter or double-click opens.
    Claude's pick: **A** (the table keeps its columns; PDF one click away;
    works on a small window), with B's summary-over-PDF as its PDF tab.
  - **Asked Arko (Dec 1):** which draft; which review fixes first (Claude:
    1–6 and 13 in one round); copy boxes on the invoice page too; the
    sidebar's Inbox Files only on the Inbox; whether the email view works
    on the new beta.
  - **Found in the walkthrough (later, low priority):** after Record and
    Pay, `AP App/_agent/stamp_tmp/*.work.pdf` is left behind, one per
    stamp. Proposed: once the stamp is checked after and the stamped file
    is in place, the stamp step removes its own work file (only a file it
    made in `stamp_tmp`; kept if the check fails, so recovery still
    works). That is a delete under hard rule 2, so **ask Arko first**; if
    yes: tests first (a stop at each point), an Opus review, its own PR.
  - **CI:** the Windows job's limit went from 30 to 45 minutes (PR 100):
    tests ~16 min and e2e ~11 min left no room for the builds.
  - **Next session:** build the picked draft into the real Invoices screen
    (replacing the row-click), remove the other drafts, then the review
    fixes Arko agrees, one PR each. Notes for the builder: the copy icon
    draws as a solid square (Record in SAP too; check the icon name);
    the status bar's position and the Invoice menu's Copy commands follow
    only the real Invoices screen; `tests/test_reminder_book.py` and
    `tests/test_stamp_review.py` fail on Linux only (Windows paths), also
    on main.

- **November 30 to December 1, 2026: make the demo run perfectly**
  (Arko: no view of the `.msg` email contents, "very glitchy", PDF viewer
  laggy; and "show me screenshot by screenshot one invoice").
  - **Merged:** PR 92 e2e harness (`tests/e2e/`, dev only: the page in
    Chromium/Edge on the **real** `Api` over 127.0.0.1, answered as
    pywebview 6 does; CI runs it in Edge) and two real fixes it found:
    pywebview's local server queued only 5 connections, so on Windows the
    page could start without some scripts (now 128,
    `window.widen_server_queue`), and the page no longer waits for ever if
    `pywebviewready` is missed. PR 93 Fill With Sample Data (5 made-up
    emails and today's made-up SAP exports, loaded into a fresh demo
    folder; on by default). PR 94 viewer (pages drawn near the screen
    only; zoom about 0.3 s instead of about 14 s on 20 pages; 2 canvases at
    load instead of 20). PR 95 flow tests of every demo step with the
    glitch list (strict xfail "GLITCH-n"), the 8-step walkthrough
    (`AP_WALKTHROUGH_DIR`), and a viewer fix ("Transport destroyed").
  - **In PRs, in this order:** 96 `fix-screens` (lists follow the record,
    `AP.fresh`/`AP.setRows`, plain words), then `fix-match` (blank vendor
    ID: Use This Vendor, a person's accept; Match on the page stack; the
    invoice page's GR-field and line edits take Ready back), then
    `fix-inbox` (Vendor ID field, company in a demo folder, drop or Add
    Files → `inbox_import`, company picker in real mode, `docs/DEMO.md`,
    this STATUS). Each branch holds the one before it.
  - **Reviews:** sample data (no must-fix; six should-fix done); Match +
    screens (3 must-fix: Undo of Use This Vendor could leave Ready, worked
    on closed invoices, stale invoice page) fixed; second pass found the
    invoice page's vendor edit kept Ready and the Undo compared status
    only: fixed (6cb02c6); a third check found PR/PO and Edit Lines kept
    Ready too (older gaps): fixed (6414f62). Inbox: no file-safety fault;
    real-mode imports took the open file's company: fixed (a picker).
  - **Arko's email view:** never reproduced; the email renders on the real
    Python in Chromium and Edge. Leading causes: a `.msg` dropped on the
    window only opened PDFs (now the Inbox takes it), or the page started
    half loaded (the server queue, fixed in PR 92). Asked Arko how he put
    the files in.
  - **Next:** merge 96, fix-match, fix-inbox (Windows check green each);
    Arko tries the beta with `docs/DEMO.md`; a UI pass at 1080p/1440p,
    light and dark, with Orion's checker; the status bar's "Not Imported /
    Editing: Not Set Up / No Checkpoint Yet" means nothing in a demo folder
    (to plainer words).
  - **Orion bug for s4-orion (needs Arko's OK):** `S4.table.setRows` with
    fewer rows after a row was current throws in `draw()` (`keep =
    keyOf(items[current])` reads the new rows at the old index; same in
    `redraw()`); and a `popstate` that lands just after `S4.app.go` can
    show the old view beside the new one.
  - **Questions to Arko (November 30):** how the `.msg` files were put in;
    sample data on by default (built so); a made-up `.msg` from his
    Outlook; other glitches he remembers.
- **November 24, 2026: demo first** (Decisions 48). The next build is a
  bare-minimum end-to-end demo, in four pieces (`HANDOFF.md`, D1 to D4):
  1. **D1:** the demo folder area and the email Inbox (reads Outlook
     `.msg` emails and their attachments, flags each attachment as invoice
     or statement, the intake form).
  2. **D2:** Match in the Inbox (picking a GR that covers the invoice marks
     it Ready to Record), and statuses set by hand with History.
  3. **D3:** Record in SAP with copy boxes, and Payments (a placeholder
     plus Mark Paid by hand), a PDF moving through the demo folders.
  4. **D4:** Reminders, a rough draft.
  - The P-milestones after the demo (SAP data and flags, recording,
    payments, reminders, metrics, updates, going live) stay in
    `HANDOFF.md`.
  - Repo cleanup (this date): agent-era plans, handoffs and status moved to
    `docs/archive/`; `CLAUDE.md`, `README.md` and `HANDOFF.md` rewritten for
    the app. Ready to Record changed (Decisions 48, replaces old hard rule 4).

## Built so far (before the demo plan)

- **November 22, 2026: the product is AP, a Windows app** (Decisions 37).
  - It is drawn in S4 Orion and is the one record of every incoming
    invoice: intake folder and PDF viewer, flags from the daily SAP exports,
    reminders, the SAP entry helper, stamping and filing on record and pay,
    metrics, and the AP spreadsheet exported as checkpoints.
  - Spec: `docs/AP_Plan.md`. Build order: `docs/HANDOFF.md` (P0 to P10).
  - The repo has been realigned (P0) and renamed on GitHub to `arko-EMOVIS/ap`.
  - The AP Agent work (M1 to M6) is the engine the app runs on. Its
    agent-only parts (AP Review workbook, Moves.bat, question-file runs) are
    no longer the plan; they are in `docs/archive/`.

- **P1 built (November 22, PRs 64 to 67).** Not done until Arko has
  installed it and it feels like the Windows app he wants (`HANDOFF.md`).
  - PR 64: the package is `ap` (CLI `ap`, `python -m ap`).
  - PR 65: Arko's answers on a static rough draft (Decisions 40: names,
    editing in Record in SAP, PO lines, 1080p and 1440p).
  - PR 66: the shell in `ui/` (Orion 1.1.0 at `3de4c64` via
    `scripts/update_orion.py`, brand #ce0057 fidelity; PDF.js 5.7.284 via
    `scripts/update_pdfjs.py`), every destination as an empty view,
    Settings → Appearance and About, the status bar, the PDF viewer on a
    made-up PDF (Help → Show Sample PDF), and `src/ap/app/` (pywebview
    window, bridge `app_info` / `window_action` / `pdf` / `open_external`,
    events, `ui_root()`). `ap app` opens it; `ap app --framed` is the
    fallback with Windows' title bar. In a browser, `ui/index.html` runs on
    the mock (`ui/app/mock/`). Orion's page checker: 0 errors on every view.
  - PR 67: `.github/workflows/windows-installer.yml` runs ruff and pytest
    on Windows, builds `AP.exe` with PyInstaller (`packaging/ap.spec`) and a
    per-user Inno Setup installer (`packaging/ap.iss`, WebView2 check), and
    uploads `AP-Setup-<version>` as the run's artifact (30 days). It runs on
    every PR and push to `main`. It also found a wrong test fixture (the
    "all-dark" stamp page left a white band at the top); fixed, stamp code
    unchanged.
  - The page keeps its own settings (theme, pane widths) in
    `%LOCALAPPDATA%\AP\webview`, per user, outside the repo and the data
    folders.

  **Arko to try** (install `AP-Setup-0.0.1.exe` from the Actions run
  artifact of `main`):
  1. dragging by the empty title bar, and menus opening without moving the
     window;
  2. snapping (drag to an edge, Win+arrows), double-click to maximize;
  3. resizing from the edges (pywebview's frameless window may have no
     resize border; if so, the fallback is `--framed`, made the default
     with one small change);
  4. minimize, maximize, close; theme kept after a restart;
  5. selecting text in the sample PDF; Ctrl+= / Ctrl+− zoom;
  6. any white flash on start in dark mode.

  P1 feedback is fixed (PRs 74, 76; Decisions 42). P2 was built
  meanwhile (below).

- **Skeleton plan (Arko, November 23, 2026; now followed by the demo-first plan above): build the skeleton of P3 onwards.**
  - A new orchestrator session builds as much of P3 to P10 as it can
    without his input:
    - every screen and its Python side, on made-up data;
    - the engine wiring the M1 to M6 modules already provide.
  - It **holds off on major decisions** and on what needs Arko or live
    systems:
    - mapping SAP's entry screens (P5);
    - the batch payment file layout (P6);
    - sending real email (P7);
    - updates against real releases (P9);
    - anything live (P10).
  - It builds the cautious reading, lists it under Decisions as "Claude's
    reading, not confirmed", and asks Arko numbered questions together.
  - Arko tells it changes as he tries the portable beta.
  - **Portable beta:** every push to `main` replaces the rolling
    pre-release "AP Beta" (tag `beta`), downloaded from
    `https://github.com/arko-EMOVIS/ap/releases/download/beta/AP-Beta.exe`.
    Help → Show Demo Data shows the made-up invoices.

- **Skeleton session (November 23).**
  - PR 78: Orion at `77d3c86` (Arko's sidebar wrapping and title bar
    fixes). `update_orion.py` finds `brand.mjs` under `skill/orion`; the
    viewer's page boxes use `data-pdf-page`; no "All Invoices" chip pressed
    at rest (Orion 0070). Checker 0 errors, 0 warnings on every view.
  - Foundation PR (Decisions 43):
    - **Demo mode runs the real Python** on a made-up world
      (`ap.app.demo`): a new folder `%LOCALAPPDATA%\AP\Demo\Demo <date>
      <time>` each time, with its own sandbox (`AP Folders`), PDFs and
      database beside it. The real config and database are never read
      in demo.
    - **One file set per screen:** `src/ap/app/api_<area>.py` (a mixin of
      `Api`), `seed_<NN>_<area>.py`, `ui/app/views/<area>.js`,
      `ui/app/css/<area>.css`, `ui/app/mock/recorded/<area>.js` (made by
      `scripts/make_mock_data.py` from each module's `RECORD`), and
      `tests/test_app_<area>.py`. Shared files are not edited by screen
      builders (`ui/README.md`, "Adding a screen").
  - **P3 editing** (PR 81, Decisions 45): every spreadsheet field
    editable on the invoice page with history and Undo (status, SAP
    numbers, recorder, payment fields and GR stay read-only); lines edited
    as a set, split only when the amounts add up exactly; Void with a
    reason (Recorded/Paid need a confirming tick), Undo Void; Settings →
    Folders (Present/Missing, Show in Explorer, Create Missing Folders,
    never through a link) and Settings → People (the Directory).
    Independent review: 1 must-fix (folders through a link), fixed;
    second pass clean.
  - **P3 Inbox** (PR 86, Decisions 49): each company's `AP Inbox` PDFs
    beside the intake form; suggestions from the PDF text; checks; Add
    Invoice names and moves the PDF to `1 To Record` with Undo; Not an
    Invoice with Undo; "Needs a Look" for a file moved without its
    invoice. Independent review: 2 must-fix (an orphaned PDF while the
    screen said nothing moved; a silent failed roll-back), fixed; second
    pass clean.
  - **P7 Reminders and P8 Metrics** (PR 82, Decisions 46): the chase list
    by person from the database (each person only their lines; GR to the
    PO's receptor), spam guard, manager copy, Test / Draft modes writing
    `.eml` drafts into `AP App/Reminder Drafts/<date>/`; **nothing is
    sent, Outlook is not touched**; the email wording is a marked
    placeholder. Metrics tables with a dated Excel export. Independent
    review: 1 must-fix (the spam guard ignored drafts), fixed.
  - **P4 SAP Data, flags, Match, Overview** (PR 83, Decisions 47):
    `ap.flags` works out the §5 flags per PO/PR and Ready to Record from
    the M2 GR calculation; *Load Today's Exports* recomputes Pending and
    Ready invoices only; the Match page; Overview. Independent review: 3
    must-fix (ways to a wrong Ready), fixed; second pass clean.

- **P2 built (November 22, PRs 69 to 72), on made-up data only.** The
  cloud container has no sandbox; the run on the real Beta tracker is
  Arko's (below). Not done until the counts are equal on his laptop.
  - PR 69, **the store:**
    - `ap.record` holds the shared models (invoice, lines, flags,
      documents, history, imports; Status Pending, Ready to Record,
      Recorded, Paid, Void);
    - `ap.io.store` is the interface; `ap.io.store_sqlite` the SQLite
      store;
    - money is stored as exact text, dates as ISO dates;
    - one history entry per changed field, in the same transaction;
    - triggers refuse every DELETE and any change to the history;
    - numbered migrations, with a backup before migrating a database
      that holds data;
    - daily backup `AP Backup YYYY-MM-DD.sqlite`, checked, renamed into
      place, never overwritten;
    - the database is `%LOCALAPPDATA%\AP\AP.sqlite` (refused inside
      OneDrive, SharePoint, the sandbox or the profile outside
      AppData\Local); backups go to `Automation\AP App\Backups`;
    - `ap db status`, `ap db backup`.
    - Independent review: 3 must-fix problems (a failed save looking
      saved, a half-written backup counting as today's, nested changes),
      fixed; second pass clean.
  - PR 70, **Make AP Spreadsheet** (`ap make-spreadsheet`): a new dated
    workbook in `Automation\AP App\Checkpoints`, in the tracker's
    layout:
    - `APInvoices`, A to AK, dropdown lists, formats;
    - the Status and File Name formulas;
    - Age and Aging Range as Claude's reading (Decisions 41);
    - checked in LibreOffice, not yet in Excel.
  - PR 71, **the tracker import** (`ap import-tracker`): read-only, one
    invoice per row.
    - Status comes from the tracker, checked against its own formula.
    - PDFs are linked by File Name.
    - Whatever cannot be read is flagged, never guessed.
    - A round-trip test (made-up tracker → import → spreadsheet) gives
      back every input column.
    - Independent review: 4 must-fix problems (one PDF on two invoices,
      MISSING INFORMATION matched as a file, Excel dates in ID cells,
      unknown columns dropped), fixed; second pass clean.
  - PR 72, **the Invoices screen and the invoice page** (AP_Design
    §5.3, §5.4):
    - **the register:** views, search, filters, and the table with
      status words and flags; money as the tracker shows it (`$`,
      `CAD$`, `€`, credits in brackets);
    - **the inspector, and the invoice page:** the PDF beside Details
      and History; Notes is the only field that can be changed (Decisions
      41);
    - **the bridge:**
      - one lock, because pywebview calls from several threads;
      - PDFs opened only if they are a regular `.pdf` inside the sandbox
        once links are followed;
      - plain sentences on errors;
    - **packaging:** `rules/` is shipped in the installer
      (`rules_root()`);
    - **the browser mock:** 59 made-up invoices.
    - Orion's checker: 0 errors on every view. A UI consistency check
      against P1 was made and its fixes applied.
    - Independent review of the Python side: 3 must-fix problems
      (concurrent calls, opening non-PDFs or links out of the sandbox,
      errors reaching the page), fixed; second pass clean.
    - **Not yet:** Match, Reminders, Mark Paid, Void, Show in Folder, bulk
      actions, the PDF thumbnail.
    - **To explore with Arko** after he uses it: document tabs or a
      Compare page (Decisions 39).

  **Arko runs on his laptop** (PowerShell in the repo, after `git pull`
  and `.venv\Scripts\python -m pip install -e ".[dev]"`):
  1. `.venv\Scripts\python -m ap import-tracker` (a trial run, writes
     nothing). It reads the Beta copy named in `config\local.toml`
     and the PDFs in the sandbox folders and prints the report.
  2. If the report lists no unknown columns:
     `.venv\Scripts\python -m ap import-tracker --write`. It fills
     `%LOCALAPPDATA%\AP\AP.sqlite` in one step, then prints COUNTS EQUAL
     or COUNTS DIFFER.
  3. `.venv\Scripts\python -m ap db backup`, then
     `.venv\Scripts\python -m ap make-spreadsheet`. Open the new
     workbook in `Automation\AP App\Checkpoints` in Excel.
  4. `.venv\Scripts\python -m ap app`: the Invoices screen shows the
     1,643 invoices; open a few, check the PDF and the History tab.

  **What "counts equal" means:**
  - **Rows:** 1,643 rows read and 1,643 invoices added (nothing
    skipped).
  - **Statuses:** the database's counts equal the tracker's own Status
    column: Paid 1,470, Pending 105, Recorded 38, Ready to Record 30
    (the tracker's "Ready"), Void 0.
  - **PDFs:** about 1,534 linked. The sandbox copy has 1,576 files and
    109 rows had no file when it was made (DATA_PROFILE), so roughly
    109 *PDF Not Found* flags are expected. *Several PDFs Match* and
    *Could Not Read* should be few; each is a row to look at.
  - **The exported spreadsheet:** matches the Beta copy column by column
    (by header, same values in A to AG for every row). IDs typed as
    numbers come back as the same digits stored as text; compare what
    the cells show.
  - **Formulas:** Status and File Name show the same as the tracker's
    once Excel calculates. Age and Aging Range are to be compared and
    corrected (Decisions 41).
  If anything differs, the report names the rows; send Claude the
  printed report, never the files.
- **The engine** (AP Agent phase, M1 to M6, November 13 to 17) is built
  and on `main` (PRs 1 to 60): SAP export loaders, PR/PO reading, GR
  calculation, naming, checks, stamping, vendor folders, sweep, moves,
  chase list, scorecard. The app uses its modules. What was built and
  decided then is in `docs/archive/STATUS_agent_era.md`.
- **Arko's to-dos carried over:**
  - the reminder macro change (drafted November 17, in the sandbox at
    `Automation\Reminder macro update\`) stays his to try while the macro
    is in use;
  - the merged `m2-*` to `m5-*` branches can be deleted on GitHub.
- **Tests:** pass on Arko's laptop as of PR 60. In the Linux cloud
  container, 5 Windows-specific tests fail on `main` (backslash paths,
  case-insensitive folders). Since PR 67, GitHub Actions runs the whole
  suite on Windows on every PR: all pass there.

## Environment

- Python 3.15.2 (Windows Python install manager), venv in `.venv`. All
  libraries install and import on it: openpyxl 3.1.5, pandas 3.1.1,
  PyMuPDF 1.28.2, extract-msg 0.58.2, pydantic 2.14.3. Install with plain
  `pip install -e ".[dev]"`; `--only-binary` breaks extract-msg because
  one of its dependencies ships as source only.
- git 2.56.1. Repo is under the user profile in `dev\ap-agent` (not
  `C:\dev\ap-agent`); still outside OneDrive.
- `config/local.toml` created from the example.
- Windows long paths are enabled (`LongPathsEnabled = 1`). Windows
  PowerShell 5.1 on this PC moves files on paths over 260 characters.

## Decisions

Answers from Arko to questions raised during the build, with the date. Decisions 1 to 36 are in `archive/STATUS_agent_era.md`.

37. (Nov 22, 2026) **AP, the app, decided.** After weighing commercial tools
    (Yooz and Stampli roughly $3k to $18k a year at our volume; Medius and
    up much more; estimates only) and software alternatives, Arko chose his
    own app: "Ok let's go with my plan."
    - **Name:** AP. The repo is to be renamed by Arko; Claude realigned
      the docs (P0).
    - **Design:** fully S4 Orion (`4RK0S4H4/s4-orion`).
    - **Intake:** Arko drags invoice PDFs from the emails into an intake
      folder. The app lists them in a real PDF viewer with an intake form
      holding the AP spreadsheet's fields (details later). *Add Invoice*
      puts it in the database as Pending.
    - **Flags:** no GR, PR/PO pending approval, ready to record (GR in
      place), no vendor onboarding documents, and so on. They are worked out
      from the daily SAP exports, which are also used to match POs, GRs and
      pending PRs visually.
    - **Reminders:** per requestor, upgrading the AP Reminder Emails tool
      (`arko-EMOVIS/ap-reminder-emails`, read for its behaviour and approved
      wording), including several requestors and POs per invoice (AWS).
    - **Ready to Record:** a helper on the second monitor with the PDF and
      copy boxes (invoice date, invoice #, text such as `AWS Inv. 82737`,
      PO numbers). Typing the SAP number and confirming stamps and moves
      the PDF. A batch works from SAP's pasted list of posted documents, as
      do single invoices found by search.
    - **Payments:** by hand (who paid, date, SAP payment number) or by
      batch. The PDF is stamped and filed in its vendor folder. This and
      recording are what Arko's two SAP skills do today.
    - **Metrics:** for example who has the most invoices without a PO.
    - **Database:** SQLite on the editing laptop with dated checkpoints
      (*Make AP Spreadsheet*), SQL Server later (Decisions 36). The
      spreadsheet stays a GR-before-posting necessity for accruals, so the
      app keeps the full list (Arko, November 20: "we have to have a GR
      before we can post").
    - The two-stage helper-first plan of November 19 is replaced by this.
      The app is the record from its first version, with a side-by-side
      period before go-live (P10). Earlier drafts are in `docs/archive/`.


38. (Nov 22, 2026) **Arko's answers before P1.**
    - **PyMuPDF's AGPL licence:** "Don't worry about the risk." PyMuPDF
      stays for stamping; the risk is dropped from `HANDOFF.md`.
    - **Repo renamed** on GitHub to `arko-EMOVIS/ap`. The old address
      still works through GitHub's redirect.
    - **Accent:** the bank rec app's colour. It is drawn as an Orion brand
      file with seed `#ce0057` and variant `fidelity`, which keeps #ce0057
      exactly as `primary-container`, with `primary` #a10042 in light mode
      and #ffb2bf in dark. The default variant would shift it to #af1e4e.
    - **Design plan:** Arko asked for a detailed design plan from the
      latest Orion (read at `3de4c64`, November 22, decisions up to 0064).
      Written as `docs/AP_Design.md`. Its picks (§15) are Claude's
      readings, not confirmed:
      - a frameless window;
      - firm corners, calm motion, tonal buttons, neutral grey;
      - the intake queue in the sidebar;
      - invoices as pages;
      - no editing inside the register table;
      - the whole app on the second monitor at first.


39. (Nov 22, 2026) **Design picks confirmed** (`AP_Design.md` §15, all
    seven):
    - a frameless window with Orion's title bar;
    - firm corners, calm motion, tonal buttons, neutral grey;
    - the intake queue in the sidebar;
    - invoices as pages;
    - no editing in the register table;
    - the whole app on the second monitor;
    - dark mode following Windows.

    On pages Arko added: "something to explore regarding tabs or a quick
    button to view it in adobe and multiple at once in case I need to
    compare stuff." Planned in `AP_Design.md` §3.2:
    - **Open in Acrobat** everywhere (Ctrl+Shift+O);
    - **Open Selected in Acrobat** for several invoices;
    - document tabs or a Compare page, to explore with Arko after P2.

40. (Nov 22, 2026) **Arko on the rough draft** (static mockup of Intake and
    Ready to Record, made-up data, screenshots in light and dark):
    - Copy boxes, numbered with "Next": "this is great". He also wants to
      **edit values in Ready to Record** "just in case": each box gets an
      Edit button, in place, with history and Undo (`AP_Design.md` §5.5).
    - Suggested fields tinted with a "Suggested" tag: right as drawn.
    - PDF at about 60% of the width: yes; **optimise for 1080p and 1440p**
      (`AP_Design.md` §1 #10, §13).
    - **PO lines:** only the PO number and the amount are copy boxes; the
      PO item number is shown beside the PO number, not copyable ("what I
      actually input into SAP is only the PO number and amount").
    - **Names:** "feel free to decide all the names from scratch", for the
      screens and the AP folders. Claude's choice:
      - screens: **Overview** (was Dashboard), **Inbox** (was Intake),
        Invoices, **Record in SAP** (was Ready to Record), Payments,
        Reminders, Metrics, **SAP Data** (was SAP Exports), Settings; the
        sidebar group of waiting PDFs is **Inbox Files**. The flag/status
        "Ready to Record" keeps its name (it is the tracker's word).
      - folders, per company, numbered so Explorer sorts them in the order
        an invoice moves: **`AP Inbox`** (where PDFs are dropped),
        **`1 To Record`** (was *Not Recorded In SAP*), **`2 Awaiting
        Payment`** (was *Recorded in SAP Awaiting Payment*); paid invoices
        stay in the vendor folders under *Vendors' Files*, unchanged.
      - The folder names apply in the sandbox when the app first files
        (P3, rules in `rules/` as data, the engine's old names kept as
        recognised aliases). The live folders are renamed only at go-live
        (P10), with Arko's OK, by a checked rename that cannot overwrite.

41. (Nov 22, 2026) **P2: Claude's readings, not confirmed.**
    - **Status:**
      - In the record, the tracker's Status is kept as it is (Ready →
        Ready to Record, N/A → Void, Review → Pending with *Not
        Reviewed*). It is checked against the tracker's own formula; a
        difference is flagged, never changed.
      - P4 recomputes status from the SAP exports.
    - **Lines:** one per PO or PR in the PR/PO cell, carrying the row's
      requestor, GL and cost center. A single line gets the invoice
      amount; several lines are left unsplit until a person splits
      them.
    - **PDFs:**
      - A PDF claimed by two rows, or two PDFs for one row, is linked to
        none and flagged.
      - A locked or zero-byte PDF is linked and flagged.
    - **Unread cells:** a cell AP cannot read (including an invoice
      number Excel turned into a date) is kept as typed and flagged.
    - **Unknown columns:** the import refuses a tracker that has columns
      it does not know, rather than drop them.
    - **Age and Aging Range** in *Make AP Spreadsheet*: their real
      formulas are not documented. Written as days since Date Received,
      banded 0-9 / 10-19 / 20-29 / 30+; one constant each in
      `src/ap/ap_spreadsheet.py`, to be matched to the tracker's.
    - **Void in the spreadsheet:** a Void invoice is written as it is;
      the command lists any whose Paid By is not N/A (the tracker's
      formula shows N/A only from Paid By).
    - **Editing in P2:** only Notes, on the invoice page (with history
      and Undo). Every other field is edited from P3/P4, with intake's
      checks.
    - **Database:** in `%LOCALAPPDATA%\AP` (AP's own app folder, like
      the page's settings since P1): outside the data folders, so hard
      rule 1 holds. The backups and checkpoints go inside the sandbox.
    - The window opens an existing database and makes the daily backup;
      it never creates a database (the import does).

42. (Nov 22, 2026) **Arko on P2 and the first install.**
    - **The app:** "looks great". The viewer did not start in the
      installed app, because Windows served PDF.js's `.mjs` files with the
      wrong type. Fixed in PR 74.
    - **To try it:**
      - Open PDF… (Ctrl+O) and drag and drop, view only.
      - A Start menu entry "AP (Demo, Made-Up Data)" (`AP.exe --demo`).
      - Adding invoices from the window, the intake folder, and Settings →
        Folders (intake folder, each company's folders) come in P3, as
        planned.
    - **Aging:** the 0-9 / 10-19 / 20-29 / 30+ bands are the reminder
      tool's colours, kept for the reminder emails (P7). An invoice's age
      uses 0-30 / 31-60 / 61-90 / 90+, in the register and in *Make AP
      Spreadsheet*. Replaces Decisions 41's Age reading.
    - **Void:**
      - A plain Void action in the app (P3, with editing).
      - In the spreadsheet, a Void invoice is written with Paid By = N/A
        (Claude's choice; the database is not changed).
      - Odd rows are looked at case by case during the import.
    - **The import is the one-time migration** into the app's own
      structure. Keeping the tracker's status (Decisions 41) applies to
      those migrated rows only; from P4, AP works statuses out itself.
    - **Confirmed as built:** several PDFs or a shared PDF are flagged,
      never linked; only Notes is editable in P2.
    - **For P3:**
      - Intake fields are the tracker's input columns in its order (Date
        Received defaulting to today).
      - One `AP Inbox` folder per company, made in the sandbox first.
    - **Orion is a work in progress** (Arko): he may ask many times to move
      AP to Orion's latest version. That is `scripts/update_orion.py` at the
      new commit, then Orion's checker and screenshots on every screen (a
      PR of its own each time).
    - **Glitches found in the first install:**
      - maximize covered the taskbar;
      - a window-level scroll bar beside the title bar;
      - the PDF showed behind the top bar.

      Fixed in the window-fixes PR. The maximize fix is untested on Windows
      until Arko installs it.

43. (Nov 23, 2026) **Demo mode runs the real Python** (Claude's reading,
    not confirmed; technical, no business rule).
    - Help → Show Demo Data (and `--demo`) builds a made-up world: a NEW
      folder under `%LOCALAPPDATA%\AP\Demo` each time (never reused,
      emptied or deleted), holding a made-up sandbox with every company's
      AP folders and PDFs, and a fresh database beside it. Every screen's
      Python side then works on it, so the beta shows the real code.
    - The real `local.toml`, database and folders are not read in demo;
      Show My Data switches back to them untouched.
    - Old demo folders stay (hard rule 2); each is a few MB. Arko can
      delete them by hand.
    - The browser preview (cloud checks, screenshots) answers from
      recordings made from the same demo world.

45. (Nov 24, 2026) **P3 editing: Claude's readings, not confirmed.**
    - GR, GR Variance and Last Update are read-only on the invoice page
      (GR comes only from the calculation).
    - Voiding a Recorded or Paid invoice needs a ticked sentence ("this
      invoice is in SAP; voiding it here does not change SAP").
    - Undo Void puts back the earlier status, except Ready to Record,
      which comes back as Pending until the next SAP Data load works it
      out again (hard rule 4).
    - Changing Amount is refused while split line amounts would no longer
      add up; fix the lines first.
    - Typed money: commas only as thousands separators (`12,50` is
      refused, not read as 1,250.00); brackets mean a credit.
    - A person's name is the Directory key (no rename); removing someone
      marks them inactive. A manager must be in the Directory; no loops.
    - Fields stay editable at every status, including Paid and Void
      (question for Arko, below).

46. (Nov 24, 2026) **P7/P8: Claude's readings, not confirmed.**
    - Managers are copied when the email would be the 3rd reminder for a
      line, or the invoice has waited 20 days since Date Received
      (`rules/remind.toml`, `[app]`).
    - Until Confirm Sent reads Outlook's Sent Items, a saved draft counts
      as a send for the 2-day guard, the reminder number and the manager
      rule (`drafts_count_as_sent = true`).
    - Each PO's receptor comes from the PO export (SAP Data writes it);
      without one, goods receipt requests go to the requestor.
    - Vendor setup gets its own table; New PO Needed goes in Missing PO.
    - Drafts and exports are new files only; they are not moves, so they
      are not in the ledger.
    - The email wording, the GR deadline day and the AP mailbox address
      are placeholders (questions for Arko).

47. (Nov 24, 2026) **P4: Claude's readings, not confirmed.**
    - A load is refused unless all four exports are present, readable and
      dated today.
    - A manual or import flag (including Not Reviewed on migrated rows)
      blocks Ready until a person clears it.
    - Vendor Not Set Up is raised only when the invoice has no SAP vendor
      ID (no vendor master export yet).
    - Several PO lines need every line's amount, adding up to the net
      amount (for 1320, the amount less GST and QST).
    - An invoice that cannot be worked out claims its whole amount on each
      of its POs; Recorded or Paid invoices recorded on or after the
      exports' date (or with no Date Recorded) claim their GR first.
    - Ready invoices stay Ready while the exports are old ("Ready at the
      time"); Overview says so.
    - The program does not write GR or GR Variance into the record yet.
    - Arko's Decisions 48 (a GR picked in Match marks Ready; statuses by
      hand) comes on top of this engine in the demo.

48. (Nov 24, 2026) **Ready to Record, and demo first.** Replaces the old
    hard rule 4 ("Code decides, Claude advises": nobody sets Ready to Record
    by hand).
    - **Ready to Record:** in the Match view, selecting a GR that covers the
      invoice marks it Ready to Record automatically. Arko can also set any
      status by hand (for example Mark Ready to Record, or Mark Paid from the
      Invoices list). Every hand-set status is written to History with the
      person's name and shown as "set by hand".
    - Suggestions (vendor, PO, GL, requestor) are still marked as
      suggestions until a person accepts them. Claude's answers, if ever
      used, are still checked and never trusted alone.
    - **Demo first:** the next build is a bare-minimum end-to-end demo
      (Inbox reading Outlook `.msg` emails and their attachments, each
      attachment flagged as invoice or statement, the intake form, Match in
      the Inbox, Record in SAP with copy boxes, Payments placeholder plus
      Mark Paid by hand, Reminders rough draft).
    - **Demo folder area:** a folder the person picks. AP creates `Inbox`,
      `Pending Invoices`, `Recorded Invoices` and `Paid Invoices` there, and a
      PDF moves through them as the invoice is added, recorded and paid
      (a rename that cannot overwrite, logged, undoable, never a delete). A
      picked folder inside live AP data is refused.

49. (Nov 24, 2026) **P3 Inbox: Claude's readings, not confirmed.**
    - A kept check warning becomes a flag with the note "Check at
      intake: …"; a possible duplicate never blocks Add Invoice.
    - Add Invoice counts as accepting the suggestions still marked; the
      history note names them.
    - GL lines for No PO Needed must add up to the amount (or the amount
      less taxes); one Cost Center/WBS field.
    - Add Invoice refuses a name clash; Not an Invoice adds "(2)".
    - Undo is refused if the invoice moved on, the PDF is not where AP put
      it, or the old name is taken again.
    - A very long vendor name is cut so the file name stays within 150
      characters.

50. (Nov 25, 2026) **Demo folder area and statuses by hand: Claude's
    readings, not confirmed** (built in PR d1-workspace, from Decisions 48).
    - File → Set Up a Demo Folder… makes `Inbox`, `Pending Invoices`,
      `Recorded Invoices`, `Paid Invoices` in a folder the person picks
      (only missing ones; nothing existing is touched). Its database is
      outside the folder, in `%LOCALAPPDATA%\AP\Demo Folders\<hash>`; AP's
      own files (move log, originals, drafts) go in `<folder>\AP App`.
    - Refused: a drive, the home folder, system folders, and live AP data
      (any "Accounts Payable" folder, any company folder, the Finance NA
      library and its OneDrive shortcut, a folder holding one of those;
      names in `rules/demo_folders.toml`). A folder named like a company
      ("1391 Emovis demo") is refused too, on the safe side.
    - In a demo folder, paid invoices go flat into `Paid Invoices` (no
      vendor folders).
    - Statuses by hand: Mark Pending / Ready to Record / Recorded / Paid
      from the invoice page and the register's row menu, written to History
      as "Set by hand" with the person's name; "Move the PDF too" moves it
      to the matching folder (Paid only in a demo folder); Undo puts both
      back. Void stays its own action (it needs a reason).
    - The made-up demo (Help → Show Demo Data) stays on the company
      folders.

51. (Nov 25, 2026) **Email Inbox: Claude's readings, not confirmed**
    (PR 89).
    - `.msg` (and `.eml`) emails are listed beside PDFs; the body is shown
      cleaned, in a sandboxed frame (no scripts, no remote images, links as
      text). Email content is data only.
    - Each attachment is flagged Invoice, Statement or Other. Statement
      and Other write no file. Only a PDF can be flagged Invoice.
    - Add Invoice writes the PDF as a new file in `Pending Invoices` (or
      the company's `1 To Record`); Undo moves it to `AP App/Undone`.
    - When every attachment is handled the email moves to `Inbox/Done`
      (Undo puts it back); an email with no attachment is marked Done by
      hand.
    - "Open in Default App" only for PDF, images, text, CSV, `.xlsx` and
      `.docx`, from a temp copy marked as downloaded from the internet.
      Old `.xls`/`.doc` and anything else: save it from Outlook.

52. (Nov 25, 2026) **Match in the Inbox: Claude's readings, not
    confirmed** (from Decisions 48).
    - Picking PO lines in Match sets the invoice's lines; it becomes Ready
      to Record when the engine says the PO's open GR (Delivered −
      Invoiced, older invoices first, tolerance) covers it. Ticked receipts
      are kept with the match but do not change the answer.
    - With exports that are not today's, a pick sets the lines but no
      Ready; Mark Ready by hand stays available.
    - A manual or import flag still blocks Ready from a pick.
    - Every pick or Undo works out all open invoices again, as a load
      does; a Ready set by hand on another invoice whose GR is not covered
      can go back to Pending.
    - Undo of a pick puts back the lines; a Ready set by hand before the
      pick comes back as "Set by hand".

53. (Dec 1, 2026) **Demo polish: Claude's readings, not confirmed.**
    - A blank SAP vendor ID on an invoice is "Vendor ID missing", not "PO
      for another supplier". Match offers the PO's vendor (only when every
      PO named on the invoice is in the PO list, in its company, for one
      supplier) as **Use This Vendor**: a person's accept, in History, with
      Undo (refused once the invoice moved on or is closed; Undo always
      works the status out again).
    - Changing on the invoice page anything the GR answer rests on
      (amount, taxes, currency, company, vendor ID, PR/PO, the PO lines)
      sends a Ready to Record invoice back to Pending with a note, a Ready
      set by hand too, as Record in SAP already did. A Pending invoice is
      left as it is.
    - Fill With Sample Data is on by default; it loads the sample exports
      only into a fresh demo folder (no invoices, no load yet); sample
      invoices carry no tax; company 1391.
    - Files dropped on the Inbox or added with Add Files… (`.pdf`, `.msg`,
      `.eml`, up to 25 MB) are copied in as new files (" (2)" on a clash,
      a file with the same bytes is skipped), ledgered; in real mode the
      person picks which company's Inbox.
    - In a demo folder the Inbox form starts with no company (the last one
      picked is suggested); the Vendor ID is suggested from the vendor's
      name.

54. (Dec 1, 2026) **Arko's answers on the demo (Arko).**
    1. Emails must work three ways: dragged into the window, imported
       (Add Files…), or already in the Inbox folder (built in PR 98). On
       first use he saw the attachments but not the invoice itself: most
       likely the server-queue fault fixed in PR 92; he is asked to check
       on the new beta.
    2. A made-up `.msg` from his own Outlook: maybe later.
    3. Orion bugs may be fixed in the s4-orion repo (a separate session
       does that; AP does not touch Orion).
    4. The Invoices list: a click on a row should not open the invoice at
       once. He wants a side view: the table stays, a panel shows the
       selected invoice's details, with a way to see its PDF there. Drafts
       first. And a UX review of every page for the goal of a helper app.
    5. Copy boxes on a selected invoice (relayed the same day): "if I
       click onto an invoice I should be able to quickly copy details such
       as invoice date, invoice amount, invoice number, etc quickly." Built
       into every Invoices-list draft (`.ap-copy`, the formats Record in SAP
       copies); whether they belong on other screens is in the UX review.

55. (Dec 21, 2026) **The pivot: a helper beside the AP spreadsheet (Arko).**
    The tracker stays the record. The app takes the place of `AP
    Matching.xlsx`, the workbook a scheduled Claude run writes each weekday.
    1. **Two data files, one writer each** (agreed): Claude's file (results
       and what it read in the PDFs) and Arko's file (Done, Wrong, Emailed,
       notes), in a new `AP Matching Data` folder inside the 1391 Accounts
       Payable folder.
    2. **Claude keeps making the judgments.** Refresh in the app rechecks
       facts only (a GR posted, a PO approved, Done marks); new suggestions
       come from Claude's run (Arko: "sure").
    3. **Copy, go to the cell, paste.** The app never writes the tracker.
       Finding the cell in the open Excel is still to be proven.
    4. **Screens, in order:** Today (the tracker updates), Purchase Orders,
       Files, Shared Invoices (multi-requestor; not needed early), Invoices,
       Metrics. Names confirmed. They need not copy the workbook:
       what bothers Arko today is the grid look.
    5. **Metrics** stay from the earlier app, read from the tracker, and will
       be shared with others. A small daily snapshot is kept for trends the
       tracker cannot show.
    6. An invoice stays open **until it is paid**.
    7. One user at a time; someone may fill in for Arko.
    8. Export to Excel stays.
    9. **Hard rules may change** (Arko: "Sure"): the app may read the live
       tracker, exports and invoice PDFs, and write only in its data
       folder; it never moves, renames or stamps a PDF. `CLAUDE.md` gets
       this wording with the plan rewrite; until then it stands as is.
    10. **Orion 2.2.1** (his skill file and the repo's release are the same).
    11. **Mock up first,** then build with subagents if he likes it.
    - **Open:** what to drop from the earlier app (Arko asked for a list);
      Claude's reading, not confirmed: Inbox, intake, Record in SAP,
      Payments, stamping, Reminders, the database as the record.
    - **Mockup, round 2 (same day):** Arko likes the overall look. Changed
      on his notes: Today shows the proof beside each change (the PO, GR
      document, amount and who posted it; invoice against SAP line by line;
      every GR on the PO), with Orion's copy boxes; Shared Invoices is a
      searchable list, not a tab switch, so it grows; the window's content
      is rounded and the selected row is dark. The last two come from Orion:
      4RK0S4H4/Orion#41 and #42, tracked here as issues 103 and 104.
    - **First test, rules alone against rules plus Claude** (the matching
      script from Arko's handoff, one day's data). As the tracker stood: the
      same PR/PO and GR on all 100 active invoices. With one PR/PO cell
      blanked at a time (76 invoices): the rules put the right number first
      on 34, had it lower on the list on 7, offered nothing on 26 and only
      wrong numbers on 9. Adding the PDF references Claude had stored: 33,
      9, 25 and 9. So the facts are safe to automate; finding a missing
      PR/PO is not. Limits: one day; the tracker already held Claude's and
      Arko's earlier work; Claude's own judgment that day was not replayed.


## Open questions for Arko

**AP app (current):** the open details are in `docs/AP_Plan.md` §13, each
to settle before its piece. The questions of the November 19 drafts
(`docs/archive/AP_App_Plan_2026-11-19.md` §12) are answered or carried into
§13. The six scorecard questions from the agent era (tax on US invoices, PR/PO
wording, invoice date, vendor short names) are in
`docs/archive/STATUS_agent_era.md`; they still shape the app's rules.

- Fields stay editable at every status, including Paid and Void (Decisions 45):
  is that right, or should Paid and Void lock?
- Other next steps that need Arko: paste the Chase List into the reminder
  tool once the macro reads Owner, and type SAP numbers on a few Beta tracker
  rows for a recorded → paid cycle.
