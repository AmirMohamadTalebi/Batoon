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

    def test_local_workflow_distinguishes_group_and_supergroup(self):
        spec = bt.WorkflowSpec.from_rules(
            (bt.FilterSpec.chat_type("group"), bt.ActionSpec.reply_text("group")),
            (bt.FilterSpec.chat_type("supergroup"), bt.ActionSpec.reply_text("supergroup")),
        )
        restored = bt.WorkflowSpec.from_json(spec.to_json())
        self.assertEqual(restored.preview(sample("x", "group"))["matched_rule"], 1)
        self.assertEqual(restored.preview(sample("x", "supergroup"))["matched_rule"], 2)
        self.assertEqual(restored.preview(sample("x", "supergroup"))["action"]["text"], "supergroup")
        self.assertEqual(restored.matching_rules(sample("x", "supergroup")), (2,))
        self.assertIsNone(restored.preview(sample("x", "channel"))["matched_rule"])
        with self.assertRaises(ValueError):
            restored.preview(sample("x", "Supergroup"))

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

    def test_frozen_specs_reject_reinitialization_without_mutating_snapshot(self):
        condition = bt.FilterSpec.text_exact("old")
        action = bt.ActionSpec.reply_text("old response")
        spec = bt.WorkflowSpec.from_rules((condition, action))
        snapshots = (condition.to_dict(), action.to_dict(), spec.to_dict())
        large_leaf = {"op": "text_exact", "value": "\x01" * 512}
        large_filter = {"op": "or", "children": [{"op": "and", "children": [large_leaf] * 7}] * 7}
        for item, replacement in ((condition, bt.FilterSpec.text_exact("new").to_dict()),
                                  (action, bt.ActionSpec.reply_text("new").to_dict()),
                                  (spec, workflow(rule({"op": "text_exact", "value": "new"}, "new"))),
                                  (spec, workflow(*[rule(large_filter, "x")] * 4))):
            for value in (replacement, None):
                with self.assertRaisesRegex(TypeError, "initialized more than once"):
                    item.__init__(value)
            self.assertEqual((condition.to_dict(), action.to_dict(), spec.to_dict()), snapshots)
        self.assertEqual(spec.preview(sample("old"))["action"]["text"], "old response")

    def test_validate_fixture_before_any_evaluation_and_no_untrusted_python_objects(self):
        def unexpected(*args, **kwargs):
            raise AssertionError("should not touch untrusted object or filter evaluation")
        class UntrustedDict(dict):
            keys = items = __iter__ = __getitem__ = unexpected
        class UnsupportedText:
            __eq__ = __repr__ = __bool__ = __str__ = unexpected
        spec = bt.WorkflowSpec(workflow(rule({"op":"chat_type","value":"group"},"x")))
        invalid = (None, {}, {"text":"x"}, {"text":False,"chat_type":"private"},
                   sample("x","future-type"), sample("x","Supergroup"), sample(UnsupportedText()), sample("x"*4097),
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

    def test_check_cases_reports_first_match_and_literal_action_regressions(self):
        general = bt.ActionSpec.reply_text("private-answer")
        specific = bt.ActionSpec.reply_text("ویژه")
        spec = bt.WorkflowSpec.from_rules(
            (bt.FilterSpec.text_contains("سلام"), general),
            (bt.FilterSpec.text_exact("سلام 👋"), specific),
        )
        cases = ((sample("سلام 👋"), 1, general), (sample("bye"), None, None),
                 (sample("سلام 👋"), 2, specific), (sample("سلام"), 1, specific),
                 (sample("bye"), 16, specific), (sample("سلام"), None, None))
        report = spec.check_cases(*cases)
        self.assertEqual((report.total, report.passed, report.ok), (6, 2, False))
        self.assertEqual(report.mismatches, ((3,"rule"),(4,"action"),(5,"rule"),(6,"rule")))
        self.assertNotIn("private-answer", repr(report))
        self.assertNotIn("سلام", repr(report))
        self.assertTrue(spec.check_cases(*cases[:2]).ok)
        self.assertEqual(spec.check_cases(*cases[:2]).mismatches, ())
        self.assertEqual(bt.WorkflowSpec.from_json(spec.to_json()).check_cases(*cases), report)

    def test_check_cases_prevalidates_complete_batch_strictly(self):
        action = bt.ActionSpec.reply_text("secret-text")
        spec = bt.WorkflowSpec.from_rules((bt.FilterSpec.chat_type("private"), action))
        good = (sample("x"), 1, action)
        invalid = ((sample("x"), True, action), (sample("x"), 0, action),
                   (sample("x"), 17, action), (sample("x"), 1, None),
                   (sample("x"), None, action), (sample("x"), 1, action.to_dict()),
                   (sample("x"), 1, object.__new__(bt.ActionSpec)),
                   (sample("x"), 1, action, None), [sample("x"), 1, action],
                   (sample("\ud800"), 1, action), ({"text":"x"}, 1, action))
        with patch.object(bt.FilterSpec, "compile", side_effect=AssertionError("early evaluation")):
            for bad in invalid:
                with self.assertRaises(ValueError) as ctx:
                    spec.check_cases(good, bad)
                self.assertNotIn("secret-text", str(ctx.exception))
            with self.assertRaises(ValueError):
                spec.check_cases()
            with self.assertRaises(ValueError):
                spec.check_cases(*([good] * 65))
        self.assertEqual(spec.check_cases(*([good] * 64)).passed, 64)

    def test_check_cases_uses_first_match_once_and_is_pure(self):
        action = bt.ActionSpec.reply_text("first")
        spec = bt.WorkflowSpec.from_rules((bt.FilterSpec.text_exact("x"), action),
                                         (bt.FilterSpec.chat_type("private"), action))
        def unexpected(*a, **kw):
            raise AssertionError("unexpected execution or later evaluation")
        with ExitStack() as stack:
            for path in ("builtins.open", "socket.socket", "sqlite3.connect", "os.getenv",
                         "batoon.Bot.__init__", "batoon.Bot.call", "batoon.App.dispatch",
                         "batoon.Router.dispatch", "batoon.Message.reply",
                         "batoon.ActionSpec.preview", "batoon.filters.chat_type"):
                stack.enter_context(patch(path, side_effect=unexpected))
            with patch.object(bt.FilterSpec, "compile", autospec=True,
                              side_effect=bt.FilterSpec.compile) as compile_rule:
                report = spec.check_cases((sample("x"), 1, action), (sample("x"), 1, action))
            self.assertTrue(report.ok)
            self.assertEqual(compile_rule.call_count, 1)

    def test_check_cases_compiles_each_reached_rule_once_at_max_batch_size(self):
        action = bt.ActionSpec.reply_text("x")
        rules = [(bt.FilterSpec.text_exact(f"target-{i}"), action) for i in range(16)]
        spec = bt.WorkflowSpec.from_rules(*rules)
        # Distinct text, order, and expected rule prevent a cached result from
        # passing; every case must evaluate the matching predicates afresh.
        cases = tuple((sample(f"target-{i % 16}"), i % 16 + 1, action) for i in range(64))
        original = bt.FilterSpec.compile
        with patch.object(bt.FilterSpec, "compile", autospec=True, side_effect=original) as compile_rule:
            report = spec.check_cases(*cases)
            self.assertEqual((report.total, report.passed, report.mismatches), (64, 64, ()))
            self.assertEqual([call.args[0] for call in compile_rule.call_args_list],
                             [condition for condition, _ in rules])
            # No across-call cache, even on the same immutable workflow.
            report_again = spec.check_cases(*cases)
            self.assertEqual(report_again, report)
            self.assertEqual(compile_rule.call_count, 32)

    def test_check_cases_caches_by_position_even_for_equal_conditions(self):
        condition = bt.FilterSpec.text_exact("miss")
        action = bt.ActionSpec.reply_text("x")
        spec = bt.WorkflowSpec.from_rules(*((condition, action) for _ in range(16)))
        original = bt.FilterSpec.compile
        with patch.object(bt.FilterSpec, "compile", autospec=True, side_effect=original) as compile_rule:
            # Worst-case all positions are reached for every case: at most 16
            # compilations, not 16 * 64. Equal descriptions remain separate rules.
            report = spec.check_cases(*((sample(None), None, None) for _ in range(64)))
            self.assertTrue(report.ok)
            self.assertEqual(compile_rule.call_count, 16)

    def test_check_cases_failed_compile_does_not_evaluate_later_rules_or_persist_cache(self):
        action = bt.ActionSpec.reply_text("x")
        first = bt.FilterSpec.text_exact("first")
        second = bt.FilterSpec.text_exact("second")
        final = bt.FilterSpec.chat_type("private")
        spec = bt.WorkflowSpec.from_rules((first, action), (second, action), (final, action))
        original = bt.FilterSpec.compile
        calls = []
        def fail_second(condition):
            calls.append(condition)
            if condition == second:
                raise RuntimeError("compile failure")
            return original(condition)
        with patch.object(bt.FilterSpec, "compile", autospec=True, side_effect=fail_second):
            with self.assertRaisesRegex(RuntimeError, "compile failure"):
                spec.check_cases((sample("first"), 1, action), (sample("second"), 2, action))
            self.assertEqual(calls, [first, second])
        with patch.object(bt.FilterSpec, "compile", autospec=True, side_effect=original) as compile_rule:
            self.assertTrue(spec.check_cases((sample("unknown"), 3, action)).ok)
            self.assertEqual([call.args[0] for call in compile_rule.call_args_list], [first, second, final])

    def test_check_cases_does_not_share_cache_with_single_sample_methods(self):
        condition = bt.FilterSpec.text_exact("x")
        action = bt.ActionSpec.reply_text("x")
        spec = bt.WorkflowSpec.from_rules((condition, action))
        original = bt.FilterSpec.compile
        with patch.object(bt.FilterSpec, "compile", autospec=True, side_effect=original) as compile_rule:
            self.assertTrue(spec.check_cases((sample("x"), 1, action), (sample(None), None, None)).ok)
            self.assertEqual(compile_rule.call_count, 1)
            self.assertEqual(spec.preview(sample("x"))["matched_rule"], 1)
            self.assertEqual(spec.matching_rules(sample("x")), (1,))
            self.assertEqual(compile_rule.call_count, 3)

    def test_check_case_report_immutable_and_detached(self):
        action = bt.ActionSpec.reply_text("expected")
        spec = bt.WorkflowSpec.from_rules((bt.FilterSpec.text_exact("x"), action))
        fixture = sample("x")
        report = spec.check_cases((fixture, 1, action))
        fixture["text"] = "changed"
        self.assertTrue(report.ok)
        with self.assertRaises(FrozenInstanceError):
            report.total = 7
        with self.assertRaises(TypeError):
            bt.WorkflowCaseReport()
        with self.assertRaises(TypeError):
            report.__init__()
        with self.assertRaises(TypeError):
            report.__setstate__([99, 99, ()])
        self.assertEqual((report.total, report.passed, report.mismatches), (1,1,()))

    def test_check_cases_rejects_custom_workflow_without_invoking_override(self):
        class CustomWorkflow(bt.WorkflowSpec):
            def _matching_rules(self, fixture):
                raise AssertionError("custom evaluation")
        action = bt.ActionSpec.reply_text("x")
        spec = CustomWorkflow.from_rules((bt.FilterSpec.text_exact("x"), action))
        with self.assertRaises(TypeError):
            spec.check_cases((sample("x"), 1, action))
        with self.assertRaisesRegex(AssertionError, "custom evaluation"):
            spec.preview(sample("x"))
