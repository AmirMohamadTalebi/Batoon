"""Run the published helpdesk tutorial unchanged without network access."""

from guide_fixture import read_guide

import asyncio
from contextlib import ExitStack, redirect_stdout
import io
import os
from pathlib import Path
import re
import unittest
from unittest.mock import patch

from test_offline_network import block_external_network


class HelpdeskTutorialTest(unittest.TestCase):
    def execute_example(self, name):
        path = Path(__file__).resolve().parents[1] / "docs" / "first-project.md"
        source, = re.findall(
            r"^```python\n(.*?)^```$", read_guide(path), re.M | re.S,
        )
        namespace = {"__name__": name}
        output = io.StringIO()
        with ExitStack() as stack:
            stack.enter_context(redirect_stdout(output))
            stack.enter_context(patch.dict(os.environ, {
                "BATOON_DEMO_TOKEN": "previous-demo-value",
                "BALE_BOT_TOKEN": "unused-value",
            }))
            stack.enter_context(block_external_network())
            exec(compile(source, str(path), "exec"), namespace)
            requests = None if name == "__main__" else asyncio.run(namespace["run_demo"]())
            self.assertEqual(os.environ["BATOON_DEMO_TOKEN"], "previous-demo-value")
            self.assertEqual(os.environ["BALE_BOT_TOKEN"], "unused-value")
        return output.getvalue(), requests

    def test_script_output_hides_tokens_and_runs_all_steps(self):
        output, _ = self.execute_example("__main__")
        self.assertEqual(output.splitlines(), [
            "پاسخ آزمایشی: به پشتیبانی خوش آمدید.",
            "پاسخ آزمایشی: برای پیگیری دکمه را بزنید.",
            "پاسخ آزمایشی: این درخواست آزمایشی در صف است.",
            "ویرایش آزمایشی: رویداد 104، پیام 3",
            "خطای آزمایشی رویداد 105: 429؛ زمان انتظار: 2 ثانیه. ارسال تکرار نشد.",
        ])

    def test_routes_and_keyboards_match_the_wire_contract(self):
        _, requests = self.execute_example("helpdesk_tutorial_example")
        self.assertEqual([method for method, _ in requests], [
            "sendMessage", "answerCallbackQuery", "sendMessage", "sendMessage", "sendMessage",
        ])
        _, start = requests[0]
        _, callback = requests[1]
        _, reply_menu = requests[2]
        self.assertEqual(start["reply_to_message_id"], 1)
        self.assertEqual(start["reply_markup"], {
            "inline_keyboard": [[{"text": "وضعیت", "callback_data": "status"}]],
        })
        self.assertEqual(callback, {"callback_query_id": "demo-click", "text": "دکمه دریافت شد."})
        self.assertEqual(reply_menu["reply_to_message_id"], 50)
        self.assertEqual(reply_menu["reply_markup"], {"keyboard": [["پیگیری"]]})
        # Edited and unmatched input made no requests; rejected send was not retried.
        self.assertEqual([item["reply_to_message_id"] for _, item in requests[3:]], [3, 4])
