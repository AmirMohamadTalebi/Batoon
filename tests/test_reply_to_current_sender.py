import unittest
from unittest.mock import AsyncMock
import batoon as bt


def event(*, chat=42, reply_chat=42, sender=7, reply_sender=7, thread=None,
          reply_thread=None, current_extra=None, reply_extra=None, reply=True):
    m={"message_id":9,"chat":{"id":chat},"from":{"id":sender},"text":"/amend"}
    if thread is not None:
        m["message_thread_id"]=thread
    if reply:
        original={"message_id":8,"chat":{"id":reply_chat},"from":{"id":reply_sender}}
        if reply_thread is not None:
            original["message_thread_id"]=reply_thread
        original.update(reply_extra or {})
        m["reply_to_message"]=original
    m.update(current_extra or {})
    return {"update_id":1,"message":m}


class ReplyToCurrentSenderTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.bot=AsyncMock(spec=bt.Bot)
        self.app=bt.App(self.bot)

    def matches(self, condition, **fields):
        return condition.matches(bt.Message.from_dict(self.bot,event(**fields)["message"]))

    def test_same_reported_actor_and_chat(self):
        f=bt.filters.reply_to_current_sender()
        self.assertTrue(self.matches(f))
        self.assertTrue(self.matches(f, sender=0, reply_sender=0))
        self.assertTrue(self.matches(f, thread=7,reply_thread=8))
        for fields in ({"reply":False},{"reply_sender":8},{"reply_chat":43},{"sender":True},{"reply_sender":True},
                       {"sender":None},{"reply_sender":None},{"chat":True},{"reply_chat":True}):
            self.assertFalse(self.matches(f,**fields))
        self.assertEqual(self.bot.mock_calls,[])

    def test_optional_exact_topic_and_no_actor_substitution(self):
        f=bt.filters.reply_to_current_sender(same_thread=True)
        self.assertTrue(self.matches(f,thread=7,reply_thread=7))
        self.assertTrue(self.matches(f,thread=0,reply_thread=0))
        for a,b in ((None,None),(None,7),(7,None),(7,8),(True,True),("7",7),(7,{})):
            self.assertFalse(self.matches(f,thread=a,reply_thread=b))
        f=bt.filters.reply_to_current_sender()
        for extra in ({"sender_chat":{"id":7}},{"sender_chat":False},{"from":None,"forward_from":{"id":7}}):
            self.assertFalse(self.matches(f,current_extra=extra))
            self.assertFalse(self.matches(f,reply_extra=extra))
        self.assertFalse(self.matches(f,reply_sender=8,reply_extra={"forward_from":{"id":7}}))
        self.assertTrue(self.matches(f,reply_extra={"forward_from":{"id":8}}))

    def test_exact_config_and_factory_guard(self):
        for bad in (1,None,"true"):
            with self.assertRaises(TypeError):
                bt.filters.reply_to_current_sender(same_thread=bad)
        with self.assertRaisesRegex(TypeError,"uncalled filter factory"):
            self.app.on_message(bt.filters.reply_to_current_sender)
        with self.assertRaisesRegex(TypeError,"does not accept message filters"):
            self.app.on_callback(bt.filters.reply_to_current_sender)

    def test_custom_bool_actor_guard(self):
        class Custom(bt.Message):
            @property
            def sender_id(self):
                return True
        normal=event(sender=1,reply_sender=1)["message"]
        m=Custom(9,bt.Chat(42),"/amend",normal,self.bot)
        self.assertFalse(bt.filters.reply_to_current_sender().matches(m))

    async def test_real_command_same_reported_actor_filter_and_fallback(self):
        selected,fallback=AsyncMock(),AsyncMock()
        self.app.command("amend",filter=bt.filters.reply_to_current_sender(same_thread=True))(selected)
        self.app.on_message(fallback)
        await self.app.dispatch(event(thread=7,reply_thread=7))
        for fields in ({"thread":7,"reply_thread":7,"reply_sender":8},
                       {"thread":7,"reply_thread":8},{"thread":7,"reply_thread":7,"reply_chat":43},{"reply":False}):
            await self.app.dispatch(event(**fields))
        selected.assert_awaited_once()
        self.assertEqual(fallback.await_count,4)
        self.assertEqual(self.bot.mock_calls,[])
