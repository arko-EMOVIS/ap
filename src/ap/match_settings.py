"""``ap-settings.json``: what a person sets for the matching, in Settings (docs/SETTINGS.md).

``{"version": 1, "settings": Setup}``. AP is its only writer; Claude's run reads it.

- The first time AP makes it from ``ap-setup.json`` and the numbers in ``Setup``, so no answer
  changes. ``ap-setup.json`` is only read. Without a readable one no file is made: an empty one
  would hide it for good.
- After that a missing file is never made again from ``ap-setup.json``: AP goes on from its own
  last good copy.
- A file that is not exactly right (a field missing or misspelt, text or true for a number) is
  kept beside a new one, made from that copy.
- A person changes one item at a time (``Item``), and Undo puts that item back only while it still
  has the value it was given.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from ap.errors import APError, NotSaved
from ap.folders import COMPANIES, SETTINGS, SETUP
from ap.io.jsondoc import JsonDoc
from ap.io.safe import WriteArea
from ap.model import RefNote, Setup, SharedGroup, UsedSettings

log = logging.getLogger(__name__)

WHAT = "The settings file"
FROM_SETUP = (
    "closed_wbs", "current_wbs", "cloud_vendor_ids", "cloud_groups", "vendor_folders", "tax_gl",
)  # fmt: skip
FIELDS = tuple(k for k in Setup.model_fields if k != "version")

LoadSetup = Callable[[], tuple[Setup, list[str]]]


def understood(raw: Any) -> Setup | None:
    """The settings, or None when any of it is not what it should be: a field that is missing or
    misspelt never gets a default. Fields AP does not know beside the others, also those of one
    owner or note, are from a newer AP and left alone."""
    if not isinstance(raw, dict) or not all(k in raw for k in FIELDS):
        return None
    for name, model in (("cloud_groups", SharedGroup), ("notes", RefNote)):
        for x in raw[name] if isinstance(raw[name], list) else ():
            if not isinstance(x, dict) or not all(k in x for k in model.model_fields):
                return None
    try:
        return Setup.model_validate(_tidy(raw), strict=True)
    except ValidationError:
        return None


def _tidy(raw: dict[str, Any]) -> dict[str, Any]:
    known = {k: raw[k] for k in FIELDS if k in raw}
    for name, model in (("cloud_groups", SharedGroup), ("notes", RefNote)):
        if isinstance(known.get(name), list):
            known[name] = [_known(x, model) for x in known[name]]
    return known


def _known(raw: Any, model: type) -> Any:
    if not isinstance(raw, dict):
        return raw
    return {k: v for k, v in raw.items() if k in model.model_fields}


def content(setup: Setup) -> dict[str, Any]:
    return {"version": 1, "settings": setup.model_dump(mode="json", exclude={"version"})}


# -- the file --------------------------------------------------------------------------------------
class _Doc(JsonDoc):
    """A ``JsonDoc`` that starts from ``ap-setup.json``, never from nothing."""

    def __init__(self, *args: Any, setup: LoadSetup, **kw: Any) -> None:
        super().__init__(*args, section="settings", kind=dict, what=WHAT, **kw)
        self._load_setup = setup
        self.setup_notes: list[str] = []  # why ap-setup.json could not be used, when it was needed
        self.set_aside = False  # and nothing has taken its place yet
        self.saving = False  # a person's change, not a refresh

    def _parse(self, data: bytes) -> dict[str, Any] | None:
        raw = super()._parse(data)
        if raw is None or type(raw.get("version")) not in (int, float):
            return None
        if self._newer(raw) or understood(raw["settings"]) is not None:
            return raw
        return None

    def _remember(self, data: bytes) -> None:
        """Not one from a newer AP that this one cannot use: the copy before it still helps."""
        raw = self._parse(data)
        if raw is not None and understood(raw["settings"]) is not None:
            super()._remember(data)

    def made(self) -> dict[str, Any] | None:
        """What the first file holds; None when ``ap-setup.json`` is not there or not readable."""
        setup, self.setup_notes = self._load_setup()
        if self.setup_notes:
            return None
        return content(Setup(**{k: getattr(setup, k) for k in FROM_SETUP}))

    def _empty(self) -> dict[str, Any]:
        return self.made() or content(Setup())

    def _start_again(self) -> dict[str, Any]:
        good = self._from_backup()
        start = good or self.made()
        if start is None and not self.saving:  # a new file would hide ap-setup.json for good
            raise NotSaved(f"{WHAT} cannot be read, and AP has no copy of it.")
        kept = self.area.set_aside(self.path, f"{self.now():%Y-%m-%d %H%M%S}")
        self.set_aside = True
        log.error("%s could not be read; kept as %s", self.path.name, kept.name)
        since = "its own last copy." if good else self.without_copy()
        self.kept.append(
            f"{WHAT} could not be read. It is kept as “{kept.name}”, and AP went on from {since}"
        )
        self.problem = ""
        return start or content(Setup())

    def without_copy(self) -> str:
        if self.made() is not None:
            return f"{SETUP}, without the changes made in Settings: check them."
        return "its standard values, with no cloud accounts or closed projects: enter them again."


class SettingsStore:
    def __init__(
        self,
        area: WriteArea,
        folder: Path,
        backups: Path,
        *,
        setup: LoadSetup,
        now: Callable[[], datetime] = lambda: datetime.now().astimezone(),
    ) -> None:
        self.area, self.folder, self.backups, self.now = area, folder, backups, now
        self.doc = _Doc(area, folder / SETTINGS, backups, setup=setup, now=now)
        self._copies: list[str] = []

    # -- reading ---------------------------------------------------------------------------------
    def load(self) -> Setup:
        """The settings now. Never raises and never writes."""
        self.doc.setup_notes = []
        raw = self.doc.read()
        found = understood(raw["settings"])
        if found is None:  # from a newer AP, in a shape this one does not know
            found = understood((self.doc._from_backup() or self.doc._empty())["settings"])
            self.doc.problem = (
                f"{WHAT} is from a newer version of AP. This one cannot read it and uses the last "
                "settings it knows: update AP."
            )
        elif self.doc.problem and self.doc._from_backup() is None and self.doc.path.exists():
            self.doc.problem = (
                f"{WHAT} cannot be read, and AP has no copy of it. For now AP uses "
                f"{self.doc.without_copy()} The next change in Settings keeps the old file beside "
                "a new one."
            )
        self._copies = sorted(p.name for p in self.folder.glob("ap-settings-*.json"))
        return found or Setup()

    @property
    def warnings(self) -> list[str]:
        """As of the last ``load``."""
        out = [*self.doc.kept, *([self.doc.problem] if self.doc.problem else [])]
        out += self.doc.setup_notes
        for name in self._copies:
            out.append(
                f"OneDrive kept a second settings file, “{name}”. AP uses {SETTINGS}. Check "
                "Settings, then delete the second file."
            )
        return out

    # -- making and mending the file ---------------------------------------------------------------
    def prepare(self) -> None:
        """At every refresh: make the first file, and mend one that cannot be read. One that is
        missing is left alone, as OneDrive may still bring it: ``load`` has AP's copy, and the next
        change writes it. What does not work now is tried again next time."""
        doc = self.doc
        try:
            if doc.path.exists() or doc.set_aside:
                doc.update(lambda raw: doc.set_aside)
                doc.set_aside = False
            elif doc._from_backup() is None and doc.made() is not None:
                doc.update(lambda raw: not doc.path.exists())
        except (APError, OSError):
            log.warning("the settings file could not be made or mended", exc_info=True)

    # -- changing --------------------------------------------------------------------------------
    def change(self, kind: str, key: str, value: Any) -> Changed | None:
        """Gives one item another value, None to remove it; ``key`` is "" for a new one. None:
        it had that value already."""
        out: list[Changed | None] = [None]

        def edit(raw: dict[str, Any]) -> bool:
            settings = raw["settings"]
            now = understood(settings) or Setup()
            item, new = ITEMS[kind].read(now, key, value)
            before, at = item.get(settings)
            if key and before is None and not isinstance(item, _Value):
                raise APError("not_found", "That is no longer in the settings.")
            if not key and before is not None:
                name = item.name(before)
                raise Refused(f"{name[0].upper()}{name[1:]} is in the list already.", item.FIRST)
            if new == before:
                return False
            item.put(settings, new, at)
            _sound(settings)
            out[0] = Changed(kind, item.key, before, new, at, item.said(before, new))
            return True

        self._update(edit)
        return out[0]

    def undo(self, saved: dict[str, Any]) -> None:
        """Puts an item back as it was. One that has another value by now stays as it is."""
        kind, before, after = saved["kind"], saved["before"], saved["after"]

        def edit(raw: dict[str, Any]) -> bool:
            settings = raw["settings"]
            item = ITEMS[kind](saved["item"])
            value, _ = item.get(settings)
            if value == before:
                return False
            if value != after:
                raise APError("changed", "It was changed again since, so AP left it as it is now.")
            if before is not None:  # what was added meanwhile may not go together with it
                item.check(understood(settings) or Setup(), before)
            item.put(settings, before, saved.get("at"))
            _sound(settings)
            return True

        self._update(edit)

    def _update(self, edit: Callable[[dict[str, Any]], bool]) -> None:
        doc = self.doc
        self.prepare()
        if not doc.path.exists() and doc._from_backup() is None and doc.made() is None:
            if not any(self.folder.glob("ap-settings unreadable *.json")):
                raise NotSaved(
                    " ".join(["Nothing was saved: there is no settings file.", *doc.setup_notes])
                )
        doc.saving = True
        try:
            doc.update(edit)
        finally:
            doc.saving = False
        doc.set_aside = False


def _sound(settings: dict[str, Any]) -> None:
    if understood(settings) is None:
        raise APError("invalid_input", "AP cannot save that.")


@dataclass
class Changed:
    kind: str
    item: str
    before: Any
    after: Any
    at: int | None  # its place in the list
    text: str  # for History

    @property
    def undo(self) -> dict[str, Any]:
        return {
            "do": "setting", "key": f"setting|{self.kind}|{self.item}", "kind": self.kind,
            "item": self.item, "before": self.before, "after": self.after, "at": self.at,
        }  # fmt: skip


# -- what is typed ---------------------------------------------------------------------------------
class Refused(APError):
    """What was typed cannot be saved, why, and in which field."""

    def __init__(self, message: str, field: str = "value") -> None:
        super().__init__("invalid_input", message)
        self.field = field


def _text(value: Any, field: str, most: int, why: str) -> str:
    text = " ".join(value.split()) if isinstance(value, str) else ""
    if not text or not text.isprintable():
        raise Refused(why, field)
    if len(text) > most:
        raise Refused(f"Use at most {most} characters.", field)
    return text


def _part(value: Any, name: str) -> Any:
    return value.get(name) if isinstance(value, dict) else None


# -- one item: a number, a line of a list ----------------------------------------------------------
class Item:
    """``key`` names it among its kind. ``get`` and ``put`` work on the file's own content, and
    compare only what AP knows of it."""

    FIRST = "value"  # the field that names it

    def __init__(self, key: str) -> None:
        self.key = key

    @classmethod
    def read(cls, now: Setup, key: str, value: Any) -> tuple[Item, Any]:
        """The item and its new value, as typed. Raises a plain sentence for the field."""
        raise NotImplementedError

    def check(self, now: Setup, value: Any) -> None:
        """Raises when ``value`` does not go together with the rest."""

    def get(self, settings: dict[str, Any]) -> tuple[Any, int | None]:
        raise NotImplementedError

    def put(self, settings: dict[str, Any], value: Any, at: int | None) -> None:
        raise NotImplementedError

    def name(self, value: Any) -> str:
        raise NotImplementedError

    def said(self, before: Any, after: Any) -> str:
        if before is None:
            return f"Added {self.name(after)} in Settings"
        if after is None:
            return f"Removed {self.name(before)} in Settings"
        return f"Changed {self.name(after)} in Settings"


class _Value(Item):
    """It is always there; "" is a GL that is not known."""


class _Number(_Value):
    WORDS = {
        "tolerance_percent": ("the tolerance", "%", 0, 5, "0.5"),
        "tolerance_cap": ("the most the tolerance allows", "", 0, 500, "25"),
        "po_age_days": ("the PO age limit", " days", 30, 1095, "180"),
    }

    @classmethod
    def read(cls, now, key, value):
        if key not in cls.WORDS:
            raise Refused("AP does not know that setting.")
        _, unit, low, high, such = cls.WORDS[key]
        whole = key == "po_age_days"
        text = str(value).strip().removesuffix("%").strip() if not isinstance(value, bool) else ""
        fits = re.fullmatch(r"\d{1,6}" if whole else r"\d{1,6}(\.\d{1,2})?|\.\d{1,2}", text, re.A)
        if not fits or not low <= float(text) <= high:
            kind = "a whole number" if whole else "a number"
            raise Refused(f"Enter {kind} from {low} to {high:,}{unit}, such as {such}.")
        return cls(key), int(text) if whole else float(text)

    def get(self, settings):
        return settings[self.key], None

    def put(self, settings, value, at):
        settings[self.key] = value

    def said(self, before, after):
        name, unit = self.WORDS[self.key][:2]
        return f"Changed {name} from {before:g}{unit} to {after:g}{unit}"


class _TaxGl(_Value):
    @classmethod
    def read(cls, now, key, value):
        if key not in ("GST", "QST"):
            raise Refused("AP does not know that tax.")
        text = str(value or "").strip()
        if text and not re.fullmatch(r"\d{4,10}", text, re.A):
            raise Refused("Enter a GL of 4 to 10 digits, or leave it empty.")
        return cls(key), text

    def get(self, settings):
        return str(settings["tax_gl"].get(self.key) or ""), None

    def put(self, settings, value, at):
        settings["tax_gl"][self.key] = value
        if not value:
            del settings["tax_gl"][self.key]

    def said(self, before, after):
        return f"Changed the {self.key} GL from {before or 'none'} to {after or 'none'}"


class _Word(Item):
    """A line of a list of plain texts: the text is the item."""

    FIELD, WHAT = "", ""

    @classmethod
    def typed(cls, now: Setup, value: Any) -> str:
        raise NotImplementedError

    @classmethod
    def read(cls, now, key, value):
        if key:
            if value is not None:
                raise Refused("Remove it, then add the right one.")
            return cls(key), None
        text = cls.typed(now, value)
        item = cls(text)
        item.check(now, text)
        return item, text

    def get(self, settings):
        found = settings[self.FIELD]
        return (self.key, found.index(self.key)) if self.key in found else (None, None)

    def put(self, settings, value, at):
        found = [x for x in settings[self.FIELD] if x != self.key]
        if value is not None:
            found.insert(len(found) if at is None else at, value)
        settings[self.FIELD] = found

    def name(self, value):
        return f"{self.WHAT} {value}"


class _CloudVendor(_Word):
    FIELD, WHAT = "cloud_vendor_ids", "cloud vendor ID"

    @classmethod
    def typed(cls, now, value):
        text = str(value or "").strip()
        if not re.fullmatch(r"\d{4,10}", text, re.A):
            raise Refused("Enter the vendor ID as the tracker has it: 4 to 10 digits.")
        return text


class _Project(_Word):
    @classmethod
    def typed(cls, now, value):
        text = str(value or "").strip().upper()
        if not re.fullmatch(r"\d{4}-[0-9A-Z][0-9A-Z.\-]{1,30}", text, re.A):
            raise Refused("Enter the WBS or how it starts, with the company, such as 1320-900001.")
        if text[:4] not in COMPANIES:
            raise Refused(f"A project starts with its company: {', '.join(COMPANIES)}.")
        return text


class _Closed(_Project):
    FIELD, WHAT = "closed_wbs", "closed project"

    def check(self, now, value):
        for x in now.current_wbs:
            if x.startswith(value):
                raise Refused(f"{x} is where replacements are raised. Remove it there first.")


class _Current(_Project):
    FIELD, WHAT = "current_wbs", "replacement project"

    def check(self, now, value):
        for x in now.closed_wbs:
            if x and value.startswith(x):
                raise Refused(f"{x} is a closed project. Remove it there first.")


class _Owner(Item):
    """Who posts the GR for some cloud accounts, and on which PO. Its key stays when it changes:
    the marks on a person's part of an invoice carry it."""

    @classmethod
    def read(cls, now, key, value):
        if key and value is None:
            return cls(key), None
        owner = _text(_part(value, "owner"), "owner", 80, "Enter who posts the GR.")
        po = str(_part(value, "po") or "").strip()
        if not re.fullmatch(r"45\d{8}", po, re.A):
            raise Refused("Enter a PO: 10 digits, starting with 45.", "po")
        coding = str(_part(value, "coding") or "").strip()
        if coding:
            coding = _text(coding, "coding", 80, "The coding has characters AP cannot save.")
        typed = _part(value, "accounts")
        lines = [" ".join(str(x).split()) for x in typed] if isinstance(typed, list) else []
        accounts = list(dict.fromkeys(x for x in lines if x))
        if not accounts:
            raise Refused("Enter at least one account, as the invoice names it.", "accounts")
        for x in accounts:
            _text(x, "accounts", 120, "An account has characters AP cannot save.")
        if "|" in owner:
            raise Refused("Enter the name without “|”.", "owner")
        if not key:
            have, key, n = {g.key for g in now.cloud_groups}, owner.upper(), 1
            while key in have:
                n += 1
                key = f"{owner.upper()} {n}"
        item = cls(key)
        new = SharedGroup(key=key, owner=owner, po=po, coding=coding, accounts=accounts)
        new = new.model_dump(mode="json")
        item.check(now, new)
        return item, new

    def check(self, now, value):
        for g in now.cloud_groups:
            both = [x for x in value["accounts"] if x in g.accounts and g.key != self.key]
            if both:
                raise Refused(f"Account {both[0]} is with {g.owner} already.", "accounts")

    def _at(self, settings) -> int | None:
        found = settings["cloud_groups"]
        return next((n for n, x in enumerate(found) if x["key"] == self.key), None)

    def get(self, settings):
        at = self._at(settings)
        if at is None:
            return None, None
        raw = _known(settings["cloud_groups"][at], SharedGroup)
        return SharedGroup.model_validate(raw).model_dump(mode="json"), at

    def put(self, settings, value, at):
        found, now = settings["cloud_groups"], self._at(settings)
        old = found.pop(now) if now is not None else {}
        if value is not None:
            place = now if now is not None else len(found) if at is None else at
            found.insert(place, {**old, **value})

    def name(self, value):
        return f"cloud account owner {value['owner']}, PO {value['po']}"


class _Folder(Item):
    """``key`` is "company|vendor", the vendor as its PDFs are named."""

    FIRST = "vendor"

    @classmethod
    def read(cls, now, key, value):
        if key and value is None:
            return cls(key), None
        company, vendor = _part(value, "company"), _part(value, "vendor")
        if key:
            company, _, vendor = key.partition("|")
        if company not in COMPANIES:
            raise Refused("Select a company.", "company")
        if not key:
            vendor = _text(vendor, "vendor", 120, "Enter the vendor as its PDFs are named.")
        why = "Enter the name of the vendor’s folder."
        folder = _text(_part(value, "folder"), "folder", 120, why)
        if re.search(r'[\\/:*?"<>|]', folder) or folder.strip(". ") == "":
            raise Refused("Enter only the folder’s name, not where it is.", "folder")
        return cls(f"{company}|{vendor}"), folder

    def _own(self) -> tuple[str, str]:
        company, _, vendor = self.key.partition("|")
        return company, vendor

    def get(self, settings):
        company, vendor = self._own()
        names = settings["vendor_folders"].get(company, {})
        return (names[vendor], list(names).index(vendor)) if vendor in names else (None, None)

    def put(self, settings, value, at):
        company, vendor = self._own()
        names = list(settings["vendor_folders"].get(company, {}).items())
        now = next((n for n, x in enumerate(names) if x[0] == vendor), None)
        if now is not None:
            names.pop(now)
        if value is not None:
            place = now if now is not None else len(names) if at is None else at
            names.insert(place, (vendor, value))
        settings["vendor_folders"][company] = dict(names)
        if not names:
            del settings["vendor_folders"][company]

    def name(self, value):
        company, vendor = self._own()
        return f"the {company} folder of {vendor}, “{value}”"


class _Note(Item):
    """``key`` is "about|number or vendor". One note for each."""

    FIRST = "ref"

    @classmethod
    def read(cls, now, key, value):
        if key and value is None:
            return cls(key), None
        text = _part(value, "text")
        if key:
            about, _, ref = key.partition("|")
            old = next((n for n in now.notes if (n.about, n.ref) == (about, ref)), None)
            name = old.name if old else ""
        else:
            about, ref, name = cls._about(value)
        text = _text(text, "text", 300, "Enter the note.")
        new = RefNote(about=about, ref=ref, text=text, name=name).model_dump(mode="json")
        return cls(f"{about}|{ref}"), new

    @staticmethod
    def _about(value: Any) -> tuple[str, str, str]:
        ref = _text(_part(value, "ref"), "ref", 120, "Enter a PO, a PR or a vendor.")
        number = re.fullmatch(r"(?:P[OR])?[\s#:]*((45|20)\d{8})", ref, re.I | re.A)
        if number:
            return "PO" if number[2] == "45" else "PR", number[1], ""
        # ``vendors`` is AP's own (the tracker's, ID to name), never the page's
        vendors: dict[str, str] = _part(value, "vendors") or {}
        if ref in vendors:
            return "vendor", ref, vendors[ref]
        named = [k for k, v in vendors.items() if v.casefold() == ref.casefold()]
        if len(named) == 1:
            return "vendor", named[0], vendors[named[0]]
        if named:
            raise Refused(f"{len(named)} vendor IDs have that name. Enter the ID.", "ref")
        raise Refused("Enter a PO or PR of 10 digits, or a vendor as the tracker has it.", "ref")

    def _at(self, settings) -> int | None:
        about, _, ref = self.key.partition("|")
        found = [(x["about"], x["ref"]) for x in settings["notes"]]
        return found.index((about, ref)) if (about, ref) in found else None

    def get(self, settings):
        at = self._at(settings)
        if at is None:
            return None, None
        raw = _known(settings["notes"][at], RefNote)
        return RefNote.model_validate(raw).model_dump(mode="json"), at

    def put(self, settings, value, at):
        found, now = settings["notes"], self._at(settings)
        old = found.pop(now) if now is not None else {}
        if value is not None:
            place = now if now is not None else len(found) if at is None else at
            found.insert(place, {**old, **value})

    def name(self, value):
        about = "" if value["about"] == "vendor" else f"{value['about']} "
        return f"the note about {about}{value['name'] or value['ref']}"

    def said(self, before, after):
        return f"{super().said(before, after)}: {(after or before)['text']}"


ITEMS: dict[str, type[Item]] = {
    "number": _Number, "tax_gl": _TaxGl, "cloud_vendor": _CloudVendor, "owner": _Owner,
    "closed": _Closed, "current": _Current, "folder": _Folder, "note": _Note,
}  # fmt: skip


# -- what Claude's run used ------------------------------------------------------------------------
_NAMES = {
    "tolerance_percent": "tolerance", "tolerance_cap": "tolerance", "po_age_days": "PO age limit",
    "cloud_vendor_ids": "cloud vendor IDs", "cloud_groups": "cloud account owners",
    "closed_wbs": "closed projects", "current_wbs": "replacement projects",
    "notes": "notes about a PO or PR",
}  # fmt: skip


def _compared(name: str, value: Any) -> Any:
    """Without what changes no answer: the order, the words of a note, notes about vendors."""
    if name == "cloud_groups":
        return sorted((g.key, g.owner, g.po, g.coding, *sorted(g.accounts)) for g in value)
    if name == "notes":
        return sorted((n.about, n.ref) for n in value if n.about != "vendor")
    return sorted(value) if isinstance(value, list) else value


def other_settings(used: Any, now: Setup) -> str:
    """One sentence when Claude's last run worked with other settings than these, else nothing.
    ``used`` is what ``ap-results.json`` says; None, from an older run, says nothing."""
    if used is None:
        return ""
    if isinstance(used, dict):
        used = _tidy(used)
    try:
        run = UsedSettings.model_validate(used, strict=True)
    except ValidationError:
        log.warning("the settings in Claude's results could not be read", exc_info=True)
        return "AP cannot read which settings Claude's last run used."
    differ = []
    for name, label in _NAMES.items():
        theirs = getattr(run, name)
        if theirs is None or _compared(name, theirs) == _compared(name, getattr(now, name)):
            continue
        if label not in differ:
            differ.append(label)
    if not differ:
        return ""
    named = " and ".join([", ".join(differ[:-1]), differ[-1]] if differ[1:] else differ)
    return (
        f"Claude's last run used other settings ({named}), so its suggestions may differ until it "
        "runs again."
    )
