"""The bridge for the invoice page's editing (AP_Design.md §5.4):
editing an invoice's fields on its page (with history and Undo) and Void.

Owned by that screen's builder; see ``ap.app.bridge_base`` for how a method is written and
``ui/README.md`` (Adding a screen) for the files a screen owns.
"""

from __future__ import annotations

from ap.app.bridge_base import ApiParts

# Calls recorded for the browser preview by ``scripts/make_mock_data.py``: (method, args), each
# run on the demo world and written to ``ui/app/mock/recorded/edit.js``. The first call of a
# method also answers that method when the page passes other arguments.
RECORD: list[tuple[str, tuple]] = []


class EditApi(ApiParts):
    """The invoice page's editing and Void (AP_Design.md §5.4). Every public method is
    decorated ``@_api()``."""
