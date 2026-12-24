"""Deferred offline fixture for declarative Mini App literal choice."""
import unittest
from unittest.mock import AsyncMock, patch

import batoon as bt


def event(data=None, *, text=None, caption=None, kind="private"):
    return {"update_id": 1, "message": {
        "message_id": 2, "chat": {"id": 3, "type": kind},
        "web_app_data": data, "text": text, "caption": caption,
    }}


def spec(op, **fields):
    return {"schema_version": 1, "filter": {"op": op, **fields}}


class MiniAppFilterSpecTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.bot = AsyncMock(spec=bt.Bot)
        self.app = bt.App(self.bot)

    def test_strict_serialized_literal_op_and_detached_document(self):
        raw = spec("web_app_data_exact", value="PRIVATE-CHOICE")
        configured = bt.FilterSpec.from_dict(raw)
        self.assertEqual(configured, bt.FilterSpec.web_app_data_exact("PRIVATE-CHOICE"))
        self.assertEqual(configured.to_dict(), spec("web_app_data_exact", value="PRIVATE-CHOICE", ignore_case=False))
        self.assertEqual(bt.FilterSpec.from_json(configured.to_json()), configured)
        raw["filter"]["value"] = "changed"
        configured.to_dict()["filter"]["value"] = "changed"
        self.assertEqual(configured.to_dict()["filter"]["value"], "PRIVATE-CHOICE")
        self.assertNotIn("PRIVATE", repr(configured))
        for bad in (spec("web_app_data_exact", value=""), spec("web_app_data_exact", value="PRIVATE\ud800"),
                    spec("web_app_data_exact", value="x"*513), spec("web_app_data_exact", value=True),
                    spec("web_app_data_exact", value="x", ignore_case=1),
                    spec("web_app_data_exact", value="x", arbitrary="PRIVATE"), spec("web_app_data_exact")):
            with self.assertRaises(ValueError) as caught:
                bt.FilterSpec.from_dict(bad)
            self.assertNotIn("PRIVATE", str(caught.exception))
        with self.assertRaises(ValueError):
            bt.FilterSpec.from_json('{"schema_version":1,"filter":{"op":"web_app_data_exact","value":"x","value":"y"}}')

    def test_exact_native_literal_data_not_other_fields_or_json(self):
        condition = bt.FilterSpec.web_app_data_exact('{"x":"آ"}').compile()
        def message(**kwargs):
            return bt.Message.from_dict(self.bot, event(**kwargs)["message"])
        self.assertTrue(condition.matches(message(data={"data": '{"x":"آ"}'})))
        for kwargs in (
            {"data": {"data": '{"x": "آ"}'}}, {"data": {"data": '{"x":"آ"}\n'}},
            {"text": '{"x":"آ"}'}, {"caption": '{"x":"آ"}'}, {"data": {"data": True}},
            {"data": '{"x":"آ"}'}, {"data": {"data": "\ud800"}},
        ):
            self.assertFalse(condition.matches(message(**kwargs)))
        self.assertTrue(bt.FilterSpec.web_app_data_exact(" ").compile().matches(
            message(data={"data": " "}),
        ))
        self.assertEqual(self.bot.mock_calls, [])

    async def test_real_composite_route_and_fallback(self):
        condition = bt.FilterSpec.from_dict(spec("and", children=[
            {"op": "chat_type", "value": "private"},
            {"op":"web_app_data_exact", "value":"STRASSE", "ignore_case":True},
        ]))
        matched, fallback = AsyncMock(), AsyncMock()
        self.app.on_message(bt.FilterSpec.from_json(condition.to_json()).compile())(matched)
        self.app.on_message(fallback)
        for kwargs in ({"data":{"data":"Straße"}}, {"data":{"data":"Straße"},"kind":"group"},
                       {"text":"STRASSE"}, {"data":{"data":"STRASSE "}}):
            await self.app.dispatch(event(**kwargs))
        self.assertEqual(matched.await_count, 1)
        self.assertEqual(fallback.await_count, 3)
        self.assertEqual(self.bot.mock_calls, [])

    def test_workflow_optional_fixture_and_previous_order(self):
        plan = bt.WorkflowSpec.from_rules(
            (bt.FilterSpec.web_app_data_exact("Straße", ignore_case=True), bt.ActionSpec.reply_text("miniapp")),
            (bt.FilterSpec.text_exact("STRASSE"), bt.ActionSpec.reply_text("legacy")),
        )
        restored = bt.WorkflowSpec.from_json(plan.to_json())
        base = {"text": "STRASSE", "chat_type": "private"}
        self.assertEqual(restored.preview(base)["matched_rule"], 2)
        for data in (None, "", "x", "x"*4096):
            self.assertEqual(restored.matching_rules({**base, "web_app_data": data}), (2,))
        current = {**base, "web_app_data": "STRASSE"}
        self.assertEqual(restored.preview(current)["matched_rule"], 1)
        self.assertEqual(restored.matching_rules(current), (1, 2))
        self.assertEqual(restored.preview(current)["action"]["text"], "miniapp")
        self.assertEqual(restored.preview({**base,"web_app_data":None}), restored.preview(base))

    def test_invalid_synthetic_fixture_precedes_evaluation(self):
        plan = bt.WorkflowSpec.from_rules(
            (bt.FilterSpec.web_app_data_exact("x"), bt.ActionSpec.reply_text("x")),
        )
        base = {"text": None, "chat_type": "private"}
        class HostileString(str):
            def __len__(self):
                raise AssertionError("unexpected custom string method")
        invalid = [{**base, "web_app_data": bad} for bad in
                   (True, {}, ["x"], "x"*4097, "PRIVATE\ud800", HostileString("x"))]
        invalid.extend(({**base, "web_app_data": "x", "chat_id": 7},
                        {"chat_type": "private", "web_app_data": "x"}))
        with patch.object(bt.FilterSpec,"compile", side_effect=AssertionError("unexpected evaluation")):
            for fixture in invalid:
                for method in (plan.preview, plan.matching_rules):
                    with self.assertRaises(ValueError) as caught:
                        method(fixture)
                    self.assertNotIn("PRIVATE", str(caught.exception))

    def test_additive_capability_matches_synthetic_input_contract(self):
        palette = bt.WorkflowSpec.capabilities()
        field = palette["fixture"]["web_app_data"]
        self.assertEqual(field, {"type":"string","nullable":True,"required":False,"max_codepoints":4096})
        op = palette["filter"]["operators"]["web_app_data_exact"]
        self.assertEqual(op, palette["filter"]["operators"]["text_exact"])
        field.clear()
        op.clear()
        self.assertIn("web_app_data", bt.WorkflowSpec.capabilities()["fixture"])
        self.assertTrue(bt.WorkflowSpec.capabilities()["filter"]["operators"]["web_app_data_exact"])
