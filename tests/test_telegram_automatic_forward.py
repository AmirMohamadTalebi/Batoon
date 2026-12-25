"""Deferred offline fixtures for the Telegram automatic-forward indicator."""
import unittest

import httpx
import batoon as bt


class TelegramAutomaticForwardTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        client = httpx.AsyncClient(transport=httpx.MockTransport(
            lambda request: self.fail("automatic-forward inspection must not send requests")
        ), trust_env=False)
        self.addAsyncCleanup(client.aclose)
        self.telegram = bt.Bot("10:TG_SYNTHETIC", http_client=client, platform="telegram")
        self.bale = bt.Bot("BALE_SYNTHETIC", http_client=client)

    def message(self, bot, **extra):
        return bt.Message.from_dict(bot, {
            "message_id": 7, "chat": {"id": 42}, "from": {"id": 19, "first_name": "Fixture", "is_bot": False},
            "contact": {"phone_number": "SYNTHETIC", "first_name": "Synthetic", "user_id": 19},
            **extra,
        })

    async def test_true_and_present_malformed_markers_fail_closed_on_telegram(self):
        for value in (True, False, 0, 1, "", "true", [], {}, None):
            msg = self.message(self.telegram, is_automatic_forward=value)
            self.assertIs(msg.is_automatic_forward, True if value is True else None)
            self.assertIs(bt.filters.automatic_forward.matches(msg), value is True)
            self.assertFalse(bt.filters.no_forward_metadata.matches(msg))
            self.assertFalse(bt.filters.sender_contact.matches(msg))
            self.assertFalse(bt.filters.forwarded.matches(msg))
            self.assertIsNone(msg.forward_origin)
            self.assertEqual(msg.sender_id, 19)
            self.assertIs(msg.raw["is_automatic_forward"], value)
        for extra in ({},):
            msg = self.message(self.telegram, **extra)
            self.assertIsNone(msg.is_automatic_forward)
            self.assertFalse(bt.filters.automatic_forward.matches(msg))
            self.assertTrue(bt.filters.no_forward_metadata.matches(msg))
            self.assertTrue(bt.filters.sender_contact.matches(msg))

    async def test_bale_ignores_marker_and_ordinary_origin_stays_independent(self):
        msg = self.message(self.bale, is_automatic_forward=True)
        self.assertIsNone(msg.is_automatic_forward)
        self.assertFalse(bt.filters.automatic_forward.matches(msg))
        self.assertTrue(bt.filters.no_forward_metadata.matches(msg))
        self.assertTrue(bt.filters.sender_contact.matches(msg))
        origin = {"type": "channel", "date": 1, "chat": {"id": -8, "type": "channel"}, "message_id": 9}
        for marker in (True, None):
            msg = self.message(self.telegram, is_automatic_forward=marker, forward_origin=origin)
            self.assertTrue(bt.filters.forwarded.matches(msg))
            self.assertIs(bt.filters.automatic_forward.matches(msg), marker is True)
            self.assertFalse(bt.filters.no_forward_metadata.matches(msg))
            self.assertFalse(bt.filters.sender_contact.matches(msg))

    async def test_unsafe_raw_keys_and_subclasses_do_not_run_lookup_hooks(self):
        class HostileKey:
            def __hash__(self):
                return hash("is_automatic_forward")

            def __eq__(self, other):
                raise AssertionError("custom key was compared")

        class HostileDict(dict):
            def get(self, *args):
                raise AssertionError("custom mapping was accessed")

        for raw in ({HostileKey(): True}, HostileDict(is_automatic_forward=True)):
            msg = bt.Message(7, bt.Chat(42), None, raw, self.telegram)
            self.assertIsNone(msg.is_automatic_forward)
            self.assertFalse(bt.filters.automatic_forward.matches(msg))
            self.assertFalse(bt.filters.no_forward_metadata.matches(msg))
            self.assertFalse(bt.filters.sender_contact.matches(msg))
