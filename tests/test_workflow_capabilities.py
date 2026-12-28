"""Public palette contract; its keys and boundaries must match the actual parsers."""
import json
import unittest
from contextlib import ExitStack
from unittest.mock import patch

import batoon as bt


def filt(node):
    return bt.FilterSpec({"schema_version": 1, "filter": node})


def rule(node):
    return {"filter": filt(node).to_dict(), "action": bt.ActionSpec.reply_text("سلام 👋").to_dict()}


def plan(rules):
    return bt.WorkflowSpec({"schema_version": 1, "rules": rules})


LEAF = {"op": "chat_type", "value": "private"}


class WorkflowCapabilitiesTests(unittest.TestCase):
    def test_detached_json_metadata_without_instances_io_or_inspection(self):
        def stop(*a, **kw):
            self.fail("Unexpected I/O or workflow evaluation.")
        with ExitStack() as stack:
            for path in ("builtins.open", "socket.socket", "sqlite3.connect", "os.getenv",
                         "batoon.WorkflowSpec.__init__", "batoon.FilterSpec.compile",
                         "batoon.ActionSpec.preview", "batoon.Bot.__init__", "batoon.App.dispatch"):
                stack.enter_context(patch(path, side_effect=stop))
            view = bt.WorkflowSpec.capabilities()
            original = json.loads(json.dumps(view, allow_nan=False))
            self.assertEqual(view, original)
            view["filter"]["operators"]["chat_type"]["value"]["choices"].clear()
            view["fixture"]["text"].clear()
            view["rules"].clear()
            self.assertEqual(bt.WorkflowSpec.capabilities(), original)
        self.assertEqual(original["schema_version"], 1)
        self.assertEqual(original["rules"]["match"], "first")
        with self.assertRaises(ValueError):
            bt.WorkflowSpec.from_dict(original)

    def test_every_operator_field_can_build_real_spec_and_preview(self):
        palette = bt.WorkflowSpec.capabilities()
        operators = palette["filter"]["operators"]
        self.assertEqual(set(operators), {
            "text_exact", "text_contains", "text_starts_with", "text_ends_with", "web_app_data_exact",
            "caption_exact", "caption_contains", "caption_starts_with", "caption_ends_with",
            "persian_text_exact", "persian_caption_exact", "media_types", "command_for", "caption_command",
            "and", "or", "not", "chat_type",
        })
        for op, fields in operators.items():
            with self.subTest(op=op):
                node = {"op": op}
                for name, field in fields.items():
                    if not field["required"]:
                        continue
                    if field["type"] == "filter_node":
                        node[name] = {"op": "text_exact", "value": "غیرمرتبط"}
                    elif field["type"] == "array":
                        node[name] = [field["choices"][0]] if field["items"] == "string" else [LEAF]
                    elif "choices" in field:
                        node[name] = field["choices"][0]
                    else:
                        self.assertEqual(field["type"], "string")
                        node[name] = "سلام"
                candidate = rule(node)
                fixture = {
                    "text": "/help@سلام" if op == "command_for" else "سلام",
                    "chat_type": "private", "web_app_data": "سلام",
                    "media_types": [palette["fixture"]["media_types"]["choices"][0]],
                }
                if op.startswith("caption_") or op == "persian_caption_exact":
                    fixture["caption"] = "/سلام" if op == "caption_command" else "سلام"
                self.assertEqual(plan([candidate]).preview(fixture)["matched_rule"], 1)
                for name in fields:
                    if fields[name]["required"]:
                        with self.assertRaises(ValueError):
                            filt({k: v for k, v in node.items() if k != name})
                    else:
                        self.assertEqual(filt(node).to_dict()["filter"][name], fields[name]["default"])
                        with self.assertRaises(ValueError):
                            filt({**node, name: "not a boolean"})
                with self.assertRaises(ValueError):
                    filt({**node, "other": 7})
        self.assertEqual(set(palette["action"]["operators"]), {"reply_text"})
        self.assertEqual(set(palette["action"]["operators"]["reply_text"]), {"text"})
        self.assertEqual(bt.ActionSpec.reply_text("سلام").preview()["target"], palette["action"]["fixed_target"])

    def test_advertised_boundaries_match_real_parsers(self):
        p = bt.WorkflowSpec.capabilities()
        f = p["filter"]["operators"]
        for op in ("text_exact", "text_contains", "text_starts_with", "text_ends_with", "web_app_data_exact",
                   "caption_exact", "caption_contains", "caption_starts_with", "caption_ends_with",
                   "persian_text_exact", "persian_caption_exact"):
            field = f[op]["value"]
            for n in {field["min_codepoints"], field["max_codepoints"]}:
                filt({"op": op, "value": "👋" * n})
            for n in {field["min_codepoints"] - 1, field["max_codepoints"] + 1}:
                with self.assertRaises(ValueError):
                    filt({"op": op, "value": "👋" * n})
        field = f["command_for"]["username"]
        for n in {field["min_codepoints"], field["max_codepoints"]}:
            filt({"op": "command_for", "username": "x" * n})
        for n in {field["min_codepoints"] - 1, field["max_codepoints"] + 1}:
            with self.assertRaises(ValueError):
                filt({"op": "command_for", "username": "x" * n})
        for name in ("name", "username"):
            field = f["caption_command"][name]
            for n in {field["min_codepoints"], field["max_codepoints"]}:
                filt({"op": "caption_command", "name": "x", name: "x" * n})
            for n in {field["min_codepoints"] - 1, field["max_codepoints"] + 1}:
                with self.assertRaises(ValueError):
                    filt({"op": "caption_command", "name": "x", name: "x" * n})
        self.assertIsNone(filt({"op": "caption_command", "name": "x"}).to_dict()["filter"]["username"])
        for op in ("and", "or"):
            field = f[op]["children"]
            for n in {field["min_items"], field["max_items"]}:
                filt({"op": op, "children": [LEAF] * n})
            for n in {field["min_items"] - 1, field["max_items"] + 1}:
                with self.assertRaises(ValueError):
                    filt({"op": op, "children": [LEAF] * n})
        node = LEAF
        for _ in range(1, p["filter"]["max_depth"]):
            node = {"op": "not", "child": node}
        filt(node)
        with self.assertRaises(ValueError):
            filt({"op": "not", "child": node})
        # A root + eight branches + leaves: both samples stay within width/depth.
        def broad_tree(count):
            remaining = count - 9
            groups = [remaining // 8 + (i < remaining % 8) for i in range(8)]
            return {"op": "or", "children": [
                {"op": "and", "children": [LEAF] * n} for n in groups]}
        filt(broad_tree(p["filter"]["max_nodes"]))
        with self.assertRaises(ValueError):
            filt(broad_tree(p["filter"]["max_nodes"] + 1))
        row = rule(LEAF)
        for n in {p["rules"]["min_items"], p["rules"]["max_items"]}:
            plan([row] * n)
        for n in {p["rules"]["min_items"] - 1, p["rules"]["max_items"] + 1}:
            with self.assertRaises(ValueError):
                plan([row] * n)
        limit = p["action"]["operators"]["reply_text"]["text"]["max_codepoints"]
        bt.ActionSpec.reply_text("🍎" * limit)
        for invalid in ("", "   ", "🍎" * (limit + 1)):
            with self.assertRaises(ValueError):
                bt.ActionSpec.reply_text(invalid)
        preview = plan([row]).preview
        limit = p["fixture"]["text"]["max_codepoints"]
        self.assertEqual(p["fixture"]["chat_type"]["choices"], f["chat_type"]["value"]["choices"])
        self.assertEqual(set(f["chat_type"]["value"]["choices"]), {"group", "channel", "private", "supergroup"})
        for text in (None, "", "س" * limit):
            for kind in p["fixture"]["chat_type"]["choices"]:
                preview({"text": text, "chat_type": kind})
                filt({"op": "chat_type", "value": kind})
        for bad in ({"text": "س" * (limit+1), "chat_type": "group"}, {"chat_type": "group"},
                    {"text": "", "chat_type": "unknown"}, {"text": None}, {"text": "", "chat_type": "private", "x": 7}):
            with self.assertRaises(ValueError):
                preview(bad)
        for spec, limit in ((filt(LEAF), p["filter"]["max_json_bytes"]),
                            (bt.ActionSpec.reply_text("👋"), p["action"]["max_json_bytes"]),
                            (plan([row]), p["max_json_bytes"])):
            raw = spec.to_json()
            raw += " " * (limit - len(raw.encode("utf-8")))
            self.assertEqual(type(spec).from_json(raw), spec)
            with self.assertRaises(ValueError):
                type(spec).from_json(raw + " ")
