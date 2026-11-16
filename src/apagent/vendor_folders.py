"""The vendor folder directory (plan §12.1 #6): which folder under a company's
*Vendors' Files* a vendor's paid invoices go to.

This file holds the shared contract (the models and the lookup). How the
directory is built from the folders and the tracker is below the models.

A match can be used for a move only when ``usable`` is true: the folder's name
is the vendor's name ("exact"), the team already files this vendor's paid
invoices there ("history"), or Arko has approved a close match ("confirm" with
``approved``). The program never creates a vendor folder.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict

from apagent.vendors import _supplier_key

How = Literal["exact", "history", "confirm", "none"]


class FolderMatch(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    company: str  # four-digit code
    supplier_id: str | None
    vendor_name: str  # the tracker's spelling
    folder: str | None  # the folder's name under Vendors' Files; None when how == "none"
    how: How
    approved: bool = False  # a "confirm" match Arko has approved
    detail: str = ""  # plain words: why this folder, or why none

    @property
    def usable(self) -> bool:
        if self.folder is None:
            return False
        return self.how in ("exact", "history") or (self.how == "confirm" and self.approved)


def _name_key(name: str) -> str:
    return " ".join(name.split()).casefold()


class FolderDirectory(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    matches: tuple[FolderMatch, ...]

    def lookup(
        self, company: str, supplier_id: str | None, vendor_name: str | None
    ) -> FolderMatch | None:
        """The match for a vendor in a company: by supplier ID first, then by the
        tracker's vendor name. None when the directory has no line for it."""
        if supplier_id and supplier_id.strip():
            key = _supplier_key(supplier_id)
            for m in self.matches:
                if m.company == company and m.supplier_id and _supplier_key(m.supplier_id) == key:
                    return m
        if vendor_name and vendor_name.strip():
            name = _name_key(vendor_name)
            for m in self.matches:
                if m.company == company and _name_key(m.vendor_name) == name:
                    return m
        return None
