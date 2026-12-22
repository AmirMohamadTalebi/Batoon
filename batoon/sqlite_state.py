"""Local SQLite persistence for explicitly scoped conversation state."""
import asyncio
import json
import re
import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from pathlib import Path

from .state import (
    ConversationState, TransitionStateStore, _encode_state, _state_key, _StateData,
    _transition_data, _validate_json,
)


_TABLE_NAME = "batoon_conversation_state_v1"
_TABLE_SQL = (
    "CREATE TABLE batoon_conversation_state_v1 ("
    "project_key TEXT NOT NULL, chat_id TEXT NOT NULL, user_id TEXT NOT NULL, "
    "state TEXT NOT NULL, data TEXT NOT NULL, PRIMARY KEY (project_key, chat_id, user_id))"
)
_PROJECT_KEY = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")
_RecordKey = tuple[str, str, str]


def _decode_object(items: list[tuple[str, object]]) -> dict[str, object]:
    result = dict(items)
    if len(result) != len(items):
        raise ValueError("Duplicate state data keys.")
    return result


class SQLiteStateStore(TransitionStateStore):
    """Persist one project's conversation state in an explicit local SQLite file."""

    def __init__(self, path: str | Path, *, project_key: str) -> None:
        if not isinstance(path, (str, Path)):
            raise TypeError("path must be a local filesystem path.")
        if not str(path).strip() or str(path) == ":memory:":
            raise ValueError("path must identify a persistent SQLite file.")
        if type(project_key) is not str:
            raise TypeError("project_key must be a string.")
        if _PROJECT_KEY.fullmatch(project_key) is None:
            raise ValueError("project_key must be 1–64 ASCII letters, digits, periods, hyphens or underscores.")
        self._path = Path(path).absolute()
        self._project_key = project_key

    async def get(self, chat_id: int, user_id: int) -> ConversationState | None:
        return await asyncio.to_thread(self._get, self._key(chat_id, user_id))

    async def set(
        self, chat_id: int, user_id: int, state: str, *, data: _StateData | None = None,
    ) -> None:
        key = self._key(chat_id, user_id)
        state, encoded = _encode_state(state, data)
        await asyncio.to_thread(self._set, key, state, encoded)

    async def clear(self, chat_id: int, user_id: int) -> bool:
        return await asyncio.to_thread(self._clear, self._key(chat_id, user_id))

    async def transition(
        self, chat_id: int, user_id: int, expected: str | None, new_state: str, *,
        data: _StateData | None = None,
    ) -> bool:
        key = self._key(chat_id, user_id)
        name, encoded = _transition_data(expected, new_state, data)
        return await asyncio.to_thread(self._transition, key, expected, name, encoded)

    def _key(self, chat_id: int, user_id: int) -> _RecordKey:
        chat, user = _state_key(chat_id, user_id)
        return self._project_key, str(chat), str(user)

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        with closing(sqlite3.connect(self._path, timeout=5.0)) as db, db:
            db.execute("PRAGMA foreign_keys = OFF")  # Connection-local: no cascading changes.
            existing = db.execute(
                "SELECT type, sql FROM sqlite_master WHERE name = ? COLLATE NOCASE",
                (_TABLE_NAME,),
            ).fetchone()
            if existing is None:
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
            yield db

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
            raise ValueError("Stored conversation state is invalid.") from None
        return ConversationState(state, data)

    def _set(self, key: _RecordKey, state: str, encoded: str) -> None:
        with self._connect() as db:
            self._write(db, key, state, encoded)

    @staticmethod
    def _write(db: sqlite3.Connection, key: _RecordKey, state: str, encoded: str) -> None:
        db.execute("""
            INSERT INTO batoon_conversation_state_v1 (project_key, chat_id, user_id, state, data)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT (project_key, chat_id, user_id)
            DO UPDATE SET state = excluded.state, data = excluded.data
        """, (*key, state, encoded))

    def _transition(self, key: _RecordKey, expected: str | None, state: str, encoded: str) -> bool:
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            current = self._read(db, key)
            if (current.state if current is not None else None) != expected:
                return False
            self._write(db, key, state, encoded)
            return True

    def _clear(self, key: _RecordKey) -> bool:
        with self._connect() as db:
            cursor = db.execute("""
                DELETE FROM batoon_conversation_state_v1
                WHERE project_key = ? AND chat_id = ? AND user_id = ?
            """, key)
            return cursor.rowcount > 0
