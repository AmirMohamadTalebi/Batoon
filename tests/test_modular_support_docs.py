"""Deferred offline regression for composing the two tutorial modules."""
from guide_fixture import read_guide

import asyncio
from pathlib import Path
import re
import sys
import types
import unittest
from unittest.mock import patch

from test_offline_network import block_external_network


class ModularSupportDocsTest(unittest.TestCase):
    def test_module_conflict_preview_current_sender_and_no_menu_publication(self):
        path = Path(__file__).resolve().parents[1] / "docs" / "examples" / "modular-support.md"
        help_source, support_source, main_source = re.findall(
            r"^```python\n(.*?)^```$", read_guide(path), re.M | re.S,
        )
        help_module = types.ModuleType("help_routes")
        support_module = types.ModuleType("support_routes")
        main = {"__name__": "modular_support_docs"}
        with block_external_network(), patch.dict(sys.modules, {
            "help_routes": help_module,
            "support_routes": support_module,
        }):
            exec(compile(help_source, str(path), "exec"), vars(help_module))
            exec(compile(support_source, str(path), "exec"), vars(support_module))
            exec(compile(main_source, str(path), "exec"), main)
            conflicts, summary, menu, calls = asyncio.run(main["run_demo"]())

        self.assertEqual([(item.kind, item.count, item.command_names) for item in conflicts], [
            ("command", 1, None),
        ])
        self.assertEqual((summary.included_routers, summary.command_keys, summary.command_aliases),
                         (2, 4, 2))
        self.assertTrue(summary.message_fallback)
        self.assertEqual([entry.command for entry in menu], ["help"])
        self.assertEqual(calls, [
            ("sendMessage", {"chat_id": 8, "text": "به راهنمای ربات خوش آمدید."}),
            ("sendMessage", {"chat_id": 8, "text": "به راهنمای ربات خوش آمدید."}),
            ("sendMessage", {"chat_id": 7, "text": "بخش آزمایشی پشتیبانی آماده است."}),
            ("sendMessage", {"chat_id": 7, "text": "بخش آزمایشی پشتیبانی آماده است."}),
            ("sendMessage", {"chat_id": 8, "text": "برای راهنما /help را بفرستید."}),
        ])
