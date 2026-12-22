"""Workflow previews are pure fixture transformations, never runtime dispatch."""
import json
import unittest
from contextlib import ExitStack
from dataclasses import FrozenInstanceError
from unittest.mock import patch

import batoon as bt


def message_filter(node):
    return {"schema_version": 1, "filter": node}


def rule(node, reply):
    return {"filter": message_filter(node), "action": bt.ActionSpec.reply_text(reply).to_dict()}


def workflow(*rules):
    return {"schema_version": 1, "rules": list(rules)}


def sample(text, kind="private"):
    return {"text": text, "chat_type": kind}


class WorkflowSpecTests(unittest.TestCase):
    def test_order_persian_and_no_implicit_fallback(self):
        general = rule({"op":"text_contains","value":"سلام"}, "عمومی")
        specific = rule({"op":"and","children":[
            {"op":"chat_type","value":"private"},{"op":"text_exact","value":"سلام 👋🏽"},
        ]}, "ویژه")
        source = workflow(specific, general)
        spec = bt.WorkflowSpec.from_dict(source)
        source["rules"].reverse()
        self.assertEqual(spec.preview(sample("سلام 👋🏽"))["action"]["text"], "ویژه")
        later = spec.preview(sample("سلام!","group"))
        self.assertEqual(later, {"matched_rule":2,"action":{
            "operation":"reply_text","target":"triggering_chat","text":"عمومی"}})
        self.assertEqual(bt.WorkflowSpec(source).preview(sample("سلام 👋🏽"))["action"]["text"],"عمومی")
        for text in (None, "", "بی‌ربط"):
            self.assertEqual(spec.preview(sample(text)), {"matched_rule":None,"action":None})

    def test_casefold_and_first_match_short_circuit(self):
        rules = workflow(rule({"op":"text_exact","value":"STRASSE","ignore_case":True}, "first"),
                         rule({"op":"chat_type","value":"group"}, "second"))
        spec = bt.WorkflowSpec(rules)
        # Compiling the later rule would touch chat_type; even that must not happen.
        with patch.object(bt.filters,"chat_type",side_effect=AssertionError("later rule executed")):
            result = spec.preview(sample("Straße","group"))
            self.assertEqual((result["matched_rule"],result["action"]["text"]), (1,"first"))

    def test_matching_rules_reports_all_positions_without_previewing_any_actions(self):
        spec = bt.WorkflowSpec.from_rules(
            (bt.FilterSpec.text_contains("سلام"), bt.ActionSpec.reply_text("عمومی")),
            (bt.FilterSpec.chat_type("private"), bt.ActionSpec.reply_text("خصوصی")),
            (bt.FilterSpec.text_exact("سلام 👋"), bt.ActionSpec.reply_text("ویژه")),
            (bt.FilterSpec.chat_type("group"), bt.ActionSpec.reply_text("گروه")),
        )
        fixture = sample("سلام 👋", "group")
        self.assertEqual(spec.preview(fixture)["matched_rule"], 1)
        self.assertEqual(spec.preview(fixture)["action"]["text"], "عمومی")
        with patch.object(bt.ActionSpec, "preview", side_effect=AssertionError("action touched")):
            self.assertEqual(spec.matching_rules(fixture), (1, 3, 4))
            self.assertEqual(spec.matching_rules(sample("سلام 👋")), (1, 2, 3))
            self.assertEqual(spec.matching_rules(sample(None, "group")), (4,))
            self.assertEqual(spec.matching_rules(sample(None, "channel")), ())
            self.assertEqual(
                bt.WorkflowSpec.from_json(spec.to_json()).matching_rules(fixture), (1, 3, 4),
            )

    def test_immutable_roundtrip_fresh_nested_output_and_no_input_echo_in_repr(self):
        item = workflow(rule({"op":"text_exact","value":"private-condition"}, "private-answer"))
        spec = bt.WorkflowSpec(item)
        self.assertEqual(bt.WorkflowSpec.from_json(spec.to_json()), spec)
        self.assertEqual(bt.WorkflowSpec.from_dict(json.loads(spec.to_json())), spec)
        item["rules"][0]["action"]["action"]["text"] = "changed"
        view = spec.preview(sample("private-condition"))
        view["action"]["target"] = "somewhere-else"
        view["action"]["text"] = "changed"
        exported = spec.to_dict()
        exported["rules"][0]["filter"]["filter"]["value"] = "changed"
        again = spec.preview(sample("private-condition"))
        self.assertEqual(again["action"]["target"],"triggering_chat")
        self.assertEqual(again["action"]["text"],"private-answer")
        self.assertNotIn("private",repr(spec))
        with self.assertRaises(FrozenInstanceError):
            spec._rules = ()

    def test_validate_fixture_before_any_evaluation_and_no_untrusted_python_objects(self):
        def unexpected(*args, **kwargs):
            raise AssertionError("should not touch untrusted object or filter evaluation")
        class UntrustedDict(dict):
            keys = items = __iter__ = __getitem__ = unexpected
        class UnsupportedText:
            __eq__ = __repr__ = __bool__ = __str__ = unexpected
        spec = bt.WorkflowSpec(workflow(rule({"op":"chat_type","value":"group"},"x")))
        invalid = (None, {}, {"text":"x"}, {"text":False,"chat_type":"private"},
                   sample("x","supergroup"), sample(UnsupportedText()), sample("x"*4097),
                   sample("\udfff"), {**sample("a"), "chat_id":3},
                   UntrustedDict(sample("a")), object.__new__(bt.Message),
                   {"update_id":2,"message":{"message_id":7}})
        with patch.object(bt.FilterSpec,"compile",side_effect=unexpected):
            for bad in invalid:
                for inspect in (spec.preview, spec.matching_rules):
                    with self.subTest(method=inspect.__name__), self.assertRaises(ValueError):
                        inspect(bad)

    def test_bounded_closed_schema_nested_versions_and_json_duplicate_rejection(self):
        leaf = rule({"op":"chat_type","value":"private"}, "hello")
        doc = workflow(leaf)
        self.assertEqual(len(bt.WorkflowSpec(workflow(*[leaf]*16)).to_dict()["rules"]),16)
        for bad in (workflow(), workflow(*[leaf]*17), {**doc,"schema_version":True},
                    {**doc,"schema_version":2}, {**doc,"approved":True},
                    {**doc,"project_key":"x"}, {**doc,"token":"sample-secret"},
                    workflow({**leaf,"handler":"run"}),
                    workflow({**leaf, "filter":{**leaf["filter"],"schema_version":2}}),
                    workflow({**leaf, "filter":bt.filters.MessageFilter(lambda m: True)}),
                    workflow({**leaf, "action":{**leaf["action"],"approved":True}}),
                    workflow({**leaf, "action":{"schema_version":1,"action":{
                        "op":"reply_text","text":"x","chat_id":7}}})):
            with self.assertRaises(ValueError) as ctx:
                bt.WorkflowSpec.from_dict(bad)
            self.assertNotIn("sample-secret",str(ctx.exception))
        for raw in ('{"schema_version":1,"schema_version":1,"rules":[]}',
                    '{"schema_version":1,"rules":[{"filter":{"a":1,"a":2},"action":{}}]}',
                    " "*524289, "["*1800 + "]"*1800):
            with self.assertRaises(ValueError):
                bt.WorkflowSpec.from_json(raw)
        large_leaf = {"op":"text_exact","value":"\x01"*512}
        large_filter = {"op":"or","children":[{"op":"and","children":[large_leaf]*7}]*7}
        with self.assertRaisesRegex(ValueError,"size limit"):
            bt.WorkflowSpec(workflow(*[rule(large_filter,"x")]*4))

    def test_full_create_export_import_preview_never_opens_io_or_invokes_runtime_handlers(self):
        def unexpected(*a, **kw):
            raise AssertionError("unexpected I/O or runtime dispatch")
        with ExitStack() as stack:
            for path in ("builtins.open","socket.socket","sqlite3.connect","os.getenv",
                         "batoon.Bot.__init__","batoon.Bot.call","batoon.App.dispatch",
                         "batoon.Router.dispatch","batoon.Message.reply"):
                stack.enter_context(patch(path,side_effect=unexpected))
            doc = workflow(rule({"op":"not","child":{"op":"text_exact","value":"bye"}},"سلام 👋"))
            restored = bt.WorkflowSpec.from_json(bt.WorkflowSpec(doc).to_json())
            self.assertEqual(restored.preview(sample(None))["action"]["text"],"سلام 👋")
            for attr in ("execute","run","send","compile","dispatch"):
                self.assertFalse(hasattr(restored,attr))
