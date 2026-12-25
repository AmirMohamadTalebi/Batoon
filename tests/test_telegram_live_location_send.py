"""Deferred offline fixtures for explicit Telegram live-location start options."""
import json
import unittest
from unittest.mock import AsyncMock

import httpx
import batoon as bt


class TelegramLiveLocationSendTests(unittest.IsolatedAsyncioTestCase):
    async def test_native_static_and_live_location_wire_and_bound_wrappers(self):
        requests = []

        def fake_api(request):
            operation = request.url.path.rsplit("/", 1)[-1]
            body = json.loads(request.content)
            requests.append((request.url.host, operation, body))
            location = {key: body[key] for key in ("latitude", "longitude", "horizontal_accuracy",
                                                   "live_period", "heading", "proximity_alert_radius") if key in body}
            return httpx.Response(200, json={"ok": True, "result": {
                "message_id": 88, "chat": {"id": body["chat_id"], "type": "private"}, "location": location,
            }})

        async with httpx.AsyncClient(transport=httpx.MockTransport(fake_api), trust_env=False) as http:
            bale = bt.Bot("BALE_SYNTHETIC", http_client=http)
            telegram = bt.Bot("10:TG_SYNTHETIC", http_client=http, platform="telegram")
            await bale.send_location(42, 12, 23)
            await telegram.send_location(42, 12, 23)
            live = await telegram.send_location(42, 12, 23, live_period=60, heading=1,
                                                proximity_alert_radius=100000, horizontal_accuracy=10)
            self.assertEqual(live.location.live_period, 60)
            self.assertEqual(live.location.heading, 1)
            self.assertEqual(live.location.proximity_alert_radius, 100000)
            message = bt.Message.from_dict(telegram, {"message_id": 7, "chat": {"id": 42, "type": "private"}})
            await message.reply_location(12, 23, live_period=86400, heading=360)
            await message.answer_location(12, 23, live_period=2147483647, proximity_alert_radius=1)
        point = {"chat_id": 42, "latitude": 12, "longitude": 23}
        self.assertEqual(requests, [
            ("tapi.bale.ai", "sendLocation", point),
            ("api.telegram.org", "sendLocation", point),
            ("api.telegram.org", "sendLocation", {**point, "live_period": 60, "heading": 1,
                                                "proximity_alert_radius": 100000, "horizontal_accuracy": 10}),
            ("api.telegram.org", "sendLocation", {**point, "live_period": 86400, "heading": 360,
                                                "reply_parameters": {"message_id": 7}}),
            ("api.telegram.org", "sendLocation", {**point, "live_period": 2147483647, "proximity_alert_radius": 1}),
        ])

    async def test_invalid_live_location_options_never_send_or_track(self):
        invalid = (
            {"heading": 1}, {"proximity_alert_radius": 1},
            {"live_period": 59}, {"live_period": 86401}, {"live_period": 2147483648},
            {"live_period": 0}, {"live_period": True}, {"live_period": 60.0},
            {"live_period": 60, "heading": 0}, {"live_period": 60, "heading": 361},
            {"live_period": 60, "heading": True}, {"live_period": 60, "proximity_alert_radius": 0},
            {"live_period": 60, "proximity_alert_radius": 100001},
            {"live_period": 60, "proximity_alert_radius": 1.0},
        )
        async with httpx.AsyncClient(transport=httpx.MockTransport(lambda request: self.fail("unexpected request")),
                                     trust_env=False) as http:
            telegram = bt.Bot("10:TG_SYNTHETIC", http_client=http, platform="telegram")
            bale = bt.Bot("BALE_SYNTHETIC", http_client=http)
            message = bt.Message.from_dict(telegram, {"message_id": 7, "chat": {"id": 42, "type": "private"}})
            for options in invalid:
                for invoke in (
                    lambda: telegram.send_location(42, 0, 0, **options),
                    lambda: message.answer_location(0, 0, **options),
                    lambda: message.reply_location(0, 0, **options),
                ):
                    with self.assertRaises((ValueError, TypeError)):
                        await invoke()
            for options in ({"live_period": 60}, {"heading": 1}, {"proximity_alert_radius": 1}):
                with self.assertRaisesRegex(ValueError, "only for Telegram"):
                    await bale.send_location(42, 0, 0, **options)

    async def test_legacy_bound_adapter_receives_no_new_optional_keywords_by_default(self):
        bot = AsyncMock(spec=bt.Bot)
        message = bt.Message(7, bt.Chat(42), None, {}, bot)
        await message.answer_location(0, 0)
        bot.send_location.assert_awaited_once_with(42, 0, 0, horizontal_accuracy=None, reply_markup=None)
        bot.send_location.reset_mock()
        await message.reply_location(0, 0)
        bot.send_location.assert_awaited_once_with(42, 0, 0, horizontal_accuracy=None,
                                                  reply_to_message_id=7, reply_markup=None)
        bot.send_location.reset_mock()
        with self.assertRaisesRegex(ValueError, "only for Telegram"):
            await message.reply_location(0, 0, live_period=60)
        bot.send_location.assert_not_awaited()
