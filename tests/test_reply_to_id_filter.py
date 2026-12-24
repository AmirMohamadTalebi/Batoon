import unittest
from unittest.mock import AsyncMock
import batoon as bt


def event(*, chat=42, reply_chat=42, reply_id=71, thread=None, reply_thread=None, reply=True):
    m = {"message_id": 9, "chat": {"id": chat}, "text": "answer"}
    if thread is not None:
        m["message_thread_id"] = thread
    if reply:
        m["reply_to_message"] = {"message_id": reply_id, "chat": {"id": reply_chat}}
        if reply_thread is not None:
            m["reply_to_message"]["message_thread_id"] = reply_thread
    return {"update_id": 1, "message": m}


class ReplyToIDFilterTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.bot = AsyncMock(spec=bt.Bot)
        self.app = bt.App(self.bot)

    def matches(self, condition, **fields):
        return condition.matches(bt.Message.from_dict(self.bot, event(**fields)["message"]))

    def test_exact_chat_and_target_no_topic_constraint(self):
        f = bt.filters.reply_to_id(71, chat_id=42)
        self.assertTrue(self.matches(f))
        self.assertTrue(self.matches(f, thread=7, reply_thread=8))
        for fields in ({"reply":False}, {"reply_id":72}, {"reply_id":True}, {"reply_id":None},
                       {"chat":43,"reply_chat":43}, {"reply_chat":43}, {"chat":43},
                       {"chat":True}, {"reply_chat":False}):
            self.assertFalse(self.matches(f, **fields))
        self.assertTrue(self.matches(bt.filters.reply_to_id(-1, chat_id=0), chat=0, reply_chat=0, reply_id=-1))
        self.assertEqual(self.bot.mock_calls, [])

    def test_explicit_topic_requires_both_exact_ids(self):
        f = bt.filters.reply_to_id(71, chat_id=42, thread_id=7)
        self.assertTrue(self.matches(f, thread=7, reply_thread=7))
        for current, original in ((None,7),(7,None),(7,8),(8,7),(True,7),(7,True),("7",7),(7,{})):
            self.assertFalse(self.matches(f, thread=current, reply_thread=original))
        self.assertFalse(self.matches(f, chat=43, reply_chat=43, thread=7, reply_thread=7))
        zero = bt.filters.reply_to_id(71, chat_id=42, thread_id=0)
        self.assertTrue(self.matches(zero, thread=0, reply_thread=0))

    def test_exact_config_and_factory_guard(self):
        for target, chat, thread in ((True,42,None),(71,True,None),(71,42,True),("71",42,None),(71,42,"7")):
            with self.assertRaises(TypeError):
                bt.filters.reply_to_id(target, chat_id=chat, thread_id=thread)
        with self.assertRaises(TypeError):
            bt.filters.reply_to_id(71)
        with self.assertRaisesRegex(TypeError, "uncalled filter factory"):
            self.app.on_message(bt.filters.reply_to_id)
        with self.assertRaisesRegex(TypeError, "does not accept message filters"):
            self.app.on_callback(bt.filters.reply_to_id)

    async def test_real_prompt_reply_route_and_fallback(self):
        prompt, fallback = AsyncMock(), AsyncMock()
        self.app.on_message(bt.filters.reply_to_id(71, chat_id=42, thread_id=7) & bt.filters.text)(prompt)
        self.app.on_message(fallback)
        await self.app.dispatch(event(thread=7, reply_thread=7))
        for fields in ({"chat":43,"reply_chat":43,"thread":7,"reply_thread":7},
                       {"reply_id":72,"thread":7,"reply_thread":7},{"thread":7,"reply_thread":8},{"reply":False}):
            await self.app.dispatch(event(**fields))
        prompt.assert_awaited_once()
        self.assertEqual(fallback.await_count, 4)
        self.assertEqual(self.bot.mock_calls, [])

    def test_custom_typed_accessors_never_accept_bool_alias(self):
        class Custom(bt.Message):
            @property
            def reply_to_message(self):
                return bt.Message(True, bt.Chat(42), None, {}, self._bot)
        m = Custom(9,bt.Chat(42),None,{},self.bot)
        self.assertFalse(bt.filters.reply_to_id(1,chat_id=42).matches(m))
