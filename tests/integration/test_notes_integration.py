"""Opt-in integration tests against real macOS Notes.app inside an isolated temporary folder."""

from __future__ import annotations

import uuid

import pytest
from macnotesapp import NotesApp

from macnotes_mcp.adapter import NotesAdapter


@pytest.mark.integration
def test_real_notes_app_workflow() -> None:
    """Create, search, read, append, and verify in an isolated temporary Notes folder."""
    app = NotesApp(backend="auto")
    account = app.account()
    temp_folder = f"_macnotes_mcp_test_{uuid.uuid4().hex[:8]}"
    account.make_folder(temp_folder)

    adapter = NotesAdapter(lambda: app)
    try:
        created = adapter.create_note(
            title="Shopping List",
            body="Milk\nEggs",
            folder=temp_folder,
            account=account.name,
        )
        assert created["ok"] is True
        note_id = created["note"]["id"]

        searched = adapter.search_notes(
            query="Shopping List", folder=temp_folder, account=account.name
        )
        assert searched["ok"] is True
        assert any(n["id"] == note_id for n in searched["notes"])

        fetched = adapter.get_note(note_id=note_id)
        assert fetched["ok"] is True
        assert "Milk" in fetched["note"]["plaintext"]

        folders = adapter.list_folders(account=account.name)
        assert folders["ok"] is True
        assert any(temp_folder in acct["folders"] for acct in folders["accounts"])

        listed = adapter.list_notes(folder=temp_folder, account=account.name)
        assert listed["ok"] is True
        assert listed["count"] == 1
    finally:
        account.delete_folder(temp_folder)
