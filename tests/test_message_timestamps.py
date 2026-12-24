"""Deferred offline regressions for documented Message timestamps."""
import unittest
from unittest.mock import AsyncMock

import httpx

import batoon as bt


def event(*, edited=False, **fields):
    body = {"message_id": 41, "chat": {"id": 82}, **fields}
    return {"update_id": 17, "edited_message" if edited else "message": body}


class MessageTimestampTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.bot = AsyncMock(spec=bt.Bot)
        self.app = bt.App(self.bot)

    def message(self, **fields):
        return bt.Message.from_dict(self.bot, event(**fields)["message"])

    def test_exact_reported_timestamps_independent_and_raw_unchanged(self):
        for value in (0, -1, 1_700_000_123, 2**53 + 17):
            raw = event(date=value, edit_date=value + 1, forward_date=value + 2)["message"]
            msg = bt.Message.from_dict(self.bot, raw)
            self.assertEqual((msg.date, msg.edit_date, msg.forward_date), (value, value + 1, value + 2))
            self.assertIs(msg.raw, raw)
            self.assertEqual(raw["date"], value)
            self.assertEqual(raw["edit_date"], value + 1)
        self.assertNotIn("1700000123", repr(self.message(date=1_700_000_123)))
        self.assertEqual(self.bot.mock_calls, [])

    def test_missing_and_malformed_fields_do_not_borrow_other_timestamps(self):
        class IntSubclass(int):
            pass
        for invalid in (None, True, False, "1700000123", 1.0, [], {}, IntSubclass(7)):
            msg = self.message(date=invalid, edit_date=5, forward_date=6)
            self.assertIsNone(msg.date)
            self.assertEqual(msg.edit_date, 5)
            self.assertEqual(msg.forward_date, 6)
            self.assertIs(msg.raw["date"], invalid)
            msg = self.message(date=5, edit_date=invalid, forward_date=6)
            self.assertEqual(msg.date, 5)
            self.assertIsNone(msg.edit_date)
        msg = self.message(forward_date=17)
        self.assertIsNone(msg.date)
        self.assertIsNone(msg.edit_date)
        self.assertEqual(msg.forward_date, 17)
        self.assertIsNone(self.message(date=8).edit_date)
        self.assertIsNone(self.message(edit_date=9).date)

    async def test_real_edited_and_normal_dispatch_preserve_optional_inspection(self):
        normal, edited = AsyncMock(), AsyncMock()
        self.app.on_message(normal)
        self.app.on_edited_message(edited)
        await self.app.dispatch(event(date=1_700_000_123, text="synthetic"))
        await self.app.dispatch(event(edited=True, date=1_700_000_123, edit_date=1_700_000_456))
        await self.app.dispatch(event(text="synthetic missing date"))
        await self.app.dispatch(event(edited=True, date=False, edit_date="malformed"))
        self.assertEqual([(call.args[0].date, call.args[0].edit_date) for call in normal.await_args_list],
                         [(1_700_000_123, None), (None, None)])
        self.assertEqual([(call.args[0].date, call.args[0].edit_date) for call in edited.await_args_list],
                         [(1_700_000_123, 1_700_000_456), (None, None)])
        self.assertEqual(self.bot.mock_calls, [])

    async def test_typed_send_receipt_reuses_same_message_accessor(self):
        calls = []

        def transport(request):
            calls.append(request.url.path.rsplit("/", 1)[-1])
            return httpx.Response(200, json={"ok": True, "result": {
                "message_id": 41, "chat": {"id": 82}, "date": 1_700_000_123, "text": "synthetic",
            }})

        async with httpx.AsyncClient(transport=httpx.MockTransport(transport), trust_env=False) as http:
            msg = await bt.Bot("TEST", http_client=http).send_text(82, "synthetic")
            self.assertEqual(msg.date, 1_700_000_123)
            self.assertIsNone(msg.edit_date)
            self.assertEqual(calls, ["sendMessage"])


if __name__ == "__main__":
    unittest.main()
