"""Optional local webhook receipts; this module never routes an event or performs I/O to Bale."""
import asyncio
import re
import secrets
import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal, cast

from .offset_store import _sqlite_file_path


WebhookReceiptStatus = Literal["processing", "completed", "uncertain"]
WebhookDispatchOutcome = Literal["dispatched", "processing", "completed", "uncertain"]
_TABLE = "batoon_webhook_receipts_v1"
_SCHEMA = (
    "CREATE TABLE batoon_webhook_receipts_v1 ("
    "project_key TEXT NOT NULL, update_id BLOB NOT NULL, "
    "status TEXT NOT NULL CHECK(status IN ('processing','completed','uncertain')), "
    "owner BLOB NOT NULL CHECK(typeof(owner)='blob' AND length(owner)=16), "
    "PRIMARY KEY(project_key, update_id))"
)


def _id_bytes(value: int) -> bytes:
    if type(value) is not int:
        raise TypeError("update_id must be an integer.")
    if value < 0:
        raise ValueError("update_id must be non-negative.")
    return value.to_bytes(max(1, (value.bit_length() + 7) // 8), "big")


@dataclass(frozen=True, slots=True, repr=False, eq=False)
class WebhookReceiptHandle:
    """Opaque one-claim handle, usable only with the store object that issued it."""
    _scope: object
    _key: bytes
    _owner: bytes


@dataclass(frozen=True, slots=True)
class WebhookClaim:
    outcome: Literal["claimed", "processing", "completed", "uncertain"]
    handle: WebhookReceiptHandle | None = field(default=None, repr=False, compare=False)


@dataclass(frozen=True, slots=True)
class WebhookReceiptCounts:
    """The number of receipts in each state for one configured project."""

    processing: int = 0
    completed: int = 0
    uncertain: int = 0

    @property
    def total(self) -> int:
        return self.processing + self.completed + self.uncertain


class SQLiteWebhookReceiptStore:
    """A project-scoped receipt ledger; never automatically expires, retries or reclaims."""

    def __init__(self, path: str | Path, *, project_key: str):
        location = _sqlite_file_path(path)
        if type(project_key) is not str:
            raise TypeError("project_key must be a string.")
        if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}", project_key) is None:
            raise ValueError("Invalid webhook receipt project_key.")
        self._path = location
        self._project_key = project_key
        self._scope = object()

    async def claim(self, update_id: int) -> WebhookClaim:
        """Reserve an unseen exact ID. Only a 'claimed' result contains a handle."""
        return await asyncio.to_thread(self._claim, _id_bytes(update_id))

    async def status(self, update_id: int) -> WebhookReceiptStatus | None:
        """Read only; a missing database, receipt table or entry returns None."""
        return await asyncio.to_thread(self._status, _id_bytes(update_id))

    async def counts(self) -> WebhookReceiptCounts:
        """Read aggregate receipt counts for this project without changing their state."""
        return await asyncio.to_thread(self._counts)

    async def complete(self, handle: WebhookReceiptHandle) -> None:
        """Record local handler completion. This does not verify an external effect."""
        await self._finish(handle, "completed")

    async def mark_uncertain(self, handle: WebhookReceiptHandle) -> None:
        """Block automatic re-execution where the outcome is not known."""
        await self._finish(handle, "uncertain")

    def _validate_handle(self, h: object, *, update_id: int | None = None) -> WebhookReceiptHandle:
        """Check local claim scope, shape and optional ID without querying storage."""
        if type(h) is not WebhookReceiptHandle or h._scope is not self._scope:
            raise ValueError("Invalid receipt handle for this store.")
        if (type(h._key) is not bytes or not h._key or type(h._owner) is not bytes
                or len(h._owner) != 16):
            raise ValueError("Invalid receipt handle for this store.")
        if update_id is not None and h._key != _id_bytes(update_id):
            raise ValueError("Receipt handle does not match the claimed update.")
        return h

    async def _finish(self, h: WebhookReceiptHandle, target: WebhookReceiptStatus) -> None:
        validated = SQLiteWebhookReceiptStore._validate_handle(self, h)
        await asyncio.to_thread(self._transition, validated, target)

    @staticmethod
    def _table(db: sqlite3.Connection, *, create: bool) -> bool:
        if create:
            db.execute(_SCHEMA.replace("CREATE TABLE ", "CREATE TABLE IF NOT EXISTS ", 1))
        entry = db.execute(
            "SELECT type,sql FROM sqlite_master WHERE name=? COLLATE NOCASE", (_TABLE,),
        ).fetchone()
        if entry is None:
            return False
        triggers = db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='trigger' AND tbl_name=? COLLATE NOCASE LIMIT 1",
            (_TABLE,),
        ).fetchone()
        if entry != ("table", _SCHEMA) or triggers is not None:
            raise sqlite3.DatabaseError("Incompatible Batoon webhook receipt table.")
        return True

    @contextmanager
    def _write(self, *, create: bool) -> Iterator[sqlite3.Connection]:
        # A terminal transition must never recreate a deleted database or table.
        mode = "rwc" if create else "rw"
        try:
            connection = sqlite3.connect(self._path.as_uri() + "?mode=" + mode, uri=True)
        except sqlite3.OperationalError as error:
            if not create and getattr(error, "sqlite_errorcode", None) == sqlite3.SQLITE_CANTOPEN:
                try:
                    self._path.stat()
                except FileNotFoundError:
                    # Preserve the SQLite error type and code, but explain the
                    # missing receipt ledger without suggesting a fresh claim.
                    error.add_note("Webhook receipt database no longer exists; the handler outcome is not established by this error.")
                except OSError:
                    # Inaccessible paths do not establish that the ledger is gone.
                    pass
            raise
        with closing(connection) as db, db:
            db.execute("PRAGMA foreign_keys = OFF")
            db.execute("BEGIN IMMEDIATE")
            if not self._table(db, create=create):
                raise ValueError("Receipt no longer exists.")
            yield db

    def _read(self, db: sqlite3.Connection, key: bytes) -> tuple[WebhookReceiptStatus, bytes] | None:
        # Return only usable fields to Python. Invalid TEXT could otherwise trigger
        # a driver decoding error containing private contents before validation.
        row = db.execute("""
            SELECT CASE WHEN typeof(status) = 'text' AND status IN ('processing', 'completed', 'uncertain')
                        THEN status END,
                   CASE WHEN typeof(owner) = 'blob' AND length(owner) = 16 THEN owner END
            FROM batoon_webhook_receipts_v1 WHERE project_key = ? AND update_id = ?
        """, (self._project_key, key)).fetchone()
        if row is None:
            return None
        state, owner = row
        if state not in ("processing", "completed", "uncertain") or type(owner) is not bytes or len(owner) != 16:
            raise ValueError("Invalid stored webhook receipt.")
        return cast(WebhookReceiptStatus, state), owner

    def _claim(self, key: bytes) -> WebhookClaim:
        with self._write(create=True) as db:
            row = self._read(db, key)
            if row is not None:
                return WebhookClaim(row[0])
            owner = secrets.token_bytes(16)
            db.execute(
                "INSERT INTO batoon_webhook_receipts_v1(project_key,update_id,status,owner) VALUES(?,?,'processing',?)",
                (self._project_key, key, owner),
            )
            return WebhookClaim("claimed", WebhookReceiptHandle(self._scope, key, owner))

    def _open_existing_read_only(self) -> sqlite3.Connection | None:
        try:
            self._path.stat()
        except FileNotFoundError:
            return None
        try:
            return sqlite3.connect(self._path.as_uri() + "?mode=ro", uri=True)
        except sqlite3.OperationalError as error:
            # A deletion between stat and connect must not recreate the ledger.
            if getattr(error, "sqlite_errorcode", None) == sqlite3.SQLITE_CANTOPEN:
                try:
                    self._path.stat()
                except FileNotFoundError:
                    return None
                except OSError:
                    # If the diagnostic probe also fails, it must not replace
                    # the original SQLite error or establish an empty ledger.
                    pass
            raise

    @contextmanager
    def _read_snapshot(self) -> Iterator[sqlite3.Connection | None]:
        handle = self._open_existing_read_only()
        if handle is None:
            yield None
            return
        with closing(handle) as db:
            db.execute("BEGIN")
            yield db if self._table(db, create=False) else None

    def _status(self, key: bytes) -> WebhookReceiptStatus | None:
        with self._read_snapshot() as db:
            if db is None:
                return None
            row = self._read(db, key)
            return row[0] if row else None

    def _counts(self) -> WebhookReceiptCounts:
        with self._read_snapshot() as db:
            if db is None:
                return WebhookReceiptCounts()
            row = db.execute("""
                SELECT COUNT(*),
                       COUNT(CASE WHEN status = 'processing' THEN 1 END),
                       COUNT(CASE WHEN status = 'completed' THEN 1 END),
                       COUNT(CASE WHEN status = 'uncertain' THEN 1 END),
                       COUNT(CASE WHEN typeof(owner) = 'blob' AND length(owner) = 16
                                      AND typeof(update_id) = 'blob' AND length(update_id) > 0
                                      AND (length(update_id) = 1 OR substr(update_id, 1, 1) <> X'00')
                                  THEN 1 END)
                FROM batoon_webhook_receipts_v1 WHERE project_key = ?
            """, (self._project_key,)).fetchone()
            total, processing, completed, uncertain, valid = row
            counts = WebhookReceiptCounts(processing, completed, uncertain)
            if total != valid or total != counts.total:
                raise ValueError("Invalid stored webhook receipt.")
            return counts

    def _transition(self, h: WebhookReceiptHandle, target: WebhookReceiptStatus) -> None:
        with self._write(create=False) as db:
            row = self._read(db, h._key)
            if row is None or row[1] != h._owner:
                raise ValueError("Receipt does not belong to this claim.")
            if row[0] == target:
                return
            if row[0] != "processing":
                raise ValueError("A terminal webhook receipt cannot be changed.")
            changed = db.execute(
                "UPDATE batoon_webhook_receipts_v1 SET status=? WHERE project_key=? AND update_id=? "
                "AND owner=? AND status='processing'", (target, self._project_key, h._key, h._owner),
            )
            if changed.rowcount != 1:
                raise ValueError("Webhook receipt transition was not applied.")
