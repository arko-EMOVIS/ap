# One settings file (planned, not built)

Arko, December 25, 2026: keep what changes in a file on the computer, which the skill and AP both read, so an everyday
change needs no new skill. Prepare it and make the switch easy. Build it when Arko says so, after some days of real use.

## What it is

`ap-settings.json` in `AP Matching Data`. **AP writes it, on a Settings page; Claude's run only reads it** (hard rule 2).
Only values go in it. The matching steps and the script stay in the skill: the folder is shared, and a rule must
be tested in the engine and the skill together (CLAUDE.md, Code).

| Setting | Today |
|---|---|
| Cloud account owners and their POs; cloud vendor IDs | `ap-setup.json`, and again in `ap_match.py` |
| Closed projects and where replacements are raised | `ap-setup.json`, and again in `ap_match.py` |
| Vendor folder names, tax GLs | `ap-setup.json` only |
| Tolerance (percent and cap), age at which a PO is too old | in the engine, and again in `ap_match.py` |
| Notes about one PR, PO or vendor ("for a later invoice") | in the skill's text |

## The switch

1. **AP first.** At the first start without `ap-settings.json`, AP makes it from `ap-setup.json` and today's values, so the
   answers do not change and nothing is typed again. `ap-setup.json` stays as it is.
2. **The skill, once.** `ap_match.py --settings ap-settings.json` replaces its own lists. Without the option it works as
   today, so the old and new skill both work with the old and new AP, in either order.
3. **The daily task's text** gets the file in its read-only list. Arko pastes it once: a task tied to a computer cannot be
   changed from a cloud session.
4. **To go back:** remove `ap-settings.json`. Both use `ap-setup.json` and their own values again.

## Rules for the build

- A file that cannot be read: use the last good copy (AP keeps one in its cache; the run finds one in
  `ap-results.json`, which records the settings it used) and say so. Never fall back in silence, never replace the file with an empty one.
- AP says when the last run used other settings than it does now, because the two may then differ until the next run.
- A value out of range (a tolerance of 50) is refused where it is typed. Every change is in History, with Undo.
- Real names, PO numbers and GLs only in the file, never in git.
- **Done means:** with the file made in step 1, the engine and the skill give the same answers as before on the made-up company and on
  the last real run; with one owner, one project and the tolerance changed, both still agree with each other.
- Independent review: yes (arithmetic, a data file).

**To ask Arko when it starts:** should a note only be shown, or also stop a suggestion? Claude's choice: stop it, as Dismiss does.
