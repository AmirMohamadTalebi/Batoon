"""Deferred checks for contradictory reported IDs in genuine bound-send receipts."""
import unittest
from unittest.mock import Mock, patch

import httpx

import batoon as bt
from test_offline_network import block_external_network


_PRIVATE = "synthetic-private-reported-ID"
_MISSING = [None, {}, {"chat": {}}, {"chat": None}, {"chat": []},
            {"message_id": 14}, {"chat": {"id": 42}}, {"message_id": 14, "chat": {"id": 42}}]
_CONTRADICTORY = [{"message_id": value} for value in (15, True, None, "14", _PRIVATE)] + [
    {"chat": {"id": value}} for value in (43, True, None, "42", _PRIVATE)
]


class AdaptedMessage(bt.Message):
    pass


class RepairingMessage(bt.Message):
    @classmethod
    def from_dict(cls, bot, data, *, update_id=None):
        # A custom subtype may reconstruct the expected typed address and
        # lose contradictory raw identifiers reported on the source receipt.
        return super().from_dict(bot, {**data, "message_id": 14, "chat": {"id": 42}}, update_id=update_id)


class InPlaceRepairingMessage(bt.Message):
    @classmethod
    def from_dict(cls, bot, data, *, update_id=None):
        # An adapter could mutate the original dictionary before returning
        # a typed message with corrected IDs; the original contradiction
        # must still be rejected.
        data["message_id"] = 14
        data["chat"]["id"] = 42
        return super().from_dict(bot, data, update_id=update_id)


class ContradictoryReconstruction(bt.Message):
    @classmethod
    def from_dict(cls, bot, data, *, update_id=None):
        # Keep the correct typed address but expose a different raw ID.
        return cls(14, bt.Chat(42), None, {**data, "message_id": 15}, bot, update_id=update_id)


class BoundReportedReceiptTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.enterContext(block_external_network())
        def never_send(_):
            self.fail("Receipt fixture must not call transport")
        http = httpx.AsyncClient(transport=httpx.MockTransport(never_send), trust_env=False)
        self.addAsyncCleanup(http.aclose)
        self.bot = bt.Bot("SYNTHETIC_RECEIPTS", http_client=http)
        self.other = bt.Bot("SYNTHETIC_OTHER", http_client=http)
        self.message = bt.Message.from_dict(self.bot, {"message_id": 9, "chat": {"id": 42}})

    def receipt(self, raw, *, message_type=bt.Message, bot=None, message_id=14):
        return message_type(message_id, bt.Chat(42), None, raw, self.bot if bot is None else bot)

    async def test_same_class_text_rejects_explicit_raw_id_disagreements_once(self):
        for message_type in (bt.Message, AdaptedMessage):
            inbound = message_type(9, bt.Chat(42), None, {}, self.bot)
            for raw in _CONTRADICTORY:
                for operation, params in ((inbound.answer, {}), (inbound.reply, {"reply_to_message_id": 9})):
                    with self.subTest(message_type=message_type, raw=raw, operation=operation.__name__):
                        with patch.object(self.bot, "send_text", return_value=self.receipt(raw, message_type=message_type)) as send:
                            with self.assertRaisesRegex(bt.ResponseError, "sendMessage returned inconsistent message identity") as caught:
                                await operation("sample")
                            send.assert_awaited_once_with(42, "sample", **params)
                        self.assertNotIn(_PRIVATE, str(caught.exception))
                        self.assertIsNone(caught.exception.__context__)

    async def test_partial_text_receipts_and_delegated_bot_ownership_remain_unchanged(self):
        for raw in _MISSING:
            # Genuine adapters may omit metadata and may delegate to a Bot.
            receipt = self.receipt(raw, bot=self.other)
            with patch.object(self.bot, "send_text", return_value=receipt) as send:
                self.assertIs(await self.message.answer("sample"), receipt)
                send.assert_awaited_once_with(42, "sample")
        opaque = Mock(spec=bt.Message)
        opaque.message_id = 14
        opaque.chat = bt.Chat(42)
        opaque.raw = {"message_id": 15, "chat": {"id": 43}}
        with patch.object(self.bot, "send_text", return_value=opaque) as send:
            self.assertIs(await self.message.answer("sample"), opaque)
            send.assert_awaited_once_with(42, "sample")

    async def test_subclass_reconstruction_preserves_existing_errors_and_checks_source_and_result(self):
        inbound = AdaptedMessage(9, bt.Chat(42), None, {}, self.bot)
        with patch.object(self.bot, "send_text", return_value=self.receipt({"message_id": True, "chat": {"id": 42}})) as send:
            with self.assertRaisesRegex(bt.ResponseError, "sendMessage did not return a message"):
                await inbound.answer("sample")
            send.assert_awaited_once_with(42, "sample")
        with patch.object(self.bot, "send_text", return_value=self.receipt({"message_id": 15, "chat": {"id": 42}})) as send:
            with self.assertRaisesRegex(bt.ResponseError, "sendMessage returned inconsistent message identity"):
                await inbound.answer("sample")
            send.assert_awaited_once_with(42, "sample")
        for cls, raw in ((RepairingMessage, {"message_id": 15, "chat": {"id": 43}}),
                         (ContradictoryReconstruction, {"message_id": 14, "chat": {"id": 42}})):
            inbound = cls(9, bt.Chat(42), None, {}, self.bot)
            with patch.object(self.bot, "send_text", return_value=self.receipt(raw)) as send:
                with self.assertRaisesRegex(bt.ResponseError, "sendMessage returned inconsistent message identity"):
                    await inbound.answer("sample")
                send.assert_awaited_once_with(42, "sample")
        inbound = InPlaceRepairingMessage(9, bt.Chat(42), None, {}, self.bot)
        original = {"message_id": 15, "chat": {"id": 43}}
        with patch.object(self.bot, "send_text", return_value=self.receipt(original)) as send:
            with self.assertRaisesRegex(bt.ResponseError, "sendMessage returned inconsistent message identity"):
                await inbound.answer("sample")
            send.assert_awaited_once_with(42, "sample")
        self.assertEqual(original, {"message_id": 14, "chat": {"id": 42}})
        inbound = AdaptedMessage(9, bt.Chat(42), None, {}, self.bot)
        with patch.object(self.bot, "send_text", return_value=self.receipt({"message_id": 14, "chat": {"id": 42}})) as send:
            result = await inbound.answer("sample")
            self.assertIs(type(result), AdaptedMessage)
            self.assertEqual((result.chat.id, result.message_id), (42, 14))
            send.assert_awaited_once_with(42, "sample")

    async def test_genuine_media_receipts_reject_raw_disagreement_without_retries(self):
        for name, operation, params in (("send_photo", self.message.answer_photo, {}),
                                        ("send_voice", self.message.reply_voice, {"reply_to_message_id": 9})):
            for raw in _CONTRADICTORY:
                with self.subTest(name=name, raw=raw):
                    receipt = self.receipt(raw, message_type=AdaptedMessage)
                    with patch.object(self.bot, name, return_value=receipt) as send:
                        with self.assertRaisesRegex(bt.ResponseError, "Bound media send returned inconsistent message identity") as caught:
                            await operation("fixture-id")
                        send.assert_awaited_once_with(42, "fixture-id", **params)
                    self.assertNotIn(_PRIVATE, str(caught.exception))
        for raw in _MISSING:
            receipt = self.receipt(raw, bot=self.other)
            with patch.object(self.bot, "send_photo", return_value=receipt) as send:
                self.assertIs(await self.message.answer_photo("fixture-id"), receipt)
                send.assert_awaited_once_with(42, "fixture-id")
        opaque = Mock(spec=bt.Message)
        opaque.raw = {"message_id": 999, "chat": {"id": -999}}
        with patch.object(self.bot, "send_photo", return_value=opaque) as send:
            self.assertIs(await self.message.answer_photo("fixture-id"), opaque)
            send.assert_awaited_once_with(42, "fixture-id")

    async def test_album_rejects_contradictory_genuine_member_but_keeps_opaque_and_partial_members(self):
        items = [bt.AlbumPhoto("photo-id"), bt.AlbumVideo("video-id")]
        opaque = Mock(spec=bt.Message)
        opaque.raw = {"message_id": 999}
        valid = self.receipt({}, message_id=13)
        for raw in _CONTRADICTORY:
            receipt = [valid, opaque, self.receipt(raw, message_type=AdaptedMessage)]
            with patch.object(self.bot, "send_media_group", return_value=receipt) as send:
                with self.assertRaisesRegex(bt.ResponseError, "Bound media send returned inconsistent message identity"):
                    await self.message.reply_media_group(items)
                send.assert_awaited_once_with(42, items, reply_to_message_id=9)
        for raw in _MISSING:
            receipt = [valid, opaque, self.receipt(raw, bot=self.other)]
            with patch.object(self.bot, "send_media_group", return_value=receipt) as send:
                self.assertIs(await self.message.answer_media_group(items), receipt)
                send.assert_awaited_once_with(42, items)
