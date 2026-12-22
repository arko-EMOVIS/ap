"""The made-up snapshot the page shows in a plain browser is current and fits the contract."""

import json

from ap.model import Snapshot

from . import make_mock


def test_mock_is_current_and_valid():
    text = make_mock.OUT.read_text(encoding="utf-8")
    assert text == make_mock.text(), "run python -m tests.page.make_mock"
    data = json.loads(text.split("AP.mockSnapshot = ", 1)[1].rstrip().rstrip(";"))
    snap = Snapshot.model_validate(data)
    ids = {i.id for i in snap.invoices}
    assert {c.invoice_id for c in snap.changes} <= ids
    assert len({c.key for c in snap.changes}) == len(snap.changes)
