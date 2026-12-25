from abc import ABC, abstractmethod
import asyncio
import os
import re
import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal


# Distinct from the historical, single-slot table. Never copy its cursor implicitly.
_KEYED_TABLE = "batoon_polling_offsets_v1"
_KEYED_SCHEMA = f"""CREATE TABLE {_KEYED_TABLE} (
    project_key TEXT PRIMARY KEY NOT NULL COLLATE BINARY,
    next_offset INTEGER NOT NULL CHECK (typeof(next_offset) = 'integer' AND next_offset >= 0)
)"""
_LEGACY_TABLE = "batoon_polling_offset"
_LEGACY_UPSERT = """
    INSERT INTO batoon_polling_offset (slot, next_offset)
    VALUES (1, ?)
    ON CONFLICT (slot) DO UPDATE SET next_offset = excluded.next_offset
"""
_PROJECT_KEY = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")


def _sqlite_file_path(path: str | Path) -> Path:
    if not isinstance(path, (str, Path)):
        raise TypeError("path must be a local filesystem path.")
    raw = str(path)
    if not raw.strip() or raw == ":memory:" or "\0" in raw:
        raise ValueError("A persistent SQLite file is required.")
    location = Path(path)
    if location.name in ("", ".."):
        raise ValueError("A persistent SQLite file is required.")
    location = location.absolute()
    try:
        os.fsencode(location)
    except UnicodeError:
        pass
    else:
        return location
    # Native filename encoding errors can contain the complete private path.
    raise ValueError("A persistent SQLite file path must be representable in the local filesystem encoding.")


@dataclass(frozen=True, slots=True)
class OffsetCheckpoint:
    """One read-only offset snapshot for the selected SQLite project or legacy slot."""

    status: Literal["missing_database", "missing_table", "unset", "stored"]
    project_key: str | None = field(repr=False)
    next_offset: int | None = None

    @property
    def scope(self) -> Literal["legacy", "project"]:
        return "legacy" if self.project_key is None else "project"


def _check_next_offset(value: object) -> int:
    """A stored next position is never a manual rewind or negative queue selection."""
    if type(value) is not int:
        raise TypeError("Stored polling offset must be an integer.")
    if value < 0:
        raise ValueError("Stored polling offset must be non-negative.")
    return value


def _check_sqlite_offset(value: object) -> int:
    offset = _check_next_offset(value)
    if offset > (1 << 63) - 1:
        raise ValueError("Stored polling offset exceeds SQLite integer range.")
    return offset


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
        self._project_key = project_key
        self._path = _sqlite_file_path(path)

    async def load(self) -> int | None:
        return await asyncio.to_thread(self._load)

    async def inspect_checkpoint(self) -> OffsetCheckpoint:
        """Inspect the configured offset without creating the database or any table."""
        return await asyncio.to_thread(self._inspect_checkpoint)

    async def clear_checkpoint(self, expected_next_offset: int) -> bool:
        """Delete this local cursor only if its current stored value matches.

        Stop every poller for this scope first, inspect_checkpoint, and retain
        the old position separately if needed. Missing or changed positions
        return False; corrupt storage raises rather than being repaired.
        This does not acknowledge, delete, or inspect a remote update queue.
        A canceled await may leave a committed local change.
        """
        return await asyncio.to_thread(self._clear_checkpoint, _check_sqlite_offset(expected_next_offset))

    async def save(self, offset: int) -> None:
        await asyncio.to_thread(self._save, _check_sqlite_offset(offset))

    async def advance(self, next_offset: int) -> None:
        await asyncio.to_thread(self._advance, _check_sqlite_offset(next_offset))

    @contextmanager
    def _connect(self, *, write: bool = False) -> Iterator[sqlite3.Connection]:
        with closing(sqlite3.connect(self._path)) as db, db:
            # Keep schema/trigger validation and the mutation under the same
            # writer reservation so another connection cannot alter the schema
            # after it was checked.
            if write:
                db.execute("BEGIN IMMEDIATE")
            if self._project_key is not None:
                db.execute(_KEYED_SCHEMA.replace("CREATE TABLE", "CREATE TABLE IF NOT EXISTS", 1))
                self._validate_keyed_schema(db, self._schema_entry(db, _KEYED_TABLE))
                yield db
                return
            db.execute("""
                CREATE TABLE IF NOT EXISTS batoon_polling_offset (
                    slot INTEGER PRIMARY KEY CHECK (slot = 1),
                    next_offset INTEGER NOT NULL
                )
            """)
            self._validate_legacy_schema(db, self._schema_entry(db, _LEGACY_TABLE))
            yield db

    @staticmethod
    def _schema_entry(db: sqlite3.Connection, table: str) -> tuple[str, str | None] | None:
        row = db.execute(
            "SELECT type, sql FROM sqlite_master WHERE name = ? COLLATE NOCASE", (table,),
        ).fetchone()
        return (row[0], row[1]) if row is not None else None

    @staticmethod
    def _validate_legacy_schema(db: sqlite3.Connection, stored: tuple[str, str | None] | None) -> None:
        trigger = db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='trigger' AND tbl_name=? COLLATE NOCASE LIMIT 1",
            (_LEGACY_TABLE,),
        ).fetchone()
        # Older tables need not use the exact current SQL, but must be ordinary
        # tables with no persistent trigger that can silently rewrite a cursor.
        if (stored is None or stored[0] != "table" or stored[1] is None
                or not stored[1].upper().startswith("CREATE TABLE") or trigger is not None):
            raise sqlite3.DatabaseError("Incompatible Batoon legacy offset table.")
        # Verify the exact writer can be compiled with the existing schema,
        # without attempting any write. Otherwise a readable table lacking a
        # UNIQUE slot could fail only after an update handler has run.
        try:
            db.execute("EXPLAIN " + _LEGACY_UPSERT, (0,)).close()
        except sqlite3.OperationalError as error:
            if getattr(error, "sqlite_errorcode", None) != sqlite3.SQLITE_ERROR:
                raise
        else:
            return
        raise sqlite3.DatabaseError("Incompatible Batoon legacy offset table.")

    @staticmethod
    def _validate_keyed_schema(db: sqlite3.Connection, stored: tuple[str, str | None] | None) -> None:
        trigger = db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='trigger' AND tbl_name=? COLLATE NOCASE LIMIT 1",
            (_KEYED_TABLE,),
        ).fetchone()
        # Refuse unknown schemas, e.g. a case-insensitive project primary key.
        if stored != ("table", _KEYED_SCHEMA) or trigger is not None:
            raise sqlite3.DatabaseError("Incompatible Batoon project offset table.")

    def _inspect_checkpoint(self) -> OffsetCheckpoint:
        try:
            self._path.stat()
        except FileNotFoundError:
            return OffsetCheckpoint("missing_database", self._project_key)
        # Use the URI from the anchored path so literal '?', '#' and '%' in paths
        # cannot change connection options. Opening in mode=ro never creates a DB.
        try:
            handle = sqlite3.connect(f"{self._path.as_uri()}?mode=ro", uri=True)
        except sqlite3.OperationalError as error:
            if getattr(error, "sqlite_errorcode", None) == sqlite3.SQLITE_CANTOPEN:
                try:
                    self._path.stat()
                except FileNotFoundError:
                    return OffsetCheckpoint("missing_database", self._project_key)
                except OSError:
                    # The follow-up probe could not confirm absence. Preserve
                    # the original SQLite error and its diagnostic code.
                    pass
            raise
        with closing(handle) as db:
            db.execute("BEGIN")  # Keep the schema check and cursor read in one snapshot.
            table = _LEGACY_TABLE if self._project_key is None else _KEYED_TABLE
            stored = self._schema_entry(db, table)
            if stored is None:
                return OffsetCheckpoint("missing_table", self._project_key)
            if self._project_key is not None:
                self._validate_keyed_schema(db, stored)
            else:
                self._validate_legacy_schema(db, stored)
            offset = self._read(db)
            return OffsetCheckpoint("unset" if offset is None else "stored", self._project_key, offset)

    def _clear_checkpoint(self, expected: int) -> bool:
        try:
            original = self._path.stat()
        except FileNotFoundError:
            return False

        def same_path() -> bool:
            # Detect ordinary path replacement/disappearance conservatively.
            # Do not concurrently rename or replace a live SQLite database.
            try:
                return os.path.samestat(original, self._path.stat())
            except FileNotFoundError:
                return False

        try:
            # mode=rw is mandatory: never recreate an absent DB in a clear.
            handle = sqlite3.connect(f"{self._path.as_uri()}?mode=rw", uri=True)
        except sqlite3.OperationalError as error:
            if getattr(error, "sqlite_errorcode", None) == sqlite3.SQLITE_CANTOPEN:
                try:
                    if not same_path():
                        return False
                except OSError:
                    pass  # Preserve the original failure if absence is unconfirmed.
            raise
        with closing(handle) as db, db:
            if not same_path():
                return False
            db.execute("BEGIN IMMEDIATE")
            if not same_path():
                return False
            table = _LEGACY_TABLE if self._project_key is None else _KEYED_TABLE
            stored = self._schema_entry(db, table)
            if stored is None:
                return False
            if self._project_key is None:
                self._validate_legacy_schema(db, stored)
            else:
                self._validate_keyed_schema(db, stored)
            current = self._read(db)
            if current is None or current != expected or not same_path():
                return False
            before_changes = db.total_changes
            if self._project_key is None:
                result = db.execute(
                    "DELETE FROM batoon_polling_offset WHERE slot = 1 "
                    "AND typeof(next_offset) = 'integer' AND next_offset = ?", (expected,),
                )
            else:
                result = db.execute(
                    "DELETE FROM batoon_polling_offsets_v1 WHERE project_key = ? "
                    "AND typeof(next_offset) = 'integer' AND next_offset = ?",
                    (self._project_key, expected),
                )
            # Roll back any unexpected multi-row/cascade effect rather than
            # approving a broader deletion than the selected cursor.
            if result.rowcount != 1 or db.total_changes - before_changes != 1:
                raise sqlite3.DatabaseError("Unexpected polling checkpoint deletion result.")
            if not same_path():
                db.rollback()
                return False
            return True

    def _read(self, db: sqlite3.Connection) -> int | None:
        # Never pass an invalid TEXT cursor through the driver's UTF-8 decoder.
        # An existing noninteger row maps to None *inside the row*, not no row.
        integer_value = "CASE WHEN typeof(next_offset) = 'integer' THEN next_offset END"
        if self._project_key is None:
            rows = db.execute(
                f"SELECT {integer_value} FROM batoon_polling_offset WHERE slot = 1 LIMIT 2"
            ).fetchall()
            if len(rows) > 1:
                raise sqlite3.DatabaseError("Incompatible Batoon legacy offset table.")
            row = rows[0] if rows else None
        else:
            row = db.execute(
                f"SELECT {integer_value} FROM batoon_polling_offsets_v1 WHERE project_key = ?",
                (self._project_key,),
            ).fetchone()
        return _check_next_offset(row[0]) if row is not None else None

    def _write(self, db: sqlite3.Connection, offset: int) -> None:
        if self._project_key is not None:
            db.execute("""
                INSERT INTO batoon_polling_offsets_v1 (project_key, next_offset) VALUES (?, ?)
                ON CONFLICT (project_key) DO UPDATE SET next_offset = excluded.next_offset
            """, (self._project_key, offset))
            return
        db.execute(_LEGACY_UPSERT, (offset,))

    def _load(self) -> int | None:
        with self._connect() as db:
            return self._read(db)

    def _save(self, offset: int) -> None:
        with self._connect(write=True) as db:
            self._write(db, offset)

    def _advance(self, offset: int) -> None:
        with self._connect(write=True) as db:
            # Never coerce or overwrite a corrupt cursor.
            current = self._read(db)
            if current is None or offset > current:
                self._write(db, offset)
