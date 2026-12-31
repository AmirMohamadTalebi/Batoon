"""Executable, networkless bilingual preference guide on both native providers."""
import asyncio
from pathlib import Path
import re
import tempfile
import unittest

from guide_fixture import read_guide
from test_offline_network import block_external_network


class LanguageSettingsDocsTests(unittest.TestCase):
    def test_exact_guide_reply_and_callback_flow_after_recreate_and_lost_receipt(self):
        guide = Path(__file__).resolve().parents[1] / "docs" / "examples" / "language-settings.md"
        source, = re.findall(r"^```python\n(.*?)^```$", read_guide(guide), re.M | re.S)
        scope = {"__name__": "language_settings_guide"}
        with block_external_network():
            exec(compile(source, str(guide), "exec"), scope)
            for lost in (False, True):
                # Use the same physical SQLite file for both provider namespaces.
                with tempfile.TemporaryDirectory() as directory:
                    path = Path(directory) / "settings.sqlite3"
                    for platform in ("bale", "telegram"):
                        with self.subTest(platform=platform, lost_receipt=lost):
                            requests, menus = asyncio.run(
                                scope["run_demo"](platform, path, lose_menu_response=lost)
                            )
                            host = "tapi.bale.ai" if platform == "bale" else "api.telegram.org"
                            expected = []

                            def reply(index, text, *, user=42, markup=None):
                                payload = {"chat_id": user, "text": text}
                                if markup is not None:
                                    payload["reply_markup"] = markup
                                if platform == "bale":
                                    payload["reply_to_message_id"] = index
                                else:
                                    payload["reply_parameters"] = {"message_id": index}
                                expected.append((host, "sendMessage", payload))

                            def click(index, text):
                                expected.append((host, "answerCallbackQuery", {
                                    "callback_query_id": f"click-{index}", "text": text,
                                }))

                            reply(1, "Hello امیر!")
                            reply(2, "Choose a language.", markup=menus[0]["reply_markup"])
                            click(3, "Open /language again.")  # ID 8 not in allowed choices
                            click(4, "Not available.")  # wrong actor in this private chat
                            click(5, "زبان ذخیره شد.")
                            click(6, "Open /language again.")  # same menu replay
                            reply(7, "سلام امیر!")
                            reply(8, "Hello Other!", user=99)
                            reply(9, "زبان را انتخاب کنید.", markup=menus[1]["reply_markup"])
                            if lost:
                                click(10, "Open /language again.")  # no confirmed menu receipt
                                reply(11, "زبان را انتخاب کنید.", markup=menus[2]["reply_markup"])
                            at = 12 if lost else 10
                            click(at, "Open /language again.")  # old menu
                            click(at + 1, "Language saved.")
                            reply(at + 2, "Hello امیر!")
                            self.assertEqual(requests, expected)
                            self.assertEqual(len(menus), 3 if lost else 2)
                            seen_ids = set()
                            for menu in menus:
                                self.assertNotIn(menu["message_id"], seen_ids)
                                seen_ids.add(menu["message_id"])
                                row, = menu["reply_markup"]["inline_keyboard"]
                                left, right = row
                                self.assertEqual((left["text"], right["text"]), ("فارسی", "English"))
                                self.assertRegex(left["callback_data"], r"^lang:[0-9]+:5$")
                                self.assertEqual(right["callback_data"], left["callback_data"].removesuffix(":5") + ":91")
