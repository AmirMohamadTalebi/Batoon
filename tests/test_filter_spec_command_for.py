import unittest
from unittest.mock import AsyncMock, patch

import batoon as bt


def document(**node):
    return {"schema_version": 1, "filter": {"op": "command_for", **node}}


class FilterSpecCommandForTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.bot = AsyncMock(spec=bt.Bot)

    async def test_canonical_json_and_detachment(self):
        raw = document(username="PrivateBot")
        with patch("batoon.filters.command_for", side_effect=AssertionError("parse must not compile")):
            spec = bt.FilterSpec.from_dict(raw)
        self.assertEqual(spec.to_dict(), document(username="PrivateBot", include_unaddressed=True))
        self.assertEqual(bt.FilterSpec.from_json(spec.to_json()), spec)
        raw["filter"]["username"] = "new"
        exported = spec.to_dict()
        exported["filter"].clear()
        self.assertEqual(spec.to_dict(), document(username="PrivateBot", include_unaddressed=True))
        self.assertNotIn("PrivateBot", repr(spec))

    async def test_closed_shape_bounds_and_neutral_invalid_values(self):
        class CustomText(str):
            pass
        for invalid in (None, True, 1, "", "@", "My Bot", "PRIVATE/path", "a:b", "a\ud800",
                        "x"*129, CustomText("MyBot")):
            with self.assertRaises(ValueError) as caught:
                bt.FilterSpec.from_dict(document(username=invalid))
            self.assertNotIn("PRIVATE", str(caught.exception))
        for raw in (document(), document(username="MyBot", extra=0), document(username="MyBot", include_unaddressed=1)):
            with self.assertRaises(ValueError):
                bt.FilterSpec.from_dict(raw)
        with self.assertRaises(ValueError):
            bt.FilterSpec.from_json('{"schema_version":1,"filter":{"op":"command_for","username":"a","username":"b"}}')
        self.assertEqual(bt.FilterSpec.command_for("x"*128).to_dict()["filter"]["username"], "x"*128)

    async def test_native_filter_parity_and_registration(self):
        spec = bt.FilterSpec.command_for("MyBot", include_unaddressed=False)
        native = bt.filters.command_for("MyBot", include_unaddressed=False)
        compiled = spec.compile()
        app = bt.App(self.bot)
        calls = []

        @app.on_message(compiled)
        async def local(message):
            calls.append("local")

        @app.on_message()
        async def fallback(message):
            calls.append("fallback")

        for idx, (text, caption, expected) in enumerate((
            ("/help@MYBOT", None, True), ("/legacy/path@MyBot", None, True),
            ("/help@OtherBot", None, False), ("/help", None, False),
            (None, "/help@MyBot", False), ("/help@", None, False), ("/x " + "x"*4094, None, False),
        )):
            raw = {"message_id": 1, "chat": {"id": 42}, "text": text, "caption": caption}
            message = bt.Message.from_dict(self.bot, raw)
            self.assertIs(native.matches(message), expected)
            self.assertIs(compiled.matches(message), expected)
            await app.dispatch({"update_id": idx, "message": raw})
        self.assertEqual(calls, ["local", "local"] + ["fallback"]*5)
        self.assertFalse(self.bot.mock_calls)

    async def test_workflow_fixture_and_case_report(self):
        command = bt.FilterSpec.command_for("MyBot", include_unaddressed=False)
        combined = bt.FilterSpec({"schema_version": 1, "filter": {"op": "and", "children": [
            bt.FilterSpec.chat_type("group").to_dict()["filter"], command.to_dict()["filter"],
        ]}})
        action = bt.ActionSpec.reply_text("answer")
        plan = bt.WorkflowSpec.from_rules((combined, action))
        cases = (
            ({"text": "/help@MYBOT", "chat_type": "group"}, 1, action),
            ({"text": "/help@OtherBot", "chat_type": "group"}, None, None),
            ({"text": "/help", "chat_type": "group"}, None, None),
            ({"text": "/help@MYBOT", "chat_type": "private"}, None, None),
        )
        self.assertEqual(plan.preview(cases[0][0])["matched_rule"], 1)
        self.assertTrue(plan.check_cases(*cases).ok)
        self.assertTrue(bt.WorkflowSpec.from_json(plan.to_json()).check_cases(*cases).ok)
