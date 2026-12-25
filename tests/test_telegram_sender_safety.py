"""Deferred, mock-only checks of ordinary Telegram reported actor boundaries."""
import unittest
import httpx
import batoon as bt


def user(**extra):
    return {"id": 71, "first_name": "Synthetic", "is_bot": False, **extra}


class TelegramSenderSafetyTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        client = httpx.AsyncClient(transport=httpx.MockTransport(
            lambda request: self.fail("sender inspection must not send requests")
        ), trust_env=False)
        self.addAsyncCleanup(client.aclose)
        self.telegram = bt.Bot("10:TG_SYNTHETIC", http_client=client, platform="telegram")
        self.bale = bt.Bot("BALE_SYNTHETIC", http_client=client)

    def message(self, bot, **extra):
        return bt.Message.from_dict(bot, {"message_id": 9, "chat": {"id": 42}, **extra})

    async def test_native_user_required_fields_bounds_optional_metadata(self):
        good = user(username="synthetic", language_code="fa", last_name="Surname", can_join_groups=True)
        message = self.message(self.telegram, **{"from": good})
        self.assertEqual(message.sender_id, 71)
        self.assertEqual((message.sender.first_name, message.sender.last_name, message.sender.username,
                          message.sender.language_code, message.sender.can_join_groups),
                         ("Synthetic", "Surname", "synthetic", "fa", True))
        self.assertIs(message.sender.raw, good)
        for malformed in (None, {}, {"id": 71}, user(id=0), user(id=-1), user(id=2**52),
                          user(id=True), user(is_bot=1), user(first_name="\ud800"), user(first_name="")):
            message = self.message(self.telegram, **{"from": malformed})
            self.assertIsNone(message.sender)
            self.assertIsNone(message.sender_id)
            callback = bt.CallbackQuery.from_dict(self.telegram, {"id": "synthetic", "from": malformed})
            self.assertIsNone(callback.sender)
            self.assertIsNone(callback.sender_id)
        callback = bt.CallbackQuery.from_dict(self.telegram, {"id": "synthetic", "from": good})
        self.assertEqual(callback.sender_id, 71)

    async def test_explicit_sender_chat_presence_never_accepts_fake_user(self):
        for malformed in (None, {}, {"id": -42}, {"id": 0, "type": "channel"},
                          {"id": -(2**52), "type": "channel"}, {"id": -42, "type": "unknown"}, True):
            message = self.message(self.telegram, sender_chat=malformed, **{"from": user()})
            self.assertIsNone(message.sender)
            self.assertIsNone(message.sender_chat)
        message = self.message(self.telegram, sender_chat={"id": -42, "type": "supergroup", "title": "Synthetic"},
                               **{"from": user()})
        self.assertIsNone(message.sender_id)
        self.assertEqual(message.sender_chat_id, -42)
        self.assertEqual(message.sender_chat.title, "Synthetic")
        legacy = self.message(self.bale, sender_chat=None, **{"from": {"id": 71}})
        self.assertEqual(legacy.sender_id, 71)
        self.assertEqual(self.message(self.bale, sender_chat={"id": -42}).sender_chat_id, -42)

    async def test_service_members_distinct_and_invalid_skipped(self):
        data = [user(id=73), {"id": 74}, user(id=0), user(id=75)]
        message = self.message(self.telegram, new_chat_members=data, left_chat_member=user(id=76), **{"from": user()})
        self.assertEqual(tuple(member.id for member in message.new_chat_members), (73, 75))
        self.assertEqual(message.left_chat_member.id, 76)
        self.assertEqual(message.sender_id, 71)
        self.assertIsNone(self.message(self.telegram, left_chat_member={"id": 76}).left_chat_member)
        self.assertEqual(tuple(member.id for member in self.message(self.bale, new_chat_members=[{"id": 74}]).new_chat_members), (74,))

    async def test_hostile_identity_mapping_keys_not_compared(self):
        class HostileKey:
            def __hash__(self):
                return hash("from")

            def __eq__(self, other):
                raise AssertionError("custom key compared")

        raw = {HostileKey(): user()}
        message = bt.Message(7, bt.Chat(42), None, raw, self.telegram)
        self.assertIsNone(message.sender)
        self.assertIsNone(message.sender_chat)
        self.assertEqual(message.new_chat_members, ())
        self.assertIsNone(message.left_chat_member)
        callback = bt.CallbackQuery("q", None, raw, self.telegram)
        self.assertIsNone(callback.sender)
