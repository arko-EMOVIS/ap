# Status

Start here. The documents of the first app and the agent before it were deleted on 24 December 2026
(Arko's OK); git history has them, up to commit `6a43a72`.

## Now (December 25, 2026)

- **Arko starts using AP for real on Monday, December 28, 2026.** The released AP Beta is the redesigned app from the merge of PR 113
  on. Never tried: real PDFs and Acrobat, real payment lines, several emails in Outlook, two screens with different scaling.
- **Move PDF (Arko, December 24, 2026), replaces 7B:** File Issues moves a misplaced PDF to the folder the tracker says, one or all
  the certain ones, with Undo in the list and in History (`src/ap/moving.py`, hard rule 1 changed for it). Claude's readings, not
  confirmed: a PDF is not in "all" when it carries a SAP number and the tracker says Pending, a payment number and the tracker says
  Recorded, no number and the tracker says Paid, or when two invoices use it, its name differs from the
  tracker, it looks partly paid, or only its vendor folder looks odd. Two PDFs of one invoice in wrong folders are never moved. The
  independent review found eight faults, no lost PDF among them; all are fixed with tests. Open: moving without a click.
- **Rename PDF (Arko, December 25, 2026):** File Issues gives a misnamed PDF the tracker's File Name, one at a time, only on a click, with
  Undo in the list and in History (`src/ap/renaming.py`, hard rule 1 changed for it). The tracker is read again at the click. Refused:
  two invoices or two PDFs that fit, an invoice twice in the tracker, a taken name, a blank File Name or one without the invoice's
  number, a name Windows does not take (AP never cleans it), an old path
  too long for Undo. The independent review found six faults (a File Name for another number, a loosely named second PDF, a moved PDF
  offered back, dates typed as text among them); all are fixed with tests. Claude's readings, not confirmed: an invoice marked N/A counts as "twice";
  a File Name that differs from its own Invoice Date or Amount, another vendor in the old name, or a SAP number the tracker does not
  know yet shows a warning, and Rename PDF still works. Not tried on real Windows, Acrobat or OneDrive.
- **GST and QST check (Arko, December 25, 2026):** AP reads the PDFs of 1320's CAD invoices and says which GST and QST are missing or
  differ in the tracker. The rules are in `docs/PLAN.md`, "GST and QST"; **the `ap-matching` skill still needs the same ones**.
  Claude's readings, not confirmed: recorded invoices are a folded list in File Issues; the newest 3 recorded invoices teach what a vendor
  charges, and the majority decides; when the PDF's total is not the tracker's amount, the taxes are only a suggestion; HST is suggested
  under GST; these items do not wait for Claude's morning run. Not tried: real vendors' PDFs, OneDrive cloud-only files, Go to Cell
  on GST and QST in real Excel. A payments page test failed once in a busy run and then passed 19 times; the cause is not known. Two
  reloads at once can no longer show the older answer, which may or may not have been it.
- **Credit memos are written "[Vendor] Cr. [number]"** in SAP from now on (Arko, December 24, 2026). AP reads both, and a file
  name may say either.
- **The daily run writes only the app's files** (Arko, December 24, 2026: "completely replace the AP matching spreadsheet. But keep it
  as a manual export option"). It starts from the last `ap-results.json`; on the made-up company that gave the same answers as starting from the
  workbook. Two ways to a spreadsheet: *Export to Excel*, *All Screens* in AP (`AP Review.xlsx`), or asking Claude for the AP Matching
  spreadsheet. Marks belong in the app: Claude no longer reads those typed in the workbook.

- **The settings file, AP's side is built** (Arko, December 25, 2026): Settings, Matching writes `ap-settings.json`, `docs/SETTINGS.md`
  (`src/ap/match_settings.py`, `ui/app/matching.js`). With the file AP makes itself, the engine's whole result is the same as before on the
  made-up company. The independent review found faults in notes, broken or missing files and slow answers on the page; all fixed with tests.
  **A note about a PO or PR also stops the suggestion** (confirmed by Arko, December 25, 2026). Still to do: the skill (`--settings`) and the daily task's text. Until then a change counts in AP,
  not in Claude's run. Not tried: real data, Windows. Arko has not seen the screen or how a note looks on an invoice.
  A second review found faults too, all fixed with tests: an invoice whose PO has a note is never ready without a valid number, and only a person
  writes the settings file. An older or differing file is a question for the person (*Restore This Copy*, *Use the File*); Arko has not seen it.
  Claude's readings, not confirmed:
  - The note stops the number also when it is printed on the invoice or a person confirmed it before, and nothing takes its place. It
    changes nothing on an invoice that has the number in the tracker, or for the PO of a cloud account.
  - The PO age limit does not change the 180 days of invoices that tell a vendor's usual PO.
  - The limits: tolerance 0 to 5% and at most 500, PO age 30 to 1,095 days, a note up to 300 characters.
  - A closed project may not cover a replacement project, and an account has one owner.
  - "Claude's last run used other settings" is said only for what can change an answer.
  - Notes are not in emails or Excel exports, nor on File Issues, Invoice Filing and Metrics.
- **Badly typed tracker cells (December 25, 2026):** what AP cannot read makes no sure change, and AP says so. The made-up company gives
  the same answers as before. Claude's readings, not confirmed:
  - An invoice on a PO that AP cannot read (amount, GST or QST, company) or that has another currency or company than the PO makes the
    other invoices' GR = Yes a suggestion, unless the GR names them. One of another vendor does so only when the GR is not the exact amount.
  - GST or QST typed as text is the number when it can mean only one: "$200.00", "(50.00)", "500.00-", "1 234,50", "1.234,56", or with the
    code of the line's own currency. A dash, "N/A", "none" or "0%" is no tax. Any other text ("1.234", "5%") is not read, and the invoice
    is not matched. An Amount typed as text is still never read.
  - The run stops without a column for GST, QST, Currency, Invoice Date, Date Recorded or Payment Date, and when a heading AP uses is
    there twice. Notes, Tax, GL, WBS/Cost Center or Last Update twice is a warning, and AP reads the first. A tracker with neither GST nor QST works when all its invoices are in USD and no heading looks like one of them. Another missing heading is only a warning.
  - A company other than 1279, 1280, 1320 or 1391 is never guessed: "US 1391" is on Today and File Issues to correct.
  - A Status that is none of the tracker's own is named to correct, and its row is not matched. "pending" is Pending.
  - A row with no invoice number, vendor, date or requestor is a total or a prefilled row, not an invoice. One with a PO still keeps that PO unsure.
  - Reminders: an invoice AP cannot read, or in another currency than its PO, starts unticked; one of 0.00 is never asked a GR for.
  - Requisition to Procurement and Minor Purchasing with the same rows: neither is used, and AP keeps its last result.
  - An amount typed as text in an SAP export is the number when that is certain. Any other text in it, on a line AP reads, refuses the
    export by name; a blank one is 0 as before.
  - A row with a Date Recorded whose amount AP cannot read may be a credit memo, unless its amount is plainly above 0: nothing on its PO
    is sure, and Today names it when an invoice waits there. Its age does not matter: a GR it did not reverse is still open.
  - Stray, doubled and non-breaking spaces in a heading do not matter (`src/ap/headings.py`), in the tracker, the exports and Go to Cell.
  The daily run's script needs the same rules (all but the Reminders ones).

- **Vendor Setup (Arko, December 25, 2026): "another status I want to include as it's important".** No steps: "just its own little table in the
  reminder emails". An invoice that is not recorded, with that Status or a blank Vendor ID, has the stage Vendor Setup and is never ready.
  Claude's readings, not confirmed:
  - The Requestor is asked, once for the whole invoice, also on a shared one. Its PO and GR are asked for once the vendor is set up.
  - A blank Vendor ID always counts, also on an employee expense and with PR/PO N/A.
  - With a Date Recorded it is never Vendor Setup, also a credit memo. That Status with a Date Recorded counts as Recorded; a blank
    Vendor ID with one keeps its Status. Paid without a Date Recorded is not recorded. A credit memo is not asked about.
  - One that would be Ready to Record but for its vendor (a PR or PO and GR = Yes, or PR/PO N/A) keeps its GR and its place as a Ready to
    Record one does. It is never shown as ready.
  - Marks and reminder choices made while the ID was blank count for the invoice once it has an ID, when one row has that invoice number and
    the vendor name kept with them is the row's. The newer one counts. Nothing stored is moved: this is only when it is read, and Undo
    changes only its own entry (`src/ap/blank_id.py`). Metrics: one that came without a PO stays so, or is not known.
  - Known: two vendors without an ID that use the same invoice number share their marks until one has an ID.
  - A missing GST or QST still shows in Today for one of these.
  - Its GR = Yes can still be a sure change when the PO number and the vendor name agree. It then stays in Vendor Setup.
  - An invoice for a later month, or one whose amount AP cannot read, starts unticked here too.
  Arko approved the email's Vendor Setup table and its sentence (December 25, 2026). The daily run's script has the same rules.

- **Screens AP must work on** (Arko, December 25, 2026): a 14-inch laptop at 1920 x 1200, a 1080p monitor and sometimes a 1440p one. Windows normally
  sets 150% on the laptop (1280 x 752 for AP above the taskbar), some 125% (1536 x 912): `tests/e2e/test_scaling.py` checks every view at all of them.
- **New Invoices and Accrual are agreed** (Arko, December 25, 2026): `docs/NEW_INVOICES.md` and `docs/ACCRUAL.md` hold the answers. Payments
  due and vendor statements are dropped. Of Accrual, pieces 1 to 6
  are built (the screen, choices with Undo, copy and Excel; no GL exports). Arko has to approve its new file `ap-accrual.json` (hard rule 2) and the
  look; the readings to confirm are at the end of `docs/ACCRUAL.md`, and the independent review found 8 faults, fixed with tests (`tests/services/test_accrual_review.py`). New Invoices: reading emails and PDFs, matching, Save, Undo, the
  screen and Copy Row are built (state and open points in its document), and never used on real emails or pasted into real Excel.
- **Third exception to hard rule 1** (Arko approved it on December 25, 2026): on a person's click, AP saves a copy of an invoice PDF from the email folder in
  that company's Not Recorded folder, under the tracker's File Name. It never replaces a file, the email stays as it is, and Undo moves the copy into AP's data
  folder (`Removed Copies`) instead of deleting it. Also approved: AP writes `ap-new-invoices.json` in the data folder.
- **GST and QST on 1320 invoices in CAD** (Arko, December 25, 2026): AP and the daily run check for a tax that is missing in the tracker. At first use AP
  reviews all vendors with 1320 invoices in CAD and reads their PDFs. Accruals for 1320 include GST and QST.
- **Passthrough** (Arko, December 25, 2026): the client-invoice skill stays its own skill and AP only reads the file it leaves; the skill keeps saving bills in the
  client folder. The contract is `docs/PASSTHROUGH.md`, not built. Passthrough invoices of another project are kept in another tracker of Arko's
  (tenant improvement reimbursements), so AP does not call them a mistake.
- **Two workbooks** (Arko, December 25, 2026): a redesigned Accounts Payable workbook that only Arko types in (AP and the daily run only read it), and
  AP Matching as a backup made on request. **Update Cell** is wanted only if it is like typing: Excel's own Undo keeps working and the workbook
  gets no macro. Pull request 116 writes through Excel's automation, which empties Undo, so it must not be merged as it is.
- **A tracker or folder missing for a moment** (Excel closing, OneDrive replacing it) no longer ends in "Incorrect Folder": AP says what is
  missing and offers Try Again. Two Orion faults are worked around in `ui/app/kit.js` (issues 58 and 59).
- **Go to Cell clears a filter that hides the row** (Arko, December 25, 2026: "integrated into the go to the cell button"). Only that
  table's filter, only when it hides the row, and AP says so. Not tried with real Excel. The change may reach others who have the
  tracker open, and Excel may forget its own Undo steps.
- **Reading invoices stays as it is** (Arko, December 25, 2026): the daily run opens a PDF only when SAP does not settle the match. No
  wider reading or OCR. The `ap-matching` skill now has a second agent check new changes against SAP before saving (on 14
  test lines it accepted none of the 7 wrong ones).

### Before that (December 23, 2026)

The helper app is on `main`: engine, services, six screens, the made-up company, and AP Beta (one file, remade on every
merge). Arko did a dry run with the real files; the app and the `ap-matching` skill agreed on every change.

- **Done since:** Shared Invoices as one tracking table, the Marked Wrong list with Put Back, window faults, and the
  faults from two more testers (screens; marks, files and refresh).
- **Then came:** Reminders (list, one person, directory, Outlook, import from the reminder workbook), line reassignment,
  the credit memo rule (issue 107), and small faults (an unreadable amount is named; a full disk or odd results file is
  said plainly; Next Step stays in a narrow window; Undo works while a mark is being saved). Each had its independent
  review, and the fixes for a possible wrong GR = Yes had a second look.
- **For Arko to confirm, nothing waits on it:** the credit memo rule (60) and the line reassignment rules listed as not
  confirmed in `docs/REMINDERS.md`.
- **Tried by Arko on Windows:** Go to Cell (also with filters and sorting), the title bar double-click, and Reminders with
  Outlook. After that try: the list never moves when something is unticked, the tracker comes first in Reminders (a bar
  and a question), and the window itself cannot scroll.
- **Not proven yet:** on real Windows, the Excel export and OneDrive files that are only in the cloud.

### The redesign round (December 23, 2026)

Arko tried AP Beta 148 and is not happy with how it looks and works. Agreed: pictures first, Arko corrects them, then
one build. Until then no long test rounds.

- **Title bar:** the window is an ordinary Windows window now, and Windows gives its title bar to the page
  (`src/ap/app/nativeframe.py`), so dragging, snapping and double-click are Windows' own. The window buttons are Orion's.
  The test with a real mouse (`tests/platform/test_native_window.py`) has not run yet: GitHub's Actions minutes for
  December are used up. Under Wine the page does reach the top edge. Arko has not tried it yet.
- **While the minutes are used up:** `packaging/portable_folder.py` packs AP for Windows on any computer, as a zip with
  `Open AP.bat`. It proves nothing on Windows by itself, so nothing merges on it alone.
- **Design questions** go to Arko in the chat, with one picture per option, named "Option 1A - …". No quiz page.
- **Chosen by Arko on December 23, 2026:** `docs/REDESIGN.md`, with the contract for the build. The build is on the branch `claude/zen-meitner-b4a709`.
- **SAP Numbers, built and reviewed twice:** paste the lines from SAP; AP stamps the invoice PDFs and moves them, as the
  `apply-sap-number` skill does, with Undo (`src/ap/sap_lines.py`, `sap_numbers.py`, `fillsign.py`, `stamping.py`,
  `io/invoice_pdfs.py`, `ui/app/sap.js`). Arko approved changing hard rules 1 and 4 for it on December 23, 2026. Never used on
  real Windows or real PDFs. The first file-safety review (December 23, 2026) found no way to harm a PDF, but doubtful payments
  that were ticked from the start; those are now a tick or refused. The second review, of the fixes, found two
  more (a recorded line for another company's PDF; a PDF somebody changed meanwhile blocked Undo), fixed with tests. With
  amounts made to collide on purpose, the second review still found about 1 in 200 ticked payments wrong: the preview stays the check. Left as it is: a stamp that is filled in is not checked for clear space. Claude's readings, not confirmed: a doubt (other vendor or date, number not on the PDF, partly
  paid, a guessed vendor folder, a payment date a few days off, another amount, a digital signature) starts without a tick; a PDF AP filed is not listed as
  misplaced for 7 days, so the tracker can catch up; other names of a vendor's folder go in Settings, Matching.
- **Scheduled run:** Arko asked for task instructions that use the test version of the skill. That one run writes both
  `AP Matching.xlsx` and the app's `ap-results.json`, so the older task is paused while it runs.
- **The zip did not open on Arko's computer (December 23, 2026):** Windows marks a downloaded zip's files and .NET then refuses
  pythonnet's DLL. `portable_folder.py` now adds `pythonw.exe.config` with `loadFromRemoteSources`; Arko also ticks Unblock on
  the zip. It opened with AP Test 3.
- **First try of the redesign (December 23, 2026):** `today.css` did not load once on Arko's computer (cause unknown), so the page
  now asks again for a file that did not arrive and says so in `ap.log`. Fixed too: after an invoice with two changes, Done and
  its key were dead for a second, longer when pressed again; Help and the last PDF button in a small window.
- **The company's GitHub (December 23, 2026):** Arko said not to worry about it. Nothing was copied; the work stays here.
- **GitHub Actions run only when asked (December 23, 2026):** label `windows` or `try-app` on the PR, and pushes to `main`.
- **Export:** saves "Today.xlsx" and so on in the folder its window shows, and replaces its own earlier file. Claude's reading, not
  confirmed: a file AP did not make, or one whose values someone changed since, is never replaced; AP asks for another name.
- **Metrics:** SAP does not say when a PO was made, so AP writes down each day what it sees (`ap-progress.json`): "PO Before the
  Invoice" and "Days to a PO" count from the first day on. After an independent review, what is not proven counts for nobody:
  an invoice first seen over 7 days after it came, days AP was not opened, days with old SAP exports, a PO to confirm or too
  small. Claude's readings, not confirmed: people are ordered by invoices with no PO now, then no GR, then the oldest; a PR
  counts as "before the invoice"; credit memos are left out of People; red is over 30 days, or under 50%.
- **Two payments for one invoice** (Arko, December 25, 2026: "You can work on it all"): in Invoice Filing an invoice can be selected
  for a second payment when both are for nothing else and together no more than it; else a tick moves it, as before. Both numbers go on its PDF, and it is paid on the last one's day. Two payments
  that together equal one invoice are offered, never selected. An invoice that was filed with its first payment on another day is
  blocked, with the reason.
- **Updates** (Arko, December 25, 2026: "make this app auto updating even on a private repo, we can use a private key"): the portable
  exe looks at the "beta" release 15 seconds after it opens and every 4 hours, downloads a newer one, compares its SHA-256 with
  GitHub's, runs its self-test, and puts it in place when AP closes (*Restart to Update* does it at once). The key is a fine-grained
  GitHub token, *Contents: Read-only* on this repo alone; Windows Credential Manager keeps it. It never goes in the exe or the repo.
  Not proven: Arko's company network and antivirus. A version that cannot open gives its place back to the
  one before it. One that opens but shows an empty window does not: the previous exe is then beside it, ending in `.old`. A `try-app`
  build never updates itself.
- **Wider scope** (Arko, December 25, 2026): "make this app all-inclusive for the whole AP process, aside from the spreadsheet". The
  hard rules stay. What comes next is agreed with Arko first.
- **Reminder email** (Arko, December 25, 2026): the wording stays; no overview table, and never "Days Waiting". Pending Approval lists
  each PR or PO once with its invoices; the GR section is called Goods Receipts and keeps the invoice's own columns.
- **Reminders, a later month** (Arko, December 25, 2026): an invoice for a month that has not started is unticked by default.
  Claude's reading, not confirmed: the description counts too ("January rent"), and so do invoices that still need a PO.
- **Reminders, Claude's readings, not confirmed:** an invoice that needs a tracker change first starts unticked, and ticking a person
  leaves it so; the "already opened" note replaces the days between reminders; "Put Back the Original Text" keeps the signature.
- **Built and joined, tried by nobody on Windows yet (December 23, 2026):** every screen, reviewed once, the review's faults fixed.
  Arko has the Windows zip. To try first: drag the title bar to the top, text size, Export while the file is open in Excel,
  several reminder emails at once in Outlook. The Windows tests passed the same day (dragging, maximizing, snapping, stamping
  made-up PDFs, closing) and made AP-Beta.exe from `6a43a72`, then again from `a872497`; merge when Arko's own try of it is good. The title bar code
  had its independent review the same day. Fixed: window buttons cut off with large text, the wrong start size on a scaled
  screen, AP staying open unseen after closing, no way to move or close a window whose page did not come up, and marks that
  waited for each other. Then, December 24: the top edge resizes the window (a Windows test drags it), a CC or contact box
  is kept when AP closes while it is typed in, and small layout fixes on every screen. Left as it is: no Snap menu over
  Maximize (Win+Z and Win+arrows work), and text a little soft on a second monitor with another scaling.
- **Record in SAP, built (December 24, 2026), option 1A:** the list, the PDF, and numbered copy boxes. Arko's words: the order is
  company, invoice date, number, amount, currency, description ("[Vendor Name] Inv. [Invoice #]"), then PO(s), then GL and cost
  center or WBS, each if there is one; batches by company, then with or without a PO, "as those are entered using different
  t-codes"; after a batch the SAP lines are pasted and AP stamps and moves. Several GLs or cost centers are written with slashes
  in the tracker, "and it's always one or the other for cost center or WBS, unless it's multiple". Posting stays with the person
  (rule 4). "Recorded" is an act in the history, not a mark, so the daily run and the skill see nothing new.
  Claude's readings, not confirmed: an invoice with a PO and a GL goes under With PO; as many GLs as cost centers go line by
  line (GL 1, its cost center, GL 2, ...); tax is said under the vendor's name and has no box; a credit memo's amount is copied without
  the minus; Date Recorded for the tracker is the day Recorded was pressed.
  Arko, trying it (December 24, 2026): groups by company, with a PO, then without; inside a group by vendor name, invoice date, invoice
  number. More of their notes to come; one new exe for all of them.
  An independent review the same day found nine faults, all fixed with a test each: "Recorded" now knows the invoice by its number,
  vendor, amount, date and PDF name, not by its place among repeats; a blank currency or unreadable amount gives no box; a stamp counts
  for the invoice the pasted line names, not the one that names the PDF; a PDF past Pending is warned about; *Not Recorded* also
  works after the stamp (the PDF keeps it). Not covered: a PDF still in Pending that already carries a SAP number is not noticed.
- **Payments, one workflow, professional names (December 24, 2026), built; names chosen by Arko: Invoice Filing, with File Issues as a tab in it; the button is "File 3 Invoices":**
  1. Invoice Filing (was SAP Numbers) has one box. Pasted 5500 lines are recorded invoices, 1500 lines are payments; when both are
     pasted the invoices come first. For payments the person picks the company and ticks the invoices each payment covers. AP selects
     only what matches to the cent in one way; the person's own selection is stamped as it is, with "Short" or "Over" beside it.
  2. Recorded or paid in the app: the invoice stays listed under Update Tracker until the tracker has the date.
  3. Every action can be taken back from its own row (Record in SAP, Invoice Filing, the invoice's page, History), whatever came after it. A PDF's own stamps come off newest first: the payment, then the SAP number.
  4. Record in SAP: an invoice with a PO shows the PO's coding from SAP, never the tracker's; the list has an order menu.
  5. No casual wording in the app ("please don't literally take my words"), and requests are fitted into what is there.
  6. Interface review (Arko: a copy box for a folder "makes zero sense", the app "needs a serious UI review"): every element must have a use for
     the person looking at it. File Issues opens folders instead of copying them; a fact is said once on a screen (no GR, no email
     address, update the tracker first); a PO bar is drawn only when it has parts to compare.
  7. The independent review of payments found nine faults, no lost PDF among them; all are fixed with tests. A suggestion that AP cannot file, or
     that is not the only answer, is offered and never selected.
  Confirmed by Arko (December 24, 2026): Date Recorded is the day Mark as Recorded was pressed; red in Metrics is over 30 days or
  under 50%; an invoice SAP is ahead of the tracker on starts unselected in Reminders. Reversed payments will not be pasted, so
  the sign of a payment is ignored.
  Claude's readings, not confirmed: a payment lists invoices whose tracker payment date is empty or within 7 days; a similar vendor name with the exact amount is selected; 10% withheld is offered, not selected.
- **AP suggests, the person can always select something else (Arko, December 24, 2026), a principle for the whole app:** "we need to be
  able to handle exceptions and allow some level of letting the user select stuff that doesn't fit the exact criteria. Like more
  suggestions picked by default but still able to select other items." One picker (`ui/app/elements/picker.js`) for all of it:
  1. Invoice Filing: any tracker invoice for a payment (*Find Invoice*), any PDF in Pending or Recorded for a number AP cannot place
     (*Select PDF*, *Change PDF*), any existing vendor folder (*Select Folder*). A line with only a SAP number is accepted. What does not fit is
     said beside it. Hard stops stay: another number already on the PDF, one PDF for two numbers, a file of that name in the folder.
  2. Record in SAP: *Add Invoice* (also *Record in SAP* on an invoice's page) for any open invoice, with a warning when the tracker does not have it
     as Ready to Record. An added one stays until AP closes; one marked as recorded stays like any other.
  3. Reminders: *Assign Person* on what Needs Review; kept in `ap-reminders.json` (`assigned`), with *Unassign* there and in History.
  4. A credit memo in Record in SAP says "Record as a Credit Memo"; its amount is copied without the minus sign.
  5. "Wrong" is **Dismiss** in the app ("gentler word"), key X (W still works). The stored mark and the workbook of the skill still say Wrong.
  An independent review (December 24, 2026) found six faults, no lost PDF among them; all fixed with tests: a selected PDF whose name the tracker has
  on another invoice is said; a selected PDF is still known after it is filed, and its number goes on no second PDF; an invoice moved to another
  payment stays there; assigning a person never overrides a warning that comes later, and Undo leaves the ticks as they were.
  A second review, of those fixes, found nine more, all fixed: a SAP number AP put on one PDF is refused on another also when AP picks the PDF;
  when the first PDF was renamed, deleted or cannot be read, that is said and the row starts without a tick. Only numbers AP itself put on
  are compared: one added in Acrobat on another PDF is not noticed.
  Claude's reading, not confirmed: the description copied for a credit memo is still "Vendor Inv. Number".
- **Arko's notes from trying Record in SAP and SAP Numbers, built (December 24, 2026):**
  1. Record in SAP has plain copy boxes: "no need, just having the copy boxes there is enough". Claude's reading, not confirmed: the
     numbers, the lasting copied marks and Enter copying the next box went too; a box only flashes when copied.
  2. With a PO: "Coding on the PO", the GL and the WBS or cost center of its lines from the Purchase Order list, for manual
     adjustments. Lines with the same coding are shown once; a note says when the tracker's GL, WBS or cost center is not on the PO.
     The tracker's own boxes stay "just in case". A number with a dash is a WBS, any other a cost center.
  3. CAD invoices of 1320 with GST or QST in the tracker, with or without a PO: each with its GL and amount to copy. The GLs are
     in Settings, Matching, not in git.
  4. Without a PO the second box is the Vendor ID; Record in SAP warns when the tracker has none.
  5. The list: vendor and amount, then the invoice number as easy to read, with the date small beside it. No days.
  6. SAP Numbers: a 1280 payment 10% less than the invoice (withheld) is matched, always without a tick ("yes indeed").
  7. SAP Numbers: the skill's vendor folder names are in Settings, Matching, not in git.
  8. SAP Numbers: a person can pick the stamp's spot on page 1 and make it white. AP now says before Stamp is pressed when it finds no
     clear space. Claude's readings, not confirmed: white goes with a spot the person picked; a stamp that is filled in later keeps
     its place and color; a stamp nobody could see (white on white) is refused; AP does not stop a spot that covers text.
  An independent review the same day found nine faults, none that harms a PDF, all fixed with a test each or by hand: turned pages showed
  unturned in the viewer (so a spot landed elsewhere), a person's untick was lost after a spot change, and pages that are turned and
  cropped could not be stamped. Every stamp is now tried during the look, with its later payment number too.
  To do in the skills next time they change: `ap-matching` does not know `left_typed` in `ap-marks.json`; `apply-sap-number` writes a
  white stamp again in black when it fills it in.
- **Acting on an item, Claude's readings, not confirmed:** several possible POs for one cell are separate items, marked one by one; D marks
  every change on the invoice and W lets the person pick; when a refresh takes the open item away, keys and Done wait a moment;
  a PO with more invoiced than received stays under Not Enough, but AP does not ask for another PO.
- **Arko on the Windows zip (December 23, 2026):** "everything looks great honestly". Two asks, both built the same day:
  - Metrics: "I am more looking for charts and dashboard than sentences. Preferably metrics for things on one screen". One screen of
    charts now, no tabs; a name opens that person's page, with the sentences only in Copy Summary.
  - Purchase Orders: "maybe integrating months?" A PO shows its invoices by month, and how many more months it covers. SAP's exports
    name no service month, so a month is the month of the invoice's date. Claude's reading, not confirmed: "covers about N more
    months" is only said for a PO billed about monthly for about the same (within 20%, the newest month too), when every open
    invoice on it is taken off and fits, no month is missing, and a month with several bills is over. Others only show the months;
    a PO with an undated invoice shows none. An independent review found ten ways the first version misled; each has a test.
- **Later:** help with recording in SAP: Ready to Record rows with copy boxes beside the PDF.

## Decisions

Numbering carries on from the first app (1 to 55 were in the first app's status file, now only in git history; 55 is the pivot).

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
    - The joined two-tone shape is only for one value becoming another (the change card, a file's name in File Issues). Used as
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
    - The older documents with real amounts are out of the repo (24 December 2026).

60. **Who gets a GR that is not clearly for one invoice** (Arko, December 22, 2026; they left the first two to Claude).
    - The only invoice waiting on a PO, and a GR larger than it: a suggestion, not a sure Yes.
      On a monthly PO it stays sure when the GR is a whole number of months of that amount (Claude's reading, not
      confirmed; it touches no invoice today).
    - Credit memos that name no invoice (Arko, December 22, 2026): "usually a credit memo isn't associated with
      anything specific, I'd just say that if it's for like a recurring service we would use the same PO as the usual
      invoice. it's kind of hard to determine automatically". So for one with no PR or PO in its cell, AP suggests the
      PO of the vendor's usual invoice when that is a recurring service on one PO. Otherwise it suggests nothing and
      says that it cannot tell which PO it belongs to. It is never sure.
      Claude's reading, not confirmed: the usual invoices are the vendor's recorded and pending ones of the last 180
      days in the same company code; when one of them needs no PO, or has only a PR, there is no one PO. "Recurring"
      is the engine's own test for a monthly PO. A PO that is fully invoiced can still be suggested, as a credit memo
      needs no room.
    - A Yes that needs a credit memo which names no invoice: a suggestion. When the GR covers it without the credit, it
      stays sure.
      Claude's reading, not confirmed: such a credit memo goes with the invoice whose own GR equals it exactly less
      that memo (never a part of a bigger GR), or with all the invoices on the PO when they are exactly all of the GR
      less that memo. An invoice that has its own GR for all of it keeps that GR, so the memo goes with the one that
      the other GR fits. Without such a match it goes with the oldest invoice on a monthly PO. On another PO it lowers
      what no invoice needs, and AP says that it does not name its invoice. While it waits, only a Yes that is clear
      without it is sure: a GR that names the invoice and covers it, or whole GRs that equal it. A Partial, a Yes taken
      back, a Yes from a part of a bigger GR, and a Yes on a GR that a Ready to Record invoice needs too are
      suggestions.
      The same, after a second review (December 22, 2026). A Yes is sure only when it holds whichever invoice the memo
      is for, except when one GR equals the whole invoice: that one stays sure. A GR that fits one invoice
      exactly makes no other invoice sure. The memo gives its room back to the PO once, for every invoice on it. When
      AP picks an invoice for it, both rows say that it is AP's best guess and to check it. Reminders ask for the GR
      less the memo only when the memo names the invoice, and for the full amount when it is a guess.
      Recorded credit memos, after a third review (December 22, 2026). Claude's reading, not confirmed:
      - One with a Date Recorded counts as recorded, whatever its GR cell says. SAP's list has the ones from before the
        exports, so they give no room back and lower no invoice. The ones since the exports give their room back once.
        On the day of the exports itself nobody knows, so an answer that only fits with that room is a suggestion.
        When its GR is not Yes, its own row says so and asks to check it; AP changes nothing in it.
      - A recorded invoice has used what it is less its own recorded memos. A GR that names a waiting invoice is that
        invoice's: AP gives it to another one, or to a recorded one, only as a suggestion.
      - While a memo's GR is not reversed, the GR that it left on the PO is no proof for another invoice: a Yes or a
        Partial that needs it is a suggestion. Only GR posted before the memo was recorded, that names no waiting
        invoice, can be such GR. A memo left nothing when SAP shows the reversal, when the invoice's GR was posted less
        the credit, or when the invoice never had a GR. When what SAP has open is exactly the GR that no recorded invoice
        used, nothing was left either. So an old settled memo weakens nothing. A memo that names no invoice is never
        for an invoice dated after the memo was recorded.
      - A GR cell that already says Yes, with only GR that a memo may have left, stays Yes with the flag *GR may be from a
        credit memo*. The next step is to check in SAP that the GR is for this invoice. The same when the rest could also
        come from a memo that waits and names no invoice.
      - The room of a waiting memo is the same in Today, Shared Invoices and Reminders. Also a memo that names an invoice
        gives room: what does not lower that invoice belongs to the PO. A blank Vendor ID counts as the same vendor when
        the names match. What SAP has invoiced above the PO's value comes off the room first.
      - A GR cell that already says Yes, while the GR is only enough with a memo that names no invoice, stays Yes. The next
        step is to check that memo, and not "Ready to record in SAP".
    - Monthly PO: the GR goes to the invoice it names. When the amount is the same every month and an older invoice has
      no GR, it is suggested for the oldest one, with a note that names the invoice on the GR.
    - Claude's reading, not confirmed: "the same every month" means every invoice waiting on the PO and every one
      recorded on it, at least one, within the tolerance. When in doubt (a missing date, Ready to Record, several POs),
      the GR stays with the invoice it names. A Wrong on the suggestion gives the GR back to that invoice.

61. **Shared invoices** (Arko, December 22, 2026).
    - Mostly for tracking: per invoice, each person, their lines, the GR they have and the GR to post, in a simple table.
    - A line can be given to another person or PO. "From now on" is the default. No splitting of a line. The choices go
      in a new small file in the data folder that the app writes and Claude's run reads.
62. **The message per person** (Arko, December 22, 2026).
    - Layout A, side by side, with the PO on every line, the PDF pages, and a note when a new PO is needed.
    - It is complete: Arko pastes it in Outlook and presses Send without typing. The invoice PDF is always attached.
63. **Reminders come into the app, for all pending invoices** (Arko, December 22, 2026), not only the shared ones. This
    replaces "later" in 56. The app never sends an email. When SAP is ahead of the tracker, a bar and a question say so
    first ("there should be a pop up or reminder or something to tell me to update the spreadsheet"), and unticking never
    moves anyone in the list (Arko, December 22, 2026).
64. **Marked Wrong** (Arko, December 22, 2026): what was marked Wrong can be looked back at and put back. A Put Back holds
    until the item is marked Wrong again; Done after a Put Back is an ordinary Done. The same in the app and the skill,
    which now keeps when it learned each Wrong (`wrong_at`).

65. **How Reminders works** (Arko, December 22, 2026): "pretty much in the same way as the macro workbook". The full
    list with checkboxes and notes, by person, then one person at a time. Classic Outlook opens the finished message. The
    days between reminders only warn. A CC Manager click per person, with managers in the directory. Pending approval is
    left out unless switched on. The three screens "look good"; no email preview, only its information in the app's own
    look. The follow-up count is no longer tracked, so AP does not show or copy it. Details: `docs/REMINDERS.md`.

## Open questions for Arko

1. Should misplaced PDFs move by themselves, without a click? Claude's pick: not yet; use Move N PDFs for some weeks first.
