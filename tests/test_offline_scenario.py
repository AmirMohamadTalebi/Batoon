"""Public native Bot scenarios and adversarial fixture/request boundary checks."""
import os
import unittest
from unittest.mock import patch

import batoon as bt
import httpx
from test_offline_network import block_external_network


class OfflineBotScenarioTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(block_external_network())

    async def test_dispatch_same_public_app_both_platforms_with_exact_expected_reply(self):
        for platform in ("bale", "telegram"):
            with self.subTest(platform=platform):
                chat = {"id": 42, "type": "private"}
                quote = ({"reply_to_message_id": 1} if platform == "bale"
                         else {"reply_parameters": {"message_id": 1}})
                scenario = bt.OfflineBotScenario(platform=platform)
                scenario.expect("sendMessage", {"chat_id": 42, "text": "سلام", **quote},
                                result={"message_id": 9, "chat": chat, "date": 1, "text": "سلام"})
                self.assertEqual((scenario.matched_count, scenario.remaining_count), (0, 1))
                async with scenario.bot() as bot:
                    self.assertEqual(bot.platform, platform)
                    app = bt.App(bot)

                    @app.command("start")
                    async def start(message):
                        receipt = await message.reply("سلام")
                        self.assertEqual(receipt.message_id, 9)

                    for index, text in enumerate(("/start", "/unknown"), 1):
                        await app.dispatch({"update_id": index, "message": {
                            "message_id": index, "date": 1, "chat": chat, "text": text,
                        }})
                    self.assertEqual((scenario.matched_count, scenario.remaining_count), (1, 0))
                scenario.assert_complete()

    async def test_synthetic_token_and_sticky_handler_catch_in_real_dispatch(self):
        secret = "DO_NOT_USE_TEST_ENV_TOKEN"
        scenario = bt.OfflineBotScenario().expect(
            "sendMessage", {"chat_id": 42, "text": "expected"}, result=True,
        )
        with patch.dict(os.environ, {"BALE_BOT_TOKEN": secret, "TELEGRAM_BOT_TOKEN": secret}):
            with self.assertRaisesRegex(AssertionError, "parameters differ") as caught:
                async with scenario.bot() as bot:
                    self.assertNotEqual(bot._token, secret)
                    app = bt.App(bot)

                    @app.command("start")
                    async def start(message):
                        try:
                            await message.answer("actual")
                        except AssertionError:
                            pass

                    await app.dispatch({"update_id": 1, "message": {
                        "message_id": 1, "date": 1, "chat": {"id": 42, "type": "private"},
                        "text": "/start",
                    }})
            self.assertNotIn(secret, str(caught.exception))
        self.assertEqual(scenario.matched_count, 0)

    async def test_explicit_api_error_and_empty_success_expected_within_context(self):
        for platform in ("bale", "telegram"):
            scenario = bt.OfflineBotScenario(platform=platform)
            self.assertIs(scenario.expect_response(
                "sendMessage", {"chat_id": 42, "text": "slow"}, status_code=429,
                response={"ok": False, "error_code": 429, "description": "Synthetic rate limit",
                          "parameters": {"retry_after": 2}},
            ), scenario)
            scenario.expect("getUpdates", {"limit": 1}, result=[])
            async with scenario.bot() as bot:
                with self.assertRaises(bt.APIError) as caught:
                    await bot.send_text(42, "slow")
                self.assertEqual((caught.exception.status_code, caught.exception.retry_after), (429, 2))
                self.assertEqual(await bot.get_updates(limit=1), [])
            self.assertEqual(scenario.matched_count, 2)

    async def test_missing_extra_and_caught_mismatch_never_pass_on_normal_exit(self):
        unconsumed = bt.OfflineBotScenario().expect("getMe", {}, result={})
        with self.assertRaisesRegex(AssertionError, r"1 unconsumed"):
            async with unconsumed.bot():
                pass
        self.assertEqual((unconsumed.matched_count, unconsumed.remaining_count), (0, 1))
        extra = bt.OfflineBotScenario()
        with self.assertRaisesRegex(AssertionError, "unexpected extra request"):
            async with extra.bot() as bot:
                await bot.call("getMe")
        self.assertEqual(extra.matched_count, 0)

        scenario = bt.OfflineBotScenario().expect("sendMessage", {"text": "private-expected"},
                                                  result={"private-response": "x"})
        with self.assertRaisesRegex(AssertionError, "parameters differ") as escaped:
            async with scenario.bot() as bot:
                with self.assertRaisesRegex(AssertionError, "parameters differ"):
                    await bot.call("sendMessage", text="private-actual")
                with self.assertRaisesRegex(AssertionError, "parameters differ"):
                    await bot.call("sendMessage", text="private-expected")
        self.assertEqual(scenario.matched_count, 0)
        for marker in ("private-expected", "private-response", "private-actual", "BATOON_OFFLINE_SYNTHETIC"):
            self.assertNotIn(marker, str(escaped.exception))
            self.assertNotIn(marker, repr(scenario))
        self.assertIsNone(escaped.exception.__context__)
        with self.assertRaisesRegex(AssertionError, "parameters differ"):
            scenario.assert_complete()

    async def test_exact_order_compares_numeric_types_and_snapshots_inputs(self):
        nested = {"text": "demo", "order": [1, True, 1.0], "fields": {"z": 2, "a": 3}}
        result = {"value": [5, 6]}
        scenario = bt.OfflineBotScenario().expect("one", nested, result=result).expect("two", {}, result=True)
        nested["order"].clear()
        result["value"].append(7)
        async with scenario.bot() as bot:
            self.assertEqual(await bot.call("one", fields={"a": 3, "z": 2}, order=[1, True, 1.0],
                                            text="demo"), {"value": [5, 6]})
            self.assertIs(await bot.call("two"), True)
        self.assertEqual(scenario.remaining_count, 0)
        for wanted, actual in ((True, 1), (1, 1.0), ([1, 2], [2, 1]), (0.0, -0.0)):
            script = bt.OfflineBotScenario().expect("one", {"value": wanted}, result=True)
            with self.assertRaisesRegex(AssertionError, "parameters differ"):
                async with script.bot() as bot:
                    await bot.call("one", value=actual)
        out_of_order = bt.OfflineBotScenario().expect("one", {}, result=True).expect("two", {}, result=True)
        with self.assertRaisesRegex(AssertionError, "method or destination"):
            async with out_of_order.bot() as bot:
                await bot.call("two")
        self.assertEqual(out_of_order.remaining_count, 2)

    async def test_single_entry_sealed_and_exception_not_masked(self):
        scenario = bt.OfflineBotScenario().expect("getMe", {}, result={})
        original = RuntimeError("Application failed")
        with self.assertRaises(RuntimeError) as caught:
            async with scenario.bot():
                with self.assertRaisesRegex(RuntimeError, "sealed"):
                    scenario.expect("second", {}, result=True)
                raise original
        self.assertIs(caught.exception, original)
        with self.assertRaisesRegex(RuntimeError, "only be entered once"):
            async with scenario.bot():
                pass
        with self.assertRaisesRegex(AssertionError, "unconsumed"):
            scenario.assert_complete()
        empty = bt.OfflineBotScenario()
        async with empty.bot():
            pass
        empty.assert_complete()

    async def test_rejects_non_json_unexpected_origin_and_raw_malformed_json(self):
        # White-box malformed HTTP requests supplement the public native App tests.
        # Bot's actual injected client still routes through MockTransport, even for a wrong host.
        for raw, url, content_type, expected in (
            (b'{"a":1,"a":2}', "", "application/json", "invalid JSON"),
            (b'{"a":NaN}', "", "application/json", "invalid JSON"),
            (b'{"a":1e999}', "", "application/json", "invalid JSON"),
            (b'{"a":"\\ud800"}', "", "application/json", "invalid JSON"),
            (b"[]", "", "application/json", "invalid JSON"),
            (b"\xff", "", "application/json", "invalid JSON"),
            (b"{}", "", "text/plain", "plain JSON"),
            (b"{}", "https://example.invalid/botPRIVATE/one", "application/json", "destination"),
        ):
            scenario = bt.OfflineBotScenario().expect("one", {}, result=True)
            with self.subTest(raw=raw, expected=expected), self.assertRaisesRegex(AssertionError, expected):
                async with scenario.bot() as bot:
                    await bot._http.post(url or f"{bot._api_url}/one", content=raw,
                                         headers={"content-type": content_type})
            self.assertEqual(scenario.matched_count, 0)

    async def test_native_media_get_path_never_falls_back_to_live_network(self):
        scenario = bt.OfflineBotScenario().expect("getFile", {"file_id": "demo"},
                                                  result={"file_path": "demo.bin"})
        # GET is outside this JSON-only harness and must fail, not simulate success.
        from pathlib import Path
        from tempfile import TemporaryDirectory
        with TemporaryDirectory() as directory:
            target = Path(directory) / "demo.bin"
            with self.assertRaisesRegex(AssertionError, "unexpected extra request"):
                async with scenario.bot() as bot:
                    await bot.download_file("demo", target)
            self.assertFalse(target.exists())
        self.assertEqual(scenario.matched_count, 1)

    def test_invalid_fixtures_refuse_adapters_cycles_and_oversize_before_registering(self):
        class Custom(dict):
            def items(self):
                raise AssertionError("Custom adapters must not be consulted")

        cyclic = []
        cyclic.append(cyclic)
        deep = None
        for _ in range(40):
            deep = [deep]
        bad_values = (Custom(), {"a": Custom()}, {1: "x"}, {"a": (1, 2)},
                      {"a": float("nan")}, {"a": "\ud800"}, {"a": cyclic},
                      {"a": deep}, {"a": 2**5000}, {"a": "a" * (1024 * 1024 + 1)})
        script = bt.OfflineBotScenario()
        for bad in bad_values:
            with self.subTest(kind=type(bad).__name__), self.assertRaises((TypeError, ValueError)):
                script.expect("one", {}, result=bad)
            self.assertEqual(script.remaining_count, 0)
        for platform in ("invalid", None, True):
            with self.assertRaises(ValueError):
                bt.OfflineBotScenario(platform=platform)
        for method in ("", "/unsafe", "é", "x"*65):
            with self.assertRaises(ValueError):
                script.expect(method, {}, result=True)
        for status in (True, 199, 600, 200.0):
            with self.assertRaises(ValueError):
                script.expect_response("one", {}, response={}, status_code=status)
        with self.assertRaises(TypeError):
            script.expect_response("one", {}, response=[])
        # Limits use real canonical fixture bytes and leave existing steps intact.
        with patch("batoon.offline_scenario._MAX_TOTAL", 50):
            script.expect("one", {}, result=True)
            with self.assertRaisesRegex(ValueError, "combined"):
                script.expect("two", {}, result="12345678901234567890")
            self.assertEqual(script.remaining_count, 1)
        with patch("batoon.offline_scenario._MAX_STEPS", 1):
            with self.assertRaisesRegex(ValueError, "too many"):
                script.expect("three", {}, result=True)
            self.assertEqual(script.remaining_count, 1)
