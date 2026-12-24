import unittest
from unittest.mock import AsyncMock
import batoon as bt

FIELDS = ("forward_from", "forward_from_chat", "forward_from_message_id", "forward_date", "forward_origin")

def event(**extra):
    return {"update_id": 1, "message": {"message_id": 2, "chat": {"id": 42}, **extra}}

class NoForwardMetadataTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.bot = AsyncMock(spec=bt.Bot)
        self.app = bt.App(self.bot)

    def message(self, **extra):
        return bt.Message.from_dict(self.bot, event(**extra)["message"])

    def test_absence_null_and_nested_metadata_do_not_infer_origin(self):
        f = bt.filters.no_forward_metadata
        self.assertTrue(f.matches(self.message()))
        raw = {key: None for key in FIELDS}
        m = self.message(**raw, sender_chat={"id": 7}, reply_to_message={"message_id": 3, "chat": {"id": 42}, "forward_date": 1})
        self.assertTrue(f.matches(m))
        self.assertEqual({key:m.raw[key] for key in FIELDS}, raw)
        self.assertEqual(self.bot.mock_calls, [])

    def test_all_explicit_markers_fail_closed_even_malformed(self):
        for key in FIELDS:
            for value in (False, 0, "", [], {}, "opaque"):
                m = self.message(**{key:value})
                self.assertFalse(bt.filters.no_forward_metadata.matches(m))
                self.assertIs(m.raw[key], value)
        malformed = self.message(forward_origin={"opaque": True})
        self.assertFalse(bt.filters.forwarded.matches(malformed))
        self.assertFalse(bt.filters.no_forward_metadata.matches(malformed))
        valid = self.message(forward_date=123)
        self.assertTrue(bt.filters.forwarded.matches(valid))
        self.assertFalse(bt.filters.no_forward_metadata.matches(valid))

    def test_raw_dict_required(self):
        class RawDict(dict):
            pass
        for raw in (None, [], RawDict()):
            m = bt.Message(2, bt.Chat(42), None, raw, self.bot)
            self.assertFalse(bt.filters.no_forward_metadata.matches(m))

    async def test_real_route_and_fallback(self):
        selected, fallback = AsyncMock(), AsyncMock()
        self.app.on_message(bt.filters.no_forward_metadata & bt.filters.text)(selected)
        self.app.on_message(fallback)
        await self.app.dispatch(event(text="answer"))
        await self.app.dispatch(event(text="answer", forward_origin=False))
        await self.app.dispatch(event(text="answer", forward_date=3))
        selected.assert_awaited_once()
        self.assertEqual(fallback.await_count, 2)
        self.assertEqual(self.bot.mock_calls, [])
