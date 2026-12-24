import unittest
from unittest.mock import AsyncMock
import batoon as bt

def attached(chat=42, mid=71, **fields):
    return {"message_id":mid, "chat":{"id":chat}, **fields}

class CallbackMessageTargetTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.bot = AsyncMock(spec=bt.Bot)
        self.app = bt.App(self.bot)

    def callback(self, message=None, **extra):
        return bt.CallbackQuery.from_dict(self.bot, {"id":"PRIVATE", "data":"42:71:7", "message":message, **extra})

    def test_exact_attached_ids_and_optional_topic(self):
        q = self.callback(attached(message_thread_id=7))
        self.assertEqual(q.message_thread_id,7)
        self.assertTrue(q.is_for_message(71,chat_id=42))
        self.assertTrue(q.is_for_message(71,chat_id=42,thread_id=7))
        self.assertFalse(q.is_for_message(71,chat_id=43))
        self.assertFalse(q.is_for_message(72,chat_id=42))
        self.assertFalse(q.is_for_message(71,chat_id=42,thread_id=8))
        for thread in (None,True,"7",{},[]):
            q = self.callback(attached(message_thread_id=thread))
            self.assertIsNone(q.message_thread_id)
            self.assertTrue(q.is_for_message(71,chat_id=42))
            self.assertFalse(q.is_for_message(71,chat_id=42,thread_id=7))
        zero = self.callback(attached(chat=0,mid=-1,message_thread_id=0))
        self.assertEqual(zero.message_thread_id,0)
        self.assertTrue(zero.is_for_message(-1,chat_id=0,thread_id=0))
        self.assertEqual(self.bot.mock_calls,[])

    def test_missing_or_malformed_never_falls_back_to_callback_fields(self):
        for bad in (None,{},[],attached(chat=True,message_thread_id=7),attached(mid=True,message_thread_id=7),attached(chat=None,message_thread_id=7)):
            q=self.callback(bad, message_thread_id=7, chat_id=42, message_id=71, **{"from":{"id":42}})
            self.assertIsNone(q.message_thread_id)
            self.assertFalse(q.is_for_message(71,chat_id=42,thread_id=7))
            self.assertFalse(q.is_for_message(71,chat_id=42))

    def test_selectors_validate_before_attachment_read(self):
        class Custom(bt.CallbackQuery):
            @property
            def message(self):
                raise AssertionError("Invalid selector must not read message.")
        q=Custom("PRIVATE",None,{},self.bot)
        for mid,chat,thread in ((True,42,None),(71,True,None),(71,42,True),("71",42,None),(71,42,"7")):
            with self.assertRaises(TypeError) as caught:
                q.is_for_message(mid,chat_id=chat,thread_id=thread)
            self.assertNotIn("PRIVATE",str(caught.exception))
        with self.assertRaises(TypeError):
            q.is_for_message(71)

    def test_custom_attachment_read_once_and_exact_int(self):
        class Custom(bt.CallbackQuery):
            reads=0
            @property
            def message(self):
                type(self).reads+=1
                return bt.Message(True,bt.Chat(42),None,{"message_thread_id":7},self._bot)
        q=Custom("PRIVATE",None,{},self.bot)
        self.assertFalse(q.is_for_message(1,chat_id=42,thread_id=7))
        self.assertEqual(Custom.reads,1)
        self.assertIsNone(q.message_thread_id)
        self.assertEqual(Custom.reads,2)

    async def test_real_callback_route_caller_owns_target_guard(self):
        seen=[]
        @self.app.callback("select")
        async def handler(q):
            if q.is_for_message(71,chat_id=42,thread_id=7):
                seen.append(q.message_id)
        for raw in (attached(message_thread_id=7), attached(chat=43,message_thread_id=7), attached(mid=72,message_thread_id=7), attached(message_thread_id=8), None):
            await self.app.dispatch({"update_id":1,"callback_query":{"id":"PRIVATE","data":"select","message":raw}})
        self.assertEqual(seen,[71])
        self.assertEqual(self.bot.mock_calls,[])
