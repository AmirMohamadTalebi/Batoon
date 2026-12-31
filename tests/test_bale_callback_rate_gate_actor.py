"""Rate admission rejects contradictory native callback actor metadata locally."""
import unittest
from unittest.mock import AsyncMock, patch

import httpx
import batoon as bt


_MISSING = object()


class BaleCallbackActorRateGateTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        def forbidden(_):
            self.fail("rate gate fixtures must not access the network")
        self.http = httpx.AsyncClient(transport=httpx.MockTransport(forbidden), trust_env=False)
        self.addAsyncCleanup(self.http.aclose)
        self.bale = bt.Bot("synthetic", platform="bale", http_client=self.http)
        self.telegram = bt.Bot("synthetic", platform="telegram", http_client=self.http)

    def event(self, bot, *, outer=_MISSING, attached=_MISSING, user=7):
        raw = {
            "id": "click", "data": "menu:1:1",
            "from": {"id": user, "first_name": "Synthetic", "is_bot": False},
            "message": {
                "message_id": 8, "date": 1,
                "chat": {"id": 42, "type": "private"},
                "from": {"id": 99, "first_name": "Author", "is_bot": False},
            },
        }
        if outer is not _MISSING:
            raw["sender_chat"] = outer
        if attached is not _MISSING:
            raw["message"]["sender_chat"] = attached
        return bt.Update.from_dict(bot, {"update_id": 1, "callback_query": raw})

    def assert_no_actor(self, update):
        gate = bt.MessageRateGate(max_events=1, window_seconds=10, max_keys=1)
        with patch("batoon.message_rate_gate.monotonic_ns") as clock:
            for method, event in ((gate.admit_callback, update.callback_query),
                                  (gate.admit_update, update),
                                  (gate.inspect_update, update)):
                decision = method(event)
                self.assertEqual((decision.status, decision.retry_after_seconds),
                                 ("no_current_actor", None))
            clock.assert_not_called()
        # A rejected event must neither allocate a capacity key nor spend quota.
        with patch("batoon.message_rate_gate.monotonic_ns", return_value=0):
            budget = gate.inspect_budget(chat_id=42, user_id=7)
            self.assertEqual((budget.status, budget.used, budget.remaining), ("permitted", 0, 1))
            unrelated = self.event(self.bale, user=8)
            self.assertEqual(gate.admit_update(unrelated).status, "permitted")

    def assert_accepted(self, update):
        # Preview must not spend quota; direct and update-based admission
        # continue to share the exact current user/chat bucket.
        with patch("batoon.message_rate_gate.monotonic_ns", return_value=0):
            for first in ("direct", "update"):
                gate = bt.MessageRateGate(max_events=1, window_seconds=10, max_keys=1)
                self.assertEqual(gate.inspect_update(update).status, "permitted")
                self.assertEqual(gate.inspect_budget(chat_id=42, user_id=7).used, 0)
                if first == "direct":
                    self.assertEqual(gate.admit_callback(update.callback_query).status, "permitted")
                    self.assertEqual(gate.admit_update(update).status, "limited")
                else:
                    self.assertEqual(gate.admit_update(update).status, "permitted")
                    self.assertEqual(gate.admit_callback(update.callback_query).status, "limited")
                self.assertEqual(gate.inspect_update(update).status, "limited")
                self.assertEqual(gate.inspect_budget(chat_id=42, user_id=7).used, 1)

    def test_bale_outer_non_null_is_never_a_user_actor(self):
        for marker in ({"id": 123}, {"id": 7}, {}, False, 0, "", [], True):
            with self.subTest(marker=marker):
                update = self.event(self.bale, outer=marker)
                self.assert_no_actor(update)
                # This is a local admission policy, not a new generic
                # callback accessor or Update.context interpretation.
                self.assertEqual(update.callback_query.sender_id, 7)
                self.assertEqual(update.context().sender_id, 7)

    def test_bale_absent_null_and_attached_sender_chat_are_unchanged(self):
        for outer in (_MISSING, None):
            for attached in (_MISSING, None, {"id": 99, "type": "channel"}):
                with self.subTest(outer=outer, attached=attached):
                    self.assert_accepted(self.event(self.bale, outer=outer, attached=attached))

    def test_telegram_retains_strict_outer_presence_and_valid_attachment(self):
        for marker in (None, {"id": 123}, {}, False, 0, "", []):
            self.assert_no_actor(self.event(self.telegram, outer=marker))
        for attached in (_MISSING, None, {"id": 99, "type": "channel"}):
            self.assert_accepted(self.event(self.telegram, attached=attached))

    def test_legacy_bot_adapters_keep_existing_callback_policy(self):
        bot = AsyncMock(spec=bt.Bot)
        self.assert_accepted(self.event(bot, outer={"id": 123}))
        self.assertFalse(bot.mock_calls)

    def test_non_wire_colliding_keys_are_not_consulted_for_the_new_marker(self):
        trace = []
        class CollidingKey:
            armed = False
            def __hash__(self):
                if self.armed:
                    trace.append("hash")
                return hash("sender_chat")
            def __eq__(self, other):
                if self.armed and type(other) is str and other == "sender_chat":
                    trace.append("eq")
                    raise RuntimeError("non-wire key hook")
                return False

        class CollidingString(str):
            armed = False
            def __hash__(self):
                if self.armed:
                    trace.append("hash")
                return hash("sender_chat")
            def __eq__(self, other):
                if self.armed and type(other) is str and other == "sender_chat":
                    trace.append("eq")
                    raise RuntimeError("non-wire string hook")
                return False

        for key_factory in (CollidingKey, lambda: CollidingString("sender_chat")):
            for actual in (_MISSING, None, {"id": 123}):
                for reverse in (False, True):
                    with self.subTest(key_factory=key_factory, actual=actual, reverse=reverse):
                        update = self.event(self.bale)
                        raw = update.callback_query.raw
                        key = key_factory()
                        if actual is not _MISSING and reverse:
                            raw["sender_chat"] = actual
                        raw[key] = {"id": 99}
                        if actual is not _MISSING and not reverse:
                            raw["sender_chat"] = actual
                        key.armed = True
                        trace.clear()
                        if actual is _MISSING or actual is None:
                            self.assert_accepted(update)
                        else:
                            self.assert_no_actor(update)
                        self.assertEqual(trace, [])

    def test_marker_value_is_not_truth_tested(self):
        class HostileValue:
            def __bool__(self):
                raise AssertionError("must not test sender_chat truthiness")
        update = self.event(self.bale, outer=HostileValue())
        self.assert_no_actor(update)

    def test_callback_raw_dict_subclass_preserves_existing_rejection(self):
        class CustomDict(dict):
            pass
        original = self.event(self.bale)
        raw = CustomDict(original.callback_query.raw)
        callback = bt.CallbackQuery("click", "menu:1:1", raw, self.bale)
        update = bt.Update(1, None, {"update_id": 1, "callback_query": raw}, callback)
        gate = bt.MessageRateGate(max_events=1, window_seconds=10)
        with patch("batoon.message_rate_gate.monotonic_ns") as clock:
            with self.assertRaises(TypeError):
                gate.admit_callback(callback)
            self.assertEqual(gate.admit_update(update).status, "no_current_actor")
            self.assertEqual(gate.inspect_update(update).status, "no_current_actor")
            clock.assert_not_called()

    def test_overridden_or_self_restoring_bot_slot_keeps_baseline_access_count(self):
        original = bt.CallbackQuery.__dict__["_bot"]
        for marker in (_MISSING, None, {"id": 123}):
            for name, expected_reads in (("admit_callback", 3), ("admit_update", 5), ("inspect_update", 5)):
                for restoring in (False, True):
                    with self.subTest(marker=marker, name=name, restoring=restoring):
                        update = self.event(self.bale, outer=marker)
                        arg = update.callback_query if name == "admit_callback" else update
                        trace = []

                        class ForwardingSlot:
                            def __get__(self, instance, owner):
                                trace.append((instance is update.callback_query, owner is bt.CallbackQuery))
                                if restoring:
                                    setattr(bt.CallbackQuery, "_bot", original)
                                elif len(trace) > expected_reads:
                                    raise RuntimeError("additional descriptor read")
                                return original.__get__(instance, owner)

                        gate = bt.MessageRateGate(max_events=1, window_seconds=10)
                        with patch.object(bt.CallbackQuery, "_bot", ForwardingSlot()), patch(
                            "batoon.message_rate_gate.monotonic_ns", return_value=0,
                        ) as clock:
                            self.assertEqual(getattr(gate, name)(arg).status, "permitted")
                            self.assertEqual(trace, [(True, True)] * (1 if restoring else expected_reads))
                            clock.assert_called_once()
