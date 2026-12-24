"""Atomic cursor advancement, without any Bale network requests."""
import asyncio
import sqlite3
import tempfile
import threading
import unittest
from contextlib import closing
from functools import partial
from pathlib import Path
from unittest.mock import AsyncMock

import httpx

import batoon as bt


class AtomicOffsetTests(unittest.IsolatedAsyncioTestCase):
    async def test_prepare_concurrent_legacy_schema_keep_max_and_maintain_explicit_save(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "existing.db"
            with closing(sqlite3.connect(path)) as db, db:
                db.execute("CREATE TABLE batoon_polling_offset (slot INTEGER PRIMARY KEY CHECK(slot=1), next_offset INTEGER NOT NULL)")
                db.execute("INSERT INTO batoon_polling_offset VALUES(1, 8)")
            a, b = bt.SQLiteOffsetStore(path), bt.SQLiteOffsetStore(path)
            await asyncio.gather(*(store.advance(v) for store, v in
                                   ((a, 50), (b, 1), (b, 90), (a, 10), (b, 0), (a, 90))))
            self.assertEqual(await b.load(), 90)
            await b.save(2)
            self.assertEqual(await a.load(), 2)
            new = bt.SQLiteOffsetStore(Path(temp) / "fresh.db")
            await new.advance(0)
            self.assertEqual(await new.load(), 0)

    async def test_cancelled_awaiter_and_late_sqlite_worker_cannot_regress_replacement(self):
        started, release, finished = threading.Event(), threading.Event(), threading.Event()
        class Delayed(bt.SQLiteOffsetStore):
            def _advance(self, offset):
                started.set()
                try:
                    if not release.wait(5):
                        raise TimeoutError("test gate")
                    super()._advance(offset)
                finally:
                    finished.set()
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "shared.db"
            replacement = bt.SQLiteOffsetStore(path)
            await replacement.save(56)
            task = asyncio.create_task(Delayed(path).advance(57))
            try:
                self.assertTrue(await asyncio.to_thread(started.wait, 3))
                task.cancel()
                with self.assertRaises(asyncio.CancelledError):
                    await task
                await replacement.advance(90)
            finally:
                release.set()
                self.assertTrue(await asyncio.to_thread(finished.wait, 3))
            self.assertEqual(await replacement.load(), 90)

    async def test_advance_rejects_bad_input_and_preserves_corrupt_persisted_value(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "cursor.db"
            s = bt.SQLiteOffsetStore(path)
            for v, error in ((False, TypeError), (2.5, TypeError), ("1", TypeError), (-1, ValueError)):
                with self.assertRaises(error):
                    await s.advance(v)
                self.assertFalse(path.exists())
            await s.save(3)
            for v, error in (("private-value", TypeError), (-1, ValueError), (5.5, TypeError)):
                with closing(sqlite3.connect(path)) as db, db:
                    db.execute("UPDATE batoon_polling_offset SET next_offset=?", (v,))
                with self.assertRaises(error) as ctx:
                    await s.advance(100)
                self.assertNotIn("private-value", str(ctx.exception))
                with closing(sqlite3.connect(path)) as db:
                    self.assertEqual(db.execute("SELECT next_offset FROM batoon_polling_offset").fetchone(), (v,))

    async def test_polling_uses_explicit_capability_or_legacy_save_not_an_accidental_method(self):
        class Legacy:
            def __init__(self):
                self.load, self.save = AsyncMock(return_value=None), AsyncMock()
            def advance(self):
                raise AssertionError("a pre-existing unrelated method must be ignored")
        class Atomic(Legacy, bt.AdvancingOffsetStore):
            async def advance(self, next_offset):
                self.recorded.append(next_offset)
            def __init__(self):
                super().__init__()
                self.recorded = []
        for store in (Legacy(), Atomic()):
            batches = iter(([{"update_id": 4}], None))
            def fake(req):
                kind = req.url.path.rsplit("/",1)[-1]
                if kind != "getUpdates":
                    return httpx.Response(200, json={"ok": True, "result": {"url": ""} if kind == "getWebhookInfo" else {}})
                batch = next(batches)
                if batch is None:
                    return httpx.Response(429,json={"ok":False})
                return httpx.Response(200,json={"ok":True,"result":batch})
            async with httpx.AsyncClient(transport=httpx.MockTransport(fake)) as http:
                with self.assertRaises(bt.APIError):
                    await bt.App(bt.Bot("SYNTH", http_client=http)).start(offset_store=store)
                if isinstance(store, Atomic):
                    self.assertEqual(store.recorded,[5]); store.save.assert_not_awaited()
                else:
                    store.save.assert_awaited_once_with(5)

    async def test_unusable_selected_writer_is_rejected_before_fetching_or_handling_updates(self):
        class Legacy:
            def __init__(self):
                self.load = AsyncMock(return_value=None)
                self.save = AsyncMock()

        class Atomic(Legacy, bt.AdvancingOffsetStore):
            async def advance(self, next_offset):
                raise AssertionError("Unexpected call to the original advance method")

        def no_request(request):
            self.fail("Invalid offset persistence must be rejected before any API request")

        async with httpx.AsyncClient(transport=httpx.MockTransport(no_request)) as http:
            app = bt.App(bt.Bot("SYNTH", http_client=http))
            handler = AsyncMock()
            app.on_message(handler)
            for store_type, method in ((Legacy, "save"), (Atomic, "advance")):
                for value in (None, 42):
                    with self.subTest(method=method, value=value):
                        store = store_type()
                        setattr(store, method, value)
                        with self.assertRaisesRegex(TypeError, rf"callable {method}\(\)"):
                            await app.start(offset_store=store)
                        store.load.assert_not_awaited()
                        handler.assert_not_awaited()

    async def test_invalid_store_methods_fail_before_polling_client_lifecycle(self):
        class Legacy:
            def __init__(self):
                self.load = AsyncMock(return_value=None)
                self.save = AsyncMock()

        class Atomic(Legacy, bt.AdvancingOffsetStore):
            async def advance(self, next_offset):
                raise AssertionError("Unexpected call")

        bot = AsyncMock(spec=bt.Bot)
        app = bt.App(bot)
        for cls, method in ((Legacy, "load"), (Legacy, "save"), (Atomic, "advance")):
            store = cls()
            setattr(store, method, None)
            for entry in (
                app.start,
                lambda **kwargs: bt.start_polling(bot, app.router, **kwargs),
                lambda **kwargs: asyncio.to_thread(bt.run_polling, bot, app.router, **kwargs),
            ):
                with self.subTest(method=method):
                    with self.assertRaisesRegex(TypeError, rf"callable {method}\(\)"):
                        await entry(offset_store=store)
            if method != "load":
                store.load.assert_not_awaited()
        self.assertEqual(bot.mock_calls, [])

    async def test_invalid_store_signatures_are_rejected_before_polling_lifecycle(self):
        class Legacy:
            def __init__(self):
                self.load = AsyncMock(return_value=None)
                self.save = AsyncMock()

        class Atomic(Legacy, bt.AdvancingOffsetStore):
            async def advance(self, next_offset):
                raise AssertionError("Unexpected call")

        async def requires_extra_argument(*, missing):
            self.fail("An invalid store method must not run")

        async def wrong_arity():
            self.fail("An invalid store writer must not run")

        generator_body = AsyncMock()

        async def generator(*args):
            await generator_body()
            yield 1

        def plain_generator(*args):
            self.fail("An invalid offset store generator must not run")
            yield 1

        class GeneratorMethod:
            def __call__(self, *args):
                yield from plain_generator(*args)

        bot = AsyncMock(spec=bt.Bot)
        app = bt.App(bot)
        for cls, method, incompatible in (
            (Legacy, "load", requires_extra_argument),
            (Legacy, "save", wrong_arity),
            (Atomic, "advance", wrong_arity),
        ):
            for replacement, reason in (
                (incompatible, "must accept"),
                (generator, "not an async generator"),
                (partial(generator), "not an async generator"),
                (plain_generator, "not a generator"),
                (partial(plain_generator), "not a generator"),
                (GeneratorMethod(), "not a generator"),
                (partial(GeneratorMethod()), "not a generator"),
            ):
                store = cls()
                setattr(store, method, replacement)
                for entry in (
                    app.start,
                    lambda **kw: bt.start_polling(bot, app.router, **kw),
                    lambda **kw: asyncio.to_thread(bt.run_polling, bot, app.router, **kw),
                    lambda **kw: asyncio.to_thread(app.run, **kw),
                ):
                    with self.subTest(method=method, reason=reason):
                        with self.assertRaisesRegex(TypeError, rf"offset store {method}\(\).*{reason}"):
                            await entry(offset_store=store)
                if method != "load":
                    store.load.assert_not_called()
        self.assertEqual(bot.mock_calls, [])
        generator_body.assert_not_called()

    async def test_polling_respects_legacy_sqlite_save_overrides_until_advance_is_overridden(self):
        class Legacy(bt.SQLiteOffsetStore):
            async def save(self, offset):
                calls.append(("save", offset))
                await super().save(offset)

        class IndirectLegacy(Legacy):
            pass

        class Explicit(Legacy):
            async def advance(self, next_offset):
                calls.append(("advance", next_offset))
                await super().advance(next_offset)

        class IndirectExplicit(Explicit):
            pass

        for cls, expected, ending in ((bt.SQLiteOffsetStore, [], 90),
                                      (Legacy, [("save", 6)], 6),
                                      (IndirectLegacy, [("save", 6)], 6),
                                      (Explicit, [("advance", 6)], 90),
                                      (IndirectExplicit, [("advance", 6)], 90)):
            with self.subTest(cls=cls.__name__), tempfile.TemporaryDirectory() as temp:
                path = Path(temp) / "cursor.db"
                store, other = cls(path), bt.SQLiteOffsetStore(path)
                calls, polled = [], False

                async def fake(req):
                    nonlocal polled
                    if not req.url.path.endswith("/getUpdates"):
                        return httpx.Response(200, json={"ok": True, "result": {"url": ""} if req.url.path.endswith("/getWebhookInfo") else {}})
                    if polled:
                        return httpx.Response(429, json={"ok": False})
                    polled = True
                    # A newer writer moves the durable cursor ahead after initial load.
                    await other.advance(90)
                    return httpx.Response(200, json={"ok": True, "result": [{"update_id": 5}]})

                async with httpx.AsyncClient(transport=httpx.MockTransport(fake)) as http:
                    with self.assertRaises(bt.APIError):
                        await bt.App(bt.Bot("TEST", http_client=http)).start(offset_store=store)
                self.assertEqual(calls, expected)
                self.assertEqual(await other.load(), ending)

    async def test_polling_respects_instance_save_hook_until_advance_is_also_replaced(self):
        for explicit_advance in (False, True):
            with self.subTest(explicit_advance=explicit_advance), tempfile.TemporaryDirectory() as temp:
                path = Path(temp) / "cursor.db"
                store = bt.SQLiteOffsetStore(path)
                save, advance = AsyncMock(), AsyncMock()
                store.save = save
                if explicit_advance:
                    store.advance = advance
                bot = AsyncMock(spec=bt.Bot)
                bot.get_me.return_value = {}
                bot.call.side_effect = [
                    {"url": ""}, [{"update_id": 4}], RuntimeError("end synthetic polling"),
                ]
                router = AsyncMock(spec=bt.Router)

                with self.assertRaisesRegex(RuntimeError, "end synthetic polling"):
                    await bt.start_polling(bot, router, offset_store=store)

                router.dispatch.assert_awaited_once()
                if explicit_advance:
                    advance.assert_awaited_once_with(5)
                    save.assert_not_called()
                else:
                    save.assert_awaited_once_with(5)
                    advance.assert_not_called()
                self.assertIsNone(await bt.SQLiteOffsetStore(path).load())
