"""Export to Excel: the name, the folder, and saving it. One part of ``Api`` (``bridge.py``)."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from ap.workspace import Workspace


class ExportApi:
    def _need(self) -> Workspace:  # Api has it
        raise NotImplementedError
