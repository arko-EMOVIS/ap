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
 "revision": 3,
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
| `revision` | A whole number, one higher at each change. Only for AP: the daily run ignores it. |
| `closed_wbs` | How the WBS of a closed project starts. A PO on it has to be replaced. |
| `current_wbs` | How the WBS of a project starts where replacements are raised. |
| `cloud_vendor_ids` | Vendor IDs, as text, whose invoices are split by account. |
| `cloud_groups` | One for each owner. `key` never changes, also when the name does: marks carry it (`GRREQ`). `po` is 10 digits, `coding` may be empty, `accounts` are named as on the invoice, each with one owner only. |
| `vendor_folders` | Company, then the vendor as its PDFs are named, to the name of its Paid folder. Only AP uses it. |
| `tax_gl` | `GST` and `QST`, as text. One that is not known is left out. Only AP uses it. |
| `tolerance_percent`, `tolerance_cap` | 0 to 5 and 0 to 500. The tolerance of an amount is `round(min(abs(net) * (percent / 100), cap), 2)`, in floats. |
| `po_age_days` | 30 to 1095, a whole number. Used where 180 was compared with the day a PO was last used. The 180 days of invoices that tell a vendor's *usual* PO are not this setting and stay 180. |
| `notes` | `about` is `PO`, `PR` or `vendor`. `ref` is the 10 digits, or the vendor ID (the name when the tracker has no ID). `name` is the vendor's name, to show. One note for each `ref`. |

**Every field is there, also `coding` and `name` when they are empty, and with its own type:** a missing or misspelt field, `true` or
text for a number, or a number out of range make the whole file unreadable. Nobody guesses a default. A field that is not known, beside
all the others, comes from a newer AP and is left as it is.

**What a note does.** A PO or PR with a note is never *suggested* for an invoice: not as the match, the replacement of a
closed project, the right number behind a typo, or the PO whose GR fits, also when it is printed on the invoice. **A note only takes
away.** The matching runs as if there were no notes; then an answer that stands on a noted number goes, with its GR = Yes, and the
tracker's cells stay. In a cell with several numbers only the part on the noted number stays as the tracker has it: "-PA" still comes off
the others, and their typos are corrected. A sure *GR to No* stays. **Such an invoice is never ready to record**, also when the
tracker says GR = Yes: the next step is to check or correct the PR/PO. A closed PO behind a typo that has a note is not named a
replacement. Nothing moves up: other possible POs stay the unsure suggestions they were, a closed project's PO gets no
second-best replacement, and no other invoice gets the GR. The findings say *AP does not suggest PO … because of the note on it: …*. A note
on a PR also stops the PO it became when that PR is what the invoice shows or what replaces the PO. An invoice that has the
number in the tracker, on a line of its own that somebody gave, or as a cloud account's PO is as without the note. A note about a vendor is only shown.

## `settings` in `ap-results.json`

The run writes what it worked with: the `settings` object as it read it, unchanged, as `"settings"` beside `state`
(`model.UsedSettings`; each field is optional). AP compares the tolerance, the PO age, cloud vendors and owners, both project
lists and which POs and PRs have a note. When one differs it says so until the next run. The order, a note's words, vendor
notes, `vendor_folders` and `tax_gl` do not count. Without `settings` (an older run) AP says nothing.

## What AP does with the file

**Only a person writes the file**, apart from the very first one. A refresh never does. Each computer's cache keeps the last whole file it
read or wrote ("this computer's copy"), and `revision` tells which of two is newer: each change adds one, Undo included. A file without
it counts as 0.

- **There never was one:** AP makes it from `ap-setup.json` and today's numbers, so no answer changes. `ap-setup.json` is only read. When
  that one is missing or unreadable, no file is made and AP says so. AP makes none either, says why and waits when this computer has a
  copy, `ap-results.json` has `settings`, History has a change in Settings, one of these two files cannot be read, or an unreadable
  settings file is kept in the folder.
- **A higher revision, or the same with the same content:** the file counts, and becomes this computer's copy. Without a copy the
  file counts as it is.
- **A lower revision, or the same with other content** (also after an edit by hand that leaves `revision`): AP uses its copy, writes
  nothing and says so. The person chooses for the whole file: *Restore This Copy* writes the copy, with the higher of both revisions plus
  one; *Use the File* accepts the file as it is. Both are in History with Undo. Until then no setting can be changed.
- **It cannot be read:** AP uses its copy and says so. No setting can be changed until the file can be read again or the person chooses
  *Restore This Copy*, which keeps the bad file as `ap-settings unreadable (date).json`; that has no Undo.
- **It is missing:** AP uses its copy and says so. The next change writes the file again.
- **Missing or unreadable, and no copy on this computer:** AP uses the `settings` of the last `ap-results.json`, else `ap-setup.json`, else
  the standard values, and says which. *Restore This Copy* writes those.
- **It is in use:** AP uses its copy, and a change is refused until the file is free.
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
