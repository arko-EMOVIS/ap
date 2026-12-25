# Accrual (pieces 1 to 6 built; GL exports are not)

Built (December 25, 2026): which invoices, how much, their coding and shared invoices, as tested Python (`src/ap/accrual.py`,
`src/ap/accrual_coding.py`, `src/ap/accrual_model.py`); the screen (`ui/app/accrual.js`, `src/ap/app/bridge_accrual.py`), the choices with
Undo (`src/ap/accrual_store.py`, `src/ap/accrual_desk.py`), Copy Table and Export (`src/ap/accrual_table.py`, `src/ap/export.py`). No GL exports
yet. Not tried: real data, and pasting into real Excel.

Arko approved the new file `ap-accrual.json` (hard rule 2) on December 25, 2026.

At month end: the invoices that are not recorded in SAP, each with a GL and a WBS or cost center, ready as an Excel file or to paste. It does what
the `ap-accrual` skill does, from what AP already reads. AP posts nothing in SAP (hard rule 4).

## A place in the sidebar, not part of Export
**Accrual**, between Invoice Filing and Metrics. Export only asks for a name and a folder; an accrual needs looking at, choosing and coming back
to over some days. It has no count in the sidebar, so it asks for nothing outside month end. Its *Export* button uses the Export window of
the app, and *All Screens* gets an Accrual sheet. If a place for two days a month is too much, it can open from the File menu instead.

## What a person sees and does
One table by company, with totals per company and currency, never added across currencies.

- **Month** at the top left: the month just ended during the first 10 days of a month, else the present one.
- **Each invoice:** a tick, vendor and number, amount, what to accrue, GL, WBS or cost center, where that came from, and how sure it is.
- **Open a row** to see the other codings AP found, each with its reason; select one, type another, or split the amount over several lines.
  The amount to accrue can be typed too. A choice stays for that month and is offered first the next month.
- **To Check** shows what is not matched. **Left Out** shows what started without a tick, with the reason. **Add Invoice** adds any other
  tracker invoice. Everything is in History, with Undo.
- **Copy Table** and **Export**: company, vendor ID, vendor, invoice number and date, currency, amount, to accrue, description, PR/PO, GL,
  WBS/Cost Center, match, source. A split invoice has one line per coding. Rows without a coding are included and marked, and the window says how many.

## Which invoices, and how much
- Ticked: in the tracker, not N/A, no Date Recorded, invoice date up to the last day of the month. Credit memos too, as negative amounts.
- **To accrue = the invoice with its taxes (GST and QST too), less the GR already in SAP for it.*. A GR has no GST or QST, so those stay to accrue.
  What has a GR is already a cost in SAP;
  accruing it again counts it twice. So a full GR starts without a tick, a partial one accrues the rest.
- Without a tick, with the reason: recorded after the month's end, for a later month (the rule in Reminders), entered twice, no
  readable amount or currency, saved in New Invoices but not in the tracker yet.

## Where the coding comes from
The first that answers is selected; the others stay as choices.

| Order | Source | Match |
|---|---|---|
| 1 | What the person chose, or the GL and WBS/cost center in the tracker. If SAP's PO differs, both are shown | Matched, or Likely when they differ |
| 2 | The PO in the tracker: the coding of its lines, as in Record in SAP | Matched when one coding, or one line equals the amount |
| 3 | The PR in either PR list; a PR that became a PO counts as that PO | Matched when one coding |
| 4 | An earlier accrual of the same invoice, vendor and amount (GL exports, or last month in AP) | Matched |
| 5 | A PO not in the tracker: the suggestion Today has, or one of that vendor and company with exactly this amount left to invoice | Likely, never sure |
| 6 | The vendor's earlier invoices in that company, last 12 months: the same coding on the last 3 | Likely; Check when they differ |
| 7 | Nothing | No Match |

- **Matched, Likely, Check, No Match** instead of percentages: the reason says more than a score nobody measured.
- **The WBS must belong to the invoice's company** (its first four digits). For another company's, AP offers the same element with the right company as Likely,
  only if SAP's lists have it, and says so.
- **Use the PO's coding** even when another account sounds better. When the vendor's earlier invoices all used another GL, AP says so and leaves
  the choice. AP cannot judge that a GL is plainly wrong for what was bought: it says only what differs.
- A closed WBS (`ap-setup.json`): the replacement PO's coding, as Likely.

## Shared cloud invoices
- The split and the GRs are those of Shared Invoices, with its line reassignments: **each part billed, less its GR in SAP**.
- Each part has its PO's coding. A part with no PO has the coding in `ap-setup.json`; an account nobody has is No Match and named.
- A GR rounded up leaves a small negative line. It stays on its own coding, with an option to net it against another line; the total is the same.
- **Check to the cent:** the parts together equal the invoice, less its credit memos, less all GR on it. If not, the row says which part is off and is not Matched.
- Late fees or a separate service from the same vendor are ordinary invoices, never split.

## Exceptions
| Case | What happens |
|---|---|
| No GL exports | Everything works; step 4 uses only AP's own months. |
| PO with several codings | The line with that amount, else that text, else Check with all lines to choose from. Never divided by a guess |
| Several POs in one cell | One line per PO when the PDF gave the amounts, else Check |
| PO or PR not in SAP's lists | Said; the next source is used, as Likely at best |
| Company 1280 has no GL export | PO, PR and tracker only, as in the skill |
| Exports older than the month's end | A bar on top: GRs posted since then are missing |
| Tracker changes after a choice | The choice stays while number, vendor and amount are the same; otherwise it is Check |
| Excel file open, or changed by someone | As in Export: never replaced, AP asks for another name |
| GL export locked, cloud-only or with missing columns | Tried again, then named and left out; never read in part |

## Files and hard rules
- **Reads:** the tracker, the PO list, both PR lists, Material Documents. Optional: GL line exports, one per company, in the SAP exports folder.
  **Writes:** `ap-accrual.json` (choices by month) in the data folder, and the Excel file through Export.
- **Hard rules:** only rule 2 changes, for `ap-accrual.json`. Real GLs, WBS and names stay in `ap-setup.json` and the exports.
- The PR lists are read with GL and cost center (a PR's lines, `coding`). No other answer of AP uses them.
- **Not carried over from the skill:** its Excel script. AP makes a new file, so the tracker's links do not matter.
- **The rules are now in two places.** The skill and AP must give the same answers; the skill's percentages map to AP's words.

## Build order
1. PR coding in the engine (small). 2. Which invoices and how much, with GR taken off (medium). 3. Coding from tracker, PO, PR and earlier
invoices (medium). 4. Shared invoices (medium). 5. The screen, choices and Undo (large). 6. Copy and Excel (small). 7. GL exports (medium).
Pieces 2 to 4 are arithmetic: tests first, then an independent review. Compare with one real month's accrual, outside git, before use.

**Tests:** each row of the tables above on the made-up company; totals equal the lines to the cent; nothing with a full GR is ticked; a WBS of
another company is never Matched; currencies are never added; a missing GL export changes no other answer.

## Answers (Arko, December 25, 2026)
1. What already has a GR is left out; only the rest is accrued.
2. 1320 invoices are accrued **with** GST and QST.
3. Recorded after the month's end: left out, one tick adds it.
4. A GR dated after the month's end counts: what it covers is not accrued for that month.
5. A GR in 1320 is always the subtotal, without GST and QST. So a GR of the whole subtotal is a full GR, and the invoice starts without a tick (the
   second half is Claude's reading of this answer).
6. AP keeps the choices in `ap-accrual.json`.

Claude's reading, not confirmed: small negative lines stay on their own coding; the columns above; words, not percentages; no GL exports at first; in the
sidebar all month without a count; when the whole net amount has a GR, only GST and QST are left, and the invoice starts without a tick.

Claude's readings from the build, not confirmed:
1. A GR dated after the month's end is taken off too, and AP says how much. For an invoice recorded after the month's end, only the GR dated
   by the month's end is taken off. Confirmed (Arko, December 25, 2026): a GR dated later counts. The rule is `gr_counts` in `src/ap/accrual.py`.
2. A GR within the tolerance of AP counts as a full one, so the invoice starts without a tick.
3. A GR that may be another invoice's is taken off, with a note. A GR that Today only suggests from another PO is not taken off, with a note.
   Nor is a GR in another currency than the invoice's, nor one that AP cannot give to one of several waiting invoices: each says so.
4. Also without a tick: a Payment Date with no Date Recorded, recorded in AP but not in the tracker, no readable invoice date, status or company.
5. Entered twice is the same vendor, number, company, amount, currency and PR/PO (an empty PR/PO is no other one; an amount
   within the tolerance of AP is the same): the recorded one counts, else
   the first that AP can read and that is for this month; the others start without a tick. When one of these differs, all stay, with a note.
   A copy never makes a GR sure: what counts is what the invoice would have without it.
6. An invoice and its own credit memo are two rows, also when the GR covers the net: +150 and -150. A cloud credit memo that is already in the
   parts of its invoice starts without a tick while that invoice belongs to this accrual, ticked or not, or has a GR for all of it. It is on its own
   when AP itself left that invoice out for another reason, such as paid or for a later month. One dated after
   the month's end does not lower that month's accrual.
7. A PO's line found by its text is Likely; the line's words must all be in the description. A PR's line with the amount is Likely too.
   A line with no coding, or on a closed WBS, that is not fully invoiced could be the invoice's: Check, unless another line alone has the amount.
   A fully invoiced line is not found by its amount, unless the invoice is recorded.
8. Fewer than 3 earlier invoices of the vendor with a coding: selected, but Check. When they differ, or a PO has several codings and no line
   fits, nothing is selected.
9. Without a coding for every part, GST and QST of a split invoice go on its coding only when all parts have the same one, else Check.
10. A PO of another vendor or currency, or a PO without a GL or without a WBS and cost center: its coding is selected as Check.
11. A choice stays when the amount in the tracker changed, as Check, but a typed amount or split is not used then, nor when its GR,
    credit memos or currency changed; AP says which. A choice of a coding that differs from the PO is Likely, as the table says.
12. For a part of a shared invoice its PO decides; another coding in the tracker makes it Likely.
13. A part whose GR is more than billed by more than the tolerance is Check, and the invoice stays ticked.

Claude's readings from the screen, not confirmed:
1. In the copy and in Excel an invoice's Amount is on its first line only, so the column adds up. Only ticked invoices are there; a part
   with nothing left to accrue is not. The part's name follows the description.
2. To Check counts Likely, Check and No Match. Earlier accruals are offered from AP's own months only where a person chose a coding.
3. A split is for an ordinary invoice; the parts of a shared one get their own coding instead. The lines must add up before Save.
4. Accrual is Ctrl+8 now and Metrics Ctrl+9.
5. A choice belongs to an invoice by its company, vendor and number, and by its amount, currency, date and PR/PO too when several
   had or have those, or it has no number (`src/ap/accrual_who.py`). When AP cannot tell which one it was, it uses the choice for none, marks
   the rows it may be for Check, and names above the table what was chosen. Choosing again on such a row, or Undo in History, ends that.
6. When two windows change different things of one invoice, both stay. When they change the same thing, the later one counts, with Undo.
