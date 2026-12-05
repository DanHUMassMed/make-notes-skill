"""Structural protocols for macnotesapp interfaces (Dependency Inversion)."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Protocol


class NoteProtocol(Protocol):
    """Minimal subset of macnotesapp.Note used by NotesAdapter."""

    @property
    def id(self) -> str: ...

    @property
    def name(self) -> str: ...

    @property
    def account(self) -> str: ...

    @property
    def folder(self) -> str: ...

    @property
    def body(self) -> str: ...

    @property
    def plaintext(self) -> str: ...

    @property
    def creation_date(self) -> datetime | None: ...

    @property
    def modification_date(self) -> datetime | None: ...

    @property
    def password_protected(self) -> bool: ...

    def append(self, body: str, format: str = "text", *, force: bool = False) -> None: ...

    def asdict(self) -> dict[str, Any]: ...


class NotesListProtocol(Protocol):
    """Minimal subset of macnotesapp.NotesList used by NotesAdapter."""

    def asdict(self, body: bool = True) -> list[dict[str, Any]]: ...


class AccountProtocol(Protocol):
    """Minimal subset of macnotesapp.Account used by NotesAdapter."""

    @property
    def name(self) -> str: ...

    @property
    def default_folder(self) -> str: ...

    @property
    def folder_paths(self) -> list[str]: ...

    def make_note(
        self,
        name: str,
        body: str,
        folder: str | None = None,
        attachments: list[Any] | None = None,
        *,
        format: str = "html",
    ) -> NoteProtocol: ...


class NotesAppProtocol(Protocol):
    """Minimal subset of macnotesapp.NotesApp used by NotesAdapter."""

    @property
    def accounts(self) -> list[str]: ...

    @property
    def default_account(self) -> str: ...

    def account(self, account: str | None = None) -> AccountProtocol: ...

    def notes(
        self,
        name: list[str] | None = None,
        body: list[str] | None = None,
        text: list[str] | None = None,
        password_protected: bool | None = None,
        id: list[str] | None = None,
        accounts: list[str] | None = None,
        exact_name: bool = False,
        tag: list[str] | None = None,
    ) -> list[NoteProtocol]: ...

    def noteslist(
        self,
        name: list[str] | None = None,
        body: list[str] | None = None,
        text: list[str] | None = None,
        password_protected: bool | None = None,
        id: list[str] | None = None,
        accounts: list[str] | None = None,
        exact_name: bool = False,
        tag: list[str] | None = None,
    ) -> NotesListProtocol: ...
