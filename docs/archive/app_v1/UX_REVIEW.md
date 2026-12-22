# UX review: every page (December 1, 2026)

For Arko's point 4 (Decisions 54): is AP a good helper for an AP clerk who has it open all day?
Looked at on the real page and the real Python (the e2e harness), at 1920×1080 and 2560×1440,
light and dark, with a sample-filled demo folder walked through (one invoice of each status), Help
→ Show Demo Data (60 made-up invoices), an empty demo folder and no folder at all. 251 screenshots;
no page or console errors anywhere. Orion's checker: 0 errors on AP's own files at desktop sizes
(1 on a 390 px phone width, Payments' "Pay Selected" wrapping, which AP does not target).

The question for each page: **is the next step obvious, in plain words, with one filled button?**

## Ranked fixes

Ranked by how much each one gets in the way of daily work. **Size:** S = an hour or two, M = half a
day, L = a day or more.

| # | Page | Problem | Fix proposed | Size |
|---|---|---|---|---|
| 1 | Invoices | A click on a row opens the invoice at once (Orion follows the row's link); the table is lost each time. | The side-view drafts (separate message): click selects, the panel shows details, copy boxes and the PDF; Enter or double-click opens the page. | L |
| 2 | Everywhere | Three date formats: `11/25/2026` (lists, copy boxes), `2026-11-28` (invoice page), `Nov 30, 2026` (Inbox form). | One format everywhere, MM/DD/YYYY as the tracker and SAP use; the date fields show it too. | S |
| 3 | Status bar | "Not Imported", "Editing: Not Set Up", "No Checkpoint Yet" never change (two are fixed text in `index.html`). They read as faults. | Show only what is true and useful: the folder, the invoice count, the SAP exports' date (amber when not today). Hide editing and checkpoint until those features exist; "Not Imported" only in real mode. | S |
| 4 | Record Invoice | At 1080 the SAP Document # box and **Confirm Recorded** are below the fold, and the "Copied …" message covers the field. | Keep the SAP Document box fixed at the foot of the side pane (as §5.4 already says); show the copy message above it or in the box itself ("Copied"). | M |
| 5 | Invoice page | No filled button, so no next step: Match, Record in SAP and More are all text links, and Open in Acrobat is the only tinted one (and is there twice, in the header and in the viewer bar). | One filled button that follows the status: Pending → **Match**, Ready → **Record in SAP**, Recorded → **Mark Paid…**, Paid → none. Keep Acrobat only in the viewer bar. | S |
| 6 | Inbox | **Add Invoice** floats over the last fields (Requestor, Coding) at 1080; they are cut until scrolled. | A fixed footer under the form holding Add Invoice, with the form scrolling above it. | S |
| 7 | Sidebar | The Inbox Files list wraps each email subject to 3–5 lines, pushing everything down on every page, and repeats what the Inbox shows. | Show the Inbox Files only on the Inbox; elsewhere a count on the nav item ("Inbox 5"). Counts on Record in SAP and Payments too, so the day's work is visible from any page. | M |
| 8 | Overview | Shows numbers but not what to do; "Needs Attention: Nothing needs attention" while 5 emails wait and 1 invoice is Ready. Tiles are not clickable. | A "Today" card first: "5 emails to add · 1 to record · 1 to pay · 1 waiting on a GR", each a link; the tiles open Invoices filtered to them. One filled button: the biggest pile ("Open Inbox"). | M |
| 9 | Empty and no-folder states | "Run the tracker import (see docs/STATUS.md)", "Couldn't Read the Reminders: There is no database yet", "No Database Yet": developer words, and an error tone for a plain empty state. Disabled filled buttons sit on empty pages. | One welcome state when nothing is set up: "Set Up a Demo Folder…" (filled) or "Choose Your AP Folders…". Empty pages say what fills them and link there; no disabled filled buttons. | M |
| 10 | Invoice page | Title twice ("… Inv. BC-2202" in the back bar and "… · Inv. BC-2202" below it), same on Match and Record Invoice. | Keep the big title only; the back bar shows "‹ Invoices". | S |
| 11 | Invoices | Invoice No. is clipped ("SL-2026-11(") at both sizes; Vendor and Requestor wrap to 2–3 lines at 1080. | Wider first widths for Invoice No.; one line with an ellipsis and the full text on hover. | S |
| 12 | Invoice page | Tax, GST and QST all shown (as 0.00) for a US invoice; GR variance note and "they are shown here, not typed" notes read like documentation. | GST/QST only for CAD; a short help line only where a field cannot be typed. | S |
| 13 | Copy boxes | Arko wants quick copying from any selected invoice. Today they exist only on Record Invoice. | In the Invoices side panel (drafts) and on the invoice page's Details tab top (Invoice No., Date, Amount, Vendor, Vendor ID, PO, SAP numbers). Not on Overview or lists. | S |
| 14 | Keyboard | 31 Tabs to reach the Invoices table, 20 to reach the Inbox's buttons: the window chrome and every sidebar item come first. | A "Skip to Content" first stop, and focus put in the page (the table, the form) when a view opens; Ctrl+1…7 already work. | S |
| 15 | Metrics | One centred column with ~600 px empty each side at 1440; 4,100 px of scrolling at 1080; axis ticks like 0.3, 0.5 on a count. | A two-column grid of cards at wide sizes; whole-number ticks for counts. | M |
| 16 | Payments | Two filled buttons while the pay panel is open (Pay Selected… and Confirm Paid); "Pending Match" plus a long demo sentence on every row. | Pay Selected… turns tonal while the panel is open; in a demo folder, one line above the table instead of the chip on each row. | S |
| 17 | Command palette | Cut off at the bottom at 1080 (the Help group is hidden until you scroll). | Limit its height to the window and scroll inside it. Orion's: report to the s4-orion session if it is Orion's. | S |
| 18 | Small wording | "1 flags on 2 invoices"; snackbar "… moved to Done  Undo  Done" (two "Done"); Settings → About shows "Window (pywebview)", "PDF Library (PyMuPDF)", "Python"; SAP Data's "Last Load" shows 0 open invoices after later changes. | Plurals; the snackbar's close as an ✕; About in plain words ("Built with …" under a Details expand); Last Load says "at that load". | S |

## Page by page

**Overview.** Works: four clear tiles, ages, flags, oldest not recorded, the SAP exports' dates.
Confusing: it reports, it does not lead; nothing links anywhere except Open SAP Data. Fix 8.

**Inbox (email, PDF, intake form).** Works well: the email shows as an email; attachment tabs; the
Invoice / Statement / Other choice; suggestions marked **Suggested**; one filled **Add Invoice**
with its shortcut; Undo in the message; "Match Now" after adding. Confusing: Add Invoice covers
fields (6); the "0 of 1 handled… no file is written…" line is dense; the email list lives in the
sidebar rather than in the page (7); Previous/Next and Not an Invoice sit far from the form.

**Invoices.** Works: views (Open, Ready to Record, Awaiting Payment, Over 30 Days, Paid This Month),
search, filters, status as a word with the flag under it, right-click menu, arrow keys and the
inspector. Confusing: a click leaves the list (1); the inspector is narrow and says only "A PDF is
filed" (1); Invoice No. clipped (11).

**The invoice page.** Works: PDF beside the details, every field editable in place with Undo,
History. Confusing: no filled next step (5); title twice (10); ISO dates (2); fields that do not
apply (12); the page is long, and Coding, SAP and Follow-Up sit below the fold at 1080.
Suggested later: group the details into Invoice · Coding · SAP sections in an `.s4-tabs`-free
accordion so the top screenful holds what a clerk checks.

**Match.** Works: the answer (**Covers**) is shown in words with the numbers; one filled **Use This
Match**; Undo Last Pick. Confusing: the explanation paragraph is long; the tolerance shows four
decimals ("within 2.0775"); the right pane scrolls 1,300 px at 1080. Fix: one line of help with
a "How AP Decides" expand; money to cents.

**Record in SAP and Record Invoice.** Works: one filled **Record Oldest**; copy boxes in SAP's order
with "Next"; Skip to Next; after Confirm it moves to the next invoice. Confusing: the confirm box
below the fold (4); copied boxes turn full accent red, which reads as a warning; quieter is a tick
and a tinted box.

**Payments.** Works: Awaiting Payment / Paid Recently; the pay panel says what will happen; Undo.
Confusing: two filled buttons (16); Load Payment File… shown disabled with "comes later" (fine for
the demo, hide in real use until built).

**Reminders.** Works: test mode is clear ("Every email is addressed to you only"); the draft email
preview. Confusing: at 1080 the person list is mostly empty space and the preview runs below the
fold; "Test | Draft | Send" with **Save Test Drafts** and **Confirm Sent** needs one line saying
what each does.

**Metrics.** Works: periods, Export to Excel per card. Confusing: layout (15); many empty cards in a
demo ("Nothing to show for this range"): collapse them into one line.

**SAP Data.** Works: what is in the folder, its age, one filled **Load Today's Exports**. Confusing:
"Not There" pill breaks onto two lines; Last Load numbers go stale (18); "Couldn't Read SAP Data
… Check Settings" has no button to Settings.

**Settings.** Works: search, sections. Confusing: About's developer names (18); Folders shows a
disabled "Create Missing Folders" with no reason.

**Menus, palette, status bar.** Menus are complete and match the commands; shortcuts shown.
The palette is cut off at 1080 (17). The status bar: 3.

## Consistency across screens

- One filled button per area holds on Inbox, Match, Record, SAP Data, Metrics; it fails on the
  invoice page (none) and Payments (two while paying), and the red **New Invoice** in the sidebar
  is a second filled button on every page. Keep it, but tonal, since it is not the page's step.
- Titles: list pages have one title; sub-pages have two (10).
- Dates (2) and money (already the same everywhere: `$2,480.00`, credits in brackets) are the two
  formats a clerk compares with SAP; dates must match too.
- Dark theme: same layout, status pills readable; nothing found that differs from light.
- 1440: everything gains room except Metrics (15); the Invoices drafts use the room best (the
  PDF beside the list).
