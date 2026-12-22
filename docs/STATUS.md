# Status

Start here. Older history: `docs/archive/`.

## Now (December 22, 2026)

The helper app is built and joined on `claude/zen-meitner-b4a709` (PR 102): engine, services, six screens, the
made-up company and the Windows installer. The Windows build is green.

- **Done:** the faults from two independent engine reviews and a recheck, in the app and in the `ap-matching` skill; the faults from
  two full test passes.
- **Next:** Arko installs the app, the updated skill and the updated text of the scheduled run together, and we try Go to
  Cell with the tracker open.
- **Not proven yet:** Go to Cell with real Excel, the window on Arko's computer, OneDrive files, folder dialogs.

## Decisions

Numbering carries on from the first app (1 to 55 are in `docs/archive/app_v1/STATUS_app_v1.md`; 55 is the pivot).

56. **The helper app is approved to build** (Arko, December 22, 2026).
    - Today "looks good in terms of functionality". The mockup is not definitive: improve visuals and anything else.
    - Dropped: email inbox and intake, Record in SAP, Payments, the app's own record. PDF stamping and filing and
      reminder emails are dropped **for now** and belong to a later plan.
    - Kept: Metrics, PDF viewer, Windows installer, search, Export to Excel.
    - Refresh rechecks facts; new suggestions come from Claude's run.
    - The finished app must be polished and tested.
57. **Confirmed in 59:** the app runs the same matching engine as the daily run, so Refresh and the
    daily run cannot disagree on the rules; suggestions only the rules found are held and counted, not shown.

58. **Answers during the build** (Arko, December 22, 2026).
    - The tracker is one long-running file; no new file each year is planned.
    - Days to pay: from the date received to the payment date; rows paid before they were received are left out.
    - The same vendor and invoice number twice in the tracker is **not OK: the app must warn about it.**
    - No spreadsheet look: a "tracker row" strip on Today was rejected ("pretty ugly"). The change is a two-tone bar,
      old value on light, new value on dark (version C): "That's the type of design I like. Creative, nice!"
    - Liked: the invoice, PO and GR match line, the PO bar, the PDF beside the proof.
    - The joined two-tone shape is only for one value becoming another (the change card, from/to on Files). Used as
      decoration on Nothing to Change it "just looks weird", "went too far": that screen is plain.
    - Any new visual piece is shown to Arko before it is settled.

59. **GR rules confirmed** (Arko, December 22, 2026).
    - One GR marks a whole batch Yes only when it equals the batch's total, with or without its credit memos, and names
      no other invoice.
    - Two equal invoices and one GR that names neither, not a monthly service: a suggestion for the older one.
    - A blank currency, or a blank vendor ID with another vendor name in SAP: a suggestion, never a sure Yes.
    - How the engine reads it: Yes is sure only when an open GR names the invoice, or equals it and no other way of
      giving the GRs to the waiting invoices leaves it without one. Two readings means a suggestion that says why.
    - Claude's reading, not confirmed: the same vendor and invoice number entered again (also with another amount or
      PO, or already recorded) gets a GR only as a suggestion. A credit memo that names an invoice is taken off that
      invoice only.
    - Facts update on Refresh; a new suggestion waits for Claude's next run. This settles decision 57.
    - The updated `ap-matching` skill is installed before the app is used, so both follow the same rules.
    - Real amounts in the older documents (`docs/archive/`): replace them later, not now. The past stays useful during the
      transition.

60. **Who gets a GR that is not clearly for one invoice** (Arko, December 22, 2026; he left the first two to Claude).
    - The only invoice waiting on a PO, and a GR larger than it: a suggestion, not a sure Yes.
      On a monthly PO it stays sure when the GR is a whole number of months of that amount (Claude's reading, not
      confirmed; it touches no invoice today).
    - A Yes that needs a credit memo which names no invoice: a suggestion. When the GR covers it without the credit, it
      stays sure.
    - Monthly PO: the GR goes to the invoice it names. When the amount is the same every month and an older invoice has
      no GR, it is suggested for the oldest one, with a note that names the invoice on the GR.
    - Claude's reading, not confirmed: "the same every month" means every invoice waiting on the PO and every one
      recorded on it, at least one, within the tolerance. When in doubt (a missing date, Ready to Record, several POs),
      the GR stays with the invoice it names. A Wrong on the suggestion gives the GR back to that invoice.

## Open questions for Arko

None.
