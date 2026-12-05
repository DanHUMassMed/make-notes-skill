"""Structured response models, error codes, and pure formatting helpers."""

from __future__ import annotations

import unicodedata
from datetime import datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field


class ErrorCode(StrEnum):
    """Machine-readable error codes returned by MCP tools."""

    VALIDATION_ERROR = "VALIDATION_ERROR"
    NOTE_NOT_FOUND = "NOTE_NOT_FOUND"
    AMBIGUOUS_NOTE = "AMBIGUOUS_NOTE"
    FOLDER_NOT_FOUND = "FOLDER_NOT_FOUND"
    ACCOUNT_NOT_FOUND = "ACCOUNT_NOT_FOUND"
    CONTENT_LOSS_PREVENTED = "CONTENT_LOSS_PREVENTED"
    LOCKED_NOTE = "LOCKED_NOTE"
    PERMISSION_DENIED = "PERMISSION_DENIED"
    DATABASE_UNAVAILABLE = "DATABASE_UNAVAILABLE"
    UNSAVED_CHANGES = "UNSAVED_CHANGES"
    NOTES_ERROR = "NOTES_ERROR"


class NoteSummary(BaseModel):
    """Concise note metadata suitable for lists, search results, and disambiguation."""

    id: str
    title: str
    account: str | None = None
    folder: str | None = None
    folder_path: str | None = None
    creation_date: str | None = None
    modification_date: str | None = None
    password_protected: bool = False
    tags: list[str] | None = None
    snippet: str | None = None


class NoteDetail(BaseModel):
    """Full note representation returned by get_note."""

    id: str
    title: str
    account: str | None = None
    folder: str | None = None
    folder_path: str | None = None
    plaintext: str = ""
    body_html: str | None = None
    creation_date: str | None = None
    modification_date: str | None = None
    password_protected: bool = False
    tags: list[str] | None = None


class ErrorDetail(BaseModel):
    """Structured error payload with actionable remediation and optional context."""

    code: ErrorCode
    message: str
    remediation: str | None = None
    lost_features: list[str] | None = None
    candidates: list[NoteSummary] | None = None


class ToolError(BaseModel):
    """Error envelope returned by any tool when an operation cannot be completed."""

    ok: bool = False
    error: ErrorDetail


class CreateNoteResult(BaseModel):
    ok: bool = True
    note: NoteSummary


class SearchNotesResult(BaseModel):
    ok: bool = True
    query: str
    count: int
    total_matches: int
    truncated: bool
    notes: list[NoteSummary] = Field(default_factory=list)


class GetNoteResult(BaseModel):
    ok: bool = True
    note: NoteDetail


class AppendNoteResult(BaseModel):
    ok: bool = True
    note: NoteSummary
    appended_format: str


class ListNotesResult(BaseModel):
    ok: bool = True
    count: int
    total_matches: int
    truncated: bool
    sort_by: str
    descending: bool
    notes: list[NoteSummary] = Field(default_factory=list)


class AccountFolders(BaseModel):
    account: str
    default_folder: str | None = None
    folders: list[str] = Field(default_factory=list)


class ListFoldersResult(BaseModel):
    ok: bool = True
    accounts: list[AccountFolders] = Field(default_factory=list)


def format_datetime(value: datetime | str | None) -> str | None:
    """Convert a datetime to an ISO-8601 string, or pass through None/str."""
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.isoformat()
    return str(value)


def fold_text(text: str) -> str:
    """Case-fold and strip diacritics for consistent search matching."""
    decomposed = unicodedata.normalize("NFD", text)
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch)).casefold()


def make_snippet(
    plaintext: str | None,
    query: str | None = None,
    max_length: int = 240,
) -> str:
    """Return a concise single-line preview of note plaintext centered near query."""
    if not plaintext:
        return ""
    compact = " ".join(plaintext.split())
    if len(compact) <= max_length:
        return compact

    start = 0
    if query:
        folded_text = fold_text(compact)
        folded_query = fold_text(query.strip())
        if folded_query:
            idx = folded_text.find(folded_query)
            if idx != -1:
                start = max(0, idx - max_length // 3)

    end = start + max_length
    excerpt = compact[start:end].strip()
    prefix = "..." if start > 0 else ""
    suffix = "..." if end < len(compact) else ""
    return f"{prefix}{excerpt}{suffix}"


def matches_folder(folder: str | None, folder_path: str | None, target: str) -> bool:
    """Return True if a note's folder or folder_path matches target (case-insensitive)."""
    target_cf = target.strip().casefold()
    if not target_cf:
        return True
    if folder_path and folder_path.casefold() == target_cf:
        return True
    if folder and folder.casefold() == target_cf:
        return True
    return False


def summary_from_dict(
    data: dict[str, Any],
    *,
    query: str | None = None,
    include_snippet: bool = False,
) -> NoteSummary:
    """Build a NoteSummary from a macnotesapp Note/NotesList dict."""
    snippet = (
        make_snippet(data.get("plaintext"), query=query)
        if include_snippet and not data.get("password_protected")
        else None
    )
    tags = data.get("tags")
    return NoteSummary(
        id=str(data["id"]),
        title=str(data.get("name") or ""),
        account=data.get("account"),
        folder=data.get("folder"),
        folder_path=data.get("folder_path"),
        creation_date=format_datetime(data.get("creation_date")),
        modification_date=format_datetime(data.get("modification_date")),
        password_protected=bool(data.get("password_protected", False)),
        tags=list(tags) if tags is not None else None,
        snippet=snippet,
    )


def detail_from_dict(data: dict[str, Any], *, include_html: bool = False) -> NoteDetail:
    """Build a NoteDetail from a macnotesapp Note.asdict() dict."""
    tags = data.get("tags")
    locked = bool(data.get("password_protected", False))
    return NoteDetail(
        id=str(data["id"]),
        title=str(data.get("name") or ""),
        account=data.get("account"),
        folder=data.get("folder"),
        folder_path=data.get("folder_path"),
        plaintext="" if locked else str(data.get("plaintext") or ""),
        body_html=(
            (str(data.get("body") or "") if not locked else "") if include_html else None
        ),
        creation_date=format_datetime(data.get("creation_date")),
        modification_date=format_datetime(data.get("modification_date")),
        password_protected=locked,
        tags=list(tags) if tags is not None else None,
    )


def error_response(
    code: ErrorCode,
    message: str,
    *,
    remediation: str | None = None,
    lost_features: list[str] | None = None,
    candidates: list[NoteSummary] | None = None,
) -> dict[str, Any]:
    """Build a JSON-serializable ToolError dict."""
    payload = ToolError(
        error=ErrorDetail(
            code=code,
            message=message,
            remediation=remediation,
            lost_features=lost_features,
            candidates=candidates,
        )
    )
    return payload.model_dump(mode="json", exclude_none=True)
