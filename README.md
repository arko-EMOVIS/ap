# AP

A Windows app for Emovis NA's accounts payable (company codes 1279, 1280,
1320, 1391), drawn in the S4 Orion design language. It is the one record of
every incoming invoice:

- an Inbox for emails and invoice PDFs, with a PDF viewer and an intake form;
- status and flags worked out from the daily SAP exports, and Match;
- an SAP entry helper with copy boxes;
- reminders through Outlook;
- PDFs stamped and filed when invoices are recorded and paid;
- metrics, and the AP spreadsheet exported as checkpoints.

The next build is a bare-minimum end-to-end demo (see `docs/HANDOFF.md`).

## Try it

- **Beta (portable, no install):**
  https://github.com/arko-EMOVIS/ap/releases/download/beta/AP-Beta.exe
  (replaced on every push to `main`). Help → Show Demo Data shows made-up
  invoices.
- **From the repo (Windows, Python 3.12 or later):**

  ```
  py -m venv .venv
  .venv\Scripts\python -m pip install -e ".[dev]"
  .venv\Scripts\python -m ap app
  ```

  Copy `config/local.example.toml` to `config/local.toml` and set the
  sandbox paths. Tests: `.venv\Scripts\python -m pytest -q`.

## Documents

| Document | What it is |
|---|---|
| `docs/STATUS.md` | Where the build stands, decisions, open questions. Start here |
| `docs/HANDOFF.md` | Build order (the demo first, then P0 to P10) and done criteria |
| `docs/AP_Plan.md` | The spec: what the app does and why |
| `docs/AP_Design.md` | How every screen is drawn in S4 Orion |
| `docs/DATA_PROFILE.md` | What the real files look like (names and counts only) |
| `docs/archive/` | The earlier AP Agent: plans, handoff, status, old `CLAUDE.md`. Reference only |
| `CLAUDE.md` | Rules and conventions for Claude Code sessions |

No real invoices, emails, exports, tracker data or databases belong in this
repository.
