"""Synthetic/deferred checks for safe token paths and typed response envelopes."""
import json
import os
import unittest
from unittest.mock import patch
from urllib.parse import quote

import httpx

import batoon as bt


class TypedTokenAndEnvelopeTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.calls = []
        self.reply = lambda request: httpx.Response(200, json={"ok": True, "result": {"id": 17}})

        def respond(request):
            self.calls.append(request.url.raw_path)
            return self.reply(request)

        self.http = httpx.AsyncClient(transport=httpx.MockTransport(respond), follow_redirects=True,
                                      trust_env=False)
        self.addAsyncCleanup(self.http.aclose)

    def test_bad_tokens_fail_before_client_creation_or_url_use_without_echo(self):
        bad = ((7, TypeError), (b"private-test-token", TypeError), ("  ", ValueError),
               ("https://example.invalid/private-test-token", ValueError),
               ("private-test-token?#fragment", ValueError), ("private-test-token\ud800", ValueError),
               ("private-test-token internal", ValueError), ("private-test-token\x00", ValueError))
        with patch("batoon.client.httpx.AsyncClient") as factory:
            for token, failure in bad:
                with self.subTest(failure=failure), self.assertRaises(failure) as raised:
                    bt.Bot(token)
                self.assertNotIn("private-test-token", str(raised.exception))
                self.assertIsNone(raised.exception.__context__)
            with patch.dict(os.environ, {"SUPPORT_BOT_TOKEN": "https://example.invalid/private-test-token"}):
                with self.assertRaises(ValueError) as raised:
                    bt.Bot.from_env("SUPPORT_BOT_TOKEN")
                self.assertNotIn("private-test-token", str(raised.exception))
                self.assertNotIn("SUPPORT_BOT_TOKEN", str(raised.exception))
        factory.assert_not_called()
        self.assertEqual(self.calls, [])

    async def test_sync_httpx_client_and_unconstructed_classes_are_rejected_at_setup(self):
        class SyncSubclass(httpx.Client):
            pass

        class AsyncSubclass(httpx.AsyncClient):
            pass

        token = "synthetic-private-token"
        with httpx.Client(transport=httpx.MockTransport(
            lambda request: self.fail("Setup must not contact the network.")
        )) as sync_client, patch.object(sync_client, "post") as post:
            for client in (sync_client, httpx.Client, SyncSubclass, httpx.AsyncClient, AsyncSubclass):
                with self.subTest(client_type=type(client)), self.assertRaisesRegex(
                    TypeError, "httpx.AsyncClient instance"
                ) as caught:
                    bt.Bot(token, http_client=client)
                self.assertNotIn(token, str(caught.exception))
                self.assertIsNone(caught.exception.__context__)
            post.assert_not_called()
        self.assertEqual(self.calls, [])

        # Existing injectable async HTTPX clients remain usable.
        self.reply = lambda request: httpx.Response(200, json={
            "ok": True, "result": {"id": 17, "is_bot": True, "first_name": "نام"},
        })
        bot = bt.Bot(token, http_client=self.http)
        profile = await bot.get_me_user()
        self.assertEqual(profile.id, 17)
        self.assertEqual(len(self.calls), 1)

    async def test_trimmed_legacy_style_tokens_and_non_ascii_token_values_stay_in_one_path(self):
        for token in ("123:legacy_ABC-9", "opaqué%+value"):
            self.assertEqual(await bt.Bot(f" \t{token}\n", http_client=self.http).get_me(), {"id": 17})
        self.assertEqual(self.calls, [b"/bot123:legacy_ABC-9/getMe", b"/botopaqu%C3%A9%25%2Bvalue/getMe"])

    async def test_legacy_api_error_preserves_other_text_but_hides_url_escaped_credentials(self):
        token = "123:synthetic-é"
        percent_upper = quote(token, safe="")
        percent_mixed = percent_upper.replace("%3A", "%3a").replace("%C3", "%c3")
        self.reply = lambda request: httpx.Response(429, json={"ok": False, "error_code": 429,
            "description": f"private {token} and {percent_upper} and {percent_mixed}; unrelated %2f",
            "parameters": {"retry_after": 4}})
        with self.assertRaises(bt.APIError) as raised:
            await bt.Bot(token, http_client=self.http).get_me()
        error = raised.exception
        self.assertEqual((error.status_code, error.error_code, error.retry_after), (429, 429, 4))
        self.assertEqual(error.description, "private [redacted] and [redacted] and [redacted]; unrelated %2f")

    async def test_typed_profile_refuses_redirect_while_legacy_get_me_still_honors_it(self):
        self.reply = lambda request: (httpx.Response(307, headers={"Location": "/mock-final"})
            if request.url.path.endswith("/getMe") else httpx.Response(
                200, json={"ok": True, "result": {"id": 17}}))
        bot = bt.Bot("synthetic-typed-token", http_client=self.http)
        with self.assertRaisesRegex(bt.ResponseError, "307"):
            await bot.get_me_user()
        self.assertEqual(await bot.get_me(), {"id": 17})
        self.assertEqual(self.calls, [b"/botsynthetic-typed-token/getMe", b"/botsynthetic-typed-token/getMe",
                                      b"/mock-final"])

    async def test_all_getupdates_calls_reject_repeated_json_fields_without_exposing_body(self):
        shared = b'{"ok":true,"result":[{"update_id":17,"update_id":18,"synthetic-private":"marker"}]}'
        self.reply = lambda request: httpx.Response(200, content=shared)
        bot = bt.Bot("synthetic-typed-token", http_client=self.http)
        for request in (bot.get_updates, lambda: bot.call("getUpdates"), lambda: bot.call("GetUpdates")):
            with self.assertRaisesRegex(bt.ResponseError, "invalid JSON") as raised:
                await request()
            self.assertIsNone(raised.exception.__context__)
            self.assertNotIn("synthetic-private", str(raised.exception))
        self.assertEqual(len(self.calls), 3)

    async def test_ambiguous_rate_limit_json_keeps_http_status_but_not_retry_hint(self):
        payload = (b'{"ok":false,"error_code":429,"description":"synthetic-private",'
                   b'"parameters":{"retry_after":1,"retry_after":5}}')
        self.reply = lambda request: httpx.Response(429, content=payload)
        bot = bt.Bot("synthetic-typed-token", http_client=self.http)
        for request in (bot.get_updates, lambda: bot.call("getUpdates")):
            with self.assertRaises(bt.APIError) as raised:
                await request()
            error = raised.exception
            self.assertEqual(error.status_code, 429)
            self.assertIsNone(error.error_code)
            self.assertIsNone(error.retry_after)
            self.assertIsNone(error.__context__)
            self.assertNotIn("synthetic-private", str(error))
        self.assertEqual(len(self.calls), 2)

    async def test_typed_profile_and_file_require_usable_unicode_but_keep_opaque_raw_metadata(self):
        bot = bt.Bot("synthetic-typed-token", http_client=self.http)
        for field in ("first_name", "username"):
            profile = {"id": 17, "first_name": "نام", "is_bot": True, field: "synthetic-private\ud800"}
            self.reply = lambda request: httpx.Response(200, content=json.dumps({"ok": True, "result": profile}))
            with self.assertRaises(bt.ResponseError) as malformed:
                await bot.get_me_user()
            self.assertNotIn("synthetic-private", str(malformed.exception))
            self.assertEqual(await bot.get_me(), profile)
        file = {"file_id": "opaque-file", "file_unique_id": "unique-file", "file_path": "opaque\ud800"}
        self.reply = lambda request: httpx.Response(200, content=json.dumps({"ok": True, "result": file}))
        info = await bot.get_file("opaque-file")
        self.assertIsNone(info.file_path)
        self.assertEqual(info.raw, file)
        for field in ("file_id", "file_unique_id"):
            broken = {**file, field: "synthetic-private\ud800"}
            self.reply = lambda request: httpx.Response(200, content=json.dumps({"ok": True, "result": broken}))
            with self.assertRaisesRegex(bt.ResponseError, "required file identifiers") as malformed:
                await bot.get_file("opaque-file")
            self.assertNotIn("synthetic-private", str(malformed.exception))

    async def test_reusable_returned_file_id_cannot_be_an_upload_placeholder_or_url(self):
        bot = bt.Bot("synthetic-typed-token", http_client=self.http)
        for value in ("attach://synthetic-private-upload", "  ATTACH://synthetic-private-upload",
                      "https://example.invalid/synthetic-private-upload", "  HTTP://example.invalid/synthetic-private-upload"):
            broken = {"file_id": value, "file_unique_id": "opaque-unique"}
            self.reply = lambda request: httpx.Response(200, json={"ok": True, "result": broken})
            with self.assertRaisesRegex(bt.ResponseError, "required file identifiers") as caught:
                await bot.get_file("original-reference")
            self.assertNotIn("synthetic-private-upload", str(caught.exception))
            self.assertIsNone(caught.exception.__context__)
            self.assertEqual(await bot.call("getFile", file_id="original-reference"), broken)
        # Unique ID is opaque and not passed as a reusable file ID.
        valid = {"file_id": "returned-opaque", "file_unique_id": "attach://opaque-unique"}
        self.reply = lambda request: httpx.Response(200, json={"ok": True, "result": valid})
        info = await bot.get_file("original-reference")
        self.assertEqual((info.file_id, info.file_unique_id), ("returned-opaque", "attach://opaque-unique"))
        self.assertEqual(info.raw, valid)

    async def test_typed_nested_json_preflight_does_not_expose_encoder_context(self):
        bot = bt.Bot("synthetic-typed-token", http_client=self.http)
        phone = "+0012345"
        circular = []
        circular.append(circular)
        for value, error in (("synthetic-private\ud800", ValueError), (float("nan"), ValueError),
                             (circular, ValueError), (object(), TypeError)):
            with self.subTest(error=error.__name__), self.assertRaisesRegex(error, "valid UTF-8 JSON") as bad:
                await bot.send_contact(17, phone, "نام آزمایشی", reply_markup={"keyboard": [[value]]})
            self.assertIsNone(bad.exception.__context__)
            self.assertFalse(hasattr(bad.exception, "object"))
            self.assertNotIn(phone, str(bad.exception))
            self.assertNotIn("synthetic-private", str(bad.exception))
        self.assertEqual(self.calls, [])
