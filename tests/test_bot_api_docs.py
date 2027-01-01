"""Keep the Persian Bot API table synchronized with the Python source."""

from guide_fixture import read_guide

import ast
import asyncio
from copy import copy
from html import unescape
from pathlib import Path
import re
import unittest
from unittest.mock import AsyncMock

import batoon as bt


ROOT = Path(__file__).resolve().parents[1]
ROW = re.compile(
    r"^\| (?:`([A-Za-z][A-Za-z0-9]*)`|—) \| <code>([^<]+)</code> \| <code>([^<]+)</code> \|$"
)
MODEL_WRAPPERS = {
    "editMessageText": ("Message", "edit_text", "message.edit_text"),
    "editMessageCaption": ("Message", "edit_caption", "message.edit_caption"),
    "editMessageReplyMarkup": ("Message", "edit_reply_markup", "message.edit_reply_markup"),
    "answerCallbackQuery": ("CallbackQuery", "answer", "callback.answer"),
}
HELPERS = {
    "__init__": "bt.Bot",
    "from_env": "bt.Bot.from_env",
    "aclose": "bot.aclose",
    "call": "bot.call",
    "get_me_user": "bot.get_me_user",
    "get_my_profile_snapshot": "bot.get_my_profile_snapshot",  # Three ordered reads.
    "upload_sticker_file_info": "bot.upload_sticker_file_info",
    "get_sticker_set": "bot.get_sticker_set",  # Telegram-only.
    "send_text": "bot.send_text",
    "send_message_draft": "bot.send_message_draft",  # Telegram-only; not a Bale API name.
    "forward_messages": "bot.forward_messages",  # Telegram-only.
    "copy_messages": "bot.copy_messages",  # Telegram-only.
    "delete_messages": "bot.delete_messages",  # Telegram-only.
    "send_dice": "bot.send_dice",
    "send_poll": "bot.send_poll",
    "stop_poll": "bot.stop_poll",
    "answer_inline_query": "bot.answer_inline_query",
    "set_message_reaction": "bot.set_message_reaction",
    "approve_chat_join_request": "bot.approve_chat_join_request",
    "decline_chat_join_request": "bot.decline_chat_join_request",
    "restrict_chat_member": "bot.restrict_chat_member",
    "edit_chat_invite_link": "bot.edit_chat_invite_link",
    "get_user_profile_photos": "bot.get_user_profile_photos",  # Telegram-only.
    "get_chat_menu_button": "bot.get_chat_menu_button",  # Telegram-only.
    "get_chat_default_permissions": "bot.get_chat_default_permissions",  # Telegram-only, one getChat.
    "set_chat_menu_button": "bot.set_chat_menu_button",  # Telegram-only.
    "download_file": "bot.download_file",
    "download_chat_photo": "bot.download_chat_photo",
    "unpin_latest_chat_message": "bot.unpin_latest_chat_message",
}


def methods(file, class_name):
    tree = ast.parse((ROOT / "batoon" / file).read_text(encoding="utf-8"))
    cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == class_name)
    return {
        n.name: n for n in cls.body
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
        # Read-only local properties are metadata, not operations or callable helpers.
        and not any(isinstance(decorator, ast.Name) and decorator.id == "property"
                    for decorator in n.decorator_list)
    }


def api_name(python_name):
    head, *tail = python_name.split("_")
    return head + "".join(word.capitalize() for word in tail)


class BotApiReferenceTest(unittest.TestCase):
    def assert_signature(self, row, target):
        syntax, result = map(unescape, row)
        params = syntax.partition("(")[2].removesuffix(")")
        declared = ast.parse(f"def example({params}): pass").body[0].args
        expected = copy(target.args)
        expected.args = expected.args[1:]  # Remove self/cls, not user parameters.
        self.assertEqual(ast.dump(declared), ast.dump(expected), syntax)
        expected_result = target.returns or ast.Name(id="Bot", ctx=ast.Load())
        self.assertEqual(ast.dump(ast.parse(result, mode="eval").body), ast.dump(expected_result), syntax)

    def test_bot_api_reference_covers_each_operation_and_exact_signature_once(self):
        table = read_guide(ROOT / "docs" / "bot-api.md")
        parsed = [m.groups() for line in table.splitlines() if (m := ROW.fullmatch(line))]
        official = {remote: (syntax, result) for remote, syntax, result in parsed if remote}
        helpers = {syntax.partition("(")[0]: (syntax, result) for remote, syntax, result in parsed if not remote}
        bot = methods("client.py", "Bot")
        direct = {
            api_name(name): (name, node) for name, node in bot.items()
            if not name.startswith("_") and name not in HELPERS
        }
        self.assertEqual(len(direct), 63)
        self.assertEqual(len(official), 67)
        self.assertEqual(len(parsed), 67 + len(HELPERS))  # Detect duplicate rows.
        self.assertEqual(set(official), set(direct) | set(MODEL_WRAPPERS))
        self.assertEqual(set(helpers), set(HELPERS.values()))

        for remote, (name, target) in direct.items():
            with self.subTest(method=remote):
                self.assertEqual(official[remote][0].partition("(")[0], f"bot.{name}")
                self.assertTrue(any(
                    isinstance(n, ast.Constant) and n.value == remote for n in ast.walk(target)
                ), f"{remote} is not called by its named wrapper")
                self.assert_signature(official[remote], target)
        for remote, (class_name, method_name, displayed) in MODEL_WRAPPERS.items():
            with self.subTest(method=remote):
                target = methods("models.py", class_name)[method_name]
                self.assertEqual(official[remote][0].partition("(")[0], displayed)
                if remote == "answerCallbackQuery":
                    # The ordinary and tracked acknowledgement share a wire helper.
                    # Observe the actual operation rather than its location in the AST.
                    bot_stub = AsyncMock(spec=bt.Bot)
                    bot_stub.call.return_value = True
                    query = bt.CallbackQuery.from_dict(bot_stub, {"id": "demo-callback"})
                    self.assertIs(asyncio.run(query.answer("OK", show_alert=True)), True)
                    bot_stub.call.assert_awaited_once_with(
                        remote, callback_query_id="demo-callback", text="OK", show_alert=True,
                    )
                else:
                    self.assertTrue(any(
                        isinstance(n, ast.Constant) and n.value == remote for n in ast.walk(target)
                    ))
                self.assert_signature(official[remote], target)
        for name, displayed in HELPERS.items():
            with self.subTest(helper=displayed):
                self.assert_signature(helpers[displayed], bot[name])
