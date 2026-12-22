# Status

Start here. Older history: `docs/archive/`.

## Now (December 22, 2026)

Arko approved the mockup and said to build everything. The old app is removed; the new one is being built from
`docs/PLAN.md` on `src/ap/model.py`.

## Decisions

Numbering carries on from the first app (1 to 55 are in `docs/archive/app_v1/STATUS_app_v1.md`; 55 is the pivot).

56. **The helper app is approved to build** (Arko, December 22, 2026).
    - Today "looks good in terms of functionality". The mockup is not definitive: improve visuals and anything else.
    - Dropped: email inbox and intake, Record in SAP, Payments, the app's own record. PDF stamping and filing and
      reminder emails are dropped **for now** and belong to a later plan.
    - Kept: Metrics, PDF viewer, Windows installer, search, Export to Excel.
    - Refresh rechecks facts; new suggestions come from Claude's run.
    - The finished app must be polished and tested.
57. **Claude's reading, not confirmed:** the app runs the same matching engine as the daily run, so Refresh and the
    daily run cannot disagree on the rules; suggestions only the rules found are held and counted, not shown.

## Open questions for Arko

None block the build.
