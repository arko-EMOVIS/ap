"""Column headings as people type them: a stray, doubled or non-breaking space, or a line break,
is not another heading. Used wherever the tracker's or an SAP export's columns are looked up."""

from __future__ import annotations

import re
from collections.abc import Iterable
from typing import Any

# \s has the non-breaking space; the others are characters that show nothing at all
_SPACE = re.compile(r"[\s\u200b\u200c\u200d\u2060\ufeff]+")


def headings(row: Iterable[Any], known: Iterable[str]) -> list[str]:
    """The headings of a header row. One that is ``known`` but for its spaces is given that name."""
    names = {_SPACE.sub("", k): k for k in known}
    texts = ["" if v is None else str(v) for v in row]
    return [names.get(_SPACE.sub("", t)) or _SPACE.sub(" ", t).strip() for t in texts]
