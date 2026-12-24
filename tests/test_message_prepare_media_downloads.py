import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx
import batoon as bt


def make_message(bot):
    return bt.Message.from_dict(bot, {"message_id": 1, "chat": {"id": 42},
        "photo": [{"file_id": "small", "file_unique_id": "small-u", "width": 1, "height": 1},
                  {"file_id": "best", "file_unique_id": "best-u", "width": 2, "height": 2}],
        "document": {"file_id": "doc", "file_unique_id": "doc-u"},
        "voice": {"file_id": "voice", "file_unique_id": "voice-u"}})


class MessagePrepareMediaDownloadsTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.calls = []
        def respond(request):
            if request.method == "POST" and request.url.path.endswith("/getFile"):
                file_id = json.loads(request.content)["file_id"]
                self.calls.append(("info", file_id))
                return httpx.Response(200, json={"ok": True, "result": {"file_path": "media/" + file_id}})
            if request.method == "GET":
                file_id = request.url.path.rsplit("/", 1)[-1]
                self.calls.append(("get", file_id))
                return httpx.Response(200, content=file_id.encode("ascii"))
            raise AssertionError("unexpected synthetic request")
        self.http = httpx.AsyncClient(transport=httpx.MockTransport(respond), trust_env=False)
        self.addAsyncCleanup(self.http.aclose)
        self.bot = bt.Bot("synthetic-media-prepare", http_client=self.http)

    async def test_selection_order_and_snapshot_explicit_save(self):
        message = make_message(self.bot)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            first, second = root/"photo", root/"doc"
            targets = {"document": (second, 4), "photo": (first, 4)}
            with patch.object(Path, "stat", side_effect=AssertionError("no target stat during prepare")):
                batch = message.prepare_media_downloads(targets, max_total_size=8)
            self.assertEqual(batch.phase, "idle")
            self.assertEqual(self.calls, [])
            self.assertFalse(first.exists())
            self.assertFalse(second.exists())
            targets.clear()
            message.raw["document"]["file_id"] = "changed"
            receipts = await batch.save()
            self.assertEqual([item.path for item in receipts], [first.absolute(), second.absolute()])
            self.assertEqual(self.calls, [("info", "best"), ("get", "best"), ("info", "doc"), ("get", "doc")])
            self.assertEqual([first.read_bytes(), second.read_bytes()], [b"best", b"doc"])

    async def test_invalid_missing_targets_conflicts_and_budget_rejected(self):
        class CustomDict(dict):
            pass
        message = make_message(self.bot)
        for targets, limit in (
            ({}, 10), (CustomDict({"photo": ("a", 3)}), 10),
            ({"PRIVATE": ("a", 3)}, 10), ({"video": ("a", 3)}, 10),
            ({"photo": ["a", 3]}, 10), ({"photo": ("a",)}, 10),
            ({"photo": ("a", True)}, 10), ({"photo": ("a", 4)}, 3),
            ({"photo": ("a", 4), "document": ("a", 4)}, 10),
            ({"photo": ("a", 4), "document": ("a/b", 4)}, 10),
        ):
            with self.assertRaises((ValueError, TypeError)) as caught:
                message.prepare_media_downloads(targets, max_total_size=limit)
            self.assertNotIn("PRIVATE", str(caught.exception))
        self.assertEqual(self.calls, [])

    async def test_single_inventory_and_supported_custom_bot_preflight(self):
        message = make_message(self.bot)
        native = bt.Message.inspect_media
        calls = []
        def observe(event):
            calls.append(1)
            return native(event)
        with patch.object(bt.Message, "inspect_media", observe):
            batch = message.prepare_media_downloads({"voice": ("voice", 10)}, max_total_size=10)
        self.assertEqual(calls, [1])
        self.assertEqual(batch.phase, "idle")
        class CustomBot(bt.Bot):
            pass
        with self.assertRaises(TypeError):
            make_message(CustomBot("synthetic", http_client=self.http)).prepare_media_downloads(
                {"photo": ("photo", 10)}, max_total_size=10)
        self.assertEqual(self.calls, [])
