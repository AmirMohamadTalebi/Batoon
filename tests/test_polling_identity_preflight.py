"""Deferred offline regression coverage for polling identities and local mention matching."""
import unittest
from unittest.mock import AsyncMock

import httpx

import batoon as bt


def event(index, text):
    return {
        "update_id": index,
        "message": {"message_id": index, "chat": {"id": 8, "type": "private"}, "text": text},
    }


def result(value):
    return httpx.Response(200, json={"ok": True, "result": value})


class PollingIdentityTests(unittest.IsolatedAsyncioTestCase):
    async def test_invalid_identity_stops_before_offset_or_poll_without_echoing_payload(self):
        marker = "SYNTHETIC_PRIVATE_IDENTITY"
        invalid = (
            (None, "getMe"), ([marker], "getMe"),
            ({"id": marker}, "getMe.id"), ({"id": True}, "getMe.id"),
            ({"id": 0}, "getMe.id"), ({"id": -1}, "getMe.id"), ({"id": None}, "getMe.id"),
            ({"is_bot": marker}, "getMe.is_bot"), ({"is_bot": False}, "getMe.is_bot"),
            ({"is_bot": 1}, "getMe.is_bot"), ({"is_bot": None}, "getMe.is_bot"),
            ({"username": [marker]}, "getMe.username"), ({"username": True}, "getMe.username"),
            ({"username": ""}, "getMe.username"), ({"username": "@" + marker}, "getMe.username"),
            ({"username": marker + " "}, "getMe.username"),
            ({"username": marker + "\u200f"}, "getMe.username"),
            ({"username": marker + "/route"}, "getMe.username"),
        )
        for identity, field in invalid:
            with self.subTest(field=field):
                requests = []

                def fake(request):
                    method = request.url.path.rsplit("/", 1)[-1]
                    requests.append(method)
                    if method == "getWebhookInfo":
                        return result({"url": ""})
                    if method == "getMe":
                        return result(identity)
                    self.fail("An invalid identity must not request updates.")

                async with httpx.AsyncClient(transport=httpx.MockTransport(fake)) as http:
                    app = bt.App(bt.Bot("TEST", http_client=http))
                    handler, on_error = AsyncMock(), AsyncMock()
                    store = AsyncMock(spec=bt.OffsetStore)
                    app.command("go")(handler)
                    with self.assertRaises(bt.ResponseError) as caught:
                        await app.start(offset_store=store, on_error=on_error)
                    self.assertIn(field, str(caught.exception))
                    self.assertNotIn(marker, str(caught.exception))
                    self.assertEqual(requests, ["getWebhookInfo", "getMe"])
                    store.load.assert_not_awaited()
                    store.save.assert_not_awaited()
                    handler.assert_not_awaited()
                    on_error.assert_not_awaited()

    async def test_duplicate_bootstrap_json_never_loads_cursor_or_starts_polling(self):
        cases = (
            ("getWebhookInfo", b'{"ok":true,"result":{"url":"https://synthetic-private.invalid","url":""}}',
             ["getWebhookInfo"]),
            ("getMe", b'{"ok":true,"result":{"id":42,"username":"synthetic-private","username":"sample"}}',
             ["getWebhookInfo", "getMe"]),
        )
        for failing, body, expected in cases:
            with self.subTest(method=failing):
                requests = []

                def fake(request):
                    method = request.url.path.rsplit("/", 1)[-1]
                    requests.append(method)
                    if method == failing:
                        return httpx.Response(200, content=body)
                    if method == "getWebhookInfo":
                        return result({"url": ""})
                    self.fail("An ambiguous bootstrap must not request updates or change webhook configuration.")

                async with httpx.AsyncClient(transport=httpx.MockTransport(fake), trust_env=False) as http:
                    app = bt.App(bt.Bot("SYNTHETIC", http_client=http))
                    handler, on_error = AsyncMock(), AsyncMock()
                    store = AsyncMock(spec=bt.OffsetStore)
                    app.command("go")(handler)
                    with self.assertRaisesRegex(bt.ResponseError, "invalid JSON") as caught:
                        await app.start(offset_store=store, on_error=on_error)
                    self.assertNotIn("synthetic-private", str(caught.exception))
                    self.assertIsNone(caught.exception.__context__)
                    self.assertEqual(requests, expected)
                    store.load.assert_not_awaited()
                    store.save.assert_not_awaited()
                    handler.assert_not_awaited()
                    on_error.assert_not_awaited()

    async def test_missing_optional_fields_keep_bare_commands_and_valid_names_allow_mentions(self):
        for identity, mention_matches in (
            ({}, False),
            ({"id": 42, "is_bot": True, "username": None}, False),
            ({"username": "Sample_Bot"}, True),
            ({"id": 42, "is_bot": True, "username": "Sample_Bot", "future_field": []}, True),
        ):
            with self.subTest(mention_matches=mention_matches):
                requests = []

                def fake(request):
                    name = request.url.path.rsplit("/", 1)[-1]
                    requests.append(name)
                    if name == "getWebhookInfo":
                        return result({"url": ""})
                    if name == "getMe":
                        return result(identity)
                    if requests.count("getUpdates") == 1:
                        return result([event(1, "/go"), event(2, "/GO@sAmPlE_bOt"), event(3, "/go@other")])
                    return httpx.Response(429, json={"ok": False})

                async with httpx.AsyncClient(transport=httpx.MockTransport(fake)) as http:
                    app = bt.App(bt.Bot("TEST", http_client=http))
                    command, fallback = AsyncMock(), AsyncMock()
                    app.command("go")(command)
                    app.on_message(fallback)
                    with self.assertRaises(bt.APIError) as caught:
                        await app.start()
                    self.assertEqual(caught.exception.status_code, 429)
                self.assertEqual(requests, ["getWebhookInfo", "getMe", "getUpdates", "getUpdates"])
                self.assertEqual([call.args[0].text for call in command.await_args_list],
                                 ["/go", "/GO@sAmPlE_bOt"] if mention_matches else ["/go"])
                self.assertEqual([call.args[0].text for call in fallback.await_args_list],
                                 ["/go@other"] if mention_matches else ["/GO@sAmPlE_bOt", "/go@other"])

    async def test_offline_dispatch_and_route_description_decline_invalid_mentions_without_io(self):
        class DeceptiveUsername(str):
            def casefold(self):
                raise AssertionError("A username subclass must not control mention matching.")

        bot = AsyncMock(spec=bt.Bot)
        app = bt.App(bot)
        command, fallback = AsyncMock(), AsyncMock()
        app.command("go")(command)
        app.on_message(fallback)
        malformed = (
            (True, "/go@MyBot"),
            (["MyBot"], "/go@MyBot"),
            ("@MyBot", "/go@@MyBot"),
            ("MyBot/route", "/go@MyBot/route"),
            ("MyBot\u200f", "/go@MyBot\u200f"),
            (DeceptiveUsername("MyBot"), "/go@MyBot"),
        )
        for index, (username, text) in enumerate(malformed, 1):
            msg = bt.Message(7, bt.Chat(8), text, {}, bot)
            self.assertIsNone(app.command_route_for(msg, username=username))
            await app.dispatch(event(index, text), username=username)
        command.assert_not_awaited()
        self.assertEqual(fallback.await_count, len(malformed))
        await app.dispatch(event(10, "/go"), username=True)
        await app.dispatch(event(11, "/go@MyBot"), username="mybot")
        self.assertEqual(command.await_count, 2)
        self.assertEqual(bot.mock_calls, [])
