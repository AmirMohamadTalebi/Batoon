"""Deferred local fixtures for bounded declarative JSON decoding."""
import json
import unittest
from unittest.mock import patch

import batoon as bt


class SpecJsonNestingPreflightTests(unittest.TestCase):
    def test_deepest_valid_filter_and_workflow_round_trip_with_literal_brackets(self):
        value = 'نمونه ["quoted"] \\ {x}' * 8
        leaf = {"op": "text_exact", "value": value}
        node = leaf
        for _ in range(7):
            node = {"op": "and", "children": [node]}
        condition = bt.FilterSpec.from_dict({"schema_version": 1, "filter": node})
        action = bt.ActionSpec.reply_text('پاسخ { [quoted \"text\"] } \\ ' * 10)
        plan = bt.WorkflowSpec.from_rules((condition, action))
        for entrypoint, doc in ((bt.ActionSpec, action), (bt.FilterSpec, condition), (bt.WorkflowSpec, plan)):
            self.assertEqual(entrypoint.from_json(doc.to_json()), doc)
            self.assertEqual(entrypoint.from_json(json.dumps(doc.to_dict(), ensure_ascii=True)), doc)
        self.assertEqual(plan.preview({"text": value, "chat_type": "private"})["action"], action.preview())

    def test_deepest_media_array_round_trips_at_inclusive_depth_limit(self):
        # The legitimate kinds array makes this leaf one container deeper than text.
        node = {"op": "media_types", "kinds": ["photo"]}
        for _ in range(7):
            node = {"op": "and", "children": [node]}
        condition = bt.FilterSpec.from_dict({"schema_version": 1, "filter": node})
        plan = bt.WorkflowSpec.from_rules((condition, bt.ActionSpec.reply_text("OK")))
        self.assertEqual(bt.FilterSpec.from_json(condition.to_json()), condition)
        self.assertEqual(bt.WorkflowSpec.from_json(plan.to_json()), plan)

    def test_out_of_schema_nesting_is_rejected_before_decoder_and_without_text_echo(self):
        marker = "SYNTHETIC_PRIVATE_TEXT"
        for entrypoint, depth in ((bt.ActionSpec, 3), (bt.FilterSpec, 18), (bt.WorkflowSpec, 21)):
            too_deep = ("[" * depth) + json.dumps(marker) + ("]" * depth)
            with self.subTest(entrypoint=entrypoint), patch(
                "batoon.action_spec.json.loads", side_effect=AssertionError("decoder should not be called"),
            ) as decode:
                with self.assertRaisesRegex(ValueError, "Invalid or oversized") as raised:
                    entrypoint.from_json(too_deep)
                self.assertNotIn(marker, str(raised.exception))
                self.assertIsNone(raised.exception.__context__)
                decode.assert_not_called()

    def test_lexical_guard_leaves_duplicate_keys_to_the_strict_decoder(self):
        entries = (
            (bt.ActionSpec, '{"schema_version":1,"action":{"op":"reply_text","text":"[","text":"}"}}'),
            (bt.FilterSpec, '{"schema_version":1,"filter":{"op":"text_exact","value":"[","value":"}"}}'),
            (bt.WorkflowSpec, '{"schema_version":1,"schema_version":1,"rules":[]}'),
        )
        for entrypoint, text in entries:
            with self.subTest(entrypoint=entrypoint), self.assertRaisesRegex(ValueError, "Invalid or oversized"):
                entrypoint.from_json(text)
