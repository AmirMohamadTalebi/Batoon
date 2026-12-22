"""Portable intent and offline preview only; no Bale sends or real accounts."""
import json
import unittest
from contextlib import ExitStack
from dataclasses import FrozenInstanceError
from unittest.mock import patch

import batoon as bt


def document(text="سلام"):
    return {"schema_version": 1, "action": {"op": "reply_text", "text": text}}


class ActionSpecTests(unittest.TestCase):
    def test_simple_factory_roundtrip_preserves_literal_and_fixed_target(self):
        literal = "  سلام امیر 👋🏽\n{{chat.id}} — <b>فقط متن</b>  "
        spec = bt.ActionSpec.reply_text(literal)
        self.assertEqual(bt.ActionSpec.from_json(spec.to_json()), spec)
        self.assertEqual(bt.ActionSpec.from_dict(json.loads(spec.to_json())), spec)
        self.assertEqual(spec.to_dict(), document(literal))
        self.assertEqual(spec.preview(), {"operation": "reply_text", "target": "triggering_chat", "text": literal})
        self.assertNotIn("امیر", repr(spec))
        with self.assertRaises(FrozenInstanceError):
            spec._text = "other"

    def test_copies_detached_and_preview_cannot_be_imported_as_an_approved_action(self):
        source = document("original")
        spec = bt.ActionSpec.from_dict(source)
        source["action"]["text"] = "different"
        exported = spec.to_dict()
        exported["action"]["text"] = "also different"
        view = spec.preview()
        view.update({"target": "other_chat", "approved": True, "text": "changed"})
        self.assertEqual(spec.to_dict(), document("original"))
        self.assertEqual(spec.preview()["target"], "triggering_chat")
        with self.assertRaises(ValueError):
            bt.ActionSpec.from_dict(view)

    def test_untrusted_directives_targets_and_operations_rejected_no_dynamic_dispatch(self):
        fields = {"chat_id": 17, "target": "triggering_chat", "url": "https://example.invalid/",
                  "token": "PRIVATE-TEST", "approved": True, "method": "sendMessage",
                  "code": "pass", "parse_mode": "HTML", "handler": "callback",
                  "permissions": [], "action_id": 7, "kwargs": {}}
        for key, value in fields.items():
            for item in ({**document(), key: value},
                         {"schema_version": 1, "action": {**document()["action"], key: value}}):
                with self.subTest(field=key), self.assertRaises(ValueError) as exc:
                    bt.ActionSpec.from_dict(item)
                self.assertNotIn("PRIVATE-TEST", str(exc.exception))
        for operation in ("send_message", "answer_pre_checkout_query", "promote_chat_member",
                          "open_url", "eval", "__call__", "REPLY_TEXT", None, {}):
            with self.assertRaises(ValueError):
                bt.ActionSpec.from_dict({"schema_version": 1, "action": {"op": operation, "text": "x"}})
        for version in (0, 2, True, 1.0, "1"):
            with self.assertRaises(ValueError):
                bt.ActionSpec.from_dict({**document(), "schema_version": version})

    def test_literal_unicode_and_raw_input_limits_with_closed_schema(self):
        for text in (None, "", "   \n", False, 2, ["not text"], "x"*4097, "\udfff"):
            with self.assertRaises(ValueError):
                bt.ActionSpec.reply_text(text)
        maximum = "👋" * 4096
        self.assertEqual(bt.ActionSpec.from_json(bt.ActionSpec.reply_text(maximum).to_json()).preview()["text"], maximum)
        for source in (
            '{"schema_version":1,"schema_version":1,"action":{"op":"reply_text","text":"yes"}}',
            '{"schema_version":1,"action":{"op":"reply_text","text":"a","text":"b"}}',
            '{"schema_version":1,"action":{"op":"reply_text","text":NaN}}',
            " "*32769, '["' + "🙂"*8192 + '"]', "["*1500 + "]"*1500, "PRIVATE-TEST",
        ):
            with self.assertRaises(ValueError) as ctx:
                bt.ActionSpec.from_json(source)
            self.assertNotIn("PRIVATE-TEST", str(ctx.exception))

    def test_preview_is_entirely_local_no_code_object_or_predicate_inspection(self):
        def fail(*args, **kwargs):
            raise AssertionError("unexpected side effect")
        class UnsupportedMapping(dict):
            __iter__ = items = keys = get = __getitem__ = fail
        class UnsupportedText:
            __str__ = __repr__ = __call__ = fail
        with ExitStack() as stack:
            for target in ("builtins.open", "socket.socket", "sqlite3.connect", "os.getenv",
                           "batoon.Bot.__init__", "batoon.Bot.call", "batoon.App.dispatch"):
                stack.enter_context(patch(target, side_effect=fail))
            for item in (UnsupportedMapping(document()), document(UnsupportedText())):
                with self.assertRaises(ValueError):
                    bt.ActionSpec.from_dict(item)
            spec = bt.ActionSpec.from_json(bt.ActionSpec.reply_text("without IO").to_json())
            self.assertEqual(spec.preview()["text"], "without IO")
            for method in ("run", "execute", "dispatch", "send", "compile"):
                self.assertFalse(hasattr(spec, method))
