"""Deferred, mock-only checks of ordinary Telegram attached replies."""
import unittest
import httpx
import batoon as bt


def prompt(**extra):
    return {"message_id": 7, "date": 1, "chat": {"id": 42, "type": "supergroup"},
            "from": {"id": 71, "first_name": "Fixture", "is_bot": False}, **extra}


class TelegramReplyMetadataTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        client = httpx.AsyncClient(transport=httpx.MockTransport(
            lambda request: self.fail("reply metadata inspection must not send requests")
        ), trust_env=False)
        self.addAsyncCleanup(client.aclose)
        self.telegram = bt.Bot("10:TG_SYNTHETIC", http_client=client, platform="telegram")
        self.bale = bt.Bot("BALE_SYNTHETIC", http_client=client)

    def message(self, bot, **extra):
        return bt.Message.from_dict(bot, {"message_id": 9, "date": 2, "chat": {"id": 42}, **extra})

    async def test_valid_same_chat_and_thread_replies_report_distinct_actor(self):
        attached = prompt()
        message = self.message(self.telegram, reply_to_message=attached)
        self.assertEqual(message.reply_id, 7)
        self.assertEqual(message.reply_sender_id, 71)
        self.assertIs(message.reply_to_message.raw, attached)
        self.assertTrue(bt.filters.has_reply.matches(message))
        self.assertTrue(bt.filters.reply_to_id(7, chat_id=42).matches(message))
        message = self.message(self.telegram, message_thread_id=8, is_topic_message=True,
                               reply_to_message=prompt(message_thread_id=8, is_topic_message=True))
        self.assertEqual(message.reply_id, 7)
        self.assertEqual(message.reply_sender_id, 71)
        self.assertTrue(bt.filters.has_reply.matches(message))
        legacy = self.message(self.bale, reply_to_message={"message_id": 0, "chat": {"id": 42}})
        self.assertEqual(legacy.reply_id, 0)

    async def test_invalid_attached_metadata_or_cross_scope_fails_closed(self):
        cases = (None, {}, {"message_id": 7, "chat": {"id": 42, "type": "supergroup"}},
                 prompt(date=0), prompt(date=True), prompt(date=-1), prompt(message_id=0),
                 prompt(message_id=True), prompt(message_id=-1), prompt(chat={"id": 42}),
                 prompt(chat={"id": 42, "type": "unknown"}), prompt(chat={"id": 0, "type": "group"}),
                 prompt(chat={"id": -42, "type": "group"}), prompt(text=7),
                 prompt(business_connection_id="fixture"), prompt(message_thread_id=0),
                 prompt(message_thread_id=True), prompt(is_topic_message=True),
                 prompt(is_topic_message=None), prompt(message_thread_id=8))
        for attached in cases:
            message = self.message(self.telegram, reply_to_message=attached)
            self.assertIsNone(message.reply_to_message)
            self.assertIsNone(message.reply_id)
            self.assertIsNone(message.reply_sender_id)
            self.assertFalse(bt.filters.has_reply.matches(message))
            self.assertIs(message.raw["reply_to_message"], attached)
        for extra in ({"is_topic_message": True}, {"is_topic_message": False}, {"message_thread_id": 0},
                      {"message_thread_id": 8}, {"message_thread_id": 9, "is_topic_message": True},
                      {"business_connection_id": "fixture"}):
            message = self.message(self.telegram, reply_to_message=prompt(), **extra)
            self.assertIsNone(message.reply_id)
            self.assertIsNone(message.reply_sender_id)
        message = self.message(self.telegram, message_thread_id=9, reply_to_message=prompt(message_thread_id=8))
        self.assertIsNone(message.reply_to_message)
        self.assertIsNone(self.message(self.telegram, external_reply=prompt()).reply_to_message)

    async def test_hostile_reply_mapping_keys_not_compared(self):
        class HostileKey:
            def __hash__(self):
                return hash("message_id")

            def __eq__(self, other):
                raise AssertionError("custom key compared")

        message = self.message(self.telegram, reply_to_message={HostileKey(): 7})
        self.assertIsNone(message.reply_to_message)
        self.assertIsNone(message.reply_id)
