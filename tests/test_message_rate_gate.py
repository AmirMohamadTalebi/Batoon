"""Deferred synthetic local admission budget; no real service or timing."""
import copy
import pickle
import unittest
from dataclasses import FrozenInstanceError
from unittest.mock import AsyncMock, patch

import batoon as bt


NS = 1_000_000_000


class MessageRateGateTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.bot = AsyncMock(spec=bt.Bot)
        self.app = bt.App(self.bot)
        self.now = 0
        clock = patch("batoon.message_rate_gate.monotonic_ns", side_effect=lambda: self.now)
        self.clock = clock.start()
        self.addCleanup(clock.stop)

    def message(self, chat=82, user=71, **fields):
        return bt.Message.from_dict(self.bot, {
            "message_id": 1, "chat": {"id": chat}, "from": {"id": user}, **fields,
        })

    def assert_decision(self, gate, message, status, delay=None):
        decision = gate.admit(message)
        self.assertEqual((decision.status, decision.retry_after_seconds), (status, delay))
        return decision

    def test_sliding_boundary_rounded_delay_and_denial_no_consumption(self):
        gate = bt.MessageRateGate(max_events=2, window_seconds=10)
        message = self.message()
        self.assert_decision(gate, message, "permitted")
        self.now = 3*NS
        self.assert_decision(gate, message, "permitted")
        self.now = 7*NS+1
        self.assert_decision(gate, message, "limited", 3)
        self.now = 10*NS-1
        self.assert_decision(gate, message, "limited", 1)
        self.now = 10*NS
        self.assert_decision(gate, message, "permitted")
        self.now = 11*NS
        self.assert_decision(gate, message, "limited", 2)
        self.now = 13*NS
        self.assert_decision(gate, message, "permitted")

    def test_same_tick_and_isolation_by_current_user_chat_and_gate(self):
        first = bt.MessageRateGate(max_events=2, window_seconds=1)
        other = bt.MessageRateGate(max_events=2, window_seconds=1)
        message = self.message()
        self.assert_decision(first, message, "permitted")
        self.assert_decision(first, message, "permitted")
        self.assert_decision(first, message, "limited", 1)
        self.assert_decision(first, self.message(user=72), "permitted")
        self.assert_decision(first, self.message(chat=83), "permitted")
        self.assert_decision(other, message, "permitted")
        self.now = NS
        self.assert_decision(first, message, "permitted")
        self.assert_decision(first, message, "permitted")
        self.assert_decision(first, message, "limited", 1)

    def test_capacity_explicit_prune_and_forget_no_active_eviction(self):
        gate = bt.MessageRateGate(max_events=1, window_seconds=2, max_keys=2)
        first, second, third = (self.message(user=i) for i in (1, 2, 3))
        self.assert_decision(gate, first, "permitted")
        self.now = NS
        self.assert_decision(gate, second, "permitted")
        self.assert_decision(gate, third, "capacity")
        self.now = 2*NS
        # Unrelated expired key is not implicitly evicted.
        self.assert_decision(gate, third, "capacity")
        self.assertEqual(gate.prune(), 1)
        self.assertEqual(gate.prune(), 0)
        self.assert_decision(gate, third, "permitted")
        self.assert_decision(gate, second, "limited", 1)
        self.assertTrue(gate.forget(chat_id=82, user_id=2))
        self.assertFalse(gate.forget(chat_id=82, user_id=2))
        self.assert_decision(gate, first, "permitted")
        self.now = 4*NS
        self.assertEqual(gate.prune(), 2)

    def test_invalid_clock_reversal_and_no_state_change(self):
        gate = bt.MessageRateGate(max_events=1, window_seconds=5)
        message = self.message()
        self.now = 10*NS
        self.assert_decision(gate, message, "permitted")
        self.now = 11*NS
        self.assert_decision(gate, message, "limited", 4)
        for bad in (10*NS, -1, 2**63, True, 1.5, None):
            self.now = bad
            with self.assertRaises(ValueError):
                gate.admit(message)
            with self.assertRaises(ValueError):
                gate.prune()
        self.now = 11*NS
        self.assert_decision(gate, message, "limited", 4)
        self.now = 15*NS
        self.assert_decision(gate, message, "permitted")

    def test_no_current_actor_never_reads_clock_or_falls_back(self):
        gate = bt.MessageRateGate(max_events=1, window_seconds=10, max_keys=1)
        class DictSubclass(dict):
            pass
        for fields in (
            {"from": None, "forward_from": {"id": 71}},
            {"from": {}, "reply_to_message": {"message_id": 2, "chat":{"id":82}, "from":{"id":71}}},
            {"from": {"id": True}}, {"from": {"id": 2**63}}, {"from": {"id": -(2**63)-1}},
            {"from": DictSubclass(id=71)}, {"sender_chat": {"id":71}},
            {"sender_chat": False}, {"sender_chat": {}},
        ):
            self.assert_decision(gate, self.message(**fields), "no_current_actor")
        self.assertEqual(self.clock.call_count, 0)
        # Exact reported actor can be signed/zero and forwarded fields do not
        # replace that actor. This is not a non-forwarding or human proof.
        self.assert_decision(gate, self.message(user=0, sender_chat=None, forward_from={"id":999}), "permitted")
        self.assert_decision(gate, self.message(user=0), "limited", 10)
        self.assert_decision(gate, self.message(user=999), "capacity")

    def test_raw_chat_consistency_partial_and_exact_ids(self):
        gate = bt.MessageRateGate(max_events=1, window_seconds=10)
        for raw_chat in (None, {}, {"id":True}, {"id":83}, {"id":2**63}):
            msg = self.message()
            msg.raw["chat"] = raw_chat
            if raw_chat == {}:
                self.assert_decision(gate, msg, "permitted")
                self.assertTrue(gate.forget(chat_id=82,user_id=71))
            else:
                with self.assertRaises((TypeError, ValueError)):
                    gate.admit(msg)
        partial = bt.Message(1, bt.Chat(-(2**63)), None, {"from":{"id":2**63-1}}, self.bot)
        self.assert_decision(gate, partial, "permitted")
        self.assertTrue(gate.forget(chat_id=-(2**63), user_id=2**63-1))
        for bad in (True, 2**63, -(2**63)-1):
            with self.assertRaises((TypeError,ValueError)):
                gate.admit(bt.Message(1,bt.Chat(bad),None,{"from":{"id":1}},self.bot))

    async def test_real_command_admission_only_when_explicitly_invoked(self):
        gate = bt.MessageRateGate(max_events=1, window_seconds=10)
        selected = []

        @self.app.command("search")
        async def search(message):
            decision = gate.admit(message)
            if decision.status == "permitted":
                selected.append(message.sender_id)

        for uid, text in ((1,"/search"),(1,"/search"),(2,"/search"),(1,"ordinary")):
            await self.app.dispatch({"update_id": 1, "message":{
                "message_id":1, "chat":{"id":82}, "from":{"id":uid}, "text":text,
            }})
        self.assertEqual(selected, [1,2])
        self.assertEqual(self.clock.call_count, 3)
        self.assertEqual(self.bot.mock_calls, [])

    def test_config_immutable_decision_and_neutral_export_guards(self):
        for config in ({"max_events":True,"window_seconds":1},{"max_events":129,"window_seconds":1},
                       {"max_events":1,"window_seconds":0},{"max_events":1,"window_seconds":86401},
                       {"max_events":1,"window_seconds":1,"max_keys":4097},
                       {"max_events":128,"window_seconds":1,"max_keys":513}):
            with self.assertRaises((TypeError,ValueError)):
                bt.MessageRateGate(**config)
        bt.MessageRateGate(max_events=128,window_seconds=86400)
        gate = bt.MessageRateGate(max_events=1,window_seconds=10)
        decision = self.assert_decision(gate,self.message(chat=123456,user=654321),"permitted")
        self.assertNotIn("123456",repr(gate))
        self.assertNotIn("654321",repr(decision))
        self.assertIs(copy.copy(decision),decision)
        self.assertIs(copy.deepcopy(decision),decision)
        with self.assertRaises(FrozenInstanceError):
            decision.status = "capacity"
        for value in (gate,decision):
            with self.assertRaises(TypeError):
                pickle.dumps(value)
            with self.assertRaises(TypeError):
                value.__setstate__([])
            with self.assertRaises(TypeError):
                value.__init__()
        for operation in (gate.__getstate__,gate.__reduce__):
            with self.assertRaises(TypeError):
                operation()
        for duplicate in (copy.copy,copy.deepcopy):
            with self.assertRaises(TypeError):
                duplicate(gate)
        with self.assertRaises(TypeError):
            bt.MessageRateDecision()
        self.assert_decision(gate,self.message(chat=123456,user=654321),"limited",10)
