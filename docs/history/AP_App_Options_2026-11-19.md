# AP App: does it meet the goal, and the alternatives

November 19, 2026. Arko asked, before any building: does the AP App plan
(`AP_App_Plan.md`) meet the end goal, and what are the other ways? The
questions are at the end (§6).

**Outcome (Arko, the same day):** the recommendation in §5 was taken, with
one change: **stage 1 never writes the spreadsheet.** It is a helper where
he pastes rows in and matches visually; the spreadsheet stays the record
until stage 2. Also agreed:
- the SAP entry helper, on the bank rec app's principles but mapped to
  SAP's invoice screens;
- *Make AP Spreadsheet* on demand, and the dashboard.

Other answers:
- SAP's AP integration has no date;
- the shared database waits until stage 1 has proved itself;
- the SAP exports stay a manual download.

The build order is now `AP_App_Plan.md` §10 (stage 1 S1.0 to S1.6, stage
2 S2.0 to S2.6). The A0 to A8 names below are the earlier numbering.

---

## 1. The end goal

What Arko has asked for, plus what is implied by the situation:

| # | Goal | Source |
|---|---|---|
| G1 | **Quick three-way matching:** invoice, PO, goods receipt | Arko |
| G2 | **One place for every incoming invoice** | Arko |
| G3 | **Track recording and payment** (SAP numbers, who, when) | Arko |
| G4 | **PDFs stamped and moved by themselves** when an invoice is recorded or paid | Arko |
| G5 | **Reminder emails** sent from the same place | Arko |
| G6 | **Arko and his manager both edit** (one at a time); others view | Arko |
| G7 | **A native Windows app in S4 Orion** | Arko |
| G8 | **Less clerical time per invoice**, in total, not only in matching | implied: the reason for the project |
| G9 | **No new mistakes:** no wrong GR = Yes, no lost or mis-filed PDF, a trail of who did what | hard rules, §1.4 of the first plan |
| G10 | **Keeps running without Azure, the Claude API or a server** | November 19 |
| G11 | **Can be kept going** by Arko with Claude's help, and does not strand the team if he is away or leaves | implied |
| G12 | **Worth the effort before SAP's own AP integration arrives**, and hands over cleanly when it does | November 19 ("in the future, a more in-depth SAP integration") |

---

## 2. Does the plan meet it?

| Goal | Verdict | Why |
|---|---|---|
| G1 matching | **Yes**, its strongest part | The match screen puts the PO lines, open GR and the GR check beside the PDF. That is the weak spot in the backtest (PR/PO right 42%) |
| G2 one place | **Yes** | Inbox plus the AP book |
| G3 tracking | **Yes** | SAP numbers typed or pasted, with a history of every change |
| G4 stamp and move | **Yes** | On the click that records or pays, with the checks already built and reviewed in M4 |
| G5 reminders | **Yes, if** classic Outlook stays | It uses the same route as the macro. The new Outlook has none (question 6 of the plan) |
| G6 two editors | **Yes, with the plan's biggest risk** | It works by passing a database file through OneDrive (§3 of the plan). That is home-made, so it needs careful testing |
| G7 native and Orion | **Yes** | Option A, confirmed |
| G8 less time overall | **Partly** | Matching, filing, stamping and chasing get faster. **The SAP entry itself does not**, and it is probably the longest step per invoice. Invoice fields are typed by hand unless the rules or a Claude session pre-fill them. See gaps 1 and 2 |
| G9 no new mistakes | **Yes** | Code decides GR, every file action is checked and logged, nothing is deleted, there is a full history. Better than the tracker, which has no history |
| G10 no Azure / API / server | **Yes** | Runs on the laptops and SharePoint sync only |
| G11 can be kept going | **Risk** | A custom app maintained through Claude by one person. If Arko is away for a month, nobody else can fix it. The tracker, by contrast, anyone can open. See risk 2 |
| G12 worth it before SAP | **Unknown** | It depends on when SAP's AP integration comes and what it covers (question 14). If that is within a year, most of the build is thrown away |

### 2.1 Gaps worth adding to the plan

1. **An SAP entry helper.** On the Record screen, the invoice's fields
   are laid out in the order SAP's invoice entry asks for them, with a
   copy button on each: vendor, invoice #, date, amount, tax, PO and line,
   GL and cost centre. It does not post anything; it saves the retyping and
   the typos. This is the biggest time gain the plan is missing.
2. **Fresh SAP exports without the daily routine.** Matching is only as
   good as the four exports, and today someone downloads them by hand.
   If SAP can save them to a folder on a schedule (a background job or a
   saved variant), every match is current without anyone thinking about
   it. That is a question for whoever runs SAP (question 17).
3. **A dashboard for the manager:** open invoices by status and age,
   pending by owner, oldest items, the GR variances, and this month's
   received-not-recorded total (useful for month-end accruals). Orion has
   the stat, chart and table pieces for it.
4. **Reading from a phone.** The desktop app is Windows only. The Excel
   view in SharePoint (plan §3.5) is how the manager checks on the go;
   keep it, even once everyone has the app.
5. **A way out at every stage.** At any time, one click exports the whole
   book, with its history, to Excel. If the app is ever dropped, or SAP
   takes over, nothing is stuck inside it.

### 2.2 The risks that matter most

1. **Passing the book through OneDrive** (G6). The plan's design never
   lets two laptops write the same file, but it depends on OneDrive
   syncing within minutes. OneDrive can pause, lag or sync a conflicted
   copy. Mitigation: the app waits for the exact version before taking
   editing, keeps daily backups, and is tested on both laptops (A7). The
   real fix is a shared database (alternative D).
2. **One-person dependence** (G11). The app becomes the record that the
   team and his manager rely on. Mitigation: keep the Excel view and the
   full export, write a one-page "if the app is down" procedure (go back
   to the last Excel view), and keep the code, the build and the releases
   in GitHub so anyone with Claude can pick it up.
3. **Size** (G12). Ten pieces (A0 to A7 plus A0b and A1b). A rough guess
   is 20 to 30 build sessions with their reviews, several times what
   M1 to M6 took. Mitigation: build in the order that pays first, and stop
   when it is enough (§5).
4. **Classic Outlook** (G5). Microsoft is moving people to the new
   Outlook, which has no route for a program on the laptop. If that
   happens, reminders fall back to drafts saved as files for a person to
   send.

---

## 3. The alternatives

### A. The plan: Windows app in Orion, with its own AP book

As in `AP_App_Plan.md`. Meets G1 to G10; risks on G11 and G12.

### B. Workbench on top of the tracker

The same Windows app in Orion, but **the tracker stays the record.** The
app reads the tracker and the exports, and does the matching, stamping,
moving and reminders. It writes its results back into the tracker
**through Excel itself** (the way the Beta tracker was changed without
losing its slicers, `DATA_PROFILE.md`), never through a file library.

- **Several people:** free. The tracker already sits in SharePoint, so
  the manager edits it in Excel, at the same time if need be, and on a
  phone. There is no file to pass between laptops.
- **What you lose:** the history of changes (only Excel's version
  history), strict checks on what is typed, and the "one place" feel,
  because the record is still a spreadsheet anyone can break. Writing
  into a workbook that others may have open is fiddlier than writing a
  database; a write can fail when the file is locked, and has to be
  retried.
- **What it needs:** hard rule 3 changed from "never write the tracker"
  to "write it only through Excel, with a backup first". It also needs a
  fixed ID column in the tracker (the first plan's *Agent Row ID*, §3.2),
  so the app always finds the right row and never goes by position.
- **Size:** about half of A (no book, no publishing, no hand-over).

### C. Microsoft 365: SharePoint list, Power Apps, Power Automate

The invoices live in a **SharePoint list**. A **Power App** gives the
screens; **Power Automate** sends the reminders through Outlook and moves
files in SharePoint.

- **Several people:** the best of all options. Real multi-user editing,
  permissions, version history and phone access, run by Microsoft.
- **What you lose:** native Windows and Orion (G7). Power Apps has its own
  look. Stamping PDFs needs a paid add-on connector or our script on the
  laptop. The GR arithmetic, the PR/PO rules and the matching would be
  rewritten in Power Fx, so the tested Python engine is not used.
  Claude can write formulas but cannot build in the Power Apps studio for
  you, so you would do the clicking.
- **What it needs:** IT to allow Power Apps and Power Automate (included
  in most Microsoft 365 plans with the standard connectors; the premium
  ones cost extra per user). If "no Azure" also covers the Power
  Platform, C is out (question 15).

### D. The plan, with a shared database from IT

Option A, except the AP book lives in a **database on a company server**
(for example a SQL Server IT already runs) instead of being passed through
OneDrive. Both laptops connect to it directly.

- **Several people:** solid, with no sync risk. The single-editor lock
  becomes a simple row in the database.
- **What it needs:** IT to provide the database and access from both
  laptops (and from home over VPN). It is not Azure, but it is a server
  someone must run and back up (question 16).
- **Size:** the same as A, and a little simpler (no publish or hand-over
  of files). The plan already keeps the store behind one interface, so A
  can switch to D later without rewriting the screens.

### E. Finish the agent as built

Keep M1 to M6: the command-line program, run from a Claude Code session,
writing *one AP Review workbook* that you update (the piece paused on
November 19), with the reminder macro change.

- **Cheapest by far:** one or two pieces.
- **What you lose:** a matching screen (you match in Excel with the
  candidates listed), native Windows, Orion, a place for the manager
  other than the tracker. Each run uses Claude.
- **When it makes sense:** if SAP's AP integration is close.

### F. Push for the SAP-side solution

The company's coming "more in-depth SAP integration for AP" is likely to
be a product that captures invoices, matches them to PO and GR inside SAP,
routes approvals and posts (SAP's own invoice capture, or an add-on such
as OpenText VIM; the company will choose). It does G1 to G5 and the SAP
entry itself, with IT supporting it.

- **What you lose:** timing and control. It comes when the company
  decides, and in SAP's look, not Orion.
- **What you can do now:** feed it. The rules we have worked out (PR/PO
  readings, tolerance, vendor names, the folder layout, the reminder
  rules) and the scorecard are exactly what such a project needs from AP.

### G. A single HTML file, like the bank rec app

The app as one HTML page in Edge, drawn in Orion, reading the exports and
the book from a folder you pick (Edge can read and write a chosen folder).

- **Nothing to install** and the same style as the bank rec app.
- **What you lose:** sending through Outlook (a web page cannot), the
  Python engine (rewritten in JavaScript), native Windows (it is a
  browser tab), and some safety around file moves. Several people: the
  same OneDrive problem as A, with fewer tools to handle it.
- Not recommended. It is listed because it is how the bank rec app works.

---

## 4. Side by side

| | A. The plan | B. Workbench on tracker | C. Power Apps | D. A + shared database | E. Finish the agent | F. SAP solution |
|---|---|---|---|---|---|---|
| G1 matching screen | ✓ | ✓ | ✓ (rewritten) | ✓ | ✗ (in Excel) | ✓ |
| G2 one place | ✓ | partly (the tracker) | ✓ | ✓ | ✗ | ✓ |
| G3 tracking | ✓ | ✓ | ✓ | ✓ | ✓ (tracker) | ✓ |
| G4 stamp and move | ✓ | ✓ | add-on or script | ✓ | ✓ (batch files) | in SAP |
| G5 reminders | ✓ | ✓ | ✓ (most reliable) | ✓ | macro | ✓ |
| G6 two editors | ✓ (sync risk) | ✓ (Excel) | ✓✓ | ✓✓ | tracker | ✓✓ |
| G7 native, Orion | ✓ | ✓ | ✗ | ✓ | ✗ | ✗ |
| G8 less time overall | good, better with gap 1 | good | good | good | some | best (posts too) |
| G9 trail, no new mistakes | ✓✓ (full history) | ✓ (weaker trail) | ✓ | ✓✓ | ✓ | ✓✓ |
| G10 no Azure, API or server | ✓ | ✓ | needs Power Platform | needs a server | ✓ | company project |
| G11 kept going without Arko | medium | good (Excel stays) | good (IT platform) | medium | good | best |
| Uses the tested engine | ✓ | ✓ | ✗ | ✓ | ✓ | ✗ |
| Build size (rough) | large | medium | medium, by hand | large | small | none for us |
| Depends on | OneDrive sync | Excel automation | IT allowing Power Platform | IT providing a database | — | the company's timing |

---

## 5. Recommendation

**A still fits what you asked for best**: it is the only option that is
native, in Orion, uses the tested engine and needs nobody's permission.
Four changes make it safer and quicker to pay off:

1. **Build in the order that pays first, and make every stage useful on
   its own,** so you can stop when SAP's integration arrives:
   1. **Matching and recording on top of the tracker first** (alternative B
      as the first stage): the match screen, the SAP entry helper, stamping
      and moving, and reminders, with the tracker still the record and
      updated through Excel. This is most of the time saved, it is useful
      within weeks, and several people keep working as they do today.
   2. **Then, only if stage 1 proves itself and SAP is still far off,**
      move the record into the AP book with two editors (the rest of A).

   Each stage ends with something you use daily, not a half-built app.
2. **Ask IT about a shared database** (question 16). If they have one,
   take D for the second stage and drop the OneDrive hand-over entirely.
3. **Add the gaps in §2.1** to the plan: SAP entry helper, scheduled
   exports, dashboard, phone reading via the Excel view, full export.
4. **Find out when SAP's AP integration is coming** (question 14).
   - Within about a year: stop after stage 1, and put effort into F
     (handing our rules to that project).
   - Two years or more: stage 2 is worth it.

What this changes in the build order of `AP_App_Plan.md` §10: A0b
(prototype) and the match screen come first, built against the tracker.
The AP book (A0), publishing (A1) and two editors (A7) move to stage 2.
The plan is not rewritten until Arko picks.

---

## 6. Questions for Arko

Numbered after the plan's §12. Each with Claude's pick.

14. **SAP's AP integration.** Do you know roughly when it is expected and
    what it will do (invoice capture, matching, approvals, posting)?
    *Pick:* find out before stage 2. It decides whether stage 2 is worth
    building.
15. **Power Platform.** Does "no Azure" also rule out Power Apps and Power
    Automate? *Pick:* only worth asking if Orion and native are less
    important to you than a shared, IT-backed record. Otherwise skip C.
16. **A shared database.** Could IT give you a database on a company
    server (for example SQL Server) that both laptops can reach? *Pick:*
    ask. If yes, stage 2 uses it (D).
17. **Scheduled SAP exports.** Can SAP save the four exports to a
    SharePoint folder by itself each morning (a scheduled job or
    variant)? *Pick:* ask whoever runs SAP. It makes every match current
    without anyone downloading anything.
18. **Staging.** Do you agree with the order in §5: matching and recording
    on top of the tracker first (writing it through Excel, with a backup
    before each write), and the AP book with two editors second?
    *Pick:* yes, because it pays first and keeps a way out.
