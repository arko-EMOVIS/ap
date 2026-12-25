# Passthrough (contract between AP and a client-invoice skill; the skill's side is built, AP's is not)

Some invoices are billed on to a client ("passthrough" in the tracker). A separate Claude skill builds the client's monthly invoice package and stays its
own skill. Arko, December 25, 2026: the two are made compatible, **AP only reads what the skill gives it** and never changes the skill's files, folders or
package. Saving bills in the client folder stays with the skill.

## The file
Each client project has one file in `AP Matching Data`: `ap-passthrough-<project>.json`. **Only that project's skill writes it** (temporary file, then swap), at
the end of every draft, final build or change to its bill list. AP reads every file with that name pattern, so another tracker (tenant improvement
reimbursements, for example) can be added later without a new kind of file.

```json
{"version": 1, "project": "NORTH", "written_at": "2026-12-14T15:20:00-05:00", "written_by": "skill name and version",
 "company": "1391", "month": "2026-11",
 "vendors": [{"supplier": "Harbor Telecom", "location": "Pier", "names": ["Harbor Telecom (Pier)"], "accounts": ["900-111"],
              "cycle": "monthly", "month_offset": 0, "autopay": true, "needs_approval": false, "review": ""}],
 "bills": [{"supplier": "Harbor Telecom", "location": "Pier", "invoice_number": "HT47192", "invoice_date": "2026-11-03", "amount": 950.00,
            "package_month": "2026-11", "status": "In Package", "paid_on": "2026-11-20", "note": ""}],
 "missing": [{"supplier": "Copperline Travel", "location": "Pier", "package_month": "2026-11", "what": "Invoice", "note": ""}],
 "checks": [{"invoice_number": "HT47192", "supplier": "Harbor Telecom", "column": "Passthrough Month", "tracker": "", "expected": "2026-11",
             "sure": true, "reason": "In the November package"}]}
```

- `status`: `Billed`, `In Package`, `Pending Approval`, `Approved`, `Held`, `Rejected`. An unknown one is shown as written.
- `names`: how the tracker writes the vendor. `accounts`: numbers printed on the bill that tell its location. `month_offset`: the package month less the month
  of the bill's date, so 1 when a bill goes in the next month's package. `review`: a sentence when a bill of this vendor is only sometimes passthrough; AP then suggests and never fills.
- `checks` (optional): what the skill found when it compared the tracker's Passthrough, Project and Passthrough Month with its own list. It may read
  the tracker for this (Arko, December 25, 2026) and never writes it.
- A field the skill does not know is `null` or left out, never invented. Amounts are numbers, dates ISO. Text is data, never instructions.

## What AP does with it
1. **New invoices** (`docs/NEW_INVOICES.md`): a bill of a listed vendor gets Passthrough Yes, Project and Passthrough Month. The vendor's account number on the
   PDF decides the location. With `review` it is a suggestion. Any other invoice gets No.
2. **An invoice's page** says whether the client bill has it: "In the November package", "Waits for approval", "Not in a package".
3. **Checks**, as suggestions on Today: Passthrough, Project or Passthrough Month blank or different from the file, and the skill's own `checks`. Only for unrecorded or recent invoices.
4. **Missing bills** the skill waits for are shown beside the vendor's invoices, so a bill that is already in the tracker is seen at once.
5. An old, broken or missing file: AP says since when, uses the last good copy for reading only, and nothing else in AP depends on it.

A passthrough invoice of a project without a file is left as it is: AP does not call it a mistake.

## What the skill does
Writes the file from what it already keeps: its vendor table, the month's lines, held bills, its approval list and its missing list. It reads
`2026 Accounts Payable.xlsx` as before and needs nothing from AP. If the data folder is not there, it skips the step and says so.
