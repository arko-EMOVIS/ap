# Reminders and line reassignment

Decided by Arko on December 22, 2026 (`docs/STATUS.md`, 61 to 65). The shapes are in `src/ap/model.py`.

## Reminders

It works like Arko's reminder workbook: **the full list of pending invoices, by person, each with a checkbox and the
tracker's Notes; untick what to skip; then go through the people one by one and send.**

- **What is missing** (from the tracker's PR/PO and GR cells, on rows whose stage is `no_po`, `approval` or `waiting_gr`):
  1. PR/PO blank, "No", or ending in "/": `PO`. The "/" (partly covered) wins over a GR of Partial.
  2. PR/PO is N/A, or GR is Yes, N/A or Partial: nothing. The GR column wins over a PR or -PA.
  3. PR/PO has "PR" or "-PA": `PA`, pending approval. Left out unless its switch is on; never needs a PDF.
  4. Otherwise `GR`.
- **Who:** the Requestor. On a shared invoice each person who still has a GR to post, with their part. No requestor,
  several requestors, a credit memo, or a waiting invoice whose cells ask for nothing (a GR of Partial): `check`, never in
  an email. No pending invoice is ever left out silently.
- **Already in SAP:** when Today has a sure change that would settle it, the row starts unticked, with a warning.
  A suggestion only warns.
- **A tick is remembered** until it is changed (`ap-reminders.json`), so a skipped invoice stays skipped tomorrow.
- **Days between reminders (2) is a warning, never a block.** Arko may remind once a day.
- **CC manager:** a click per person; the directory holds the manager and whether to always copy.
- **No email preview** (Arko): one person's screen shows the same information in the app's own look. The email itself is
  seen in Outlook.
- **Sending:** Open in Outlook (classic, COM) shows a finished message with the PDFs attached. A person presses Send.
  AP never sends. It counts as sent when it is found in Sent Items, or when the person says so.
- **One message per person**, all their pending invoices: Missing PO, Pending Approval, Missing GR, then a table for
  each shared invoice (layout A: months side by side, the PO on every line, PDF pages, GR in SAP, GR to post, the
  amount per PO, "Needs a new PO").
- **Wording is approved** (`src/ap/message.py`). A change is shown to Arko first. People *submit* a PO.
- `ap-reminders.json`, written only by the app: `{version, people, ticks, settings, log}`.

## Line reassignment

On a shared invoice a line can be given to another person and PO: every invoice from now on (the default) or only this
one. A line is never split. `ap-lines.json` `{version, rules}` is written by the app and read by the app and by Claude's
run, with the same rule in both. The newest matching rule wins; one for this invoice wins over one from now on; the
account number decides when there is one.

The engine's part is `src/ap/engine/lines.py`, the file is `src/ap/lines.py`; the skill has the same (`--lines`).

- A rule applies from the date of the invoice it was made on. An invoice with no date gets no rule with a date.
- Undo takes back exactly that rule (`removed` remembers it, for OneDrive's conflict copies); an older rule for the same
  line counts again.
- `Share.lines[].rule` is the rule that put a line there. `SharedInvoice.unassigned` has the cloud accounts with no PO.

Claude's reading, not confirmed:

1. Same first and last name as the PO's owner: the line joins that person's share. Another person on the same PO gets
   a share of their own.
2. On a PO that two people are on, a GR counts first for who posted it, then for who had the PO first. The PO's room is
   counted once, for who had it first.
3. A PR may be named instead of a PO. Once it became one PO, that PO is meant; until then the PR goes in the PR/PO cell
   and the share says that no GR can be posted on it yet.
4. When everything goes to one person, the invoice stays in Shared Invoices, so there is a way back.
5. Without an account number the name decides, without case, accents, spaces, and hours, days, a quantity or a date in
   brackets: "Name (72 h)" is the same line as "Name (80 h)". Other text in brackets stays, also a number alone, since
   it may tell two lines apart. Two lines that match one rule both move.
