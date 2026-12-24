"""Offline tests for the Bale conversation keyboard and markup compatibility."""
import json
import tempfile
import unittest
from unittest.mock import patch
from email import policy
from email.parser import BytesParser
from pathlib import Path

import httpx

import batoon as bt


class ReplyKeyboardValidationTests(unittest.TestCase):
    def test_rows_can_mix_text_and_typed_buttons_and_snapshot_inputs(self):
        first = ["راهنما"]
        keyboard = bt.ReplyKeyboardMarkup(first)
        first.clear()
        self.assertIs(keyboard.row(
            bt.KeyboardButton("گزینه", style="primary"),
            bt.KeyboardButton.contact("شماره تماس"),
            bt.KeyboardButton.location("موقعیت", style="success"),
            bt.KeyboardButton.web_app("فرم", "https://example.com/form"),
            "لغو",
        ), keyboard)
        expected = {
            "keyboard": [
                ["راهنما"],
                [
                    {"text": "گزینه", "style": "primary"},
                    {"text": "شماره تماس", "request_contact": True},
                    {"text": "موقعیت", "request_location": True, "style": "success"},
                    {"text": "فرم", "web_app": {"url": "https://example.com/form"}},
                    "لغو",
                ],
            ],
        }
        self.assertEqual(keyboard.to_dict(), expected)
        keyboard.to_dict()["keyboard"][0].clear()
        self.assertEqual(keyboard.to_dict(), expected)

    def test_compose_keeps_separate_reply_menus(self):
        class Menu(bt.ReplyKeyboardMarkup):
            pass

        common = bt.ReplyKeyboardMarkup(["Help"])
        contact = bt.ReplyKeyboardMarkup([bt.KeyboardButton.contact("Contact")])
        combined = Menu.compose(common, bt.ReplyKeyboardMarkup(), contact)
        self.assertIs(type(combined), Menu)
        expected = {"keyboard": [["Help"], [{"text": "Contact", "request_contact": True}]]}
        self.assertEqual(combined.to_dict(), expected)
        common.row("Other")
        self.assertEqual(combined.to_dict(), expected)
        combined.row("Cancel")
        self.assertEqual(contact.to_dict(), {"keyboard": [[{"text": "Contact", "request_contact": True}]]})
        self.assertEqual(Menu.compose().row("Start").to_dict(), {"keyboard": [["Start"]]})
        with self.assertRaises(TypeError):
            Menu.compose(common, bt.InlineKeyboard())

    def test_copy_preserves_template_and_mixed_button_types(self):
        base = bt.ReplyKeyboardMarkup(["Help", bt.KeyboardButton.contact("Contact")])
        original = base.to_dict()
        special = base.copy().row("Cancel")
        self.assertEqual(base.to_dict(), original)
        base.row("Back")
        self.assertEqual(special.to_dict(), {"keyboard": [
            ["Help", {"text": "Contact", "request_contact": True}], ["Cancel"],
        ]})
        self.assertEqual(bt.ReplyKeyboardMarkup().copy().row("Start").to_dict(),
                         {"keyboard": [["Start"]]})

    def test_rejects_bad_row_types_and_empty_menu_or_label(self):
        with self.assertRaises(TypeError):
            bt.ReplyKeyboardMarkup("منو")
        with self.assertRaises(TypeError):
            bt.ReplyKeyboardMarkup().row(bt.InlineButton.callback("اینلاین", "data"))
        with self.assertRaises(ValueError):
            bt.ReplyKeyboardMarkup().to_dict()
        with self.assertRaises(ValueError):
            bt.ReplyKeyboardMarkup().row()
        with self.assertRaises(ValueError):
            bt.ReplyKeyboardMarkup().row(" \n")
        with self.assertRaises(ValueError):
            bt.KeyboardButton("")

    def test_special_action_checks_and_removal(self):
        with self.assertRaises(ValueError):
            bt.KeyboardButton("ارسال", request_contact=True, request_location=True)
        with self.assertRaises(TypeError):
            bt.KeyboardButton("ارسال", request_contact=1)
        with self.assertRaises(ValueError):
            bt.KeyboardButton("ارسال", style="unknown")
        for url in ("http://example.com/form", "https://", "https://example.com:bad", "https://a/b c"):
            with self.subTest(url=url), self.assertRaises(ValueError):
                bt.KeyboardButton.web_app("فرم", url)
        self.assertEqual(bt.KeyboardButton("متن").to_dict(), {"text": "متن"})
        self.assertEqual(bt.ReplyKeyboardRemove().to_dict(), {"remove_keyboard": True})


class MiniAppButtonParityTests(unittest.TestCase):
    def test_web_app_url_syntax_matches_for_both_typed_button_models(self):
        invalid = (
            "http://example.invalid/synthetic-secret", "https:///synthetic-secret",
            "https://:443/synthetic-secret", "https://[broken/synthetic-secret",
            "https://example.invalid:bad/synthetic-secret", "https://example.invalid:65536/synthetic-secret",
            "https://example.invalid:-1/synthetic-secret", "https://example.invalid/a synthetic-secret",
            "https://example.invalid/synthetic-secret\t", "https://example.invalid/synthetic-secret\x00",
            "https://example.invalid/قبل\u00a0synthetic-secret",
            "https://example.invalid/synthetic-secret\ud800",
            "https://example.invalid/form?synthetic-secret=\udfff",
        )
        with patch("socket.getaddrinfo", side_effect=AssertionError("no network lookup")):
            for model in (bt.InlineButton, bt.KeyboardButton):
                for make in (model.web_app, lambda title, url: model(title, web_app_url=url)):
                    for url in invalid:
                        with self.subTest(model=model.__name__, url=url):
                            with self.assertRaisesRegex(ValueError, "valid HTTPS URL") as caught:
                                make("مینی‌اپ", url)
                            self.assertNotIn("synthetic-secret", str(caught.exception))
                            self.assertIsNone(caught.exception.__context__)
                    for value in (False, 42, b"https://example.invalid/"):
                        with self.assertRaisesRegex(TypeError, "URL must be a string"):
                            make("مینی‌اپ", value)

    def test_web_app_factories_reject_none_but_dataclass_none_remains_optional(self):
        for model in (bt.InlineButton, bt.KeyboardButton):
            with self.subTest(model=model.__name__), self.assertRaisesRegex(
                TypeError, "A mini app URL must be a string."
            ):
                model.web_app("فرم", None)
        self.assertEqual(bt.KeyboardButton("فرم", web_app_url=None).to_dict(), {"text": "فرم"})
        self.assertEqual(bt.InlineButton("فرم", callback_data="example", web_app_url=None).to_dict(),
                         {"text": "فرم", "callback_data": "example"})

    def test_valid_web_app_urls_are_serialized_verbatim_and_plain_link_is_unchanged(self):
        valid = ("https://example.invalid", "HTTPS://example.invalid:8443/فرم%20ثبت?نام=علی",
                 "https://[::1]:65535/فرم")
        with patch("socket.getaddrinfo", side_effect=AssertionError("no network lookup")):
            for model in (bt.InlineButton, bt.KeyboardButton):
                for url in valid:
                    expected = {"text": "مینی‌اپ", "web_app": {"url": url}, "style": "success"}
                    self.assertEqual(model.web_app("مینی‌اپ", url, style="success").to_dict(), expected)
                    self.assertEqual(model("مینی‌اپ", web_app_url=url, style="success").to_dict(), expected)
        ordinary = "http://example.invalid/path"
        self.assertEqual(bt.InlineButton.link("پیوند", ordinary).to_dict(),
                         {"text": "پیوند", "url": ordinary})


class ReplyKeyboardTransportTests(unittest.IsolatedAsyncioTestCase):
    async def test_app_message_reply_sets_and_removes_conversation_keyboard(self):
        calls = []

        def handle(request: httpx.Request) -> httpx.Response:
            self.assertTrue(request.url.path.endswith("/sendMessage"))
            calls.append(json.loads(request.content))
            return httpx.Response(200, json={"ok": True, "result": {
                "message_id": 20, "chat": {"id": 42}, "text": "گزینه منو",
            }})

        async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as http:
            bot = bt.Bot("synthetic-token", http_client=http)
            app = bt.App(bot)

            @app.command("menu")
            async def menu(message: bt.Message):
                await message.reply("گزینه منو", reply_markup=bt.ReplyKeyboardMarkup().row("بستن"))

            @app.on_message(bt.filters.text("بستن"))
            async def close(message: bt.Message):
                await message.reply("بسته شد", reply_markup=bt.ReplyKeyboardRemove())

            for update_id, text in enumerate(("/menu", "بستن"), start=1):
                await app.dispatch({"update_id": update_id, "message": {
                    "message_id": 7 + update_id, "chat": {"id": 42}, "text": text,
                }})

        self.assertEqual(calls, [
            {"chat_id": 42, "text": "گزینه منو", "reply_to_message_id": 8, "reply_markup": {"keyboard": [["بستن"]]}},
            {"chat_id": 42, "text": "بسته شد", "reply_to_message_id": 9, "reply_markup": {"remove_keyboard": True}},
        ])

    async def test_multipart_media_encodes_reply_markup_as_one_json_part(self):
        captured: list[dict[str, bytes]] = []

        async def handle(request: httpx.Request) -> httpx.Response:
            self.assertTrue(request.url.path.endswith("/sendDocument"))
            raw = b"Content-Type: " + request.headers["content-type"].encode() + b"\r\n\r\n" + await request.aread()
            body = BytesParser(policy=policy.default).parsebytes(raw)
            captured.append({
                part.get_param("name", header="content-disposition"): part.get_payload(decode=True)
                for part in body.iter_parts()
            })
            return httpx.Response(200, json={"ok": True, "result": {"message_id": 20, "chat": {"id": 42}}})

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "helper.txt"
            path.write_bytes(b"guide")
            async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as http:
                bot = bt.Bot("synthetic-token", http_client=http)
                await bot.send_document(42, path, reply_markup=bt.ReplyKeyboardMarkup().row("راهنما"))

        self.assertEqual(len(captured), 1)
        self.assertEqual(captured[0]["document"], b"guide")
        self.assertEqual(json.loads(captured[0]["reply_markup"]), {"keyboard": [["راهنما"]]})

    async def test_legacy_inline_raw_and_inline_edit_removal_unchanged(self):
        calls = []

        def handle(request: httpx.Request) -> httpx.Response:
            method = request.url.path.rsplit("/", 1)[-1]
            calls.append((method, json.loads(request.content)["reply_markup"]))
            result = {"message_id": 7, "chat": {"id": 42}} if method == "sendMessage" else True
            return httpx.Response(200, json={"ok": True, "result": result})

        inline = bt.InlineKeyboard().row(bt.InlineButton.callback("تأیید", "confirm"))
        raw = {"keyboard": [["دکمه خام"]]}
        async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as http:
            bot = bt.Bot("synthetic-token", http_client=http)
            await bot.send_message(42, "اینلاین", reply_markup=inline)
            await bot.send_message(42, "خام", reply_markup=raw)
            message = bt.Message.from_dict(bot, {"message_id": 7, "chat": {"id": 42}})
            await message.edit_text("ویرایش", reply_markup=inline)
            await message.edit_reply_markup(None)
        self.assertEqual(calls, [
            ("sendMessage", inline.to_dict()),
            ("sendMessage", raw),
            ("editMessageText", inline.to_dict()),
            ("editMessageReplyMarkup", {"inline_keyboard": []}),
        ])
        self.assertEqual(raw, {"keyboard": [["دکمه خام"]]})

    async def test_inline_callback_bytes_preserve_wire_value_and_raw_escape_hatch(self):
        calls = []

        def handle(request: httpx.Request) -> httpx.Response:
            calls.append(json.loads(request.content)["reply_markup"])
            return httpx.Response(200, json={"ok": True, "result": {"message_id": 7, "chat": {"id": 42}}})

        invalid_data = "ش" * 33
        async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as http:
            bot = bt.Bot("synthetic-token", http_client=http)
            with self.assertRaisesRegex(ValueError, "UTF-8 bytes"):
                await bot.send_text(42, "آزمون", reply_markup=bt.InlineKeyboard().row(
                    bt.InlineButton.callback("راهنما", invalid_data),
                ))
            self.assertEqual(calls, [])
            data = "🦊" * 16
            inline = bt.InlineKeyboard().row(bt.InlineButton.callback("راهنما", data))
            await bot.send_text(42, "آزمون", reply_markup=inline)
            raw = {"inline_keyboard": [[{"text": "خام", "callback_data": invalid_data}]]}
            await bot.send_text(42, "آزمون خام", reply_markup=raw)
        self.assertEqual(calls, [
            {"inline_keyboard": [[{"text": "راهنما", "callback_data": data}]]},
            {"inline_keyboard": [[{"text": "خام", "callback_data": invalid_data}]]},
        ])

    async def test_inline_copy_text_preserves_valid_and_raw_payloads_only(self):
        calls = []

        def handle(request: httpx.Request) -> httpx.Response:
            calls.append(json.loads(request.content)["reply_markup"])
            return httpx.Response(200, json={"ok": True, "result": {"message_id": 7, "chat": {"id": 42}}})

        async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as http:
            bot = bt.Bot("synthetic-token", http_client=http)
            bad_value = ["نمونه"]
            with self.assertRaisesRegex(TypeError, "must be a string"):
                await bot.send_text(42, "آزمون", reply_markup=bt.InlineKeyboard().row(
                    bt.InlineButton.copy_text("کپی", bad_value),
                ))
            self.assertEqual(calls, [])
            value = "🦊" * 256
            inline = bt.InlineKeyboard().row(bt.InlineButton.copy_text("کپی", value))
            await bot.send_text(42, "آزمون", reply_markup=inline)
            raw = {"inline_keyboard": [[{"text": "خام", "copy_text": {"text": bad_value}}]]}
            await bot.send_text(42, "آزمون خام", reply_markup=raw)
        self.assertEqual(calls, [
            {"inline_keyboard": [[{"text": "کپی", "copy_text": {"text": value}}]]},
            {"inline_keyboard": [[{"text": "خام", "copy_text": {"text": bad_value}}]]},
        ])

    async def test_raw_mini_app_markup_bypasses_typed_url_validation(self):
        raw_url = "https://example.invalid:bad/demonstration only"
        raw = {"inline_keyboard": [[{"text": "خام", "web_app": {"url": raw_url}}]]}
        calls = []

        def handle(request: httpx.Request) -> httpx.Response:
            calls.append(json.loads(request.content)["reply_markup"])
            return httpx.Response(200, json={"ok": True, "result": {"message_id": 7, "chat": {"id": 42}}})

        async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as http:
            bot = bt.Bot("synthetic-token", http_client=http)
            await bot.send_message(42, "خام", reply_markup=raw)
        self.assertEqual(calls, [raw])

    async def test_new_keyboard_types_are_rejected_on_inline_only_edit_apis(self):
        def handle(request: httpx.Request) -> httpx.Response:
            self.fail(f"Unexpected network method: {request.method}")

        async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as http:
            bot = bt.Bot("synthetic-token", http_client=http)
            message = bt.Message.from_dict(bot, {"message_id": 7, "chat": {"id": 42}})
            with self.assertRaisesRegex(ValueError, "new message"):
                await message.edit_text("متن", reply_markup=bt.ReplyKeyboardMarkup().row("بستن"))
            with self.assertRaisesRegex(ValueError, "new message"):
                await message.edit_caption("عنوان", reply_markup=bt.ReplyKeyboardRemove())
            with self.assertRaisesRegex(ValueError, "new message"):
                await bot.call("editMessageReplyMarkup", reply_markup=bt.ReplyKeyboardRemove())
