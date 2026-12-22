"""``ap-history.json``: one entry a day, for the trend on Metrics and to compare the rules'
suggestions with Claude's (docs/PLAN.md §1)."""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any

from ap.errors import APError
from ap.io.jsondoc import JsonDoc
from ap.io.safe import WriteArea

log = logging.getLogger(__name__)

NAME = "ap-history.json"


class History:
    def __init__(
        self, area: WriteArea, folder: Path, backups: Path, *, now: Callable[[], datetime]
    ) -> None:
        self.doc = JsonDoc(
            area,
            folder / NAME,
            backups,
            section="days",
            kind=list,
            what="The history file",
            now=now,
        )

    def save_day(self, entry: dict[str, Any]) -> list[Any]:
        """Put today's entry in (the last refresh of the day counts) and return every day. The
        trend is not worth failing a refresh for: a locked file is tried again next time."""

        def change(raw: dict[str, Any]) -> bool:
            days = raw["days"]
            for i, d in enumerate(days):
                if isinstance(d, dict) and d.get("day") == entry["day"]:
                    if all(d.get(k) == v for k, v in entry.items()):
                        return False
                    days[i] = {**d, **entry}
                    return True
            days.append(entry)
            return True

        try:
            return self.doc.update(change)["days"]
        except (APError, OSError):
            log.warning("today's history entry was not saved", exc_info=True)
            return [*self.doc.read()["days"], entry]

    @property
    def warnings(self) -> list[str]:
        return list(self.doc.kept)
