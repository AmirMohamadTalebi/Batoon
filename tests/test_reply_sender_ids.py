import unittest
from unittest.mock import AsyncMock
import batoon as bt


def event(*,chat=42,reply_chat=42,reply_mid=8,reply=True,original_extra=None):
    m={"message_id":9,"chat":{"id":chat},"from":{"id":7},"text":"/review"}
    if reply:
        original={"message_id":reply_mid,"chat":{"id":reply_chat},"from":{"id":8}}
        original.update(original_extra or {})
        m["reply_to_message"]=original
    return {"update_id":1,"message":m}


class ReplySenderIDTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.bot=AsyncMock(spec=bt.Bot)
        self.app=bt.App(self.bot)

    def message(self,**fields):
        return bt.Message.from_dict(self.bot,event(**fields)["message"])

    def test_user_vs_sender_chat_distinct_and_exact(self):
        user=self.message()
        self.assertEqual(user.reply_sender_id,8)
        self.assertIsNone(user.reply_sender_chat_id)
        chat=self.message(original_extra={"sender_chat":{"id":-99}})
        self.assertIsNone(chat.reply_sender_id)
        self.assertEqual(chat.reply_sender_chat_id,-99)
        zero=self.message(original_extra={"from":{"id":0}})
        self.assertEqual(zero.reply_sender_id,0)
        self.assertEqual(self.message(original_extra={"sender_chat":{"id":0}}).reply_sender_chat_id,0)
        self.assertEqual(user.reply_id,8)
        self.assertEqual(self.bot.mock_calls,[])

    def test_missing_malformed_cross_chat_and_no_origin_fallback(self):
        for fields in ({"reply":False},{"reply_chat":43},{"chat":43},{"reply_chat":True},
                       {"chat":True},{"reply_mid":True},{"reply_mid":None},
                       {"original_extra":{"from":{"id":True}}},
                       {"original_extra":{"sender_chat":False}},
                       {"original_extra":{"sender_chat":{"id":True}}},
                       {"original_extra":{"from":None,"forward_from":{"id":88},"forward_from_chat":{"id":99}}}):
            m=self.message(**fields)
            self.assertIsNone(m.reply_sender_id)
            self.assertIsNone(m.reply_sender_chat_id)
        m=self.message(original_extra={"forward_from":{"id":88},"forward_from_chat":{"id":99}})
        self.assertEqual(m.reply_sender_id,8)
        self.assertIsNone(m.reply_sender_chat_id)
        self.assertEqual(self.bot.mock_calls,[])

    def test_custom_attachment_once_and_exact_actor_types(self):
        class Attached(bt.Message):
            @property
            def sender_id(self):
                return True
            @property
            def sender_chat_id(self):
                return False
        class Custom(bt.Message):
            reads=0
            @property
            def reply_to_message(self):
                type(self).reads+=1
                return Attached(8,bt.Chat(42),None,{},self._bot)
        m=Custom(9,bt.Chat(42),None,{},self.bot)
        self.assertIsNone(m.reply_sender_id)
        self.assertEqual(Custom.reads,1)
        self.assertIsNone(m.reply_sender_chat_id)
        self.assertEqual(Custom.reads,2)

    async def test_reported_target_in_review_route_no_external_action(self):
        reported=[]
        @self.app.command("review")
        async def handler(message):
            reported.append((message.reply_sender_id,message.reply_sender_chat_id))
        await self.app.dispatch(event())
        await self.app.dispatch(event(original_extra={"sender_chat":{"id":-99}}))
        await self.app.dispatch(event(reply_chat=43))
        self.assertEqual(reported,[(8,None),(None,-99),(None,None)])
        self.assertEqual(self.bot.mock_calls,[])
