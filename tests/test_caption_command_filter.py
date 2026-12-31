"""Deferred offline regressions for opt-in caption command routing."""
import unittest
from unittest.mock import AsyncMock

import batoon as bt


IDS = {"file_id": "SYNTHETIC_MEDIA", "file_unique_id": "SYNTHETIC_UNIQUE"}


def event(caption=None, *, text=None, edited=False, **fields):
    body = {"message_id": 41, "chat": {"id": 82}, "text": text, "caption": caption, **fields}
    return {"update_id": 17, "edited_message" if edited else "message": body}


class CaptionCommandFilterTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.bot = AsyncMock(spec=bt.Bot)
        self.app = bt.App(self.bot)

    def message(self, caption=None, **fields):
        return bt.Message.from_dict(self.bot, event(caption, **fields)["message"])

    def test_exact_token_case_and_addressed_target(self):
        f = bt.filters
        for caption, username, expected in (
            ("/upload", None, True),
            ("/UPLOAD آموزش", "MyBot", True),
            ("/upload@MYBOT", "mybot", True),
            ("/upload@MyBot", None, False),
            ("/upload@OtherBot", "MyBot", False),
            ("/uploading", None, False),
            ("/upload-extra", None, False),
            ("/upload@MyBot@Other", "MyBot", False),
            ("/upload@", "MyBot", False),
            ("/upload@bad:name", "MyBot", False),
            (" /upload", None, False),
            ("/", None, False),
            ("/upload\ud800", None, False),
            (None, None, False), (7, None, False),
        ):
            self.assertEqual(f.caption_command("UPLOAD", username=username).matches(self.message(caption)), expected)
        self.assertTrue(f.caption_command("Straße").matches(self.message("/STRASSE")))
        self.assertTrue(f.caption_command("legacy/path").matches(self.message("/legacy/path")))
        self.assertFalse(f.caption_command("upload").matches(self.message(None, text="/upload")))
        self.assertEqual(self.bot.mock_calls, [])

    def test_local_token_and_bare_username_unicode_distinctions(self):
        for name, username in (("legacy:path", "Tehran_Bot"), ("upload\x00", "ربات_من"),
                               ("بررسی", "BOT✅"), ("👋", "BOT")):
            self.assertTrue(bt.filters.caption_command(name, username=username)
                            .matches(self.message(f"/{name}@{username}")))
        for invalid_name in ("", "x@y", "x\ud800", "x\x1c", "x\u0085", "x\u202f"):
            with self.subTest(name=invalid_name), self.assertRaises(ValueError):
                bt.filters.caption_command(invalid_name)
        for invalid_username in ("", "x@y", "x/y", "x:y", "x\\y", "x\x00", "x\u200c",
                                 "x\u2003", "x y", "x\udfff"):
            with self.subTest(username=invalid_username), self.assertRaises(ValueError):
                bt.filters.caption_command("upload", username=invalid_username)

    def test_local_token_preserves_custom_str_iteration(self):
        from batoon.filters import _is_bare_username, _is_local_command_token

        class CommandName(str):
            def __iter__(self):
                return iter("valid")

        self.assertTrue(_is_local_command_token(CommandName("@")))
        self.assertFalse(_is_bare_username(CommandName("valid")))

    def test_caption_args_valid_syntax_only_independent_from_text(self):
        caption = "/UpLoAd@OtherBot\u2003  آموزش پایتون \t"
        message = self.message(caption, text="/help text-only")
        self.assertEqual(message.caption_command_args, "آموزش پایتون")
        self.assertEqual(message.command_args, "text-only")
        self.assertTrue(bt.filters.is_command.matches(message))
        self.assertFalse(bt.filters.caption_command("upload", username="MyBot").matches(message))
        # Arguments are returned as untrusted text, not parsed or normalized.
        self.assertEqual(self.message('/upload "two words" \\x').caption_command_args, '"two words" \\x')
        self.assertEqual(self.message("/upload x\ud800").caption_command_args, "x\ud800")
        for invalid in (None, "", 3, "plain", " /upload args", "/ args", "/upload@ args",
                        "/upload@bad:name arg", "/upload\ud800 args"):
            self.assertEqual(self.message(invalid).caption_command_args, "")
        caption_only = self.message("/upload caption-only")
        self.assertEqual(caption_only.command_args, "")
        self.assertFalse(bt.filters.is_command.matches(caption_only))
        self.assertEqual(caption_only.caption_command_args, "caption-only")

    async def test_real_document_caption_route_literal_target_and_fallback(self):
        f = bt.filters
        upload, fallback = AsyncMock(), AsyncMock()
        self.app.on_message(f.caption_command("upload", username="MyBot") & f.document(require_typed=True))(upload)
        self.app.on_message(fallback)
        for payload in (
            event("/uploading", document=IDS),
            event("/upload@AnotherBot", document=IDS),
            event("/upload", document={"file_id": "incomplete"}),
            event("/upload"),
        ):
            await self.app.dispatch(payload)
        upload.assert_not_called()
        self.assertEqual(fallback.await_count, 4)
        await self.app.dispatch(event("/upload@MYBOT گزارش", document=IDS))
        upload.assert_awaited_once()
        message = upload.await_args.args[0]
        self.assertEqual(message.caption_command_args, "گزارش")
        self.assertEqual(message.document.file_id, IDS["file_id"])
        self.assertEqual(fallback.await_count, 4)
        self.assertEqual(self.bot.mock_calls, [])

    async def test_text_command_priority_and_edited_routes_remain_explicit(self):
        f = bt.filters
        command, caption, edited, fallback = AsyncMock(), AsyncMock(), AsyncMock(), AsyncMock()
        self.app.command("help")(command)
        self.app.command("upload")(command)
        self.app.on_message(f.caption_command("upload"))(caption)
        self.app.on_message(fallback)
        self.app.on_edited_message(f.caption_command("upload"))(edited)
        await self.app.dispatch(event("/upload", text="/help"))
        command.assert_awaited_once()
        caption.assert_not_called()
        await self.app.dispatch(event("/upload"))  # no implicit Router.command route
        caption.assert_awaited_once()
        await self.app.dispatch(event("/upload", text="/unregistered"))
        self.assertEqual(caption.await_count, 2)
        await self.app.dispatch(event("/upload", text="/help", edited=True))
        edited.assert_awaited_once()
        self.assertEqual(command.await_count, 1)
        self.assertEqual(caption.await_count, 2)
        fallback.assert_not_called()
        self.assertEqual(self.bot.mock_calls, [])

    async def test_legacy_custom_text_command_parser_override_preserved(self):
        class CustomMessage(bt.Message):
            def _command_parts(self):
                return ("help", "custom arguments")

        command = AsyncMock()
        self.app.command("help")(command)
        msg = CustomMessage(41, bt.Chat(82), "not a command", {"caption": "/upload cap"}, self.bot)
        self.assertEqual(msg.command_args, "custom arguments")
        self.assertTrue(bt.filters.is_command.matches(msg))
        self.assertTrue(bt.filters.caption_command("upload").matches(msg))
        self.assertFalse(bt.filters.caption_command("help").matches(msg))
        self.assertEqual(msg.caption_command_args, "cap")
        await self.app.dispatch(bt.Update(17, msg, {}))
        command.assert_awaited_once_with(msg)
        self.assertEqual(self.bot.mock_calls, [])

    def test_neutral_config_validation_and_factory_guard(self):
        f = bt.filters
        class StrSubclass(str):
            pass
        for bad in (None, True, 1, StrSubclass("upload")):
            with self.assertRaises(TypeError):
                f.caption_command(bad)
        for bad in ("", " ", "bad name", "bad@name", "PRIVATE-MARKER\ud800"):
            with self.assertRaises(ValueError) as caught:
                f.caption_command(bad)
            self.assertNotIn("PRIVATE-MARKER", str(caught.exception))
        for bad in (True, 1, StrSubclass("MyBot")):
            with self.assertRaises(TypeError):
                f.caption_command("upload", username=bad)
        for bad in ("", "@MyBot", "bad username", "bad:name", "bad/path", "bad\\name"):
            with self.assertRaises(ValueError):
                f.caption_command("upload", username=bad)
        with self.assertRaisesRegex(TypeError, "uncalled filter factory"):
            self.app.on_message(f.caption_command)
        with self.assertRaisesRegex(TypeError, "does not accept message filters"):
            self.app.on_callback(f.caption_command)


if __name__ == "__main__":
    unittest.main()
