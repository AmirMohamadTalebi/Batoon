"""Deferred synthetic accepted content baseline tests, no live bot."""
import copy
import hmac
import pickle
import struct
import unittest
from dataclasses import FrozenInstanceError
from unittest.mock import AsyncMock, call, patch

import batoon as bt


class MessageRevisionTrackerTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.bot = AsyncMock(spec=bt.Bot)
        self.app = bt.App(self.bot)

    def message(self, mid=71, chat=82, **fields):
        return bt.Message.from_dict(self.bot, {"message_id": mid, "chat": {"id": chat}, **fields})

    def assert_observation(self, tracker, message, status, changed=()):
        result = tracker.compare(message)
        self.assertEqual((result.status, result.changed_fields), (status, changed))
        return result

    def test_explicit_acceptance_and_pure_compare(self):
        tracker = bt.MessageRevisionTracker()
        original = self.message(text="PRIVATE-SAMPLE", caption="old")
        edited = self.message(text="changed", caption="old", edit_date=2)
        self.assert_observation(tracker, original, "unknown")
        self.assert_observation(tracker, edited, "unknown")
        self.assertIsNone(tracker.remember(original))
        self.assert_observation(tracker, original, "unchanged")
        for _ in range(2):
            self.assert_observation(tracker, edited, "changed", ("text",))
        self.assert_observation(tracker, original, "unchanged")
        tracker.remember(edited)
        self.assert_observation(tracker, edited, "unchanged")
        self.assert_observation(tracker, original, "changed", ("text",))
        self.assertEqual(self.bot.mock_calls, [])

    def test_absence_empty_caption_and_exact_text(self):
        tracker = bt.MessageRevisionTracker()
        baseline = self.message()
        tracker.remember(baseline)
        self.assert_observation(tracker, self.message(text=None, caption=None), "unchanged")
        self.assert_observation(tracker, self.message(text="", caption=""), "changed", ("text", "caption"))
        self.assert_observation(tracker, self.message(caption=""), "changed", ("caption",))
        tracker.remember(self.message(text="Straße", caption="آ"))
        self.assert_observation(tracker, self.message(text="STRASSE", caption="آ"), "changed", ("text",))
        self.assert_observation(tracker, self.message(text="Straße", caption=" آ"), "changed", ("caption",))
        self.assert_observation(tracker, self.message(text="Straße", caption="آ", edit_date=-1, date=999), "unchanged")

    def test_revision_frames_and_hmac_calls_match_for_shared_or_distinct_text(self):
        key = b"n" * 32  # Synthetic fixture, never a real tracker secret.
        text = "نمونه😀\0" * 101
        distinct = text.encode().decode()
        self.assertIsNot(text, distinct)
        self.assertEqual(text, distinct)

        with patch("batoon.message_revision_tracker.secrets.token_bytes", return_value=key):
            tracker = bt.MessageRevisionTracker()
        prefix = b"batoon-message-revision-v1\x00" + struct.pack(">qq", -82, 71)
        for message, text_suffix, caption_suffix in (
            (bt.Message(71, bt.Chat(-82), text, {"text": text, "caption": text}, self.bot),
             b"\x01" + text.encode(), b"\x01" + text.encode()),
            (bt.Message(71, bt.Chat(-82), text, {"text": distinct, "caption": distinct}, self.bot),
             b"\x01" + distinct.encode(), b"\x01" + distinct.encode()),
            (bt.Message(71, bt.Chat(-82), None, {"text": None, "caption": ""}, self.bot),
             b"\x00", b"\x01"),
        ):
            with patch("batoon.message_revision_tracker.hmac.digest", wraps=hmac.digest) as digest:
                tracker.remember(message)
            self.assertEqual(digest.call_args_list, [
                call(key, prefix + b"t" + text_suffix, "sha256"),
                call(key, prefix + b"c" + caption_suffix, "sha256"),
            ])
            self.assert_observation(tracker, message, "unchanged")

    def test_capacity_replace_scope_and_forget(self):
        tracker = bt.MessageRevisionTracker(max_messages=1)
        first = self.message(text="one")
        other = self.message(chat=83, text="one")
        tracker.remember(first)
        self.assert_observation(tracker, other, "unknown")
        with self.assertRaises(BufferError):
            tracker.remember(other)
        tracker.remember(self.message(text="two"))
        self.assert_observation(tracker, first, "changed", ("text",))
        self.assertFalse(tracker.forget(chat_id=83, message_id=71))
        self.assertTrue(tracker.forget(chat_id=82, message_id=71))
        self.assertFalse(tracker.forget(chat_id=82, message_id=71))
        tracker.remember(other)
        self.assert_observation(tracker, first, "unknown")
        self.assertEqual(tracker.clear(), 1)
        self.assertEqual(tracker.clear(), 0)
        self.assert_observation(tracker, other, "unknown")

    def test_malformed_content_and_raw_identity_no_mutation(self):
        tracker = bt.MessageRevisionTracker()
        baseline = self.message(text="base", caption="base")
        tracker.remember(baseline)
        bad = [self.message(text=x, caption="base") for x in
               (True, {}, "PRIVATE\ud800", "x"*65537)]
        bad += [self.message(text="base", caption=x) for x in
                (True, {}, "PRIVATE\ud800", "x"*65537)]
        for patch in ({"message_id": 72}, {"message_id": True}, {"message_id": None},
                      {"chat": {"id": 83}}, {"chat": {"id": True}}, {"chat": None},
                      {"chat": {"id": 2**63}}, {"text": "PRIVATE-CONTRADICTION"}):
            message = self.message(text="base", caption="base")
            message.raw.update(patch)
            bad.append(message)
        for msg in bad:
            for operation in (tracker.remember, tracker.compare):
                with self.assertRaises((TypeError, ValueError)) as caught:
                    operation(msg)
                self.assertNotIn("PRIVATE", str(caught.exception))
        self.assert_observation(tracker, baseline, "unchanged")

    def test_partial_raw_and_exact_signed64_bounds(self):
        tracker = bt.MessageRevisionTracker()
        msg = bt.Message(-(2**63), bt.Chat(2**63-1), "sample", {}, self.bot)
        tracker.remember(msg)
        partial = bt.Message(-(2**63), bt.Chat(2**63-1), "sample", {"chat": {}}, self.bot)
        self.assert_observation(tracker, partial, "unchanged")
        for mid in (True, 2**63, -(2**63)-1):
            with self.assertRaises((TypeError, ValueError)):
                tracker.remember(bt.Message(mid, bt.Chat(82), "sample", {}, self.bot))
        self.assertTrue(tracker.forget(chat_id=2**63-1, message_id=-(2**63)))
        huge = self.message(text="😀"*65536, caption="😀"*65536)
        tracker.remember(huge)
        self.assert_observation(tracker, huge, "unchanged")

    def test_detached_baselines_and_no_raw_repr_or_restore(self):
        tracker = bt.MessageRevisionTracker()
        msg = self.message(text="PRIVATE-TEXT", caption="PRIVATE-CAPTION")
        tracker.remember(msg)
        msg.raw["caption"] = "changed"
        result = self.assert_observation(tracker, msg, "changed", ("caption",))
        self.assertNotIn("PRIVATE", repr(result))
        self.assertNotIn("PRIVATE", repr(tracker))
        self.assertEqual(len(tracker._baselines[(82, 71)][0]), 32)
        self.assertEqual(len(tracker._baselines[(82, 71)][1]), 32)
        other = bt.MessageRevisionTracker()
        other.remember(self.message(text="PRIVATE-TEXT", caption="PRIVATE-CAPTION"))
        self.assertNotEqual(tracker._baselines, other._baselines)
        for value in (tracker, result):
            with self.assertRaises(TypeError):
                pickle.dumps(value)
            with self.assertRaises(TypeError):
                value.__setstate__([])
            with self.assertRaises(TypeError):
                value.__init__()
        for export in (tracker.__getstate__, tracker.__reduce__):
            with self.assertRaises(TypeError) as caught:
                export()
            self.assertNotIn("PRIVATE", str(caught.exception))
        self.assertIs(copy.copy(result), result)
        self.assertIs(copy.deepcopy(result), result)
        with self.assertRaises(FrozenInstanceError):
            result.status = "unknown"
        for duplicate in (copy.copy, copy.deepcopy):
            with self.assertRaises(TypeError):
                duplicate(tracker)
        self.assertEqual(result.status, "changed")

    async def test_real_edited_route_acceptance_example(self):
        tracker = bt.MessageRevisionTracker()
        observed = []

        @self.app.on_message()
        async def original(message):
            tracker.remember(message)

        @self.app.on_edited_message()
        async def edited(message):
            observed.append(tracker.compare(message))
            # Deliberately do not remember the edited message: app policy
            # decides whether to accept the changed baseline.

        base = {"message_id": 71, "chat": {"id": 82}, "text": "accepted"}
        await self.app.dispatch({"update_id": 1, "message": base})
        for i in (2, 3):
            await self.app.dispatch({"update_id": i, "edited_message": {**base, "text": "different", "edit_date": i}})
        self.assertEqual([(o.status, o.changed_fields) for o in observed], [("changed", ("text",))]*2)
        self.assertEqual(self.bot.mock_calls, [])

    def test_invalid_configuration(self):
        for cap in (True, 0, 16385, "1024"):
            with self.assertRaises((TypeError, ValueError)):
                bt.MessageRevisionTracker(max_messages=cap)
        with self.assertRaises(TypeError):
            bt.MessageRevisionObservation()
