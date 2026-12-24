"""Deferred checks for explicit reported topic contradictions on message edits."""
import json
import unittest

import httpx

import batoon as bt
from test_offline_network import block_external_network


_UNSET = object()
_MARKER = "synthetic-private-topic"
_OLD = {"inline_keyboard": [[{"text": "old", "callback_data": "old"}]]}
_NEW = {"inline_keyboard": [[{"text": "new", "callback_data": "new"}]]}


class EditTopicReceiptTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.enterContext(block_external_network())
        self.calls = []
        self.result = True
        self.before_return = None

        async def handler(request):
            self.calls.append((request.url.path.rsplit("/", 1)[-1], json.loads(await request.aread())))
            if self.before_return is not None:
                self.before_return()
            return httpx.Response(200, json={"ok": True, "result": self.result})

        http = httpx.AsyncClient(transport=httpx.MockTransport(handler), trust_env=False)
        self.addAsyncCleanup(http.aclose)
        self.bot = bt.Bot("SYNTHETIC_EDIT_TOPIC", http_client=http)

    def message(self, original_topic=3):
        raw = {"message_id": 10, "chat": {"id": 42}, "reply_markup": _OLD}
        if original_topic is not _UNSET:
            raw["message_thread_id"] = original_topic
        return bt.Message.from_dict(self.bot, raw)

    def action(self, message, method, *, callback=False):
        target = bt.CallbackQuery.from_dict(self.bot, {"id": "synthetic", "message": message.raw}) if callback else message
        if method == "editMessageText":
            return target.edit_text("sample", reply_markup=_NEW)
        if method == "editMessageCaption":
            return target.edit_caption("sample", reply_markup=_NEW)
        return target.edit_reply_markup(_NEW)

    async def test_all_edit_methods_and_callback_wrappers_reject_explicit_wrong_topic_once(self):
        for callback in (False, True):
            for method in ("editMessageText", "editMessageCaption", "editMessageReplyMarkup"):
                for invalid in (4, True, "3", _MARKER, {}, 3.0):
                    message = self.message()
                    self.result = {"message_id": 10, "chat": {"id": 42}, "message_thread_id": invalid}
                    before = len(self.calls)
                    with self.subTest(method=method, callback=callback, received_type=type(invalid)):
                        with self.assertRaisesRegex(bt.ResponseError, method + ".*requested topic") as caught:
                            await self.action(message, method, callback=callback)
                        self.assertNotIn(_MARKER, str(caught.exception))
                        self.assertIsNone(caught.exception.__context__)
                        self.assertEqual(len(self.calls), before + 1)
                        called_method, body = self.calls[-1]
                        self.assertEqual(called_method, method)
                        self.assertEqual((body["chat_id"], body["message_id"]), (42, 10))
                        self.assertNotIn("message_thread_id", body)
                        self.assertEqual(body["reply_markup"], _NEW)
                        self.assertEqual(message.raw["reply_markup"], _OLD)

    async def test_matching_partial_and_boolean_results_and_unknown_original_topic_unchanged(self):
        for self.result in (True, False, {}, {"message_thread_id": None}, {"message_thread_id": 3},
                            {"message_id": 10, "chat": {"id": 42}, "message_thread_id": 3}):
            message = self.message()
            self.assertEqual(await message.edit_reply_markup(_NEW), self.result)
            self.assertEqual(message.raw["reply_markup"], _OLD if self.result is False else _NEW)
        for original_topic in (_UNSET, None, True, "3", {}):
            self.result = {"message_id": 10, "chat": {"id": 42}, "message_thread_id": 99}
            message = self.message(original_topic)
            self.assertEqual(await message.edit_reply_markup(_NEW), self.result)
            self.assertEqual(message.raw["reply_markup"], _NEW)
        self.result = {"message_thread_id": 0}
        zero_topic = self.message(0)
        self.assertEqual(await zero_topic.edit_reply_markup(_NEW), self.result)
        self.result = {"message_thread_id": 1}
        with self.assertRaisesRegex(bt.ResponseError, "requested topic"):
            await zero_topic.edit_reply_markup(None)
        self.assertEqual(zero_topic.raw["reply_markup"], _NEW)

    async def test_original_topic_is_captured_before_await_and_existing_target_error_precedence(self):
        message = self.message(3)
        self.result = {"message_thread_id": 4}
        self.before_return = lambda: message.raw.__setitem__("message_thread_id", 4)
        with self.assertRaisesRegex(bt.ResponseError, "requested topic"):
            await message.edit_text("sample", reply_markup=_NEW)
        self.assertEqual(message.raw["message_thread_id"], 4)
        self.assertEqual(message.raw["reply_markup"], _OLD)
        self.before_return = None
        self.result = {"message_id": 99, "message_thread_id": 5}
        with self.assertRaisesRegex(bt.ResponseError, "does not match the edited message"):
            await message.edit_text("sample", reply_markup=_NEW)
        self.assertEqual(len(self.calls), 2)
        self.assertEqual(message.raw["reply_markup"], _OLD)
