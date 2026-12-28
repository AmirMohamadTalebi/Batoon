"""Native Bale state binding must not accept explicit conflicting coordinates."""
from dataclasses import replace
import unittest
from unittest.mock import AsyncMock

import batoon as bt
import httpx


class NativeStateIdentifiersTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        def deny(_):
            self.fail("unexpected HTTP")
        self.http = httpx.AsyncClient(transport=httpx.MockTransport(deny))
        self.addAsyncCleanup(self.http.aclose)
        self.bot = bt.Bot("synthetic-token", http_client=self.http)

    def message(self, bot=None):
        return bt.Message.from_dict(bot or self.bot, {
            "message_id": 11, "chat": {"id": 42, "type": "private"},
            "from": {"id": 7}, "text": "synthetic",
        })

    async def test_conflict_cannot_bind_other_state(self):
        app = bt.App(self.bot)
        await app.state_for_ids(42, 7).set("original")
        await app.state_for_ids(99, 7).set("other-chat")
        await app.state_for_ids(42, 8).set("other-user")
        msg = self.message()
        other_chat = replace(msg, chat=bt.Chat(99, "private"))
        other_message = replace(msg, message_id=12)
        for changed in (other_chat, other_message):
            with self.assertRaisesRegex(ValueError, "consistent reported message identifiers"):
                app.state_for(changed)
        msg.raw["chat"]["id"] = 99
        with self.assertRaisesRegex(ValueError, "consistent reported message identifiers"):
            app.state_for(msg)
        msg = self.message()
        msg.raw["message_id"] = 12
        with self.assertRaisesRegex(ValueError, "consistent reported message identifiers"):
            app.state_for(msg)
        self.assertTrue(await app.state_for(self.message()).is_stage("original"))
        self.assertTrue(await app.state_for_ids(99, 7).is_stage("other-chat"))
        self.assertTrue(await app.state_for_ids(42, 8).is_stage("other-user"))

    def test_explicit_malformed_report_never_accesses_store(self):
        store = AsyncMock(spec=bt.StateStore)
        app = bt.App(self.bot, state_store=store)
        for field, value in (("chat", None), ("chat", []), ("chat", False),
                             ("chat", {"id": True}), ("chat", {"id": "42"}),
                             ("chat", {"id": None}), ("message_id", True),
                             ("message_id", "11"), ("message_id", None), ("message_id", 11.0)):
            message = self.message()
            message.raw[field] = value
            with self.assertRaisesRegex(ValueError, "consistent reported message identifiers"):
                app.state_for(message)
        self.assertEqual(store.mock_calls, [])

    def test_omitted_coordinates_and_unrelated_text_preserved(self):
        app = bt.App(self.bot)
        message = self.message()
        for raw in ({"from": {"id": 7}}, {"chat": {}, "from": {"id": 7}},
                    {"chat": {"id": 42}, "from": {"id": 7}},
                    {"message_id": 11, "from": {"id": 7}}):
            manual = replace(message, raw=raw, text=42)
            self.assertEqual(app.state_for(manual)._key, (42, 7))

    def test_structural_adapter_and_subclasses_keep_legacy_behavior(self):
        class Raw(dict):
            pass
        class Chat(bt.Chat):
            pass
        class Message(bt.Message):
            pass
        class App(bt.App):
            pass
        class Bot(bt.Bot):
            pass
        app = bt.App(self.bot)
        msg = self.message()
        raw = dict(msg.raw, chat={"id": 99})
        adapted = [
            (app, replace(msg, raw=Raw(raw))),
            (app, replace(msg, raw=dict(raw, chat=Raw(id=99)))),
            (app, replace(msg, chat=Chat(42, "private"), raw=raw)),
            (app, Message(msg.message_id, msg.chat, msg.text, raw, self.bot)),
            (App(self.bot), replace(msg, raw=raw)),
        ]
        other = Bot("synthetic-token", http_client=self.http)
        adapted.append((bt.App(other), replace(self.message(other), raw=raw)))
        structural = AsyncMock(spec=bt.Bot)
        adapted.append((bt.App(structural), replace(self.message(structural), raw=raw)))
        for owner, value in adapted:
            self.assertEqual(owner.state_for(value)._key, (42, 7))


if __name__ == "__main__":
    unittest.main()
