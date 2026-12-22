"""Opt-in local state isolation and examples without any real Bale calls."""
import asyncio
import json
import unittest
from dataclasses import FrozenInstanceError
from unittest.mock import patch

import httpx

import batoon as bt


class MemoryStateTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.store = bt.MemoryStateStore()

    async def test_missing_replace_clear_and_scoped_keys(self):
        self.assertIsNone(await self.store.get(-42, 5))
        self.assertFalse(await self.store.clear(-42, 5))
        await self.store.set(-42, 5, "first", data={"only": 1})
        await self.store.set(-42, 6, "different user", data={"only": 2})
        await self.store.set(-43, 5, "different chat", data={"only": 3})
        await self.store.set(-42, 5, "done")

        self.assertEqual(await self.store.get(-42, 5), bt.ConversationState("done", {}))
        self.assertTrue(await self.store.clear(-42, 5))
        self.assertFalse(await self.store.clear(-42, 5))
        self.assertIsNone(await self.store.get(-42, 5))
        self.assertEqual(await self.store.get(-42, 6), bt.ConversationState("different user", {"only": 2}))
        self.assertEqual(await self.store.get(-43, 5), bt.ConversationState("different chat", {"only": 3}))

    async def test_set_and_get_snapshots_detach_nested_values_without_repr(self):
        payload = {"nested": ["آ", {"key": [1, 2.5, False, None]}], "opaque": "synthetic-value"}
        expected = json.loads(json.dumps(payload))
        await self.store.set(9, 5, "synthetic-state", data=payload)
        payload["nested"][1]["key"].append(9)
        payload["opaque"] = "changed"
        first = await self.store.get(9, 5)
        self.assertEqual(first.data, expected)
        self.assertNotIn("synthetic-state", repr(first))
        self.assertNotIn("synthetic-value", repr(first))
        self.assertNotIn("synthetic-state", repr(self.store))
        with self.assertRaises(FrozenInstanceError):
            first.state = "other"
        first.data["nested"][1]["key"].clear()
        first.data["other"] = 2
        second = await self.store.get(9, 5)
        self.assertEqual(second.data, expected)
        self.assertIsNot(first.data, second.data)

    async def test_rejects_noninteger_ids_and_missing_or_blank_state(self):
        for invalid in (True, "42", 42.0, None):
            with self.subTest(invalid=invalid):
                with self.assertRaisesRegex(TypeError, "chat_id and user_id"):
                    await self.store.get(invalid, 5)
                with self.assertRaisesRegex(TypeError, "chat_id and user_id"):
                    await self.store.set(42, invalid, "next")
                with self.assertRaisesRegex(TypeError, "chat_id and user_id"):
                    await self.store.clear(42, invalid)
        with self.assertRaisesRegex(TypeError, "state must be a string"):
            await self.store.set(42, 5, object())
        for state in ("", " \n"):
            with self.assertRaisesRegex(ValueError, "state must not be blank"):
                await self.store.set(42, 5, state)

    async def test_invalid_data_does_not_replace_previous_state_or_inspect_repr(self):
        class UnsafeObject:
            def __repr__(self):
                raise AssertionError("Private state object repr was called")

        await self.store.set(42, 5, "original", data={"saved": "untouched"})
        cyclic_dict = {}
        cyclic_dict["self"] = cyclic_dict
        cyclic_list = []
        cyclic_list.append(cyclic_list)
        for value, error, label in [
            ([], TypeError, "JSON object"),
            ({"x": (1, 2)}, TypeError, "only JSON types"),
            ({"x": UnsafeObject()}, TypeError, "only JSON types"),
            ({5: "converted only by lax json"}, TypeError, "keys must be strings"),
            ({"x": float("nan")}, ValueError, "finite"),
            ({"x": float("inf")}, ValueError, "finite"),
            ({"x": float("-inf")}, ValueError, "finite"),
            (cyclic_dict, ValueError, "cycles"),
            ({"x": cyclic_list}, ValueError, "cycles"),
        ]:
            with self.subTest(label=label), self.assertRaisesRegex(error, label):
                await self.store.set(42, 5, "broken", data=value)
        self.assertEqual(await self.store.get(42, 5), bt.ConversationState("original", {"saved": "untouched"}))

    async def test_shared_noncyclic_values_are_copied_without_aliasing(self):
        shared = [{"v": 1}]
        await self.store.set(42, 5, "ok", data={"first": shared, "second": shared})
        result = await self.store.get(42, 5)
        self.assertEqual(result.data["first"], result.data["second"])
        self.assertIsNot(result.data["first"], result.data["second"])

    async def test_concurrent_keys_and_last_completed_set_wins(self):
        await asyncio.gather(*(self.store.set(-42, n, "waiting") for n in range(25)))
        loaded = await asyncio.gather(*(self.store.get(-42, n) for n in range(25)))
        self.assertEqual(loaded, [bt.ConversationState("waiting", {}) for _ in range(25)])

        first_written = asyncio.Event()
        observed = []

        async def first():
            await self.store.set(-42, 9, "first", data={"order": 1})
            observed.append(await self.store.get(-42, 9))
            first_written.set()

        async def last():
            await first_written.wait()
            await self.store.set(-42, 9, "last", data={"order": 2})

        await asyncio.gather(last(), first())
        self.assertEqual(observed, [bt.ConversationState("first", {"order": 1})])
        self.assertEqual(await self.store.get(-42, 9), bt.ConversationState("last", {"order": 2}))
        self.assertEqual(await self.store.get(-42, 8), bt.ConversationState("waiting", {}))


class AppStateTests(unittest.IsolatedAsyncioTestCase):
    async def test_app_defaults_isolated_even_for_same_bot_and_explicit_store_is_used(self):
        class FalseyStore(bt.MemoryStateStore):
            def __bool__(self):
                return False

        def unexpected(_):
            self.fail("State attempted an HTTP request")

        async with httpx.AsyncClient(transport=httpx.MockTransport(unexpected)) as http:
            bot = bt.Bot("synthetic-token", http_client=http)
            first, second = bt.App(bot), bt.App(bot)
            third = bt.App(bt.Bot("another-synthetic-token", http_client=http))
            await first.state.set(42, 5, "first")
            for other in (second, third):
                self.assertIsNot(first.state, other.state)
                self.assertIsNone(await other.state.get(42, 5))
            custom = FalseyStore()
            explicit = bt.App(bot, state_store=custom)
            with patch.dict("os.environ", {"BALE_TEST_TOKEN": "synthetic-token"}):
                from_env = bt.App.from_env("BALE_TEST_TOKEN", http_client=http, state_store=custom)
            await explicit.state.set(42, 5, "chosen")
            self.assertIs(from_env.state, custom)
            self.assertEqual(await from_env.state.get(42, 5), bt.ConversationState("chosen", {}))

    async def test_opt_in_two_step_handler_uses_chat_and_sender_without_implicit_save(self):
        def unexpected(_):
            self.fail("Synthetic handlers must not make requests")

        async with httpx.AsyncClient(transport=httpx.MockTransport(unexpected)) as http:
            app = bt.App(bt.Bot("synthetic-token", http_client=http))

            @app.command("start")
            async def start(message):
                if message.sender is not None:
                    await app.state.set(message.chat.id, message.sender.id, "topic")

            @app.on_message(bt.filters.text)
            async def choose(message):
                if message.sender is None:
                    return
                current = await app.state.get(message.chat.id, message.sender.id)
                if current is not None and current.state == "topic":
                    await app.state.set(message.chat.id, message.sender.id, "complete", data={"choice": message.text})

            async def dispatch(update_id, chat_id, user_id, text):
                details = {"message_id": update_id, "chat": {"id": chat_id}, "text": text}
                if user_id is not None:
                    details["from"] = {"id": user_id, "first_name": "Synthetic"}
                await app.dispatch({"update_id": update_id, "message": details})

            await dispatch(1, -42, 5, "/start")
            await dispatch(2, -42, 6, "not enrolled")
            await dispatch(3, -43, 5, "other chat")
            await dispatch(4, -42, None, "no sender")
            await dispatch(5, -42, 5, "python")
            self.assertEqual(await app.state.get(-42, 5), bt.ConversationState("complete", {"choice": "python"}))
            self.assertIsNone(await app.state.get(-42, 6))
            self.assertIsNone(await app.state.get(-43, 5))
