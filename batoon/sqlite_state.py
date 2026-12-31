"""Local SQLite persistence for explicitly scoped conversation state."""
import asyncio
import json
import re
import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from pathlib import Path

from .offset_store import _sqlite_file_path
from .state import (
    ConditionalClearStateStore, ConversationState, InspectingStateStore, MergingTransitionStateStore,
    MatchingTransitionStateStore, MatchingUpdateStateStore, MatchingClearStateStore,
    RevisionedDraft, RevisionedDraftStateStore, RevisingDraftStateStore,
    PruningTransitionStateStore, RemovingStateStore, TakenStateData, TakingTransitionStateStore,
    TransitionStateStore, UpdatingStateStore, _encode_data,
    _encode_state, _merge_transition_data, _prepare_prune_transition, _prepare_removal, _prepare_update,
    _GuardData, _matches_expected_data, _prepare_matching_transition, _prepare_matching_update, _prepare_expected_data,
    _prune_transition_record, _take_transition_record,
    _prepare_revisioned_open, _create_revisioned_draft, _resume_revisioned_draft,
    _prepare_revisioned_edit, _edit_revisioned_draft,
    _remove_keys, _state_key, _StateData, _transition_data, _validate_json, _validate_state_name,
)


_TABLE_NAME = "batoon_conversation_state_v1"
_TABLE_SQL = (
    "CREATE TABLE batoon_conversation_state_v1 ("
    "project_key TEXT NOT NULL, chat_id TEXT NOT NULL, user_id TEXT NOT NULL, "
    "state TEXT NOT NULL, data TEXT NOT NULL, PRIMARY KEY (project_key, chat_id, user_id))"
)
_PROJECT_KEY = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")
_RecordKey = tuple[str, str, str]


def _decode_storage_text(value: bytes) -> str:
    # The driver's default TEXT decoding error can include the column contents.
    try:
        return value.decode("utf-8")
    except UnicodeDecodeError:
        pass
    raise ValueError("Stored conversation state is invalid.")


def _decode_object(items: list[tuple[str, object]]) -> dict[str, object]:
    result = dict(items)
    if len(result) != len(items):
        raise ValueError("Duplicate state data keys.")
    return result


class SQLiteStateStore(
    InspectingStateStore, TransitionStateStore, MergingTransitionStateStore, UpdatingStateStore,
    RemovingStateStore, ConditionalClearStateStore, PruningTransitionStateStore, TakingTransitionStateStore,
    MatchingTransitionStateStore, MatchingUpdateStateStore, MatchingClearStateStore, RevisionedDraftStateStore,
    RevisingDraftStateStore,
):
    """Persist one project's conversation state in an explicit local SQLite file."""

    def __init__(self, path: str | Path, *, project_key: str) -> None:
        location = _sqlite_file_path(path)
        if type(project_key) is not str:
            raise TypeError("project_key must be a string.")
        if _PROJECT_KEY.fullmatch(project_key) is None:
            raise ValueError("project_key must be 1–64 ASCII letters, digits, periods, hyphens or underscores.")
        self._path = location
        self._project_key = project_key

    async def get(self, chat_id: int, user_id: int) -> ConversationState | None:
        return await asyncio.to_thread(self._get, self._key(chat_id, user_id))

    async def peek(self, chat_id: int, user_id: int) -> ConversationState | None:
        """Read a saved conversation without creating a database or state table."""
        return await asyncio.to_thread(self._peek, self._key(chat_id, user_id))

    async def count_records(self, *, state: str | None = None) -> int:
        """Count this project's stored records, optionally at one exact stage.

        A missing database or state table returns zero without creating it.
        This read-only SQL aggregate does not decode answer data, validate
        individual stored payloads or count unique users. Each call is its
        own snapshot, not a live queue or external-delivery indicator.
        """
        if state is not None:
            _validate_state_name(state)
        return await asyncio.to_thread(self._count_records, state)

    async def set(
        self, chat_id: int, user_id: int, state: str, *, data: _StateData | None = None,
    ) -> None:
        key = self._key(chat_id, user_id)
        state, encoded = _encode_state(state, data)
        await asyncio.to_thread(self._set, key, state, encoded)

    async def clear(self, chat_id: int, user_id: int) -> bool:
        return await asyncio.to_thread(self._clear, self._key(chat_id, user_id))

    async def clear_if(self, chat_id: int, user_id: int, expected: str) -> bool:
        key = self._key(chat_id, user_id)
        _validate_state_name(expected)
        return await asyncio.to_thread(self._clear_if, key, expected)

    async def clear_match(
        self, chat_id: int, user_id: int, expected: str, *, expected_data: _GuardData,
    ) -> bool:
        key = self._key(chat_id, user_id)
        _validate_state_name(expected)
        guard = _prepare_expected_data(expected_data)
        return await asyncio.to_thread(self._clear_match, key, expected, guard)

    async def transition(
        self, chat_id: int, user_id: int, expected: str | None, new_state: str, *,
        data: _StateData | None = None,
    ) -> bool:
        key = self._key(chat_id, user_id)
        name, encoded = _transition_data(expected, new_state, data)
        return await asyncio.to_thread(self._transition, key, expected, name, encoded)

    async def open_revisioned(
        self, chat_id: int, user_id: int, stage: str, *, revision_key: str = "revision",
        data: _StateData | None = None,
    ) -> RevisionedDraft | None:
        key = self._key(chat_id, user_id)
        initial = _prepare_revisioned_open(stage, revision_key, data)
        return await asyncio.to_thread(self._open_revisioned, key, stage, revision_key, initial)

    async def revise_draft(
        self, chat_id: int, user_id: int, stage: str, *, revision: int,
        data: _StateData, revision_key: str = "revision",
    ) -> RevisionedDraft | None:
        key = self._key(chat_id, user_id)
        edit = _prepare_revisioned_edit(stage, revision, revision_key, data)
        return await asyncio.to_thread(self._revise_draft, key, stage, revision, revision_key, edit)

    async def transition_merge(
        self, chat_id: int, user_id: int, expected: str | None, new_state: str, *,
        data: _StateData | None = None,
    ) -> bool:
        key = self._key(chat_id, user_id)
        name, encoded = _transition_data(expected, new_state, data)
        return await asyncio.to_thread(self._transition, key, expected, name, encoded, merge=True)

    async def transition_match(
        self, chat_id: int, user_id: int, expected: str, new_state: str, *,
        expected_data: _GuardData, data: _StateData | None = None,
    ) -> ConversationState | None:
        key = self._key(chat_id, user_id)
        name, guard, encoded = _prepare_matching_transition(expected, new_state, expected_data, data)
        return await asyncio.to_thread(self._transition_match, key, expected, name, guard, encoded)

    async def transition_prune(
        self, chat_id: int, user_id: int, expected: str, new_state: str, *,
        remove: tuple[str, ...], data: _StateData | None = None,
    ) -> bool:
        key = self._key(chat_id, user_id)
        name, patch, removal = _prepare_prune_transition(expected, new_state, remove, data)
        return await asyncio.to_thread(self._transition_prune, key, expected, name, patch, removal)

    async def transition_take(
        self, chat_id: int, user_id: int, expected: str, new_state: str, *,
        remove: tuple[str, ...], data: _StateData | None = None,
    ) -> TakenStateData | None:
        key = self._key(chat_id, user_id)
        name, patch, removal = _prepare_prune_transition(expected, new_state, remove, data)
        return await asyncio.to_thread(self._transition_take, key, expected, name, patch, removal)

    async def update_data(
        self, chat_id: int, user_id: int, data: _StateData, *, expected: str | None = None,
    ) -> ConversationState | None:
        key = self._key(chat_id, user_id)
        patch = _prepare_update(data, expected)
        return await asyncio.to_thread(self._update_data, key, patch, expected)

    async def update_match(
        self, chat_id: int, user_id: int, expected: str, *,
        expected_data: _GuardData, data: _StateData,
    ) -> ConversationState | None:
        key = self._key(chat_id, user_id)
        guard, patch = _prepare_matching_update(expected, expected_data, data)
        return await asyncio.to_thread(self._update_match, key, expected, guard, patch)

    async def remove_data(
        self, chat_id: int, user_id: int, *keys: str, expected: str | None = None,
    ) -> ConversationState | None:
        key = self._key(chat_id, user_id)
        removal = _prepare_removal(keys, expected)
        return await asyncio.to_thread(self._remove_data, key, removal, expected)

    def _key(self, chat_id: int, user_id: int) -> _RecordKey:
        chat, user = _state_key(chat_id, user_id)
        return self._project_key, str(chat), str(user)

    @contextmanager
    def _connect(self, *, write: bool = False) -> Iterator[sqlite3.Connection]:
        with closing(sqlite3.connect(self._path, timeout=5.0)) as db, db:
            db.text_factory = _decode_storage_text
            db.execute("PRAGMA foreign_keys = OFF")  # Connection-local: no cascading changes.
            # Hold the writer reservation across schema/trigger validation and the
            # mutation. Otherwise another connection can install a trigger after
            # validation but before the original write transaction begins.
            if write:
                db.execute("BEGIN IMMEDIATE")
            self._table(db, create=True)
            yield db

    @staticmethod
    def _table(db: sqlite3.Connection, *, create: bool) -> bool:
        existing = db.execute(
            "SELECT type, sql FROM sqlite_master WHERE name = ? COLLATE NOCASE",
            (_TABLE_NAME,),
        ).fetchone()
        if existing is None:
            if not create:
                return False
            db.execute(_TABLE_SQL.replace("CREATE TABLE ", "CREATE TABLE IF NOT EXISTS ", 1))
            existing = db.execute(
                "SELECT type, sql FROM sqlite_master WHERE name = ? COLLATE NOCASE",
                (_TABLE_NAME,),
            ).fetchone()
        trigger = db.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'trigger' AND tbl_name = ? COLLATE NOCASE LIMIT 1",
            (_TABLE_NAME,),
        ).fetchone()
        if existing != ("table", _TABLE_SQL) or trigger is not None:
            raise sqlite3.DatabaseError("Incompatible Batoon conversation state table.")
        return True

    @contextmanager
    def _read_snapshot(self) -> Iterator[sqlite3.Connection | None]:
        """Use the existing non-initializing read-only state snapshot."""
        try:
            self._path.stat()
        except FileNotFoundError:
            yield None
            return
        try:
            handle = sqlite3.connect(self._path.as_uri() + "?mode=ro", uri=True, timeout=5.0)
        except sqlite3.OperationalError as error:
            if getattr(error, "sqlite_errorcode", None) == sqlite3.SQLITE_CANTOPEN:
                try:
                    self._path.stat()
                except FileNotFoundError:
                    yield None
                    return
                except OSError:
                    pass  # The diagnostic probe must not replace the original error.
            raise
        with closing(handle) as db:
            db.text_factory = _decode_storage_text
            db.execute("BEGIN")
            yield db if self._table(db, create=False) else None

    def _peek(self, key: _RecordKey) -> ConversationState | None:
        with self._read_snapshot() as db:
            return None if db is None else self._read(db, key)

    def _count_records(self, state: str | None) -> int:
        with self._read_snapshot() as db:
            if db is None:
                return 0
            if state is None:
                row = db.execute(
                    "SELECT COUNT(*) FROM batoon_conversation_state_v1 WHERE project_key = ?",
                    (self._project_key,),
                ).fetchone()
            else:
                row = db.execute(
                    "SELECT COUNT(*) FROM batoon_conversation_state_v1 WHERE project_key = ? AND state = ? COLLATE BINARY",
                    (self._project_key, state),
                ).fetchone()
            value: object = None if row is None else row[0]
            if type(value) is not int or value < 0:
                raise ValueError("Invalid stored conversation state count.")
            return value

    def _get(self, key: _RecordKey) -> ConversationState | None:
        with self._connect() as db:
            return self._read(db, key)

    @staticmethod
    def _read(db: sqlite3.Connection, key: _RecordKey) -> ConversationState | None:
        row = db.execute("""
            SELECT state, data FROM batoon_conversation_state_v1
            WHERE project_key = ? AND chat_id = ? AND user_id = ?
        """, key).fetchone()
        if row is None:
            return None
        state, encoded = row
        try:
            if type(state) is not str or not state.strip() or type(encoded) is not str:
                raise ValueError
            data = json.loads(encoded, object_pairs_hook=_decode_object)
            if type(data) is not dict:
                raise ValueError
            _validate_json(data, set())
        except (TypeError, ValueError, RecursionError):
            pass
        else:
            return ConversationState(state, data)
        # JSONDecodeError.doc can retain the complete private state payload.
        raise ValueError("Stored conversation state is invalid.")

    def _set(self, key: _RecordKey, state: str, encoded: str) -> None:
        with self._connect(write=True) as db:
            self._write(db, key, state, encoded)

    @staticmethod
    def _write(db: sqlite3.Connection, key: _RecordKey, state: str, encoded: str) -> None:
        db.execute("""
            INSERT INTO batoon_conversation_state_v1 (project_key, chat_id, user_id, state, data)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT (project_key, chat_id, user_id)
            DO UPDATE SET state = excluded.state, data = excluded.data
        """, (*key, state, encoded))

    def _open_revisioned(
        self, key: _RecordKey, stage: str, revision_key: str, initial: _StateData,
    ) -> RevisionedDraft | None:
        # Resume is a read of one transactionally validated existing snapshot.
        # It does not need to reserve SQLite's single writer. _peek starts a
        # read transaction and validates the same schema and triggers before
        # reading. A missing record is NOT permission to create: the writer
        # path rechecks under BEGIN IMMEDIATE before drawing a revision.
        existing = self._peek(key)
        if existing is not None:
            return _resume_revisioned_draft(existing, stage, revision_key)
        with self._connect(write=True) as db:
            current = self._read(db, key)
            if current is not None:
                return _resume_revisioned_draft(current, stage, revision_key)
            encoded, receipt = _create_revisioned_draft(stage, revision_key, initial)
            self._write(db, key, stage, encoded)
            return receipt

    def _revise_draft(
        self, key: _RecordKey, stage: str, revision: int, revision_key: str, edit: _StateData,
    ) -> RevisionedDraft | None:
        with self._connect(write=True) as db:
            current = self._read(db, key)
            if current is None:
                return None
            revised = _edit_revisioned_draft(current, stage, revision, revision_key, edit)
            if revised is None:
                return None
            encoded, receipt = revised
            self._write(db, key, stage, encoded)
            return receipt

    def _transition(
        self, key: _RecordKey, expected: str | None, state: str, encoded: str, *, merge: bool = False,
    ) -> bool:
        with self._connect(write=True) as db:
            current = self._read(db, key)
            if (current.state if current is not None else None) != expected:
                return False
            if merge and current is not None:
                encoded = _merge_transition_data(current.data, encoded)
            self._write(db, key, state, encoded)
            return True

    def _transition_match(
        self, key: _RecordKey, expected: str, state: str, guard: _GuardData, encoded: str,
    ) -> ConversationState | None:
        # Keep the stage/data comparison and replacement under the existing
        # SQLite writer reservation. No schema migration or external side effect.
        with self._connect(write=True) as db:
            current = self._read(db, key)
            if (current is None or current.state != expected
                    or not _matches_expected_data(current.data, guard)):
                return None
            merged = _merge_transition_data(current.data, encoded)
            self._write(db, key, state, merged)
            return ConversationState(state, json.loads(merged))

    def _transition_prune(
        self, key: _RecordKey, expected: str, state: str, patch: _StateData, removal: frozenset[str],
    ) -> bool:
        # Existing SQLite writer reservation covers the read, compare, removal,
        # merge and one replacement write. Cancellation can still leave this
        # already-started worker to complete, as with other state mutations.
        with self._connect(write=True) as db:
            current = self._read(db, key)
            if current is None or current.state != expected:
                return False
            encoded = _prune_transition_record(current.data, patch, removal)
            self._write(db, key, state, encoded)
            return True

    def _transition_take(
        self, key: _RecordKey, expected: str, state: str, patch: _StateData, removal: frozenset[str],
    ) -> TakenStateData | None:
        # The receipt is returned only after the context manager commits.
        with self._connect(write=True) as db:
            current = self._read(db, key)
            if current is None or current.state != expected:
                return None
            encoded, taken = _take_transition_record(current.data, patch, removal)
            self._write(db, key, state, encoded)
            return taken

    def _update_data(
        self, key: _RecordKey, patch: _StateData, expected: str | None,
    ) -> ConversationState | None:
        with self._connect(write=True) as db:
            current = self._read(db, key)
            if current is None or (expected is not None and current.state != expected):
                return None
            merged = {**current.data, **patch}
            self._write(db, key, current.state, _encode_data(merged))
            return ConversationState(current.state, merged)

    def _update_match(
        self, key: _RecordKey, expected: str, guard: _GuardData, patch: _StateData,
    ) -> ConversationState | None:
        with self._connect(write=True) as db:
            current = self._read(db, key)
            if (current is None or current.state != expected
                    or not _matches_expected_data(current.data, guard)):
                return None
            merged = {**current.data, **patch}
            self._write(db, key, expected, _encode_data(merged))
            return ConversationState(expected, merged)

    def _remove_data(
        self, key: _RecordKey, removal: frozenset[str], expected: str | None,
    ) -> ConversationState | None:
        with self._connect(write=True) as db:
            current = self._read(db, key)
            if current is None or (expected is not None and current.state != expected):
                return None
            if _remove_keys(current.data, removal):
                db.execute("""
                    UPDATE batoon_conversation_state_v1 SET data = ?
                    WHERE project_key = ? AND chat_id = ? AND user_id = ?
                """, (_encode_data(current.data), *key))
            return current

    @staticmethod
    def _delete(db: sqlite3.Connection, key: _RecordKey) -> bool:
        cursor = db.execute("""
            DELETE FROM batoon_conversation_state_v1
            WHERE project_key = ? AND chat_id = ? AND user_id = ?
        """, key)
        return cursor.rowcount > 0

    def _clear(self, key: _RecordKey) -> bool:
        with self._connect(write=True) as db:
            return self._delete(db, key)

    def _clear_if(self, key: _RecordKey, expected: str) -> bool:
        with self._connect(write=True) as db:
            current = self._read(db, key)
            if current is None or current.state != expected:
                return False
            return self._delete(db, key)


    def _clear_match(self, key: _RecordKey, expected: str, guard: _GuardData) -> bool:
        with self._connect(write=True) as db:
            current = self._read(db, key)
            if (current is None or current.state != expected
                    or not _matches_expected_data(current.data, guard)):
                return False
            return self._delete(db, key)
