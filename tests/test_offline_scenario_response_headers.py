"""Bounded synthetic Retry-After headers; exact existing offline request matching."""
import unittest
from unittest.mock import patch

import batoon as bt
from test_offline_network import block_external_network


class OfflineScenarioResponseHeadersTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(block_external_network())

    async def test_native_429_503_diagnostics_both_providers_no_replay(self):
        options = (
            ((("Retry-After", " 00017\t"),), 17),
            ((("rEtRy-AfTeR", "17"), ("Retry-After", "17")), None),
            ((("Retry-After", "0"),), None),
            ((("Retry-After", "Thu, 31 Dec 2026 23:59:59 GMT"),), None),
            ((("Retry-After", "17,17"),), None),
            ((("Retry-After", "10000000000"),), None),
            ((("Retry-After", ""),), None),
            ((), None),
        )
        for platform in ("bale", "telegram"):
            for status in (429, 503):
                script = bt.OfflineBotScenario(platform=platform)
                for headers, expected in options:
                    script.expect_response("getMe", {}, status_code=status, headers=headers,
                        response={"ok": False, "error_code": 429, "parameters": {"retry_after": 7}})
                script.expect("getUpdates", {"limit": 1}, result=[])
                async with script.bot() as bot:
                    for index, (_, expected) in enumerate(options, 1):
                        with self.assertRaises(bt.APIError) as caught:
                            await bot.get_me_user()
                        self.assertEqual(caught.exception.http_retry_after_seconds, expected)
                        self.assertEqual(caught.exception.retry_after, 7)
                        self.assertEqual(caught.exception.status_code, status)
                        self.assertEqual(script.matched_count, index)
                    self.assertEqual(await bot.get_updates(limit=1), [])
                self.assertEqual(script.remaining_count, 0)

    async def test_header_order_case_and_duplicate_exact_response_no_status_semantics_change(self):
        for platform in ("bale", "telegram"):
            headers = (("Retry-After", "17"), ("rEtRy-AfTeR", "31"))
            body = {"ok": False, "error_code": 429}
            script = bt.OfflineBotScenario(platform=platform)
            self.assertIs(script.expect_response("getMe", {}, status_code=503,
                                                headers=headers, response=body), script)
            body["ok"] = True
            script.expect_response("getMe", {}, headers=(("Retry-After", "19"),),
                                   response={"ok": False, "error_code": 429})
            script.expect_response("getMe", {}, headers=(("Retry-After", "9"),), status_code=429,
                                   response={"ok": False, "error_code": 429})
            script.expect_response("getMe", {}, headers=(("Retry-After", "19"),), response={
                "ok": True, "result": {"id": 42, "is_bot": True, "first_name": "Fixture"},
            })
            captured = []
            original = script._respond

            def respond(request):
                response = original(request)
                captured.append((response.status_code, response.headers.raw))
                return response

            with patch.object(script, "_respond", respond):
                async with script.bot() as bot:
                    for method in (bot.get_me_user, bot.get_me_user, bot.get_me):
                        with self.assertRaises(bt.APIError) as caught:
                            await method()
                        self.assertIsNone(caught.exception.http_retry_after_seconds)
                    self.assertEqual((await bot.get_me_user()).id, 42)
            self.assertEqual(script.matched_count, 4)
            self.assertEqual(captured[0][0], 503)
            self.assertEqual([pair for pair in captured[0][1] if pair[0].lower() == b"retry-after"],
                             [(b"Retry-After", b"17"), (b"rEtRy-AfTeR", b"31")])
            for _, raw in captured:
                self.assertIn((b"content-type", b"application/json"), raw)

    def test_invalid_header_specs_and_bounds_leave_existing_steps_unchanged(self):
        class Text(str):
            def lower(self):
                raise AssertionError("Non-native string adapter")

        class Pairs(tuple):
            def __iter__(self):
                raise AssertionError("Non-native tuple adapter")

        script = bt.OfflineBotScenario().expect("one", {}, result=True)
        bad = (None, [], {"Retry-After": "17"}, Pairs(), ("Retry-After", "17"),
               (("Retry-After",),), (Pairs(("Retry-After", "17")),),
               ((Text("Retry-After"), "17"),), (("Retry-After", Text("17")),),
               ((True, "17"),), (("Retry-After", 17),),
               (("PRIVATE-UNKNOWN", "17"),), (("Content-Type", "application/xml"),),
               (("Content-Length", "999"),), (("Content-Encoding", "gzip"),),
               (("Transfer-Encoding", "chunked"),), (("Location", "https://private.invalid"),),
               (("Set-Cookie", "PRIVATE_COOKIE"),), (("Retry-After\r\n", "17"),),
               (("Retry-After", "PRIVATE\nX"),), (("Retry-After", "\r"),),
               (("Retry-After", "\x00"),), (("Retry-After", "\x7f"),),
               (("Retry-After", "۱۷"),), (("Retry-After", "9" * 4097),),
               tuple(("Retry-After", "1") for _ in range(17)),
               tuple(("Retry-After", "1" * 4096) for _ in range(4)))
        for headers in bad:
            with self.subTest(value_type=type(headers).__name__), self.assertRaises((TypeError, ValueError)) as caught:
                script.expect_response("getMe", {}, response={}, headers=headers)
            self.assertNotIn("PRIVATE", str(caught.exception))
            self.assertEqual(script.remaining_count, 1)
        # Value length and total fixture budget are independent.
        valid = bt.OfflineBotScenario()
        with patch("batoon.offline_scenario._MAX_TOTAL", 18):
            valid.expect_response("getMe", {}, response={}, headers=(("Retry-After", "1"),))
            with self.assertRaisesRegex(ValueError, "combined"):
                valid.expect_response("getMe", {}, response={})
        self.assertEqual(valid.remaining_count, 1)
        boundary = bt.OfflineBotScenario()
        boundary.expect_response("getMe", {}, response={}, headers=(("Retry-After", "1" * 4096),))
        boundary.expect_response("getMe", {}, response={}, headers=tuple(("Retry-After", "1") for _ in range(16)))
        self.assertEqual(boundary.remaining_count, 2)

    async def test_exact_matching_sticky_and_sealed_for_header_steps(self):
        for platform in ("bale", "telegram"):
            def script():
                return bt.OfflineBotScenario(platform=platform).expect_response(
                    "sendMessage", {"chat_id": 42, "text": "expected"}, status_code=429,
                    response={"ok": False, "error_code": 429}, headers=(("Retry-After", "7"),))
            missing = script()
            with self.assertRaisesRegex(AssertionError, "1 unconsumed"):
                async with missing.bot():
                    pass
            wrong = script()
            with self.assertRaisesRegex(AssertionError, "parameters differ"):
                async with wrong.bot() as bot:
                    with self.assertRaisesRegex(AssertionError, "parameters differ"):
                        await bot.send_text(42, "wrong")
                    with self.assertRaisesRegex(AssertionError, "parameters differ"):
                        await bot.send_text(42, "expected")
            self.assertEqual(wrong.matched_count, 0)
            extra = script()
            with self.assertRaisesRegex(AssertionError, "unexpected extra"):
                async with extra.bot() as bot:
                    with self.assertRaisesRegex(RuntimeError, "sealed"):
                        extra.expect_response("getMe", {}, response={}, headers=(("Retry-After", "1"),))
                    with self.assertRaises(bt.APIError) as caught:
                        await bot.send_text(42, "expected")
                    # Existing native Telegram send_text is private; Bale retains its
                    # raw send_message seam, so its HTTP diagnostic stays unknown.
                    self.assertEqual(caught.exception.http_retry_after_seconds,
                                     7 if platform == "telegram" else None)
                    await bot.send_text(42, "expected")
            self.assertEqual(extra.matched_count, 1)
