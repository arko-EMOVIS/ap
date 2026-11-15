"""Collecting emails: plain data in, plain data out (everything here is made up)."""

import hashlib
from datetime import UTC, datetime

import pytest

from apagent.collect import PdfFacts, collect_all, collect_email
from apagent.io.files import FileBusyError
from apagent.io.mail import MailUnreadableError, RawAttachment, RawMail
from apagent.rules import load_intake

RULES = load_intake()
PDF = b"%PDF-1.7 made-up one"
PDF2 = b"%PDF-1.7 made-up two"


def fake_read_pdf(data: bytes) -> PdfFacts:
    if not data.startswith(b"%PDF-"):
        return PdfFacts(state="damaged", pages=0, pages_without_text=0)
    text = data.decode("latin-1")
    if text.startswith("%PDF-FORM"):
        return PdfFacts(state="ok", pages=1, pages_without_text=0, page_texts=(text[9:],))
    return PdfFacts(state="ok", pages=1, pages_without_text=0, page_texts=("hello",))


def att(name="a.pdf", data=PDF, hidden=False):
    return RawAttachment(name=name, data=data, hidden=hidden)


def mail(source_id="a.msg", **over) -> RawMail:
    base = dict(
        source_id=source_id,
        file_sha256="f" * 64,
        message_id="<One@Example.Test>",
        message_class="IPM.Note",
        sender_name="Pat",
        sender_address="pat@vendor.test",
        to=("ap@us.test",),
        cc=(),
        sent=datetime(2026, 1, 5, tzinfo=UTC),
        subject="Invoice",
        body="body",
        attachments=(),
        embedded=(),
    )
    base.update(over)
    return RawMail(**base)


def collect(raw):
    return collect_email(raw, RULES, fake_read_pdf)


class FakeSource:
    def __init__(self, items):
        self.items = items  # id -> RawMail or exception
        self.reads = []

    def list_ids(self):
        return list(self.items)

    def read(self, source_id):
        self.reads.append(source_id)
        item = self.items[source_id]
        if isinstance(item, Exception):
            raise item
        return item


def test_key_from_message_id_is_case_insensitive_and_stable():
    a = collect(mail(message_id="<One@Example.Test>"))
    b = collect(mail("b.msg", message_id="<one@example.test>", file_sha256="e" * 64))
    assert a.key == b.key
    assert collect(mail(message_id="one@example.test")).key == a.key
    expected = "em-" + hashlib.sha256(b"mid:one@example.test").hexdigest()[:16]
    assert a.key == expected


def test_key_falls_back_to_file_hash_then_source_id():
    by_file = collect(mail(message_id=None))
    assert by_file.key == "em-" + hashlib.sha256(("file:" + "f" * 64).encode()).hexdigest()[:16]
    by_src = collect(mail(message_id=None, file_sha256=None))
    assert by_src.key == "em-" + hashlib.sha256(b"src:a.msg").hexdigest()[:16]


@pytest.mark.parametrize(
    ("address", "domain", "internal"),
    [
        ("x@emovis.com", "emovis.com", True),
        ("x@mail.EMOVIS.com", "mail.emovis.com", True),
        ("x@evil-emovis.com", "evil-emovis.com", False),
        ("x@emovis.com.example.org", "emovis.com.example.org", False),
        ("x@vendor.test", "vendor.test", False),
        ("", "", False),
    ],
)
def test_internal_by_domain(address, domain, internal):
    e = collect(mail(sender_address=address))
    assert (e.sender_domain, e.internal) == (domain, internal)


def test_hidden_attachments_dropped_and_counted_at_every_depth():
    inner = mail("a.msg#1", attachments=(att("logo.png", b"png", hidden=True), att("in.pdf", PDF2)))
    raw = mail(
        attachments=(att("sig.png", b"x", hidden=True), att("sig2.png", b"y", hidden=True),
                     att("own.pdf")),
        embedded=(inner,),
    )
    e = collect(raw)
    assert e.inline_images == 3
    assert [a.label for a in e.attachments] == ["own.pdf", "in.pdf"]
    assert [a.embedded_in for a in e.attachments] == [0, 1]


def test_embedded_mail_summary_is_flattened():
    deep = mail("a.msg#1#1", subject="deep", sender_address="d@emovis.ca")
    inner = mail("a.msg#1", subject="inner", body="x" * 7000, embedded=(deep,),
                 sender_address="i@Vendor.test", attachments=(att("d.pdf"),))
    e = collect(mail(embedded=(inner,)))
    assert [(m.subject, m.sender_domain) for m in e.embedded] == [
        ("inner", "vendor.test"), ("deep", "emovis.ca")]
    assert len(e.embedded[0].body) == RULES.collect.body_limit
    assert e.attachments[0].embedded_in == 1


def test_labels_are_unique():
    e = collect(mail(attachments=(att("x.png", b"1"), att("X.PNG", b"2"), att("x.png", b"3"),
                                  att("", b"4"), att("", b"5"))))
    labels = [a.label for a in e.attachments]
    assert labels == ["x.png", "X.PNG (2)", "x.png (3)", "(no name)", "(no name) (2)"]
    assert len({lb.lower() for lb in labels}) == 5
    assert [a.name for a in e.attachments][3] == ""


def test_label_does_not_collide_with_a_real_name():
    e = collect(mail(attachments=(att("a.pdf"), att("a.pdf"), att("a.pdf (2)"))))
    labels = [a.label for a in e.attachments]
    assert len({lb.lower() for lb in labels}) == 3


def test_kind_by_pdf_marker_beats_name():
    e = collect(mail(attachments=(
        att("scan.png", PDF), att("data.XLSX", b"zip"), att("pic.JPG", b"jpg"),
        att("notes.txt", b"t"), att("fake.pdf", b"junk"), att("", b"\x00\x01"),
    )))
    assert [a.kind for a in e.attachments] == [
        "pdf", "spreadsheet", "image", "other", "pdf", "other"]
    fake = e.attachments[4]
    assert fake.pdf is not None and fake.pdf.state == "damaged"
    assert e.attachments[1].pdf is None


def test_empty_attachment_is_kept_with_a_note():
    e = collect(mail(attachments=(att("e.pdf", b""),)))
    assert e.attachments[0].size == 0
    assert any("e.pdf" in n and "empty" in n for n in e.notes)


def form(text: str) -> bytes:
    return b"%PDF-FORM" + text.encode("latin-1")


def test_goods_receipt_form_needs_every_phrase():
    both = form("Header Goods receipt  \n 5002 Total amount to be invoiced 10")
    one = form("Goods receipt only")
    e = collect(mail(attachments=(att("a.pdf", both), att("b.pdf", one), att("c.pdf", PDF))))
    assert [a.goods_receipt_form for a in e.attachments] == [True, False, False]


def test_goods_receipt_form_across_line_break_and_case():
    text = form("GOODS\nRECEIPT and total AMOUNT to\n  be invoiced")
    e = collect(mail(attachments=(att("a.pdf", text),)))
    assert e.attachments[0].goods_receipt_form


def test_body_cut():
    limit = RULES.collect.body_limit
    e = collect(mail(body="x" * (limit + 1)))
    assert len(e.body) == limit and e.body_cut
    e = collect(mail(body="x" * limit))
    assert len(e.body) == limit and not e.body_cut


def test_not_mail_keeps_its_attachments():
    e = collect(mail(message_class="ipm.note.groupmailbox.warmupemail",
                     attachments=(att("a.pdf"),)))
    assert e.status == "not_mail"
    assert len(e.attachments) == 1


def test_duplicates_first_by_sent_date_is_new():
    early = mail("z.msg", sent=datetime(2026, 1, 1, tzinfo=UTC))
    late = mail("a.msg", sent=datetime(2026, 1, 2, tzinfo=UTC))
    result = collect_all(FakeSource({"a.msg": late, "z.msg": early}), RULES, fake_read_pdf)
    assert [(e.source_id, e.status, e.duplicate_of) for e in result.emails] == [
        ("z.msg", "new", None), ("a.msg", "duplicate", "z.msg")]


def test_same_pdf_in_two_different_emails_is_not_a_duplicate():
    one = mail("a.msg", message_id="<1@x>", attachments=(att(),))
    two = mail("b.msg", message_id="<2@x>", attachments=(att(),))
    result = collect_all(FakeSource({"a.msg": one, "b.msg": two}), RULES, fake_read_pdf)
    assert [e.status for e in result.emails] == ["new", "new"]


def test_busy_and_unreadable_land_in_unread_and_everything_is_accounted_for():
    items = {
        "a.msg": mail("a.msg", message_id="<1@x>"),
        "b.msg": FileBusyError("locked"),
        "c.msg": MailUnreadableError("junk"),
        "d.msg": mail("d.msg", message_id="<1@x>"),
        "e.msg": mail("e.msg", message_class="IPM.Note.GroupMailbox.WarmupEmail",
                      message_id=None),
    }
    source = FakeSource(items)
    result = collect_all(source, RULES, fake_read_pdf)
    assert [(u.source_id, u.reason) for u in result.unread] == [
        ("b.msg", "busy"), ("c.msg", "unreadable")]
    seen = [e.source_id for e in result.emails] + [u.source_id for u in result.unread]
    assert sorted(seen) == sorted(source.list_ids())
    assert len(seen) == len(set(seen))
    assert {e.source_id: e.status for e in result.emails} == {
        "a.msg": "new", "d.msg": "duplicate", "e.msg": "not_mail"}


def test_other_errors_are_not_swallowed():
    with pytest.raises(RuntimeError):
        collect_all(FakeSource({"a.msg": RuntimeError("bug")}), RULES, fake_read_pdf)


def test_read_pdf_called_once_per_distinct_pdf():
    calls = []

    def counting(data):
        calls.append(data)
        return fake_read_pdf(data)

    one = mail("a.msg", message_id="<1@x>", attachments=(att("a.pdf", PDF), att("b.pdf", PDF)))
    two = mail("b.msg", message_id="<2@x>", attachments=(att("c.pdf", PDF), att("d.pdf", PDF2)))
    collect_all(FakeSource({"a.msg": one, "b.msg": two}), RULES, counting)
    assert sorted(calls) == sorted([PDF, PDF2])


def test_dump_has_no_data_and_no_page_texts():
    e = collect(mail(attachments=(att(),)))
    dumped = e.model_dump()
    assert "data" not in dumped["attachments"][0]
    assert "page_texts" not in dumped["attachments"][0]["pdf"]
    assert "made-up" not in e.model_dump_json()
    assert e.attachments[0].pdf.page_texts == ("hello",)


# --- rules/intake.toml -------------------------------------------------------

GOOD_TOML = """
[collect]
internal_domains = ["emovis.test"]
skip_message_classes = ["IPM.Note.X"]
max_embedded_depth = 2
body_limit = 100
[collect.kinds]
pdf = [".pdf"]
[goods_receipt_form]
phrases = ["a"]
"""


def test_real_intake_rules_load():
    rules = load_intake()
    assert rules.collect.body_limit > 0
    assert ".pdf" in rules.collect.kinds["pdf"]
    assert rules.goods_receipt_form.phrases


@pytest.mark.parametrize(
    "old, new",
    [
        ("max_embedded_depth = 2", "max_embedded_depth = 2\nmystery = 1"),
        ("pdf = [\".pdf\"]", "video = [\".mp4\"]"),
        ("pdf = [\".pdf\"]", "pdf = [\"pdf\"]"),
        ("pdf = [\".pdf\"]", "pdf = [\".PDF\"]"),
        ("phrases = [\"a\"]", "phrases = [\"\"]"),
        ("phrases = [\"a\"]", "phrases = []"),
        ("max_embedded_depth = 2", "max_embedded_depth = 9"),
        ("body_limit = 100", "body_limit = 0"),
    ],
)
def test_bad_intake_rules_are_rejected(tmp_path, old, new):
    path = tmp_path / "intake.toml"
    path.write_text(GOOD_TOML, encoding="utf-8")
    assert load_intake(path).collect.body_limit == 100
    path.write_text(GOOD_TOML.replace(old, new), encoding="utf-8")
    with pytest.raises(ValueError):
        load_intake(path)


# --- found by the independent review (November 15, 2026) ----------------------


def test_a_hidden_pdf_or_spreadsheet_is_kept_with_a_note():
    raw = mail(
        attachments=(
            att("Invoice 124.pdf", PDF, hidden=True),
            att("hours.xlsx", b"sheet", hidden=True),
            att("logo.png", b"png", hidden=True),
            att("", b"no name, no kind", hidden=True),
        )
    )
    email = collect(raw)
    assert [a.label for a in email.attachments] == ["Invoice 124.pdf", "hours.xlsx"]
    assert email.inline_images == 2
    assert any("Invoice 124.pdf" in n and "hidden" in n for n in email.notes)


def test_same_message_id_with_other_attachments_is_not_a_duplicate():
    stripped = mail("a.msg", sent=datetime(2026, 1, 1, tzinfo=UTC))
    full = mail("b.msg", sent=datetime(2026, 1, 2, tzinfo=UTC), attachments=(att(),))
    again = mail("c.msg", sent=datetime(2026, 1, 3, tzinfo=UTC))
    result = collect_all(
        FakeSource({"a.msg": stripped, "b.msg": full, "c.msg": again}), RULES, fake_read_pdf
    )
    by_id = {e.source_id: e for e in result.emails}
    assert by_id["b.msg"].status == "new"
    assert any("same Message-ID as 'a.msg'" in n for n in by_id["b.msg"].notes)
    assert (by_id["c.msg"].status, by_id["c.msg"].duplicate_of) == ("duplicate", "a.msg")


def test_labels_are_stripped_like_answers_are():
    email = collect(mail(attachments=(att("a.pdf "), att(" a.pdf", PDF2), att("  ", b"x"))))
    assert [a.label for a in email.attachments] == ["a.pdf", "a.pdf (2)", "(no name)"]


def test_an_attached_email_that_was_not_opened_is_said_so():
    from apagent.io.mail import UNOPENED_EMAIL

    email = collect(mail(attachments=(att(UNOPENED_EMAIL, b""),)))
    assert email.attachments[0].kind == "other"
    assert email.notes == ("an attached email could not be opened; its content is not listed",)


def test_pdf_marker_must_be_at_the_start_and_domain_ignores_a_trailing_dot():
    email = collect(
        mail(
            sender_address="PAT@Sub.Emovis.COM.",
            attachments=(att("page.html", b"<html>see %PDF-1.4</html>"), att("x", b"\r\n%PDF-1.4")),
        )
    )
    assert [a.kind for a in email.attachments] == ["other", "pdf"]
    assert (email.sender_domain, email.internal) == ("sub.emovis.com", True)


def test_message_class_with_padding_is_still_not_mail():
    padded = RULES.collect.skip_message_classes[0] + " \x00"
    assert collect(mail(message_class=padded)).status == "not_mail"


def test_iter_collected_yields_in_list_order_without_sorting_or_marking():
    from apagent.collect import Unread, iter_collected

    late = mail("a.msg", sent=datetime(2026, 3, 1, tzinfo=UTC))
    early = mail("b.msg", sent=datetime(2026, 1, 1, tzinfo=UTC))
    again = mail("c.msg", sent=datetime(2026, 2, 1, tzinfo=UTC))  # same Message-ID
    src = FakeSource({
        "a.msg": late,
        "x.msg": FileBusyError("locked"),
        "b.msg": early,
        "y.msg": MailUnreadableError("bad"),
        "c.msg": again,
    })
    items = list(iter_collected(src, RULES, fake_read_pdf))
    assert [i.source_id for i in items if not isinstance(i, Unread)] == ["a.msg", "b.msg", "c.msg"]
    assert [i.reason for i in items if isinstance(i, Unread)] == ["busy", "unreadable"]
    assert isinstance(items[1], Unread) and isinstance(items[3], Unread)
    assert all(i.status == "new" for i in items if not isinstance(i, Unread))
    # collect_all still sorts and marks.
    result = collect_all(src, RULES, fake_read_pdf)
    assert [e.source_id for e in result.emails] == ["b.msg", "c.msg", "a.msg"]
    assert [e.status for e in result.emails] == ["new", "duplicate", "duplicate"]
