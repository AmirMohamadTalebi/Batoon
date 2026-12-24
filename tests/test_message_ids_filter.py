import unittest
from dataclasses import replace
from unittest.mock import AsyncMock

import batoon as bt


class MessageIdsFilterTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.bot = AsyncMock(spec=bt.Bot)

    def message(self, mid=71, chat=42, **fields):
        return bt.Message.from_dict(self.bot, {"message_id": mid, "chat": {"id": chat}, **fields})

    async def test_exact_current_message_and_chat_never_reply_or_forward(self):
        condition = bt.filters.message_ids(71, 72, chat_id=42)
        self.assertTrue(condition.matches(self.message()))
        self.assertTrue(condition.matches(self.message(72, message_thread_id=5)))
        self.assertFalse(condition.matches(self.message(71, chat=43)))
        self.assertFalse(condition.matches(self.message(9, **{"from": {"id": 71},
            "reply_to_message": {"message_id": 71, "chat": {"id": 42}},
            "forward_from_message_id": 72})))
        self.assertTrue(bt.filters.message_ids(0, -1, chat_id=42).matches(self.message(0)))
        self.assertTrue(bt.filters.message_ids(0, -1, chat_id=42).matches(self.message(-1)))
        self.assertFalse(self.bot.mock_calls)

    async def test_topic_and_raw_contradiction_validation(self):
        exact = bt.filters.message_ids(71, chat_id=42, thread_id=3)
        broad = bt.filters.message_ids(71, chat_id=42)
        self.assertTrue(exact.matches(self.message(message_thread_id=3)))
        for topic in (None, True, "3", 4, {}):
            candidate = self.message(message_thread_id=topic)
            self.assertFalse(exact.matches(candidate))
            self.assertTrue(broad.matches(candidate))
        valid = self.message()
        for candidate in (
            replace(valid, message_id=True), replace(valid, chat=bt.Chat(True)),
            replace(valid, raw={"message_id": 72}),
            replace(valid, raw={"message_id": True}),
            replace(valid, raw={"chat": {"id": 43}}),
            replace(valid, raw={"chat": None}),
            replace(valid, raw={"chat": {"id": True}}),
        ):
            self.assertFalse(broad.matches(candidate))
        self.assertTrue(broad.matches(replace(valid, raw={})))
        self.assertTrue(broad.matches(replace(valid, raw={"chat": {}})))
        class CustomMessage(bt.Message):
            @property
            def message_thread_id(self):
                raise AssertionError("must not access custom metadata")
        self.assertFalse(exact.matches(CustomMessage(71, bt.Chat(42), None, {}, self.bot)))

    async def test_config_bounds_and_uncalled_factory(self):
        class CustomInt(int):
            pass
        for ids, options in (((True,), {}), ((CustomInt(1),), {}), (("1",), {}),
                             ((71,), {"chat_id": True}), ((71,), {"thread_id": True}),
                             ((71,), {"thread_id": "3"})):
            with self.assertRaises(TypeError):
                bt.filters.message_ids(*ids, **{"chat_id": 42, **options})
        for ids in ((), (71, 71), tuple(range(257))):
            with self.assertRaises(ValueError):
                bt.filters.message_ids(*ids, chat_id=42)
        self.assertTrue(bt.filters.message_ids(*range(256), chat_id=42).matches(self.message(255)))
        with self.assertRaises(TypeError):
            bt.filters.message_ids(71)
        app = bt.App(self.bot)
        for register in (app.on_message, app.on_callback):
            with self.assertRaises(TypeError):
                register(bt.filters.message_ids)

    async def test_native_edited_and_ordinary_lanes_stay_separate(self):
        condition = bt.filters.message_ids(71, 72, chat_id=42, thread_id=3) & bt.filters.text
        app = bt.App(self.bot)
        calls = []

        @app.on_edited_message(condition)
        async def edit(message):
            calls.append("edit")

        @app.on_edited_message()
        async def other_edit(message):
            calls.append("other")

        @app.on_message(condition)
        async def ordinary(message):
            calls.append("ordinary")

        for idx, (kind, mid, chat, topic) in enumerate((
            ("edited_message", 71, 42, 3), ("edited_message", 72, 42, 3),
            ("edited_message", 71, 43, 3), ("edited_message", 71, 42, 4),
            ("edited_message", 9, 42, 3), ("message", 71, 42, 3)
        )):
            await app.dispatch({"update_id": idx, kind: {"message_id": mid, "chat": {"id": chat},
                                                          "message_thread_id": topic, "text": "sample"}})
        self.assertEqual(calls, ["edit", "edit", "other", "other", "other", "ordinary"])
        self.assertFalse(self.bot.mock_calls)
