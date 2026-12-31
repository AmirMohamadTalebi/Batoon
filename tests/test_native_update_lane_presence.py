"""Native mixed-lane counting keeps wire/typed presence and lookup order."""
import itertools
import unittest

import batoon as bt
from batoon.models import _has_mixed_update_types


class NativeUpdateLanePresenceTests(unittest.TestCase):
    def test_raw_and_typed_count_lane_once_without_truthiness(self):
        class NoTruthiness:
            def __bool__(self):
                raise AssertionError("event presence is checked against None")

        values = (None, False, 0, {}, NoTruthiness())
        lanes = ("message", "edited_message", "callback_query", "pre_checkout_query")
        for raw_values in itertools.product(values, repeat=4):
            raw = dict(zip(lanes, raw_values))
            present = [value is not None for value in raw_values]
            self.assertIs(_has_mixed_update_types(raw), present.count(True) > 1)
            for typed_values in itertools.product((None, NoTruthiness()), repeat=3):
                message, edited, callback = typed_values
                typed = bt.Update(1, message, raw, callback, edited_message=edited)
                union = [present[i] or value is not None for i, value in enumerate(typed_values)]
                self.assertIs(_has_mixed_update_types(typed), (union + present[3:]).count(True) > 1)

    def test_custom_key_lookup_and_typed_raw_subclass_order(self):
        visited = []

        class Raw(dict):
            def get(self, key, *args):
                visited.append(key)
                return super().get(key, *args)

        raw = Raw(message=False, edited_message=0, callback_query=None)
        event = bt.Update(8, None, raw)
        self.assertTrue(_has_mixed_update_types(event))
        self.assertEqual(visited, ["message", "edited_message", "callback_query", "pre_checkout_query"])

        class Collision:
            def __hash__(self):
                return hash("callback_query")

            def __eq__(self, other):
                visited.append(other)
                return False

        stored_key = Collision()
        raw_native = {"message": {}, "edited_message": {}, stored_key: 1}
        visited.clear()
        # Python dictionary probing may compare one colliding key more than
        # once depending on hash seed and table layout. Use the reference
        # four ordered raw lookups to measure the exact observable trace,
        # rather than assuming a particular number of hash probes.
        reference = tuple(raw_native.get(lane) is not None for lane in (
            "message", "edited_message", "callback_query", "pre_checkout_query",
        ))
        expected_trace = visited[:]
        self.assertEqual(reference, (True, True, False, False))
        self.assertIn("callback_query", expected_trace)
        visited.clear()
        self.assertTrue(_has_mixed_update_types(raw_native))
        self.assertEqual(visited, expected_trace)

    def test_unknown_and_null_known_fields_remain_neutral(self):
        raw = {"update_id": 9, "message": {}, "edited_message": None, "future_lane": {"x": 1}}
        self.assertFalse(_has_mixed_update_types(raw))
        raw["pre_checkout_query"] = False
        self.assertTrue(_has_mixed_update_types(raw))
