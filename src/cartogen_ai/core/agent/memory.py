"""
Spatial Memory Manager for Cartogen AI.
Provides project-bound long-term spatial memory, sidecar SQLite database persistence,
and global user memory (via QgsSettings).
"""

import contextlib
import os
import json
import sqlite3

try:
    from qgis.core import QgsProject, QgsSettings
    from .qgis_compat import get_project_custom_property, set_project_custom_property
    QGIS_AVAILABLE = True
except ImportError:
    QGIS_AVAILABLE = False

from ...infrastructure.settings_keys import (
    PROJECT_PROPERTY_MEMORY as PROJECT_MEMORY_KEY,
    SETTINGS_GLOBAL_MEMORY as GLOBAL_MEMORY_KEY,
    SETTINGS_PERSIST_PROJECT_MEMORY as PERSIST_PROJECT_MEMORY_KEY,
)
from ..logger import log_warning, log_error, log_event


def describe_project_memory_storage(persist_enabled) -> str:
    """One line for the Memory dialog saying where the notes below live. rc40 hand test OI-95: the dialog listed notes the tester
    never asked for (layer styling remembered for the next similar map) with no sign of whether they were written to the project
    file, so it read as saved without consent. Notes are always kept in memory for the session; they reach the project file and
    its sidecar only when the persist setting is on."""
    if persist_enabled:
        return ("Saved with the project: ON. These notes are written to the project file and its sidecar database. "
                "The default is OFF, so this was switched on in this QGIS profile: to keep notes for this session only, untick "
                "'Save project notes/memory in the project file and sidecar database' in Settings.")
    return ("Saved with the project: OFF. These notes exist only in this session and are gone when QGIS closes. "
            "Nothing below is written to the project file.")


def is_project_memory_persist_enabled() -> bool:
    """Whether project-scoped memory notes should be written to the two
    persistent, shareable locations (the sidecar SQLite file next to the
    .qgz, and the QgsProject custom property embedded inside the .qgz
    itself) -- opt-in, default OFF, mirroring chat_persistence.py's
    is_persist_enabled(). GDPR review finding F6
    (docs/GDPR_COMPLIANCE_REVIEW.docx): unlike chat history, project memory
    was previously written unconditionally to both locations with no way to
    turn it off, even though the same "a .qgz/sidecar file is a shareable
    artifact" risk applies identically -- a user who shares just the .qgz
    still shares the notes embedded in it; a user who copies the whole
    project folder additionally shares the separate .sqlite file, likely
    without realizing it's a second copy of the same data. The in-memory
    cache this session uses is unaffected by this setting -- it's needed
    for the agent to function within the current session regardless, and
    never leaves the running process."""
    if not QGIS_AVAILABLE:
        return False
    try:
        return bool(QgsSettings().value(PERSIST_PROJECT_MEMORY_KEY, False, type=bool))
    except Exception as _exc:
        log_event("swallowed_exception", tag="Tools", tool="is_project_memory_persist_enabled", error_class=type(_exc).__name__, error=True)
        return False


def _safe_int(value, default=0):
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _stable_details(details):
    """The same operation arguments always render the same text: a stringified dict is re-rendered with its keys sorted. The captured
    prompts differed between runs only in the key order of {'output_name': ..., 'distance': ...}, which breaks a cached prompt prefix.
    Anything that is not a plain dict literal is returned unchanged."""
    with contextlib.suppress(Exception):
        import ast
        value = ast.literal_eval(details) if isinstance(details, str) else details
        if isinstance(value, dict):
            return "{" + ", ".join(f"{k!r}: {value[k]!r}" for k in sorted(value, key=str)) + "}"
    return details


@contextlib.contextmanager
def _closing_connection(path):
    conn = sqlite3.connect(path)
    try:
        with conn:  # commit on success, roll back on error
            yield conn
    finally:
        conn.close()


class SpatialMemoryManager:
    """Manages short-term and long-term memory with sidecar SQLite database storage."""

    def __init__(self):
        self._in_memory_project_notes = {}
        self._in_memory_global_notes = {}
        self._in_memory_actions = []
        self._db_path = self._get_db_path()
        self._init_db()
        self._forget_unsaved_project()

    def switch_project(self):
        """R07 (merged register N5): forget the previous project's notes and actions and point the sidecar database at the project now
        open. The orchestrator is cached across projects and this manager was built once, so its note cache and its database path stayed
        on the first project: notes made in project A were shown in project B, written into B's own .qgz on B's next note, and
        clear_project_notes in B emptied A's sidecar file. Global notes are the person's own and stay. Called on every project switch
        (agent_orchestrator.reset_project_scoped_state); the same instance is kept because the tool modules hold a reference to it."""
        self._in_memory_project_notes = {}
        self._in_memory_actions = []
        self._db_path = self._get_db_path()
        self._init_db()
        self._forget_unsaved_project()

    @staticmethod
    def _unsaved_db_path() -> str:
        """The one file every project that has never been saved writes its notes to (it has no folder of its own yet)."""
        return os.path.join(os.path.expanduser("~"), "cartogen_ai_spatial_memory.sqlite")

    def _forget_unsaved_project(self):
        """1.20.1 test run (2026-12-26, row C46 step 6): every unsaved project shares _unsaved_db_path(), so a note made in one new project
        showed up in the next. A new unsaved project starts empty: the project notes and actions left in that shared file are dropped. They
        belonged to a project that was never saved; one that was saved took its notes along (adopt_file_name). Global notes are not touched."""
        if os.path.normcase(self._db_path) != os.path.normcase(self._unsaved_db_path()):
            return
        try:
            with self._connect() as conn:
                conn.execute("DELETE FROM spatial_notes WHERE scope = 'project'")
                conn.execute("DELETE FROM spatial_actions")
        except (sqlite3.Error, OSError) as e:
            log_event("sqlite_forget_unsaved_failed", tag="MemoryManager", error_class=type(e).__name__, error=True)

    def adopt_file_name(self):
        """Called when the open project gets a file name (its first Save As, by hand or by save_project). Before, the manager kept writing to
        the shared unsaved-project file until the project was reopened, so a note made right after the first save leaked into every new
        project. The project notes and actions made while it was unsaved move into the project's own sidecar file, and later notes go there.
        Does nothing when the path does not change (a plain save) or when notes are not kept in files (the setting is off)."""
        new_path = self._get_db_path()
        old_path = self._db_path
        if os.path.normcase(new_path) == os.path.normcase(old_path):
            return
        moved = os.path.normcase(old_path) == os.path.normcase(self._unsaved_db_path())
        self._db_path = new_path
        self._init_db()
        if not moved or not is_project_memory_persist_enabled():
            return
        try:
            with _closing_connection(old_path) as old:
                notes = old.execute("SELECT key, value FROM spatial_notes WHERE scope = 'project'").fetchall()
                actions = old.execute("SELECT action, details FROM spatial_actions").fetchall()
            with self._connect() as conn:
                conn.executemany("INSERT OR REPLACE INTO spatial_notes (scope, key, value) VALUES ('project', ?, ?)", notes)
                conn.executemany("INSERT INTO spatial_actions (action, details) VALUES (?, ?)", actions)
            with _closing_connection(old_path) as old:
                old.execute("DELETE FROM spatial_notes WHERE scope = 'project'")
                old.execute("DELETE FROM spatial_actions")
        except (sqlite3.Error, OSError) as e:
            log_event("sqlite_adopt_failed", tag="MemoryManager", error_class=type(e).__name__, error=True)

    def _get_db_path(self) -> str:
        if QGIS_AVAILABLE:
            try:
                proj_path = QgsProject.instance().fileName()
                if proj_path:
                    base_dir = os.path.dirname(proj_path)
                    proj_name = os.path.splitext(os.path.basename(proj_path))[0]
                    return os.path.join(base_dir, f"{proj_name}_spatial_memory.sqlite")
            except Exception as e:
                log_event("swallowed_exception", tag="Memory", tool="memory_db_path_lookup",
                          error_class=type(e).__name__, error=True)

        return self._unsaved_db_path()

    def _connect(self):
        """Opens the sidecar DB as a context manager that commits on success, rolls back on error and ALWAYS closes.
        Why: the old pattern (connect ... commit ... close inside a try) skipped close() when a statement raised (locked or
        read-only file), leaving the handle open -- on Windows that keeps the sidecar file locked until QGIS exits, and the test
        run showed 'unclosed database' ResourceWarnings. sqlite3's own `with conn` only commits and never closes."""
        return _closing_connection(self._db_path)

    def _init_db(self):
        try:
            with self._connect() as conn:
                cursor = conn.cursor()
                cursor.execute("""
                    CREATE TABLE IF NOT EXISTS spatial_notes (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        scope TEXT,
                        key TEXT UNIQUE,
                        value TEXT,
                        updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                    )
                """)
                cursor.execute("""
                    CREATE TABLE IF NOT EXISTS spatial_actions (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        action TEXT,
                        details TEXT,
                        timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                    )
                """)
        except Exception as e:
            log_event("sqlite_init_failed", tag="MemoryManager", error_class=type(e).__name__, error=True)

    def store_project_note(self, key: str, value: str) -> dict:
        """Stores a note in the active project scope. Always kept in the
        in-memory cache for this session; only written to the two
        persistent, shareable locations (sidecar SQLite DB, QgsProject
        custom property) when is_project_memory_persist_enabled() -- see
        that function's docstring for why (GDPR review finding F6)."""
        self._in_memory_project_notes[key] = value

        if not is_project_memory_persist_enabled():
            return {"success": True, "key": key, "value": value, "scope": "project", "persisted": False}

        # Persist in SQLite sidecar DB
        try:
            with self._connect() as conn:
                cursor = conn.cursor()
                cursor.execute(
                    "INSERT OR REPLACE INTO spatial_notes (scope, key, value) VALUES (?, ?, ?)",
                    ("project", key, value)
                )
        except Exception as e:
            log_event("sqlite_store_failed", tag="MemoryManager", error_class=type(e).__name__, error=True)

        if QGIS_AVAILABLE:
            try:
                proj = QgsProject.instance()
                notes = self.get_project_notes()
                notes[key] = value
                set_project_custom_property(proj, PROJECT_MEMORY_KEY, json.dumps(notes))
            except Exception as e:
                log_event("failed_to_persist_project_note", tag="MemoryManager", error_class=type(e).__name__, error=True)

        # C46A, v5 Haiku run 2027-01-02: a note stored after a save leaves the project changed, so closing asks to save; say so in the reply.
        return {"success": True, "key": key, "value": value, "scope": "project", "db_path": self._db_path, "persisted": True,
                "note": "The note is in the open project and goes into the project file at the next save." if QGIS_AVAILABLE else ""}

    def clear_project_notes(self) -> dict:
        """Clears all project-scoped notes from every storage location store_project_note
        writes to: the in-memory cache, the sidecar SQLite DB, and the QgsProject custom
        property. Symmetric with store_project_note -- clearing only one location would
        leave the note reappearing on next load."""
        self._in_memory_project_notes = {}

        try:
            with self._connect() as conn:
                cursor = conn.cursor()
                cursor.execute("DELETE FROM spatial_notes WHERE scope = 'project'")
        except Exception as e:
            log_event("sqlite_clear_failed", tag="MemoryManager", error_class=type(e).__name__, error=True)

        if QGIS_AVAILABLE:
            try:
                set_project_custom_property(QgsProject.instance(), PROJECT_MEMORY_KEY, json.dumps({}))
            except Exception as e:
                log_event("failed_to_clear_project_note_property", tag="MemoryManager", error_class=type(e).__name__, error=True)

        return {"success": True, "scope": "project"}

    def get_project_notes(self) -> dict:
        """Retrieves all project notes: the in-memory cache always, plus the
        persistent sidecar SQLite/QgsProject-property stores when
        is_project_memory_persist_enabled() -- mirroring
        chat_persistence.py's load_chat_history(), reading previously-saved
        persistent data is gated the same way writing it is, so turning
        persistence off also stops surfacing whatever was saved under the
        old always-on behavior or from an earlier session where it was on.
        This does not delete that on-disk data -- see clear_project_notes()
        for that, which still clears all three locations unconditionally
        regardless of this setting."""
        if not is_project_memory_persist_enabled():
            return dict(self._in_memory_project_notes)

        try:
            with self._connect() as conn:
                cursor = conn.cursor()
                cursor.execute("SELECT key, value FROM spatial_notes WHERE scope = 'project'")
                rows = cursor.fetchall()
            for k, v in rows:
                self._in_memory_project_notes[k] = v
        except Exception as e:
            log_warning(f"Failed to read project memory from SQLite: {e}", tag="MemoryManager")

        if QGIS_AVAILABLE:
            try:
                raw = get_project_custom_property(QgsProject.instance(), PROJECT_MEMORY_KEY, "{}")
                if isinstance(raw, str) and raw.strip():
                    loaded = json.loads(raw)
                    if isinstance(loaded, dict):
                        self._in_memory_project_notes.update(loaded)
            except Exception as e:
                log_warning(f"Failed to read project memory from QgsProject: {e}", tag="MemoryManager")

        return dict(self._in_memory_project_notes)

    def store_global_note(self, key: str, value: str) -> dict:
        """Stores a global preference note across sessions."""
        self._in_memory_global_notes[key] = value
        if QGIS_AVAILABLE:
            try:
                settings = QgsSettings()
                notes = self.get_global_notes()
                notes[key] = value
                settings.setValue(GLOBAL_MEMORY_KEY, json.dumps(notes))
            except Exception as e:
                log_error(f"Failed to persist global note: {e}", tag="MemoryManager")
        return {"success": True, "key": key, "value": value, "scope": "global"}

    def get_global_notes(self) -> dict:
        """Retrieves all global notes across QGIS sessions."""
        if QGIS_AVAILABLE:
            try:
                settings = QgsSettings()
                raw = settings.value(GLOBAL_MEMORY_KEY, "{}")
                if isinstance(raw, str) and raw.strip():
                    loaded = json.loads(raw)
                    if isinstance(loaded, dict):
                        self._in_memory_global_notes.update(loaded)
            except Exception as e:
                log_warning(f"Failed to read global notes from QgsSettings: {e}", tag="MemoryManager")
        return dict(self._in_memory_global_notes)

    def clear_global_notes(self) -> dict:
        """Clears every global note in one action -- the bulk counterpart to
        delete_global_note()'s single-key removal. Added to close GDPR review
        finding F1 (docs/GDPR_COMPLIANCE_REVIEW.docx, cartogen-ai-community):
        global memory previously had no erasure path at all beyond a user
        manually wiping QgsSettings outside the plugin. delete_global_note()
        (added for the self-learning panel's "Forget Selected" control) only
        ever removes one key at a time and the UI wired to it filters to
        pref:/rule:/usage: entries -- neither closes F1's actual requirement,
        which is a way to erase ALL global memory (any key, any writer) in one
        action, matching clear_project_notes()'s existing scope/semantics.
        Symmetric with clear_project_notes(): clears the in-memory cache AND
        the QgsSettings-backed store, since a partial clear would just have
        the note reappear on next get_global_notes() call."""
        self._in_memory_global_notes = {}
        if QGIS_AVAILABLE:
            try:
                settings = QgsSettings()
                settings.setValue(GLOBAL_MEMORY_KEY, json.dumps({}))
            except Exception as e:
                log_error(f"Failed to clear global notes: {e}", tag="MemoryManager")
        return {"success": True, "scope": "global"}

    def delete_global_note(self, key: str) -> dict:
        """Removes a single global note (used by the learning module's
        pref:*/rule:*/usage:* entries, and by the memory panel's "Forget"
        control -- store_global_note has no per-key delete counterpart today,
        and an editable memory panel needs one: a user has to be able to
        remove a wrong inferred preference or a stale correction rule
        without wiping every other global note via QgsSettings by hand."""
        self.get_global_notes()  # ensure in-memory cache is populated first
        existed = key in self._in_memory_global_notes
        self._in_memory_global_notes.pop(key, None)
        if QGIS_AVAILABLE:
            try:
                settings = QgsSettings()
                settings.setValue(GLOBAL_MEMORY_KEY, json.dumps(self._in_memory_global_notes))
            except Exception as e:
                log_error(f"Failed to persist global note deletion: {e}", tag="MemoryManager")
        return {"success": True, "key": key, "existed": existed, "scope": "global"}

    def log_spatial_action(self, action: str, details: str):
        """Logs a completed spatial processing step to SQLite DB and memory."""
        entry = {"action": action, "details": details}
        self._in_memory_actions.append(entry)
        if len(self._in_memory_actions) > 50:
            self._in_memory_actions = self._in_memory_actions[-50:]

        try:
            with self._connect() as conn:
                cursor = conn.cursor()
                cursor.execute("INSERT INTO spatial_actions (action, details) VALUES (?, ?)", (action, details))
        except Exception as e:
            log_warning(f"Failed to log spatial action to SQLite: {e}", tag="MemoryManager")


    def get_action_history(self) -> list:
        return list(self._in_memory_actions)

    def get_formatted_memory_context(self, for_model=False) -> str:
        """Formats active memory into a markdown block for agent system prompt injection.

        Global notes are bucketed by key prefix (pref:/rule:/usage:) rather than
        dumped into one flat "User Global Preferences" list -- see services/learning.py,
        which is what actually writes pref:*/rule:*/usage:* entries via
        store_global_note/get_global_notes. Splitting them here gives the model (and
        the memory panel in ui/memory_dialog.py, which renders this same string)
        clearly labeled sections instead of a mix of raw keys. Any pre-existing
        global note that predates this categorization (no recognized prefix) still
        renders under "User Global Preferences" exactly as before, so nothing already
        stored is silently hidden by this change."""
        proj_notes = self.get_project_notes()
        glob_notes = self.get_global_notes()
        actions = self.get_action_history()[-5:]

        preferences = {k[len("pref:"):]: v for k, v in glob_notes.items() if k.startswith("pref:")}
        rules = {k: v for k, v in glob_notes.items() if k.startswith("rule:")}
        usage = {k[len("usage:"):]: v for k, v in glob_notes.items() if k.startswith("usage:")}
        other_notes = {
            k: v for k, v in glob_notes.items()
            if not (k.startswith(("pref:", "rule:", "usage:")))
        }

        lines = ["## \U0001f9e0 SPATIAL MEMORY CONTEXT"]

        if proj_notes:
            lines.append("### Project Notes:")
            for k, v in proj_notes.items():
                lines.append(f"- **{k}**: {v}")
        else:
            lines.append("### Project Notes: (None stored)")

        # for_model=True (the system prompt) leaves out what the Memory panel shows for the person but the model cannot use. The captured
        # 2026-10-10 requests showed "preferred_provider: gemini (used in 36/37 recent sessions)" and "tool:update_task: used 68 times" in
        # the prompt: both change on almost every run, so two otherwise identical requests never shared a prompt prefix (cache misses), and
        # neither affects any decision the model makes. Project notes, correction rules and recent operations stay.
        if preferences and not for_model:
            lines.append("### Learned Preferences (auto-detected -- treat as a soft default, not a hard rule):")
            for k, v in preferences.items():
                lines.append(f"- **{k}**: {v}")

        if rules:
            lines.append("### Correction Rules (from past user corrections -- follow these):")
            # Sorted so the most recently added rule (highest index) reads last,
            # i.e. most-recent-and-most-likely-relevant ends up closest to the
            # rest of the prompt the model attends to most.
            lines.extend(f"- {rules[k]}" for k in sorted(rules, key=lambda rk: (len(rk), rk)))

        if usage and not for_model:
            lines.append("### Usage Patterns (most-used first, for context only -- not an instruction to keep using them):")
            top_usage = sorted(usage.items(), key=lambda kv: _safe_int(kv[1]), reverse=True)[:5]
            for k, v in top_usage:
                lines.append(f"- **{k}**: used {v} times")

        if other_notes:
            lines.append("### User Global Preferences:")
            for k, v in other_notes.items():
                lines.append(f"- **{k}**: {v}")

        if actions:
            lines.append("### Recent Spatial Operations Executed:")
            lines.extend(f"- `{act['action']}`: {_stable_details(act['details']) if for_model else act['details']}"
                         for act in actions)

        return "\n".join(lines)
