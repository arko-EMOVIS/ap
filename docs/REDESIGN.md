# The redesign (December 23, 2026)

Arko tried AP Beta 148 and was not happy with how it looks and works. These are the answers to the design questions, and
the shared contract for the build. Pictures: `docs/mockups/redesign/`; `screens.js` and `screens.css` there are the
clickable design (every screen's layout, words and spacing; copy its intent, not its code: the app uses Orion's parts).

## What Arko chose

Arko's answer, word for word: "1c2a3a4a5a6a7b8a9a10. Nope looks great".

1. **A change (1C, side by side):** the field's name and the old value, an arrow, the new value large with a copy button, on
   one line. Light: no joined boxes, no dark block.
2. **Today (2A):** list, change and PDF side by side. Done and Wrong are at the far right, never where Copy and Go to Cell
   was, so a double-click cannot hit them. What was done today stays at the foot of the list with Undo.
3. **Title bar (3A):** menus, Undo, search, how fresh the data is, Orion's window buttons. No status bar at the bottom.
4. **Reminders (4A):** one list of people; a person opens to their invoices with tick boxes. Everything is ticked at first. No
   strikethrough. The list never moves when something is unticked.
5. **Purchase Orders (5A):** a list, and one PO explained: what to do in words, one bar, everything on it in order.
6. **No Invoices screen (6A).** Search opens any invoice from any screen.
7. **AP only shows where a misplaced PDF belongs (7B).** The person moves it. AP never does. The clickable design draws a
   Move File button on Files: leave it out.
8. **The main button in Reminders (8A)** opens every ticked email in Outlook at once. A person can also be opened alone.
9. **"You already opened this" (9A):** a small note when one was opened for that person today, or two or more in the last 7
   days. AP does not track whether it was sent, and never blocks.
10. Metrics, SAP Numbers, History, Export, Email Text and Text Size: nothing to change.

Also asked for: everything easy to undo and to look back at; easy but fast for a power user; Orion's own animations (a
toggle, a tick or a chip is changed in place, never drawn again, or its animation is lost); 1080p and 1440p screens, also at
150% text; Export asks where, replaces a file instead of making "(1)" copies; the email text can be changed in Settings as in
the macro workbook; Metrics shows who does not follow the purchasing process; folder names are Pending, Recorded and Paid.

**On hold:** SAP Numbers (stamping and moving a PDF). Hard rules 1 and 4 in `CLAUDE.md` allow it now; what is built and what
is left is in `docs/STATUS.md`. The screen is not in the menu until it is finished.

## Words

Pending = `Vendors' Invoices Not Recorded In SAP`. Recorded = `Vendors' Invoices Recorded in SAP Awaiting Payment`. Paid = the
vendor's folder in `Vendors' Files (Invoices & Payments)`. With the company in front: "1391 Pending". Title Case for labels,
plain sentences otherwise, few words. No em dashes in the app's text.

## How the page is put together

- One JS and one CSS file a screen (`ui/app/`), shared pieces in `kit.js`, `store.js`, `elements/`, `ap.css`.
- `AP.bar(view, fn)`: what stands beside the screen's title and its buttons (`fn` returns `{ note, actions }`, both
  h`...`); `AP.bar.draw()` when it changed. A page over a screen is `'page:invoice'`. The one main button of a screen
  goes there.
- `AP.settings.add({ id, label, icon, draw }, before)` adds a category to Settings.
- **Undo:** everything a person does that changes something is an `Act` (`src/ap/activity.py`): Python calls
  `ws.activity.add(kind, text, undo)` where it happens, and registers how to take it back in `ws.activity.undoers`. The page
  calls `S.undo(id)` (none: the last one); it emits `undone` with the act, then `data`. `S.acts` is newest first; `S.readActs()`
  after an action that made one. `AP.say(text, 'Undo', …)` offers it right away.
- One bridge file an area (`src/ap/app/bridge_*.py`), all parts of `Api`. The page's list of methods is in `api.js`.
- Page tests run on the real Python and the made-up company (`tests/e2e/`); there are no made-up answers in the page any more.

## Bridge methods to make

| Method | Answer |
|---|---|
| `export_info(view, ids)` | `{ name, folder, exists, saved_at, count, noun }` |
| `choose_export_folder(folder)` | `{ folder }` or `{ cancelled: true }` |
| `export_excel(view, ids, name, folder)` | `{ name, folder, count }`; replaces an earlier export of that name |
| `open_export()`, `show_export()` | the file exported last |
| `open_reminders(names)` | opens each in Outlook: `{ opened: [name], failed: [{ name, message }], reminders }` |

**Export** saves the one workbook in the folder its window shows, which Arko can change there (asked for on December 23, 2026).
It never replaces the tracker, a SAP export or any workbook that AP did not make.
