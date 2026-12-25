"""Python authoring shortcuts keep exactly the canonical offline preview formats."""
from guide_fixture import read_guide

from contextlib import redirect_stdout
import io
import json
import os
from pathlib import Path
import re
import unittest
from unittest.mock import patch

import batoon as bt
from test_offline_network import block_external_network


class SpecAuthoringTests(unittest.TestCase):
    def test_documented_workflow_preview_matches_its_output_offline(self):
        self.assert_workflow_example_output()

    def test_documented_workflow_overlap_differs_by_fixture_offline(self):
        self.assert_workflow_example_output('<a id="matching-rules"></a>')

    def assert_workflow_example_output(self, section=None):
        guide = Path(__file__).resolve().parents[1] / "docs" / "workflow-spec.md"
        markdown = read_guide(guide)
        if section is not None:
            _, marker, markdown = markdown.partition(section)
            self.assertTrue(marker, f"Missing example section: {section}")
        fence = re.compile(r"^```(?P<language>[a-z]+)[ \t]*\n(?P<body>.*?)^```[ \t]*$", re.M | re.S)
        blocks = iter(fence.finditer(markdown))
        example = next((block for block in blocks if block["language"] == "python"), None)
        self.assertIsNotNone(example, "The guide must include a Python example.")
        expected = next(blocks, None)
        self.assertIsNotNone(expected, "The first Python example needs an output block.")
        self.assertEqual(expected["language"], "text")

        output = io.StringIO()
        with patch.dict(os.environ, {}, clear=True), block_external_network(), redirect_stdout(output):
            exec(compile(example["body"], str(guide), "exec"), {"__name__": "__main__"})
        self.assertEqual(output.getvalue(), expected["body"])

    def test_filter_shortcuts_are_exact_canonical_v1_documents(self):
        for spec, node in (
            (bt.FilterSpec.text_exact("سلام 👋🏽"),
             {"op": "text_exact", "value": "سلام 👋🏽", "ignore_case": False}),
            (bt.FilterSpec.text_contains("Straße", ignore_case=True),
             {"op": "text_contains", "value": "Straße", "ignore_case": True}),
            (bt.FilterSpec.text_starts_with("پرونده: "),
             {"op": "text_starts_with", "value": "پرونده: ", "ignore_case": False}),
            (bt.FilterSpec.text_ends_with(".PDF", ignore_case=True),
             {"op": "text_ends_with", "value": ".PDF", "ignore_case": True}),
            (bt.FilterSpec.web_app_data_exact("preview", ignore_case=True),
             {"op": "web_app_data_exact", "value": "preview", "ignore_case": True}),
            (bt.FilterSpec.chat_type("channel"), {"op": "chat_type", "value": "channel"}),
        ):
            expected = {"schema_version": 1, "filter": node}
            self.assertEqual(spec.to_dict(), expected)
            self.assertEqual(spec, bt.FilterSpec.from_dict(expected))
            self.assertEqual(spec, bt.FilterSpec.from_json(spec.to_json()))
        # Whitespace can be useful in v1 filters; do not trim or change matches.
        self.assertEqual(bt.FilterSpec.text_exact(" ").to_dict()["filter"]["value"], " ")

    def test_filter_shortcuts_reuse_strict_value_and_option_validation(self):
        class StringSubclass(str):
            def __len__(self):
                raise AssertionError("expected exact built-in str validation")

        for make in (bt.FilterSpec.text_exact, bt.FilterSpec.text_contains,
                     bt.FilterSpec.text_starts_with, bt.FilterSpec.text_ends_with, bt.FilterSpec.web_app_data_exact):
            for bad in ("", "x" * 513, "\ud800", False, None, StringSubclass("x")):
                with self.assertRaises(ValueError):
                    make(bad)
            for bad in (0, 1, "true", None):
                with self.assertRaisesRegex(ValueError, "boolean"):
                    make("x", ignore_case=bad)
            self.assertEqual(len(make("🦊" * 512).to_dict()["filter"]["value"]), 512)
        for bad in ("", " ", "Group", "Supergroup", "future-type", True, None, StringSubclass("group")):
            with self.assertRaises(ValueError):
                bt.FilterSpec.chat_type(bad)
        supergroup = bt.FilterSpec.chat_type("supergroup")
        self.assertEqual(supergroup.to_dict()["filter"], {"op": "chat_type", "value": "supergroup"})
        self.assertEqual(bt.FilterSpec.from_json(supergroup.to_json()), supergroup)
        with self.assertRaises(ValueError):
            bt.ActionSpec.reply_text("   ")

    def test_workflow_output_detached_and_same_as_canonical_import(self):
        condition = bt.FilterSpec.text_exact("سلام")
        action = bt.ActionSpec.reply_text("درود 👋")
        spec = bt.WorkflowSpec.from_rules((condition, action))
        expected = {"schema_version": 1, "rules": [{
            "filter": {"schema_version": 1, "filter": {
                "op": "text_exact", "value": "سلام", "ignore_case": False,
            }},
            "action": {"schema_version": 1, "action": {"op": "reply_text", "text": "درود 👋"}},
        }]}
        exported = spec.to_dict()
        self.assertEqual(exported, expected)
        exported["rules"][0]["filter"]["filter"]["value"] = "changed"
        exported["rules"][0]["action"]["action"]["text"] = "changed"
        self.assertEqual(spec.to_dict(), expected)
        self.assertEqual(json.loads(spec.to_json()), expected)
        self.assertEqual(bt.WorkflowSpec.from_json(spec.to_json()), spec)

    def test_composite_and_rule_order_casefold_and_no_match(self):
        private_exact = bt.FilterSpec.from_dict({"schema_version": 1, "filter": {
            "op": "and", "children": [
                bt.FilterSpec.chat_type("private").to_dict()["filter"],
                bt.FilterSpec.text_exact("Straße", ignore_case=True).to_dict()["filter"],
            ],
        }})
        contains_any_chat = bt.FilterSpec.text_contains("Straße", ignore_case=True)
        first = (private_exact, bt.ActionSpec.reply_text("اول"))
        second = (contains_any_chat, bt.ActionSpec.reply_text("دوم"))
        spec = bt.WorkflowSpec.from_rules(first, second)
        private = {"text": "STRASSE", "chat_type": "private"}
        self.assertEqual(spec.preview(private), {"matched_rule": 1, "action": {
            "operation": "reply_text", "target": "triggering_chat", "text": "اول",
        }})
        group = {"text": "Die STRASSE", "chat_type": "group"}
        self.assertEqual(spec.preview(group)["matched_rule"], 2)
        self.assertEqual(bt.WorkflowSpec.from_rules(second, first).preview(private)["action"]["text"], "دوم")
        for text in (None, "", "بی‌ربط"):
            self.assertEqual(spec.preview({"text": text, "chat_type": "private"}),
                             {"matched_rule": None, "action": None})

    def test_reject_bad_pairs_and_sizes_before_calling_any_serializer(self):
        def unexpected(*args, **kwargs):
            raise AssertionError("invalid workflow inputs must not invoke serializers or tuple hooks")
        class TupleSubclass(tuple):
            __len__ = __getitem__ = __iter__ = unexpected
        class FilterSubclass(bt.FilterSpec):
            to_dict = unexpected
        class ActionSubclass(bt.ActionSpec):
            to_dict = unexpected

        condition = bt.FilterSpec.chat_type("group")
        action = bt.ActionSpec.reply_text("hello")
        good = (condition, action)
        bad_filter = FilterSubclass(condition.to_dict())
        bad_action = ActionSubclass(action.to_dict())
        with patch.object(bt.FilterSpec, "to_dict", side_effect=unexpected), \
             patch.object(bt.ActionSpec, "to_dict", side_effect=unexpected):
            for bad in ([condition, action], (), (condition,), (*good, None), TupleSubclass(good),
                        (condition.to_dict, action), (bad_filter, action),
                        (condition, bad_action), (action, condition), True):
                with self.assertRaisesRegex(ValueError, "tuple"):
                    bt.WorkflowSpec.from_rules(good, bad)
            for rules in ((), (good,) * 17):
                with self.assertRaisesRegex(ValueError, "1 to 16"):
                    bt.WorkflowSpec.from_rules(*rules)
        self.assertEqual(len(bt.WorkflowSpec.from_rules(*((good,) * 16)).to_dict()["rules"]), 16)

    def test_combined_utf8_document_size_limit_still_applies(self):
        leaf = bt.FilterSpec.text_exact("🦊" * 512).to_dict()["filter"]
        condition = bt.FilterSpec({"schema_version": 1, "filter": {
            "op": "or", "children": [{"op": "and", "children": [leaf] * 7}] * 7,
        }})
        pair = (condition, bt.ActionSpec.reply_text("hello"))
        within_limit = bt.WorkflowSpec.from_rules(*((pair,) * 5)).to_json()
        self.assertLess(len(within_limit.encode("utf-8")), 512 * 1024)
        with self.assertRaisesRegex(ValueError, "512 KiB"):
            bt.WorkflowSpec.from_rules(*((pair,) * 6))
