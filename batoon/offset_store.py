from abc import ABC, abstractmethod
import asyncio
import re
import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from pathlib import Path


# Distinct from the historical, single-slot table. Never copy its cursor implicitly.
_KEYED_TABLE = "batoon_polling_offsets_v1"
_KEYED_SCHEMA = f"""CREATE TABLE {_KEYED_TABLE} (
    project_key TEXT PRIMARY KEY NOT NULL COLLATE BINARY,
    next_offset INTEGER NOT NULL CHECK (typeof(next_offset) = 'integer' AND next_offset >= 0)
)"""
_PROJECT_KEY = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")


def _check_next_offset(value: object) -> int:
    """A stored next position is never a manual rewind or negative queue selection."""
    if type(value) is not int:
        raise TypeError("Stored polling offset must be an integer.")
    if value < 0:
        raise ValueError("Stored polling offset must be non-negative.")
    return value


class AdvancingOffsetStore(ABC):
    """Opt in to atomic, nondecreasing polling progress in addition to load/save."""

    @abstractmethod
    async def advance(self, next_offset: int) -> None:
        """Durably keep the greater of the current and supplied next positions."""


class SQLiteOffsetStore(AdvancingOffsetStore):
    """Persist the next polling offset for one bot in a local SQLite file."""

    def __init__(self, path: str | Path, *, project_key: str | None = None) -> None:
        if project_key is not None:
            if type(project_key) is not str:
                raise TypeError("project_key must be a string.")
            if _PROJECT_KEY.fullmatch(project_key) is None:
                raise ValueError("Invalid polling project_key; use 1–64 ASCII letters, digits, dots, hyphens or underscores, starting with a letter or digit.")
        # Resolving SQLite's in-memory sentinel would turn it into a real filename.
        if str(path) == ":memory:":
            raise ValueError("A persistent SQLite file is required; :memory: is not supported.")
        self._project_key = project_key
        self._path = Path(path).absolute()

    async def load(self) -> int | None:
        return await asyncio.to_thread(self._load)

    async def save(self, offset: int) -> None:
        await asyncio.to_thread(self._save, _check_next_offset(offset))

    async def advance(self, next_offset: int) -> None:
        await asyncio.to_thread(self._advance, _check_next_offset(next_offset))

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        with closing(sqlite3.connect(self._path)) as db, db:
            if self._project_key is not None:
                db.execute(_KEYED_SCHEMA.replace("CREATE TABLE", "CREATE TABLE IF NOT EXISTS", 1))
                stored = db.execute(
                    "SELECT type, sql FROM sqlite_master WHERE name = ? COLLATE NOCASE", (_KEYED_TABLE,),
                ).fetchone()
                triggers = db.execute(
                    "SELECT 1 FROM sqlite_master WHERE type='trigger' AND tbl_name=? COLLATE NOCASE LIMIT 1",
                    (_KEYED_TABLE,),
                ).fetchone()
                # Refuse to use an unknown schema, e.g. a case-insensitive primary key.
                if stored != ("table", _KEYED_SCHEMA) or triggers is not None:
                    raise sqlite3.DatabaseError("Incompatible Batoon project offset table.")
                yield db
                return
            db.execute("""
                CREATE TABLE IF NOT EXISTS batoon_polling_offset (
                    slot INTEGER PRIMARY KEY CHECK (slot = 1),
                    next_offset INTEGER NOT NULL
                )
            """)
            yield db

    def _read(self, db: sqlite3.Connection) -> int | None:
        if self._project_key is None:
            row = db.execute("SELECT next_offset FROM batoon_polling_offset WHERE slot = 1").fetchone()
        else:
            row = db.execute(
                "SELECT next_offset FROM batoon_polling_offsets_v1 WHERE project_key = ?", (self._project_key,),
            ).fetchone()
        return _check_next_offset(row[0]) if row is not None else None

    def _write(self, db: sqlite3.Connection, offset: int) -> None:
        if self._project_key is not None:
            db.execute("""
                INSERT INTO batoon_polling_offsets_v1 (project_key, next_offset) VALUES (?, ?)
                ON CONFLICT (project_key) DO UPDATE SET next_offset = excluded.next_offset
            """, (self._project_key, offset))
            return
        db.execute("""
            INSERT INTO batoon_polling_offset (slot, next_offset)
            VALUES (1, ?)
            ON CONFLICT (slot) DO UPDATE SET next_offset = excluded.next_offset
        """, (offset,))

    def _load(self) -> int | None:
        with self._connect() as db:
            return self._read(db)

    def _save(self, offset: int) -> None:
        with self._connect() as db:
            self._write(db, offset)

    def _advance(self, offset: int) -> None:
        with self._connect() as db:
            # Reserve the writer before reading. Never coerce or overwrite a corrupt cursor.
            db.execute("BEGIN IMMEDIATE")
            current = self._read(db)
            if current is None or offset > current:
                self._write(db, offset)
