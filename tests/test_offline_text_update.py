"""Pure synthetic incoming private text updates for ordinary offline tests."""
import unittest

import batoon as bt
from test_offline_network import block_external_network


class OfflineTextUpdateTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(block_external_network())

    async def test_two_messages_route_and_match_expected_replies_both_platforms(self):
        for platform in ("bale", "telegram"):
            with self.subTest(platform=platform):
                script = bt.OfflineBotScenario(platform=platform)
                chat = {"id": 42, "type": "private"}
                def receipt(message_id, text):
                    return {"message_id": message_id, "chat": chat, "date": 1, "text": text}
                script.expect("sendMessage", {"chat_id": 42, "text": "ادامه"}, result=receipt(9, "ادامه"))
                script.expect("sendMessage", {"chat_id": 42, "text": "تمام"}, result=receipt(10, "تمام"))
                async with script.bot() as bot:
                    app = bt.App(bot)
                    @app.command("start")
                    async def start(message):
                        self.assertEqual((message.sender_id, message.chat_id), (7, 42))
                        self.assertEqual(message.update_id, 0)
                        self.assertEqual(message.sender.first_name, "Synthetic")
                        self.assertFalse(message.sender.is_bot)
                        self.assertIsNone(message.sender.username)
                        await message.answer("ادامه")

                    @app.on_message(bt.filters.text("بله 😀"))
                    async def yes(message):
                        # Only the reported synthetic reference is supplied;
                        # no identity or original message text is inferred.
                        self.assertEqual(message.reply_to_message.message_id, 9)
                        self.assertEqual(message.reply_to_message.chat_id, 42)
                        self.assertIsNone(message.reply_to_message.text)
                        self.assertIsNone(message.reply_to_message.sender)
                        await message.answer("تمام")

                    first = script.text_update("/start", update_id=0, message_id=1, chat_id=42, user_id=7)
                    second = script.text_update("بله 😀", update_id=1, message_id=11, chat_id=42,
                                                user_id=7, reply_to_message_id=9)
                    self.assertEqual(script.matched_count, 0)
                    self.assertEqual((app.parse_update(first).kind, app.parse_update(second).kind),
                                     ("message", "message"))
                    await app.dispatch(first)
                    await app.dispatch(second)
                self.assertEqual(script.matched_count, 2)

    def test_factory_is_pure_returns_fresh_dicts_and_nested_reply_chat(self):
        args = {"update_id": 2, "message_id": 3, "chat_id": 42, "user_id": 7, "reply_to_message_id": 1}
        one = bt.OfflineBotScenario.text_update("سلام", **args)
        two = bt.OfflineBotScenario.text_update("سلام", **args)
        self.assertEqual(one, two)
        self.assertIsNot(one, two)
        one["message"]["chat"]["id"] = 99
        self.assertEqual(one["message"]["reply_to_message"]["chat"]["id"], 42)
        one["message"]["from"]["id"] = 999
        self.assertEqual(two["message"]["from"]["id"], 7)
        self.assertEqual(two["message"]["chat"], {"id": 42, "type": "private"})
        self.assertEqual(bt.inspect_update_payload(two).kind, "message")

    def test_unicode_limits_and_explicit_id_rules(self):
        base = {"update_id": 1, "message_id": 2, "chat_id": 42, "user_id": 7}
        builder = bt.OfflineBotScenario.text_update
        for text in ("a" * 4096, "😀" * 2048, "/start", "line\nnext\tpart"):
            self.assertEqual(builder(text, **base)["message"]["text"], text)
        for text in ("", " \t\n", "😀" * 2049, "a" * 4097, "\ud800", "bad\x00text"):
            with self.subTest(length=len(text)), self.assertRaises(ValueError):
                builder(text, **base)
        for text in (None, b"text", 123):
            with self.assertRaises(TypeError):
                builder(text, **base)
        for key, val in (("update_id", -1), ("update_id", 2**63), ("message_id", 0),
                         ("message_id", 2**63), ("chat_id", 0), ("chat_id", -42),
                         ("chat_id", 2**52), ("user_id", 0), ("user_id", 2**52),
                         ("reply_to_message_id", 2), ("reply_to_message_id", 0)):
            with self.subTest(key=key, val=val), self.assertRaises(ValueError):
                builder("text", **(base | {key: val}))
        for key in ("update_id", "message_id", "chat_id", "user_id", "reply_to_message_id"):
            with self.subTest(key=key), self.assertRaises(TypeError):
                builder("text", **(base | {key: True}))

    async def test_factory_does_not_seal_or_consume_steps(self):
        script = bt.OfflineBotScenario()
        args = {"update_id": 1, "message_id": 1, "chat_id": 42, "user_id": 7}
        script.text_update("hi", **args)
        script.expect("getUpdates", {"limit": 1}, result=[])
        async with script.bot() as bot:
            script.text_update("hi", **args)
            self.assertEqual((script.matched_count, script.remaining_count), (0, 1))
            self.assertEqual(await bot.get_updates(limit=1), [])
        self.assertEqual((script.matched_count, script.remaining_count), (1, 0))
