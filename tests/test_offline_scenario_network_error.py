"""Scripted transport failures preserve all normal offline matching rules."""
import unittest
from unittest.mock import patch

import batoon as bt
import httpx
from test_offline_network import block_external_network


class OfflineScenarioNetworkErrorTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(block_external_network())

    async def test_each_fixed_failure_consumes_one_and_native_error_is_redacted(self):
        for platform in ("bale", "telegram"):
            for kind, raw_type in (
                ("read", httpx.ReadError), ("connect", httpx.ConnectError),
                ("timeout", httpx.ReadTimeout),
            ):
                with self.subTest(platform=platform, kind=kind):
                    body = {"chat_id": 42, "text": "SYNTHETIC_PRIVATE_TEXT"}
                    script = bt.OfflineBotScenario(platform=platform)
                    self.assertIs(script.expect_network_error("sendMessage", body, kind=kind), script)
                    script.expect("getUpdates", {"limit": 1}, result=[])
                    body["text"] = "mutated"
                    # Capture the exact raised transport type before Bot classifies it.
                    original = script._respond
                    observed = []

                    def respond(request):
                        try:
                            return original(request)
                        except httpx.RequestError as error:
                            observed.append(type(error))
                            self.assertNotIn("SYNTHETIC_PRIVATE_TEXT", str(error))
                            raise

                    with patch.object(script, "_respond", respond):
                        async with script.bot() as bot:
                            with self.assertRaises(bt.NetworkError) as caught:
                                await bot.send_text(42, "SYNTHETIC_PRIVATE_TEXT")
                            self.assertEqual((script.matched_count, script.remaining_count), (1, 1))
                            self.assertEqual(observed, [raw_type])
                            self.assertIsNone(caught.exception.__cause__)
                            self.assertIsNone(caught.exception.__context__)
                            self.assertNotIn("SYNTHETIC_PRIVATE_TEXT", repr(caught.exception))
                            self.assertEqual(await bot.get_updates(limit=1), [])
                    self.assertEqual((script.matched_count, script.remaining_count), (2, 0))

    async def test_real_partial_text_batch_loss_never_replays(self):
        for platform in ("bale", "telegram"):
            quote = ({"reply_parameters": {"message_id": 8}} if platform == "telegram"
                     else {"reply_to_message_id": 8})
            common = {"chat_id": -42, "message_thread_id": 3, **quote}
            script = bt.OfflineBotScenario(platform=platform)
            script.expect("sendMessage", {**common, "text": "a"}, result={
                "message_id": 51, "date": 1, "chat": {"id": -42, "type": "group"},
            }).expect_network_error("sendMessage", {**common, "text": "b"})
            async with script.bot() as bot:
                handle = bt.MessageHandle(bot, chat_id=-42, message_id=8, thread_id=3)
                batch = handle.prepare_reply_text_batch("abc", max_chars=1)
                with self.assertRaises(bt.NetworkError):
                    await batch.send()
                self.assertEqual((batch.phase, batch.attempted_count), ("uncertain", 2))
                self.assertEqual(tuple(h.message_id for h in batch.completed_handles), (51,))
                self.assertEqual(script.matched_count, 2)
                with self.assertRaises(RuntimeError):
                    await batch.send()
            self.assertEqual(script.remaining_count, 0)

    async def test_missing_wrong_extra_and_sealed_failure_expectations(self):
        for platform in ("bale", "telegram"):
            missing = bt.OfflineBotScenario(platform=platform).expect_network_error("getMe", {})
            with self.assertRaisesRegex(AssertionError, "1 unconsumed"):
                async with missing.bot():
                    pass
            self.assertEqual(missing.matched_count, 0)

            wrong = bt.OfflineBotScenario(platform=platform).expect_network_error(
                "sendMessage", {"chat_id": 42, "text": "expected"},
            )
            with self.assertRaisesRegex(AssertionError, "parameters differ"):
                async with wrong.bot() as bot:
                    with self.assertRaisesRegex(AssertionError, "parameters differ"):
                        await bot.send_text(42, "wrong")
                    # Sticky mismatch cannot turn into a simulated network error.
                    with self.assertRaisesRegex(AssertionError, "parameters differ"):
                        await bot.send_text(42, "expected")
            self.assertEqual(wrong.matched_count, 0)

            extra = bt.OfflineBotScenario(platform=platform).expect_network_error("getMe", {})
            with self.assertRaisesRegex(AssertionError, "unexpected extra request"):
                async with extra.bot() as bot:
                    with self.assertRaisesRegex(RuntimeError, "sealed"):
                        extra.expect_network_error("getMe", {})
                    with self.assertRaises(bt.NetworkError):
                        await bot.get_me()
                    with self.assertRaisesRegex(AssertionError, "unexpected extra request"):
                        await bot.get_me()
            self.assertEqual(extra.matched_count, 1)

            escaping = bt.OfflineBotScenario(platform=platform).expect_network_error("getMe", {})
            escaping.expect("getUpdates", {"limit": 1}, result=[])
            with self.assertRaises(bt.NetworkError):
                async with escaping.bot() as bot:
                    await bot.get_me()
            self.assertEqual(escaping.remaining_count, 1)
            with self.assertRaisesRegex(AssertionError, "unconsumed"):
                escaping.assert_complete()

    def test_fixture_invalid_inputs_and_limits_leave_prior_steps_unchanged(self):
        class Kind(str):
            def __eq__(self, other):
                raise AssertionError("Adapter comparison must not run")

        class Params(dict):
            def items(self):
                raise AssertionError("Adapter must not be consulted")

        script = bt.OfflineBotScenario().expect_network_error("getMe", {})
        for kind in (None, 1, True, "PRIVATE_UNKNOWN", Kind("read"), httpx.ReadError("private")):
            with self.subTest(kind=type(kind).__name__), self.assertRaisesRegex(ValueError, "kind must be") as caught:
                script.expect_network_error("getMe", {}, kind=kind)
            self.assertNotIn("PRIVATE_UNKNOWN", str(caught.exception))
        for method in ("", "/bad", "é", "x"*65, True, Kind("getMe")):
            with self.assertRaises(ValueError):
                script.expect_network_error(method, {})
        for params in ([], Params(), {"a": Params()}, {"a": "\ud800"}, {"a": float("nan")}):
            with self.assertRaises((ValueError, TypeError)):
                script.expect_network_error("getMe", params)
        self.assertEqual(script.remaining_count, 1)
        with patch("batoon.offline_scenario._MAX_TOTAL", 4):
            script.expect_network_error("getMe", {})
            with self.assertRaisesRegex(ValueError, "combined"):
                script.expect_network_error("getMe", {})
        with patch("batoon.offline_scenario._MAX_STEPS", 2):
            with self.assertRaisesRegex(ValueError, "too many"):
                script.expect_network_error("getMe", {})
        self.assertEqual(script.remaining_count, 2)
