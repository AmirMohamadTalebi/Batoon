"""Deferred, offline-only typed dispatch lane shape regression cases."""
from dataclasses import replace
import unittest
from unittest.mock import AsyncMock

import batoon as bt


class TypedDispatchLaneShapeTests(unittest.IsolatedAsyncioTestCase):
    async def test_invalid_typed_message_never_reaches_fallback(self):
        bot = AsyncMock(spec=bt.Bot)
        app = bt.App(bot)
        fallback = AsyncMock()
        app.on_message(fallback)
        wire = {"message_id": 2, "chat": {"id": 3}, "text": "synthetic"}
        valid = bt.Message.from_dict(bot, wire)
        invalid_wire = {"update_id": 5, "message": {**wire, "text": {"PRIVATE-MARKER": 1}}}
        decoded = bt.Update.from_dict(bot, invalid_wire)
        self.assertIsNone(decoded.message.text)
        self.assertEqual(decoded.kind, "invalid")
        malformed = (
            bt.Update(5, replace(valid, message_id=False), {}),
            bt.Update(5, replace(valid, text={"PRIVATE-MARKER": 1}), {}),
            decoded,
            bt.Update(5, object(), {}),
            bt.Update(5, None, {}, object()),
            bt.Update(5, valid, []),
        )
        for update in malformed:
            with self.assertRaises(ValueError) as error:
                await app.dispatch(update)
            self.assertNotIn("PRIVATE-MARKER", str(error.exception))
        fallback.assert_not_awaited()
        self.assertFalse(bot.mock_calls)
        await app.dispatch(bt.Update(5, valid, {}))
        fallback.assert_awaited_once_with(valid)
