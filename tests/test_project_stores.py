"""Offline integration tests of the explicit SQLite project-store bundle."""
import asyncio
import json
import logging
import sqlite3
import tempfile
import unittest
from contextlib import AsyncExitStack, chdir, closing
from dataclasses import FrozenInstanceError
from pathlib import Path
from unittest.mock import patch

import httpx

import batoon as bt


class ProjectStoresTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "trusted local file.sqlite3"

    async def test_constructor_opens_nothing_and_only_used_store_initializes_its_table(self):
        with (
            patch.object(sqlite3, "connect", side_effect=AssertionError("no DB I/O at construction")),
            patch.object(Path, "stat", side_effect=AssertionError("no path probe at construction")),
        ):
            stores = bt.ProjectStores.sqlite(self.path, project_key="work-project")

        self.assertFalse(self.path.exists())
        self.assertIsInstance(stores.state, bt.SQLiteStateStore)
        self.assertIsInstance(stores.offsets, bt.SQLiteOffsetStore)
        self.assertIsInstance(stores.receipts, bt.SQLiteWebhookReceiptStore)
        self.assertEqual(repr(stores), "ProjectStores()")
        with self.assertRaises(FrozenInstanceError):
            stores.state = None

        self.assertIsNone(await stores.receipts.status(7))
        self.assertFalse(self.path.exists())
        await stores.state.set(-42, 5, "waiting")
        with closing(sqlite3.connect(self.path)) as db:
            tables = db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        self.assertEqual(tables, [("batoon_conversation_state_v1",)])

    async def test_same_file_and_ids_are_isolated_in_all_three_stores(self):
        a = bt.ProjectStores.sqlite(self.path, project_key="support")
        b = bt.ProjectStores.sqlite(self.path, project_key="Support")
        await a.state.set(-42, 5, "a", data={"topic": "آغاز"})
        await a.offsets.save(500)
        a_claim = await a.receipts.claim(499)
        self.assertEqual(a_claim.outcome, "claimed")
        await a.receipts.complete(a_claim.handle)

        self.assertIsNone(await b.state.get(-42, 5))
        self.assertIsNone(await b.offsets.load())
        self.assertIsNone(await b.receipts.status(499))
        await b.state.set(-42, 5, "b", data={"topic": "پایان"})
        await b.offsets.save(800)
        b_claim = await b.receipts.claim(499)
        self.assertEqual(b_claim.outcome, "claimed")
        await b.receipts.mark_uncertain(b_claim.handle)

        self.assertEqual(await a.state.get(-42, 5), bt.ConversationState("a", {"topic": "آغاز"}))
        self.assertEqual(await b.state.get(-42, 5), bt.ConversationState("b", {"topic": "پایان"}))
        self.assertEqual(await a.offsets.load(), 500)
        self.assertEqual(await b.offsets.load(), 800)
        self.assertEqual(await a.receipts.status(499), "completed")
        self.assertEqual(await b.receipts.status(499), "uncertain")
        self.assertTrue(await b.state.clear(-42, 5))
        self.assertEqual((await a.state.get(-42, 5)).state, "a")

    async def test_polling_and_host_webhook_isolate_two_projects_across_restart(self):
        class SyntheticHandlerFailure(RuntimeError):
            pass

        token_a, token_b = "SYNTHETIC-PRIVATE-POLL-TOKEN", "SYNTHETIC-PRIVATE-WEBHOOK-TOKEN"
        a = bt.ProjectStores.sqlite(self.path, project_key="class")
        b = bt.ProjectStores.sqlite(self.path, project_key="Class")
        chat_id, user_id = -42, 5
        polled, delivered = [], []

        def event(uid):
            return {"update_id": uid, "message": {
                "message_id": uid, "chat": {"id": chat_id, "type": "group"},
                "from": {"id": user_id}, "text": "وضعیت",
            }}

        def reply(uid, text):
            return {"chat_id": chat_id, "reply_to_message_id": uid, "text": text}

        def mock_client(token, batch, *, webhook=False):
            calls, polls = [], 0

            def respond(request):
                nonlocal polls
                name = request.url.path.rsplit("/", 1)[-1]
                self.assertEqual(request.url.path, f"/bot{token}/{name}")
                self.assertEqual(request.method, "POST")
                params = json.loads(request.content)
                calls.append((name, params))
                if not webhook and name == "getWebhookInfo":
                    result = {"url": ""}
                elif not webhook and name == "getMe":
                    result = {"username": "synthetic"}
                elif not webhook and name == "getUpdates":
                    polls += 1
                    self.assertLessEqual(polls, 2, "polling must terminate without any retry")
                    if polls == 2:
                        return httpx.Response(429, json={"ok": False, "error_code": 429})
                    result = batch
                elif name == "sendMessage":
                    result = {"message_id": 100, "chat": {"id": chat_id}, "text": params["text"]}
                else:
                    self.fail(f"Unexpected mock API method: {name}")
                return httpx.Response(200, json={"ok": True, "result": result})

            return httpx.AsyncClient(transport=httpx.MockTransport(respond), trust_env=False), calls

        async def start_and_stop(app, stores):
            with self.assertRaises(bt.APIError) as caught:
                await asyncio.wait_for(app.start(offset_store=stores.offsets, timeout=3), 5)
            self.assertEqual(caught.exception.status_code, 429)

        def webhook_app(http, stores):
            app = bt.App(bt.Bot(token_b, http_client=http), state_store=stores.state)

            @app.on_message
            async def process(message):
                uid = message.update_id
                delivered.append(uid)
                # Simulate that an effect can already happen before the host observes a failure.
                await message.reply("وب‌هوک")
                if uid == 43:
                    raise SyntheticHandlerFailure("synthetic uncertain result")
                await app.state_for(message).set("webhook", data={"update_id": uid})

            return app

        async def host_delivery(app, stores, uid):
            update = app.parse_update(event(uid))
            claim = await stores.receipts.claim(update.update_id)
            if claim.outcome != "claimed":
                self.assertIsNone(claim.handle)
                return claim.outcome
            self.assertIsNotNone(claim.handle)
            try:
                await app.dispatch(update)
            except Exception as handler_error:
                try:
                    await stores.receipts.mark_uncertain(claim.handle)
                except Exception as receipt_error:
                    raise handler_error from receipt_error
                raise
            await stores.receipts.complete(claim.handle)
            return "completed"

        logger = logging.getLogger("batoon.test.beta_acceptance")
        httpx_logger, httpcore_logger = logging.getLogger("httpx"), logging.getLogger("httpcore")
        for log in (logger, httpx_logger, httpcore_logger):
            self.addCleanup(log.setLevel, log.level)

        with self.assertLogs(level="DEBUG") as logs:
            httpx_logger.setLevel(logging.WARNING)
            httpcore_logger.setLevel(logging.WARNING)
            logger.setLevel(logging.INFO)
            logger.info("Starting synthetic two-project acceptance.")
            async with AsyncExitStack() as clients:
                http_a, req_a = mock_client(token_a, [event(42)])
                await clients.enter_async_context(http_a)
                app_a = bt.App(bt.Bot(token_a, http_client=http_a), state_store=a.state)

                @app_a.on_message
                async def process_polling(message):
                    polled.append(message.update_id)
                    await app_a.state_for(message).set("polling", data={"update_id": message.update_id})
                    await message.reply("پولینگ")

                await start_and_stop(app_a, a)
                self.assertEqual(polled, [42])
                self.assertEqual(await a.state.get(chat_id, user_id),
                                 bt.ConversationState("polling", {"update_id": 42}))
                self.assertEqual(await a.offsets.load(), 43)
                self.assertIsNone(await b.state.get(chat_id, user_id))
                http_b, req_b = mock_client(token_b, None, webhook=True)
                await clients.enter_async_context(http_b)
                app_b = webhook_app(http_b, b)
                reports = [await host_delivery(app_b, b, uid) for uid in (42, 40, 42)]
                self.assertEqual(reports, ["completed", "completed", "completed"])
                self.assertEqual(delivered, [42, 40])
                self.assertEqual(await b.receipts.status(42), "completed")
                self.assertEqual(await b.receipts.status(40), "completed")
                self.assertIsNone(await b.offsets.load())
                self.assertIsNone(await a.receipts.status(42))
                self.assertEqual(await b.state.get(chat_id, user_id),
                                 bt.ConversationState("webhook", {"update_id": 40}))

                # Fresh stores and clients read the same local file after both initial clients close.
                await http_a.aclose()
                await http_b.aclose()
                a = bt.ProjectStores.sqlite(self.path, project_key="class")
                b = bt.ProjectStores.sqlite(self.path, project_key="Class")
                reopened_http_a, reopened_req_a = mock_client(token_a, [event(42)])
                await clients.enter_async_context(reopened_http_a)
                reopened_a = bt.App(bt.Bot(token_a, http_client=reopened_http_a), state_store=a.state)

                @reopened_a.on_message
                async def should_not_run(message):
                    self.fail("stale update below the persisted cursor must not run")

                await start_and_stop(reopened_a, a)
                reopened_http_b, reopened_req_b = mock_client(token_b, None, webhook=True)
                await clients.enter_async_context(reopened_http_b)
                reopened_b = webhook_app(reopened_http_b, b)
                self.assertEqual(await host_delivery(reopened_b, b, 42), "completed")
                self.assertEqual(reopened_req_b, [])
                with self.assertRaisesRegex(SyntheticHandlerFailure, "synthetic uncertain"):
                    await host_delivery(reopened_b, b, 43)
                self.assertEqual(await b.receipts.status(43), "uncertain")
                self.assertEqual(await host_delivery(reopened_b, b, 43), "uncertain")
                self.assertEqual(delivered, [42, 40, 43])

                self.assertEqual(await a.offsets.load(), 43)
                self.assertIsNone(await b.offsets.load())
                self.assertEqual(await a.state.get(chat_id, user_id),
                                 bt.ConversationState("polling", {"update_id": 42}))
                self.assertEqual(await b.state.get(chat_id, user_id),
                                 bt.ConversationState("webhook", {"update_id": 40}))
                for uid in (40, 42, 43):
                    self.assertIsNone(await a.receipts.status(uid))
                self.assertEqual(await b.receipts.status(40), "completed")

        preflight = [("getWebhookInfo", {}), ("getMe", {})]
        self.assertEqual(req_a, preflight + [
            ("getUpdates", {"timeout": 3}), ("sendMessage", reply(42, "پولینگ")),
            ("getUpdates", {"timeout": 3, "offset": 43}),
        ])
        self.assertEqual(req_b, [("sendMessage", reply(uid, "وب‌هوک")) for uid in (42, 40)])
        self.assertEqual(reopened_req_a, preflight + [("getUpdates", {"timeout": 3, "offset": 43})] * 2)
        self.assertEqual(reopened_req_b, [("sendMessage", reply(43, "وب‌هوک"))])
        self.assertTrue(all(http.is_closed for http in (http_a, http_b, reopened_http_a, reopened_http_b)))
        self.assertIn("INFO:batoon.test.beta_acceptance:Starting synthetic two-project acceptance.", logs.output)
        for token in (token_a, token_b):
            self.assertNotIn(token, "\n".join(logs.output))

    async def test_reopened_bundle_matches_direct_stores_and_persisted_project(self):
        direct_state = bt.SQLiteStateStore(self.path, project_key="example")
        await direct_state.set(-42, 5, "start")
        original = bt.ProjectStores.sqlite(self.path, project_key="example")
        await original.offsets.save(42)
        claim = await original.receipts.claim(41)
        self.assertEqual(claim.outcome, "claimed")
        await original.receipts.complete(claim.handle)

        reopened = bt.ProjectStores.sqlite(str(self.path), project_key="example")
        self.assertIsNot(original.state, reopened.state)
        self.assertEqual(await reopened.state.get(-42, 5), bt.ConversationState("start", {}))
        self.assertEqual(await reopened.offsets.load(), 42)
        self.assertEqual(await reopened.receipts.status(41), "completed")
        self.assertEqual((await reopened.receipts.claim(41)).outcome, "completed")
        self.assertEqual(await bt.SQLiteOffsetStore(self.path, project_key="example").load(), 42)
        direct_receipts = bt.SQLiteWebhookReceiptStore(self.path, project_key="example")
        self.assertEqual(await direct_receipts.status(41), "completed")

    async def test_legacy_no_key_cursor_is_neither_read_nor_migrated(self):
        legacy = bt.SQLiteOffsetStore(self.path)
        await legacy.save(250)
        scoped = bt.ProjectStores.sqlite(self.path, project_key="legacy-later")
        self.assertIsNone(await scoped.offsets.load())
        await scoped.offsets.save(70)
        self.assertEqual(await legacy.load(), 250)
        self.assertEqual(await scoped.offsets.load(), 70)
        await legacy.save(251)
        self.assertEqual(await scoped.offsets.load(), 70)
        self.assertIsNone(await scoped.receipts.status(70))

    async def test_relative_path_is_captured_when_all_three_stores_are_constructed(self):
        initial_dir = self.path.parent
        alternate_dir = initial_dir / "other"
        alternate_dir.mkdir()
        with chdir(initial_dir):
            stores = bt.ProjectStores.sqlite(Path("relative.sqlite3"), project_key="relative")
        with chdir(alternate_dir):
            await stores.state.set(42, 5, "bound")
            await stores.offsets.save(10)
            self.assertEqual((await stores.receipts.claim(9)).outcome, "claimed")
        self.assertFalse((alternate_dir / "relative.sqlite3").exists())
        reopened = bt.ProjectStores.sqlite(initial_dir / "relative.sqlite3", project_key="relative")
        self.assertEqual((await reopened.state.get(42, 5)).state, "bound")
        self.assertEqual(await reopened.offsets.load(), 10)
        self.assertEqual(await reopened.receipts.status(9), "processing")

    async def test_invalid_path_or_key_never_creates_any_database(self):
        with patch.object(sqlite3, "connect", side_effect=AssertionError("invalid inputs cannot open DB")):
            for path in (None, 42, b"bad"):
                with self.subTest(path=path), self.assertRaisesRegex(TypeError, "filesystem path"):
                    bt.ProjectStores.sqlite(path, project_key="valid")
            for path in ("", "   ", ":memory:", Path(":memory:"), "bad\0file", ".", Path("..")):
                with self.subTest(path=path), self.assertRaisesRegex(ValueError, "persistent SQLite"):
                    bt.ProjectStores.sqlite(path, project_key="valid")
            for key in (None, True, 42):
                with self.subTest(key=key), self.assertRaisesRegex(TypeError, "project_key"):
                    bt.ProjectStores.sqlite(self.path, project_key=key)
            for key in ("", " ", "sp aces", "x" * 65, "ناشناخته"):
                with self.subTest(key=key), self.assertRaisesRegex(ValueError, "project_key"):
                    bt.ProjectStores.sqlite(self.path, project_key=key)
        self.assertFalse(self.path.exists())

    async def test_missing_parent_is_not_created_by_factory_or_operations(self):
        target = self.path.parent / "missing" / "state.sqlite3"
        stores = bt.ProjectStores.sqlite(target, project_key="no-mkdir")
        self.assertFalse(target.parent.exists())
        self.assertIsNone(await stores.receipts.status(1))
        with self.assertRaises(sqlite3.OperationalError):
            await stores.state.set(42, 5, "requires-existing-parent")
        self.assertFalse(target.parent.exists())
