"""In-memory fakes implementing macnotes_mcp.protocols for deterministic unit tests."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from macnotesapp import (
    ContentLossError,
    DatabaseUnavailableError,
    FolderNotFoundError,
    MacNotesAppError,
)
from macnotesapp.formatting import features_lost, text_to_html, to_html

from macnotes_mcp.models import fold_text


@dataclass
class FakeNote:
    """In-memory stand-in for macnotesapp.Note."""

    id: str
    name: str
    plaintext: str = ""
    body: str = ""
    account: str = "iCloud"
    folder: str = "Notes"
    folder_path: str | None = None
    creation_date: datetime | None = field(
        default_factory=lambda: datetime(2026, 1, 10, 12, 0, tzinfo=UTC)
    )
    modification_date: datetime | None = field(
        default_factory=lambda: datetime(2026, 1, 15, 12, 0, tzinfo=UTC)
    )
    password_protected: bool = False
    tags: list[str] | None = field(default_factory=list)
    features: list[str] | Exception | None = field(default_factory=list)
    append_calls: list[tuple[str, str, bool]] = field(default_factory=list)

    def __post_init__(self) -> None:
        if self.folder_path is None:
            self.folder_path = self.folder
        if not self.body and self.plaintext:
            self.body = f"<div><h1>{self.name}</h1></div>\n" + text_to_html(self.plaintext)

    def append(self, body: str, format: str = "text", *, force: bool = False) -> None:
        self.append_calls.append((body, format, force))
        new_html = to_html(body, format)
        if self.password_protected:
            raise MacNotesAppError(f"Note '{self.name}' is locked")
        if not force:
            if self.features is None:
                cause = DatabaseUnavailableError("Notes database cannot be read")
                raise ContentLossError(
                    f"Can't check whether changing note '{self.name}' would lose content: {cause}"
                ) from cause
            if isinstance(self.features, Exception):
                raise ContentLossError(
                    f"Can't check whether changing note '{self.name}' would lose content: {self.features}"
                ) from self.features
            if lost := features_lost(self.features, "append"):
                raise ContentLossError(
                    f"Changing note '{self.name}' would lose content: {', '.join(lost)}",
                    lost,
                )
        self.body = self.body + new_html
        self.plaintext = (self.plaintext + "\n" + body) if self.plaintext else body
        self.modification_date = datetime(2026, 1, 20, 12, 0, tzinfo=UTC)

    def asdict(self) -> dict[str, Any]:
        return {
            "account": self.account,
            "id": self.id,
            "name": self.name,
            "body": self.body,
            "plaintext": "" if self.password_protected else self.plaintext,
            "creation_date": self.creation_date,
            "modification_date": self.modification_date,
            "password_protected": self.password_protected,
            "folder": self.folder,
            "folder_path": self.folder_path,
            "tags": None if self.tags is None else list(self.tags),
        }


class FakeNotesList:
    """In-memory stand-in for macnotesapp.NotesList."""

    def __init__(self, notes: list[FakeNote]) -> None:
        self._notes = list(notes)

    def asdict(self, body: bool = True) -> list[dict[str, Any]]:
        results: list[dict[str, Any]] = []
        for note in self._notes:
            item = note.asdict()
            if not body:
                item.pop("body", None)
                item.pop("plaintext", None)
            results.append(item)
        return results


class FakeAccount:
    """In-memory stand-in for macnotesapp.Account."""

    def __init__(
        self,
        name: str,
        app: FakeNotesApp,
        *,
        default_folder: str = "Notes",
        folder_paths: list[str] | None = None,
    ) -> None:
        self._name = name
        self._app = app
        self._default_folder = default_folder
        self._folder_paths = list(folder_paths or [default_folder])

    @property
    def name(self) -> str:
        return self._name

    @property
    def default_folder(self) -> str:
        return self._default_folder

    @property
    def folder_paths(self) -> list[str]:
        return list(self._folder_paths)

    def make_note(
        self,
        name: str,
        body: str,
        folder: str | None = None,
        attachments: list[Any] | None = None,
        *,
        format: str = "html",
    ) -> FakeNote:
        body_html = to_html(body, format)
        target_path = folder or self._default_folder
        matched_path = next(
            (
                p
                for p in self._folder_paths
                if p.casefold() == target_path.casefold()
                or p.rsplit("/", 1)[-1].casefold() == target_path.casefold()
            ),
            None,
        )
        if matched_path is None:
            raise FolderNotFoundError(f"Folder '{target_path}' not found")
        folder_leaf = matched_path.rsplit("/", 1)[-1]
        note_id = f"x-coredata://TEST-UUID/ICNote/p{self._app.next_pk()}"
        now = datetime(2026, 2, 1, 10, 0, tzinfo=UTC)
        note = FakeNote(
            id=note_id,
            name=name,
            plaintext=f"{name}\n{body}" if body else name,
            body=f"<div><h1>{name}</h1></div>\n{body_html}",
            account=self._name,
            folder=folder_leaf,
            folder_path=matched_path,
            creation_date=now,
            modification_date=now,
        )
        self._app.add_note(note)
        return note


class FakeNotesApp:
    """In-memory stand-in for macnotesapp.NotesApp."""

    def __init__(
        self,
        notes: list[FakeNote] | None = None,
        accounts: dict[str, list[str]] | None = None,
        default_account: str = "iCloud",
        error_on_call: Exception | None = None,
    ) -> None:
        self._notes: list[FakeNote] = list(notes or [])
        self._accounts_map: dict[str, list[str]] = accounts or {
            "iCloud": ["Notes", "Work", "Work/Projects"],
            "On My Mac": ["Notes", "Archive"],
        }
        self._default_account = default_account
        self._error_on_call = error_on_call
        self._pk_counter = 100

    def next_pk(self) -> int:
        self._pk_counter += 1
        return self._pk_counter

    def add_note(self, note: FakeNote) -> None:
        self._notes.append(note)

    def _maybe_raise(self) -> None:
        if self._error_on_call is not None:
            raise self._error_on_call

    @property
    def accounts(self) -> list[str]:
        self._maybe_raise()
        return list(self._accounts_map.keys())

    @property
    def default_account(self) -> str:
        self._maybe_raise()
        return self._default_account

    def account(self, account: str | None = None) -> FakeAccount:
        self._maybe_raise()
        name = account or self._default_account
        if name not in self._accounts_map:
            raise ValueError(f"Could not find account {name}")
        return FakeAccount(
            name=name,
            app=self,
            default_folder=self._accounts_map[name][0],
            folder_paths=self._accounts_map[name],
        )

    def _filter(
        self,
        *,
        name: list[str] | None = None,
        body: list[str] | None = None,
        text: list[str] | None = None,
        password_protected: bool | None = None,
        id: list[str] | None = None,
        accounts: list[str] | None = None,
        exact_name: bool = False,
        tag: list[str] | None = None,
    ) -> list[FakeNote]:
        self._maybe_raise()
        result = list(self._notes)
        if accounts is not None:
            acct_set = set(accounts)
            result = [n for n in result if n.account in acct_set]
        if id:
            id_set = set(id)
            result = [n for n in result if n.id in id_set]
        if password_protected is not None:
            result = [n for n in result if n.password_protected == password_protected]
        if name:
            if exact_name:
                names_cf = {v.casefold() for v in name}
                result = [n for n in result if n.name.casefold() in names_cf]
            else:
                result = [n for n in result if any(fold_text(v) in fold_text(n.name) for v in name)]
        if body:
            result = [
                n for n in result if any(fold_text(v) in fold_text(n.plaintext) for v in body)
            ]
        if text:
            result = [
                n
                for n in result
                if any(
                    fold_text(v) in fold_text(n.name) or fold_text(v) in fold_text(n.plaintext)
                    for v in text
                )
            ]
        if tag:
            tags_cf = {t.lstrip("#").casefold() for t in tag}
            result = [
                n for n in result if n.tags and any(t.casefold() in tags_cf for t in n.tags)
            ]
        return result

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
    ) -> list[FakeNote]:
        return self._filter(
            name=name,
            body=body,
            text=text,
            password_protected=password_protected,
            id=id,
            accounts=accounts,
            exact_name=exact_name,
            tag=tag,
        )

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
    ) -> FakeNotesList:
        return FakeNotesList(
            self._filter(
                name=name,
                body=body,
                text=text,
                password_protected=password_protected,
                id=id,
                accounts=accounts,
                exact_name=exact_name,
                tag=tag,
            )
        )
