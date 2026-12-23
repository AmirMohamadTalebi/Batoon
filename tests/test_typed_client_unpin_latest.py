"""Synthetic transport contracts for one-pin selection and related typed changes."""
import json
import unittest

import httpx

import batoon as bt


class LatestPinTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.calls = []
        self.response = {"ok": True, "result": True}
        self.status = 200
        self.headers = {}

        def respond(request):
            operation = request.url.path.rsplit("/", 1)[-1]
            self.calls.append((operation, json.loads(request.content), request.url.host))
            return httpx.Response(self.status, json=self.response, headers=self.headers)

        self.http = httpx.AsyncClient(transport=httpx.MockTransport(respond), follow_redirects=True,
                                      trust_env=False)
        self.addAsyncCleanup(self.http.aclose)
        self.bot = bt.Bot("synthetic-latest-pin-token", http_client=self.http)

    async def test_exact_latest_and_all_are_three_explicit_mutations(self):
        self.assertIs(await self.bot.unpin_chat_message(-42, 18), True)
        self.assertIs(await self.bot.unpin_latest_chat_message("@example"), True)
        self.assertIs(await self.bot.unpin_all_chat_messages(-42), True)
        self.assertEqual(self.calls, [
            ("unpinChatMessage", {"chat_id": -42, "message_id": 18}, "tapi.bale.ai"),
            ("unpinChatMessage", {"chat_id": "@example"}, "tapi.bale.ai"),
            ("unpinAllChatMessages", {"chat_id": -42}, "tapi.bale.ai"),
        ])

    async def test_missing_specific_id_is_not_interpreted_as_unpinning_latest(self):
        with self.assertRaises(TypeError):
            await self.bot.unpin_chat_message(-42)
        for message_id in (None, True, "18"):
            with self.subTest(message_id=message_id), self.assertRaises(TypeError):
                await self.bot.unpin_chat_message(-42, message_id)
        for bad, kind in ((False, TypeError), (" ", ValueError), ("\ud800", ValueError)):
            with self.subTest(kind=kind), self.assertRaises(kind):
                await self.bot.unpin_latest_chat_message(bad)
        self.assertEqual(self.calls, [])

    async def test_result_false_and_protocol_errors_are_not_retried_or_converted(self):
        self.response["result"] = False
        self.assertIs(await self.bot.unpin_latest_chat_message(-42), False)
        self.response["result"] = 1
        with self.assertRaisesRegex(bt.ResponseError, "unpinChatMessage"):
            await self.bot.unpin_latest_chat_message(-42)
        self.assertEqual(self.calls, [("unpinChatMessage", {"chat_id": -42}, "tapi.bale.ai")] * 2)

    async def test_explicit_chat_changes_refuse_redirect_without_replay(self):
        self.status = 307
        self.headers = {"Location": "https://redirect.invalid/elsewhere"}
        changes = (
            (self.bot.unpin_latest_chat_message, (-42,)),
            (self.bot.leave_chat, (-42,)),
            (self.bot.copy_message, (42, -42, 4)),
            (self.bot.forward_message, (42, -42, 4)),
            (self.bot.create_chat_invite_link, (-42,)),
            (self.bot.revoke_chat_invite_link, (-42, "synthetic-invite")),
            (self.bot.export_chat_invite_link, (-42,)),
        )
        for method, args in changes:
            with self.subTest(method=method.__name__), self.assertRaisesRegex(bt.ResponseError, "307"):
                await method(*args)
        self.assertEqual(len(self.calls), len(changes))
        self.assertTrue(all(host == "tapi.bale.ai" for _, _, host in self.calls))

    async def test_forward_response_must_identify_the_requested_numeric_destination(self):
        self.response["result"] = {"message_id": 4, "chat": {"id": 17}}
        with self.assertRaisesRegex(bt.ResponseError, "requested destination"):
            await self.bot.forward_message(42, -42, 9)
        self.assertEqual(self.calls, [
            ("forwardMessage", {"chat_id": 42, "from_chat_id": -42, "message_id": 9}, "tapi.bale.ai"),
        ])
        # A channel handle is intentionally not coerced or compared to the numeric response ID.
        self.assertEqual((await self.bot.forward_message("@example", -42, 9)).chat.id, 17)

    async def test_unencodable_stored_invite_fails_without_request(self):
        with self.assertRaisesRegex(ValueError, "invite_link") as raised:
            await self.bot.revoke_chat_invite_link(-42, "synthetic-private\ud800")
        self.assertNotIn("synthetic-private", str(raised.exception))
        self.assertEqual(self.calls, [])
