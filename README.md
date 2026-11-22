# AP

A Windows app for Emovis NA's accounts payable (1279, 1280, 1320, 1391),
drawn in the S4 Orion design language. It is the one record of every
incoming invoice:

- intake with a PDF viewer;
- status and flags worked out from the daily SAP exports;
- reminders through Outlook;
- an SAP entry helper;
- PDFs stamped and filed when invoices are recorded and paid;
- metrics, and the AP spreadsheet exported as checkpoints.

| Document | What it is |
|---|---|
| `docs/AP_Plan.md` | The spec: what the app does and why |
| `docs/AP_Design.md` | How every screen is drawn in S4 Orion |
| `docs/HANDOFF.md` | Build order (P0 to P10) and done criteria |
| `docs/STATUS.md` | Where the build stands, decisions, open questions |
| `docs/DATA_PROFILE.md` | What the real files look like (names and counts only) |
| `docs/AP_Automation_Plan.md` | The earlier AP Agent plan: the engine rules (GR, naming, stamps, folders) |
| `docs/history/` | Superseded drafts and handoffs |
| `CLAUDE.md` | Rules and conventions for Claude Code sessions |

The engine (SAP export loaders, GR matching, naming, checks, stamping,
vendor folders) was built and tested in the AP Agent phase (M1 to M6) and
lives in `src/apagent/`.

No real invoices, emails, exports, tracker data or databases belong in
this repository.
