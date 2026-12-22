"""Execute the documented starters unchanged with synthetic updates and no external network."""

import asyncio
from contextlib import redirect_stdout
import io
import json
import os
from pathlib import Path
import re
import unittest
from unittest.mock import patch

import httpx
from test_offline_network import block_external_network


ROOT = Path(__file__).resolve().parents[1]
PYTHON_FENCE = re.compile(r"^```python[ \t]*\n(?P<source>.*?)^```[ \t]*$", re.M | re.S)
TOKEN = "SYNTHETIC_DOC_EXAMPLE_ONLY"
CHAT = {"id": 42, "type": "private"}


class EndOfScriptedUpdates(Exception):
    """Stop the real polling loop after observing the next offset."""


class DocumentationExamplesTest(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, {"BALE_BOT_TOKEN": TOKEN}))
        self.enterContext(block_external_network())

    def read_python_blocks(self, document):
        markdown = (ROOT / document).read_text(encoding="utf-8")
        blocks = PYTHON_FENCE.findall(markdown)
        self.assertTrue(blocks, f"No fenced Python example found in {document}")
        return blocks

    def run_starter(self, document, *, echo=False):
        blocks = self.read_python_blocks(document)
        source = blocks[0]
        if echo:
            self.assertGreaterEqual(len(blocks), 2, "Missing Quickstart echo snippet")
            self.assertTrue(source.rstrip().endswith("app.run()"))
            source = source.rstrip().removesuffix("app.run()") + blocks[1] + "\napp.run()\n"

        updates = [{
            "update_id": 7,
            "message": {"message_id": 10, "chat": CHAT, "text": "/start"},
        }]
        expected_replies = [{"chat_id": 42, "reply_to_message_id": 10, "text": "سلام!"}]
        if echo:
            updates.append({
                "update_id": 8,
                "message": {"message_id": 11, "chat": CHAT, "text": "پیام آزمایشی"},
            })
            expected_replies.append({
                "chat_id": 42, "reply_to_message_id": 11, "text": "پیام آزمایشی",
            })

        methods, replies, clients = [], [], []
        next_offset = updates[-1]["update_id"] + 1

        def mock_bale(request):
            self.assertEqual(request.method, "POST")
            prefix, method = request.url.path.rsplit("/", 1)
            self.assertEqual(prefix, f"/bot{TOKEN}")
            methods.append(method)
            payload = json.loads(request.content)
            if method == "getWebhookInfo":
                result = {"url": ""}
            elif method == "getMe":
                result = {"id": 123, "is_bot": True, "first_name": "Test", "username": "test_bot"}
            elif method == "getUpdates":
                if methods.count(method) > 1:
                    self.assertEqual(payload["offset"], next_offset)
                    raise EndOfScriptedUpdates()
                self.assertNotIn("offset", payload)
                result = updates
            elif method == "sendMessage":
                replies.append(payload)
                result = {"message_id": 20, "chat": CHAT, "text": payload["text"]}
            else:
                self.fail(f"Unexpected API method in {document}: {method}")
            return httpx.Response(200, json={"ok": True, "result": result})

        real_async_client = httpx.AsyncClient

        def make_mock_client(**kwargs):
            client = real_async_client(
                transport=httpx.MockTransport(mock_bale), trust_env=False, **kwargs,
            )
            clients.append(client)
            return client

        # Replace only the default HTTP transport boundary. App.run, polling,
        # Router, Message.reply and Bot serialization remain production code.
        with patch("batoon.client.httpx.AsyncClient", side_effect=make_mock_client):
            with self.assertRaises(EndOfScriptedUpdates):
                exec(compile(source, f"{document} (starter)", "exec"), {"__name__": "__main__"})

        self.assertEqual(
            methods,
            ["getWebhookInfo", "getMe", "getUpdates"]
            + ["sendMessage"] * len(expected_replies)
            + ["getUpdates"],
        )
        self.assertEqual(replies, expected_replies)
        self.assertEqual(len(clients), 1)
        self.assertTrue(clients[0].is_closed, "App.run did not close its own HTTP client")

    def test_documented_text_boundaries_route_only_matching_messages(self):
        document = "docs/filters.md"
        source, = [block for block in self.read_python_blocks(document)
                   if "async def confirm_order_text(" in block]
        scope = {"__name__": "text_boundaries_example"}
        exec(compile(source, document, "exec"), scope)
        bt, router = scope["bt"], scope["router"]
        sent = []

        def fake_bale(request):
            self.assertTrue(request.url.path.endswith("/sendMessage"))
            payload = json.loads(request.content)
            sent.append(payload)
            return httpx.Response(200, json={"ok": True, "result": {
                "message_id": 99, "chat": CHAT, "text": payload["text"],
            }})

        async def exercise():
            async with httpx.AsyncClient(
                transport=httpx.MockTransport(fake_bale), trust_env=False,
            ) as http:
                bot = bt.Bot(TOKEN, http_client=http)
                for uid, text in enumerate(
                    ("سفارش: ۲۵!", "سلام سفارش: ۲۵!", "سفارش: ۲۵؟", "سفارش: ۲۵! ", None), 1,
                ):
                    payload = {"message_id": uid, "chat": CHAT}
                    if text is not None:
                        payload["text"] = text
                    await router.dispatch(bot, {"update_id": uid, "message": payload})

        asyncio.run(exercise())
        self.assertEqual(sent, [{
            "chat_id": 42, "reply_to_message_id": 1, "text": "متن سفارش دریافت شد.",
        }])

    def test_documented_caption_example_routes_photo_and_document_only(self):
        document = "docs/filters.md"
        source, = [block for block in self.read_python_blocks(document)
                   if "async def confirm_receipt_caption(" in block]
        scope = {"__name__": "caption_example"}
        exec(compile(source, document, "exec"), scope)
        bt, router = scope["bt"], scope["router"]
        sent = []

        def fake_bale(request):
            self.assertTrue(request.url.path.endswith("/sendMessage"))
            payload = json.loads(request.content)
            sent.append(payload)
            return httpx.Response(200, json={"ok": True, "result": {
                "message_id": 99, "chat": CHAT, "text": payload["text"],
            }})

        photo = {"file_id": "synthetic", "file_unique_id": "stable", "width": 1, "height": 1}
        receipt = "رسید: ۴۲!"

        async def exercise():
            async with httpx.AsyncClient(transport=httpx.MockTransport(fake_bale), trust_env=False) as http:
                bot = bt.Bot(TOKEN, http_client=http)
                for uid, fields in enumerate((
                    {"photo": [photo], "caption": receipt},
                    {"document": {"file_id": "synthetic", "file_unique_id": "stable"}, "caption": receipt},
                    {"text": receipt}, {"photo": [photo]}, {"photo": [photo], "caption": "رسید: ۴۲؟"},
                    {"video": {"file_id": "synthetic", "file_unique_id": "stable"}, "caption": receipt},
                ), 1):
                    await router.dispatch(bot, {"update_id": uid, "message": {
                        "message_id": uid, "chat": CHAT, **fields,
                    }})

        asyncio.run(exercise())
        self.assertEqual(sent, [
            {"chat_id": 42, "reply_to_message_id": 1, "text": "کپشن رسید دریافت شد."},
            {"chat_id": 42, "reply_to_message_id": 2, "text": "کپشن رسید دریافت شد."},
        ])

    def test_documented_id_allowlists_route_only_allowed_sender_and_chat(self):
        document = "docs/filters.md"
        source, = [block for block in self.read_python_blocks(document)
                   if "async def admin_report(" in block]
        scope = {"__name__": "id_allowlist_example"}
        exec(compile(source, document, "exec"), scope)
        bt, router = scope["bt"], scope["router"]
        sent = []

        def fake_bale(request):
            self.assertTrue(request.url.path.endswith("/sendMessage"))
            payload = json.loads(request.content)
            sent.append(payload)
            return httpx.Response(200, json={"ok": True, "result": {
                "message_id": 99, "chat": {"id": payload["chat_id"]}, "text": payload["text"],
            }})

        async def exercise():
            async with httpx.AsyncClient(
                transport=httpx.MockTransport(fake_bale), trust_env=False,
            ) as http:
                bot = bt.Bot(TOKEN, http_client=http)
                for uid, (chat, sender, fields) in enumerate((
                    (-21001, 12002, {}),  # permitted other sender
                    (-21002, 12001, {}),  # permitted other chat
                    (-21003, 12002, {}),  # wrong chat
                    (-21001, 12003, {}),  # wrong sender
                    (-21001, 12002, {"sender_chat": {"id": -21001}}),
                ), 1):
                    await router.dispatch(bot, {"update_id": uid, "message": {
                        "message_id": uid, "chat": {"id": chat, "type": "group"},
                        "from": {"id": sender}, "text": "/report", **fields,
                    }})

        asyncio.run(exercise())
        expected = "گزارش فقط در گروه‌های مشخص برای مدیران تعیین‌شده نمایش داده می‌شود."
        self.assertEqual(sent, [
            {"chat_id": -21001, "reply_to_message_id": 1, "text": expected},
            {"chat_id": -21002, "reply_to_message_id": 2, "text": expected},
        ])

    def test_membership_demo_sends_one_group_reply_and_no_private_messages(self):
        document = "docs/filters.md"
        source, = [block for block in self.read_python_blocks(document)
                   if "def register_membership_routes(" in block]
        namespace = {"__name__": "membership_example"}
        exec(compile(source, document, "exec"), namespace)
        output = io.StringIO()
        with redirect_stdout(output):
            sent = asyncio.run(namespace["demo"]())

        self.assertEqual(sent, [{
            "chat_id": -42, "reply_to_message_id": 10,
            "text": "به گروه آزمایشی خوش آمدید.",
        }])
        self.assertEqual(output.getvalue().splitlines(), [
            "به گروه آزمایشی خوش آمدید.",
            "رویداد خروج آزمایشی دریافت شد.",
        ])

    def test_readme_starter(self):
        self.run_starter("README.md")

    def test_quickstart_starter(self):
        self.run_starter("docs/quickstart.md")

    def test_app_starter(self):
        self.run_starter("docs/app.md")

    def test_quickstart_echo_extension(self):
        self.run_starter("docs/quickstart.md", echo=True)

    def test_offline_example_uses_real_router_and_its_own_mock_transport(self):
        document = "docs/testing.md"
        source = self.read_python_blocks(document)[0]
        namespace = {"__name__": "__main__"}
        output = io.StringIO()
        with redirect_stdout(output):
            exec(compile(source, document, "exec"), namespace)
        self.assertEqual(namespace["sent"], [{
            "chat_id": 42, "text": "سلام!", "reply_to_message_id": 10,
        }])
        self.assertEqual(output.getvalue().strip(), "آزمایش موفق بود")


if __name__ == "__main__":
    unittest.main()
