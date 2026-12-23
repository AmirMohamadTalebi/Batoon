"""Deferred offline regression for the published paginated catalog example."""
from guide_fixture import read_guide

import asyncio
from collections import Counter
from pathlib import Path
import re
import unittest

from test_offline_network import block_external_network


class PaginatedCatalogDocsTest(unittest.TestCase):
    def test_preview_page_transitions_and_denied_clicks(self):
        path = Path(__file__).resolve().parents[1] / "docs" / "examples" / "paginated-catalog.md"
        source, = re.findall(
            r"^```python\n(.*?)^```$", read_guide(path), re.M | re.S,
        )
        scope = {"__name__": "paginated_catalog_docs"}
        with block_external_network():
            exec(compile(source, str(path), "exec"), scope)
            menu, calls = asyncio.run(scope["run_demo"]())

        self.assertEqual([(entry.command, entry.description) for entry in menu], [
            ("catalog", "دیدن کاتالوگ آزمایشی"),
        ])
        self.assertEqual([method for method, _ in calls], [
            "sendMessage", "answerCallbackQuery", "editMessageText",
            "answerCallbackQuery", "editMessageText", "answerCallbackQuery",
            "answerCallbackQuery", "answerCallbackQuery", "answerCallbackQuery",
        ])
        self.assertEqual(Counter(body["callback_query_id"] for method, body in calls
                                 if method == "answerCallbackQuery"),
                         Counter({f"click-{uid}": 1 for uid in range(2, 8)}))
        pages = [body for method, body in calls if method in {"sendMessage", "editMessageText"}]
        for body, item_range, adjacent in zip(
            pages, (range(1, 9), range(9, 17), range(17, 19)), ((2,), (1, 3), (2,)),
        ):
            self.assertEqual(body["chat_id"], 42)
            keys = [button["callback_data"]
                    for row in body["reply_markup"]["inline_keyboard"] for button in row]
            self.assertEqual(keys, [*(f"catalog-item:{n}" for n in item_range),
                                    *(f"catalog-page:{n}" for n in adjacent)])
        self.assertEqual([message["message_id"] for message in pages[1:]], [100, 100])
        answers = {body["callback_query_id"]: body.get("text") for method, body in calls
                   if method == "answerCallbackQuery"}
        self.assertEqual(answers["click-4"], "کالای آزمایشی 17")
        self.assertEqual(answers["click-5"], "این کاتالوگ در دسترس نیست.")
        self.assertEqual(answers["click-6"], "شمارهٔ صفحه معتبر نیست.")
        self.assertEqual(answers["click-7"], "این کاتالوگ در دسترس نیست.")
