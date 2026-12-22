"""Reminders in Outlook, on a stand-in for Outlook and pywin32 that notes every call."""

from __future__ import annotations

import ast
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

from ap import outlook
from ap.errors import APError
from ap.model import Message
from ap.outlook import find_sent, open_message

BUSY = 0x80010001
NOW = datetime(2026, 12, 22, 9, 30).astimezone()


class ComError(Exception):
    """pywin32's com_error: the code is a negative number, the details a tuple."""

    def __init__(self, code=0x80004005, said=""):
        super().__init__(code, said)
        self.hresult = code - (1 << 32)
        self.excepinfo = (0, "Microsoft Outlook", said, None, 0, self.hresult)


class Thing:
    """An Outlook object. What it does not have, or may not be asked, fails the test."""

    def __init__(self, world, name, **has):
        self.__dict__.update(_world=world, _name=name, _has=has)

    def __getattr__(self, name):
        if name not in self._has:
            pytest.fail(f"AP used {self._name}.{name}")
        return self._has[name]

    def __setattr__(self, name, value):
        self._world.note(f"{self._name}.{name}", value)
        self._has[name] = value


class World:
    """One PC with Outlook."""

    def __init__(self):
        self.did: list[tuple] = []
        self.fail: dict[str, list] = {}  # step -> errors to raise, one a time
        self.running, self.windows, self.installed = True, 1, True
        self.own: list = []
        self.shared: dict[str, list] = {}
        self.clock = 0.0
        self.com = 0

    def note(self, step, *args):
        errors = self.fail.get(step)
        if errors:
            raise errors.pop(0)
        self.did.append((step, *args))

    @property
    def steps(self):
        return [d[0] for d in self.did]

    def call(self, step, gives=None):
        def run(*args):
            self.note(step, *args)
            return gives(*args) if callable(gives) else gives

        return run

    def app(self):
        return Thing(
            self, "app", CreateItem=self.call("CreateItem", lambda kind: self.mail()),
            GetNamespace=lambda name: self.space(), Explorers=Thing(self, "x", Count=self.windows),
        )  # fmt: skip

    def mail(self):
        prop = Thing(self, "tag")
        return Thing(
            self, "mail", Display=self.call("Display"), Close=self.call("Close"),
            Attachments=Thing(self, "a", Add=self.call("Attach")),
            UserProperties=Thing(self, "u", Add=self.call("AddField", lambda *a: prop)),
        )  # fmt: skip

    def space(self):
        def default(kind):
            if kind == 6:
                return Thing(self, "inbox", Display=self.call("ShowInbox"))
            return self.folder(self.own)

        def who(name):
            return Thing(self, "who", Resolve=lambda: name in self.shared, mailbox=name)

        return Thing(
            self, "space", GetDefaultFolder=default, CreateRecipient=who,
            GetSharedDefaultFolder=lambda w, kind: self.folder(self.shared[w.mailbox]),
        )  # fmt: skip

    def folder(self, emails):
        left = []

        def step():
            self.note("Next")
            self.clock += 0.001
            return left.pop(0) if left else None

        def sort(field, newest):
            assert (field, newest) == ("[SentOn]", True)
            left[:] = sorted(emails, key=lambda e: e._has["SentOn"], reverse=True)

        items = Thing(self, "items", Sort=sort, GetFirst=step, GetNext=step)
        return Thing(self, "folder", Items=items)

    def email(self, when, tag=None, to=("dana@example.com",), subject="Missing GR", **more):
        """A sent email. Its time is this PC's, wrongly labelled UTC, as pywin32 gives it."""

        def person(address):
            get = Thing(self, "pa", GetProperty=self.call("Smtp", address))
            return Thing(self, "p", Type=1, PropertyAccessor=get, Address=address)

        people = [person(a) for a in to]
        prop = None if tag is None else Thing(self, "prop", Value=tag)
        has = {
            "Class": 43, "SentOn": when.replace(tzinfo=UTC), "Subject": subject,
            "UserProperties": Thing(self, "u", Find=lambda name: prop),
            "Recipients": Thing(self, "r", Count=len(people), Item=lambda i: people[i - 1]),
        }  # fmt: skip
        return Thing(self, "email", **(has | more))


@pytest.fixture
def world(monkeypatch):
    w = World()

    def init():
        w.com += 1

    def close():
        w.com -= 1

    def iid(name):
        if not w.installed:
            raise ComError(0x800401F3)
        return name

    def active(program):
        w.note("Running")
        if not w.running:
            raise ComError(0x800401E3)
        return SimpleNamespace(QueryInterface=lambda i: "running")

    def dispatch(what):
        assert w.com == 1
        if what != "running":
            w.note("Start")
        return w.app()

    dynamic = SimpleNamespace(Dispatch=dispatch)
    client = SimpleNamespace(dynamic=dynamic)
    pythoncom = SimpleNamespace(
        CoInitialize=init, CoUninitialize=close, GetActiveObject=active, IID_IDispatch=1
    )
    for name, module in {
        "pythoncom": pythoncom,
        "pywintypes": SimpleNamespace(IID=iid),
        "win32com": SimpleNamespace(client=client),
        "win32com.client": client,
    }.items():
        monkeypatch.setitem(sys.modules, name, module)

    def sleep(s):
        w.clock += s

    monkeypatch.setattr(outlook, "time", SimpleNamespace(monotonic=lambda: w.clock, sleep=sleep))
    monkeypatch.delenv("LOCALAPPDATA", raising=False)
    yield w
    assert w.com == 0  # COM is closed again, whatever happened


@pytest.fixture
def pdf(tmp_path) -> Path:
    path = tmp_path / "Halden Fiber Inv. 77120.pdf"
    path.write_bytes(b"%PDF-1.4")
    return path


def message(**kw) -> Message:
    has = {
        "name": "Dana Whitlock", "to": "dana@example.com", "cc": "lead@example.com",
        "sender": "payables@example.com", "subject": "Missing GR", "html": "<p>Hello</p>",
        "text": "Hello",
    }  # fmt: skip
    return Message(**(has | kw))


def refused(*args, **kw) -> tuple[str, str]:
    with pytest.raises(APError) as e:
        open_message(*args, **kw)
    return e.value.code, e.value.message


# -- never send ------------------------------------------------------------------------------------


def test_nothing_in_the_module_can_send():
    tree = ast.parse(Path(outlook.__file__).read_text(encoding="utf-8"))
    names = {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)}
    names |= {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
    names |= {n.value for n in ast.walk(tree) if isinstance(n, ast.Constant)}
    assert not {n for n in names if isinstance(n, str) and n.strip().casefold() == "send"}


@pytest.mark.parametrize("guard", [outlook._Guarded, outlook._Writing])
@pytest.mark.parametrize("name", ["Send", "send", "Save", "SaveAs", "Delete", "Move", "Forward"])
def test_the_wrapper_refuses_it_too(guard, name):
    asked = []

    class Mail:
        def __getattr__(self, name):
            asked.append(name)

    with pytest.raises(PermissionError):
        getattr(guard(Mail()), name)
    assert not asked


def test_looking_cannot_change_anything():
    thing = SimpleNamespace(Subject="as it was")
    with pytest.raises(PermissionError):
        outlook._Guarded(thing).Subject = "other"
    for name in ("Add", "Close", "CreateItem", "Display"):
        with pytest.raises(PermissionError):
            getattr(outlook._Guarded(thing), name)
    assert thing.Subject == "as it was"


# -- open a message --------------------------------------------------------------------------------


def test_the_message_is_written_in_the_order_outlook_needs(world, pdf):
    open_message(message(), [pdf, pdf], "R-1")
    page = '<html><head><meta charset="utf-8"></head><body><p>Hello</p></body></html>'
    assert world.did == [
        ("Running",),
        ("CreateItem", 0),
        ("mail.SentOnBehalfOfName", "payables@example.com"),
        ("Display", False),
        ("mail.To", "dana@example.com"),
        ("mail.CC", "lead@example.com"),
        ("mail.Subject", "Missing GR"),
        ("mail.HTMLBody", page),
        ("Attach", str(pdf)),
        ("AddField", "APReminder", 1, False),
        ("tag.Value", "R-1"),
    ]


def test_no_sender_no_cc_and_a_whole_page(world):
    open_message(message(sender="", cc="", html="<HTML><body>x</body></HTML>"), [], "R-1")
    assert not {"mail.SentOnBehalfOfName", "mail.CC"} & set(world.steps)
    assert ("mail.HTMLBody", "<HTML><body>x</body></HTML>") in world.did


def test_outlook_is_started_with_its_main_window(world):
    world.running, world.windows = False, 0
    open_message(message(), [], "R-1")
    assert world.steps[1:4] == ["Start", "ShowInbox", "CreateItem"]


STEPS = [
    "mail.SentOnBehalfOfName", "Display", "mail.To", "mail.CC", "mail.Subject", "mail.HTMLBody",
    "AddField", "tag.Value",
]  # fmt: skip


@pytest.mark.parametrize("step", STEPS)
def test_a_failure_closes_the_unfinished_message(world, pdf, step):
    world.fail[step] = [ComError(said="Something is off.")]
    code, text = refused(message(), [pdf], "R-1")
    assert code == "outlook_error" and "Something is off." in text
    assert world.did[-1] == ("Close", 1)  # 1: without saving


def test_a_message_that_does_not_close_is_said(world):
    world.fail = {"mail.To": [ComError()], "Close": [ComError()]}
    assert "close it without sending" in refused(message(), [], "R-1")[1]


@pytest.mark.parametrize("step", ["Running", "CreateItem", "Attach", *STEPS])
def test_a_busy_outlook_is_asked_again(world, pdf, step):
    world.fail[step] = [ComError(BUSY), ComError(0x8001010A)]
    open_message(message(), [pdf], "R-1")
    assert world.steps.count(step) == 1 and "Close" not in world.steps


def test_an_outlook_that_stays_busy(world):
    world.fail["Display"] = [ComError(BUSY)] * 1000
    assert refused(message(), [], "R-1")[0] == "outlook_busy"
    assert world.clock < 10 and world.steps[-1] == "Close"


def test_a_dialog_in_the_way(world):
    world.fail["Display"] = [ComError(said="A dialog box is open. Close it and try again.")]
    assert refused(message(), [], "R-1")[0] == "outlook_busy"


@pytest.mark.parametrize(
    "said, words",
    [
        ("The attachment size exceeds the allowable limit.", "too big for Outlook"),
        ("Cannot find this file.", "did not accept"),
    ],
)
def test_an_attachment_that_is_refused(world, pdf, said, words):
    world.fail["Attach"] = [ComError(said=said)]
    code, text = refused(message(), [pdf], "R-1")
    assert code == "attachment" and words in text and pdf.name in text
    assert world.did[-1] == ("Close", 1)


def test_what_is_wrong_before_outlook_is_asked(world, pdf):
    assert refused(message(), [pdf, pdf.with_name("gone.pdf")], "R-1")[0] == "file_missing"
    assert refused(message(to=" "), [], "R-1")[0] == "invalid_input"
    assert refused(message(), [], " ")[0] == "invalid_input"
    assert world.did == []


def test_no_classic_outlook(world, tmp_path, monkeypatch):
    world.installed = False
    assert refused(message(), [], "R-1") == ("outlook_missing", outlook.MISSING)
    new = tmp_path / "Microsoft" / "WindowsApps" / "olk.exe"
    new.parent.mkdir(parents=True)
    new.touch()
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    assert refused(message(), [], "R-1") == ("outlook_missing", outlook.ONLY_NEW)


@pytest.mark.parametrize("code, text", [(0x80080005, outlook.NO_START), (0x800706BA, outlook.GONE)])
def test_outlook_does_not_start_or_goes_away(world, code, text):
    world.running = False
    world.fail["Start"] = [ComError(code)]
    assert refused(message(), [], "R-1") == ("outlook_closed", text)


def test_not_on_windows(monkeypatch):
    monkeypatch.setitem(sys.modules, "pythoncom", None)  # as if pywin32 is not there
    assert refused(message(), [], "R-1")[0] == "not_available"


# -- was it sent? ----------------------------------------------------------------------------------


def at(minutes):
    return NOW + timedelta(minutes=minutes)


HINT = ("Dana@Example.com", "Missing  GR")


def test_found_by_the_mark(world):
    world.own = [
        world.email(at(30), "R-2"),
        world.email(at(10), "R-1", subject="A person changed this"),
        world.email(at(5), "other"),
        world.email(at(4)),
    ]
    got = find_sent({"R-1": at(0), "R-2": at(20), "R-3": at(0)})
    assert got == {"R-1": at(10), "R-2": at(30)}
    assert not got.by_address and got.complete and not got.problems
    assert all(t.tzinfo for t in got.values())


def test_stops_at_older_emails(world):
    world.own = [world.email(at(-60 * n)) for n in range(1, 50)]
    assert find_sent({"R-1": at(0)}) == {}
    assert world.steps.count("Next") == 1


def test_a_mark_from_before_it_was_opened_does_not_count(world):
    world.own = [world.email(at(5), "R-1")]
    assert find_sent({"R-1": at(10), "R-2": at(0)}) == {}


def test_other_items_and_damaged_emails_are_passed_over(world):
    broken = world.email(at(8))
    broken._has["UserProperties"] = Thing(world, "u", Find=world.call("Find"))
    world.fail["Find"] = [ComError()]
    world.own = [
        world.email(at(9), Class=53),
        broken,
        world.email(datetime(4501, 1, 1)),
        world.email(at(5), "R-1"),
    ]
    assert find_sent({"R-1": at(0)}) == {"R-1": at(5)}


def test_a_shared_mailbox(world):
    world.shared = {"payables@example.com": [world.email(at(5), "R-1")]}
    got = find_sent({"R-1": at(0)}, mailboxes=["payables@example.com", ""])
    assert got == {"R-1": at(5)}
    got = find_sent({"R-1": at(0), "R-2": at(0)}, mailboxes=["no@example.com"])
    assert got == {} and not got.complete and "no@example.com" in got.problems[0]


def test_a_lost_mark_is_found_by_address_and_subject(world):
    world.own = [
        world.email(at(9), to=("marcus@example.com",)),
        world.email(at(8), subject="Lunch"),
        world.email(at(5), to=("dana@example.com", "elena@example.com")),
    ]
    got = find_sent({"R-1": at(0), "R-2": at(0)}, hints={"R-1": HINT})
    assert got == {"R-1": at(5)} and got.by_address == {"R-1"}
    assert find_sent({"R-1": at(7)}, hints={"R-1": HINT}) == {}


def test_one_email_counts_for_one_tag(world):
    """Opened twice and sent once: the last one opened is the one that went out."""
    world.own = [world.email(at(30))]
    hints = {"R-1": HINT, "R-2": HINT}
    assert find_sent({"R-1": at(0), "R-2": at(20)}, hints=hints) == {"R-2": at(30)}
    world.own.append(world.email(at(10)))
    got = find_sent({"R-1": at(0), "R-2": at(20)}, hints=hints)
    assert got == {"R-2": at(30), "R-1": at(10)}


@pytest.mark.parametrize("mark", ["R-2", None])
def test_the_copy_in_the_shared_mailbox_is_the_same_email(world, mark):
    world.own = [world.email(at(30), mark)]
    world.shared = {"payables@example.com": [world.email(at(30))]}
    got = find_sent(
        {"R-1": at(0), "R-2": at(20)},
        mailboxes=["payables@example.com"], hints={"R-1": HINT, "R-2": HINT},
    )  # fmt: skip
    assert got == {"R-2": at(30)}


def test_two_people_with_one_subject_in_one_minute(world):
    marcus = ("marcus@example.com", "Missing GR")
    world.own = [world.email(at(5)), world.email(at(5), to=(marcus[0],))]
    got = find_sent({"R-1": at(0), "R-2": at(0)}, hints={"R-1": HINT, "R-2": marcus})
    assert set(got) == {"R-1", "R-2"}


def test_it_stops_in_time_and_says_so(world):
    world.own = [world.email(at(n)) for n in range(1, 1200)]
    got = find_sent({"R-1": at(0)}, seconds=0.1)
    assert got == {} and not got.complete and world.clock < 1
    got = find_sent({"R-1": at(0)}, seconds=60)
    assert not got.complete and world.steps.count("Next") < 1200


def test_busy_outlook_while_looking(world):
    world.own = [world.email(at(9), "R-2"), world.email(at(5), "R-1")]
    world.fail["Next"] = [ComError(BUSY)] * 1000
    with pytest.raises(APError) as e:
        find_sent({"R-1": at(0)})
    assert e.value.code == "outlook_busy"


def test_looking_never_starts_outlook(world):
    world.running = False
    with pytest.raises(APError) as e:
        find_sent({"R-1": at(0)})
    assert e.value.code == "outlook_closed" and "Start" not in world.steps
    assert find_sent({}) == {}
