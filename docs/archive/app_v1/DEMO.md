# The AP demo, click by click

One page for Arko: what to click, in order, and what you should see. Everything in it is made
up (vendors start with "Sample", every PDF says MADE-UP SAMPLE). Nothing is sent and nothing
outside the demo folder is touched.

Get the newest beta first:
https://github.com/arko-EMOVIS/ap/releases/download/beta/AP-Beta.exe (download, double-click;
Settings → About shows the build).

## 1. Set up a demo folder

1. Make an empty folder, for example `Documents\AP Demo`.
2. **File → Set Up a Demo Folder…** and pick it. Leave **Fill With Sample Data** on (Settings →
   Demo Folder has the switch).
3. You should see: the app reloads; a message "Demo folder ready … Added 5 sample emails and
   today's sample SAP exports"; the status bar says **Demo Folder: AP Demo**. In Explorer the
   folder now has `Inbox`, `Pending Invoices`, `Recorded Invoices`, `Paid Invoices` and
   `AP App`.

## 2. Inbox: an email, shown like the email

1. Click **Inbox**. The sidebar lists five emails under Inbox Files.
2. Click **Sample: Lakeside Hosting**. You should see the email: From, To, Date, the body, and
   a tab for each attachment.
3. Click the PDF's tab: the invoice in the viewer. Scroll and zoom: it stays smooth.
4. Flag it **Invoice**. The form fills in Vendor, Vendor ID, Invoice No., Date, Amount and PO,
   each marked **Suggested**. Company: pick **1391 · US** if it is empty.
5. **Add Invoice** (Ctrl+Enter). You should see: "… is added. Match it now?"; in Explorer the
   PDF is in `Pending Invoices` with its AP name; the email moves to `Inbox\Done` when all its
   attachments are handled.
6. Try **Undo** in the message once: the PDF goes back, then add it again.

Other emails to try: two invoices in one email (Brightside); an invoice, a statement PDF and a
spreadsheet (Northwind: flag the statement **Statement** and the sheet **Other**); a question
with no attachment (Pinewood: **Mark Email Done**). You can also drop `.msg`, `.eml` or PDF
files onto the Inbox, or use **Add Files…**: they are copied in, never over a file.

## 3. Match: PO and GR, then Ready to Record

1. In the message after Add Invoice press **Match Now** (or open the invoice and press
   **Match**).
2. If it says **Vendor ID missing**, press **Use This Vendor** (it takes the PO's vendor; History
   names you).
3. Tick the PO line, then its goods receipt. The panel says **Covers**.
4. **Use This Match**. You should see **Ready to Record**.
5. Harbor Office Supply's invoice has no goods receipt: it stays **Pending** with **No GR**, and
   the message says why.

## 4. Record in SAP

1. **Record in SAP**: the invoice is listed. Open it.
2. Click the copy boxes top to bottom (each copies and moves to the next), paste them in SAP.
3. Type the SAP document number (55…), **Confirm Recorded**.
4. You should see: "Recorded …, stamped and moved", with **Undo**; in Explorer the PDF is in
   `Recorded Invoices` with **SAP 55…** stamped top left.

## 5. Payments

1. **Payments**: the recorded invoice is listed (the batch payment file comes later).
2. Tick it, **Pay Selected…**, type the payment number (15…), **Confirm Paid**.
3. You should see: "1 invoice paid and moved to Paid Invoices", with **Undo**; the PDF in
   `Paid Invoices` with both SAP numbers stamped.

## 6. Statuses by hand, History, Reminders

1. **Invoices**: every invoice with its status. Right-click a row (or its menu): **Mark Ready to
   Record**, **Mark Paid** and so on; tick **Move the PDF Too** to move it to the matching
   folder. History shows it as **Set by hand** with your name; Undo puts it back.
2. Open any invoice → **History**: every step with who and when.
3. **Reminders**: who would be reminded and the draft email (nothing is sent; drafts only).

## If something looks wrong

Note the step and what you saw; a screenshot helps. Every screen updates by itself after a
change; if one does not, that is a bug to report.
