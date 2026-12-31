"""Offline saved-message static contact/map replies on both providers."""
import json
import unittest
from unittest.mock import patch

import httpx

import batoon as bt
from test_offline_network import block_external_network


UNSET = object()


class MessageHandleStaticRepliesTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.enterContext(block_external_network())
        self.calls = []
        self.status = 200
        self.result_override = UNSET

        def serve(request):
            method = request.url.path.rsplit("/", 1)[-1]
            payload = json.loads(request.content)
            self.calls.append((request.url.host, method, payload))
            if self.status != 200:
                return httpx.Response(self.status, json={"ok": False, "description": "synthetic failure",
                                                        "parameters": {"retry_after": 7}})
            if self.result_override is not UNSET:
                result = self.result_override
            else:
                result = {"message_id": 21, "chat": {"id": payload["chat_id"], "type": "private"}}
                if "message_thread_id" in payload:
                    result["message_thread_id"] = payload["message_thread_id"]
                if method == "sendContact":
                    result["contact"] = {"phone_number": str(payload["phone_number"]),
                                         "first_name": payload["first_name"]}
                elif method == "sendLocation":
                    result["location"] = {name: payload[name] for name in ("latitude", "longitude")}
                else:
                    raise AssertionError("Unexpected method")
            return httpx.Response(200, json={"ok": True, "result": result})

        self.http = httpx.AsyncClient(transport=httpx.MockTransport(serve), trust_env=False)
        self.addAsyncCleanup(self.http.aclose)
        self.bale = bt.Bot("BALE_SYNTHETIC", http_client=self.http)
        self.telegram = bt.Bot("TG_SYNTHETIC", platform="telegram", http_client=self.http)

    async def test_native_both_providers_saved_contact_and_static_map_exact_reply(self):
        for bot, host, topic in ((self.bale, "tapi.bale.ai", None),
                                 (self.telegram, "api.telegram.org", 7)):
            handle = bt.MessageHandle(bot, chat_id=42, message_id=9, thread_id=topic)
            before = len(self.calls)
            contact = await handle.reply_contact("000000", "Demo", last_name="Support")
            location = await handle.reply_location(0, 0, horizontal_accuracy=0.0)
            self.assertEqual((contact.chat_id, contact.message_id), (42, 21))
            self.assertEqual(contact.contact.phone_number, "000000")
            self.assertEqual((location.location.latitude, location.location.longitude), (0.0, 0.0))
            shared = {"chat_id": 42}
            if topic is None:
                shared["reply_to_message_id"] = 9
            else:
                shared.update({"message_thread_id": 7, "reply_parameters": {"message_id": 9}})
            self.assertEqual(self.calls[before:], [
                (host, "sendContact", {**shared, "phone_number": "000000", "first_name": "Demo",
                                        "last_name": "Support"}),
                (host, "sendLocation", {**shared, "latitude": 0, "longitude": 0, "horizontal_accuracy": 0.0}),
            ])
            self.assertEqual((handle.chat_id, handle.message_id, handle.thread_id), (42, 9, topic))

    async def test_native_integer_contact_conversion_and_optional_markup(self):
        keyboard = bt.InlineKeyboard().row(bt.InlineButton.callback("OK", "ok"))
        for bot, host, phone in ((self.bale, "tapi.bale.ai", 123),
                                  (self.telegram, "api.telegram.org", "123")):
            handle = bt.MessageHandle(bot, chat_id=42, message_id=9)
            before = len(self.calls)
            await handle.reply_contact(123, "Demo", reply_markup=keyboard)
            await handle.reply_location(0.0, 0.0, reply_markup=keyboard, horizontal_accuracy=1500)
            reply = {"reply_to_message_id": 9} if bot is self.bale else {"reply_parameters": {"message_id": 9}}
            self.assertEqual(self.calls[before:], [
                (host, "sendContact", {"chat_id": 42, "phone_number": phone, "first_name": "Demo",
                                       "reply_markup": keyboard.to_dict(), **reply}),
                (host, "sendLocation", {"chat_id": 42, "latitude": 0.0, "longitude": 0.0,
                                        "horizontal_accuracy": 1500, "reply_markup": keyboard.to_dict(), **reply}),
            ])

    async def test_native_preflight_and_saved_bale_topic_reject_before_io(self):
        for bot in (self.bale, self.telegram):
            handle = bt.MessageHandle(bot, chat_id=42, message_id=9)
            for phone in (False, None, "", " ", 0):
                with self.assertRaises((TypeError, ValueError)):
                    await handle.reply_contact(phone, "Demo")
            for first_name in (False, "", " ", None, "SYNTHETIC\ud800"):
                with self.assertRaises((TypeError, ValueError)):
                    await handle.reply_contact("000000", first_name)
            for latitude, longitude in ((False, 0), (91, 0), (0, -181), (float("nan"), 0), (0, "0")):
                with self.assertRaises((TypeError, ValueError)):
                    await handle.reply_location(latitude, longitude)
            for accuracy in (False, -1, 1501):
                with self.assertRaises((TypeError, ValueError)):
                    await handle.reply_location(0, 0, horizontal_accuracy=accuracy)
            with self.assertRaises(TypeError):
                await handle.reply_location(0, 0, live_period=60)
            with self.assertRaises(TypeError):
                await handle.reply_contact("000000", "Demo", reply_to_message_id=99)
            with self.assertRaises(TypeError):
                await handle.reply_location(0, 0, chat_id=99)
            for action in (handle.reply_contact("000000", "Demo", reply_markup=[]),
                           handle.reply_location(0, 0, reply_markup=[])):
                with self.assertRaises(TypeError):
                    await action
        bale_topic = bt.MessageHandle(self.bale, chat_id=42, message_id=9, thread_id=7)
        for action in (bale_topic.reply_contact("000000", "Demo"), bale_topic.reply_location(0, 0)):
            with self.assertRaisesRegex(ValueError, "Bale topic"):
                await action
        self.assertEqual(self.calls, [])

    async def test_bad_receipt_and_provider_errors_preserved_without_replay(self):
        for bot, topic in ((self.bale, None), (self.telegram, 7)):
            handle = bt.MessageHandle(bot, chat_id=42, message_id=9, thread_id=topic)
            bad_receipts = [False, {"message_id": 21, "chat": {"id": 99}},
                            {"message_id": True, "chat": {"id": 42}}]
            if topic is not None:
                bad_receipts.append({"message_id": 21, "chat": {"id": 42}, "message_thread_id": 8})
            for bad in bad_receipts:
                self.result_override = bad
                for action in (handle.reply_contact("000000", "Demo"), handle.reply_location(0, 0)):
                    before = len(self.calls)
                    with self.assertRaises(bt.ResponseError):
                        await action
                    self.assertEqual(len(self.calls), before + 1)
            self.status = 429
            for action in (handle.reply_contact("000000", "Demo"), handle.reply_location(0, 0)):
                before = len(self.calls)
                with self.assertRaises(bt.APIError) as caught:
                    await action
                self.assertEqual(caught.exception.retry_after, 7)
                self.assertEqual(len(self.calls), before + 1)
            self.status = 200

    async def test_custom_adapter_only_saved_required_kwargs_and_receipt_validation(self):
        class Legacy(bt.Bot):
            def __init__(self):
                self.calls = []

            async def send_contact(self, chat_id, phone_number, first_name, *, reply_to_message_id):
                self.calls.append(("contact", chat_id, phone_number, first_name, reply_to_message_id))
                return bt.Message.from_dict(self, {"message_id": 21, "chat": {"id": chat_id}})

            async def send_location(self, chat_id, latitude, longitude, *, reply_to_message_id):
                self.calls.append(("location", chat_id, latitude, longitude, reply_to_message_id))
                return bt.Message.from_dict(self, {"message_id": 22, "chat": {"id": chat_id}})

        legacy = Legacy()
        handle = bt.MessageHandle(legacy, chat_id=42, message_id=9)
        self.assertEqual((await handle.reply_contact("000000", "Demo")).message_id, 21)
        self.assertEqual((await handle.reply_location(0, 0)).message_id, 22)
        self.assertEqual(legacy.calls, [("contact", 42, "000000", "Demo", 9),
                                        ("location", 42, 0, 0, 9)])

        bound = bt.MessageHandle(self.telegram, chat_id=42, message_id=9, thread_id=7)
        wrong = bt.Message.from_dict(self.telegram, {"message_id": 21, "chat": {"id": 99}, "message_thread_id": 7})
        with patch.object(self.telegram, "send_contact", return_value=wrong) as send:
            with self.assertRaises(bt.ResponseError):
                await bound.reply_contact("000000", "Demo")
            send.assert_awaited_once_with(42, "000000", "Demo", reply_to_message_id=9, message_thread_id=7)
        primary = RuntimeError("synthetic primary")
        with patch.object(self.telegram, "send_location", side_effect=primary) as send:
            with self.assertRaises(RuntimeError) as caught:
                await bound.reply_location(0, 0)
            self.assertIs(caught.exception, primary)
            send.assert_awaited_once_with(42, 0, 0, reply_to_message_id=9, message_thread_id=7)
        self.assertEqual(self.calls, [])
