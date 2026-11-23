"""The bridge for SAP Data, the flags, Match and the Overview counts (AP_Design.md §5.1,
§5.9, §6.3): loading the SAP exports, working out flags and status, the Match page and the
Overview counts.

Owned by that screen's builder; see ``ap.app.bridge_base`` for how a method is written and
``ui/README.md`` (Adding a screen) for the files a screen owns.
"""

from __future__ import annotations

from ap.app.bridge_base import ApiParts

# Calls recorded for the browser preview by ``scripts/make_mock_data.py``: (method, args), each
# run on the demo world and written to ``ui/app/mock/recorded/sapdata.js``. The first call of a
# method also answers that method when the page passes other arguments.
RECORD: list[tuple[str, tuple]] = []


class SapDataApi(ApiParts):
    """SAP Data, the flags, Match and the Overview counts (AP_Design.md §5.1, §5.9, §6.3).
    Every public method is decorated ``@_api()``."""
