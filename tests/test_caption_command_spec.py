"""Offline regressions for a bounded declarative caption command."""
from dataclasses import replace
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch

import batoon as bt


def document(**fields):
    return {"schema_version": 1, "filter": {"op": "caption_command", **fields}}


def fixture(caption=None, *, text=None, kinds=()):
    return {"caption": caption, "text": text, "chat_type": "private", "media_types": list(kinds)}


class CaptionCommandSpecTests(unittest.IsolatedAsyncioTestCase):
    def test_canonical_json_and_no_evaluation_at_parse(self):
        raw = document(name="upload")
        with patch.object(bt.filters, "caption_command", side_effect=AssertionError("early compile")):
            spec = bt.FilterSpec.from_dict(raw)
            self.assertEqual(spec, bt.FilterSpec.caption_command("upload", username=None))
        self.assertEqual(spec.to_dict(), document(name="upload", username=None))
        self.assertEqual(spec.to_json(), '{"schema_version":1,"filter":{"op":"caption_command","name":"upload","username":null}}')
        self.assertEqual(bt.FilterSpec.from_json(spec.to_json()), spec)
        named = bt.FilterSpec.caption_command("بایگانی", username="PrivateBot")
        self.assertEqual(named.to_dict(), document(name="بایگانی", username="PrivateBot"))
        self.assertEqual(bt.FilterSpec.from_json(named.to_json()), named)
        raw["filter"]["name"] = "changed"
        exported = named.to_dict()
        exported["filter"].clear()
        self.assertEqual(spec.to_dict(), document(name="upload", username=None))
        self.assertEqual(named.to_dict(), document(name="بایگانی", username="PrivateBot"))
        self.assertNotIn("PrivateBot", repr(named))

    def test_closed_schema_bounds_and_neutral_invalid_values(self):
        class HostileString(str):
            def __len__(self):
                raise AssertionError("custom method called")

        for bad in (None, 42, False, "", "bad name", "bad@name", "PRIVATE\ud800", "x"*129, HostileString("x")):
            with self.assertRaises(ValueError) as caught:
                bt.FilterSpec.caption_command(bad)
            self.assertNotIn("PRIVATE", str(caught.exception))
        for bad in (False, 42, "", "@Me", "bad name", "PRIVATE/path", "a:b", "a\\b", "x\ud800", "x"*129,
                    HostileString("MyBot")):
            with self.assertRaises(ValueError) as caught:
                bt.FilterSpec.caption_command("upload", username=bad)
            self.assertNotIn("PRIVATE", str(caught.exception))
        for raw in (document(), document(username="x"), document(name="x", ignore_case=False),
                    document(name="x", username="x", other=0)):
            with self.assertRaises(ValueError):
                bt.FilterSpec.from_dict(raw)
        with self.assertRaises(ValueError):
            bt.FilterSpec.from_json('{"schema_version":1,"filter":{"op":"caption_command","name":"x","name":"y"}}')
        long = bt.FilterSpec.caption_command("🦊" * 128, username="🦊" * 128)
        self.assertEqual(bt.FilterSpec.from_json(long.to_json()), long)

    def test_native_filter_parity_exact_token_and_addressed_target(self):
        for name, username, caption, text, expected in (
            ("upload", None, "/UPLOAD گزارش", None, True),
            ("upload", "MyBot", "/upload@MYBOT گزارش", None, True),
            ("upload", "MyBot", "/upload", None, True),
            ("upload", "MyBot", "/upload@OtherBot", None, False),
            ("upload", None, "/upload@MYBOT", None, False),
            ("upload", None, "/uploading", None, False),
            ("upload", None, " /upload", None, False),
            ("upload", "MyBot", "/upload@", None, False),
            ("upload", "MyBot", "/upload@MYBOT@Other", None, False),
            ("upload", None, None, "/upload", False),
            ("upload", None, 42, "/upload", False),
            ("upload", None, "/upload\ud800", None, False),
            ("Straße", None, "/STRASSE argument", None, True),
            ("legacy/path", None, "/legacy/path", None, True),
            ("بایگانی", None, "/بایگانی پرونده", "not a command", True),
        ):
            with self.subTest(name=name, caption=caption, username=username):
                sample = SimpleNamespace(text=text, caption=caption)
                spec = bt.FilterSpec.from_json(bt.FilterSpec.caption_command(name, username=username).to_json())
                native = bt.filters.caption_command(name, username=username)
                self.assertIs(native.matches(sample), expected)
                self.assertIs(spec.compile().matches(sample), expected)

    def test_preserves_typed_caption_override_without_consulting_text(self):
        class CustomMessage(bt.Message):
            @property
            def caption(self):
                return "/upload@MyBot typed argument"

        bot = AsyncMock(spec=bt.Bot)
        raw = {"message_id": 1, "chat": {"id": 2}, "text": "/wire", "caption": "/wire"}
        message = CustomMessage.from_dict(bot, raw)
        spec = bt.FilterSpec.caption_command("upload", username="MYBOT")
        self.assertTrue(spec.compile().matches(message))
        self.assertTrue(spec.compile().matches(replace(message, text="changed")))
        self.assertFalse(spec.compile().matches(bt.Message.from_dict(bot, raw)))
        self.assertFalse(bt.FilterSpec.caption_command("wire").compile().matches(message))
        self.assertEqual(bot.mock_calls, [])

    def test_workflow_document_media_composition_and_first_match(self):
        upload = bt.FilterSpec.caption_command("upload", username="MyBot")
        both = bt.FilterSpec.from_dict({"schema_version": 1, "filter": {"op": "and", "children": [
            upload.to_dict()["filter"], bt.FilterSpec.media_types("photo").to_dict()["filter"],
        ]}})
        answer = bt.ActionSpec.reply_text("received photo")
        fallback = bt.ActionSpec.reply_text("other photo")
        plan = bt.WorkflowSpec.from_rules((both, answer), (bt.FilterSpec.media_types("photo"), fallback))
        restored = bt.WorkflowSpec.from_json(plan.to_json())
        cases = (
            (fixture("/upload@MYBOT گزارش PRIVATE", kinds=("photo",)), 1, answer),
            (fixture("/upload", kinds=("photo",)), 1, answer),
            (fixture("/uploading", kinds=("photo",)), 2, fallback),
            (fixture("/upload@OtherBot", kinds=("photo",)), 2, fallback),
            (fixture(None, text="/upload", kinds=("photo",)), 2, fallback),
            (fixture("/upload@MyBot", kinds=("document",)), None, None),
        )
        self.assertEqual(restored.preview(cases[0][0])["matched_rule"], 1)
        self.assertEqual(restored.matching_rules(cases[0][0]), (1, 2))
        report = restored.check_cases(*cases)
        self.assertTrue(report.ok)
        self.assertEqual(report.passed, len(cases))
        self.assertNotIn("PRIVATE", repr(report))
        self.assertNotIn("PRIVATE", repr(restored.preview(cases[0][0])))

    def test_legacy_filter_and_workflow_json_remain_exact(self):
        old = (
            '{"schema_version":1,"rules":[{"filter":{"schema_version":1,"filter":'
            '{"op":"caption_exact","value":"/upload","ignore_case":false}},"action":'
            '{"schema_version":1,"action":{"op":"reply_text","text":"old"}}}]}'
        )
        plan = bt.WorkflowSpec.from_json(old)
        self.assertEqual(plan.to_json(), old)
        self.assertEqual(plan.preview(fixture("/upload"))["matched_rule"], 1)
        self.assertIsNone(plan.preview(fixture("/upload argument"))["matched_rule"])
        self.assertIsNone(plan.preview(fixture("/UPLOAD"))["matched_rule"])

    async def test_real_mocked_dispatch_and_no_implicit_caption_command_precedence(self):
        bot = AsyncMock(spec=bt.Bot)
        app = bt.App(bot)
        text_handler, caption_handler, fallback = AsyncMock(), AsyncMock(), AsyncMock()
        app.command("upload")(text_handler)
        spec = bt.FilterSpec.caption_command("upload", username="MyBot")
        app.on_message(spec.compile())(caption_handler)
        app.on_message()(fallback)
        examples = (
            {"text": "/upload", "caption": "/upload@MYBOT simultaneous"},
            {"text": None, "caption": "/upload@MYBOT report"},
            {"text": None, "caption": "/upload@Other"},
            {"text": None, "caption": "/uploading"},
        )
        for idx, fields in enumerate(examples, 1):
            await app.dispatch({"update_id": idx, "message": {"message_id": idx, "chat": {"id": 2}, **fields}})
        text_handler.assert_awaited_once()
        caption_handler.assert_awaited_once()
        self.assertEqual(caption_handler.await_args.args[0].caption_command_args, "report")
        self.assertEqual(fallback.await_count, 2)
        self.assertEqual(bot.mock_calls, [])
