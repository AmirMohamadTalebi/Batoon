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
