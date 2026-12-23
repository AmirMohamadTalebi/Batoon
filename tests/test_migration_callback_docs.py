"""Deferred regressions for the exact migration and group-callback examples."""
from guide_fixture import read_guide

from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import re
import unittest
from unittest.mock import patch

import batoon as bt
import httpx

from test_offline_network import block_external_network


DOCS = Path(__file__).resolve().parents[1] / "docs"
PYTHON_BLOCK = re.compile(r"^\x60{3}python[ \t]*\n(.*?)^\x60{3}[ \t]*$", re.M | re.S)


def snippet(filename, marker):
    path = DOCS / filename
    source, = [block for block in PYTHON_BLOCK.findall(read_guide(path))
               if marker in block]
    return compile(source, str(path), "exec")


class MigrationCallbackDocsTest(unittest.IsolatedAsyncioTestCase):
    async def test_documented_status_keeps_business_logic_and_stays_private(self):
        scope = {"__name__": "migration_docs"}
        calls = []

        def fake_bale(request):
            self.assertEqual(request.method, "POST")
            self.assertTrue(request.url.path.endswith("/sendMessage"))
            body = json.loads(request.content)
            calls.append(body)
            return httpx.Response(200, json={"ok": True, "result": {
                "message_id": 100 + len(calls),
                "chat": {"id": body["chat_id"], "type": "private"},
                "text": body["text"],
            }})

        with block_external_network():
            exec(snippet("migration.md", "def register_status(router):"), scope)
            router = bt.Router()
            scope["register_status"](router)
            async with httpx.AsyncClient(
                transport=httpx.MockTransport(fake_bale), trust_env=False,
            ) as http:
                app = bt.App(bt.Bot("SYNTHETIC_ONLY", http_client=http))
                app.include_router(router)
                self.assertEqual(calls, [])
                inputs = (
                    (42, "private", "/status demo"),
                    (42, "private", "/status"),
                    (42, "private", "/status unknown"),
                    (-42, "group", "/status demo"),
                    (42, "private", "status demo"),
                )
                for uid, (chat_id, chat_type, text) in enumerate(inputs, 1):
                    await app.dispatch({"update_id": uid, "message": {
                        "message_id": 30 + uid, "chat": {"id": chat_id, "type": chat_type},
                        "text": text,
                    }})

        self.assertEqual(calls, [
            {"chat_id": 42, "reply_to_message_id": 31, "text": "درخواست آزمایشی در صف است."},
            {"chat_id": 42, "reply_to_message_id": 32, "text": "برای تمرین: /status demo"},
            {"chat_id": 42, "reply_to_message_id": 33, "text": "کد آزمایشی پیدا نشد."},
        ])


class SameChatCallbackDocsTest(unittest.IsolatedAsyncioTestCase):
    async def test_documented_guide_uses_attached_chat_and_topic_not_sender(self):
        calls = []

        def fake_bale(request):
            self.assertEqual(request.method, "POST")
            method = request.url.path.rsplit("/", 1)[-1]
            body = json.loads(request.content)
            calls.append((method, body))
            if method == "answerCallbackQuery":
                result = True
            elif method == "sendMessage":
                result = {"message_id": 99, "chat": {"id": -42, "type": "supergroup"},
                          "message_thread_id": 5, "text": body["text"]}
            else:
                self.fail(f"Unexpected method: {method}")
            return httpx.Response(200, json={"ok": True, "result": result})

        with block_external_network():
            async with httpx.AsyncClient(
                transport=httpx.MockTransport(fake_bale), trust_env=False,
            ) as http:
                app = bt.App(bt.Bot("SYNTHETIC_ONLY", http_client=http))
                exec(snippet("callbacks.md", 'async def show_guide('), {"bt": bt, "app": app})
                click = {"id": "click1", "data": "show-guide",
                         "from": {"id": 7, "first_name": "Example", "is_bot": False}}
                await app.dispatch({"update_id": 1, "callback_query": click})
                await app.dispatch({"update_id": 2, "callback_query": {
                    **click, "id": "click2", "message": {
                        "message_id": 3, "chat": {"id": -42, "type": "supergroup"},
                        "message_thread_id": 5, "text": "منو",
                    },
                }})

        self.assertEqual(calls, [
            ("answerCallbackQuery", {"callback_query_id": "click1",
                                     "text": "گفتگوی دکمه مشخص نیست."}),
            ("answerCallbackQuery", {"callback_query_id": "click2"}),
            ("sendMessage", {"chat_id": -42, "message_thread_id": 5,
                             "text": "راهنما: برای شروع /start را بفرستید."}),
        ])


class GroupCallbackDocsTest(unittest.TestCase):
    def test_documented_click_checks_actor_chat_and_message(self):
        output = io.StringIO()
        calls = []
        real_mock_transport = httpx.MockTransport

        def capturing_transport(handler):
            def capture(request):
                self.assertEqual(request.method, "POST")
                self.assertTrue(request.url.path.endswith("/answerCallbackQuery"))
                calls.append(json.loads(request.content))
                return handler(request)
            return real_mock_transport(capture)

        with (block_external_network(), redirect_stdout(output),
              patch.object(httpx, "MockTransport", side_effect=capturing_transport)):
            exec(snippet("callbacks.md", '@app.callback("show-status")'), {"__name__": "__main__"})

        self.assertEqual(calls, [
            {"callback_query_id": "synthetic-1", "text": "این دکمه برای شما نیست.", "show_alert": True},
            {"callback_query_id": "synthetic-2", "text": "این دکمه به منوی موردنظر تعلق ندارد."},
            {"callback_query_id": "synthetic-3", "text": "منوی آزمایشی معتبر است."},
        ])
        self.assertEqual(output.getvalue().splitlines(), [body["text"] for body in calls])

    def test_documented_optional_chat_fields_preserve_raw_and_distinguish_empty(self):
        output = io.StringIO()
        scope = {"__name__": "optional_metadata_docs"}
        with block_external_network(), redirect_stdout(output):
            exec(snippet("reading-message.md", 'chat = bt.ChatFullInfo.from_dict('), scope)
        chat = scope["chat"]
        self.assertIsNone(chat.title)
        self.assertEqual(chat.description, "")
        self.assertEqual(chat.raw["title"], 123)
        self.assertEqual(output.getvalue().splitlines(), ["عنوان نامشخص", "True"])
