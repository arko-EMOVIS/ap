# Reminders and line reassignment

Decided by Arko on December 22, 2026 (`docs/STATUS.md`, 61 to 65). The shapes are in `src/ap/model.py`.

## Reminders

**One list of people, everything ticked, one press.** Each person is a row (tick, name, what they owe, total) that
opens in place with their invoices, each with its own tick and the tracker's Notes. "Open N in Outlook" opens the
email of every ticked person; "Open Only This One" opens one. Ticking never re-sorts or strikes anything through.

- **What is missing** (from the tracker's PR/PO and GR cells, on rows whose stage is `no_po`, `approval` or `waiting_gr`):
  0. Stage `vendor_setup`: `VENDOR`, one row for the whole invoice, whatever its PR/PO and GR say. The Requestor is asked.
  1. PR/PO blank, "No", any words without a number ("TBD"), or ending in "/": `PO`. The "/" (partly covered) wins over a
     GR of Partial.
  2. PR/PO is N/A, or GR is Yes, N/A or Partial: nothing. The GR column wins over a PR or -PA.
  3. PR/PO has "PR" or "-PA": `PA`, pending approval. Left out unless its switch is on; never needs a PDF.
  4. Otherwise `GR`: the invoice's amount, less the credit memos that name it (the row says so). A credit memo whose
     invoice is only AP's guess takes nothing off. One as big as the invoice: no GR is needed, so the row starts unticked.
- **Who:** the Requestor. On a shared invoice each person who still has a GR to post, with their part. No requestor,
  several requestors, a credit memo, or a waiting invoice whose cells ask for nothing (a GR of Partial): `check`, never in
  an email unless a person assigns it to somebody (*Assign Person*). No pending invoice is ever left out silently. These go to `check` too:
  - the later rows of an invoice that is in the tracker twice, until its warning is dismissed;
  - what a shared invoice has beyond its parts (an account without a PO, a part marked Wrong), with the amount;
  - a shared invoice whose people all posted while the tracker still waits.
- **Already in SAP:** when Today has a sure change that would settle it, the row starts unticked, with a warning.
  A suggestion only warns. A part whose PO is not in today's exports starts unticked as well, and the email never asks
  for a new PO because of it.
- **For a later month** (Arko, December 25, 2026: a GR for next month's rent would be a cost of this month): an invoice dated in a
  later month starts unticked, with the month as the reason, and is ticked by itself once that month starts. Claude's
  reading, not confirmed: so does one dated this month whose description is clearly about one later month ("January rent"; a second date or a word like "due" holds nothing back), and one that
  still needs a PO (`src/ap/future_month.py`).
- **The tracker first** (Arko, December 22, 2026: "there should be a pop up or reminder or something to tell me to update
  the spreadsheet"): while a sure change is open in Today for an invoice here, also one left out as pending approval, a
  bar above the list says for how many and leads to Today. Opening an email asks once for the same
  invoices ("Update the tracker first?") and never blocks. Marked Done or Wrong in Today, an invoice no longer counts.
- **A tick is remembered** until it is changed (`ap-reminders.json`), so a skipped invoice stays skipped tomorrow. A tick
  counts against "already in SAP" only when it was made while the row showed that.
- **Already opened:** a person's row says so when an email was opened for them today, or two or more times in the last
  seven days. It never blocks and never says "sent". Each press is also a line in History. This replaces the days
  between reminders (Claude's reading, not confirmed; the saved number still loads).
- **CC manager:** a click per person; the directory holds the manager and whether to always copy.
- **Email Text** (Settings): the words of the email, with placeholders like `{FirstName}`. An unknown one stays as
  typed and is said under its box. An empty box leaves its line out, except the subject, which goes back to the
  original. The example beside it is the only preview.
- **The room on a PO** is the engine's (`PurchaseOrder.room`, without closed lines), not value less received.
- **Sending:** Open in Outlook (classic, COM) shows a finished message with the PDFs attached. A person presses Send.
  AP never sends and does not follow what happens after. One person failing (no address, Outlook) does not stop the
  others. Sent entries saved by earlier versions count as opened.
- **Import** adds what is missing. It never overwrites what a person typed or brings back a person removed in AP.
- **One message per person**, all their pending invoices: Vendor Setup (vendor, invoice #, date, amount, description), Missing PO, Pending Approval (each PR
  or PO once, first and in bold, with the invoices that depend on it; one that depends on two is under both, counted once
  in the heading; Arko, December 25, 2026), Goods Receipts, then a table for
  each shared invoice (layout A: months side by side, the PO on every line, PDF pages, GR in SAP, GR to post, the
  amount per PO, "Needs a new PO").
- **Wording is approved** (`src/ap/message.py`). The original text is changed only after Arko sees it; he can edit his own
  copy in Settings. People *submit* a PO.
- `ap-reminders.json`, written only by the app: `{version, people, ticks, settings, log}`.

Claude's reading, not confirmed: an invoice the rules start unticked (already in SAP, a PO not enough, and so on)
is left alone by the Everyone tick and a person's tick, unless it is all that is left; it is ticked one at a time.

## Line reassignment

On a shared invoice a line can be given to another person and PO: every invoice from now on (the default) or only this
one. A line is never split. `ap-lines.json` `{version, rules}` is written by the app and read by the app and by Claude's
run, with the same rule in both. The newest matching rule wins; one for this invoice wins over one from now on; the
account number decides when there is one.

The engine's part is `src/ap/engine/lines.py`, the file is `src/ap/lines.py`; the skill has the same (`--lines`).

- A rule applies from the date of the invoice it was made on (confirmed by Arko, December 22, 2026). An invoice with no date gets no rule with a date. A
  saved rule with neither an invoice nor a date is never used, and a warning names it.
- Undo takes back exactly that rule (`removed` remembers it, for OneDrive's conflict copies); an older rule for the same
  line counts again, with what was marked or ticked at that amount (confirmed by Arko, December 22, 2026).
- The rule keeps the PO the line was on (`from_po`). It decides only when the invoice has that name on several POs. When
  the name is on one PO, the rule applies whatever that PO is, because POs are renewed every year.
- **An invoice recorded since the exports.** Nobody can know which split it was recorded with. AP takes its split of
  today off the GR, and shows and asks for what is left after that. The invoice may have used more: a line that a rule is
  about, also a rule that was taken back, on its own PO and on every PO a rule names; the whole invoice on a PO that its
  cell has and its split does not; a cloud account with no PO on each of its POs. A GR answer on those POs that this may
  change is only a suggestion, until the next exports. The share says so (`Share.doubt`, `Invoice.doubt`), and its row
  in Reminders starts unticked with that as the warning.
- When the GRs that name the recorded invoice are its split of today, on each PO to the cent, that split is proven and
  nothing is in doubt.
- **Marks and ticks on a person's part** keep the amount billed then (`Mark.amount`, and `amount` in
  `ap-reminders.json`). An Emailed, Done or Wrong mark, or a tick, counts only while the same amount is billed, to the
  cent. One without an amount is from before this: it counts unless a given line is in the part or was taken out of it.
- **What to post where** (`Share.post_on`, `in_approval`, `needs_new`, from `src/ap/engine/posting.py`): a person's own
  POs first, then the ones they share. The email reads it and does no sum of its own.
- A part on a PR that is not a PO yet is Pending Approval in Reminders. A PR that became several POs is under the
  checks, with the part's own note, until someone chooses the PO. Such a PR cannot be saved in a new rule.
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
6. A PR that became a PO only in part can be saved, but the share asks to choose the PO.
7. A GR that names a waiting invoice stays a sure match beside an invoice recorded since the exports, as long as that
   one could have used other GR on the PO.
8. A GR that the tracker has and AP does not find is not taken back for sure either, while that doubt is there.
