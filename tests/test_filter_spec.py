"""No network, code loading or user-predicate introspection."""
import json
import unittest
from dataclasses import FrozenInstanceError
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import batoon as bt


def doc(node):
    return {"schema_version": 1, "filter": node}


def exact(value, **kwargs):
    return {"op": "text_exact", "value": value, **kwargs}


def contains(value, **kwargs):
    return {"op": "text_contains", "value": value, **kwargs}


def typ(value):
    return {"op": "chat_type", "value": value}


class SpecTests(unittest.TestCase):
    def test_immutable_detached_unicode_json_and_canonical_defaults(self):
        original = doc({"op": "not", "child": exact("سلام 👋🏽")})
        spec = bt.FilterSpec.from_dict(original)
        original["filter"]["child"]["value"] = "mutated"
        exported = spec.to_dict()
        self.assertEqual(exported["filter"]["child"], exact("سلام 👋🏽", ignore_case=False))
        exported["filter"]["child"]["value"] = "also mutated"
        self.assertEqual(bt.FilterSpec.from_json(spec.to_json()), spec)
        self.assertEqual(bt.FilterSpec.from_dict(json.loads(spec.to_json())), spec)
        self.assertIn("👋🏽", spec.to_json())
        self.assertNotIn("سلام", repr(spec))
        with self.assertRaises(FrozenInstanceError):
            spec._json = "{}"

    def test_compiled_composites_equal_ordinary_filters(self):
        data = {"op": "or", "children": [
            {"op": "and", "children": [contains("STRASSE", ignore_case=True), typ("private")]},
            {"op": "not", "child": exact("سلام👋")} ]}
        compiled = bt.FilterSpec(doc(data)).compile()
        ordinary = (bt.filters.text(contains="STRASSE", ignore_case=True) & bt.filters.chat_type("private")
                    | ~bt.filters.text("سلام👋"))
        for value in ("سلام👋", "سلام 👋", "Straße", "", None):
            for kind in ("private", "group", "channel"):
                msg = SimpleNamespace(text=value, chat=SimpleNamespace(type=kind))
                self.assertEqual(compiled.matches(msg), ordinary.matches(msg))
        for op, value, text, expected in (("text_exact","A","a",False),
                                         ("text_contains","Straße","straße!",True)):
            node = {"op": op, "value": value, "ignore_case": op == "text_contains"}
            self.assertEqual(bt.FilterSpec(doc(node)).compile().matches(SimpleNamespace(text=text)), expected)

    def test_boundary_nodes_match_native_literal_semantics_in_a_workflow(self):
        prefix = bt.FilterSpec.text_starts_with("STRASSE[", ignore_case=True)
        suffix = bt.FilterSpec.text_ends_with(".PDF", ignore_case=True)
        combined = bt.FilterSpec(doc({"op": "and", "children": [
            prefix.to_dict()["filter"], suffix.to_dict()["filter"],
        ]}))
        action = bt.ActionSpec.reply_text("فقط پیش‌نمایش")
        view = bt.WorkflowSpec.from_rules((combined, action), (prefix, action), (suffix, action))
        restored = bt.WorkflowSpec.from_json(view.to_json())
        left = bt.filters.text(starts_with="STRASSE[", ignore_case=True)
        right = bt.filters.text(ends_with=".PDF", ignore_case=True)
        for text, want in (
            ("Straße[تمرین].pdf", (1, 2, 3)), ("STRASSE[x", (2,)),
            ("نام.pdf", (3,)), ("Straße x pdf", ()), (None, ()), ("", ()),
        ):
            with self.subTest(text=text):
                msg = SimpleNamespace(text=text)
                self.assertEqual(combined.compile().matches(msg), (left & right).matches(msg))
                fixture = {"text": text, "chat_type": "private"}
                self.assertEqual(restored.matching_rules(fixture), want)
                self.assertEqual(restored.preview(fixture)["matched_rule"], want[0] if want else None)
        self.assertFalse(bt.FilterSpec.text_starts_with("é", ignore_case=True).compile()
                         .matches(SimpleNamespace(text="e\u0301!")))
        self.assertFalse(bt.FilterSpec.text_ends_with("👋").compile().matches(SimpleNamespace(text="👋🏽")))

    def test_exact_supergroup_and_group_specs_remain_distinct(self):
        for kind in ("group", "supergroup"):
            spec = bt.FilterSpec.from_dict(doc(typ(kind)))
            restored = bt.FilterSpec.from_json(spec.to_json())
            self.assertEqual(restored, spec)
            for actual in (None, "private", "group", "channel", "supergroup", "Supergroup"):
                message = SimpleNamespace(chat=SimpleNamespace(type=actual))
                self.assertEqual(restored.compile().matches(message), actual == kind)
        union = bt.FilterSpec.from_dict(doc({"op": "or", "children": [typ("group"), typ("supergroup")]}))
        for actual in ("group", "supergroup", "channel"):
            self.assertEqual(union.compile().matches(SimpleNamespace(chat=SimpleNamespace(type=actual))),
                             actual in ("group", "supergroup"))

    def test_short_circuit_in_declared_order_and_no_evaluation_during_compile(self):
        class NoChat:
            text = "x"
            @property
            def chat(self):
                raise AssertionError("must not read the right-hand branch")
        for op, left, answer in (("and", exact("y"), False), ("or", exact("x"), True)):
            spec = bt.FilterSpec(doc({"op": op, "children": [left, typ("group")]}))
            with patch.object(bt.filters.MessageFilter, "matches", side_effect=AssertionError("premature")):
                spec.to_json(); spec.to_dict()
                compiled = spec.compile()
            self.assertIs(compiled.matches(NoChat()), answer)

    def test_unsupported_inputs_and_executables_are_never_invoked(self):
        def boom(*args, **kwargs):
            raise AssertionError("unexpected invocation")
        class UntrustedDict(dict):
            __iter__ = keys = get = __getitem__ = boom
        bad = [None, {}, doc({}), doc({"op":"all"}), doc({"op":"python","value":"private-value"}),
               doc(exact("")), doc(contains("")), doc(exact("x"*513)), doc(exact("\ud800")),
               doc(exact("ok",ignore_case=1)), doc({**contains("x"),"handler":boom}),
               doc(typ("future-type")), doc(typ("Supergroup")), doc(typ("")), doc({"op":"not","children":[]}),
               doc({"op":"and","children":[]}), doc({"op":"or","children":(exact("x"),)}),
               {"schema_version": True, "filter":exact("a")}, {"schema_version": 2,"filter":exact("a")},
               {**doc(exact("a")), "token":"private-value"}, doc(boom),
               doc(bt.filters.MessageFilter(boom)), doc(UntrustedDict(op="text_exact",value="x"))]
        for item in bad:
            with self.assertRaises(ValueError) as caught:
                bt.FilterSpec(item)
            self.assertNotIn("private-value", str(caught.exception))
        for invalid in ('{"schema_version":1,"schema_version":1,"filter":{}}',
                        '{"schema_version":1,"filter":{"op":"text_exact","value":"a","value":"b"}}',
                        '{"schema_version":NaN,"filter":{}}', '{private-value', " "*262145):
            with self.assertRaises(ValueError):
                bt.FilterSpec.from_json(invalid)

    def test_strict_bounds_width_depth_total_and_cycles(self):
        node = exact("x")
        for _ in range(7):
            node = {"op":"not","child":node}
        bt.FilterSpec(doc(node))
        with self.assertRaises(ValueError):
            bt.FilterSpec(doc({"op":"not","child":node}))
        bt.FilterSpec(doc({"op":"and","children":[exact("x")]*8}))
        with self.assertRaises(ValueError):
            bt.FilterSpec(doc({"op":"and","children":[exact("x")]*9}))
        many = {"op":"or","children":[{"op":"and","children":[exact("x")]*8}]*8}
        with self.assertRaises(ValueError):
            bt.FilterSpec(doc(many))
        cyclic = {"op":"not"}
        cyclic["child"] = cyclic
        with self.assertRaises(ValueError):
            bt.FilterSpec(doc(cyclic))
        with self.assertRaises(ValueError):
            bt.FilterSpec.from_json("["*2000 + "]"*2000)


class SpecRoutingTests(unittest.IsolatedAsyncioTestCase):
    async def test_real_app_registration_still_exposes_only_private_manifest_and_no_io(self):
        bot = AsyncMock(spec=bt.Bot)
        app = bt.App(bot)
        seen = []
        rule = bt.FilterSpec(doc({"op":"and","children":[typ("private"),contains("محرمانه")]}))
        @app.on_message(rule.compile())
        async def special(message):
            seen.append(("matched", message.update_id))
        @app.on_message
        async def fallback(message):
            seen.append(("fallback", message.update_id))
        for i, kind in enumerate(("group","private","channel")):
            await app.dispatch({"update_id": i, "message": {"message_id": i,
                                "text":"سلام محرمانه 👋","chat":{"id":1,"type":kind}}})
        self.assertEqual(seen,[("fallback",0),("matched",1),("fallback",2)])
        manifest = app.describe_routes().to_dict()
        self.assertEqual(manifest["messages"], {"filter_positions":[1], "has_fallback":True})
        self.assertNotIn("محرمانه", json.dumps(manifest, ensure_ascii=False))
        self.assertFalse(bot.mock_calls)
