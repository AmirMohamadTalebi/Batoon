"""Deferred offline coverage of Telegram's explicit InaccessibleMessage sentinel."""
import json
import unittest

import httpx

import batoon as bt


class TelegramInaccessibleCallbackTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.posts = []

        def fake_api(request):
            self.posts.append((request.url.host, request.url.path.rsplit("/", 1)[-1],
                               json.loads(request.content)))
            return httpx.Response(200, json={"ok": True, "result": True})

        self.http = httpx.AsyncClient(transport=httpx.MockTransport(fake_api), trust_env=False)
        self.addAsyncCleanup(self.http.aclose)
        self.telegram = bt.Bot("10:TG_SYNTHETIC", http_client=self.http, platform="telegram")
        self.bale = bt.Bot("BALE_SYNTHETIC", http_client=self.http)

    @staticmethod
    def raw_callback(**fields):
        return {"id": "synthetic-query", "data": "select", "from": {"id": 7, "first_name": "Fixture", "is_bot": False},
                "message": {"message_id": 25, "chat": {"id": 42, "type": "private"}, **fields}}

    async def test_explicit_inaccessible_attachment_blocks_bound_actions_not_dispatch_or_answer(self):
        app = bt.App(self.telegram)
        raw = self.raw_callback(date=0)
        seen = []

        @app.callback("select")
        async def handler(query):
            seen.append(query)
            self.assertIsNone(query.message)
            self.assertIsNone(query.chat_id)
            self.assertIsNone(query.message_id)
            self.assertIsNone(query.message_thread_id)
            self.assertFalse(query.is_for_message(25, chat_id=42))
            self.assertEqual(query.sender_id, 7)
            self.assertEqual(query.raw["message"]["date"], 0)
            for operation, args in (
                (query.edit_text, ("changed",)),
                (query.edit_caption, ("changed",)),
                (query.edit_reply_markup, (None,)),
                (query.delete_attached_message, ()),
                (query.pin_attached_message, ()),
                (query.unpin_attached_message, ()),
            ):
                with self.assertRaisesRegex(ValueError, "no valid attached message"):
                    await operation(*args)
            with self.assertRaisesRegex(ValueError, "valid attached Message"):
                app.state_for(query)
            self.assertEqual(self.posts, [])
            self.assertTrue(await query.answer())

        await app.dispatch({"update_id": 1, "callback_query": raw})
        self.assertEqual(len(seen), 1)
        self.assertEqual(self.posts, [
            ("api.telegram.org", "answerCallbackQuery", {"callback_query_id": "synthetic-query"}),
        ])

    def test_inaccessible_does_not_consume_conversation_rate_bucket(self):
        app = bt.App(self.telegram)
        raw = self.raw_callback(date=0)
        q = bt.CallbackQuery.from_dict(self.telegram, raw)
        gate = bt.MessageRateGate(max_events=1, window_seconds=60)
        self.assertEqual(gate.admit_callback(q).status, "no_current_actor")
        update = app.parse_update({"update_id": 1, "callback_query": raw})
        self.assertEqual(update.kind, "callback_query")
        self.assertIsNone(update.context().chat_id)
        self.assertEqual(gate.admit_update(update).status, "no_current_actor")
        with self.assertRaisesRegex(ValueError, "usable conversation identifiers"):
            app.state_for_update(update)
        accessible = bt.CallbackQuery.from_dict(self.telegram, self.raw_callback(date=1))
        self.assertEqual(gate.admit_callback(accessible).status, "permitted")
        self.assertEqual(self.posts, [])

    async def test_unusable_telegram_dates_are_closed_without_losing_callback(self):
        class IntSubtype(int):
            pass

        app = bt.App(self.telegram)
        gate = bt.MessageRateGate(max_events=1, window_seconds=60)
        for fields in ({}, {"date": None}, {"date": 0}, {"date": -1},
                       {"date": False}, {"date": True}, {"date": 0.0},
                       {"date": 1.0}, {"date": "0"}, {"date": "123"},
                       {"date": []}, {"date": {}}, {"date": IntSubtype(1)}):
            with self.subTest(fields=fields):
                query = bt.CallbackQuery.from_dict(self.telegram, self.raw_callback(**fields))
                self.assertIsNone(query.message)
                self.assertFalse(query.is_for_message(25, chat_id=42))
                self.assertEqual(query.sender_id, 7)
                with self.assertRaisesRegex(ValueError, "no valid attached message"):
                    await query.delete_attached_message()
                with self.assertRaisesRegex(ValueError, "valid attached Message"):
                    app.state_for(query)
                self.assertEqual(gate.admit_callback(query).status, "no_current_actor")
        accessible = bt.CallbackQuery.from_dict(self.telegram, self.raw_callback(date=1))
        self.assertEqual(gate.admit_callback(accessible).status, "permitted")
        self.assertEqual(self.posts, [])

    def test_normal_telegram_positive_date_and_bale_legacy_dates_preserved(self):
        for bot, fields in ((self.telegram, {"date": 123}), (self.bale, {}),
                            (self.bale, {"date": 0}), (self.bale, {"date": False}),
                            (self.bale, {"date": "0"})):
            with self.subTest(fields=fields, platform=bot.platform):
                query = bt.CallbackQuery.from_dict(bot, self.raw_callback(**fields))
                self.assertIsInstance(query.message, bt.Message)
                self.assertTrue(query.is_for_message(25, chat_id=42))
        self.assertEqual(self.posts, [])
