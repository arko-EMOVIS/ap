"""The bridge for Payments (AP_Design.md §5.6):
matching SAP payment numbers to recorded invoices and Confirm Paid.

Owned by that screen's builder; see ``ap.app.bridge_base`` for how a method is written and
``ui/README.md`` (Adding a screen) for the files a screen owns.
"""

from __future__ import annotations

from ap.app.bridge_base import ApiParts

# Calls recorded for the browser preview by ``scripts/make_mock_data.py``: (method, args), each
# run on the demo world and written to ``ui/app/mock/recorded/payments.js``. The first call of a
# method also answers that method when the page passes other arguments.
RECORD: list[tuple[str, tuple]] = []


class PaymentsApi(ApiParts):
    """Payments (AP_Design.md §5.6). Every public method is decorated ``@_api()``."""
