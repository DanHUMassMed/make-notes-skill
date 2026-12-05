# macnotes-mcp

A thin, local macOS Apple Notes [Model Context Protocol (MCP)](https://modelcontextprotocol.io/) server extending [`RhetTbull/macnotesapp`](https://github.com/RhetTbull/macnotesapp) over `stdio`. Works with **OpenCode**, **Google Antigravity**, and other stdio MCP clients—with zero external API calls and no background daemons.

## Where the MCP Server Runs From

To keep live MCP clients decoupled from active development in this repository, `macnotes-mcp` is deployed globally via `uv tool install`:

- **Deployed executable (registered in MCP clients):** `/Users/dan/.local/bin/macnotes-mcp`
- **Isolated virtual environment (managed by `uv`):** `~/.local/share/uv/tools/macnotes-mcp/`
- **Source repository (development & tests):** `/Users/dan/Code/Vibe_Coding/make-notes-skill/`
- **Global agent skill:** `~/.agents/skills/apple-notes/SKILL.md` (symlinked at `~/.gemini/config/skills/apple-notes`)

Both OpenCode and Antigravity execute `/Users/dan/.local/bin/macnotes-mcp` directly on demand over `stdio`—no LaunchAgent, no background service, and no reliance on the current working directory or interactive `PATH`.

## Installation & Deployment

```bash
# 1. Install dev/test environment in this repo
make install

# 2. Run linter and unit tests
make lint
make test

# 3. Deploy (or re-deploy after local edits) to ~/.local/bin/macnotes-mcp
make deploy
```

> Re-run `make deploy` whenever you make changes in `src/macnotes_mcp/` that you want OpenCode and Antigravity to pick up, then reload/restart your client.

The original `macnotesapp` CLI remains directly usable in the repo virtual environment (`.venv/bin/notes`).

## Architecture

```text
OpenCode (~/.config/opencode/opencode.jsonc)  ──┐
                                                ├── stdio JSON-RPC ──> ~/.local/bin/macnotes-mcp
Antigravity (~/.gemini/config/mcp_config.json) ─┘                            │
                                                                             ▼
                                                              server.py (FastMCP / MCPServer)
                                                                             │
                                                                             ▼
                                                              adapter.py (NotesAdapter)
                                                                             │
                                                                             ▼
                                                              macnotesapp (NotesApp backend="auto")
                                                                ├─ Read-only NoteStore.sqlite (Full Disk Access)
                                                                └─ ScriptingBridge / AppleScript (Automation)
```

- **Core library separation:** `macnotesapp` stays untouched and independent of MCP.
- **Thin adapter:** `src/macnotes_mcp/adapter.py` handles input validation, duplicate-title disambiguation (`AMBIGUOUS_NOTE`), structured JSON responses, and error mapping.
- **Stdout hygiene:** All diagnostics are routed strictly to `stderr`; `stdout` carries only MCP JSON-RPC frames.

## MCP Tool Reference (Core MVP)

| Tool | Read-Only | Description |
| --- | --- | --- |
| `create_note(title, body, folder?, account?, content_format?)` | No | Create a new note (`content_format`: `"text"`, `"markdown"`, or `"html"`). |
| `search_notes(query, folder?, account?, limit?)` | Yes | Search note titles and plaintext bodies; returns metadata and concise snippets. |
| `get_note(note_id?, title?, folder?, account?, include_html?)` | Yes | Read full note content and metadata. Returns `AMBIGUOUS_NOTE` with candidates if multiple notes match `title`. |
| `append_to_note(note_id, content, content_format?)` | No | Safely append to an existing note by `note_id` (`force=False`). Refuses with `CONTENT_LOSS_PREVENTED` if rich content would be lost. |
| `list_notes(folder?, account?, limit?, sort_by?, descending?)` | Yes | Fast metadata-only listing sorted by `modification_date`, `creation_date`, or `title`. |
| `list_folders(account?)` | Yes | List accounts, default folders, and hierarchical folder paths (e.g., `Work/Projects`). |

*Planned later phase:* `create_folder`, `move_note`, and `check_status`.

### Structured Error Codes

All failures return `{"ok": false, "error": {"code": "...", "message": "...", ...}}`:

- `VALIDATION_ERROR`, `NOTE_NOT_FOUND`, `AMBIGUOUS_NOTE` (includes `candidates`), `FOLDER_NOT_FOUND`, `ACCOUNT_NOT_FOUND`
- `CONTENT_LOSS_PREVENTED` (includes `lost_features` + `remediation`)
- `LOCKED_NOTE`, `PERMISSION_DENIED`, `DATABASE_UNAVAILABLE`, `UNSAVED_CHANGES`, `NOTES_ERROR`

## Client Configuration

### OpenCode (`~/.config/opencode/opencode.jsonc`)

```jsonc
{
  "mcp": {
    "macnotes-mcp": {
      "type": "local",
      "command": ["/Users/dan/.local/bin/macnotes-mcp"],
      "enabled": true
    }
  }
}
```

Restart OpenCode (or start a new session) to load updated MCP config or binaries.

### Google Antigravity (`~/.gemini/config/mcp_config.json`)

```json
{
  "mcpServers": {
    "macnotes-mcp": {
      "$typeName": "exa.cascade_plugins_pb.CascadePluginCommandTemplate",
      "command": "/Users/dan/.local/bin/macnotes-mcp",
      "args": [],
      "env": {}
    }
  }
}
```

Refresh MCP servers in Antigravity (or restart the client) to load the server and the `apple-notes` skill.

## macOS Permissions & Troubleshooting

1. **Automation (`Notes.app`) — Required for all writes and ScriptingBridge reads:**
   - macOS prompts automatically on first call.
   - Grant in **System Settings → Privacy & Security → Automation** for the *host app* launching the MCP server (your terminal / OpenCode and Antigravity).
2. **Full Disk Access (`NoteStore.sqlite`) — Required for fast SQLite reads, tags, and safe-append verification:**
   - macOS **never** prompts for Full Disk Access automatically.
   - Add the host app manually in **System Settings → Privacy & Security → Full Disk Access**, then restart that app.
   - Without Full Disk Access, reads fall back to ScriptingBridge, while `append_to_note` intentionally returns `DATABASE_UNAVAILABLE` rather than risking loss of attachments or checklists.

## Testing

```bash
# Unit tests (mocked NotesApp, fast, safe)
make test

# Opt-in real macOS Notes.app integration test (uses & deletes a temporary folder)
make test-integration
```

## Known Limitations

- **Rich-content append:** Apple Notes scripting modifies notes by replacing HTML. `append_to_note` always runs with `force=False` and refuses to modify notes containing checklists, attachments, tags, mentions, block quotes, highlights, or colors.
- **Locked notes:** Password-protected notes cannot be read or modified via scripting (`LOCKED_NOTE`).
- **IMAP accounts (e.g., Gmail):** Not stored in `NoteStore.sqlite`; always read via ScriptingBridge and cannot use database-only checks.
- **Notes.app flush latency:** Notes.app flushes edits to `NoteStore.sqlite` asynchronously (1–20s). Consecutive calls share one `NotesApp` instance to track unsaved writes; if a rapid append hits an unflushed note, retry after a few seconds (`UNSAVED_CHANGES`).
