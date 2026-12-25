"""Deferred, synthetic shared-location metadata fixtures; no real location or I/O."""
import unittest

import httpx
import batoon as bt


class TelegramLocationMetadataTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        client = httpx.AsyncClient(transport=httpx.MockTransport(
            lambda request: self.fail("location inspection must not send requests")
        ), trust_env=False)
        self.addAsyncCleanup(client.aclose)
        self.telegram = bt.Bot("10:TG_SYNTHETIC", http_client=client, platform="telegram")
        self.bale = bt.Bot("BALE_SYNTHETIC", http_client=client)

    def message(self, bot, **extra):
        return bt.Message.from_dict(bot, {
            "message_id": 7, "chat": {"id": 42},
            "location": {"latitude": 0, "longitude": 0, **extra},
        })

    async def test_reported_metadata_keeps_raw_and_repr_private(self):
        message = self.message(self.telegram, horizontal_accuracy=123.25, live_period=123456,
                               heading=217, proximity_alert_radius=56789)
        location = message.location
        self.assertEqual((location.latitude, location.longitude), (0.0, 0.0))
        self.assertEqual((location.horizontal_accuracy, location.live_period, location.heading,
                          location.proximity_alert_radius), (123.25, 123456, 217, 56789))
        self.assertEqual(message.raw["location"]["heading"], 217)
        self.assertEqual(repr(location), "Location()")
        self.assertTrue(bt.filters.location.matches(message))
        maximum = self.message(self.telegram, horizontal_accuracy=1500, live_period=0x7FFFFFFF,
                               heading=360, proximity_alert_radius=100000).location
        self.assertEqual((maximum.horizontal_accuracy, maximum.live_period, maximum.heading,
                          maximum.proximity_alert_radius), (1500.0, 0x7FFFFFFF, 360, 100000))
        minimum = self.message(self.telegram, horizontal_accuracy=0, live_period=1, heading=1,
                               proximity_alert_radius=1).location
        self.assertEqual((minimum.horizontal_accuracy, minimum.live_period, minimum.heading,
                          minimum.proximity_alert_radius), (0.0, 1, 1, 1))

    async def test_malformed_optional_values_do_not_remove_valid_point(self):
        bad_values = {
            "horizontal_accuracy": (True, "1", -1, 1501, float("nan"), float("inf"), {}, 10**400),
            "live_period": (False, "60", 60.0, 0, -1, 0x80000000, []),
            "heading": (True, "1", 1.0, 0, -1, 361, {}),
            "proximity_alert_radius": (False, "1", 1.0, 0, -1, 100001, []),
        }
        for field, values in bad_values.items():
            for value in values:
                message = self.message(self.telegram, **{field: value})
                self.assertIsNone(getattr(message.location, field))
                self.assertTrue(bt.filters.location.matches(message))
                self.assertIs(message.raw["location"][field], value)
        self.assertIsNone(self.message(self.telegram).location.live_period)
        self.assertIsNone(self.message(self.telegram, live_period=None).location.live_period)
        self.assertIsNone(self.message(self.telegram, latitude=True).location)

    async def test_bale_ignores_telegram_extra_metadata_and_constructor_compatible(self):
        item = self.message(self.bale, horizontal_accuracy=15, live_period=90,
                            heading=120, proximity_alert_radius=5).location
        self.assertEqual(item, bt.Location(0.0, 0.0))
        self.assertIsNone(item.horizontal_accuracy)
        self.assertIsNone(item.live_period)
        self.assertIsNone(item.heading)
        self.assertIsNone(item.proximity_alert_radius)
        with self.assertRaises(TypeError):
            bt.Location(0, 0, 1)

    async def test_hostile_telegram_location_mapping_is_not_read(self):
        class HostileKey:
            def __hash__(self):
                return hash("horizontal_accuracy")

            def __eq__(self, other):
                raise AssertionError("custom key was compared")

        message = bt.Message(7, bt.Chat(42), None, {"location": {
            "latitude": 0, "longitude": 0, HostileKey(): 20,
        }}, self.telegram)
        self.assertIsNone(message.location)
        self.assertFalse(bt.filters.location.matches(message))
