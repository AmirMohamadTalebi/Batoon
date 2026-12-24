import unittest
from unittest.mock import AsyncMock, patch

import batoon as bt


class ParseUpdateBatchTests(unittest.TestCase):
    def setUp(self):
        self.bot = AsyncMock(spec=bt.Bot)
        self.app = bt.App(self.bot)

    def test_native_all_lanes_caller_order_and_raw_references(self):
        body = {"message_id": 1, "chat": {"id": 42}, "text": "sample"}
        pay = {"id": "invoice", "from": {"id": 7}, "currency": "IRR", "total_amount": 10,
               "invoice_payload": "synthetic"}
        payloads = [
            {"update_id": 17, "message": body},
            {"update_id": 1, "edited_message": body},
            {"update_id": 2**1024, "callback_query": {"id": "click", "data": "button"}},
            {"update_id": 4, "pre_checkout_query": pay},
            {"update_id": 0, "future": {}},
        ]
        updates = self.app.parse_update_batch(payloads)
        self.assertIsInstance(updates, tuple)
        self.assertEqual([u.update_id for u in updates], [17, 1, 2**1024, 4, 0])
        self.assertEqual([u.kind for u in updates], ["message", "edited_message", "callback_query", "pre_checkout_query", "unknown"])
        for update, payload in zip(updates, payloads):
            self.assertIs(update.raw, payload)
        self.assertIs(updates[0].message._bot, self.bot)
        self.assertIs(updates[1].edited_message._bot, self.bot)
        self.assertIs(updates[2].callback_query._bot, self.bot)
        self.assertIs(updates[3].pre_checkout_query.bot, self.bot)
        payloads.clear()
        self.assertEqual(len(updates), 5)
        self.assertFalse(self.bot.mock_calls)

    def test_all_preflight_before_binding_and_duplicate_neutral(self):
        class Hostile(dict):
            def get(self, *args):
                raise AssertionError("custom mapping accessed")
        valid = {"update_id": 17, "future": "PRIVATE"}
        for later in (
            {"update_id": 18, "message": {}},
            {"update_id": 18, 1: "PRIVATE"},
            {"update_id": 18, "callback_query": {"id": "PRIVATE\ud800"}},
            Hostile(update_id=18), [],
            valid, dict(valid), {"update_id": 17, "other": "PRIVATE"},
        ):
            with patch.object(bt.Update, "from_dict", side_effect=AssertionError("early typed binding")):
                with self.assertRaises(ValueError) as caught:
                    self.app.parse_update_batch([valid, later])
            self.assertNotIn("PRIVATE", str(caught.exception))
            self.assertNotIn("17", str(caught.exception))
        self.assertFalse(self.bot.mock_calls)

    def test_plain_list_and_count_bounds(self):
        class CustomList(list):
            pass
        for invalid in (None, (), {}, CustomList()):
            with self.assertRaises(TypeError):
                self.app.parse_update_batch(invalid)
        with patch.object(bt.Update, "from_dict", side_effect=AssertionError("no binding expected")):
            self.assertEqual(self.app.parse_update_batch([]), ())
            with self.assertRaises(ValueError):
                self.app.parse_update_batch([{"update_id": idx} for idx in range(101)])
        payloads = [{"update_id": idx} for idx in reversed(range(100))]
        self.assertEqual([u.update_id for u in self.app.parse_update_batch(payloads)], list(reversed(range(100))))
        self.assertFalse(self.bot.mock_calls)

    def test_new_path_does_not_invoke_custom_single_parser_or_dispatch(self):
        class CustomApp(bt.App):
            def parse_update(self, payload):
                raise AssertionError("custom single parser called")
        app = CustomApp(self.bot)
        with patch.object(bt.App, "dispatch", side_effect=AssertionError("dispatch called")),              patch.object(bt.App, "dispatch_with_receipt", side_effect=AssertionError("receipt called")):
            update, = app.parse_update_batch([{"update_id": 2}])
            self.assertEqual(update.kind, "unknown")
        self.assertFalse(self.bot.mock_calls)
