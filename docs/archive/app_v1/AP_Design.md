# AP: design plan in S4 Orion

How AP looks, is laid out and behaves, screen by screen, drawn entirely in
**S4 Orion** (`github.com/4RK0S4H4/s4-orion`). What the app does is
`AP_Plan.md`; when it is built is `HANDOFF.md`. This file says which Orion
parts each screen uses, which elements the app makes itself, how the
window, the Python engine and the screens fit together, and what each
screen must pass before its PR.

Written November 22, 2026 against Orion `main` at `3de4c64` (package
1.1.0, decisions up to 0064). Items marked **(pick)** are Claude's
choice, listed in §15 for Arko to confirm. Nothing here is built yet.

---

## 1. Principles

These come from Orion's own rules (decision numbers in brackets). Every
screen follows them.

1. **The app is the app** (0053). The screens come from the AP workflow:
   intake, register, match, record, pay, remind. Orion is how they are
   drawn. Where Orion has a part, use it. Where AP needs something Orion
   lacks (PDF viewer, copy boxes, SAP document box, GL line editor), make
   it in the app's own stylesheet from Orion's rules:
   - tokens only;
   - filled, never outlined;
   - no shadows;
   - one of the ten motion patterns, or none.
2. **Orion unchanged.** Its built files are copied in at a pinned version
   and never edited (hard rule 9). App CSS sits outside Orion's layers,
   uses only `--md-sys-color-*`, `--s4-space-*`, `--s4-size-*`, shape and
   motion tokens, and never styles bare elements.
3. **A record is a page, a form is never a dialog** (0050, 0064). An
   invoice opens as a page. The intake form lives beside the PDF.
4. **The placement ladder** (0047): change in place, then expand under
   the control, then a menu, then a pane, then a floating panel. A dialog
   is used only when the app cannot go on without an answer. The whole app
   has three dialogs (§11).
5. **Undo instead of "Are you sure?"** Every change to an invoice goes
   through the store with history, and the snackbar offers Undo. A file
   move offers *Move Back*.
6. **Never move the cursor into a field by itself** (0049). Opening a page,
   panel or file never focuses an input. The person clicks or tabs in. The
   only exceptions are the person's own Find (Ctrl+F) and Rename (F2).
7. **Status is a word,** never colour alone (`.s4-status` with a word; tone
   dots only beside words).
8. **One list of commands** (0062). Every action is written once in
   `S4.commands`. It then appears in the menu bar, the right-click menus,
   the palette (Ctrl+K), the buttons (`data-cmd`) and its shortcut, so a
   label or shortcut can never disagree between them.
9. **Title Case labels, sentence-case sentences.** Buttons, headings,
   column headers, menu items and field labels are Title Case. Helper text,
   errors, snackbars and dialog questions are sentence case. Actions are
   named by what happens ("Add Invoice", "Confirm Recorded", "Mark Paid").
10. **Desktop first.** A Windows window on a 1080p (1920 × 1080) or 1440p
    (2560 × 1440) screen, with a mouse and a keyboard; both are designed
    for (Arko, November 22). Orion's narrow layouts still work, but they are not
    designed for.

---

## 2. Look

### 2.1 Colour: the bank rec app's pink

A fixed brand, seed **`#ce0057`** (Emovis pink, the bank rec app's
accent), variant **`fidelity`** (Arko, November 22: "use the same accent
color as the bank rec app").

| Role | Light | Dark |
|---|---|---|
| `primary-container` (the main action, FAB, strong fills) | **#ce0057** | **#ce0057** |
| `primary` (text accents, links, focus ring) | #a10042 | #ffb2bf |
| `secondary-container` (selected rows, calm selection) | #ffd9de | #4f3439 |

- Generated with Orion's brand script, so the page paints in pink on the
  first frame with no colour script:
  `node <orion>/scripts/brand.mjs --seed '#ce0057' --variant fidelity --out ui/vendor/orion/brand.css`.
- Linked right after `orion.css`. The page's
  `S4.theme.restore('ap-theme', { mode: 'system', seed: '#ce0057', variant: 'fidelity' }, { only: ['mode'] })`
  matches it, so nothing repaints. Only light/dark is saved; the brand is
  fixed.
- Checked: the default variant would shift the accent to #af1e4e;
  fidelity keeps #ce0057 exactly.
- Surfaces stay neutral, not tinted, like the bank rec app's plain light
  and monochrome dark backgrounds.

### 2.2 Dials (pick)

On `<html>`:

```html
<html lang="en" data-density="auto" data-corners="firm" data-energy="calm" data-buttons="tonal">
```

- `data-density="auto"`: mouse-sized controls on the laptop (a desktop tool).
- `data-corners="firm"`: Orion's setting for dense professional tools.
- `data-energy="calm"`: the same motion patterns, quieter, for a tool used
  all day.
- `data-buttons="tonal"`: calm buttons. The one main action per area
  still writes `data-variant="filled"`.
- **Gray stays `pure`** (Orion's default) rather than Parley's `cool`, to
  match the bank rec app's neutral greys. The typeface stays **Inter**.
- Light and dark follow Windows. Settings → Appearance has Light / System /
  Dark and Standard / Medium / High contrast (Orion's no-script theme
  controls).

### 2.3 Numbers and money

- Amounts and other compared numbers (invoice numbers, PO numbers, dates,
  counts) use tabular figures (`.s4-num`; automatic in tables and fields)
  and are right-aligned in tables.
- Money is shown as `1,234.56` with the currency as the tracker does:
  `$`, `CAD$`, `€`, `£`. Credits use brackets, `(2,002.00)`, in the
  error tone.
- In tables, the table formats them (`data-format="currency:USD"`, per row
  currency through a `cell` function). Elsewhere a small `AP.money()`
  helper does it. **All money arrives from Python as a string** (the
  engine's `Decimal`) and is never turned into a JavaScript float for
  arithmetic. Totals are computed in Python.

---

## 3. The window

### 3.1 Anatomy

Parley's desktop anatomy (Orion's Desktop App template), using only the
parts AP needs:

```
┌──────────────────────────────────────────────────────────────────────────────────────┐
│ ▣ AP   File  Edit  View  Invoice  Go  Help        [⌘K Search]          ─  ▢  ✕       │ title bar + menu bar
├────────────┬─────────────────────────────────────────────────────────┬───────────────┤
│ (+ New)    │  Top app bar: view title · filters · actions            │               │
│ Dashboard  │                                                         │  Inspector    │
│ Intake  12 │                                                         │  (Invoices    │
│ Invoices   │                 content (the view)                      │   view only)  │
│ Ready    7 │                                                         │               │
│ Payments   │                                                         │               │
│ Reminders  │                                                         │               │
│ Metrics    │                                                         │               │
│ ─ Intake ▾ │                                                         │               │
│   files…   │                                                         │               │
│ SAP Exports│                                                         │               │
│ Settings   │                                                         │               │
├────────────┴─────────────────────────────────────────────────────────┴───────────────┤
│ ● Saved · Editing: you · Exports Nov 22 · Checkpoint 08:02      Invoice 3 of 214 ·  │ status bar
└──────────────────────────────────────────────────────────────────────────────────────┘
```

| Part | Orion | AP use |
|---|---|---|
| Title bar | `.s4-titlebar` with `.s4-menubar[data-menus="ap"]`, title, palette button | Drags the window. In a frameless window it also holds `.s4-window-controls` (§3.3) |
| Menu bar | `S4.commands.menu('ap', …)` | File, Edit, View, Invoice, Go, Help (§12) |
| Sidebar | `.s4-nav-rail[data-expanded][data-resizable][data-resize-key="ap-rail"]` as the source list | The destinations (§4), an **Intake** group listing the files waiting (`.s4-tree`), counts as `.s4-badge`. The rail's one FAB is **New Invoice** (opens Intake) |
| Content | `.s4-app-body` > `.s4-top-app-bar` + `main.s4-content` with one `.s4-view` per destination | §5 to §10 |
| Pages | `.s4-subpage[data-page]` via `S4.pages` | The invoice page, Record a Batch, Pay a Batch, a person's reminders |
| Inspector | `.s4-inspector[data-resize-key="ap-inspector"][data-density="compact"]` | The selected invoice's summary on the Invoices view; toggled with Ctrl+Alt+I |
| Status bar | `.s4-statusbar` | Save state; who is editing; SAP export date (error tone when stale); last checkpoint; position ("Invoice 3 of 214"); the app version (opens Updates) |

Root: `<div class="s4-app" data-window>`. The window never scrolls as a
page; each pane scrolls on its own.

### 3.2 Pages and views

- **Views** (top-level destinations) switch with Orion's shared-axis
  motion: `.s4-view[data-view][data-title]` driven by the rail items.
- **Pages** (going into one thing) are `.s4-subpage` siblings, opened by
  `data-page-open` or `S4.pages.open`. They have Back in the top app bar
  and a stack.
- Invoices open as **pages** (confirmed by Arko, November 22): AP works
  one invoice at a time, and pages keep Back and the register's scroll
  place.
- **Seeing several PDFs at once** (Arko: "a quick button to view it in
  Adobe and multiple at once in case I need to compare stuff"):
  - **Open in Acrobat** (command `pdf.openExternal`, Ctrl+Shift+O) opens
    the invoice's PDF in Windows' default PDF app (Adobe), read-only use,
    nothing moved. It is a visible button on the viewer toolbar, the
    invoice page header, the Ready to Record helper and every row's
    right-click menu.
  - **Open Selected in Acrobat:** select several rows in Invoices or
    Payments and open all their PDFs at once, each in its own Acrobat
    window or tab, for comparing.
  - **To explore** after P2, with Arko: document tabs (Orion's
    `.s4-doc-tabs`, several invoices open in the app) or a **Compare**
    page that shows two invoices' PDFs side by side. Decided once he has
    used the app.

### 3.3 Frameless window (pick)

- pywebview opens the window **frameless**, so Orion's title bar *is* the
  window's title bar, as in Parley. Orion's `.s4-window-controls`
  (minimize, maximize, close) sit at its end and fire `s4-window`.
- Dragging uses pywebview's drag region (the class `pywebview-drag-region`
  on `.s4-titlebar`, kept off its buttons, which Orion already marks
  no-drag).
- A small **shell shim** defines `window.orionShell` before Orion's
  `shell-bridge.js`:
  ```js
  window.orionShell = { name: 'pywebview', platform: 'windows',
    setMenu() {}, onMenu() {},
    windowAction(a) { AP.api.window_action(a); },
    onWindowState(fn) { AP.onWindowState = fn; } };
  ```
  Python calls `AP.onWindowState({focused, fullscreen, maximized})` on
  window events. That gives Orion's `data-window-blurred` (chrome steps
  back when the window is not in front) and `data-window-state`.
- **Fallback if dragging, snapping or resizing a frameless window
  misbehaves on Windows:** keep Windows' own title bar and drop
  `.s4-window-controls`. Orion's title bar then holds only the menu bar.
  P1 tries frameless first and decides.

---

## 4. Destinations (the sidebar)

Names chosen by Claude on Arko's say-so (Decisions 40). The section
headings below keep the working names (Dashboard, Intake, Ready to
Record, SAP Exports); the screen shows the name in this table.

| Rail item | Working name | Icon | Badge | View |
|---|---|---|---|---|
| Overview | Dashboard | `dashboard` | — | §5.1 |
| Inbox | Intake | `inbox` | files waiting | §5.2 |
| Invoices | | `bills` | — | §5.3 |
| Record in SAP | Ready to Record | `check` | invoices ready | §5.5 |
| Payments | | `wallet` | — | §5.6 |
| Reminders | | `mail` | people due a reminder | §5.7 |
| Metrics | | `chart` | — | §5.8 |
| *Inbox Files* (folding group) | | `document` per file | — | a `.s4-tree` of the PDFs in the inbox folder; choosing one opens it in Inbox |
| SAP Data (footer) | SAP Exports | `refresh` | a dot when stale | §5.9 |
| Settings (footer) | | `settings` | — | §5.10 |

Badges are for things that need attention now; counts are capped at
"999+". The invoice is the `bills` icon throughout; Orion has no
"invoice" icon. A stamp icon, if needed, is drawn from Solar with
`S4.icon.add`.

---

## 5. Screens

Each screen lists its layout, its Orion parts, the app's own elements and
its states. Every list or table is inside `.s4-states` with `loading`,
`ready`, `empty` and `error` (and `no-results` where it filters). There
is never a blank box or a lone spinner.

### 5.1 Dashboard

What needs attention, at a glance.

```
[banner: SAP exports are from Nov 20. Load today's exports.   Load Exports]
┌ Pane ───────────────────────────────────────────────────────────────────┐
│ Open Invoices 214 │ Ready to Record 7 │ Awaiting Payment 31 │ Not Recorded $412,880.15 │  (.s4-stat-row)
└─────────────────────────────────────────────────────────────────────────┘
┌ Pane: Open by Age ─────────────┐ ┌ Pane: Needs Attention ──────────────────┐
│ column chart 0–9 / 10–19 /     │ │ list: Vendor Not Set Up (2) …            │
│ 20–29 / 30+ days               │ │ 30+ days (9) · New PO Needed (1) …       │
└────────────────────────────────┘ └──────────────────────────────────────────┘
┌ Pane: Flags ─────────────────────────────────────────────────────────────┐
│ meter (segmented): No PO · Pending Approval · No GR · Partial GR · Vendor │
└──────────────────────────────────────────────────────────────────────────┘
```

- **Orion parts:**
  - `.s4-banner` (one at a time, for something that stays true: stale
    exports, a failed parity check, an update ready);
  - `.s4-pane` + `.s4-stat-row` (four stats; the "Not Recorded" total is
    the accrual figure);
  - `.s4-chart[data-type="column"]`;
  - `.s4-list` rows that open the Invoices view with that filter;
  - `.s4-meter[data-segmented]` with a legend for the share of each flag.
- Clicking any number goes to the Invoices view filtered to it.

### 5.2 Intake

The PDF beside the form. The busiest screen; the app's two biggest own
elements live here.

```
┌ top app bar: Intake · 12 Waiting · ‹ Previous  Next › · [Not an Invoice ▾]                 ┐
├──────────────────────────────────────────────┬─────────────────────────────────────────────┤
│ PDF viewer (.ap-viewer)                      │ Form (.s4-form, scrolls on its own)          │
│ ┌ toolbar: page 1/2 · Fit Width|Fit Page|% · │  ⚠ Possible duplicate of Inv. 5674 (banner)  │
│ │ rotate · search ┐                          │  Invoice                                     │
│ │                                            │   Company [1391 - US ▾]                      │
│ │            (page, text selectable)         │   Vendor  [AceApplications ✦ suggested]      │
│ │                                            │   Invoice No. [5787]   Invoice Date [11/02]  │
│ │                                            │   Currency [USD ▾]  Tax [$0.00]  Amount [$…] │
│ │                                            │  Coding                                      │
│ │                                            │   (•) PO / PR   ( ) No PO Needed             │
│ │                                            │   PO / PR [4500943389 ×] [+ from PDF ✦]      │
│ │                                            │   Requestor [J. Doe ✦]                       │
│ │                                            │  Details                                     │
│ │                                            │   Description · Service Period · Notes …     │
│ │                                            │                         [Add Invoice]        │
└──────────────────────────────────────────────┴─────────────────────────────────────────────┘
```

- **Layout:** `.s4-split[data-layout="supporting"][data-resizable][data-resize-key="intake"]`.
  The main pane is the viewer; the supporting pane, the form, is
  `data-sticky` and scrolls on its own. The grip lets Arko trade PDF width
  for form width, and the width is remembered.
- **The queue:**
  - the sidebar's Intake group lists the files (a tree of `document`
    items with the date added);
  - the top app bar shows "12 Waiting" and Previous / Next (Ctrl+J /
    Ctrl+Shift+J);
  - the first file opens on arrival, so the screen is never empty;
  - when the folder is empty, the `empty` state says so and how to add
    files.
- **The form** (`<form class="s4-form">`; the fields are settled with Arko
  before P3, `AP_Plan.md` §13):
  - Company: `<select>` in `.s4-text-field` (four options).
  - Vendor: `.s4-combobox` with `S4.combobox.source` searching the vendor
    list in Python. Each option shows its ID as `data-supporting`. A
    vendor not in SAP can be typed with `data-free`, which sets the
    *Vendor Not Set Up* flag.
  - Invoice No.: a text field.
  - Invoice Date: `type="date"` (Orion's glass calendar).
  - Currency: `<select>`.
  - Tax, GST, QST, Amount:
    - plain text fields with `inputmode="decimal"` and the currency as a
      prefix affix (Orion's rule for money);
    - parsed and checked in Python;
    - GST and QST shown only for 1320.
  - Coding: a radio pair, *PO / PR* or *No PO Needed*.
    - **PO / PR:** a `.s4-tag-input` (several numbers allowed), with
      suggestions from the PO numbers printed on the PDF and the vendor's
      open POs.
    - **No PO Needed:** the GL line editor (`.ap-lines`, §6.4).
  - Requestor: `.s4-combobox` (people), suggested from the PO's receptor
    or the vendor's last invoice.
  - Description, Service Period, Passthrough, Project, Notes: text field,
    selects and an auto-growing textarea.
  - **Checks** come back from Python as the person leaves a field. They
    show as a banner at the top of the form (possible duplicate, remit-to
    changed, date in the future). They never block typing. *Add Invoice*
    still works with a warning, and the warning is kept as a flag.
- **Suggestions** (`.ap-suggested`, §6.5): a value the app proposed carries
  a small sparkle mark and a tint until accepted or changed. Nothing is
  filled in silently.
- **From the PDF to the form:**
  1. select text in the viewer;
  2. right-click (or Shift+F10);
  3. pick *Use as Invoice No.* / *Invoice Date* / *Amount* / *PO*.

  These are commands, so they are also in the palette. The selected text
  is cleaned (dates and amounts parsed in Python) and goes into that
  field, marked as edited by you.
- **Actions:**
  - **Add Invoice** (filled, Ctrl+Enter): Python validates, names the file
    by the house rule, moves it to the company's *Not Recorded In SAP*
    (ledger before and after) and adds the invoice. A snackbar says
    "AceApplications Inv. 5787 added" with *Undo*, which moves the file
    back to the intake folder and voids the row. The next file opens.
  - **Not an Invoice** (a menu: Statement, Remittance, Reminder, Not AP,
    Duplicate of…): the file moves to `Intake\Not Invoices`, with Undo.
- **Leaving with a half-filled form keeps a draft** for that file, shown
  as "Draft" on its tree item. There is no "discard changes?" dialog.

### 5.3 Invoices (the register)

Every invoice. Linnea's pattern (Orion's data-table template).

- **Filter bar** (`.s4-filter`, `S4.filter`, `data-key="ap-invoices"`):
  - **views** (the questions asked most): *Open* · *Ready to Record* ·
    *Awaiting Payment* · *30+ Days* · *Paid This Month*;
  - **search** across invoice #, vendor, PO, SAP document #, description;
  - **facets:**
    - *Status*, *Flag* and *Company*: choices with counts;
    - *Vendor* and *Requestor*: tags;
    - *Age*: a choice of 0–9 / 10–19 / 20–29 / 30+ days, computed, since
      Orion has no date facet;
    - *Amount*: a range;
  - filters in force show as input chips, with a count beside them;
  - no Apply button. The All Filters panel is a tool panel
    (`.s4-side-sheet[data-modeless]`).
- **Table** (`S4.table`, virtual rows, `data-key="ap-invoices"`,
  `data-resizable`, `data-column-menu`, `data-selection-bar`,
  `data-row-menu`):

  | Column | Header attributes |
  |---|---|
  | (select) | `data-check` |
  | Invoice No. | `data-pin`, `data-primary`; a link that opens the invoice page |
  | Vendor | `data-groupable`, `data-fill` |
  | Company | `data-groupable` |
  | Invoice Date | `data-format="date"`, `class="num"` |
  | Received | date; age shown in the cell |
  | Amount | `class="num"`, `data-total="sum"`; currency per row |
  | PO / PR | |
  | Status | `.s4-status` pill; **flags** as a second, quieter line |
  | Requestor | `data-groupable` |
  | SAP Doc # | |
  | (actions) | `data-row-actions`, `data-pin="end"` |

  Hidden by default, available in the Columns menu: GL, Cost Center / WBS,
  Service Period, Passthrough, Project, Recorder, Date Recorded, Paid By,
  Payment Date, SAP Payment #, Follow-Up Attempts, Last Reminder.
- **Group by** Vendor, Company, Requestor or Status (group rows with counts
  and amount subtotals).
- **No editing in the table**, so changes always go through the invoice
  page with its checks. Amount and coding affect flags, and the record's
  history is clearer.
- **Bulk actions** (selection bar in the top app bar): *Mark Paid…* (opens
  Pay a Batch with the selection), *Send Reminders* (the selection's
  people), *Export to Excel*.
- **Right-click a row:** Open, Open in Acrobat, Copy Invoice No., Copy
  Text (`AWS Inv. 82737`), Show in Folder, Mark Paid…, Void, History. With
  several rows selected: Open Selected in Acrobat.
- **Inspector** (right, toggleable): the selected row's summary as an
  `.s4-dl`, its flags with what each needs, the last reminder, and the
  PDF's first page as a small thumbnail.

### 5.4 The invoice page

One invoice, everything about it.

```
‹ Back   AceApplications · Inv. 5787                    [Pending] [No GR]   [More ▾]
┌──────────────────────────────────────┬────────────────────────────────────────────┐
│ PDF viewer                           │ Tabs: Details · Match · History · Reminders │
│                                      │  Details: .s4-dl + inline edits             │
│                                      │  Match: PO lines, receipts, GR check        │
│                                      │  History: timeline of every change          │
│                                      │  Reminders: what was sent to whom           │
│                                      │ ───────────────────────────────────────────│
│                                      │ SAP Document [5500……] [Confirm Recorded]    │
└──────────────────────────────────────┴────────────────────────────────────────────┘
```

- **Layout:** `.s4-subpage[data-page="invoice"]` holding a supporting
  split (viewer and side pane), never nested in another split. The side
  pane has `.s4-tabs`, since they swap what is shown (0059).
- **Details:** `.s4-dl` rows. Short values are `.s4-inline-edit` (Enter
  saves, Escape reverts, Undo snackbar); each save is a store change with
  history. Vendor, coding and requestor edit through the same controls as
  intake, in an `.s4-expand` under their row ("Change Coding").
- **Match** (§6.3): the vendor's PO lines and the GR check. Choosing a
  line is a change with Undo. The result (Ready / No GR / Partial) comes
  only from the calculation.
- **History:** `.s4-timeline` of every change, stamp, move and reminder,
  with who and when. A file move in it has *Move Back*.
- **Reminders:** a list of emails sent (date, to, kind, result).
- **The SAP Document box** (§6.2) sits at the foot of the side pane once
  the invoice is Ready, and the payment box once it is Recorded. Recording
  works from any invoice found by search (`AP_Plan.md` §7).
- **More** menu: Copy Invoice No., Copy Text, Show in Folder, Void (with
  Undo; no dialog), Add Flag…, Open in Acrobat (also a button in the
  page header).

### 5.5 Ready to Record (the SAP helper)

Made for the second monitor while Arko types into SAP.

```
┌ list (collapsible) ──┬ PDF viewer ───────────────────┬ SAP entry (.ap-copy boxes) ────────┐
│ ● AceApplications    │                               │ 1 Company Code        1391     [⧉] │
│   5787 · $18,400.00  │                               │ 2 Vendor              100234   [⧉] │
│ ○ AWS 82737          │                               │ 3 Invoice Date        11/02/2026 [⧉]│
│   $6,112.40          │                               │ 4 Reference           5787     [⧉] │
│ ○ CDW …              │                               │ 5 Amount              18,400.00 [⧉]│
│                      │                               │ 6 Tax                 0.00     [⧉] │
│                      │                               │ 7 Text  AceApplications Inv. 5787 [⧉]│
│                      │                               │ PO Lines                            │
│                      │                               │   4500943389 / 10   18,400.00 [⧉][⧉]│
│                      │                               │ ─────────────────────────────────── │
│                      │                               │ SAP Document [5500000___] [Confirm Recorded] │
└──────────────────────┴───────────────────────────────┴─────────────────────────────────────┘
          [Record a Batch…]                                        Ctrl+J next · Ctrl+Enter confirm
```

- **Layout:** `.s4-split[data-layout="list-detail"][data-resizable]`.
  - The list pane is the Ready invoices, oldest first (`.s4-list`,
    segmented rows: vendor, invoice #, amount, days waiting).
  - The detail pane holds the viewer and the copy column side by side.
    That is a CSS grid in the app's own class, not a nested split.
  - Collapsing the list (double-click the grip, or Ctrl+B) gives the PDF
    and the boxes the whole second monitor.
- **Copy boxes** (`.ap-copy`, §6.1), in the order SAP's invoice screen
  asks for them, numbered. The exact fields and order come from mapping
  SAP's screens with Arko first (`AP_Plan.md` §13 item 5).
  - Clicking anywhere on a box copies its value.
  - The box shows "Copied" (its icon swaps to `check` for a moment) and
    the **next box is marked as next**. Working down SAP's screen means
    clicking down the column without hunting.
  - PO lines have two boxes each: the **PO number** and the **amount**
    (those are what is typed into SAP). The PO item (line) number is shown
    beside the PO number as plain text, not copyable (Arko, November 22).
  - **Every value can be edited here** (Arko: "even in the ready to
    record tab I'd like to be able to edit stuff just in case"). Each box
    has an Edit button (and F2): the box turns into its field in place,
    with the same checks as the invoice page; Enter saves through the store
    with history and an Undo snackbar, Esc cancels. Editing an amount, PO
    or company re-runs the flags, so the invoice can leave Ready to Record
    if GR no longer covers it (the Ready to Record rule, Decisions 48; a status
    set by hand stays as set, shown "set by hand").
  - A non-PO invoice shows its GL lines instead, with one **Copy Lines**
    button. It copies the lines in the column layout SAP's line grid
    accepts, if the mapping finds one.
- **SAP Document box** (`.ap-sapdoc`, §6.2): type 5500… and press
  **Confirm Recorded** (Ctrl+Enter). Python then:
  1. checks the number's shape and that it is unique;
  2. sets Recorder and Date Recorded (you, today);
  3. stamps the PDF and checks the stamp;
  4. moves the PDF to *Recorded in SAP Awaiting Payment*;
  5. writes history and the ledger.

  A snackbar says "Recorded 5500000758, stamped and moved" with *Undo*
  (un-record, remove the stamp from the kept original, move back). The
  next invoice opens.
- **Record a Batch…** (button and command) opens a page:
  1. paste SAP's list into a textarea;
  2. Python pairs each line with an invoice;
  3. a table shows the pairs (SAP number, date, text, the matched invoice,
     and a status: Matched / Not Found / Already Recorded / Amount
     Differs);
  4. **Record N Invoices** (filled) records the matched ones, as above,
     with a progress bar;
  5. the result lists anything stamped, moved, skipped or failed.

  Nothing unmatched is guessed.
- **Pending Match / Matched:** a recorded number SAP's Vendor Items export
  doesn't show yet is grey with the status *Pending Match*. After the next
  export load it turns *Matched* (the bank rec app's pattern).

### 5.6 Payments

- **View:** a data table of Recorded invoices awaiting payment (the same
  columns as Invoices, plus SAP Doc # and Date Recorded), with the filter
  bar. Views: *All* · *Due This Week* · *AUTOPAY*.
- **Mark Paid** on a selection (button, command, row menu): an
  `.s4-expand` opens under the selection bar with Payment Date (today),
  Paid By (you) and SAP Payment # (1500…). **Mark Paid** (filled) then:
  1. writes the payment number on the stamp's second line;
  2. checks the stamp;
  3. files the PDF in `Vendors' Files\<Vendor>\YYYY\MM YYYY` (1280:
     `YYYY\MM`).

  A snackbar offers Undo.
- **Pay a Batch…** (page): load the batch payment file (`.s4-upload`, one
  file, the layout Arko's skill reads). A pairs table follows with
  statuses, then **Mark N Paid**, as Record a Batch does.
- **A vendor with no folder** is never given one silently. Its row shows
  *Folder Needed*, and an expand offers the folder directory's candidates
  (exact or "confirm", built in M4) or *Approve a New Folder Name*.

### 5.7 Reminders

The reminder tool, without pasting.

```
┌ top app bar: Reminders · Mode [Test | Draft | Send] · [Send 9 Emails] · Confirm Sent ┐
├ people (list) ─────────────┬ email preview ──────────────────────────────────────────┤
│ J. Doe     3 PO · 1 GR  ● │ To: … CC: (manager, 3rd reminder)                         │
│ A. Smith   2 GR           │ Subject: Action Required: Invoices Missing PO / GR (…)    │
│ Held: B. Lee (emailed 11/20)│ [the email as it will look: tables, PDFs attached]       │
│ Check: no email for "K…"  │ Invoices in this email: [list with Skip toggles]           │
└────────────────────────────┴──────────────────────────────────────────────────────────┘
```

- **Layout:** list-detail split. Left, one row per person due: name,
  counts by kind, and a status word (*Ready*, *Held* (emailed in the last
  2 days), *Check* (no email address), *Sent*, *Drafted*). Right, the email
  exactly as it will be sent, rendered from the same template the sender
  uses, with the invoice lines and a Skip switch per line.
- **Mode:** a connected button group (Test / Draft / Send), since it
  chooses a value (0059). Test is the default after every app start.
- **Send N Emails** (filled; the label follows the mode: *Send Test
  Emails* / *Save N Drafts* / *Send N Emails*). Real sending is one of the
  three dialogs, because sent email cannot be undone: "Send 9 emails to 9
  people?" with *Cancel* and *Send 9 Emails*.
- **Confirm Sent** (Draft mode) finds the drafts in Outlook's Sent Items,
  as the macro does, and counts them.
- **Directory and wording** are edited in Settings → People and
  Settings → Reminders. Wording changes keep the reminder tool's rule:
  proposed, approved, then changed.

### 5.8 Metrics

- **Top:** a `.s4-chart-range` (Week / Month / Quarter / Custom) shared by
  the charts.
- **Panes:**
  - *Without PO by Requestor* (bar chart, top 10, plus a table with
    everyone);
  - *Without GR by Receptor*;
  - *By Department and Manager*;
  - *Days to PO Approval / to GR / to Record / to Pay* (stats with medians);
  - *Reminders Sent and Acted On*;
  - *Not Recorded by Company, GL and Cost Center* (the accrual table,
    with totals).
- **Every chart has Orion's built-in Table button.** Every pane has
  *Export to Excel*, which writes a new dated workbook.

### 5.9 SAP Exports

- **List:** one row per kind (Purchase Order list, Material Documents,
  Requisition to Procurement, Minor Purchasing, Vendor Items, vendor
  list). Each row shows the file, its date, its row count and a status
  word: *Today* (primary), *2 Days Old* (error), *Missing* (error).
- **Load Newest** (filled) reads the newest of each kind from `SAP
  Exports`, reworks every open invoice's flags, and reports what changed
  ("4 invoices now Ready to Record, 1 PR became a PO"), with each item
  linking to its invoice.
- **When exports are older than today,** a banner on the Dashboard says
  so, the status bar's export date turns error-toned, and every GR result
  reads "as of <date>".

### 5.10 Settings

A view, never a dialog (0062), opened with Ctrl+comma.

- **Layout:** categories on the left (a list-detail split) with a search
  across them. Each change applies at once, with Undo.
- **Categories:**
  - *Appearance* (theme and contrast);
  - *Folders* (sandbox or live root, intake folder, the four companies'
    AP folders; each shown with its full path and a "found / not found"
    status);
  - *People* (Directory, managers, editors);
  - *Reminders* (sender, CC, days between reminders, the manager-copy
    rule, wording);
  - *Vendor Folders* (the directory and approvals);
  - *Rules* (tolerance and company map, shown read-only with where they
    are kept);
  - *Editing* (who holds editing, *Hand Over*);
  - *Updates* (version, check, the GitHub token status: set / expires on;
    the token itself is never shown);
  - *About* (versions, the credit "Solar icons by 480 Design (CC BY 4.0)",
    the Inter licence).

---

## 6. Elements the app makes itself

Orion has none of these (checked against `components/`). Each lives in
`ui/app/ap.css` and `ui/app/elements/*.js` and follows Orion's rules.
Each is a candidate to propose to the Orion repo later, with Arko's OK,
if a second app would want it.

### 6.1 Copy box (`.ap-copy`)

- **Look:** a filled pill the size of a text field, with the label above
  as Orion's text field has it. The value is in `.s4-num`, selectable. A
  trailing `.s4-icon-button` with the `copy` icon has `aria-label="Copy
  Invoice Date"` and `data-tooltip="Copy"`, and the number is at the start.
- **Behaviour:**
  1. a click on the box or the button, or Enter or Space when focused,
     copies the value **through Python** (`AP.api.copy(text)`, Windows
     clipboard), because the browser clipboard can be refused in a
     WebView;
  2. the icon swaps to `check` for about 1.8 seconds (Orion's State
     pattern, as `.s4-code` does) and a polite live region says
     "Copied";
  3. the next box gets `data-next`, which tints it with
     `secondary-container`.

  It never relies on colour alone: the next box also shows the word
  "Next".
- **Commands:** each box's copy is also a command ("Copy Invoice Date"),
  so it is in the palette and the right-click menu.

### 6.2 SAP document box (`.ap-sapdoc`)

- **Look:** modelled on the bank rec app's `SapDocBox`. A text field
  (placeholder "SAP Document #", `inputmode="numeric"`) joined to its
  button: **Confirm Recorded** for 5500…, **Mark Paid** for 1500….
- **Checks** on leaving the field: the number's shape (10 digits, 5500… or
  1500…), unique in the book, and the year. An error shows as the field's
  own error text.
- **After confirming:** the box shows the number with a status pill,
  *Pending Match* (neutral) or *Matched* (primary), and a small edit
  button to correct it (with history).

### 6.3 Match panel (`.ap-match`)

- **For each invoice line:** the vendor's PO lines in a compact table:
  - PO / item, short text, status (*Approved* / *Awaiting Approval* /
    *Hold*);
  - Ordered, Delivered, Invoiced and Open GR, right-aligned;
  - other open invoices on the line.
- **Choosing a line** (a radio or checkbox per line) shows the **GR check**
  in words under the table:

  > Open GR 18,400.00 − net 18,400.00 = 0.00, within the tolerance
  > (25.00) → **GR in place**

  The result is the engine's calculation, returned from Python. The
  screen never computes it.
- **PRs printed on the invoice** show what they became, from the
  requisition exports.
- **AWS and other multi-line invoices:** one block per line, each with its
  own PO, amount, requestor and result.

### 6.4 GL line editor (`.ap-lines`)

- **For non-PO invoices.** Rows of GL, Amount, Text, Cost Center or WBS
  (a toggle per row, never both), Assignment, and Tax where the GL needs
  it.
- **Add Line** adds a row; removing a row offers Undo.
- **The foot reads** *Invoice Total · Allocated · Left to Allocate*
  (Orion's meter can show the allocated share). *Copy Lines* and *Add
  Invoice* only work when it adds up.
- **Suggested coding** from the vendor's earlier invoices is marked
  (§6.5). *Remember This* saves a rule for the vendor, as in the bank rec
  app.

### 6.5 Suggestion mark (`.ap-suggested`)

- **On any field filled by a suggestion:** a small `sparkle` icon at the
  label, the field tinted with `secondary-container`, and a tooltip saying
  where it came from ("From the PO's receptor", "Printed on the PDF").
- Changing or accepting the value (Enter, or the person's own edit) clears
  the mark. Clicking the mark shows the source.
- The mark is never colour alone; the icon and the tooltip say it.

### 6.6 PDF viewer (`.ap-viewer`)

- **PDF.js** (`ui/vendor/pdfjs/`, pinned) renders each page to a canvas,
  with its text layer, so text can be selected, searched and copied.
- **Only pages near the screen are drawn.** Every page has a box of its exact
  size from the start (so the scrollbar is right); a page gets its canvas and
  text layer when it comes within about one and a half screens, and a few
  far ones are kept, the rest dropped. A zoom stretches the old picture until
  the sharp one is ready and keeps the reading position. Search reads the
  text of all pages without drawing them, so it finds and scrolls to a match
  on a page that is not drawn yet.
- **Bytes come from Python** (`AP.api.pdf(doc_id)`), never from a file URL,
  so the viewer works however the page is served.
- **Toolbar** (a solid docked toolbar: Orion icon buttons and a connected
  button group, never glass):
  - page n of N with Previous / Next;
  - zoom: Fit Width | Fit Page | 100% (button group), Ctrl+= / Ctrl+−;
  - rotate (a Solar icon added with `S4.icon.add`; rotation is for viewing
    only, never saved);
  - search (an `.s4-search` that highlights matches);
  - **Open in Acrobat** (the default PDF app).
- **Surfaces:** the canvas area is `surface-container`, and pages sit on
  it with the paper's own white in both modes. The viewer never inverts
  the PDF.
- **States:** loading (skeleton page), a file still syncing ("Waiting for
  OneDrive…" with Retry), a password-protected or broken PDF (an empty
  state with *Open in Acrobat*).
- **Keyboard:** PageUp / PageDown, Home / End, Ctrl+F (search in the
  PDF while the viewer has focus).

### 6.7 Email preview (`.ap-email`)

The reminder exactly as Outlook will show it, rendered from the same HTML
template the sender uses. It sits inside an Orion pane as a framed
document, read-only, and is not restyled by Orion.

---

## 7. How the screens talk to Python

```
 ┌──────────── WebView2 (pywebview window) ────────────┐        ┌────────────── Python ──────────────┐
 │ index.html: Orion + brand.css + ap.css               │        │ ap.app.window   (pywebview start)  │
 │ ui/app/api.js  ── AP.api.method(args) ──────────────►│ js_api │ ap.app.bridge   (thin: JSON in/out)│
 │   (Promise; JSON; money as strings)                  │◄────── │ services: intake, flags, record,   │
 │ AP.on('event', fn)  ◄── evaluate_js('AP.emit(…)') ───│        │   pay, remind, metrics, exports    │
 │ views/*.js render with Orion markup + S4.init()      │        │ engine: exports, match_rules, …    │
 └──────────────────────────────────────────────────────┘        │ io: store (SQLite), files, pdf,    │
                                                                 │     outlook, ledger, clipboard     │
                                                                 └────────────────────────────────────┘
```

- **One bridge class** (`ap.app.bridge.Api`), exposed to the page as
  `pywebview.api`:
  - each method is short: it validates its input with pydantic, calls a
    service, and returns `model_dump(mode="json")`, with Decimal as a
    string and dates as ISO strings;
  - errors return `{ error: { code, message } }`, never a traceback;
  - long jobs (loading exports, a batch, sending) run in a worker thread
    and report progress with `AP.emit('progress', …)`.
- **`ui/app/api.js`** wraps it so every view calls `await AP.api.x()`. In a
  plain browser (tests, screenshots, the cloud) it switches to
  **`ui/app/mock/`**, synthetic data with the same shapes. Every screen
  can then be built, shown and checked without Windows, Outlook or real
  data.
- **Python to page:** `window.evaluate_js("AP.emit('name', payload)")` for:
  - intake folder changes;
  - export loads;
  - editing taken by someone else;
  - window state;
  - progress.
- **Serving the page:** pywebview's own local server, bound to
  `127.0.0.1` on a random port, serves only the static `ui/` files. Data
  never travels over it; it goes only through `js_api`. P1 confirms this
  setup (it also makes PDF.js's worker and the clipboard behave). If
  `file://` works as well, the server is dropped. `CLAUDE.md`'s "never over
  a network port" means no data endpoint and nothing reachable from
  another machine.
- **Files dropped on the window:** pywebview's drop event gives the real
  file path. A PDF dropped on the Intake screen is **copied** into the
  intake folder (never moved from Outlook), then listed. This adds to
  dragging into the folder; it does not replace it.

---

## 8. Files in the repo

```
ui/
  index.html                 the one page: shell, views, pages
  app/
    ap.css                   the app's own elements and layout (tokens only)
    ap.js                    boot: theme restore, commands, menus, rail, status bar
    api.js                   bridge to Python, or the mock in a browser
    commands.js              the one S4.commands list (§12)
    views/                   dashboard.js, intake.js, invoices.js, invoice.js, ready.js,
                             payments.js, reminders.js, metrics.js, exports.js, settings.js
    elements/                copy.js, sapdoc.js, match.js, lines.js, suggested.js, viewer.js
    mock/                    synthetic data for the browser and the checks
  vendor/
    orion/                   orion.css, orion.js, icons.js, inter-variable.woff2, brand.css,
                             shell-bridge.js, VERSION (Orion commit), LICENSES
    pdfjs/                   pdf.min.mjs, pdf.worker.min.mjs, VERSION, LICENSE
src/ap/app/                  window.py, bridge.py, events.py (after the P1 rename)
scripts/update_orion.py      copies Orion's built files from a checkout at a given commit,
                             regenerates brand.css with brand.mjs, writes VERSION
```

- `m3color.js` is left out: the brand file holds the only colours, as
  Orion allows.
- `index.html` follows Orion's page shape:
  1. a head script restores `data-theme` from `localStorage['ap-theme']`
     before the first paint;
  2. `orion.css` is linked, then `brand.css`, then `app/ap.css`;
  3. scripts load in this order: `icons.js`, `orion.js`, `shell-bridge.js`
     after the shim, then the app.
- Views insert markup and call `S4.init(container)` afterwards, as Parley
  does.

---

## 9. Keyboard

Orion's standard keys, plus AP's own. All are in Help → Keyboard Shortcuts
(Ctrl+/).

| Keys | Command |
|---|---|
| Ctrl+K | Command palette |
| Ctrl+N | New Invoice (Intake) |
| Ctrl+Enter | Add Invoice (Intake) · Confirm Recorded (Ready) · Mark Paid (Payments) |
| Ctrl+J / Ctrl+Shift+J | Next / Previous file or invoice |
| Ctrl+F | Find (the view's search; in the viewer, search the PDF) |
| Ctrl+Z / Ctrl+Shift+Z | Undo / Redo the last change |
| Ctrl+B | Show or hide the sidebar or the list pane |
| Ctrl+Alt+I | Show or hide the inspector |
| Ctrl+1 … Ctrl+7 | Go to Dashboard … Metrics |
| Ctrl+comma | Settings |
| Ctrl+E | Make AP Spreadsheet |
| Ctrl+Shift+C | Copy Text (`Vendor Inv. #`) |
| Ctrl+Shift+O | Open in Acrobat (the selected invoices) |
| Alt+1 … Alt+9 | Copy box 1 … 9 (Ready to Record, while AP is in front) |
| F5 | Load Newest SAP Exports |
| Shift+F10 | Right-click menu of what is focused |

Shortcuts without Ctrl never fire while typing. A shortcut on its own is
never the only way to do something: each also has a button or menu item.

---

## 10. Motion and glass

- **Orion's patterns only,** never hand-written:
  - shared axis between views;
  - Pop for panels and the three dialogs;
  - Reveal for expands and table details;
  - State for the copy box's check;
  - Follow for menus.

  Energy is calm. Reduced motion is honoured by Orion.
- **Glass only where Orion puts it:** menus, the palette, tooltips,
  snackbars, panels and dialogs. The title bar, sidebar, inspector, status
  bar, viewer toolbar, tables, panes and copy boxes are solid.

---

## 11. Dialogs (the only three)

| Dialog | Question | Answers |
|---|---|---|
| Send reminders | "Send 9 emails to 9 people?" | Cancel · Send 9 Emails |
| Take over editing | "Take over editing from <name>? Their unsaved work is kept separately." | Cancel · Take Over |
| Update and restart | "Restart AP to update to 0.4.0? Your work is saved and backed up first." | Later · Restart and Update |

Everything else either happens at once with Undo, expands in place, or is
a page. Voiding an invoice, un-recording, moving a file back and removing
a line are all undoable, so none of them is a dialog.

---

## 12. Commands and menus

All in `ui/app/commands.js`, one `S4.commands.add([...])`. The menu bar is
`S4.commands.menu('ap', …)`:

| Menu | Items |
|---|---|
| **File** | New Invoice · Make AP Spreadsheet · Make Month-End Register… · Load Newest SAP Exports · Open Intake Folder · Hand Over Editing · Settings · Exit |
| **Edit** | Undo · Redo · Cut · Copy · Paste · Find |
| **View** | Show Sidebar · Show Inspector · Show Status Bar · Zoom (PDF) · Theme ▸ |
| **Invoice** | Add Invoice · Open in Acrobat · Open Selected in Acrobat · Not an Invoice ▸ · Use Selection as ▸ (Invoice No., Invoice Date, Amount, PO) · Copy Invoice No. · Copy Text · Show in Folder · Confirm Recorded · Mark Paid… · Void · Add Flag… |
| **Go** | Dashboard · Intake · Invoices · Ready to Record · Payments · Reminders · Metrics · SAP Exports · Next · Previous |
| **Help** | Keyboard Shortcuts · Check for Updates · About AP |

- **Right-click menus** are made from the same commands:
  `S4.commands.menu('invoice-row', [...])`, `('viewer-selection', [...])`,
  `('intake-file', [...])`.
- **Commands are disabled, never removed,** when they don't apply
  (`enabled()`). Call `S4.commands.refresh()` after each change of state.

---

## 13. Checking each screen

Before any screen's PR:

1. **Orion's page checker** on the mock build: `node <orion>/skill/orion/scripts/check.mjs ui/index.html#<view>`,
   for each view and page (it checks only the view showing on load, so
   each is opened in turn). It reports:
   - console errors;
   - unknown icons;
   - sideways scroll;
   - text below WCAG AA, including on glass;
   - icon buttons without names;
   - dialogs that aren't questions or that hold forms;
   - app CSS with literal colours, `!important`, raw durations, glass on
     content or bare element selectors.

   Zero errors are required.
2. **Screenshots** at 1920 × 1080 and 2560 × 1440, light and dark (the
   two monitors the app is made for, Arko, November 22; Orion's checker
   saves 1280 and 390). Both sizes are laid out on purpose: at 1440 the
   panes use the extra width (wider form and copy column, more list rows),
   they are not just stretched. The chrome only shows from 840 wide, so it
   is checked at desktop size by eye.
3. **By eye:** one filled button per area, Title Case labels, status
   words, the placement ladder, nothing focused by itself, both themes.
4. **Keyboard pass:** every action reachable without a mouse; Tab order;
   Shift+F10 menus.
5. **The UI consistency check:** a separate agent compares the new screen
   with the screens already built (layout, components, wording) and
   reports differences before the PR.
6. **Python side:** every bridge method has tests with synthetic data;
   anything touching money, stamps, moves or the record also gets the
   independent review (`CLAUDE.md`).

---

## 14. Building the screens (fits `HANDOFF.md`)

| Piece | Screens and elements |
|---|---|
| **P1** | Window (frameless try), shim and bridge, `index.html` shell: title bar with menu bar, rail with every destination as an empty view with its empty state, status bar, Settings → Appearance and About, the PDF viewer element on a made-up PDF, `api.js` with the mock, `scripts/update_orion.py`, brand file. Checker clean |
| **P2** | Invoices view (filter, table, inspector), invoice page (Details, History), Make AP Spreadsheet |
| **P3** | Intake (queue, viewer, form, suggestion mark, checks banner, Not an Invoice, drop onto the window) |
| **P4** | SAP Exports view, flags everywhere, match panel on the invoice page, Dashboard |
| **P5** | Ready to Record (copy boxes, SAP document box, Record a Batch page), GL line editor |
| **P6** | Payments view, Mark Paid expand, Pay a Batch page, Folder Needed |
| **P7** | Reminders view, email preview, the send dialog, Settings → People and Reminders |
| **P8** | Metrics view, month-end register, parity check results on the Dashboard |
| **P9** | Settings → Updates, the update banner and dialog |

When the shell is in place (P1), its look is the reference every later
screen is compared with.

---

## 15. Picks (all confirmed by Arko, November 22)

All seven picks below were confirmed. On 4 Arko added: a quick way to open
a PDF in Adobe, several at once for comparing, and tabs to explore later
(§3.2).

1. **Frameless window** with Orion's title bar and window buttons (§3.3).
   *Pick:* yes, falling back to Windows' own title bar if dragging or
   snapping misbehaves.
2. **Dials** (§2.2): firm corners, calm motion, tonal buttons, neutral
   grey, Inter. *Pick:* yes; close to the bank rec app's calm, neutral
   look.
3. **The intake queue in the sidebar** as a list of files, plus Previous /
   Next (§5.2). *Pick:* yes.
4. **Invoices open as pages,** not as several document tabs (§3.2).
   *Pick:* pages; tabs later if wanted.
5. **No editing inside the register table;** changes go through the
   invoice page (§5.3). *Pick:* yes, so every change gets its checks and
   history.
6. **Second monitor:** in the first version, the whole app goes on the
   second monitor while recording. Later, a *Pop Out* command could open
   Ready to Record in its own window (pywebview can open a second window).
   *Pick:* start with the whole app; add Pop Out if wanted.
7. **Dark mode** follows Windows by default (§2.2). *Pick:* yes.
