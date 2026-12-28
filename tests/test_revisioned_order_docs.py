"""Runnable offline revisioned order guide on both providers and stores."""
from guide_fixture import read_guide

import asyncio
from pathlib import Path
import re
import tempfile
import unittest
from unittest.mock import patch

import batoon as bt
from test_offline_network import block_external_network


class RevisionedOrderDocsTests(unittest.TestCase):
    def run_guide(self, platform, store, lost):
        path = Path(__file__).resolve().parents[1] / "docs" / "examples" / "revisioned-order.md"
        source, = re.findall(r"^\x60\x60\x60python\n(.*?)^\x60\x60\x60$", read_guide(path), re.M | re.S)
        scope = {"__name__": "revisioned_order_docs"}
        with block_external_network(), patch("batoon.state.secrets.randbits", side_effect=[100, 200]), \
                patch("batoon.state.secrets.randbelow", return_value=100):
            exec(compile(source, str(path), "exec"), scope)
            return asyncio.run(scope["run_demo"](platform, store, lose_menu_response=lost))

    def test_revisioned_workflow_all_providers_and_backends_and_lost_response(self):
        for platform in ("bale", "telegram"):
            for persistent in (False, True):
                for lost in (False, True):
                    with self.subTest(platform=platform, sqlite=persistent, lost=lost), tempfile.TemporaryDirectory() as root:
                        store = (bt.SQLiteStateStore(Path(root) / "state.sqlite3", project_key="order")
                                 if persistent else bt.MemoryStateStore())
                        outcomes, requests, menus, edited, final = self.run_guide(platform, store, lost)
                        expected = ["created", "menu_sent", "edited", "menu_unknown" if lost else "menu_sent",
                                    "stale_revision", "stale_revision", "denied_actor", "resumed", "menu_sent",
                                    "cancelled", "created", "menu_sent", "confirmed"]
                        self.assertEqual(outcomes, expected)
                        self.assertEqual(edited, bt.ConversationState("draft", {"revision": 101, "quantity": 2}))
                        self.assertEqual(final, bt.ConversationState("confirmed", {"revision": 200, "quantity": 1}))
                        # One attempted send per presentation even on lost response; no fallback retry.
                        self.assertEqual([method for method, _ in requests].count("sendMessage"), 4)
                        self.assertEqual([method for method, _ in requests].count("answerCallbackQuery"), 6)
                        self.assertEqual(len(menus), 3 if lost else 4)
                        revision_sequences = [
                            {int(button["callback_data"].split(":")[1])
                             for row in markup["inline_keyboard"] for button in row}
                            for _, markup in menus
                        ]
                        self.assertEqual(revision_sequences,
                                         [{100}, {101}, {200}] if lost else [{100}, {101}, {101}, {200}])
