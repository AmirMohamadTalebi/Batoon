"""Deferred offline regression for ambiguous Telegram callback targets."""
import json
import unittest

import batoon as bt
import httpx
from test_offline_network import block_external_network


class TelegramAmbiguousCallbackTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.enterContext(block_external_network())
        self.posts = []

        def fake_api(request):
            self.posts.append((request.url.host, request.url.path.rsplit("/", 1)[-1],
                               json.loads(request.content)))
            return httpx.Response(200, json={"ok": True, "result": True})

        http = httpx.AsyncClient(transport=httpx.MockTransport(fake_api), trust_env=False)
        self.addAsyncCleanup(http.aclose)
        self.telegram = bt.Bot("10:TG_SYNTHETIC", platform="telegram", http_client=http)
        self.bale = bt.Bot("BALE_SYNTHETIC", http_client=http)

    @staticmethod
    def raw(**fields):
        return {"id": "test", "data": "select", "from": {"id": 7, "first_name": "Fixture", "is_bot": False},
                "message": {"message_id": 12, "date": 123, "chat": {"id": 42, "type": "private"}}, **fields}

    async def test_native_both_targets_fail_closed_but_dispatch_and_answer_preserved(self):
        app = bt.App(self.telegram)
        gate = bt.MessageRateGate(max_events=1, window_seconds=60)
        seen = []

        @app.callback("select")
        async def handler(query):
            seen.append(query.raw)
            self.assertIsNone(query.message)
            self.assertIsNone(query.chat_id)
            self.assertIsNone(query.message_id)
            self.assertFalse(query.is_for_message(12, chat_id=42))
            for method, args in ((query.edit_text, ("new",)), (query.edit_caption, ("new",)),
                                 (query.delete_attached_message, ()), (query.pin_attached_message, ()),
                                 (query.unpin_attached_message, ())):
                with self.assertRaisesRegex(ValueError, "no valid attached message"):
                    await method(*args)
            with self.assertRaisesRegex(ValueError, "valid attached Message"):
                app.state_for(query)
            self.assertEqual(gate.admit_callback(query).status, "no_current_actor")
            self.assertTrue(await query.answer())

        for index, value in enumerate(("synthetic-inline", "", None, 7, True, [], {}), 1):
            raw = self.raw(inline_message_id=value)
            await app.dispatch({"update_id": index, "callback_query": raw})
            self.assertIs(seen[-1], raw)
        self.assertEqual([method for _, method, _ in self.posts], ["answerCallbackQuery"] * 7)
        ordinary = bt.CallbackQuery.from_dict(self.telegram, self.raw())
        self.assertEqual(ordinary.chat_id, 42)
        self.assertEqual(gate.admit_callback(ordinary).status, "permitted")

    async def test_bale_legacy_ignores_inline_metadata(self):
        query = bt.CallbackQuery.from_dict(self.bale, self.raw(inline_message_id=None))
        self.assertEqual(query.chat_id, 42)
        self.assertTrue(await query.delete_attached_message())
        self.assertEqual(self.posts, [("tapi.bale.ai", "deleteMessage", {"chat_id": 42, "message_id": 12})])
