"""Exercise bound state using synthetic Messages, stores, and database files."""
import sqlite3
import tempfile
import unittest
from contextlib import closing
from dataclasses import FrozenInstanceError
from pathlib import Path
from unittest.mock import AsyncMock

import httpx

import batoon as bt


_UNSET = object()


def inbound(bot, chat=-12345, user=23456, sender_chat=_UNSET):
    raw = {"message_id": 11, "chat": {"id": chat}, "text": "synthetic"}
    if user is not _UNSET:
        raw["from"] = {"id": user}
    if sender_chat is not _UNSET:
        raw["sender_chat"] = sender_chat
    return bt.Message.from_dict(bot, raw)


class BoundStateTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        def no_http(_):
            self.fail("Bound state must never make HTTP requests")

        self.http = httpx.AsyncClient(transport=httpx.MockTransport(no_http))
        self.addAsyncCleanup(self.http.aclose)
        self.bot = bt.Bot("same-synthetic-token", http_client=self.http)

    async def test_binding_without_store_calls_and_explicit_exact_delegation(self):
        store = AsyncMock(spec=bt.MemoryStateStore)
        app = bt.App(self.bot, state_store=store)
        state = app.state_for(inbound(self.bot))
        self.assertIsInstance(state, bt.BoundState)
        self.assertEqual(store.mock_calls, [])
        self.assertEqual(repr(state), "BoundState()")
        with self.assertRaises(FrozenInstanceError):
            state._key = (1, 2)

        stored = bt.ConversationState("step", {"answer": "python"})
        store.get.return_value = stored
        self.assertIs(await state.get(), stored)
        store.get.assert_awaited_once_with(-12345, 23456)

        payload = {"answer": ["python"]}
        await state.set("next", data=payload)
        store.set.assert_awaited_once_with(-12345, 23456, "next", data=payload)
        store.clear.return_value = True
        self.assertTrue(await state.clear())
        store.clear.assert_awaited_once_with(-12345, 23456)

    async def test_bind_saved_ids_without_message_or_store_access(self):
        store = AsyncMock(spec=bt.MemoryStateStore)
        app = bt.App(self.bot, state_store=store)
        bound = app.state_for_ids(-12345, 23456)
        self.assertIsInstance(bound, bt.BoundState)
        self.assertEqual(repr(bound), "BoundState()")
        self.assertEqual(store.mock_calls, [])
        snapshot = bt.ConversationState("waiting", {"priority": 2})
        store.get.return_value = snapshot
        self.assertIs(await bound.get(), snapshot)
        store.get.assert_awaited_once_with(-12345, 23456)
        await bound.set("done", data={"priority": 3})
        store.set.assert_awaited_once_with(-12345, 23456, "done", data={"priority": 3})

    async def test_saved_ids_follow_same_state_key_as_messages(self):
        app = bt.App(self.bot)
        await app.state_for_ids(-12345, 23456).set("saved", data={"value": 7})
        self.assertTrue(await app.state_for(inbound(self.bot)).is_stage("saved"))
        self.assertIsNone(await app.state_for_ids(-12345, 999).get())

    async def test_saved_ids_reject_nonintegers_before_storage(self):
        store = AsyncMock(spec=bt.MemoryStateStore)
        app = bt.App(self.bot, state_store=store)
        for chat_id, user_id in ((True, 1), (1, False), ("1", 2), (1, "2"), (1.0, 2), (1, None)):
            with self.subTest(chat_type=type(chat_id), user_type=type(user_id)):
                with self.assertRaisesRegex(TypeError, "must be integers"):
                    app.state_for_ids(chat_id, user_id)
        self.assertEqual(store.mock_calls, [])

    async def test_app_bound_replacement_writes_validate_names_before_custom_store(self):
        store = AsyncMock(spec=bt.MemoryStateStore)
        app = bt.App(self.bot, state_store=store)
        state = app.state_for_ids(-12345, 23456)
        for invalid in (False, None, "", "  ", "\ud800"):
            with self.subTest(operation="set", invalid=type(invalid)), self.assertRaises((TypeError, ValueError)):
                await state.set(invalid)
        for expected, destination in ((False, "next"), (" ", "next"), ("\ud800", "next"),
                                      (None, False), (None, ""), (None, "\ud800"), ("same", "same")):
            with self.assertRaises((TypeError, ValueError)):
                await state.transition(expected, destination)
        self.assertEqual(store.mock_calls, [])

        # BoundState is also exported directly; a caller must not be able to
        # pass a bool key that aliases an ordinary integer in a Python store.
        for key in ((False, 7), (4, True), ("4", 7)):
            direct = bt.BoundState(store, key)
            with self.assertRaises(TypeError):
                await direct.set("waiting")
            with self.assertRaises(TypeError):
                await direct.transition(None, "waiting")
            with self.assertRaises(TypeError):
                await direct.get()
            with self.assertRaises(TypeError):
                await direct.clear()
            with self.assertRaises(TypeError):
                await direct.clear_if("waiting")
        self.assertEqual(store.mock_calls, [])

    async def test_read_receipt_requires_snapshot_or_none_from_custom_store(self):
        store = AsyncMock(spec=bt.MemoryStateStore)
        state = bt.App(self.bot, state_store=store).state_for(inbound(self.bot))
        snapshot = bt.ConversationState("waiting", {"priority": 1})
        for response in (None, snapshot, False, {"synthetic-private": "data"}):
            with self.subTest(response_type=type(response)):
                store.get.reset_mock()
                store.get.return_value = response
                if response is None or response is snapshot:
                    self.assertIs(await state.get(), response)
                else:
                    with self.assertRaisesRegex(TypeError, "must return a ConversationState or None") as caught:
                        await state.get()
                    self.assertNotIn("synthetic-private", str(caught.exception))
                store.get.assert_awaited_once_with(-12345, 23456)
        with self.assertRaisesRegex(TypeError, "State store get"):
            await state.is_stage("waiting")
        with self.assertRaisesRegex(TypeError, "State store get"):
            await state.data_value("priority", default=0)
        store.set.assert_not_awaited()
        store.clear.assert_not_awaited()

    async def test_malformed_typed_state_receipts_are_not_treated_as_missing(self):
        store = AsyncMock(spec=bt.MemoryStateStore)
        state = bt.App(self.bot, state_store=store).state_for_ids(-42, 7)
        invalid = (
            bt.ConversationState("", {}),
            bt.ConversationState("waiting", ["not-a-json-object"]),
            bt.ConversationState("waiting", {"private": float("inf")}),
            bt.ConversationState("waiting", {"private": "private-value\ud800"}),
        )
        for operation, invoke in (
            ("get", lambda: state.has_data_key("optional")),
            ("update_data", lambda: state.update_data({"x": 1})),
            ("remove_data", lambda: state.remove_data("x")),
        ):
            method = getattr(store, operation)
            for record in invalid:
                method.reset_mock()
                method.return_value = record
                with self.assertRaisesRegex(ValueError, "invalid ConversationState") as caught:
                    await invoke()
                self.assertNotIn("private-value", str(caught.exception))
                self.assertIsNone(caught.exception.__context__)
                self.assertEqual(method.await_count, 1)
        store.set.assert_not_awaited()

    async def test_mutation_receipts_require_real_booleans_from_custom_store(self):
        store = AsyncMock(spec=bt.MemoryStateStore)
        state = bt.App(self.bot, state_store=store).state_for(inbound(self.bot))
        for name, args, expected_args, expected_kwargs in (
            ("clear", (), (-12345, 23456), {}),
            ("clear_if", ("waiting",), (-12345, 23456, "waiting"), {}),
            ("transition", ("waiting", "done"), (-12345, 23456, "waiting", "done"), {"data": None}),
        ):
            operation = getattr(state, name)
            backend = getattr(store, name)
            for response in ({"synthetic-private": False}, -1, "false", False, True):
                with self.subTest(operation=name, response_type=type(response)):
                    backend.reset_mock()
                    backend.return_value = response
                    if type(response) is bool:
                        self.assertIs(await operation(*args), response)
                    else:
                        with self.assertRaisesRegex(TypeError, "must return a boolean") as caught:
                            await operation(*args)
                        self.assertNotIn("synthetic-private", str(caught.exception))
                    backend.assert_awaited_once_with(*expected_args, **expected_kwargs)

    async def test_data_mutation_receipts_require_snapshot_or_none_from_custom_store(self):
        store = AsyncMock(spec=bt.MemoryStateStore)
        state = bt.App(self.bot, state_store=store).state_for(inbound(self.bot))
        snapshot = bt.ConversationState("waiting", {"priority": 1})

        class CustomSnapshot(bt.ConversationState):
            pass

        extended = CustomSnapshot("waiting", {"priority": 2})
        for name, args in (("update_data", ({"priority": 1},)), ("remove_data", ("phone",))):
            backend = getattr(store, name)
            operation = getattr(state, name)
            for response in (False, {"synthetic-private": "data"}, None, snapshot, extended):
                with self.subTest(operation=name, response_type=type(response)):
                    backend.reset_mock()
                    backend.return_value = response
                    if response is None or isinstance(response, bt.ConversationState):
                        self.assertIs(await operation(*args, expected="waiting"), response)
                    else:
                        with self.assertRaisesRegex(TypeError, "must return a ConversationState or None") as caught:
                            await operation(*args, expected="waiting")
                        self.assertNotIn("synthetic-private", str(caught.exception))
                    backend.assert_awaited_once_with(-12345, 23456, *args, expected="waiting")
        store.get.assert_not_awaited()

    async def test_other_bot_with_identical_token_is_rejected_before_store(self):
        store = AsyncMock(spec=bt.MemoryStateStore)
        app = bt.App(self.bot, state_store=store)
        other = bt.Bot("same-synthetic-token", http_client=self.http)
        with self.assertRaisesRegex(ValueError, "different Bot") as caught:
            app.state_for(inbound(other))
        self.assertNotIn("same-synthetic-token", str(caught.exception))
        self.assertEqual(store.mock_calls, [])

    async def test_raw_events_rejected_and_callback_without_chat_has_no_fallback(self):
        store = AsyncMock(spec=bt.MemoryStateStore)
        app = bt.App(self.bot, state_store=store)
        callback = bt.Update.from_dict(self.bot, {
            "update_id": 1, "callback_query": {"id": "mock", "from": {"id": 123}},
        }).callback_query
        for invalid in (inbound(self.bot).raw, None):
            with self.subTest(kind=type(invalid).__name__), self.assertRaisesRegex(TypeError, "expects a Message"):
                app.state_for(invalid)
        with self.assertRaisesRegex(ValueError, "valid attached Message"):
            app.state_for(callback)
        self.assertEqual(store.mock_calls, [])

    async def test_missing_malformed_or_anonymous_senders_cannot_fall_back_to_chat(self):
        store = AsyncMock(spec=bt.MemoryStateStore)
        app = bt.App(self.bot, state_store=store)
        samples = (
            (inbound(self.bot, user=_UNSET), "user sender"),
            (inbound(self.bot, user=True), "user sender"),
            (inbound(self.bot, user="23456"), "user sender"),
            (inbound(self.bot, chat=True), "chat and user"),
            (inbound(self.bot, sender_chat={"id": -12345}), "not sender_chat"),
            (inbound(self.bot, sender_chat={"unexpected": True}), "not sender_chat"),
        )
        for sample, error in samples:
            with self.assertRaisesRegex(ValueError, error):
                app.state_for(sample)
        self.assertEqual(store.mock_calls, [])

    async def test_existing_binding_cannot_redirect_when_raw_is_mutated(self):
        app = bt.App(self.bot)
        msg = inbound(self.bot)
        ref = app.state_for(msg)
        msg.raw["chat"]["id"] = -99999
        msg.raw["from"]["id"] = 99999
        msg.raw["sender_chat"] = {"id": -99999}
        await ref.set("original")
        self.assertEqual(await app.state.get(-12345, 23456), bt.ConversationState("original", {}))
        self.assertIsNone(await app.state.get(-99999, 99999))
        self.assertIsNone(await app.state.get(-12345, 99999))
        self.assertTrue(await ref.clear())
        self.assertIsNone(await ref.get())

    async def test_same_bot_two_apps_have_independent_bound_memory_stores(self):
        first, second = bt.App(self.bot), bt.App(self.bot)
        first_ref, second_ref = (app.state_for(inbound(self.bot)) for app in (first, second))
        await first_ref.set("first")
        self.assertIsNone(await second_ref.get())
        await second_ref.set("second", data={"kept": True})
        self.assertEqual(await first_ref.get(), bt.ConversationState("first", {}))
        self.assertEqual(await second_ref.get(), bt.ConversationState("second", {"kept": True}))

    async def test_sqlite_binding_is_lazy_and_uses_same_protocol_after_reopen(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "local.sqlite3"
            first = bt.App(self.bot, state_store=bt.SQLiteStateStore(path, project_key="help"))
            bound = first.state_for(inbound(self.bot))
            self.assertFalse(path.exists())
            await bound.set("موضوع", data={"choice": "☀️"})
            second = bt.App(self.bot, state_store=bt.SQLiteStateStore(path, project_key="help"))
            loaded = second.state_for(inbound(self.bot))
            self.assertEqual(await loaded.get(), bt.ConversationState("موضوع", {"choice": "☀️"}))
            self.assertTrue(await loaded.clear())
            self.assertIsNone(await bound.get())

    async def test_memory_and_sqlite_reject_invalid_utf8_without_overwriting(self):
        with tempfile.TemporaryDirectory() as directory:
            sqlite = bt.SQLiteStateStore(Path(directory) / "state.sqlite3", project_key="help")
            for store in (bt.MemoryStateStore(), sqlite):
                with self.subTest(store=type(store).__name__):
                    bound = bt.App(self.bot, state_store=store).state_for(inbound(self.bot))
                    value = "سالم🪴"
                    await bound.set(value, data={value: [value]})
                    broken = chr(0xD800)
                    for name, data in ((broken, None), ("name", {"key": [broken]}), ("name", {broken: "ok"})):
                        with self.assertRaisesRegex(ValueError, "^State strings must be valid UTF-8\\.$"):
                            await bound.set(name, data=data)
                    self.assertEqual(await bound.get(), bt.ConversationState(value, {value: [value]}))

    async def test_temp_trigger_from_other_connection_cannot_run_in_store(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "test.sqlite3"
            store = bt.SQLiteStateStore(path, project_key="help")
            bound = bt.App(self.bot, state_store=store).state_for(inbound(self.bot))
            await bound.set("kept")
            with closing(sqlite3.connect(path)) as external, external:
                external.execute("CREATE TABLE unrelated (value TEXT)")
                external.execute("INSERT INTO unrelated VALUES ('preserved')")
            # Keep the connection that defined the TEMP trigger open during the clear.
            with closing(sqlite3.connect(path)) as external:
                external.execute("""
                    CREATE TEMP TRIGGER external_trigger AFTER DELETE ON main.batoon_conversation_state_v1
                    BEGIN DELETE FROM unrelated; END
                """)
                self.assertTrue(await bound.clear())
                self.assertEqual(external.execute("SELECT value FROM unrelated").fetchall(), [("preserved",)])
