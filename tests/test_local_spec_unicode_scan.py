"""Pure native spec validation preserves Unicode, errors and local behavior."""
from unittest import TestCase
import batoon as bt


class LocalSpecUnicodeScanTests(TestCase):
    def test_valid_text_fields_keep_exact_wire_and_preview_values(self):
        for text in ("A", "سلام", "😀", "e\u0301\u200c", "\ud7ff\ue000",
                     "\ufeff\uffff\U0010ffff", "متن\n\tخبر", "سلام 😀 "*48):
            action = bt.ActionSpec.reply_text(text)
            condition = bt.FilterSpec.text_exact(text)
            workflow = bt.WorkflowSpec.from_rules((condition, action))
            fixture = {"text": text, "chat_type": "private", "caption": text,
                       "web_app_data": text}
            self.assertEqual(action.to_dict()["action"]["text"], text)
            self.assertEqual(condition.to_dict()["filter"]["value"], text)
            self.assertEqual(workflow.preview(fixture)["action"]["text"], text)
            self.assertTrue(workflow.check_cases((fixture, 1, action)).ok)
            self.assertEqual(bt.WorkflowSpec.from_json(workflow.to_json()).to_dict(),
                             workflow.to_dict())

    def test_surrogate_validation_errors_keep_exact_text_field_precedence(self):
        action = bt.ActionSpec.reply_text("سلام")
        workflow = bt.WorkflowSpec.from_rules((bt.FilterSpec.text_exact("سلام"), action))
        for invalid in ("\ud800", "\udbff", "\udc00", "\udfff", "سلام\ud800", "\udfffhello"):
            with self.assertRaisesRegex(ValueError, "^Reply text must contain valid Unicode\\.$"):
                bt.ActionSpec.reply_text(invalid)
            with self.assertRaisesRegex(ValueError, "^Filter text must contain valid Unicode\\.$"):
                bt.FilterSpec.text_exact(invalid)
            for field, message in (
                ("text", "Invalid synthetic message text."),
                ("web_app_data", "Invalid synthetic Mini App data."),
                ("caption", "Invalid synthetic message caption."),
            ):
                fixture = {"text": "سلام", "chat_type": "private", field: invalid}
                with self.assertRaises(ValueError) as error:
                    workflow.preview(fixture)
                self.assertEqual(str(error.exception), message)
        with self.assertRaisesRegex(ValueError, "^Invalid synthetic message text\\.$"):
            workflow.preview({"text": "\ud800", "chat_type": "private", "caption": "\udfff"})

    def test_plain_string_requirement_and_bounds_remain(self):
        class StringSubclass(str):
            pass
        for bad in (None, 123, StringSubclass("سلام"), ""):
            with self.assertRaises(ValueError):
                bt.ActionSpec.reply_text(bad)
            with self.assertRaises(ValueError):
                bt.FilterSpec.text_exact(bad)
        self.assertEqual(bt.ActionSpec.reply_text("ی"*4096).to_dict()["action"]["text"], "ی"*4096)
        with self.assertRaises(ValueError):
            bt.ActionSpec.reply_text("ی"*4097)
        self.assertEqual(bt.FilterSpec.text_exact("ی"*512).to_dict()["filter"]["value"], "ی"*512)
        with self.assertRaises(ValueError):
            bt.FilterSpec.text_exact("ی"*513)
