"""Deferred saved message address snapshot fixtures."""
import json
import unittest
from unittest.mock import patch

import batoon as bt


class MessageHandleSnapshotTests(unittest.IsolatedAsyncioTestCase):
    async def test_roundtrip_explicit_bot_and_no_io(self):
        async with bt.Bot("synthetic-original") as original, bt.Bot("synthetic-restored") as restored:
            with patch.object(original, "call") as old, patch.object(restored, "call", return_value=True) as new:
                handle = bt.MessageHandle(original, chat_id=-42, message_id=8, thread_id=3)
                expected = {"schema_version": 1, "chat_id": -42, "message_id": 8, "thread_id": 3}
                payload = handle.to_dict()
                self.assertEqual(payload, expected)
                self.assertNotIn("synthetic", json.dumps(payload))
                captured = bt.MessageHandle.from_dict(restored, json.loads(json.dumps(payload)))
                payload["chat_id"] = 44
                self.assertEqual(captured.to_dict(), expected)
                old.assert_not_awaited()
                new.assert_not_awaited()
                self.assertTrue(await captured.edit_text("updated"))
                new.assert_awaited_once_with("editMessageText", chat_id=-42, message_id=8, text="updated")
                old.assert_not_awaited()

    async def test_closed_shape_and_strict_ids(self):
        async with bt.Bot("synthetic") as bot:
            base = bt.MessageHandle(bot, chat_id=-42, message_id=8).to_dict()
            self.assertIsNone(bt.MessageHandle.from_dict(bot, base).thread_id)
            invalid = [None, [], {**base, "extra": 1}, {key: value for key, value in base.items() if key != "thread_id"},
                       {**base, "schema_version": True}, {**base, "schema_version": 2},
                       {**base, "chat_id": True}, {**base, "message_id": 2**63},
                       {**base, "thread_id": "3"}, {**base, "thread_id": -(2**63)-1}]
            with patch.object(bot, "call") as call:
                for payload in invalid:
                    with self.subTest(payload=payload):
                        with self.assertRaises((TypeError, ValueError)):
                            bt.MessageHandle.from_dict(bot, payload)
                call.assert_not_awaited()

    async def test_telegram_roundtrip_and_cross_platform_rejection(self):
        async with (
            bt.Bot("synthetic-original", platform="telegram") as original,
            bt.Bot("synthetic-restored", platform="telegram") as restored,
            bt.Bot("synthetic-bale") as bale,
        ):
            with patch.object(original, "call") as old, patch.object(restored, "call", return_value=True) as new, patch.object(bale, "call") as bale_call:
                handle = bt.MessageHandle(original, chat_id=-42, message_id=8, thread_id=3)
                expected = {"schema_version": 2, "platform": "telegram", "chat_id": -42,
                            "message_id": 8, "thread_id": 3}
                payload = handle.to_dict()
                self.assertEqual(payload, expected)
                self.assertNotIn("synthetic", json.dumps(payload))
                captured = bt.MessageHandle.from_dict(restored, json.loads(json.dumps(payload)))
                self.assertEqual(captured.to_dict(), expected)
                bale_payload = bt.MessageHandle(bale, chat_id=-42, message_id=8).to_dict()
                self.assertEqual(bale_payload["schema_version"], 1)
                self.assertNotIn("platform", bale_payload)
                for target, wrong_snapshot in ((bale, payload), (restored, bale_payload)):
                    with self.assertRaisesRegex(ValueError, "different bot platform"):
                        bt.MessageHandle.from_dict(target, wrong_snapshot)
                invalid = [
                    {**payload, "schema_version": 1},
                    {**payload, "schema_version": True},
                    {**payload, "schema_version": 3},
                    {**payload, "platform": "bale"},
                    {**payload, "platform": "Telegram"},
                    {**payload, "platform": 1},
                    {**payload, "extra": 1},
                    {**payload, "thread_id": True},
                    {key: value for key, value in payload.items() if key != "platform"},
                ]
                for malformed in invalid:
                    with self.subTest(malformed=malformed), self.assertRaises((ValueError, TypeError)):
                        bt.MessageHandle.from_dict(restored, malformed)
                old.assert_not_awaited()
                new.assert_not_awaited()
                bale_call.assert_not_awaited()
                self.assertTrue(await captured.edit_text("updated"))
                new.assert_awaited_once_with("editMessageText", chat_id=-42, message_id=8, text="updated")
                old.assert_not_awaited()
                bale_call.assert_not_awaited()

    def test_legacy_subclass_does_not_invoke_custom_platform_or_dict_descriptor(self):
        class LegacyBot(bt.Bot):
            def __init__(self):
                pass

            @property
            def _platform(self):
                raise AssertionError("inspect native stored platform only")

            @property
            def __dict__(self):
                raise AssertionError("inspect native Bot dictionary directly")

        bot = LegacyBot()
        expected = {"schema_version": 1, "chat_id": -42, "message_id": 8, "thread_id": None}
        handle = bt.MessageHandle(bot, chat_id=-42, message_id=8)
        self.assertEqual(handle.to_dict(), expected)
        self.assertEqual(bt.MessageHandle.from_dict(bot, expected).to_dict(), expected)
