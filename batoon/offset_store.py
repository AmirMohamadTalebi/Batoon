import asyncio
import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from pathlib import Path


def _check_next_offset(value: object) -> int:
    """A stored next position is never a manual rewind or negative queue selection."""
    if type(value) is not int:
        raise TypeError("Stored polling offset must be an integer.")
    if value < 0:
        raise ValueError("Stored polling offset must be non-negative.")
    return value


class SQLiteOffsetStore:
    """Persist the next polling offset for one bot in a local SQLite file."""

    def __init__(self, path: str | Path) -> None:
        self._path = Path(path).absolute()

    async def load(self) -> int | None:
        return await asyncio.to_thread(self._load)

    async def save(self, offset: int) -> None:
        await asyncio.to_thread(self._save, _check_next_offset(offset))

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        with closing(sqlite3.connect(self._path)) as db, db:
            db.execute("""
                CREATE TABLE IF NOT EXISTS batoon_polling_offset (
                    slot INTEGER PRIMARY KEY CHECK (slot = 1),
                    next_offset INTEGER NOT NULL
                )
            """)
            yield db

    def _load(self) -> int | None:
        with self._connect() as db:
            row = db.execute(
                "SELECT next_offset FROM batoon_polling_offset WHERE slot = 1",
            ).fetchone()
        return _check_next_offset(row[0]) if row is not None else None

    def _save(self, offset: int) -> None:
        with self._connect() as db:
            db.execute("""
                INSERT INTO batoon_polling_offset (slot, next_offset)
                VALUES (1, ?)
                ON CONFLICT (slot) DO UPDATE SET next_offset = excluded.next_offset
            """, (offset,))
