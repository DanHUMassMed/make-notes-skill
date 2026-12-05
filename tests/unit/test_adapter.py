"""Unit tests for NotesAdapter covering all 6 core tools and PRD edge cases."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from macnotesapp import NotesPermissionError, UnsavedChangesError

from macnotes_mcp.adapter import NotesAdapter
from macnotes_mcp.models import ErrorCode

from .fakes import FakeNote, FakeNotesApp


def _sample_app() -> FakeNotesApp:
    return FakeNotesApp(
        notes=[
            FakeNote(
                id="x-coredata://U/ICNote/p1",
                name="Shopping List",
                plaintext="Shopping List\nMilk\nEggs",
                folder="Notes",
                folder_path="Notes",
                account="iCloud",
                creation_date=datetime(2026, 1, 1, 9, 0, tzinfo=UTC),
                modification_date=datetime(2026, 1, 10, 9, 0, tzinfo=UTC),
                tags=["errands"],
            ),
            FakeNote(
                id="x-coredata://U/ICNote/p2",
                name="WormCat Research",
                plaintext="WormCat Research\nGene ontology enrichment notes for C. elegans.",
                folder="Projects",
                folder_path="Work/Projects",
                account="iCloud",
                creation_date=datetime(2026, 1, 5, 9, 0, tzinfo=UTC),
                modification_date=datetime(2026, 1, 12, 9, 0, tzinfo=UTC),
            ),
            FakeNote(
                id="x-coredata://U/ICNote/p3",
                name="Duplicate Title",
                plaintext="Duplicate Title\nFirst copy in Notes",
                folder="Notes",
                folder_path="Notes",
                account="iCloud",
                modification_date=datetime(2026, 1, 8, 9, 0, tzinfo=UTC),
            ),
            FakeNote(
                id="x-coredata://U/ICNote/p4",
                name="Duplicate Title",
                plaintext="Duplicate Title\nSecond copy in Work",
                folder="Work",
                folder_path="Work",
                account="iCloud",
                modification_date=datetime(2026, 1, 14, 9, 0, tzinfo=UTC),
            ),
            FakeNote(
                id="x-coredata://U/ICNote/p5",
                name="Rich Checklist Note",
                plaintext="Rich Checklist Note\nItem 1",
                folder="Notes",
                account="iCloud",
                features=["checklists", "attachments"],
            ),
            FakeNote(
                id="x-coredata://U/ICNote/p6",
                name="Secret Note",
                plaintext="top secret",
                folder="Notes",
                account="iCloud",
                password_protected=True,
            ),
        ]
    )


class TestCreateNote:
    def test_create_note_plain_text_default_folder(self) -> None:
        app = _sample_app()
        adapter = NotesAdapter(lambda: app)

        result = adapter.create_note(title="Buy Beer", body="Bud Light")

        assert result["ok"] is True
        assert result["note"]["title"] == "Buy Beer"
        assert result["note"]["folder"] == "Notes"
        assert result["note"]["account"] == "iCloud"
        assert result["note"]["id"].startswith("x-coredata://")

    def test_create_note_nested_folder_and_account(self) -> None:
        app = _sample_app()
        adapter = NotesAdapter(lambda: app)

        result = adapter.create_note(
            title="Roadmap",
            body="- Item 1\n- Item 2",
            folder="Work/Projects",
            account="iCloud",
            content_format="markdown",
        )

        assert result["ok"] is True
        assert result["note"]["folder_path"] == "Work/Projects"

    def test_create_note_unicode_multiline_and_special_chars(self) -> None:
        app = _sample_app()
        adapter = NotesAdapter(lambda: app)
        body = "Line 1: <script>&\"'alert(1)</script>\nLine 2: 🍺 Café 日本語"

        created = adapter.create_note(title="Unicode Café 🍺", body=body)
        assert created["ok"] is True

        fetched = adapter.get_note(note_id=created["note"]["id"], include_html=True)
        assert fetched["ok"] is True
        assert "Café 日本語" in fetched["note"]["plaintext"]
        assert "&lt;script&gt;&amp;" in fetched["note"]["body_html"]

    def test_create_note_validation_and_missing_folder(self) -> None:
        adapter = NotesAdapter(_sample_app)

        empty = adapter.create_note(title="   ", body="hello")
        assert empty["ok"] is False
        assert empty["error"]["code"] == ErrorCode.VALIDATION_ERROR

        bad_fmt = adapter.create_note(title="Test", body="hello", content_format="rtf")
        assert bad_fmt["ok"] is False
        assert bad_fmt["error"]["code"] == ErrorCode.VALIDATION_ERROR

        missing_folder = adapter.create_note(title="Test", body="hello", folder="DoesNotExist")
        assert missing_folder["ok"] is False
        assert missing_folder["error"]["code"] == ErrorCode.FOLDER_NOT_FOUND

        missing_acct = adapter.create_note(title="Test", body="hello", account="GhostAccount")
        assert missing_acct["ok"] is False
        assert missing_acct["error"]["code"] == ErrorCode.ACCOUNT_NOT_FOUND


class TestSearchNotes:
    def test_search_by_title_and_by_body_content(self) -> None:
        adapter = NotesAdapter(_sample_app)

        by_title = adapter.search_notes(query="WormCat")
        assert by_title["ok"] is True
        assert by_title["count"] == 1
        assert by_title["notes"][0]["id"] == "x-coredata://U/ICNote/p2"
        assert "WormCat" in by_title["notes"][0]["snippet"]

        by_body = adapter.search_notes(query="enrichment")
        assert by_body["ok"] is True
        assert by_body["count"] == 1
        assert by_body["notes"][0]["title"] == "WormCat Research"
        assert "enrichment" in by_body["notes"][0]["snippet"]

    def test_search_folder_filter_and_limit_truncation(self) -> None:
        adapter = NotesAdapter(_sample_app)

        in_work = adapter.search_notes(query="Duplicate", folder="Work")
        assert in_work["ok"] is True
        assert in_work["count"] == 1
        assert in_work["notes"][0]["id"] == "x-coredata://U/ICNote/p4"

        limited = adapter.search_notes(query="Duplicate", limit=1)
        assert limited["ok"] is True
        assert limited["count"] == 1
        assert limited["total_matches"] == 2
        assert limited["truncated"] is True

    def test_search_validation_errors(self) -> None:
        adapter = NotesAdapter(_sample_app)

        assert adapter.search_notes(query="  ")["error"]["code"] == ErrorCode.VALIDATION_ERROR
        assert adapter.search_notes(query="a", limit=0)["error"]["code"] == ErrorCode.VALIDATION_ERROR
        assert adapter.search_notes(query="a", limit=201)["error"]["code"] == ErrorCode.VALIDATION_ERROR


class TestGetNote:
    def test_get_note_by_id_and_by_unique_title(self) -> None:
        adapter = NotesAdapter(_sample_app)

        by_id = adapter.get_note(note_id="x-coredata://U/ICNote/p1")
        assert by_id["ok"] is True
        assert by_id["note"]["title"] == "Shopping List"
        assert "Milk" in by_id["note"]["plaintext"]
        assert "body_html" not in by_id["note"]

        by_title = adapter.get_note(title="shopping list", include_html=True)
        assert by_title["ok"] is True
        assert by_title["note"]["id"] == "x-coredata://U/ICNote/p1"
        assert "body_html" in by_title["note"]

    def test_get_note_duplicate_title_returns_ambiguous(self) -> None:
        adapter = NotesAdapter(_sample_app)

        res = adapter.get_note(title="Duplicate Title")
        assert res["ok"] is False
        assert res["error"]["code"] == ErrorCode.AMBIGUOUS_NOTE
        assert len(res["error"]["candidates"]) == 2
        ids = {c["id"] for c in res["error"]["candidates"]}
        assert ids == {"x-coredata://U/ICNote/p3", "x-coredata://U/ICNote/p4"}

        narrowed = adapter.get_note(title="Duplicate Title", folder="Work")
        assert narrowed["ok"] is True
        assert narrowed["note"]["id"] == "x-coredata://U/ICNote/p4"

    def test_get_note_missing_and_validation(self) -> None:
        adapter = NotesAdapter(_sample_app)

        missing = adapter.get_note(note_id="x-coredata://U/ICNote/p999")
        assert missing["ok"] is False
        assert missing["error"]["code"] == ErrorCode.NOTE_NOT_FOUND

        no_args = adapter.get_note()
        assert no_args["ok"] is False
        assert no_args["error"]["code"] == ErrorCode.VALIDATION_ERROR


class TestAppendToNote:
    def test_append_preserves_existing_content_and_never_forces(self) -> None:
        app = _sample_app()
        adapter = NotesAdapter(lambda: app)

        res = adapter.append_to_note(note_id="x-coredata://U/ICNote/p1", content="Bud Light")
        assert res["ok"] is True
        assert res["appended_format"] == "text"

        note = app.notes(id=["x-coredata://U/ICNote/p1"])[0]
        assert note.append_calls == [("Bud Light", "text", False)]
        assert "Milk" in note.plaintext
        assert "Bud Light" in note.plaintext

    def test_append_refuses_rich_content_with_lost_features(self) -> None:
        adapter = NotesAdapter(_sample_app)

        res = adapter.append_to_note(note_id="x-coredata://U/ICNote/p5", content="New item")
        assert res["ok"] is False
        assert res["error"]["code"] == ErrorCode.CONTENT_LOSS_PREVENTED
        assert set(res["error"]["lost_features"]) == {"checklists", "attachments"}
        assert "remediation" in res["error"]

    def test_append_refuses_locked_note(self) -> None:
        adapter = NotesAdapter(_sample_app)

        res = adapter.append_to_note(note_id="x-coredata://U/ICNote/p6", content="New item")
        assert res["ok"] is False
        assert res["error"]["code"] == ErrorCode.LOCKED_NOTE

    def test_append_handles_database_unavailable_and_unsaved_changes(self) -> None:
        no_db_note = FakeNote(
            id="x-coredata://U/ICNote/p7",
            name="No DB",
            plaintext="hi",
            features=None,
        )
        unsaved_note = FakeNote(
            id="x-coredata://U/ICNote/p8",
            name="Unsaved",
            plaintext="hi",
            features=UnsavedChangesError("not yet flushed"),
        )
        adapter = NotesAdapter(lambda: FakeNotesApp(notes=[no_db_note, unsaved_note]))

        res_no_db = adapter.append_to_note(note_id="x-coredata://U/ICNote/p7", content="more")
        assert res_no_db["ok"] is False
        assert res_no_db["error"]["code"] == ErrorCode.DATABASE_UNAVAILABLE
        assert "Full Disk Access" in res_no_db["error"]["remediation"]

        res_unsaved = adapter.append_to_note(note_id="x-coredata://U/ICNote/p8", content="more")
        assert res_unsaved["ok"] is False
        assert res_unsaved["error"]["code"] == ErrorCode.UNSAVED_CHANGES

    def test_append_missing_note_and_validation(self) -> None:
        adapter = NotesAdapter(_sample_app)

        assert (
            adapter.append_to_note(note_id="x-coredata://U/ICNote/p999", content="x")["error"]["code"]
            == ErrorCode.NOTE_NOT_FOUND
        )
        assert (
            adapter.append_to_note(note_id="", content="x")["error"]["code"]
            == ErrorCode.VALIDATION_ERROR
        )
        assert (
            adapter.append_to_note(note_id="x-coredata://U/ICNote/p1", content="")["error"]["code"]
            == ErrorCode.VALIDATION_ERROR
        )


class TestListNotesAndFolders:
    def test_list_notes_sorting_and_filtering(self) -> None:
        adapter = NotesAdapter(_sample_app)

        by_mod = adapter.list_notes(limit=3, sort_by="modification_date", descending=True)
        assert by_mod["ok"] is True
        assert by_mod["count"] == 3
        assert by_mod["total_matches"] == 6
        assert by_mod["truncated"] is True

        by_title = adapter.list_notes(sort_by="title", descending=False)
        titles = [n["title"] for n in by_title["notes"]]
        assert titles == sorted(titles, key=str.casefold)

        in_projects = adapter.list_notes(folder="Work/Projects")
        assert in_projects["count"] == 1
        assert in_projects["notes"][0]["title"] == "WormCat Research"

    def test_list_folders_all_and_single_account(self) -> None:
        adapter = NotesAdapter(_sample_app)

        all_folders = adapter.list_folders()
        assert all_folders["ok"] is True
        assert len(all_folders["accounts"]) == 2
        assert all_folders["accounts"][0]["folders"] == ["Notes", "Work", "Work/Projects"]

        single = adapter.list_folders(account="On My Mac")
        assert single["ok"] is True
        assert len(single["accounts"]) == 1
        assert single["accounts"][0]["account"] == "On My Mac"


class TestPermissions:
    @pytest.mark.parametrize(
        "call",
        [
            lambda a: a.create_note(title="T", body="B"),
            lambda a: a.search_notes(query="test"),
            lambda a: a.get_note(note_id="x-coredata://U/ICNote/p1"),
            lambda a: a.append_to_note(note_id="x-coredata://U/ICNote/p1", content="more"),
            lambda a: a.list_notes(),
            lambda a: a.list_folders(),
        ],
    )
    def test_notes_permission_error_returns_permission_denied(self, call) -> None:
        app = FakeNotesApp(error_on_call=NotesPermissionError())
        adapter = NotesAdapter(lambda: app)

        res = call(adapter)
        assert res["ok"] is False
        assert res["error"]["code"] == ErrorCode.PERMISSION_DENIED
        assert "Automation" in res["error"]["remediation"]

    def test_scripting_bridge_unavailable_returns_permission_denied(self) -> None:
        app = FakeNotesApp(error_on_call=AttributeError("'NoneType' object has no attribute 'accounts'"))
        adapter = NotesAdapter(lambda: app)

        res = adapter.list_folders()
        assert res["ok"] is False
        assert res["error"]["code"] == ErrorCode.PERMISSION_DENIED
        assert "Automation" in res["error"]["remediation"]
