"""Deferred offline regression for the opt-in contact/location tutorial."""
from guide_fixture import read_guide

import asyncio
import json
from pathlib import Path
import re
import unittest

from test_offline_network import block_external_network


class ContactLocationDocsTest(unittest.TestCase):
    def test_only_opted_in_private_messages_get_neutral_and_nonquoting_acknowledgement(self):
        path = Path(__file__).resolve().parents[1] / "docs" / "examples" / "contact-location.md"
        source, = re.findall(
            r"^```python\n(.*?)^```$", read_guide(path), re.M | re.S,
        )
        scope = {"__name__": "contact_location_docs"}
        with block_external_network():
            exec(compile(source, str(path), "exec"), scope)
            calls = asyncio.run(scope["run_demo"]())

        self.assertEqual(len(calls), 10)
        self.assertEqual([body["text"] for _, body in calls], [
            scope["PROMPT"], scope["CONTACT_UNKNOWN"],
            scope["PROMPT"], scope["CONTACT_UNKNOWN"],
            scope["PROMPT"], scope["CONTACT_OK"],
            scope["PROMPT"], scope["LOCATION_OK"],
            scope["PROMPT"], scope["CANCELLED"],
        ])
        for index, (method, body) in enumerate(calls):
            self.assertEqual(method, "sendMessage")
            self.assertEqual(set(body), {"chat_id", "text", "reply_markup"})
            self.assertEqual(body["chat_id"], 42)
            if index % 2:
                self.assertEqual(body["reply_markup"], {"remove_keyboard": True})
            else:
                self.assertEqual(body["reply_markup"], {"keyboard": [
                    [
                        {"text": "ارسال مخاطب", "request_contact": True},
                        {"text": "ارسال مکان", "request_location": True},
                    ],
                    ["انصراف"],
                ]})
        serialized = json.dumps(calls, ensure_ascii=False)
        for private_fragment in ("000-DEMO-314159", "مخاطب غیرواقعی", "0.125", "1.25"):
            self.assertNotIn(private_fragment, serialized)
