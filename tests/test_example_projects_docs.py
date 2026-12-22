"""Run the complete example-project snippets using synthetic updates only."""

import asyncio
from contextlib import ExitStack, chdir, closing
import json
import os
from pathlib import Path
import re
import socket
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import AsyncMock, patch
from urllib.parse import parse_qs, urlsplit

import httpx

import batoon as bt
import batoon.client as batoon_client


DOCS = Path(__file__).resolve().parents[1] / "docs" / "examples"
TOKEN = "SYNTHETIC_DOC_PROJECTS_ONLY"
USERNAME = "fixture_file_bot"
PRIVATE = {"id": 42, "type": "private"}
GROUP = {"id": -101, "type": "group"}
PHOTO = {"file_id": "fixture_photo", "file_unique_id": "fixture_unique", "width": 8, "height": 8}


class EndOfFixture(Exception):
    """Stop real polling after the supplied batch is handled."""


def message(update_id, *, chat=PRIVATE, sender=7, **fields):
    return {"update_id": update_id, "message": {
        "message_id": update_id, "chat": chat, "from": {"id": sender}, **fields,
    }}


def callback(update_id, data, *, message_id=None, keyboard=None, sender=7, chat=PRIVATE):
    query = {"id": f"click-{update_id}", "data": data}
    if sender is not None:
        query["from"] = {"id": sender}
    if message_id is not None:
        query["message"] = {
            "message_id": message_id, "chat": chat,
            "from": {"id": 123, "is_bot": True}, "reply_markup": keyboard,
        }
    return {"update_id": update_id, "callback_query": query}


class ExampleProjectsDocsTest(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, {
            "BALE_BOT_TOKEN": TOKEN, "BALE_ADMIN_ID": "7", "BALE_BOT_USERNAME": USERNAME,
        }))
        work = self.enterContext(TemporaryDirectory(prefix="batoon-doc-projects-"))
        self.enterContext(chdir(work))
        guards = self.enterContext(ExitStack())
        for owner, method in (
            (socket, "getaddrinfo"), (socket, "gethostbyname"),
            (socket, "create_connection"), (socket.socket, "connect"),
            (socket.socket, "connect_ex"), (socket.socket, "sendto"),
        ):
            guards.enter_context(patch.object(
                owner, method, side_effect=AssertionError(f"Network is forbidden: {method}"),
            ))

    def compile_doc(self, name):
        path = DOCS / name
        blocks = re.findall(
            r"^```python[ \t]*\n(.*?)^```[ \t]*$", path.read_text(encoding="utf-8"), re.M | re.S,
        )
        self.assertEqual(len(blocks), 1, f"Expected one complete Python example in {name}")
        return compile(blocks[0], str(path), "exec")

    def run_doc(self, name, updates):
        calls, clients = [], []
        first_poll = True

        def fake_bale(request):
            nonlocal first_poll
            self.assertEqual(request.method, "POST")
            prefix, method = request.url.path.rsplit("/", 1)
            self.assertEqual(prefix, f"/bot{TOKEN}")
            data = json.loads(request.content)
            if method == "getWebhookInfo":
                result = {"url": ""}
            elif method == "getMe":
                result = {"id": 123, "is_bot": True, "first_name": "Fixture", "username": USERNAME}
            elif method == "getUpdates":
                if not first_poll:
                    self.assertEqual(data["offset"], max(u["update_id"] for u in updates) + 1)
                    raise EndOfFixture()
                self.assertNotIn("offset", data)
                first_poll = False
                result = updates
            else:
                calls.append((method, data))
                if method in {"answerCallbackQuery", "editMessageText", "editMessageReplyMarkup"}:
                    result = True
                elif method in {"sendMessage", "sendPhoto"}:
                    chat_id = data["chat_id"]
                    result = {
                        "message_id": 500 + data["reply_to_message_id"],
                        "chat": {"id": chat_id, "type": "group" if chat_id < 0 else "private"},
                        "text": data.get("text"),
                    }
                else:
                    self.fail(f"Unexpected API method in {name}: {method}")
            return httpx.Response(200, json={"ok": True, "result": result})

        real_client = httpx.AsyncClient

        def make_client(**kwargs):
            client = real_client(transport=httpx.MockTransport(fake_bale), trust_env=False, **kwargs)
            clients.append(client)
            return client

        # Run the documented entry point unchanged. Only HTTP behavior is faked.
        with patch.object(batoon_client.httpx, "AsyncClient", side_effect=make_client):
            with self.assertRaises(EndOfFixture):
                exec(self.compile_doc(name), {"__name__": "__main__"})
        self.assertEqual(len(clients), 1)
        self.assertTrue(clients[0].is_closed)
        return calls

    def test_order_confirm_and_cancel_edit_the_correct_messages(self):
        keyboard = {"inline_keyboard": [[
            {"text": "تأیید سفارش", "callback_data": "confirm", "style": "success"},
            {"text": "لغو سفارش", "callback_data": "cancel", "style": "danger"},
        ]]}
        empty = {"inline_keyboard": []}
        calls = self.run_doc("order-confirmation.md", [
            message(1, text="/order"),
            callback(2, "confirm", message_id=501, keyboard=keyboard),
            message(3, text="/order"),
            callback(4, "cancel", message_id=503, keyboard=keyboard),
        ])

        def order_prompt(reply_to):
            return ("sendMessage", {
                "chat_id": 42, "reply_to_message_id": reply_to,
                "text": "سفارش نمونه را تأیید می‌کنی؟", "reply_markup": keyboard,
            })

        self.assertEqual(calls, [
            order_prompt(1),
            ("answerCallbackQuery", {"callback_query_id": "click-2"}),
            ("editMessageText", {
                "chat_id": 42, "message_id": 501, "text": "سفارش تأیید شد ✅", "reply_markup": empty,
            }),
            order_prompt(3),
            ("answerCallbackQuery", {"callback_query_id": "click-4"}),
            ("editMessageText", {
                "chat_id": 42, "message_id": 503, "text": "سفارش لغو شد.", "reply_markup": keyboard,
            }),
            ("editMessageReplyMarkup", {"chat_id": 42, "message_id": 503, "reply_markup": empty}),
        ])

    def test_order_declines_missing_message_and_ignores_unknown_callback(self):
        calls = self.run_doc("order-confirmation.md", [
            callback(1, "confirm"),
            callback(2, "cancel"),
            callback(3, "not-a-route", message_id=501),
        ])
        self.assertEqual(calls, [
            ("answerCallbackQuery", {
                "callback_query_id": f"click-{i}", "text": "پیام سفارش در دسترس نیست.",
            }) for i in (1, 2)
        ])

    def test_order_rejects_other_clickers_missing_sender_wrong_chat_unknown_and_replayed_prompt(self):
        calls = self.run_doc("order-confirmation.md", [
            message(1, chat=GROUP, sender=None, text="/order"),
            message(2, chat=GROUP, sender=7, text="/order"),
            callback(3, "confirm", message_id=502, sender=8, chat=GROUP),
            callback(4, "cancel", message_id=502, sender=None, chat=GROUP),
            callback(5, "confirm", message_id=502, sender=7, chat=PRIVATE),
            callback(6, "cancel", message_id=999, sender=7, chat=GROUP),
            callback(7, "confirm", message_id=502, sender=7, chat=GROUP),
            callback(8, "cancel", message_id=502, sender=7, chat=GROUP),
        ])
        self.assertEqual([method for method, _ in calls], [
            "sendMessage",
            "answerCallbackQuery", "answerCallbackQuery", "answerCallbackQuery", "answerCallbackQuery",
            "answerCallbackQuery", "editMessageText", "answerCallbackQuery",
        ])
        self.assertEqual(calls[0][1]["reply_to_message_id"], 2)
        self.assertEqual(calls[0][1]["chat_id"], GROUP["id"])
        for call_index, click_id in ((1, 3), (2, 4), (3, 5), (4, 6), (7, 8)):
            self.assertEqual(calls[call_index][1], {
                "callback_query_id": f"click-{click_id}",
                "text": "این سفارش برای شما نیست یا دیگر باز نیست.", "show_alert": True,
            })
        self.assertEqual(calls[5][1], {"callback_query_id": "click-7"})
        self.assertEqual(calls[6][1], {
            "chat_id": GROUP["id"], "message_id": 502,
            "text": "سفارش تأیید شد ✅", "reply_markup": {"inline_keyboard": []},
        })

    def test_order_claims_menu_before_waiting_for_callback_acknowledgment(self):
        # Let the exact example register its handlers but leave polling stopped.
        idle_http = AsyncMock(spec=httpx.AsyncClient)
        with (
            patch.object(bt, "run_polling") as stopped,
            patch.object(batoon_client.httpx, "AsyncClient", return_value=idle_http),
        ):
            exec(self.compile_doc("order-confirmation.md"), {"__name__": "__main__"})
        unused_bot, router = stopped.call_args.args
        bot = AsyncMock(spec=bt.Bot)
        bot.send_message.return_value = {"message_id": 501, "chat": GROUP}
        calls = []

        async def answer(method, **data):
            calls.append((method, data))
            if data.get("callback_query_id") == "click-2":
                # Deliver a second authorized click before the first ack completes.
                await router.dispatch(bot, callback(3, "cancel", message_id=501, chat=GROUP))
            return True

        bot.call.side_effect = answer

        async def run():
            try:
                await router.dispatch(bot, message(1, chat=GROUP, text="/order"))
                await router.dispatch(bot, callback(2, "confirm", message_id=501, chat=GROUP))
            finally:
                await unused_bot.aclose()

        asyncio.run(run())
        self.assertEqual(calls, [
            ("answerCallbackQuery", {"callback_query_id": "click-2"}),
            ("answerCallbackQuery", {
                "callback_query_id": "click-3",
                "text": "این سفارش برای شما نیست یا دیگر باز نیست.", "show_alert": True,
            }),
            ("editMessageText", {
                "chat_id": GROUP["id"], "message_id": 501, "text": "سفارش تأیید شد ✅",
                "reply_markup": {"inline_keyboard": []},
            }),
        ])

    def test_only_private_admin_registers_and_public_link_survives_restart(self):
        blocked = {**PHOTO, "file_id": "must_not_be_saved"}
        calls = self.run_doc("file-links.md", [
            message(1, sender=9, photo=[blocked]),
            message(2, chat=GROUP, photo=[blocked]),
            message(3, photo=[PHOTO]),
        ])
        self.assertEqual([method for method, _ in calls], ["sendMessage"] * 3)
        for pos, (chat_id, update_id) in enumerate(((42, 1), (-101, 2))):
            self.assertEqual(calls[pos][1], {
                "chat_id": chat_id, "reply_to_message_id": update_id,
                "text": "فقط مدیر می‌تواند در گفتگوی خصوصی فایل ثبت کند.",
            })
        payload = calls[2][1]
        self.assertEqual((payload["chat_id"], payload["reply_to_message_id"]), (42, 3))
        url = urlsplit(payload["text"].splitlines()[-1])
        self.assertEqual((url.scheme, url.netloc, url.path), ("https", "ble.ir", f"/{USERNAME}"))
        query = parse_qs(url.query, strict_parsing=True)
        self.assertEqual(set(query), {"start"})
        code, = query["start"]
        self.assertTrue(code)
        self.assertNotIn(TOKEN, payload["text"])
        self.assertNotIn(PHOTO["file_id"], payload["text"])
        with closing(sqlite3.connect("file_links.sqlite3")) as conn:
            self.assertEqual(conn.execute("SELECT code, kind, file_id FROM files").fetchall(), [
                (code, "photo", PHOTO["file_id"]),
            ])

        # A fresh execution uses the same database. Link holders, not only the
        # admin who registered the file, can receive this public example's file.
        recipient = {"id": 78, "type": "private"}
        self.assertEqual(self.run_doc("file-links.md", [
            message(10, sender=9, chat=recipient, text=f"/start {code}"),
            message(11, sender=9, chat=recipient, text="/start fixture_unknown_code"),
            message(12, sender=9, chat=GROUP, text=f"/start {code}"),
        ]), [
            ("sendPhoto", {"chat_id": 78, "reply_to_message_id": 10, "photo": PHOTO["file_id"]}),
            ("sendMessage", {
                "chat_id": 78, "reply_to_message_id": 11, "text": "فایلی برای این لینک پیدا نشد.",
            }),
        ])


if __name__ == "__main__":
    unittest.main()
