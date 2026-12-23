"""Explicit local persistence stores for a single bot project."""
from dataclasses import dataclass, field
from pathlib import Path
from typing import Self

from .offset_store import SQLiteOffsetStore, _sqlite_file_path
from .sqlite_state import SQLiteStateStore
from .webhook_receipts import SQLiteWebhookReceiptStore


@dataclass(frozen=True, slots=True)
class ProjectStores:
    """The independently usable stores configured for one project."""

    state: SQLiteStateStore = field(repr=False)
    offsets: SQLiteOffsetStore = field(repr=False)
    receipts: SQLiteWebhookReceiptStore = field(repr=False)

    @classmethod
    def sqlite(cls, path: str | Path, *, project_key: str) -> Self:
        """Configure local SQLite stores without opening or creating a database."""
        location = _sqlite_file_path(path)
        # The state store requires and validates project_key even though the
        # direct offset store constructor also supports its older no-key mode.
        return cls(
            state=SQLiteStateStore(location, project_key=project_key),
            offsets=SQLiteOffsetStore(location, project_key=project_key),
            receipts=SQLiteWebhookReceiptStore(location, project_key=project_key),
        )
