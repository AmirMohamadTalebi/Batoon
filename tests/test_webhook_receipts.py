"""Receipt lifecycle only: local temporary SQLite, no external APIs."""
from guide_fixture import read_guide

import asyncio
import os
import re
import sqlite3
import tempfile
import threading
import unittest
from contextlib import closing
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import batoon as bt


class ReceiptTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        filename = "receipt % #.db" if os.name == "nt" else "receipt ? #.db"
        self.path = Path(temp.name) / filename

    def store(self, name="project-A"):
        return bt.SQLiteWebhookReceiptStore(self.path, project_key=name)

    async def test_documented_webhook_example_rejects_missing_handle_even_optimized(self):
        path = Path(__file__).resolve().parents[1] / "docs" / "webhook-receipts.md"
        source, = [block for block in re.findall(r"^```python\n(.*?)^```$", read_guide(path), re.M | re.S)
                   if "async def process_verified_update(" in block]
        scope = {"__name__": "webhook_receipt_docs"}
        exec(compile(source, str(path), "exec", optimize=1), scope)
        payload = {"update_id": 42}
        app = SimpleNamespace(parse_update=Mock(return_value=SimpleNamespace(kind="message", update_id=42)),
                              dispatch=AsyncMock())
        ledger = SimpleNamespace(claim=AsyncMock(return_value=bt.WebhookClaim("claimed")),
                                 complete=AsyncMock(), mark_uncertain=AsyncMock())
        with self.assertRaisesRegex(RuntimeError, "did not include a handle"):
            await scope["process_verified_update"](app, ledger, payload)
        app.parse_update.assert_called_once_with(payload)
        ledger.claim.assert_awaited_once_with(42)
        app.dispatch.assert_not_awaited()
        ledger.complete.assert_not_awaited()
        ledger.mark_uncertain.assert_not_awaited()

    async def test_only_one_winner_among_independent_connections_and_out_of_order_ids(self):
        stores = [self.store() for _ in range(12)]
        results = await asyncio.gather(*(s.claim(42) for s in stores))
        winners = [(s, r.handle) for s, r in zip(stores, results) if r.outcome == "claimed"]
        self.assertEqual(len(winners), 1)
        self.assertEqual(sum(r.outcome == "processing" and r.handle is None for r in results), 11)
        store, handle = winners[0]
        earlier = await store.claim(40)
        self.assertEqual(earlier.outcome, "claimed")
        await store.complete(handle)
        await store.mark_uncertain(earlier.handle)
        self.assertEqual((await store.claim(42)).outcome, "completed")
        self.assertEqual((await store.claim(40)).outcome, "uncertain")
        for update_id in (0, 2**80):
            self.assertEqual((await store.claim(update_id)).outcome, "claimed")

    async def test_projects_and_restart_isolate_reads_and_claim_handles(self):
        a, b = self.store("bot"), self.store("Bot")
        h = (await a.claim(5)).handle
        self.assertIsNone(await b.status(5))
        other_h = (await b.claim(5)).handle
        for not_owner in (b, self.store("bot")):
            with self.assertRaises(ValueError):
                await not_owner.complete(h)
            self.assertEqual(await not_owner.status(5), "processing")
        await b.mark_uncertain(other_h)
        self.assertEqual(await self.store("bot").status(5), "processing")
        await a.complete(h)
        self.assertEqual(await self.store("bot").status(5), "completed")
        self.assertEqual(await self.store("Bot").status(5), "uncertain")
        self.assertIsNone((await self.store("Bot").claim(5)).handle)

    async def test_terminal_transitions_idempotent_only_in_same_direction_with_real_handle(self):
        s = self.store()
        for update_id, first, opposite in ((1, s.complete, s.mark_uncertain),
                                           (2, s.mark_uncertain, s.complete)):
            claim = await s.claim(update_id)
            h = claim.handle
            for wrong in (None, 1, claim, object(), replace(h, _owner=b""), replace(h, _key=b""),
                          replace(h, _owner=b"X"*16), replace(h, _key=b"nonexistent")):
                with self.assertRaises(ValueError):
                    await first(wrong)
            self.assertEqual(await s.status(update_id), "processing")
            await first(h)
            await first(h)
            with self.assertRaises(ValueError):
                await opposite(h)
            self.assertNotIn(h._owner.hex(), repr(h))
            self.assertNotIn(str(h._owner), repr(h))
            self.assertNotIn("project-A", repr(h))
            self.assertNotIn("handle", repr(claim))

    async def test_racing_terminal_writes_have_no_last_writer_wins_behavior(self):
        s = self.store()
        h = (await s.claim(7)).handle
        result = await asyncio.gather(s.complete(h), s.mark_uncertain(h), return_exceptions=True)
        self.assertEqual(sum(isinstance(r, ValueError) for r in result), 1)
        expected = "completed" if result[0] is None else "uncertain"
        self.assertEqual(await s.status(7), expected)

    async def test_missing_ledger_diagnostic_preserves_sqlite_error_without_recreating_database(self):
        s = self.store()
        h = (await s.claim(7)).handle
        self.path.unlink()
        for finish in (s.complete, s.mark_uncertain):
            with self.assertRaises(sqlite3.OperationalError) as caught:
                await finish(h)
            self.assertEqual(caught.exception.sqlite_errorcode, sqlite3.SQLITE_CANTOPEN)
            self.assertIn("Webhook receipt database no longer exists", " ".join(caught.exception.__notes__))
            self.assertIn("outcome is not established", " ".join(caught.exception.__notes__))
            self.assertFalse(self.path.exists())
            self.assertIsNone(await s.status(7))

    async def test_read_only_inspection_never_creates_schema_and_input_rejected_before_io(self):
        s = self.store()
        for key, error in ((False, TypeError), ("bad key", ValueError), ("", ValueError), ("a"*65, ValueError)):
            with self.assertRaises(error):
                self.store(key)
        for v, err in ((True, TypeError), (-1, ValueError), ("4", TypeError), (3.5, TypeError)):
            for op in (s.claim, s.status):
                with self.assertRaises(err):
                    await op(v)
        self.assertIsNone(await s.status(7))
        self.assertFalse(self.path.exists())
        with closing(sqlite3.connect(self.path)) as db:
            db.execute("CREATE TABLE unrelated (x)")
        before = self.path.read_bytes()
        self.assertIsNone(await s.status(7))
        self.assertEqual(self.path.read_bytes(), before)
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall(),
                             [("unrelated",)])

    async def test_invalid_receipt_schema_is_not_replaced(self):
        s = self.store()
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("CREATE TABLE batoon_webhook_receipts_v1 (value TEXT)")
            db.execute("INSERT INTO batoon_webhook_receipts_v1 VALUES ('DO_NOT_LOG')")
        for op in (s.claim, s.status):
            with self.assertRaises(sqlite3.DatabaseError) as caught:
                await op(1)
            self.assertNotIn("DO_NOT_LOG", str(caught.exception))
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute("SELECT * FROM batoon_webhook_receipts_v1").fetchall(), [("DO_NOT_LOG",)])

    async def test_cancelled_awaiter_may_not_observe_already_committed_claim_or_completion(self):
        for phase in ("claim", "complete"):
            entered, release, done = threading.Event(), threading.Event(), threading.Event()
            def pause():
                entered.set()
                try:
                    if not release.wait(4):
                        raise TimeoutError("test gate")
                finally:
                    done.set()
            class Delayed(bt.SQLiteWebhookReceiptStore):
                def _claim(self, key):
                    res = super()._claim(key)
                    if phase == "claim":
                        pause()
                    return res
                def _transition(self, h, target):
                    super()._transition(h, target)
                    pause()
            s = Delayed(self.path, project_key=phase)
            op = s.claim(10) if phase == "claim" else s.complete((await s.claim(10)).handle)
            task = asyncio.create_task(op)
            try:
                self.assertTrue(await asyncio.to_thread(entered.wait, 3))
                task.cancel()
                with self.assertRaises(asyncio.CancelledError):
                    await task
            finally:
                release.set()
                self.assertTrue(await asyncio.to_thread(done.wait, 3))
            reopened = self.store(phase)
            expected = "processing" if phase == "claim" else "completed"
            self.assertEqual(await reopened.status(10), expected)
            duplicate = await reopened.claim(10)
            self.assertEqual(duplicate.outcome, expected)
            self.assertIsNone(duplicate.handle)

    async def test_manual_host_gate_calls_real_app_handler_once_per_id_and_never_calls_bale(self):
        from unittest.mock import AsyncMock

        app = bt.App(AsyncMock(spec=bt.Bot))
        ledger = self.store()
        seen = []

        @app.on_message
        async def handle(message):
            seen.append(message.update_id)
            if message.text == "raise":
                raise RuntimeError("synthetic uncertain result")

        async def claim_verified(payload):
            update = app.parse_update(payload)
            return update, await ledger.claim(update.update_id)

        with self.assertRaisesRegex(ValueError, "Cannot parse an invalid edited_message"):
            await claim_verified({"update_id": 42, "edited_message": {}})
        self.assertFalse(self.path.exists())
        self.assertEqual(seen, [])

        outcomes = []
        for uid, text in ((42, "ok"), (40, "raise"), (42, "ok"), (40, "raise")):
            update, claim = await claim_verified({"update_id": uid, "message": {
                "message_id": uid, "chat": {"id": 9}, "text": text,
            }})
            if claim.handle is None:
                outcomes.append(claim.outcome)
                continue
            try:
                await app.dispatch(update)
            except RuntimeError:
                await ledger.mark_uncertain(claim.handle)
            else:
                await ledger.complete(claim.handle)
            outcomes.append(await ledger.status(uid))
        self.assertEqual(seen, [42, 40])
        self.assertEqual(outcomes, ["completed", "uncertain", "completed", "uncertain"])
        self.assertFalse(app.bot.mock_calls)
