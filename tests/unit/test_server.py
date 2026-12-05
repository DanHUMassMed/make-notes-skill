"""Unit tests for MCPServer tool registration, annotations, and invocation."""

from __future__ import annotations

import json

import pytest

from macnotes_mcp.adapter import NotesAdapter
from macnotes_mcp.server import create_server

from .fakes import FakeNote, FakeNotesApp


def _build_server():
    app = FakeNotesApp(
        notes=[
            FakeNote(
                id="x-coredata://U/ICNote/p1",
                name="Shopping List",
                plaintext="Shopping List\nMilk",
                folder="Notes",
                account="iCloud",
            )
        ]
    )
    return create_server(NotesAdapter(lambda: app))


def _extract_json(call_result) -> dict:
    if call_result.structured_content is not None:
        return call_result.structured_content
    return json.loads(call_result.content[0].text)


@pytest.mark.asyncio
async def test_server_registers_exactly_six_core_tools() -> None:
    server = _build_server()
    tools = {t.name: t for t in await server.list_tools()}

    expected = {
        "create_note",
        "search_notes",
        "get_note",
        "append_to_note",
        "list_notes",
        "list_folders",
    }
    assert set(tools.keys()) == expected

    for name in ("search_notes", "get_note", "list_notes", "list_folders"):
        assert tools[name].annotations is not None
        assert tools[name].annotations.read_only_hint is True
        assert tools[name].annotations.destructive_hint is False

    for name in ("create_note", "append_to_note"):
        assert tools[name].annotations is not None
        assert tools[name].annotations.read_only_hint is False
        assert tools[name].annotations.destructive_hint is False


@pytest.mark.asyncio
async def test_mcp_tool_roundtrip_create_search_get_append_list() -> None:
    server = _build_server()

    created = _extract_json(
        await server.call_tool("create_note", {"title": "MCP Test", "body": "Initial line"})
    )
    assert created["ok"] is True
    note_id = created["note"]["id"]

    searched = _extract_json(await server.call_tool("search_notes", {"query": "Initial"}))
    assert searched["ok"] is True
    assert searched["count"] == 1
    assert searched["notes"][0]["id"] == note_id

    appended = _extract_json(
        await server.call_tool("append_to_note", {"note_id": note_id, "content": "Second line"})
    )
    assert appended["ok"] is True

    fetched = _extract_json(await server.call_tool("get_note", {"note_id": note_id}))
    assert fetched["ok"] is True
    assert "Initial line" in fetched["note"]["plaintext"]
    assert "Second line" in fetched["note"]["plaintext"]

    listed = _extract_json(await server.call_tool("list_notes", {"limit": 10}))
    assert listed["ok"] is True
    assert listed["count"] == 2

    folders = _extract_json(await server.call_tool("list_folders", {}))
    assert folders["ok"] is True
    assert len(folders["accounts"]) == 2


@pytest.mark.asyncio
async def test_mcp_tools_execute_on_main_thread_for_sqlite_and_applescript() -> None:
    """Async tool handlers must run on the main thread for SQLite affinity and NSAppleScript safety."""
    import asyncio
    import sqlite3
    import threading

    class MainThreadSqliteFakeNotesApp(FakeNotesApp):
        def __init__(self) -> None:
            super().__init__()
            assert threading.current_thread() is threading.main_thread()
            self._conn = sqlite3.connect(":memory:")

        def _check(self) -> None:
            assert threading.current_thread() is threading.main_thread()
            self._conn.execute("SELECT 1").fetchone()

        @property
        def accounts(self) -> list[str]:
            self._check()
            return super().accounts

        def account(self, name: str | None = None):
            self._check()
            return super().account(name)

        def noteslist(self, **kwargs):
            self._check()
            return super().noteslist(**kwargs)

    server = create_server(NotesAdapter(MainThreadSqliteFakeNotesApp))
    results = await asyncio.gather(
        server.call_tool("list_folders", {}),
        server.call_tool("create_note", {"title": "Main Thread", "body": "Safe"}),
        server.call_tool("list_notes", {"limit": 5}),
    )
    for res in results:
        payload = _extract_json(res)
        assert payload["ok"] is True
