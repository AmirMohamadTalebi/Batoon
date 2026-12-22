import asyncio
import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from pathlib import Path


class SQLiteOffsetStore:
    """Persist the next polling offset for one bot in a local SQLite file."""

    def __init__(self, path: str | Path) -> None:
        self._path = Path(path).absolute()

    async def load(self) -> int | None:
        return await asyncio.to_thread(self._load)

    async def save(self, offset: int) -> None:
        await asyncio.to_thread(self._save, offset)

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
        return row[0] if row is not None else None

    def _save(self, offset: int) -> None:
        with self._connect() as db:
            db.execute("""
                INSERT INTO batoon_polling_offset (slot, next_offset)
                VALUES (1, ?)
                ON CONFLICT (slot) DO UPDATE SET next_offset = excluded.next_offset
            """, (offset,))
