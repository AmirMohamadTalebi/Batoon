"""Local receipt diagnostics: aggregate by one project without any ledger edits."""

from contextlib import closing
from dataclasses import FrozenInstanceError
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

import batoon as bt
from batoon.webhook_receipts import WebhookReceiptCounts


class WebhookReceiptCountsTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.path = root / "receipts #1 %20.sqlite3"

    def store(self, key="support"):
        return bt.SQLiteWebhookReceiptStore(self.path, project_key=key)

    async def test_uncreated_path_and_unrelated_db_remain_untouched(self):
        store = self.store()
        with patch.object(sqlite3, "connect", side_effect=AssertionError("Cannot open an absent database")):
            self.assertEqual(await store.counts(), WebhookReceiptCounts())
            self.assertIsNone(await store.status(10))
        self.assertFalse(self.path.exists())
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("CREATE TABLE unrelated (marker TEXT)")
            db.execute("INSERT INTO unrelated VALUES('retained')")
        snapshot = self.path.read_bytes()
        self.assertEqual(await store.counts(), WebhookReceiptCounts())
        self.assertIsNone(await store.status(10))
        self.assertEqual(self.path.read_bytes(), snapshot)
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall(), [("unrelated",)])

    async def test_counts_only_the_selected_project_and_does_not_change_receipt_status(self):
        store, different_case = self.store(), self.store("Support")
        await store.claim(0)
        await store.complete((await store.claim(2**81 + 11)).handle)
        await store.mark_uncertain((await store.claim(14)).handle)
        await different_case.complete((await different_case.claim(14)).handle)
        before = self.path.read_bytes()
        result = await self.store().counts()
        self.assertEqual(result, WebhookReceiptCounts(processing=1, completed=1, uncertain=1))
        self.assertEqual(result.total, 3)
        self.assertEqual(await different_case.counts(), WebhookReceiptCounts(completed=1))
        self.assertEqual(await self.store("missing").counts(), WebhookReceiptCounts())
        self.assertEqual(await store.status(0), "processing")
        self.assertEqual(await store.status(2**81 + 11), "completed")
        self.assertEqual(await store.status(14), "uncertain")
        self.assertEqual(self.path.read_bytes(), before)
        with self.assertRaises(FrozenInstanceError):
            result.completed = 0

    async def test_invalid_key_encoding_only_fails_diagnostic_of_affected_project(self):
        await self.store().claim(1)
        await self.store("Support").claim(1)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("UPDATE batoon_webhook_receipts_v1 SET update_id = X'0001' WHERE project_key = 'support'")
        before = self.path.read_bytes()
        with self.assertRaisesRegex(ValueError, "Invalid stored webhook receipt"):
            await self.store().counts()
        self.assertEqual(await self.store("Support").counts(), WebhookReceiptCounts(processing=1))
        self.assertEqual(self.path.read_bytes(), before)

    async def test_wrong_schema_is_not_treated_as_an_empty_or_completed_ledger(self):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("CREATE TABLE batoon_webhook_receipts_v1 (receipt TEXT)")
            db.execute("INSERT INTO batoon_webhook_receipts_v1 VALUES('private-marker')")
        before = self.path.read_bytes()
        for action in (self.store().counts, lambda: self.store().status(1)):
            with self.assertRaisesRegex(sqlite3.DatabaseError, "Incompatible") as caught:
                await action()
            self.assertNotIn("private-marker", str(caught.exception))
        self.assertEqual(self.path.read_bytes(), before)

    def test_direct_constructor_rejects_invalid_filenames_before_io(self):
        with patch.object(sqlite3, "connect", side_effect=AssertionError("No construction side effects")):
            for path in ("", " ", ".", "..", ":memory:", "bad\0path"):
                with self.subTest(path=path), self.assertRaisesRegex(ValueError, "persistent SQLite"):
                    bt.SQLiteWebhookReceiptStore(path, project_key="support")
        self.assertEqual(list(self.path.parent.iterdir()), [])
