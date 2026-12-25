"""New Invoices: the email folder, the list, typing, Save and the tracker's rows. One part of
``Api`` (``bridge.py``). The email folder is only read."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, Any

from pydantic import BaseModel, Field, StrictBool, StringConstraints

from ap.app.bridge_base import _api, error
from ap.io.safe import is_inside

if TYPE_CHECKING:
    from ap.folders import Settings
    from ap.workspace import Workspace

MAIL = "mail-"  # a PDF in an email, for the viewer: this and its id
EMAILS = "emails"  # its name in ``settings.json``

PdfId = Annotated[str, StringConstraints(pattern=r"^-?[0-9a-f]{64}$")]


class _MailPdfIn(BaseModel):
    file: Annotated[str, StringConstraints(pattern=r"^mail--?[0-9a-f]{64}$")]


class _PdfIn(BaseModel):
    invoice: PdfId


class _TypedIn(_PdfIn):
    values: Annotated[
        dict[Annotated[str, StringConstraints(max_length=40)], str | float | int | None],
        Field(min_length=1, max_length=14),
    ]


class _AsideIn(_PdfIn):
    yes: StrictBool


class _SaveIn(_PdfIn):
    name: Annotated[str, StringConstraints(min_length=1, max_length=400)]
    company: Annotated[str, StringConstraints(max_length=300)]


class _EmailIn(BaseModel):
    email: Annotated[str, StringConstraints(min_length=1, max_length=260)]


def mail_pdf(file_id: Any) -> str:
    """The id of a new invoice's PDF, when ``file_id`` stands for one."""
    if not (isinstance(file_id, str) and file_id.startswith(MAIL)):
        return ""
    return _MailPdfIn(file=file_id).file.removeprefix(MAIL)


class NewInvoicesApi:
    _demo: bool
    _window: Any
    _dialog: Any
    _settings: Settings
    _local: Path
    _home: Path
    _pick_folder: Callable[[Any, Path | None], Path | None]
    _open_file: Callable[[Path], None]

    def _need(self) -> Workspace:  # Api has these
        raise NotImplementedError

    @staticmethod
    def _opened(path: Path, how: Callable[[Path], None]) -> dict[str, Any]:
        raise NotImplementedError

    def _emails_chosen(self) -> Path | None:
        """The folder this person chose, also while it is not there: OneDrive may be off."""
        value = self._settings.values.get(EMAILS)
        return Path(value) if isinstance(value, str) and value else None

    @_api
    def email_folder(self) -> dict[str, Any]:
        folder = self._need().desk.emails
        return {"folder": str(folder) if folder else "", "found": bool(folder and folder.is_dir())}

    @_api
    def choose_email_folder(self) -> dict[str, Any]:
        """Which folder holds the invoice emails, kept on this computer."""
        if self._demo:
            return error("demo", "Leave the sample data first, then choose your folder.")
        if self._window is None:
            return error("no_window", "There is no window to choose a folder in.")
        ws = self._need()
        if not self._dialog.acquire(blocking=False):
            return {"cancelled": True}  # the dialog is open already
        try:
            start = ws.desk.emails
            picked = self._pick_folder(
                self._window, start if start and start.is_dir() else self._home
            )
        finally:
            self._dialog.release()
        if picked is None:
            return {"cancelled": True}
        if not picked.is_dir():
            return error("no_emails", "That folder could not be opened. Is OneDrive running?")
        if is_inside(picked, ws.folders.data) or is_inside(picked, self._local):
            return error("no_emails", "AP keeps its own files there. Choose the email folder.")
        self._settings.save(**{EMAILS: str(picked)})
        ws.desk.emails = picked
        ws.read_emails()
        return self.email_folder()

    @_api
    def new_invoices(self) -> dict[str, Any]:
        ws = self._need()
        return {**self.email_folder(), **(ws.new_invoices_page() if ws.desk.emails else {})}

    @_api
    def new_invoice_choices(self) -> dict[str, Any]:
        return self._need().new_choices()

    @_api
    def type_new_invoice(self, invoice: Any = None, values: Any = None) -> dict[str, Any]:
        """What a person entered: ``{field: value}``, None for what AP found. The list as it is
        with it comes back."""
        data = _TypedIn(invoice=invoice, values=values)
        self._need().type_new(data.invoice, data.values)
        return self.new_invoices()

    @_api
    def set_not_invoice(self, invoice: Any = None, yes: Any = True) -> dict[str, Any]:
        data = _AsideIn(invoice=invoice, yes=yes)
        self._need().desk.put_aside(data.invoice, data.yes)
        return self.new_invoices()

    @_api
    def save_new_invoice(
        self, invoice: Any = None, name: Any = None, company: Any = None
    ) -> dict[str, Any]:
        """Saves the copy under the name and in the company that were on screen."""
        data = _SaveIn(invoice=invoice, name=name, company=company)
        done = self._need().save_new(data.invoice, data.name, data.company)
        return {"saved": done.model_dump(mode="json"), "act": done.act}

    @_api
    def open_email(self, email: Any = None) -> dict[str, Any]:
        path = self._need().email_path(file=_EmailIn(email=email).email)
        return self._opened(path, self._open_file)
