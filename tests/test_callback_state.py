"""Bound clicker state for one chat using synthetic callback/text updates."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock

import httpx

import batoon as bt


def click_payload(user=7, chat=-42):
    return {
        "id": "2-synthetic",
        "data": "topic:install",
        "from": {"id": user},
        "message": {
            "message_id": 15,
            "chat": {"id": chat, "type": "group"},
            "from": {"id": 9000, "is_bot": True},
        },
    }


class CallbackStateTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        def never_send(_):
            self.fail("Callback state must not make HTTP requests")

        http = httpx.AsyncClient(transport=httpx.MockTransport(never_send))
        self.addAsyncCleanup(http.aclose)
        self.bot = bt.Bot("same-synthetic-token", http_client=http)
        self.other_bot = bt.Bot("same-synthetic-token", http_client=http)

    def test_sender_id_is_clicker_not_message_author(self):
        for user, expected in ((7, 7), (0, 0), (True, None), ("7", None), (None, None)):
            with self.subTest(user_type=type(user)):
                callback = bt.CallbackQuery.from_dict(self.bot, click_payload(user))
                self.assertEqual(callback.sender_id, expected)
                self.assertEqual(callback.message.sender_id, 9000)
        bare = bt.CallbackQuery.from_dict(self.bot, {"id": "click", "from": {"id": 7}})
        self.assertEqual(bare.sender_id, 7)
        self.assertIsNone(bare.chat_id)
        missing = bt.CallbackQuery.from_dict(self.bot, {"id": "click"})
        self.assertIsNone(missing.sender_id)

    async def test_two_clickers_keep_separate_state_and_continue_by_text_in_same_chat(self):
        with tempfile.TemporaryDirectory() as directory:
            sqlite = bt.SQLiteStateStore(Path(directory) / "survey.sqlite3", project_key="synthetic")
            for store in (bt.MemoryStateStore(), sqlite):
                with self.subTest(store=type(store).__name__):
                    app = bt.App(self.bot, state_store=store)
                    seen = []

                    @app.callback("topic:install")
                    async def clicked(callback):
                        bound = app.state_for(callback)
                        await bound.set("priority", data={"clicker": callback.sender.id})

                    @app.on_message(bt.filters.text)
                    async def typed(message):
                        bound = app.state_for(message=message)
                        current = await bound.get()
                        seen.append((message.chat.id, message.sender.id, current))
                        if current is not None:
                            await bound.set("done", data={**current.data, "priority": message.text})

                    await app.dispatch({"update_id": 1, "callback_query": click_payload(7)})
                    await app.dispatch({"update_id": 2, "callback_query": click_payload(8)})
                    for i, chat_id, user, priority in [
                        (3, -42, 8, "عادی"), (4, -43, 7, "فوری"), (5, -42, 7, "فوری"),
                    ]:
                        await app.dispatch({"update_id": i, "message": {
                            "message_id": 30 + i, "chat": {"id": chat_id, "type": "group"},
                            "from": {"id": user}, "text": priority,
                        }})

                    self.assertEqual(seen, [
                        (-42, 8, bt.ConversationState("priority", {"clicker": 8})),
                        (-43, 7, None),
                        (-42, 7, bt.ConversationState("priority", {"clicker": 7})),
                    ])
                    self.assertEqual(await store.get(-42, 7), bt.ConversationState(
                        "done", {"clicker": 7, "priority": "فوری"},
                    ))
                    self.assertEqual(await store.get(-42, 8), bt.ConversationState(
                        "done", {"clicker": 8, "priority": "عادی"},
                    ))
                    self.assertIsNone(await store.get(-42, 9000))

    async def test_binding_keeps_keyword_and_never_calls_store_until_operations(self):
        store = AsyncMock(spec=bt.MemoryStateStore)
        app = bt.App(self.bot, state_store=store)
        raw = click_payload()
        callback = bt.CallbackQuery.from_dict(self.bot, raw)
        bound = app.state_for(message=callback)
        self.assertEqual(store.mock_calls, [])
        self.assertEqual(repr(bound), "BoundState()")
        raw["from"]["id"] = 99
        raw["message"]["chat"]["id"] = -999
        raw["message"]["from"]["id"] = 55

        stored = bt.ConversationState("step", {"topic": "نصب"})
        store.get.return_value = stored
        self.assertIs(await bound.get(), stored)
        store.get.assert_awaited_once_with(-42, 7)
        await bound.set("next", data={"priority": "عادی"})
        store.set.assert_awaited_once_with(-42, 7, "next", data={"priority": "عادی"})
        store.clear.return_value = True
        self.assertTrue(await bound.clear())
        store.clear.assert_awaited_once_with(-42, 7)

    async def test_same_token_other_bot_rejected_for_callback_and_attached_message(self):
        store = AsyncMock(spec=bt.MemoryStateStore)
        app = bt.App(self.bot, state_store=store)
        foreign_callback = bt.CallbackQuery.from_dict(self.other_bot, click_payload())
        with self.assertRaisesRegex(ValueError, "CallbackQuery belongs to a different Bot"):
            app.state_for(foreign_callback)

        foreign_message = bt.Message.from_dict(self.other_bot, click_payload()["message"])

        class ForeignAttachment(bt.CallbackQuery):
            @property
            def message(self):
                return foreign_message

        with self.assertRaisesRegex(ValueError, "attached Message belongs to a different Bot"):
            app.state_for(ForeignAttachment.from_dict(self.bot, click_payload()))
        self.assertEqual(store.mock_calls, [])

    async def test_missing_attachment_context_or_clicker_never_guesses_other_ids(self):
        store = AsyncMock(spec=bt.MemoryStateStore)
        app = bt.App(self.bot, state_store=store)
        malformed = [
            ({"id": "synthetic", "from": {"id": 7}, "chat_instance": "-42"}, "valid attached Message"),
            ({**click_payload(), "message": {"chat": {"id": -42}}}, "valid attached Message"),
            ({**click_payload(), "message": {"message_id": 15, "chat": {"id": "-42"}}}, "valid attached Message"),
            ({**click_payload(), "message": {"message_id": True, "chat": {"id": -42}}}, "valid attached Message"),
            ({**click_payload(), "from": None}, "integer clicker ID"),
            (click_payload(user=True), "integer clicker ID"),
            (click_payload(user="7"), "integer clicker ID"),
        ]
        for raw, reason in malformed:
            with self.subTest(raw=raw), self.assertRaisesRegex(ValueError, reason):
                app.state_for(bt.CallbackQuery.from_dict(self.bot, raw))
        self.assertEqual(store.mock_calls, [])
