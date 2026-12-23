"""Run the documented support-ticket entry point with synthetic local inputs."""

from guide_fixture import read_guide

import asyncio
from contextlib import chdir
import json
from pathlib import Path
import re
import tempfile
import unittest
from unittest.mock import patch

import httpx

import batoon as bt
import batoon.client as batoon_client
from test_offline_network import block_external_network


DOC = Path(__file__).resolve().parents[1] / "docs" / "examples" / "support-ticket.md"
TOKEN = "SYNTHETIC_TICKET_TEST_ONLY"
BODY = "متن ساختگی برای پیگیری"
DB_NAME = "support-tickets.sqlite3"
PROJECT = "local-support"


class FinishedUpdates(Exception):
    """Exit fixture polling after the first handled update batch."""


def event(update_id, text, *, chat_id=42, user_id=7, chat_type="private"):
    message = {"message_id": update_id, "text": text, "chat": {"id": chat_id, "type": chat_type}}
    if user_id is not None:
        message["from"] = {"id": user_id}
    return {"update_id": update_id, "message": message}


class SupportTicketDocTests(unittest.TestCase):
    def run_bot(self, updates, *, start_offset):
        blocks = re.findall(r"^```python[ \t]*\n(.*?)^```[ \t]*$", read_guide(DOC), re.M | re.S)
        self.assertEqual(len(blocks), 1)
        script = compile(blocks[0], str(DOC), "exec")
        sent, clients = [], []
        first_poll = True

        def fake_bale(request):
            nonlocal first_poll
            self.assertEqual(request.method, "POST")
            prefix, method = request.url.path.rsplit("/", 1)
            self.assertEqual(prefix, f"/bot{TOKEN}")
            request_data = json.loads(request.content)
            if method == "getWebhookInfo":
                result = {"url": ""}
            elif method == "getMe":
                result = {"id": 123, "username": "sample_support"}
            elif method == "getUpdates":
                if not first_poll:
                    self.assertEqual(request_data["offset"], max(u["update_id"] for u in updates) + 1)
                    raise FinishedUpdates
                self.assertEqual(request_data.get("offset"), start_offset)
                first_poll = False
                result = updates
            elif method == "sendMessage":
                self.assertEqual(set(request_data), {"chat_id", "text"})
                self.assertNotIn(BODY, request_data["text"])
                sent.append((request_data["chat_id"], request_data["text"]))
                result = {"message_id": 100 + len(sent), "chat": {"id": request_data["chat_id"]}}
            else:
                self.fail(f"Unexpected API method: {method}")
            return httpx.Response(200, json={"ok": True, "result": result})

        original_client = httpx.AsyncClient

        def client(**kwargs):
            http = original_client(transport=httpx.MockTransport(fake_bale), trust_env=False, **kwargs)
            clients.append(http)
            return http

        with (
            patch.dict("os.environ", {"BALE_BOT_TOKEN": TOKEN}),
            patch.object(batoon_client.httpx, "AsyncClient", side_effect=client),
            block_external_network(),
            self.assertRaises(FinishedUpdates),
        ):
            exec(script, {"__name__": "__main__"})
        self.assertEqual(len(clients), 1)
        self.assertTrue(clients[0].is_closed)
        return sent

    def test_exact_example_preserves_request_and_offset_on_restart_then_deletes(self):
        with tempfile.TemporaryDirectory() as root, chdir(root):
            sent = self.run_bot([
                event(1, "/ticket", chat_id=-5, chat_type="group"),
                event(2, "/ticket", user_id=None),
                event(3, "ignored before ticket"),
                event(4, "/ticket"),
                event(5, "/unknown"),
                event(6, "x" * 1001),
                event(7, BODY),
                event(8, "must not overwrite"),
                event(9, "/ticket"),
                event(10, "/status", chat_id=43, user_id=7),
                event(11, "/status", chat_id=42, user_id=8),
            ], start_offset=None)
            self.assertEqual(sent, [
                (42, "متن کوتاه درخواست را بفرست. رمز، توکن یا اطلاعات حساس نفرست. برای حذف: /delete_ticket"),
                (42, "درخواست باید ۱ تا ۱۰۰۰ نویسه باشد."),
                (42, "درخواست محلی ذخیره شد؛ برای کسی ارسال نشده است."),
                (42, "یک درخواست یا پیش‌نویس داری. برای بررسی: /status و برای حذف: /delete_ticket"),
                (43, "درخواست محلی نداری. برای شروع: /ticket"),
                (42, "درخواست محلی نداری. برای شروع: /ticket"),
            ])
            stored = bt.SQLiteStateStore(DB_NAME, project_key=PROJECT)
            self.assertEqual(asyncio.run(stored.get(42, 7)), bt.ConversationState("recorded", {"request": BODY}))
            self.assertIsNone(asyncio.run(stored.get(-5, 7)))
            self.assertIsNone(asyncio.run(stored.get(43, 7)))
            self.assertIsNone(asyncio.run(stored.get(42, 8)))
            returned = self.run_bot([
                event(11, "/delete_ticket"),  # Old update skipped by the persisted polling offset.
                event(12, "/status"),
                event(13, "/delete_ticket"),
                event(14, "/status"),
            ], start_offset=12)
            self.assertEqual(returned, [
                (42, "درخواست در این برنامه ذخیره شده و برای کسی ارسال نشده است. برای حذف: /delete_ticket"),
                (42, "درخواست محلی پاک شد."),
                (42, "درخواست محلی نداری. برای شروع: /ticket"),
            ])
            self.assertIsNone(asyncio.run(stored.get(42, 7)))
