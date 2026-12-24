import unittest
from unittest.mock import AsyncMock, patch

import batoon as bt

NS = 1_000_000_000


class MessageRateGateInspectTests(unittest.TestCase):
    def setUp(self):
        self.bot = AsyncMock(spec=bt.Bot)
        self.now = 0
        clock = patch("batoon.message_rate_gate.monotonic_ns", side_effect=lambda: self.now)
        self.clock = clock.start()
        self.addCleanup(clock.stop)

    def message(self, *, chat=42, user=7):
        return bt.Message.from_dict(self.bot, {
            "message_id": 1, "chat": {"id": chat}, "from": {"id": user},
        })

    def test_preview_never_consumes_or_changes_queue_and_rounds_like_admit(self):
        gate = bt.MessageRateGate(max_events=2, window_seconds=10)
        for _ in range(3):
            self.assertEqual(gate.inspect(chat_id=42, user_id=7).status, "permitted")
        self.assertEqual(gate._events, {})
        self.assertIsNone(gate._watermark)
        gate.admit(self.message())
        self.now = 3*NS
        gate.admit(self.message())
        self.now = 7*NS+1
        decision = gate.inspect(chat_id=42, user_id=7)
        self.assertEqual((decision.status, decision.retry_after_seconds), ("limited", 3))
        self.assertEqual(gate._watermark, 3*NS)
        self.assertEqual(list(gate._events[(42, 7)]), [0, 3*NS])
        self.assertEqual(gate.admit(self.message()), decision)
        self.now = 10*NS
        self.assertEqual(gate.inspect(chat_id=42, user_id=7).status, "permitted")
        self.assertEqual(list(gate._events[(42, 7)]), [0, 3*NS])
        self.assertEqual(gate.admit(self.message()).status, "permitted")

    def test_capacity_expired_own_and_unrelated_and_no_watermark_advance(self):
        gate = bt.MessageRateGate(max_events=1, window_seconds=1, max_keys=1)
        gate.admit(self.message())
        self.now = NS
        self.assertEqual(gate.inspect(chat_id=42, user_id=8).status, "capacity")
        self.assertEqual(gate.inspect(chat_id=42, user_id=7).status, "permitted")
        self.assertEqual(gate._watermark, 0)
        self.assertEqual(list(gate._events[(42, 7)]), [0])
        self.assertEqual(gate.prune(), 1)
        self.assertEqual(gate.inspect(chat_id=42, user_id=8).status, "permitted")
        self.assertEqual(gate._events, {})
        self.now = 4*NS
        self.assertEqual(gate.inspect(chat_id=42, user_id=8).status, "permitted")
        self.now = 2*NS
        self.assertEqual(gate.admit(self.message(user=8)).status, "permitted")
        self.assertFalse(self.bot.mock_calls)

    def test_invalid_identifiers_before_clock_and_invalid_clock_no_mutation(self):
        gate = bt.MessageRateGate(max_events=1, window_seconds=10)
        for ids in ((True, 7), (42, "7"), (2**63, 7), (42, -(2**63)-1)):
            with self.assertRaises((TypeError, ValueError)):
                gate.inspect(chat_id=ids[0], user_id=ids[1])
        self.clock.assert_not_called()
        self.now = NS
        gate.admit(self.message())
        before = list(gate._events[(42, 7)])
        for clock in (True, -1, 0, 2**63):
            self.now = clock
            with self.assertRaises(ValueError):
                gate.inspect(chat_id=42, user_id=7)
            self.assertEqual(gate._watermark, NS)
            self.assertEqual(list(gate._events[(42, 7)]), before)
