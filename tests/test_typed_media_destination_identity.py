"""Deferred offline regressions for typed media send response destinations."""
import json
import unittest
from unittest.mock import Mock, patch

import httpx

import batoon as bt


class TypedMediaDestinationIdentityTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.calls = []
        self.result = {"message_id": 41, "chat": {"id": 31}}

        def handle(request):
            self.calls.append((request.url.path.rsplit("/", 1)[-1], json.loads(request.content)))
            return httpx.Response(200, json={"ok": True, "result": self.result})

        http = httpx.AsyncClient(transport=httpx.MockTransport(handle), trust_env=False)
        self.addAsyncCleanup(http.aclose)
        self.bot = bt.Bot("synthetic-token", http_client=http)
        self.message = bt.Message.from_dict(self.bot, {"message_id": 9, "chat": {"id": -42}})

    async def test_bound_single_media_rejects_receipt_from_another_chat_without_retry(self):
        cases = (
            ("sendPhoto", self.message.reply_photo, ("photo-id",)),
            ("sendVideo", self.message.answer_video, ("video-id",)),
            ("sendDocument", self.message.reply_document, ("document-id",)),
            ("sendAudio", self.message.answer_audio, ("audio-id",)),
            ("sendVoice", self.message.reply_voice, ("voice-id",)),
            ("sendAnimation", self.message.answer_animation, ("animation-id",)),
            ("sendSticker", self.message.answer_sticker, ("sticker-id",)),
            ("sendContact", self.message.reply_contact, ("0000", "نمونه")),
            ("sendLocation", self.message.answer_location, (36, 51)),
        )
        for operation, method, args in cases:
            with self.subTest(operation=operation):
                before = len(self.calls)
                with self.assertRaisesRegex(bt.ResponseError, f"^{operation}.*requested destination"):
                    await method(*args)
                self.assertEqual(len(self.calls), before + 1)
                self.assertEqual(self.calls[-1][0], operation)
                self.assertEqual(self.calls[-1][1]["chat_id"], -42)

    async def test_album_rejects_mixed_chat_receipt_but_preserves_valid_order(self):
        items = [bt.AlbumPhoto("photo-id"), bt.AlbumVideo("video-id")]
        first = {"message_id": 93, "chat": {"id": -42}, "metadata": "kept"}
        second = {"message_id": 81, "chat": {"id": 31}}
        self.result = [first, second]
        with self.assertRaisesRegex(bt.ResponseError, "^sendMediaGroup.*requested destination"):
            await self.message.reply_media_group(items)
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(self.calls[0][1]["reply_to_message_id"], 9)
        self.result = [first, {**second, "chat": {"id": -42}}]
        sent = await self.message.answer_media_group(items)
        self.assertEqual([message.message_id for message in sent], [93, 81])
        self.assertEqual([message.raw for message in sent], self.result)

    async def test_album_rejects_mixed_username_receipts_without_resolving_username(self):
        items = [bt.AlbumPhoto("photo-id"), bt.AlbumVideo("video-id")]
        first = {"message_id": 93, "chat": {"id": 31}}
        second = {"message_id": 81, "chat": {"id": -42}}
        self.result = [first, second]
        with self.assertRaisesRegex(bt.ResponseError, "^sendMediaGroup.*requested destination"):
            await self.bot.send_media_group("@sample", items)
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(self.calls[0][1]["chat_id"], "@sample")

        self.result = [first, {**second, "chat": {"id": 31}}]
        sent = await self.bot.send_media_group("@sample", items)
        self.assertEqual([(item.chat.id, item.message_id) for item in sent], [(31, 93), (31, 81)])

    async def test_bound_album_rejects_duplicate_message_ids_without_retry(self):
        items = [bt.AlbumPhoto("photo-id"), bt.AlbumVideo("video-id")]
        self.result = [
            {"message_id": 93, "chat": {"id": -42}, "metadata": "first"},
            {"message_id": 93, "chat": {"id": -42}, "metadata": "second"},
        ]
        with self.assertRaisesRegex(bt.ResponseError, "^sendMediaGroup.*duplicate message IDs"):
            await self.message.reply_media_group(items)
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(self.calls[0][1]["reply_to_message_id"], 9)

    async def test_bound_media_checks_real_adapter_receipts_without_retries(self):
        class AdapterMessage(bt.Message):
            pass

        wrong_chat = AdapterMessage(14, bt.Chat(31), None, {}, self.bot)
        bad_id = bt.Message("synthetic-private", bt.Chat(-42), None, {}, self.bot)
        for name, method in (("send_photo", self.message.reply_photo), ("send_voice", self.message.reply_voice)):
            for receipt, reason in ((wrong_chat, "requested destination"), (bad_id, "invalid message ID")):
                with self.subTest(send=name, reason=reason):
                    with patch.object(self.bot, name, return_value=receipt) as adapter:
                        with self.assertRaisesRegex(bt.ResponseError, reason) as caught:
                            await method("fixture-id")
                        adapter.assert_awaited_once_with(-42, "fixture-id", reply_to_message_id=9)
                    self.assertNotIn("synthetic-private", str(caught.exception))
                    self.assertIsNone(caught.exception.__context__)

        valid = AdapterMessage(14, bt.Chat(-42), None, {}, self.bot)
        mock = Mock(spec=bt.Message)
        duck = {"message_id": 9, "chat": {"id": 31}}
        for receipt in (valid, mock, duck, None):
            with patch.object(self.bot, "send_photo", return_value=receipt) as adapter:
                self.assertIs(await self.message.answer_photo("fixture-id"), receipt)
                adapter.assert_awaited_once_with(-42, "fixture-id")
        self.assertEqual(self.calls, [])

    async def test_bound_album_checks_real_messages_only_without_rebuilding_receipts(self):
        class LegacyList(list):
            pass

        items = [bt.AlbumPhoto("fixture-id")]
        wrong = bt.Message(14, bt.Chat(31), None, {}, self.bot)
        valid = bt.Message(15, bt.Chat(-42), None, {}, self.bot)
        mock = Mock(spec=bt.Message)

        with patch.object(self.bot, "send_media_group", return_value=[mock, wrong]) as adapter:
            with self.assertRaisesRegex(bt.ResponseError, "requested destination"):
                await self.message.reply_media_group(items)
            adapter.assert_awaited_once_with(-42, items, reply_to_message_id=9)

        unchanged = [valid, mock]
        for receipt in (unchanged, LegacyList([wrong]), (wrong,)):
            with patch.object(self.bot, "send_media_group", return_value=receipt) as adapter:
                self.assertIs(await self.message.answer_media_group(items), receipt)
                adapter.assert_awaited_once_with(-42, items)
        self.assertEqual(self.calls, [])

    async def test_bound_album_rejects_duplicate_real_adapter_messages_only(self):
        class AdapterMessage(bt.Message):
            pass

        items = [bt.AlbumPhoto("photo-id"), bt.AlbumVideo("video-id")]
        first = AdapterMessage(15, bt.Chat(-42), None, {}, self.bot)
        second = bt.Message(15, bt.Chat(-42), None, {}, self.bot)
        mock = Mock(spec=bt.Message)
        duck = {"message_id": 15, "chat": {"id": -42}}

        for method, params in (
            (self.message.answer_media_group, {}),
            (self.message.reply_media_group, {"reply_to_message_id": 9}),
        ):
            with self.subTest(method=method):
                with patch.object(self.bot, "send_media_group", return_value=[first, mock, second]) as adapter:
                    with self.assertRaisesRegex(bt.ResponseError, "duplicate message IDs"):
                        await method(items)
                    adapter.assert_awaited_once_with(-42, items, **params)

                opaque = [first, mock, duck]
                with patch.object(self.bot, "send_media_group", return_value=opaque) as adapter:
                    self.assertIs(await method(items), opaque)
                    adapter.assert_awaited_once_with(-42, items, **params)
        self.assertEqual(self.calls, [])

    async def test_direct_numeric_is_checked_but_username_remains_supported(self):
        with self.assertRaisesRegex(bt.ResponseError, "^sendPhoto.*requested destination"):
            await self.bot.send_photo(-42, "photo-id")
        sent = await self.bot.send_photo("@sample", "photo-id")
        self.assertEqual(sent.chat.id, 31)
        self.assertEqual([payload["chat_id"] for _, payload in self.calls], [-42, "@sample"])

    async def test_numeric_string_media_target_checks_receipts_without_changing_request(self):
        items = [bt.AlbumPhoto("photo-id"), bt.AlbumVideo("video-id")]
        for operation, send, args in (
            ("sendPhoto", self.bot.send_photo, ("photo-id",)),
            ("sendContact", self.bot.send_contact, ("0000", "نمونه")),
            ("sendMediaGroup", self.bot.send_media_group, (items,)),
        ):
            with self.subTest(operation=operation):
                # An internally consistent album can still come back from the wrong chat.
                self.result = (
                    [{"message_id": item, "chat": {"id": 31}} for item in (19, 17)]
                    if operation == "sendMediaGroup" else {"message_id": 41, "chat": {"id": 31}}
                )
                before = len(self.calls)
                target = "-0042"
                with self.assertRaisesRegex(bt.ResponseError, f"^{operation}.*requested destination"):
                    await send(target, *args)
                self.assertEqual(len(self.calls), before + 1)
                self.assertEqual(self.calls[-1][1]["chat_id"], target)

                for receipt in self.result if isinstance(self.result, list) else [self.result]:
                    receipt["chat"]["id"] = -42
                result = await send(target, *args)
                receipts = result if isinstance(result, list) else [result]
                self.assertTrue(all(message.chat.id == -42 for message in receipts))
                self.assertEqual(len(self.calls), before + 2)
                self.assertEqual(self.calls[-1][1]["chat_id"], target)
