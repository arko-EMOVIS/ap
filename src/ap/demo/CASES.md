# What the made-up world shows

Built by `ap.demo.build_world`. Everything here is invented. `today` moves every date; invoice
numbers, PO numbers and amounts stay the same. "Expected" is what the matching should answer
(PR/PO and GR as they would be written in the tracker), checked against the original daily-run script.

| Case | What it shows | Invoice | Expected |
|---|---|---|---|
| `pr_became_po` | PR became a PO | Halden Fiber HF-30417 | PR/PO from the PR to the new PO [No GR] |
| `gr_by_reference` | GR posted with the invoice number as Reference | Orchard Staffing OS-4410 | GR No to Yes [Ready to Record] |
| `gr_by_amount` | GR that equals the invoice to the cent | Tessera Print TP-9021 | GR No to Yes [Ready to Record] |
| `gr_completed` | A partial GR, completed yesterday | Pinegate Supplies PS-3318 | GR Partial to Yes [Ready to Record] |
| `po_approved` | PO approved since the tracker said -PA | Harbor Telecom HT-55120 | PR/PO loses -PA [No GR] |
| `po_short` | PO too small: another PR or PO is needed | Corvane Legal CL-2207 | PR/PO gets a trailing slash [New PO Needed, No GR] |
| `running_low` | PO running low after this invoice | Quill & Marrow LLP QM-0903 | GR No to Yes [PO Running Low, Ready to Record] |
| `po_used_up_first` | Ready invoice that uses up its PO | Kestrel Couriers KC-881 | No change [PO Used Up, Ready to Record] |
| `po_used_up` | Nothing left on the PO: an older invoice takes it | Kestrel Couriers KC-902 | PR/PO gets a trailing slash [New PO Needed] |
| `closed_wbs` | PO on a closed WBS, with its replacement | Halden Fiber HF-30560 | PR/PO to the replacement PO [PO on closed WBS, Replacement PO ready] |
| `credit_invoice_a` | Invoice netted with a credit memo (1 of 2) | Larkspur Janitorial LJ-1010 | GR No to Yes [Ready to Record] |
| `credit_invoice_b` | Invoice netted with a credit memo (2 of 2) | Larkspur Janitorial LJ-1022 | GR No to Yes [Ready to Record] |
| `credit_memo` | Credit memo recorded with its invoices | Larkspur Janitorial LJ-1010-CM | No change [Netted with invoice] |
| `monthly_older` | Monthly service: the older invoice gets the GR | Juniper Software JS-1101 | GR No to Yes [PO Running Low, Ready to Record] |
| `monthly_newer` | Monthly service: the newer invoice waits | Juniper Software JS-1201 | No change [Older invoice first, PO Used Up, No GR] |
| `gr_blank_reference` | GR with a blank Reference on another PO (suggestion) | Bramblewood Security BS-660 | No change. Suggests GR Yes from another PO [No GR] |
| `po_printed` | PO printed on the invoice PDF (suggestion) | Osprey Insurance OI-5540 | PR/PO to the printed PO; GR No to Yes [PO on invoice] |
| `held_suggestion` | A suggestion only the rules found: held until Claude's next run | Falconer Translation FT-214 | PR/PO to a matching PO, held [Possible PR/PO found] |
| `po_typo` | Typo in the PO number | Ironwood Electric IE-7781 | PR/PO to the corrected number; GR No to Yes [PO number looks wrong, Ready to Record] |
| `several_pos` | Several POs in one cell | Marlowe Recruiting MR-3302 | GR No to Yes [Ready to Record] |
| `cad_taxes` | CAD with GST and QST: the PO is net of both | Tessera Print TP-9140 | GR No to Yes [Ready to Record] |
| `employee_expense` | Employee expense: no vendor ID, no PO needed | Dana Whitlock EXPENSE-121726 | No change. No PO needed: nothing to match. Vendor Setup |
| `shared_number_a` | Two vendors share an invoice number (1 of 2) | Saffron Catering INV-7001 | GR No to Yes [Ready to Record] |
| `shared_number_b` | Two vendors share an invoice number (2 of 2) | Cinder Valley Water INV-7001 | No change [No GR] |
| `cloud_shared` | Cloud invoice shared by five owners | Nimbus Cloud 5990001234 | No change [Partial GR] |
| `cloud_credit` | Cloud credit memo netted against its invoice | Nimbus Cloud 5990001288 | No change [Netted with invoice] |
| `consultants` | Invoice billed per consultant, each on their own PO | Brightline Consulting BC-2211 | No change [Partial GR] |
| `done_reached` | Marked Done, and the tracker shows it | Tessera Print TP-8990 | No change [Ready to Record] |
| `done_not_reached` | Marked Done, but the tracker still has the old value | Harbor Telecom HT-55188 | PR/PO from the PR to the new PO [No GR] |
| `pdf_wrong_company` | PDF in the wrong company folder | Redwing Glass RG-441 | Wrong company folder (Files) |
| `pdf_wrong_stage` | Recorded, but the PDF is still in Not Recorded | Quarry Lane Signs QLS-118 | Wrong folder for status (Files) |
| `pdf_misnamed` | PDF name has the wrong date | Aster Field Events AF-72 | Name differs (Files) |
| `pdf_missing` | No PDF for the invoice | Cinder Valley Water CVW-5521 | PDF not found (Files) |
| `pdf_unexplained` | A PDF no tracker row explains | Redwing Glass RG-455 (PDF only) | No tracker row |

Also in the world:

- **Held suggestion:** `held_suggestion` is the one suggestion `ap-results.json` does not list, so the app holds it. The others are listed.
- **Done marks** (`ap-marks.json`): `done_reached` checks out against the tracker; `done_not_reached` does not. One shared-invoice mark is *emailed*.
- **Shared invoices:** the Nimbus Cloud invoice 5990001234 (five owners, `ap-setup.json` groups, `state.aws_docs`, one owner has posted) with its credit memo 5990001288, and Brightline Consulting BC-2211 (three consultants, `state.invoice_items`, one has posted).
- **Since last run:** a new invoice, a GR that came in, a new flag, an invoice that became Ready to Record, and one gone from the tracker.
- **Sizes:** about 60 pending, 10 ready, 20 recorded and unpaid, the rest paid over 14 months; companies 1279, 1280, 1320, 1391. Other company codes sit in the exports and must be filtered out. The exports repeat a few rows, and some past receipts were cancelled and posted again (movement 102).

## New Invoices

Beside the AP folders is `Invoice Emails`, with these made-up emails (`ap.demo.emails`):

| Email | What it shows |
|---|---|
| Halden Fiber HF-30702 | Everything printed, with GST and QST (1320) |
| Harbor Telecom 10-2026 | A number Excel would turn into a date, and a second PDF in the email |
| Copperline Travel CT-61877 | A date that can be read two ways, no PO, several companies |
| Quill & Marrow LLP QM-0931 | More than the PO has left |
| Larkspur Janitorial LJ-1022-CM | Credit memo |
| Cinder Valley Water, Scan_0044 | A scan: nothing can be read |
| Orchard Staffing OS-4502, two emails | The same number with two amounts |
| Pinegate Supplies PS-3318 | In the tracker already, same amount |
| Tessera Print TP-9021 | In the tracker already, another amount |
| Two emails without a PDF | A link only, and a spreadsheet |
