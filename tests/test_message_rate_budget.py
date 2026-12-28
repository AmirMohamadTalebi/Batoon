"""Local read-only quota counts and differential O(1) status preview."""
from collections import deque
from dataclasses import FrozenInstanceError
import random
import unittest
from unittest.mock import AsyncMock, patch

import batoon as bt

NS=1_000_000_000


class MessageRateBudgetTests(unittest.TestCase):
    def setUp(self):
        self.bot=AsyncMock(spec=bt.Bot)
        self.now=0
        clock=patch("batoon.message_rate_gate.monotonic_ns",side_effect=lambda:self.now)
        self.clock=clock.start()
        self.addCleanup(clock.stop)

    def message(self,chat=42,user=7):
        return bt.Message.from_dict(self.bot,{"message_id":1,"chat":{"id":chat},"from":{"id":user}})

    def snapshot(self,gate,chat=42,user=7):
        before={key:tuple(events) for key,events in gate._events.items()}
        watermark=gate._watermark
        report=gate.inspect_budget(chat_id=chat,user_id=user)
        self.assertEqual({key:tuple(events) for key,events in gate._events.items()},before)
        self.assertEqual(gate._watermark,watermark)
        return report

    def test_remaining_and_expiry_distinguish_admission_now(self):
        gate=bt.MessageRateGate(max_events=3,window_seconds=20)
        self.assertEqual(self.snapshot(gate),bt.MessageRateBudget("permitted",3,0,3,None))
        gate.admit(self.message())
        self.now=5*NS
        report=self.snapshot(gate)
        self.assertEqual(report,bt.MessageRateBudget("permitted",3,1,2,15))
        self.assertEqual(gate.inspect(chat_id=42,user_id=7).retry_after_seconds,None)
        self.assertNotIn("42",repr(report))
        self.assertNotIn("7",repr(report))
        with self.assertRaises(FrozenInstanceError):
            report.remaining=3
        gate.admit(self.message())
        self.now=7*NS
        gate.admit(self.message())
        self.now=19*NS+1
        self.assertEqual(self.snapshot(gate),bt.MessageRateBudget("limited",3,3,0,1))
        self.assertEqual(gate.inspect(chat_id=42,user_id=7).retry_after_seconds,1)
        self.now=20*NS
        self.assertEqual(self.snapshot(gate),bt.MessageRateBudget("permitted",3,2,1,5))
        self.now=25*NS
        self.assertEqual(self.snapshot(gate),bt.MessageRateBudget("permitted",3,1,2,2))
        self.now=27*NS
        self.assertEqual(self.snapshot(gate),bt.MessageRateBudget("permitted",3,0,3,None))
        self.assertEqual(gate._watermark,7*NS)
        self.assertEqual(self.bot.mock_calls,[])

    def test_capacity_is_unknown_not_quota_exhaustion_and_no_implicit_prune(self):
        gate=bt.MessageRateGate(max_events=2,window_seconds=1,max_keys=1)
        gate.admit(self.message())
        self.assertEqual(self.snapshot(gate,user=8),bt.MessageRateBudget("capacity",2,None,None,None))
        self.now=NS
        self.assertEqual(self.snapshot(gate,user=8),bt.MessageRateBudget("capacity",2,None,None,None))
        self.assertEqual(self.snapshot(gate),bt.MessageRateBudget("permitted",2,0,2,None))
        self.assertEqual(gate.prune(),1)
        self.assertEqual(self.snapshot(gate,user=8),bt.MessageRateBudget("permitted",2,0,2,None))
        self.assertEqual(gate._events,{})
        self.assertEqual(self.bot.mock_calls,[])

    def test_exact_identifiers_and_invalid_clock_do_not_mutate_or_consume(self):
        gate=bt.MessageRateGate(max_events=1,window_seconds=10)
        for chat,user in ((True,7),(42,False),(42,"7"),(2**63,7),(42,-2**63-1)):
            with self.assertRaises((ValueError,TypeError)):
                gate.inspect_budget(chat_id=chat,user_id=user)
        self.clock.assert_not_called()
        self.now=NS
        gate.admit(self.message())
        for clock in (True,-1,0,2**63,0.5):
            self.now=clock
            with self.assertRaises(ValueError):
                self.snapshot(gate)
            self.assertEqual(gate._watermark,NS)
            self.assertEqual(tuple(gate._events[(42,7)]),(NS,))

    def test_differential_public_sequence_randomized_mixed_expiry_and_noop(self):
        rng=random.Random(92157)
        for limit in (1,2,4,32,128):
            self.now=0
            gate=bt.MessageRateGate(max_events=limit,window_seconds=3,max_keys=4)
            for _ in range(500):
                self.now+=rng.choice((0,1,NS//4,NS,3*NS))
                user=rng.randrange(1,7)
                if rng.randrange(3)==0:
                    gate.admit(self.message(user=user))
                elif rng.randrange(10)==0:
                    gate.prune()
                events=gate._events.get((42,user))
                cutoff=self.now-3*NS
                if events is None and len(gate._events)>=4:
                    expected=("capacity",None,None,None)
                else:
                    live=[stamp for stamp in (events or ()) if stamp>cutoff]
                    expiry=((live[0]+3*NS-self.now+NS-1)//NS if live else None)
                    expected=("limited" if len(live)>=limit else "permitted",len(live),limit-len(live),expiry)
                report=self.snapshot(gate,user=user)
                self.assertEqual((report.status,report.used,report.remaining,report.next_expiry_after_seconds),expected)
                decision=gate.inspect(chat_id=42,user_id=user)
                self.assertEqual(decision.status,expected[0])
                self.assertEqual(decision.retry_after_seconds,expected[3] if expected[0]=="limited" else None)

    def test_full_max_capacity_boundary_exact_and_same_tick(self):
        gate=bt.MessageRateGate(max_events=128,window_seconds=1,max_keys=1)
        for _ in range(128):
            self.assertEqual(gate.admit(self.message()).status,"permitted")
        self.now=NS-1
        self.assertEqual(self.snapshot(gate),bt.MessageRateBudget("limited",128,128,0,1))
        self.assertEqual(gate.inspect(chat_id=42,user_id=7).retry_after_seconds,1)
        self.now=NS
        self.assertEqual(self.snapshot(gate),bt.MessageRateBudget("permitted",128,0,128,None))
        self.assertEqual(gate.inspect(chat_id=42,user_id=7).status,"permitted")

    def test_overlength_private_fallback_preserves_old_scan(self):
        gate=bt.MessageRateGate(max_events=2,window_seconds=3)
        self.now=4*NS
        gate._events[(42,7)]=deque((0,1*NS,2*NS,3*NS))
        self.assertEqual(gate.inspect(chat_id=42,user_id=7).retry_after_seconds,1)
        self.assertEqual(self.snapshot(gate),bt.MessageRateBudget("limited",2,2,0,1))
        self.now=5*NS
        self.assertEqual(gate.inspect(chat_id=42,user_id=7).status,"permitted")
        self.assertEqual(self.snapshot(gate),bt.MessageRateBudget("permitted",2,1,1,1))

    def test_custom_private_deque_retains_old_iterator_and_does_not_read_length_hooks(self):
        gate=bt.MessageRateGate(max_events=2,window_seconds=10)
        class CustomQueue(deque):
            def __len__(self):
                raise AssertionError("legacy inspect did not call a custom length hook")
            def __getitem__(self,index):
                raise AssertionError("legacy inspect did not index a custom queue")
            def __iter__(self):
                return iter((0,0))
        gate._events[(42,7)]=CustomQueue()
        self.now=9*NS
        self.assertEqual(gate.inspect(chat_id=42,user_id=7).retry_after_seconds,1)
        self.assertEqual(gate.inspect_budget(chat_id=42,user_id=7),bt.MessageRateBudget("limited",2,2,0,1))
        self.now=10*NS
        self.assertEqual(gate.inspect(chat_id=42,user_id=7).status,"permitted")
        self.assertEqual(gate.inspect_budget(chat_id=42,user_id=7),bt.MessageRateBudget("permitted",2,0,2,None))
