"""Synthetic SQLite corruption must not leak row data or masquerade as absence."""

from contextlib import closing
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import Mock, patch

import batoon as bt


class SQLiteReceiptOffsetCorruptionPrivacyTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))

    async def test_invalid_utf8_offset_keeps_type_error_and_stops_advance(self):
        path = self.root / "poll-offset.db"
        store = bt.SQLiteOffsetStore(path)
        await store.save(42)
        corrupt = b"private-offset-marker\xff"
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("UPDATE batoon_polling_offset SET next_offset = CAST(? AS TEXT)", (corrupt,))
        for operation in (store.load, store.inspect_checkpoint, lambda: store.advance(100)):
            with self.assertRaisesRegex(TypeError, r"^Stored polling offset must be an integer\.$") as error:
                await operation()
            self.assertIsNone(error.exception.__context__)
            self.assertNotIn("private-offset-marker", str(error.exception))
        with closing(sqlite3.connect(path)) as db:
            self.assertEqual(db.execute("SELECT CAST(next_offset AS BLOB), typeof(next_offset) "
                                        "FROM batoon_polling_offset").fetchall(), [(corrupt, "text")])

    async def test_malformed_receipt_text_fails_closed_in_reads_counts_and_transitions(self):
        statements = {
            "status": "UPDATE batoon_webhook_receipts_v1 SET status = CAST(? AS TEXT)",
            "owner": "UPDATE batoon_webhook_receipts_v1 SET owner = CAST(? AS TEXT)",
        }
        for field, corrupt in (("status", b"private-status-marker\xff"), ("owner", b"private-owner-marker\xff")):
            with self.subTest(field=field):
                path = self.root / f"receipts-{field}.db"
                store = bt.SQLiteWebhookReceiptStore(path, project_key="sample")
                claim = await store.claim(7)
                self.assertIsNotNone(claim.handle)
                with closing(sqlite3.connect(path)) as db, db:
                    # Simulate damaged or externally modified storage without changing the table schema.
                    db.execute("PRAGMA ignore_check_constraints = ON")
                    db.execute(statements[field], (corrupt,))
                    before = db.execute("SELECT CAST(status AS BLOB), CAST(owner AS BLOB) "
                                        "FROM batoon_webhook_receipts_v1").fetchall()
                for operation in (lambda: store.status(7), store.counts, lambda: store.claim(7),
                                  lambda: store.complete(claim.handle)):
                    with self.assertRaisesRegex(ValueError, r"^Invalid stored webhook receipt\.$") as error:
                        await operation()
                    self.assertIsNone(error.exception.__context__)
                    self.assertNotIn("private-", str(error.exception))
                with closing(sqlite3.connect(path)) as db:
                    self.assertEqual(db.execute("SELECT CAST(status AS BLOB), CAST(owner AS BLOB) "
                                                "FROM batoon_webhook_receipts_v1").fetchall(), before)

    async def test_sqlite_database_failure_is_not_reported_as_empty_or_unset(self):
        path = self.root / "malformed-db.sqlite3"
        content = b"synthetic file that is not a SQLite database"
        path.write_bytes(content)
        offsets = bt.SQLiteOffsetStore(path, project_key="sample")
        receipts = bt.SQLiteWebhookReceiptStore(path, project_key="sample")
        for operation in (offsets.inspect_checkpoint, receipts.counts, lambda: receipts.status(7)):
            with self.assertRaises(sqlite3.DatabaseError):
                await operation()
        self.assertEqual(path.read_bytes(), content)

    async def test_read_only_probe_failure_preserves_original_sqlite_error(self):
        path = self.root / "temporarily-inaccessible.db"
        offsets = bt.SQLiteOffsetStore(path, project_key="sample")
        receipts = bt.SQLiteWebhookReceiptStore(path, project_key="sample")
        for store, operation in ((offsets, offsets.inspect_checkpoint),
                                 (receipts, receipts.counts),
                                 (receipts, lambda: receipts.status(7))):
            inaccessible = Mock(spec=Path)
            inaccessible.as_uri.return_value = path.as_uri()
            # The first metadata lookup succeeds, but permissions change before
            # the follow-up existence check following a failed SQLite open.
            inaccessible.stat.side_effect = [object(), PermissionError("metadata unavailable")]
            failure = sqlite3.OperationalError("synthetic database open failure")
            failure.sqlite_errorcode = sqlite3.SQLITE_CANTOPEN
            with patch.object(store, "_path", inaccessible), patch.object(sqlite3, "connect", side_effect=failure):
                with self.assertRaises(sqlite3.OperationalError) as caught:
                    await operation()
                self.assertIs(caught.exception, failure)
                self.assertEqual(caught.exception.sqlite_errorcode, sqlite3.SQLITE_CANTOPEN)
                self.assertEqual(inaccessible.stat.call_count, 2)
        self.assertFalse(path.exists())
