"""Deferred, offline strict typed inline keyboard restoration acceptance fixtures."""
import unittest
from unittest.mock import AsyncMock

import batoon as bt


_MARKER = "synthetic-private-keyboard-marker"


def original():
    return bt.InlineKeyboard().row(
        bt.InlineButton.callback("راهنما", "menu:1", style="primary"),
        bt.InlineButton.link("Link", "http://example.invalid/path", style="success"),
        bt.InlineButton.copy_text("Copy", "رمز نمونه", style="danger"),
    ).row(
        bt.InlineButton.web_app("Form", "https://example.invalid/form"),
        bt.InlineButton("Disabled styled", is_disabled=True, style="primary"),
        bt.InlineButton.disabled(""),
    )


def payload(button):
    return {"inline_keyboard": [[button]]}


class InlineKeyboardRestoreTests(unittest.TestCase):
    def test_roundtrip_every_supported_action_style_order_and_empty(self):
        wire = original().to_dict()
        restored = bt.InlineKeyboard.from_dict(wire)
        self.assertIs(type(restored), bt.InlineKeyboard)
        self.assertEqual(restored.to_dict(), wire)
        self.assertIs(type(restored._rows[0]), bt.InlineRow)
        self.assertTrue(all(type(button) is bt.InlineButton for row in restored._rows for button in row.buttons))
        self.assertEqual(restored._rows[1].buttons[1].style, "primary")
        self.assertTrue(restored._rows[1].buttons[1].is_disabled)
        self.assertEqual(bt.InlineKeyboard.from_dict({"inline_keyboard": []}).to_dict(), {"inline_keyboard": []})

    def test_detaches_input_output_layout_and_preserves_subclass(self):
        class CustomKeyboard(bt.InlineKeyboard):
            pass
        wire = original().to_dict()
        expected = original().to_dict()
        restored = CustomKeyboard.from_dict(wire)
        self.assertIs(type(restored), CustomKeyboard)
        wire["inline_keyboard"][0][0]["callback_data"] = "changed"
        wire["inline_keyboard"][1][0]["web_app"]["url"] = "https://example.invalid/changed"
        wire["inline_keyboard"].clear()
        self.assertEqual(restored.to_dict(), expected)
        outbound = restored.to_dict()
        outbound["inline_keyboard"][0][2]["copy_text"]["text"] = "changed"
        outbound["inline_keyboard"].clear()
        self.assertEqual(restored.to_dict(), expected)
        second = bt.InlineKeyboard.from_dict(expected)
        restored._rows[0].buttons[0].__init__("new", callback_data="changed")
        restored.row(bt.InlineButton.disabled("appended"))
        self.assertEqual(second.to_dict(), expected)

    def test_exact_shape_rejects_unknown_extra_and_ambiguous_actions(self):
        for malformed in (None, [], "raw", {"inline_keyboard": ()}, {"inline_keyboard": [()]},
                          payload(None), payload({"text": None, "callback_data": "x"}),
                          payload({"text": "x", "callback_data": None}),
                          payload({"text": "x", "copy_text": None}),
                          payload({"text": "x", "web_app": {"url": 7}}),
                          payload({"text": "x", "style": None, "disabled": {}})):
            with self.subTest(kind=type(malformed)), self.assertRaises(TypeError):
                bt.InlineKeyboard.from_dict(malformed)
        for malformed in ({}, {"inline_keyboard": [], "extra": _MARKER}, {"keyboard": []},
                          {"inline_keyboard": [[]]}, {"inline_keyboard": [[{"text": "x", "disabled": {}}]*5]},
                          payload({"text": "x"}), payload({"callback_data": "x"}),
                          payload({"text": "x", "callback_data": "x", "url": "https://example.invalid"}),
                          payload({"text": "x", "unknown": _MARKER}),
                          payload({"text": "x", "disabled": {"extra": _MARKER}}),
                          payload({"text": "x", "copy_text": {}}),
                          payload({"text": "x", "copy_text": {"text": "x", "extra": _MARKER}}),
                          payload({"text": "x", "web_app": {"url": "https://example.invalid", "extra": _MARKER}}),
                          payload({"text": "x", "style": _MARKER, "disabled": {}})):
            with self.assertRaises(ValueError) as caught:
                bt.InlineKeyboard.from_dict(malformed)
            self.assertNotIn(_MARKER, str(caught.exception))
        class CustomDict(dict):
            pass
        class CustomList(list):
            pass
        class CustomText(str):
            pass
        for malformed in (CustomDict({"inline_keyboard": []}), {"inline_keyboard": CustomList()},
                          payload({"text": CustomText("x"), "disabled": {}})):
            with self.assertRaises(TypeError):
                bt.InlineKeyboard.from_dict(malformed)

    def test_supported_action_validation_and_snapshot_budget(self):
        for malformed in (payload({"text": "x", "callback_data": ""}),
                          payload({"text": "x", "callback_data": "😀" * 17}),
                          payload({"text": "x", "copy_text": {"text": ""}}),
                          payload({"text": "x", "copy_text": {"text": "x" * 257}}),
                          payload({"text": "x", "web_app": {"url": "http://example.invalid"}}),
                          payload({"text": "x", "url": " "}),
                          payload({"text": _MARKER + "\ud800", "disabled": {}}),
                          payload({"text": "x" * 4097, "disabled": {}})):
            with self.assertRaises(ValueError) as caught:
                bt.InlineKeyboard.from_dict(malformed)
            self.assertNotIn(_MARKER, str(caught.exception))
            self.assertIsNone(caught.exception.__context__)
        valid = payload({"text": "😀" * 4096, "callback_data": "😀" * 16})
        self.assertEqual(bt.InlineKeyboard.from_dict(valid).to_dict(), valid)
        full = {"inline_keyboard": [[{"text": "x", "disabled": {}}] * 4 for _ in range(64)]}
        self.assertEqual(bt.InlineKeyboard.from_dict(full).to_dict(), full)
        with self.assertRaises(ValueError):
            bt.InlineKeyboard.from_dict({"inline_keyboard": [[{"text": "x", "disabled": {}}]] * 65})
        with self.assertRaises(ValueError):
            bt.InlineKeyboard.from_dict({"inline_keyboard": [[{"text": "😀" * 4096, "disabled": {}}]] * 33})
        private = bt.InlineKeyboard.from_dict(payload({"text": _MARKER, "copy_text": {"text": _MARKER}}))
        self.assertNotIn(_MARKER, repr(private._rows[0]))
        self.assertNotIn(_MARKER, repr(private._rows[0].buttons[0]))

    def test_native_button_hooks_and_exact_ascii_snapshot_budgets(self):
        class CustomText(str):
            def __len__(self):
                raise AssertionError("validator must use the underlying string")

            def isascii(self):
                raise AssertionError("validator must not call subclass methods")

            def encode(self, *args, **kwargs):
                raise AssertionError("validator must use the underlying string")

        text = CustomText("ascii label")
        callback = CustomText("x" * 64)
        copy = CustomText("x" * 256)
        self.assertIs(bt.InlineButton.callback(text, callback).to_dict()["callback_data"], callback)
        self.assertIs(bt.InlineButton.copy_text(text, copy).to_dict()["copy_text"]["text"], copy)
        with self.assertRaisesRegex(ValueError, "valid UTF-8"):
            bt.InlineButton.callback(text, CustomText("x\ud800"))
        with self.assertRaisesRegex(ValueError, "exactly one action"):
            bt.InlineButton(text, callback_data=callback, is_disabled=True)

        # 128 × 4096 ASCII units exactly fill the complete snapshot budget.
        row = [{"text": "x" * 4096, "disabled": {}}] * 4
        exact_budget = {"inline_keyboard": [row] * 32}
        self.assertEqual(bt.InlineKeyboard.from_dict(exact_budget).to_dict(), exact_budget)
        with self.assertRaisesRegex(ValueError, "total UTF-8 text limit"):
            bt.InlineKeyboard.from_dict({"inline_keyboard": [row] * 32 + [[{"text": "x", "disabled": {}}]]})

    def test_invalid_colliding_key_does_not_invoke_custom_equality(self):
        class Collision:
            armed = False
            def __hash__(self):
                return hash("text")
            def __eq__(self, other):
                if self.armed:
                    raise AssertionError("snapshot parser must not invoke malformed-key equality")
                return False
        key = Collision()
        raw = {key: _MARKER, "text": "label", "callback_data": "x"}
        del raw[key]
        raw[key] = _MARKER  # Known keys now precede the malformed key in iteration.
        key.armed = True
        with self.assertRaises(TypeError) as caught:
            bt.InlineKeyboard.from_dict(payload(raw))
        self.assertNotIn(_MARKER, str(caught.exception))


class InlineKeyboardRestoreInteractionTests(unittest.IsolatedAsyncioTestCase):
    async def test_persist_restore_and_explicit_edit_only_by_caller(self):
        bot = AsyncMock(spec=bt.Bot)
        bot.call.return_value = True
        app = bt.App(bot)
        state = app.state_for_ids(-42, 7)
        wire = original().to_dict()
        await state.set("menu", data={"markup": wire})
        wire["inline_keyboard"].clear()
        record = await state.get()
        restored = bt.InlineKeyboard.from_dict(record.data["markup"])
        self.assertEqual(restored.to_dict(), original().to_dict())
        self.assertFalse(bot.mock_calls)
        message = bt.Message.from_dict(bot, {"message_id": 10, "chat": {"id": -42}})
        # A caller's explicit operation is still required; restoring alone does nothing.
        self.assertTrue(await message.edit_reply_markup(restored))
        bot.call.assert_awaited_once_with("editMessageReplyMarkup", chat_id=-42, message_id=10,
                                          reply_markup=original().to_dict())
        self.assertEqual(message.raw["reply_markup"], original().to_dict())
