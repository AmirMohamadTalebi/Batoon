"""Fresh synthetic callback fixtures for ordinary offline menu tests."""
import unittest

import batoon as bt
from test_offline_network import block_external_network


class OfflineCallbackUpdateTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(block_external_network())

    async def test_help_click_matches_mock_request_on_both_platforms(self):
        for platform in ("bale", "telegram"):
            with self.subTest(platform=platform):
                script = bt.OfflineBotScenario(platform=platform)
                script.expect("answerCallbackQuery",
                              {"callback_query_id": "click-1", "text": "راهنما"}, result=True)
                async with script.bot() as bot:
                    app = bt.App(bot)
                    calls = []

                    @app.callback("help")
                    async def help_menu(callback):
                        calls.append("help")
                        self.assertEqual(callback.update_id, 1)
                        self.assertEqual(callback.sender_id, 7)
                        self.assertEqual(callback.sender.first_name, "Synthetic")
                        self.assertFalse(callback.sender.is_bot)
                        self.assertIsNone(callback.sender.username)
                        self.assertEqual((callback.chat_id, callback.message_id), (42, 2))
                        self.assertEqual(callback.message.sender_id, 900)
                        self.assertTrue(callback.message.sender.is_bot)
                        self.assertIsNone(callback.message.text)
                        await callback.answer("راهنما")

                    click = script.callback_update("help", update_id=1, callback_id="click-1",
                                                   message_id=2, chat_id=42, user_id=7, bot_id=900)
                    self.assertEqual(calls, [])
                    self.assertEqual((script.matched_count, script.remaining_count), (0, 1))
                    self.assertEqual(app.parse_update(click).kind, "callback_query")
                    await app.dispatch(click)
                    self.assertEqual(calls, ["help"])
                self.assertEqual((script.matched_count, script.remaining_count), (1, 0))

    def test_fresh_nested_payload_and_explicit_coordinates(self):
        args = {"update_id": 2, "callback_id": "test-2", "message_id": 3,
                "chat_id": 42, "user_id": 7, "bot_id": 900}
        one = bt.OfflineBotScenario.callback_update("گزینه", **args)
        two = bt.OfflineBotScenario.callback_update("گزینه", **args)
        expected = {
            "update_id": 2,
            "callback_query": {
                "id": "test-2", "data": "گزینه",
                "from": {"id": 7, "first_name": "Synthetic", "is_bot": False},
                "message": {"message_id": 3, "date": 1,
                            "chat": {"id": 42, "type": "private"},
                            "from": {"id": 900, "first_name": "Synthetic Bot", "is_bot": True}},
            },
        }
        self.assertEqual(one, expected)
        one["callback_query"]["from"]["id"] = 99
        one["callback_query"]["message"]["chat"]["id"] = 98
        one["callback_query"]["message"]["from"]["first_name"] = "Changed"
        self.assertEqual(two, expected)
        self.assertEqual(bt.inspect_update_payload(two).kind, "callback_query")

    def test_literal_unicode_and_ordinary_limits(self):
        build = bt.OfflineBotScenario.callback_update
        args = {"update_id": 0, "callback_id": "click", "message_id": 1,
                "chat_id": 42, "user_id": 7, "bot_id": 900}
        for data in ("help", " ", "ی" * 32, "😀" * 16, "a" * 64):
            self.assertEqual(build(data, **args)["callback_query"]["data"], data)
        for data in ("", "😀" * 17, "a" * 65, "\ud800"):
            with self.assertRaises(ValueError):
                build(data, **args)
        for data in (None, 1, b"help"):
            with self.assertRaises(TypeError):
                build(data, **args)
        for callback_id in ("😀" * 64, "a" * 256):
            self.assertEqual(build("help", **(args | {"callback_id": callback_id}))
                             ["callback_query"]["id"], callback_id)
        for callback_id in ("", " ", "a" * 257, "😀" * 65, "\ud800"):
            with self.assertRaises(ValueError):
                build("help", **(args | {"callback_id": callback_id}))
        with self.assertRaises(TypeError):
            build("help", **(args | {"callback_id": 1}))
        for name, invalid in (("update_id", -1), ("update_id", 2**63), ("message_id", 0),
                              ("message_id", 2**63), ("chat_id", -1), ("chat_id", 2**52),
                              ("user_id", 0), ("user_id", 2**52), ("bot_id", 0),
                              ("bot_id", 2**52), ("bot_id", 7)):
            with self.assertRaises(ValueError):
                build("help", **(args | {name: invalid}))
        for name in ("update_id", "message_id", "chat_id", "user_id", "bot_id"):
            with self.assertRaises(TypeError):
                build("help", **(args | {name: True}))

    async def test_factory_neither_seals_nor_consumes_expectations(self):
        script = bt.OfflineBotScenario()
        args = {"update_id": 1, "callback_id": "click", "message_id": 2,
                "chat_id": 42, "user_id": 7, "bot_id": 900}
        script.callback_update("help", **args)
        script.expect("getUpdates", {"limit": 1}, result=[])
        async with script.bot() as bot:
            script.callback_update("help", **args)
            self.assertEqual((script.matched_count, script.remaining_count), (0, 1))
            self.assertEqual(await bot.get_updates(limit=1), [])
        self.assertEqual((script.matched_count, script.remaining_count), (1, 0))


if __name__ == "__main__":
    unittest.main()
