# time-tracker

A terminal-based time tracking application built with [Textual](https://textual.textualize.io/). Track time entries, tag them, filter by customer/project, and generate reports — all from the terminal.

## Features

- Full TUI interface with keyboard navigation
- Start/stop live time tracking sessions
- Create and edit entries with customer, project, description, notes, and tags
- Flexible grouping — choose which fields to group entries by (date, customer, project, description, ticket, tags)
- Filter entries by date range and text fields, with recency-ranked suggestions
- Pluggable storage backends: JSON, SQLite, PostgreSQL
- Smart recency-ranked suggestions for fast re-selection
- Configurable dark and light themes with system color-scheme detection

## Installation

Requires Python 3.12+.

```bash
# Install with pipx (standalone app install)
pipx install listcrawler-time-tracker
```

## Quick start (pipx)

```bash
# Install
pipx install listcrawler-time-tracker

# Run
time-tracker
```

Quick workflow:

1. Press `a` to add an entry and set **Ticket** to `owner/repo#123`.
2. Press `/`, search, then press `c` to continue from a previous entry.
3. Press `f` and set **Ticket** to filter by issue.
4. Press `r`, confirm export path, then choose **Export Markdown (m)**.

## Usage

```
time-tracker [--web] [--config PATH] [--backend {json|sqlite|postgres}] [--db PATH] [--postgres-url URL]
```

| Flag | Description | Default |
|------|-------------|---------|
| `--web` | Serve the same interface in a local browser | Terminal |
| `--backend` | Storage backend (`json`, `sqlite`, `postgres`) | `json` |
| `--db` | Path to JSON or SQLite database file | `~/.local/share/time-tracker/entries.json` |
| `--postgres-url` | PostgreSQL connection URL (overrides config and keyring) | `postgresql://time-tracker@localhost:5432/time-tracker` |
| `--config` | Path to config JSON file | `~/.config/time-tracker/config.json` |
| `--set-postgres-password` | Store the Postgres password in the system keyring | — |

### Browser mode

Run `time-tracker --web` and open <http://127.0.0.1:8000>. The usual keyboard
shortcuts, config, and storage options work in the browser. For example:

```bash
time-tracker --web --backend sqlite --db ./entries.db
```

The server listens only on the local machine and allows one active tab at a time.
This only coordinates clients connected to the same web-server process; separate
`time-tracker` processes can still race on the same backend file/database. Avoid
opening the same data in a separate terminal session while editing. Press
`q` in the browser to end the session, then `Ctrl+C` in the terminal to stop the server.

### Keyboard shortcuts

Press `?` in the app at any time to see the full keybinding reference. The most common ones:

| Key | Action |
|-----|--------|
| `a` | Add entry |
| `s` | Start tracking (opens entry form, begins live session) |
| `p` | Stop tracking (ends current session, saves to history) |
| `e` | Edit selected entry or group (group edit preserves individual times) |
| `n` | Edit note (opens editor with Notes focused) |
| `N` | Edit note in external editor (`$VISUAL` / `$EDITOR`) |
| `c` | Continue — start a new session pre-filled from the selected entry or group |
| `d` | Delete selected entry |
| `o` | Open ticket URL in browser |
| `t` | Toggle timeline mode (flat chronological view with gap/overlap markers) |
| `f` | Filter entries (by date range, customer, project, description, tag, ticket) |
| `g` | Open grouping dialog — choose which fields to group entries by |
| `r` | Report (time summary + notes, markdown export) |
| `w` / `W` | Write (commit) current entry / all pending changes |
| `u` / `U` | Undo current / all pending changes |
| `T` | Toggle dark/light theme |
| `?` | Show full keybinding help |
| `q` | Quit |

In the entry editor, **Notes** is a multi-line text area. Use `Ctrl+Enter` to save, `Ctrl+E` (or `Alt+E`) to open notes in your external editor (`$VISUAL` / `$EDITOR`), and `Ctrl+V` (or `Alt+V`) to open notes directly in `nvim`/`vim`/`vi` when available. The modal shows an **Edit notes in …** button using the basename of your configured editor; if no editor is configured, it falls back to vim when available.

If your editor opens in a separate window and returns immediately, the app may read the file before you finish editing. In that case, use a “wait” mode in your editor command if available.

The report dialog honors active list filters (customer/project/description/tag/ticket). If the current filter has From/To dates, those are used as the report's default start/end. Otherwise, when text filters are active, report dates default to the matching entries' date span.
Suggested markdown export filenames also include active filters (for example customer/project/tag) so saved reports are easier to distinguish.

#### Workflow examples

1. **Link an entry to a GitHub issue**
   - Press `a` (add) or `e` (edit).
   - Fill **Ticket** as `owner/repo#123` (or use **Browse…** when GitHub integration is enabled).
   - Save with `Ctrl+Enter`.

2. **Search and continue from a previous entry** (`/` → `c`)
   - Press `/`, type terms (for example `&owner/repo#123` to search by ticket).
   - Highlight the result and press `c` to continue from it.

3. **Filter by ticket**
   - Press `f`.
   - Set **Ticket** (single value or comma-separated values for OR).
   - Apply to narrow the list and the report scope.

4. **Export a report**
   - Press `r`.
   - Adjust dates if needed, review the suggested export path, then choose **Export Markdown (m)**.

#### Filtering (`f`)

Opens a dialog with inputs for date range (From / To) and text fields (customer, project, description, tag, ticket). A suggestions panel on the right shows ranked completions for text fields — navigate with Alt+↑↓ and pick with `→`. Typing also activates inline completion. Press Enter or **Apply** to apply, **Clear** to reset all filters, Escape to cancel. Active filters are shown in the mode line as `Filter (N active)`.

#### Grouping (`g`)

Entries that share the same values across all selected fields are collapsed into a single group row (shown with `▶`/`▼` indicators and an entry count). Uncheck a field to ignore differences in that field when grouping — the column displays `(~)` in the group row to indicate mixed values. The subtitle bar shows the active grouping when it differs from the default (all fields).

When **Date** is unchecked, the day-separator headers are removed entirely and entries are grouped across all dates (timestamps show the full date+time). When **Date** is checked (default), entries are separated by date headers and show time-only within each day.

`c` on a group header starts a new session pre-filled with whichever fields are identical across all entries in the group; fields that vary between entries are left blank.

## Data model

```python
class Entry(BaseModel):
    start: datetime | None
    end: datetime | None
    customer: str | None
    project: str | None
    description: str | None
    notes: str | None
    tags: list[Tag] | None

class Tag(BaseModel):
    name: str
```

Entries are the core unit. A "current" entry represents an in-progress session and is displayed with a green dot in the main table. Tags are stored as a list of `Tag` objects.

## Storage backends

All backends implement the abstract `StorageBackend` interface in [src/time_tracker/backends/base.py](src/time_tracker/backends/base.py).

### JSON (default)
Single file at `~/.local/share/time-tracker/entries.json`. Stores a list of completed entries plus a separate `current` entry. No dependencies beyond the standard library.

### SQLite
Local SQLite database. Two tables: `entries` and `current_entry`. Tags stored as a JSON string column. Supports automatic schema migration.

### PostgreSQL
Remote PostgreSQL database. Same logical schema as SQLite but uses `TIMESTAMPTZ` columns and stores tags as `TEXT[]`. For dependency setup, see [Development](#development).

**Authentication** — the connection URL is stored in config without a password. The password is kept separately in the system keyring (Gnome Keyring, KWallet, macOS Keychain, Windows Credential Locker) and injected at connect time:

```bash
# Store the password once
uv run time-tracker --set-postgres-password

# Run — password is fetched from the keyring automatically
uv run time-tracker --backend postgres --postgres-url "postgresql://user@host:5432/db"
```

The URL is saved to config so `--postgres-url` only needs to be passed once. On subsequent runs just `--backend postgres` (or set `backend` in config) is enough.

If you pass a full URL including the password via `--postgres-url`, that takes precedence over the keyring and the config value.

A `docker-compose.yml` is included for local dev (no password needed):

```bash
docker compose up -d
uv run time-tracker --backend postgres
```

If startup fails with `could not translate host name ... to address`, the PostgreSQL hostname is not resolvable from your current DNS setup. The Postgres client connects directly and does not use `http_proxy` or `https_proxy`, so those variables do not help with this class of failure.

## Configuration

Config is stored at `~/.config/time-tracker/config.json` by default. Use `--config PATH` to load and save settings at a custom location. The backend, path/URL, and UI preferences are persisted there so you don't need to pass flags every run.

### Theme

| Field | Default | Description |
|-------|---------|-------------|
| `color_scheme` | `"auto"` | Active mode: `"dark"`, `"light"`, or `"auto"` (detect from system) |
| `dark_theme` | `"textual-dark"` | Textual theme name to use in dark mode |
| `light_theme` | `"textual-light"` | Textual theme name to use in light mode |

`T` toggles between dark and light and saves the choice. `"auto"` is only resolved at startup — once you press `T`, the preference becomes explicit.

Built-in Textual theme names include: `textual-dark`, `textual-light`, `nord`, `gruvbox`, `dracula`, `catppuccin-mocha`, `catppuccin-latte`, `tokyo-night`, `monokai`, `solarized-light`.

## Project structure

```
src/time_tracker/
├── __init__.py          # CLI entry point (argument parsing, main())
├── web.py               # Local browser server and Textual session launcher
├── app.py               # TimeTrackerApp: bindings, CRUD actions, init/compose
├── app_filter.py        # FilterMixin: _apply_filter, _hidden_cols, action_filter_entries
├── app_rows.py          # RowsMixin: _build_rows, _refresh_list, status/totals display
├── app_timeline.py      # TimelineMixin: snap, _move_start/end, align, join
├── models.py            # Pydantic models: Entry, Tag
├── pending.py           # PendingChanges: staged edits/deletes, commit/cancel logic
├── config.py            # Config load/save (~/.config/time-tracker/)
├── about_modal.py       # AboutModal
├── help_modal.py        # HelpModal (keybinding reference, shown with ?)
├── modals.py            # ConfirmModal, FilterModal, GroupingModal, BulkEditModal, SearchModal, CopyToBackendModal
├── time_tracker.tcss    # Textual CSS styles
├── backends/
│   ├── base.py          # Abstract StorageBackend
│   ├── json_backend.py  # JSON file backend
│   ├── sqlite_backend.py
│   └── postgres_backend.py
├── integrations/
│   ├── base.py          # TicketProvider ABC, TicketRef, resolve_token
│   └── github.py        # GitHubProvider (PyGithub)
└── widgets/
    ├── common.py        # fmt_duration, group_entries, rank_options, GroupKey
    ├── entry_list.py    # Row/Item dataclasses and list widget types
    ├── entry_modal.py   # EntryModal (create/edit form)
    └── ticket_picker.py # TicketPickerModal (GitHub issue search)
```

## GitHub Issues integration

For dependency setup, see [Development](#development).

**Authentication** — no manual token setup is needed if the [GitHub CLI](https://cli.github.com/) is installed and authenticated (`gh auth login`). The app reads the token automatically via `gh auth token`. Alternatively, set `github_token` in `~/.config/time-tracker/config.json`.

If `github_host` includes `https://`/`http://` or a trailing slash, it is normalized automatically before calling `gh auth token --hostname`.

**Default repository** — set `github_repo` (e.g. `"owner/repo"`) in config to scope searches to one repo. Without it, searches are global across GitHub.

Once configured, a **Browse…** button appears next to the Ticket field in the entry form. It opens an issue picker with a live search (open issues by default; toggle **[ ] closed** to include closed ones). Selecting an issue fills the ticket field with `owner/repo#number`.

> **Note:** This integration uses the GitHub CLI (`gh`) to obtain the auth token if `github_token` is not set in config. The `gh` CLI must be installed and authenticated for this to work.

## Development

This repository uses [uv](https://docs.astral.sh/uv/) for development. Use `uv run ...` for project commands.

```bash
# Initial setup
uv sync

# Optional extras
uv sync --extra postgres
uv sync --extra github

# Run app from source
uv run time-tracker

# Test browser mode
uv run python -m unittest discover -s tests

# Format
uv run black src/

# Run with Textual dev console (live reload, inspector)
uv run textual run --dev src/time_tracker/__init__.py

# Start local PostgreSQL for backend testing
docker compose up -d
```
