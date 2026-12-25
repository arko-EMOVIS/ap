# The settings file

Arko, December 25, 2026: keep what changes in a file on the computer, which the skill and AP both read, so an everyday
change needs no new skill. **Built in AP** (Settings, Matching). **Not done yet: the skill reads it, and the daily task's text.**

`ap-settings.json` in `AP Matching Data`. **AP writes it; Claude's run only reads it** (hard rule 2). Only values go in it.
The matching steps and the script stay in the skill: the folder is shared, and a rule must be tested in the engine and the
skill together (CLAUDE.md, Code). Real names, PO numbers and GLs are only in the file, never in git.

## The format

The numbers and names here are made up. UTF-8 JSON; `model.Setup` is the contract.

```json
{
 "version": 1,
 "settings": {
  "closed_wbs": ["1320-900001"],
  "current_wbs": ["1320-900002"],
  "cloud_vendor_ids": ["900107"],
  "cloud_groups": [
   {"key": "DANA WHITLOCK", "owner": "Dana Whitlock", "po": "4599990033", "coding": "69990000 / 1279-900100-1",
    "accounts": ["media_prod", "media_test"]}
  ],
  "vendor_folders": {"1391": {"Halden Fiber": "Halden Fiber Co"}},
  "tax_gl": {"GST": "44990001", "QST": "44990002"},
  "tolerance_percent": 0.5,
  "tolerance_cap": 25.0,
  "po_age_days": 180,
  "notes": [
   {"about": "PO", "ref": "4599990033", "text": "For the March invoice", "name": ""},
   {"about": "vendor", "ref": "900107", "text": "Bills two months at once", "name": "Nimbus Cloud"}
  ]
 }
}
```

| Field | What it is |
|---|---|
| `version` | 1. A higher number is from a newer AP: read what is known, never write it. |
| `closed_wbs` | How the WBS of a closed project starts. A PO on it has to be replaced. |
| `current_wbs` | How the WBS of a project starts where replacements are raised. |
| `cloud_vendor_ids` | Vendor IDs, as text, whose invoices are split by account. |
| `cloud_groups` | One for each owner. `key` never changes, also when the name does: marks carry it (`GRREQ`). `po` is 10 digits, `coding` may be empty, `accounts` are named as on the invoice, each with one owner only. |
| `vendor_folders` | Company, then the vendor as its PDFs are named, to the name of its Paid folder. Only AP uses it. |
| `tax_gl` | `GST` and `QST`, as text. One that is not known is left out. Only AP uses it. |
| `tolerance_percent`, `tolerance_cap` | 0 to 5 and 0 to 500. The tolerance of an amount is `round(min(abs(net) * (percent / 100), cap), 2)`, in floats. |
| `po_age_days` | 30 to 1095, a whole number. Used where 180 was compared with the day a PO was last used. The 180 days of invoices that tell a vendor's *usual* PO are not this setting and stay 180. |
| `notes` | `about` is `PO`, `PR` or `vendor`. `ref` is the 10 digits, or the vendor ID (the name when the tracker has no ID). `name` is the vendor's name, to show. One note for each `ref`. |

A field that is missing has its value of today: empty lists, 0.5, 25, 180. A field that is not known is left as it is.

**What a note does.** A PO or PR with a note is never *suggested* for an invoice: not as the match, the replacement of a
closed project, the right number behind a typo, or the PO whose GR fits, also when it is printed on the invoice. It is taken
out before the best three are picked, so the next one moves up. The invoice's findings say *AP does not suggest PO … because of
the note on it: …*. It counts for that number only (not the PO a PR became). Nothing changes on an invoice that has the number in the
tracker already. A note about a vendor is only shown.

## `settings` in `ap-results.json`

The run writes what it worked with: the `settings` object as it read it, unchanged, as `"settings"` beside `state`
(`model.UsedSettings`; each field is optional). AP compares the tolerance, the PO age, cloud vendors and owners, both project
lists and which POs and PRs have a note. When one differs it says so until the next run. The order, a note's words, vendor
notes, `vendor_folders` and `tax_gl` do not count. Without `settings` (an older run) AP says nothing.

## What AP does with the file

- **There is none:** AP makes it from `ap-setup.json` and today's numbers, so no answer changes. `ap-setup.json` is only read. When
  that one is missing or unreadable, no file is made and AP says so.
- **It cannot be read** (also a value out of range): AP goes on from the last good copy in its cache, keeps the bad file as `ap-settings
  unreadable (date).json`, and says so. With no copy it starts from `ap-setup.json`; with neither it leaves the file and saves nothing.
- **It was removed:** AP makes a new one as at the first start, says so, and keeps the last settings in its cache.
- **A change** is checked at its field, saved at once, and is in History. Undo puts that one value back, unless it was
  changed again since.

## Still to do, outside this repo

1. **The skill, once.** `ap_match.py --settings ap-settings.json` replaces its own lists and follows the format above. Without the
   option it works as today, so the old and new skill both work with the old and new AP, in either order. A file it cannot
   read: use the `settings` of the last `ap-results.json`, and say so.
2. **The daily task's text** gets the file in its read-only list. Arko pastes it once: a task tied to a computer cannot be
   changed from a cloud session. Until both are done, a change in Settings counts in AP but not in Claude's run.
3. **Done means:** with the file AP makes, the engine and the skill give the same answers as before on the last real run (on the made-up
   company the engine does, tested); with one owner, one project and the tolerance changed, both still agree.

**To go back** to an AP without this: nothing to do, it reads `ap-setup.json` as before.
