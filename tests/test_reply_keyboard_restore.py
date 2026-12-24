"""Deferred offline strict reply keyboard restoration acceptance fixtures."""
import json
import unittest

import httpx

import batoon as bt


_MARKER = "synthetic-private-keyboard"


def original():
    return bt.ReplyKeyboardMarkup(
        ["راهنما", bt.KeyboardButton("Typed only")],
        [bt.KeyboardButton.contact("تماس", style="primary"), bt.KeyboardButton.location("موقعیت", style="success")],
        [bt.KeyboardButton.web_app("فرم", "https://example.invalid/form", style="danger"),
         bt.KeyboardButton("Styled only", style="success")],
    )


def payload(button):
    return {"keyboard": [[button]]}


class ReplyKeyboardRestoreTests(unittest.TestCase):
    def test_roundtrip_actions_and_plain_typed_distinction(self):
        wire = original().to_dict()
        restored = bt.ReplyKeyboardMarkup.from_dict(wire)
        self.assertEqual(restored.to_dict(), wire)
        self.assertIs(type(restored._rows[0][0]), str)
        self.assertIs(type(restored._rows[0][1]), bt.KeyboardButton)
        self.assertTrue(restored._rows[1][0].request_contact)
        self.assertTrue(restored._rows[1][1].request_location)
        self.assertEqual(restored._rows[2][0].web_app_url, "https://example.invalid/form")
        self.assertEqual(restored._rows[2][0].style, "danger")
        self.assertEqual(restored._rows[2][1].style, "success")

    def test_detachment_subclass_and_compose(self):
        class CustomKeyboard(bt.ReplyKeyboardMarkup):
            pass
        expected = original().to_dict()
        source = original().to_dict()
        restored = CustomKeyboard.from_dict(source)
        self.assertIs(type(restored), CustomKeyboard)
        source["keyboard"][2][0]["web_app"]["url"] = "https://example.invalid/changed"
        source["keyboard"].clear()
        self.assertEqual(restored.to_dict(), expected)
        output = restored.to_dict()
        output["keyboard"][1][0]["request_contact"] = False
        output["keyboard"].clear()
        self.assertEqual(restored.to_dict(), expected)
        second = bt.ReplyKeyboardMarkup.from_dict(expected)
        restored._rows[0][1].__init__("changed")
        restored.row("appended")
        self.assertEqual(second.to_dict(), expected)
        composed = CustomKeyboard.compose(second, bt.ReplyKeyboardMarkup(["راهنمای اضافی"]))
        self.assertIs(type(composed), CustomKeyboard)
        self.assertEqual(composed.to_dict()["keyboard"][-1], ["راهنمای اضافی"])
        self.assertEqual(second.to_dict(), expected)

    def test_invalid_wire_shapes_do_not_fall_back_to_raw(self):
        class CustomDict(dict):
            pass
        class CustomList(list):
            pass
        class CustomText(str):
            pass
        for malformed in (
            None, [], {}, {"keyboard": []}, {"keyboard": ()}, {"keyboard": [()]}, {"keyboard": [[]]},
            {"keyboard": [["x"]], "resize_keyboard": True}, {"inline_keyboard": []},
            CustomDict({"keyboard": [["x"]]}), {"keyboard": CustomList([["x"]])},
            payload(CustomText("x")), payload(None), payload({"text": None}),
            payload({"request_contact": True}), payload({"text": "x", "request_contact": False}),
            payload({"text": "x", "request_location": 1}),
            payload({"text": "x", "request_contact": None}),
            payload({"text": "x", "request_contact": True, "request_location": True}),
            payload({"text": "x", "request_location": True, "web_app": {"url": "https://example.invalid"}}),
            payload({"text": "x", "web_app": {}}), payload({"text": "x", "web_app": None}),
            payload({"text": "x", "web_app": {"url": "https://example.invalid", "extra": _MARKER}}),
            payload({"text": "x", "callback_data": _MARKER}), payload({"text": "x", "style": _MARKER}),
            payload({"text": "x", "style": None}), payload({"text": "x", "extra": _MARKER}),
        ):
            with self.assertRaises((TypeError, ValueError)) as caught:
                bt.ReplyKeyboardMarkup.from_dict(malformed)
            self.assertNotIn(_MARKER, str(caught.exception))

    def test_native_validation_and_size_bounds(self):
        for malformed in (
            payload(" "), payload({"text": ""}), payload({"text": "x", "web_app": {"url": "http://example.invalid"}}),
            payload({"text": "x", "web_app": {"url": "https://example.invalid:99999"}}),
            payload(_MARKER + "\ud800"), payload("x" * 4097), payload({"text": "x", "web_app": {"url": "x" * 4097}}),
            {"keyboard": [["x"]] * 65}, {"keyboard": [["x"] * 65]},
            {"keyboard": [["x"] * 64] * 4 + [["overflow"]]},
            {"keyboard": [["😀" * 4096]] * 33},
        ):
            with self.assertRaises(ValueError) as caught:
                bt.ReplyKeyboardMarkup.from_dict(malformed)
            self.assertNotIn(_MARKER, str(caught.exception))
            self.assertIsNone(caught.exception.__context__)
        for valid in (payload("😀" * 4096), {"keyboard": [["x"]] * 64},
                      {"keyboard": [["x"] * 64] * 4}, {"keyboard": [["😀" * 4096]] * 32}):
            self.assertEqual(bt.ReplyKeyboardMarkup.from_dict(valid).to_dict(), valid)

    def test_colliding_custom_key_not_invoked_by_parser(self):
        class Collision:
            armed = False
            def __hash__(self):
                return hash("text")
            def __eq__(self, other):
                if self.armed:
                    raise AssertionError("invalid key equality must not run")
                return False
        key = Collision()
        record = {key: _MARKER, "text": "x"}
        del record[key]
        record[key] = _MARKER
        key.armed = True
        with self.assertRaises(TypeError) as caught:
            bt.ReplyKeyboardMarkup.from_dict(payload(record))
        self.assertNotIn(_MARKER, str(caught.exception))


class ReplyKeyboardRestoreInteractionTests(unittest.IsolatedAsyncioTestCase):
    async def test_persist_restore_compose_and_explicit_mock_send(self):
        calls = []

        def respond(request: httpx.Request) -> httpx.Response:
            calls.append(json.loads(request.content))
            return httpx.Response(200, json={"ok": True, "result": {"message_id": 11, "chat": {"id": -42}}})

        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as http:
            bot = bt.Bot("synthetic-token", http_client=http)
            state = bt.BoundState(bt.MemoryStateStore(), (-42, 7))
            wire = original().to_dict()
            await state.set("onboarding", data={"keyboard": wire})
            wire["keyboard"].clear()
            record = await state.get()
            restored = bt.ReplyKeyboardMarkup.from_dict(record.data["keyboard"])
            composed = bt.ReplyKeyboardMarkup.compose(restored, bt.ReplyKeyboardMarkup(["ادامه"]))
            self.assertEqual(restored.to_dict(), original().to_dict())
            self.assertEqual(calls, [])
            sent = await bot.send_text(-42, "شروع", reply_markup=composed)
            self.assertEqual(sent.message_id, 11)
            self.assertEqual(calls, [{"chat_id": -42, "text": "شروع", "reply_markup": composed.to_dict()}])
