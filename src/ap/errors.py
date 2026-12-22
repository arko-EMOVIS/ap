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


class NotSaved(APError):
    """Something could not be written, and why, in words."""

    def __init__(self, message: str) -> None:
        super().__init__("not_saved", message)


class FileChanged(Exception):
    """The file is no longer the one that was read: read it again and start from that."""


class FileBroken(APError):
    """A file that can be opened, but its content is empty or not what it should be."""

    def __init__(self, message: str) -> None:
        super().__init__("file_broken", message)
