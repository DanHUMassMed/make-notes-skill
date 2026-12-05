"""Thin adapter layer over macnotesapp providing validation, disambiguation, and error mapping."""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from datetime import datetime
from typing import Any

from macnotesapp import (
    AppleScriptError,
    ContentLossError,
    DatabaseUnavailableError,
    FolderNotFoundError,
    MacNotesAppError,
    NotesApp,
    NotesPermissionError,
    ScriptingBridgeError,
    UnsavedChangesError,
)

from .models import (
    AccountFolders,
    AppendNoteResult,
    CreateNoteResult,
    ErrorCode,
    GetNoteResult,
    ListFoldersResult,
    ListNotesResult,
    SearchNotesResult,
    detail_from_dict,
    error_response,
    matches_folder,
    summary_from_dict,
)
from .protocols import NotesAppProtocol

logger = logging.getLogger(__name__)

VALID_CONTENT_FORMATS = ("text", "markdown", "html")
VALID_SORT_FIELDS = ("modification_date", "creation_date", "title")
MIN_LIMIT = 1
MAX_LIMIT = 200

AUTOMATION_REMEDIATION = (
    "Grant Automation permission for Notes.app in "
    "System Settings > Privacy & Security > Automation for the host application, then retry."
)
FDA_REMEDIATION = (
    "Grant Full Disk Access in System Settings > Privacy & Security > Full Disk Access "
    "to the host application launching macnotes-mcp so it can safely verify note content "
    "in NoteStore.sqlite before appending."
)


def _default_notes_app_factory() -> NotesAppProtocol:
    return NotesApp(backend="auto")


def _sort_key(item: dict[str, Any], sort_by: str) -> tuple[bool, Any]:
    """Return a deterministic sort key that keeps None dates at the end."""
    if sort_by == "title":
        return (False, str(item.get("name") or "").casefold())
    value = item.get(sort_by)
    if isinstance(value, datetime):
        return (False, value.timestamp())
    return (True, 0.0)


class NotesAdapter:
    """Thin, thread-safe adapter over macnotesapp.NotesApp."""

    def __init__(
        self,
        notes_app_factory: Callable[[], NotesAppProtocol] | None = None,
    ) -> None:
        self._notes_app_factory = notes_app_factory or _default_notes_app_factory
        self._app: NotesAppProtocol | None = None
        self._lock = threading.Lock()

    def _get_app(self) -> NotesAppProtocol:
        if self._app is None:
            self._app = self._notes_app_factory()
        return self._app

    def _validate_account(
        self, app: NotesAppProtocol, account: str | None
    ) -> dict[str, Any] | None:
        if account is None:
            return None
        available = app.accounts
        if account not in available:
            return error_response(
                ErrorCode.ACCOUNT_NOT_FOUND,
                f"Account '{account}' not found. Available accounts: {', '.join(available) or 'none'}.",
            )
        return None

    def _map_exception(self, exc: Exception, *, operation: str) -> dict[str, Any]:
        if isinstance(exc, NotesPermissionError):
            return error_response(
                ErrorCode.PERMISSION_DENIED,
                str(exc),
                remediation=AUTOMATION_REMEDIATION,
            )
        if isinstance(exc, FolderNotFoundError):
            return error_response(ErrorCode.FOLDER_NOT_FOUND, str(exc))
        if isinstance(exc, ContentLossError):
            if exc.features:
                return error_response(
                    ErrorCode.CONTENT_LOSS_PREVENTED,
                    str(exc),
                    lost_features=list(exc.features),
                    remediation=(
                        "Appending via Apple Notes scripting would rewrite HTML and lose "
                        f"non-plain content ({', '.join(exc.features)}). Edit this note directly "
                        "in Notes.app or create a new note instead."
                    ),
                )
            cause = exc.__cause__
            if isinstance(cause, UnsavedChangesError):
                return error_response(
                    ErrorCode.UNSAVED_CHANGES,
                    str(cause),
                    remediation="Wait a few seconds for Notes.app to flush recent edits and retry.",
                )
            if isinstance(cause, DatabaseUnavailableError):
                return error_response(
                    ErrorCode.DATABASE_UNAVAILABLE,
                    str(exc),
                    remediation=FDA_REMEDIATION,
                )
            return error_response(
                ErrorCode.CONTENT_LOSS_PREVENTED,
                str(exc),
                remediation="Could not verify note safety before appending.",
            )
        if isinstance(exc, UnsavedChangesError):
            return error_response(
                ErrorCode.UNSAVED_CHANGES,
                str(exc),
                remediation="Wait a few seconds for Notes.app to flush recent edits and retry.",
            )
        if isinstance(exc, DatabaseUnavailableError):
            return error_response(
                ErrorCode.DATABASE_UNAVAILABLE,
                str(exc),
                remediation=FDA_REMEDIATION,
            )
        if isinstance(exc, (AppleScriptError, ScriptingBridgeError)):
            return error_response(ErrorCode.NOTES_ERROR, f"{operation} failed: {exc}")
        if isinstance(exc, MacNotesAppError):
            msg = str(exc)
            if "locked" in msg.lower():
                return error_response(
                    ErrorCode.LOCKED_NOTE,
                    msg,
                    remediation="Unlock the note in Notes.app; locked notes cannot be modified via scripting.",
                )
            return error_response(ErrorCode.NOTES_ERROR, msg)
        if isinstance(exc, AttributeError) and "accounts" in str(exc):
            return error_response(
                ErrorCode.PERMISSION_DENIED,
                "Could not connect to Apple Notes via ScriptingBridge (Automation access unavailable).",
                remediation=AUTOMATION_REMEDIATION,
            )
        if isinstance(exc, ValueError):
            msg = str(exc)
            if "could not find account" in msg.lower():
                return error_response(ErrorCode.ACCOUNT_NOT_FOUND, msg)
            return error_response(ErrorCode.VALIDATION_ERROR, msg)

        logger.exception("Unexpected error during %s", operation)
        return error_response(ErrorCode.NOTES_ERROR, f"Unexpected error during {operation}: {exc}")

    def create_note(
        self,
        title: str,
        body: str,
        folder: str | None = None,
        account: str | None = None,
        content_format: str = "text",
    ) -> dict[str, Any]:
        """Create a new note in Apple Notes."""
        cleaned_title = title.strip()
        if not cleaned_title:
            return error_response(ErrorCode.VALIDATION_ERROR, "Note title must not be empty.")
        normalized_format = content_format.strip().lower()
        if normalized_format not in VALID_CONTENT_FORMATS:
            return error_response(
                ErrorCode.VALIDATION_ERROR,
                f"Invalid content_format '{content_format}'. Expected one of: {', '.join(VALID_CONTENT_FORMATS)}.",
            )

        with self._lock:
            try:
                app = self._get_app()
                if account_err := self._validate_account(app, account):
                    return account_err
                acct = app.account(account) if account else app.account()
                note = acct.make_note(
                    cleaned_title,
                    body,
                    folder=folder.strip() if folder else None,
                    format=normalized_format,
                )
                summary = summary_from_dict(note.asdict())
                return CreateNoteResult(note=summary).model_dump(mode="json", exclude_none=True)
            except Exception as exc:
                return self._map_exception(exc, operation="create_note")

    def search_notes(
        self,
        query: str,
        folder: str | None = None,
        account: str | None = None,
        limit: int = 20,
    ) -> dict[str, Any]:
        """Search notes by title and plaintext content."""
        cleaned_query = query.strip()
        if not cleaned_query:
            return error_response(ErrorCode.VALIDATION_ERROR, "Search query must not be empty.")
        if not (MIN_LIMIT <= limit <= MAX_LIMIT):
            return error_response(
                ErrorCode.VALIDATION_ERROR,
                f"limit must be between {MIN_LIMIT} and {MAX_LIMIT}.",
            )

        with self._lock:
            try:
                app = self._get_app()
                if account_err := self._validate_account(app, account):
                    return account_err
                notes_list = app.noteslist(
                    text=[cleaned_query],
                    accounts=[account] if account else None,
                )
                records = notes_list.asdict(body=True)
                if folder:
                    records = [
                        r
                        for r in records
                        if matches_folder(r.get("folder"), r.get("folder_path"), folder)
                    ]

                records.sort(
                    key=lambda r: _sort_key(r, "modification_date"),
                    reverse=True,
                )
                total = len(records)
                sliced = records[:limit]
                summaries = [
                    summary_from_dict(r, query=cleaned_query, include_snippet=True)
                    for r in sliced
                ]
                return SearchNotesResult(
                    query=cleaned_query,
                    count=len(summaries),
                    total_matches=total,
                    truncated=total > len(summaries),
                    notes=summaries,
                ).model_dump(mode="json", exclude_none=True)
            except Exception as exc:
                return self._map_exception(exc, operation="search_notes")

    def get_note(
        self,
        note_id: str | None = None,
        title: str | None = None,
        folder: str | None = None,
        account: str | None = None,
        include_html: bool = False,
    ) -> dict[str, Any]:
        """Retrieve a single note by note_id (preferred) or exact title."""
        cleaned_id = note_id.strip() if note_id else None
        cleaned_title = title.strip() if title else None
        if not cleaned_id and not cleaned_title:
            return error_response(
                ErrorCode.VALIDATION_ERROR,
                "Provide either note_id or title to identify the note.",
            )

        with self._lock:
            try:
                app = self._get_app()
                if account_err := self._validate_account(app, account):
                    return account_err
                matches = app.notes(
                    id=[cleaned_id] if cleaned_id else None,
                    name=[cleaned_title] if cleaned_title and not cleaned_id else None,
                    accounts=[account] if account else None,
                    exact_name=bool(cleaned_title and not cleaned_id),
                )
                dicts = [n.asdict() for n in matches]
                if folder and not cleaned_id:
                    dicts = [
                        d
                        for d in dicts
                        if matches_folder(d.get("folder"), d.get("folder_path"), folder)
                    ]

                if not dicts:
                    target = cleaned_id or cleaned_title
                    return error_response(
                        ErrorCode.NOTE_NOT_FOUND,
                        f"No note found matching '{target}'.",
                    )
                if len(dicts) > 1:
                    candidates = [summary_from_dict(d) for d in dicts]
                    return error_response(
                        ErrorCode.AMBIGUOUS_NOTE,
                        f"Multiple notes ({len(dicts)}) match title '{cleaned_title}'. "
                        "Specify note_id (or narrow by folder/account).",
                        candidates=candidates,
                    )

                detail = detail_from_dict(dicts[0], include_html=include_html)
                return GetNoteResult(note=detail).model_dump(mode="json", exclude_none=True)
            except Exception as exc:
                return self._map_exception(exc, operation="get_note")

    def append_to_note(
        self,
        note_id: str,
        content: str,
        content_format: str = "text",
    ) -> dict[str, Any]:
        """Safely append content to an existing note identified by note_id."""
        cleaned_id = note_id.strip()
        if not cleaned_id:
            return error_response(ErrorCode.VALIDATION_ERROR, "note_id must not be empty.")
        if not content:
            return error_response(ErrorCode.VALIDATION_ERROR, "content must not be empty.")
        normalized_format = content_format.strip().lower()
        if normalized_format not in VALID_CONTENT_FORMATS:
            return error_response(
                ErrorCode.VALIDATION_ERROR,
                f"Invalid content_format '{content_format}'. Expected one of: {', '.join(VALID_CONTENT_FORMATS)}.",
            )

        with self._lock:
            try:
                app = self._get_app()
                matches = app.notes(id=[cleaned_id])
                if not matches:
                    return error_response(
                        ErrorCode.NOTE_NOT_FOUND,
                        f"No note found with id '{cleaned_id}'.",
                    )
                note = matches[0]
                if note.password_protected:
                    return error_response(
                        ErrorCode.LOCKED_NOTE,
                        f"Note '{note.name}' is locked and cannot be modified.",
                        remediation="Unlock the note in Notes.app; locked notes cannot be modified via scripting.",
                    )
                # Always force=False to guarantee existing rich content/attachments are never destroyed.
                note.append(content, format=normalized_format, force=False)
                summary = summary_from_dict(note.asdict())
                return AppendNoteResult(
                    note=summary,
                    appended_format=normalized_format,
                ).model_dump(mode="json", exclude_none=True)
            except Exception as exc:
                return self._map_exception(exc, operation="append_to_note")

    def list_notes(
        self,
        folder: str | None = None,
        account: str | None = None,
        limit: int = 20,
        sort_by: str = "modification_date",
        descending: bool = True,
    ) -> dict[str, Any]:
        """List notes with metadata (fast, no body fetch)."""
        if not (MIN_LIMIT <= limit <= MAX_LIMIT):
            return error_response(
                ErrorCode.VALIDATION_ERROR,
                f"limit must be between {MIN_LIMIT} and {MAX_LIMIT}.",
            )
        if sort_by not in VALID_SORT_FIELDS:
            return error_response(
                ErrorCode.VALIDATION_ERROR,
                f"Invalid sort_by '{sort_by}'. Expected one of: {', '.join(VALID_SORT_FIELDS)}.",
            )

        with self._lock:
            try:
                app = self._get_app()
                if account_err := self._validate_account(app, account):
                    return account_err
                notes_list = app.noteslist(accounts=[account] if account else None)
                records = notes_list.asdict(body=False)
                if folder:
                    records = [
                        r
                        for r in records
                        if matches_folder(r.get("folder"), r.get("folder_path"), folder)
                    ]

                if sort_by == "title":
                    records.sort(
                        key=lambda r: _sort_key(r, "title"),
                        reverse=descending,
                    )
                else:
                    # Keep notes with missing timestamps at the end regardless of direction.
                    with_date = [r for r in records if isinstance(r.get(sort_by), datetime)]
                    without_date = [r for r in records if not isinstance(r.get(sort_by), datetime)]
                    with_date.sort(
                        key=lambda r: r[sort_by].timestamp(),
                        reverse=descending,
                    )
                    records = with_date + without_date

                total = len(records)
                sliced = records[:limit]
                summaries = [summary_from_dict(r) for r in sliced]
                return ListNotesResult(
                    count=len(summaries),
                    total_matches=total,
                    truncated=total > len(summaries),
                    sort_by=sort_by,
                    descending=descending,
                    notes=summaries,
                ).model_dump(mode="json", exclude_none=True)
            except Exception as exc:
                return self._map_exception(exc, operation="list_notes")

    def list_folders(self, account: str | None = None) -> dict[str, Any]:
        """List available folders and their associated accounts."""
        with self._lock:
            try:
                app = self._get_app()
                if account_err := self._validate_account(app, account):
                    return account_err
                account_names = [account] if account else app.accounts
                result_accounts: list[AccountFolders] = []
                for acct_name in account_names:
                    acct = app.account(acct_name)
                    result_accounts.append(
                        AccountFolders(
                            account=acct.name,
                            default_folder=acct.default_folder,
                            folders=list(acct.folder_paths),
                        )
                    )
                return ListFoldersResult(accounts=result_accounts).model_dump(
                    mode="json", exclude_none=True
                )
            except Exception as exc:
                return self._map_exception(exc, operation="list_folders")
