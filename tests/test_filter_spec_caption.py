"""Offline regression fixtures for declarative literal caption filters."""
from dataclasses import replace
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch

import batoon as bt


def document(op, **fields):
    return {"schema_version": 1, "filter": {"op": op, **fields}}


FACTORIES = (
    ("caption_exact", bt.FilterSpec.caption_exact, "value"),
    ("caption_contains", bt.FilterSpec.caption_contains, "contains"),
    ("caption_starts_with", bt.FilterSpec.caption_starts_with, "starts_with"),
    ("caption_ends_with", bt.FilterSpec.caption_ends_with, "ends_with"),
)


class CaptionFilterSpecTests(unittest.TestCase):
    def test_strict_canonical_roundtrip_and_detached_document(self):
        for op, make, _ in FACTORIES:
            with self.subTest(op=op):
                raw = document(op, value="PRIVATE-رسید")
                spec = bt.FilterSpec.from_dict(raw)
                self.assertEqual(spec, make("PRIVATE-رسید"))
                expected = document(op, value="PRIVATE-رسید", ignore_case=False)
                self.assertEqual(spec.to_dict(), expected)
                self.assertEqual(bt.FilterSpec.from_json(spec.to_json()), spec)
                raw["filter"]["value"] = "changed"
                spec.to_dict()["filter"]["value"] = "changed again"
                self.assertEqual(spec.to_dict(), expected)
                self.assertNotIn("PRIVATE", repr(spec))
                self.assertEqual(make(" ", ignore_case=True).to_dict(),
                                 document(op, value=" ", ignore_case=True))
                self.assertEqual(len(make("🦊" * 512).to_dict()["filter"]["value"]), 512)

    def test_strict_value_option_and_duplicate_key_validation(self):
        class HostileString(str):
            def __len__(self):
                raise AssertionError("untrusted custom method")

        for op, make, _ in FACTORIES:
            for bad in ("", "x" * 513, "PRIVATE\ud800", None, True, HostileString("x")):
                with self.subTest(op=op, case=type(bad)):
                    with self.assertRaises(ValueError) as caught:
                        make(bad)
                    self.assertNotIn("PRIVATE", str(caught.exception))
            for bad in (document(op), document(op, value="x", ignore_case=1),
                        document(op, value="x", extra="PRIVATE")):
                with self.assertRaises(ValueError) as caught:
                    bt.FilterSpec.from_dict(bad)
                self.assertNotIn("PRIVATE", str(caught.exception))
            with self.assertRaises(ValueError):
                bt.FilterSpec.from_json(
                    '{"schema_version":1,"filter":{"op":"' + op
                    + '","value":"x","value":"y"}}',
                )

    def test_literal_differential_without_text_fallback_or_normalization(self):
        for _, make, argument in FACTORIES:
            for literal in ("STRASSE", "é", "👋", " ", "رسید", "ß" * 257):
                for ignore_case in (False, True):
                    spec = make(literal, ignore_case=ignore_case)
                    compiled = bt.FilterSpec.from_json(spec.to_json()).compile()
                    native = bt.filters.caption(**{argument: literal}, ignore_case=ignore_case)
                    for received in (literal, "Straße", "e\u0301", "👋🏽", "", None,
                                     42, False, f"{literal}!", f"!{literal}", f"!{literal}!"):
                        message = SimpleNamespace(text=literal, caption=received)
                        self.assertEqual(compiled.matches(message), native.matches(message))
                    # An ordinary text message must not satisfy a caption-only filter.
                    self.assertFalse(compiled.matches(SimpleNamespace(text=literal, caption=None)))

    def test_typed_caption_overrides_and_text_are_independent(self):
        class CustomMessage(bt.Message):
            @property
            def caption(self):
                return "normalized"

        bot = AsyncMock(spec=bt.Bot)
        raw = {"message_id": 1, "chat": {"id": 2}, "text": "wire", "caption": "wire"}
        custom = CustomMessage.from_dict(bot, raw)
        spec = bt.FilterSpec.caption_exact("normalized")
        self.assertTrue(spec.compile().matches(custom))
        self.assertTrue(bt.filters.caption("normalized").matches(custom))
        changed_text = replace(custom, text="different")
        self.assertTrue(spec.compile().matches(changed_text))
        self.assertFalse(bt.FilterSpec.caption_exact("wire").compile().matches(custom))
        self.assertTrue(bt.FilterSpec.caption_exact("wire").compile().matches(bt.Message.from_dict(bot, raw)))
        self.assertEqual(bot.mock_calls, [])

    def test_workflow_first_match_old_json_and_fixture_parity(self):
        old = (
            '{"schema_version":1,"rules":[{"filter":{"schema_version":1,"filter":'
            '{"op":"text_exact","value":"hello","ignore_case":false}},"action":'
            '{"schema_version":1,"action":{"op":"reply_text","text":"old"}}}]}'
        )
        legacy = bt.WorkflowSpec.from_json(old)
        base = {"text": "hello", "chat_type": "private"}
        self.assertEqual(legacy.to_json(), old)
        expected = {"matched_rule": 1, "action": {
            "operation": "reply_text", "target": "triggering_chat", "text": "old",
        }}
        self.assertEqual(legacy.preview(base), expected)
        for optional in (None, "", "PRIVATE", "س" * 4096):
            self.assertEqual(legacy.preview({**base, "caption": optional}), expected)
            self.assertEqual(legacy.matching_rules({**base, "caption": optional}), (1,))
        plan = bt.WorkflowSpec.from_rules(
            (bt.FilterSpec.caption_contains("رسید"), bt.ActionSpec.reply_text("caption")),
            (bt.FilterSpec.text_exact("hello"), bt.ActionSpec.reply_text("old")),
        )
        restored = bt.WorkflowSpec.from_json(plan.to_json())
        self.assertEqual(restored.preview(base)["matched_rule"], 2)
        self.assertEqual(restored.preview({**base, "caption": None}), restored.preview(base))
        mixed = {**base, "caption": "رسید PRIVATE", "media_types": ["photo"], "web_app_data": None}
        self.assertEqual(restored.matching_rules(mixed), (1, 2))
        preview = restored.preview(mixed)
        self.assertEqual(preview["matched_rule"], 1)
        self.assertNotIn("PRIVATE", repr(preview))
        report = restored.check_cases(
            (mixed, 1, bt.ActionSpec.reply_text("caption")),
            (base, 2, bt.ActionSpec.reply_text("old")),
        )
        self.assertTrue(report.ok)
        self.assertNotIn("PRIVATE", repr(report))

    def test_invalid_synthetic_caption_rejected_before_filter_evaluation(self):
        class HostileString(str):
            def __len__(self):
                raise AssertionError("custom string method")

        plan = bt.WorkflowSpec.from_rules(
            (bt.FilterSpec.caption_exact("x"), bt.ActionSpec.reply_text("hello")),
        )
        base = {"text": None, "chat_type": "private"}
        with patch.object(bt.FilterSpec, "compile", side_effect=AssertionError("premature evaluation")):
            for bad in (True, {}, ["x"], "x" * 4097, "PRIVATE\ud800", HostileString("x")):
                fixture = {**base, "caption": bad}
                for method in (plan.preview, plan.matching_rules):
                    with self.assertRaises(ValueError) as caught:
                        method(fixture)
                    self.assertNotIn("PRIVATE", str(caught.exception))
                with self.assertRaises(ValueError):
                    plan.check_cases((fixture, None, None))
            with self.assertRaises(ValueError):
                plan.preview({"chat_type": "private", "caption": "x"})
            with self.assertRaises(ValueError):
                plan.preview({**base, "caption": "x", "chat_id": 12})

    def test_additive_capabilities_preserve_existing_contract(self):
        palette = bt.WorkflowSpec.capabilities()
        field = palette["fixture"]["caption"]
        self.assertEqual(field, {"type": "string", "nullable": True, "required": False,
                                 "max_codepoints": 4096})
        operators = palette["filter"]["operators"]
        for op, _, _ in FACTORIES:
            self.assertEqual(operators[op], operators["text_" + op.split("_", 1)[1]])
        self.assertTrue(palette["fixture"]["text"]["required"])
        self.assertFalse(palette["fixture"]["web_app_data"]["required"])
        self.assertFalse(palette["fixture"]["media_types"]["required"])
        field.clear()
        operators["caption_exact"].clear()
        fresh = bt.WorkflowSpec.capabilities()
        self.assertIn("max_codepoints", fresh["fixture"]["caption"])
        self.assertIn("value", fresh["filter"]["operators"]["caption_exact"])


class CaptionFilterSpecRoutingTests(unittest.IsolatedAsyncioTestCase):
    async def test_real_composite_media_caption_route_and_ordinary_fallback(self):
        bot = AsyncMock(spec=bt.Bot)
        app = bt.App(bot)
        matched, fallback = AsyncMock(), AsyncMock()
        condition = bt.FilterSpec.from_dict(document("and", children=[
            bt.FilterSpec.media_types("photo").to_dict()["filter"],
            bt.FilterSpec.caption_starts_with("رسید ").to_dict()["filter"],
        ]))
        app.on_message(bt.FilterSpec.from_json(condition.to_json()).compile())(matched)
        app.on_message(fallback)
        photo = [{"file_id": "p", "file_unique_id": "p-u", "width": 10, "height": 10}]
        samples = (
            {"photo": photo, "caption": "رسید پرداخت"},
            {"photo": photo, "caption": "دیگر"},
            {"text": "رسید پرداخت"},
            {"caption": "رسید پرداخت"},
            {"photo": photo, "caption": True},
        )
        for offset, extra in enumerate(samples, 1):
            await app.dispatch({"update_id": offset, "message": {
                "message_id": offset, "chat": {"id": 11, "type": "private"}, **extra,
            }})
        self.assertEqual(matched.await_count, 1)
        self.assertEqual(fallback.await_count, 4)
        self.assertEqual(bot.mock_calls, [])
