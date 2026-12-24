"""Deferred offline saved-message handle acceptance fixtures."""
import asyncio
from dataclasses import FrozenInstanceError, asdict, replace
import pickle
import unittest
from unittest.mock import patch

import batoon as bt


_MARKER = "synthetic-private-address"


class MessageHandleTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.bot = bt.Bot(_MARKER)
        self.addAsyncCleanup(self.bot.aclose)

    async def test_saved_address_restore_edit_and_no_cache(self):
        raw = {"message_id": 8, "chat": {"id": -42}, "message_thread_id": 3,
               "reply_markup": {"inline_keyboard": [[{"text": "old", "callback_data": "old"}]]}}
        message = bt.Message.from_dict(self.bot, raw)
        with patch.object(self.bot, "call", return_value=True) as call:
            captured = bt.MessageHandle.from_message(message)
            call.assert_not_awaited()
            self.assertEqual((captured.chat_id, captured.message_id, captured.thread_id), (-42, 8, 3))
            state = bt.BoundState(bt.MemoryStateStore(), (-42, 7))
            await state.set("scheduled", data={"chat_id": captured.chat_id, "message_id": captured.message_id,
                                               "thread_id": captured.thread_id})
            saved = (await state.get()).data
            handle = bt.MessageHandle(self.bot, **saved)
            keyboard = bt.InlineKeyboard.from_buttons([bt.InlineButton.callback("new", "new")])
            await handle.edit_text("updated", reply_markup=keyboard)
            call.assert_awaited_once_with("editMessageText", chat_id=-42, message_id=8,
                                          text="updated", reply_markup=keyboard.to_dict())
            call.reset_mock()
            await handle.edit_caption("expired")
            call.assert_awaited_once_with("editMessageCaption", chat_id=-42, message_id=8, caption="expired")
            call.reset_mock()
            await handle.edit_reply_markup(None)
            call.assert_awaited_once_with("editMessageReplyMarkup", chat_id=-42, message_id=8,
                                          reply_markup={"inline_keyboard": []})
            call.reset_mock()
            await handle.edit_text("again")
            call.assert_awaited_once_with("editMessageText", chat_id=-42, message_id=8, text="again")
            # Existing received Message retains its independent old cache.
            call.reset_mock()
            await message.edit_text("legacy")
            call.assert_awaited_once_with("editMessageText", chat_id=-42, message_id=8, text="legacy",
                                          reply_markup=raw["reply_markup"])
            self.assertEqual(raw["reply_markup"]["inline_keyboard"][0][0]["text"], "old")
            call.reset_mock()
            await message.edit_text("legacy-new", reply_markup=keyboard)
            await message.edit_text("legacy-keep")
            self.assertEqual(call.await_args.kwargs["reply_markup"], keyboard.to_dict())

    async def test_receipt_identity_topic_and_single_call(self):
        handle = bt.MessageHandle(self.bot, chat_id=-42, message_id=8, thread_id=3)
        for result in ({"message_id": 9}, {"chat": {"id": -43}}, {"chat": {"id": True}},
                       {"message_thread_id": 4}, {"message_thread_id": "3"}, 1, None):
            with patch.object(self.bot, "call", return_value=result) as call:
                with self.assertRaises(bt.ResponseError):
                    await handle.edit_text("x")
                call.assert_awaited_once_with("editMessageText", chat_id=-42, message_id=8, text="x")
        for result in (True, False, {}, {"message_thread_id": None}, {"message_thread_id": 3},
                       {"message_id": 8, "chat": {"id": -42}, "message_thread_id": 3}):
            with patch.object(self.bot, "call", return_value=result) as call:
                self.assertIs(await handle.edit_caption("x"), result)
                call.assert_awaited_once()
        unknown = bt.MessageHandle(self.bot, chat_id=-42, message_id=8)
        with patch.object(self.bot, "call", return_value={"message_thread_id": 3}) as call:
            self.assertEqual(await unknown.edit_text("x"), {"message_thread_id": 3})
            call.assert_awaited_once_with("editMessageText", chat_id=-42, message_id=8, text="x")

    async def test_preflight_invalid_target_markup_and_wire_text(self):
        handle = bt.MessageHandle(self.bot, chat_id=-42, message_id=8, thread_id=3)
        with patch.object(self.bot, "call") as call:
            for field in ("chat_id", "message_id", "inline_message_id", "message_thread_id"):
                with self.assertRaises(TypeError):
                    await handle.edit_text("x", **{field: 2})
            with self.assertRaises(ValueError):
                await handle.edit_text("\ud800")
            with self.assertRaises(TypeError):
                await handle.edit_caption("x", reply_markup=object())
            with self.assertRaises(ValueError):
                await handle.edit_reply_markup(bt.ReplyKeyboardMarkup(["a"]))
            call.assert_not_awaited()

    async def test_markup_detached_while_call_pending_and_admin_delegation(self):
        handle = bt.MessageHandle(self.bot, chat_id=-42, message_id=8)
        markup = {"inline_keyboard": [[{"text": "before", "callback_data": "x"}]]}
        entered, resume = asyncio.Event(), asyncio.Event()

        async def edit(method, **params):
            entered.set()
            await resume.wait()
            self.assertEqual(params["reply_markup"]["inline_keyboard"][0][0]["text"], "before")
            return True

        with patch.object(self.bot, "call", side_effect=edit) as call:
            task = asyncio.create_task(handle.edit_reply_markup(markup))
            try:
                await asyncio.wait_for(entered.wait(), 3)
                markup["inline_keyboard"][0][0]["text"] = "after"
            finally:
                resume.set()
            self.assertTrue(await task)
            call.assert_awaited_once()
        for method, operation in (("delete_message", handle.delete), ("pin_chat_message", handle.pin),
                                  ("unpin_chat_message", handle.unpin)):
            with patch.object(self.bot, method, return_value=False) as action:
                self.assertFalse(await operation())
                action.assert_awaited_once_with(-42, 8)

    async def test_capture_consistency_and_partial_receipt_no_network(self):
        base = bt.Message.from_dict(self.bot, {"message_id": 8, "chat": {"id": -42}})
        with patch.object(self.bot, "call") as call:
            for raw in ({}, {"chat": {}}, {"message_id": 8}, {"message_thread_id": None}):
                handle = bt.MessageHandle.from_message(replace(base, raw=raw))
                self.assertEqual((handle.chat_id, handle.message_id, handle.thread_id), (-42, 8, None))
            for raw in ({"message_id": 9}, {"message_id": True}, {"chat": {"id": -43}}, {"chat": None},
                        {"chat": "bad"}, {"message_thread_id": "3"}, {"message_thread_id": True},
                        {"message_thread_id": 2 ** 63}, None):
                with self.assertRaises((TypeError, ValueError)) as caught:
                    bt.MessageHandle.from_message(replace(base, raw=raw))
                self.assertNotIn(_MARKER, str(caught.exception))
            for message in (replace(base, chat=bt.Chat(True)), replace(base, message_id=True), object()):
                with self.assertRaises((TypeError, ValueError)):
                    bt.MessageHandle.from_message(message)
            call.assert_not_awaited()

    def test_address_constructor_immutable_and_secret_safe(self):
        handle = bt.MessageHandle(self.bot, chat_id=-(2 ** 63), message_id=2 ** 63 - 1, thread_id=0)
        self.assertNotIn(_MARKER, repr(handle))
        self.assertNotIn(str(handle.chat_id), repr(handle))
        for chat, msg, topic in ((True, 8, None), (-42, "8", None), (-42, 8, False),
                                 (2 ** 63, 8, None), (-42, -(2 ** 63) - 1, None)):
            with self.assertRaises((TypeError, ValueError)):
                bt.MessageHandle(self.bot, chat_id=chat, message_id=msg, thread_id=topic)
        with self.assertRaises(TypeError):
            bt.MessageHandle(object(), chat_id=-42, message_id=8)
        with self.assertRaises(TypeError):
            handle.__init__(self.bot, chat_id=-42, message_id=8)
        with self.assertRaises(FrozenInstanceError):
            handle.chat_id = 1
        with self.assertRaises(TypeError):
            handle.__setstate__([])
        with self.assertRaises(TypeError):
            asdict(handle)
        with self.assertRaises(TypeError) as caught:
            pickle.dumps(handle)
        self.assertNotIn(_MARKER, str(caught.exception))
        self.assertEqual((handle.chat_id, handle.message_id, handle.thread_id),
                         (-(2 ** 63), 2 ** 63 - 1, 0))
