"""One error type for the services: a code for the page and a plain sentence for the person."""

from __future__ import annotations


class APError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


class FileBusy(APError):
    """A file stayed locked, empty or changing (Excel, OneDrive) after several tries."""

    def __init__(self, message: str) -> None:
        super().__init__("file_busy", message)


class FileBroken(APError):
    """A file that can be opened, but its content is empty or not what it should be."""

    def __init__(self, message: str) -> None:
        super().__init__("file_broken", message)
