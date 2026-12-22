"""The matching engine: the tracker, the SAP exports and the PDFs in, a ``Review`` out.

It reads files and never writes one. The daily run uses the same rules, so the two agree.
"""

from .result import review
from .util import EngineError

__all__ = ["EngineError", "review"]
