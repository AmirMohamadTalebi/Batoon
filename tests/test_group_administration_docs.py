"""Deferred offline regression for the group administration read-only example."""
from guide_fixture import read_guide

import asyncio
from pathlib import Path
import re
import unittest

from test_offline_network import block_external_network


class GroupAdministrationDocsTest(unittest.TestCase):
    def test_only_documented_reads_target_current_sender(self):
        path = Path(__file__).resolve().parents[1] / "docs" / "group-administration.md"
        source, = re.findall(
            r"^```python\n(.*?)^```$", read_guide(path), re.M | re.S,
        )
        scope = {"__name__": "group_administration_docs"}
        with block_external_network():
            exec(compile(source, str(path), "exec"), scope)
            report, calls = asyncio.run(scope["run_demo"]())
        self.assertEqual(report, "گروه نمایشی: 5 عضو، 1 مدیر؛ نقش فرستنده: member")
        group, sender = scope["GROUP_ID"], scope["SENDER_ID"]
        self.assertEqual(calls, [
            ("getChat", {"chat_id": group}),
            ("getChatMembersCount", {"chat_id": group}),
            ("getChatAdministrators", {"chat_id": group}),
            ("getChatMember", {"chat_id": group, "user_id": sender}),
        ])
        self.assertNotEqual(sender, scope["ORIGINAL_AUTHOR_ID"])
