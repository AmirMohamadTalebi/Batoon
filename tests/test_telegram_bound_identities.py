"""Deferred offline regressions for ordinary Telegram Message bound addresses."""
import json
import unittest

import httpx

import batoon as bt


class TelegramBoundIdentityTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.posts = []

        def fake_api(request):
            body = json.loads(request.content)
            method = request.url.path.rsplit("/", 1)[-1]
            self.posts.append((request.url.host, method, body))
            result = ({"message_id": 8, "chat": {"id": body["chat_id"], "type": "private"}}
                      if method == "sendMessage" else True)
            return httpx.Response(200, json={"ok": True, "result": result})

        self.http = httpx.AsyncClient(transport=httpx.MockTransport(fake_api), trust_env=False)
        self.addAsyncCleanup(self.http.aclose)
        self.telegram = bt.Bot("10:TG_SYNTHETIC", platform="telegram", http_client=self.http)
        self.bale = bt.Bot("BALE_SYNTHETIC", http_client=self.http)

    def message(self, *, chat=None, mid=7, raw=None, bot=None):
        return bt.Message(mid, bt.Chat(42, "private") if chat is None else chat, None,
                          {} if raw is None else raw, self.telegram if bot is None else bot)

    async def test_invalid_or_contradictory_chat_fails_before_any_bound_action(self):
        for message in (
            self.message(chat=bt.Chat(0)), self.message(chat=bt.Chat(2**52)),
            self.message(chat=bt.Chat(-(2**52))), self.message(chat=bt.Chat(True)),
            self.message(raw={"chat": {"id": 43, "type": "private"}}),
            self.message(raw={"chat": {"id": 42, "type": "group"}}),
            self.message(raw={"chat": {"id": 42}}),
            self.message(raw={"chat": {"id": 42, "type": "unknown"}}),
            self.message(raw={"chat": {"id": True, "type": "private"}}),
            self.message(raw={"chat": None}),
        ):
            for operation, args in ((message.answer, ("x",)), (message.typing, ()),
                                    (message.reply, ("x",)), (message.delete, ())):
                with self.subTest(operation=operation.__name__), self.assertRaises((ValueError, TypeError)):
                    await operation(*args)
        self.assertEqual(self.posts, [])

    async def test_message_bound_actions_reject_invalid_or_conflicting_id(self):
        for message in (
            self.message(mid=0), self.message(mid=-1), self.message(mid=2**63),
            self.message(mid=True), self.message(raw={"message_id": 8}),
            self.message(raw={"message_id": None}), self.message(raw={"message_id": True}),
        ):
            for operation, args in ((message.reply, ("x",)), (message.delete, ()),
                                    (message.pin, ()), (message.forward_to, (43,))):
                with self.subTest(operation=operation.__name__), self.assertRaises((ValueError, TypeError)):
                    await operation(*args)
        self.assertEqual(self.posts, [])
        # A chat-only action does not need an existing message address.
        scheduled = self.message(mid=0, raw={"message_id": 0, "chat": {"id": 42, "type": "private"}})
        await scheduled.answer("x")
        self.assertIs(await scheduled.typing(), True)
        self.assertEqual([method for _, method, _ in self.posts], ["sendMessage", "sendChatAction"])

    async def test_native_partial_typed_and_bale_legacy_stay_usable(self):
        partial = self.message(chat=bt.Chat(42), raw={})
        self.assertIs(await partial.delete(), True)
        valid = self.message(raw={"message_id": 7, "chat": {"id": 42, "type": "private"}})
        self.assertIs(await valid.delete(), True)
        # Bale historically accepts the typed address without inspecting raw identities.
        bale = self.message(chat=bt.Chat(42), mid=0, raw={"message_id": 99, "chat": {"id": 43}},
                            bot=self.bale)
        self.assertIs(await bale.delete(), True)
        self.assertEqual(self.posts, [
            ("api.telegram.org", "deleteMessage", {"chat_id": 42, "message_id": 7}),
            ("api.telegram.org", "deleteMessage", {"chat_id": 42, "message_id": 7}),
            ("tapi.bale.ai", "deleteMessage", {"chat_id": 42, "message_id": 0}),
        ])
