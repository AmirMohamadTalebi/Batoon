"""Local reported Telegram link preview metadata, with synthetic messages only."""
from dataclasses import FrozenInstanceError, asdict, fields
import json
import unittest
from unittest.mock import AsyncMock

import httpx

import batoon as bt
from test_offline_network import block_external_network


TEXT = "Read the synthetic guide"
URL = "https://example.invalid/guide"
BASE = {"message_id": 9, "date": 100, "chat": {"id": 42, "type": "private"}, "text": TEXT}
OPTIONS = {"is_disabled": False, "url": URL, "prefer_small_media": True,
           "prefer_large_media": False, "show_above_text": True}
FLAGS = tuple(key for key in OPTIONS if key != "url")


class TelegramLinkPreviewTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.enterContext(block_external_network())
        self.calls = []
        self.result = BASE

        def serve(request):
            method = request.url.path.rsplit("/", 1)[-1]
            self.calls.append((request.url.host, method, json.loads(request.content)))
            if method == "getUpdates":
                result = [{"update_id": 7, "message": self.result}]
            else:
                self.assertEqual(method, "sendMessage")
                result = self.result
            return httpx.Response(200, json={"ok": True, "result": result})

        self.http = httpx.AsyncClient(transport=httpx.MockTransport(serve), trust_env=False)
        self.addAsyncCleanup(self.http.aclose)
        self.telegram = bt.Bot("SYNTHETIC", platform="telegram", http_client=self.http)
        self.bale = bt.Bot("SYNTHETIC", http_client=self.http)

    def message(self, options):
        return bt.Message.from_dict(self.telegram, {**BASE, "link_preview_options": options})

    def test_reported_fields_detached_frozen_and_existing_model_unchanged(self):
        raw_options = {**OPTIONS, "future": {"ignored": True}}
        message = self.message(raw_options)
        snapshot = message.link_preview_options
        self.assertIs(type(snapshot), bt.TelegramLinkPreviewOptions)
        self.assertEqual(asdict(snapshot), OPTIONS)
        self.assertEqual(tuple(f.name for f in fields(bt.Message)),
                         ("message_id", "chat", "text", "raw", "_bot", "update_id"))
        self.assertIs(message.raw["link_preview_options"], raw_options)
        self.assertEqual(message.text, TEXT)
        self.assertEqual(message, self.message(raw_options))
        self.assertNotIn(URL, repr(snapshot))
        with self.assertRaises(FrozenInstanceError):
            snapshot.is_disabled = True
        hash(snapshot)
        raw_options["is_disabled"] = True
        raw_options["url"] = ""
        self.assertEqual(asdict(snapshot), OPTIONS)
        self.assertIs(message.link_preview_options.is_disabled, True)
        self.assertEqual(message.link_preview_options.url, "")
        self.assertEqual(self.calls, [])

    def test_missing_malformed_or_nontext_not_an_explicit_empty_object(self):
        self.assertIsNone(bt.Message.from_dict(self.telegram, BASE).link_preview_options)
        for bad in (None, False, True, 0, "{}", [], {0: True}):
            self.assertIsNone(self.message(bad).link_preview_options)
        for empty in ({}, {"unknown": 1}, {"is_disabled": "false"}):
            self.assertEqual(self.message(empty).link_preview_options, bt.TelegramLinkPreviewOptions())
        for text in (None, False, [], 42):
            raw = {**BASE, "text": text, "caption": TEXT, "link_preview_options": OPTIONS}
            self.assertIsNone(bt.Message.from_dict(self.telegram, raw).link_preview_options)
        raw = {key: val for key, val in BASE.items() if key != "text"}
        raw["caption"] = TEXT
        raw["link_preview_options"] = OPTIONS
        self.assertIsNone(bt.Message.from_dict(self.telegram, raw).link_preview_options)
        self.assertEqual(self.calls, [])

    def test_optional_types_preserve_explicit_false_and_do_not_infer_defaults(self):
        for flag in FLAGS:
            for bad in (None, 0, 1, "", "False", "true", [], {}, 1.0):
                with self.subTest(flag=flag, value=bad):
                    self.assertIsNone(getattr(self.message({flag: bad}).link_preview_options, flag))
            for value in (True, False):
                snapshot = self.message({flag: value}).link_preview_options
                self.assertIs(getattr(snapshot, flag), value)
                for other in FLAGS:
                    if other != flag:
                        self.assertIsNone(getattr(snapshot, other))
        for url in (None, 0, True, ["https://example.invalid"], "bad\ud800"):
            self.assertIsNone(self.message({"url": url}).link_preview_options.url)
        for url in ("", URL, "literal-not-a-URL", "https://example.invalid/راهنما"):
            snapshot = self.message({"url": url, "prefer_small_media": True}).link_preview_options
            self.assertEqual(snapshot.url, url)
            self.assertIs(snapshot.prefer_small_media, True)
            self.assertIsNone(snapshot.show_above_text)
            self.assertIsNone(snapshot.is_disabled)
        both = self.message({"prefer_small_media": True, "prefer_large_media": True}).link_preview_options
        self.assertIs(both.prefer_small_media, True)
        self.assertIs(both.prefer_large_media, True)
        self.assertEqual(self.calls, [])

    def test_bale_and_legacy_structural_adapter_do_not_infer_telegram_metadata(self):
        raw = {**BASE, "link_preview_options": OPTIONS}
        adapter = AsyncMock(spec=bt.Bot)
        self.assertIsNone(bt.Message.from_dict(self.bale, raw).link_preview_options)
        self.assertIsNone(bt.Message.from_dict(adapter, raw).link_preview_options)
        self.assertFalse(adapter.mock_calls)
        self.assertEqual(self.calls, [])

    def test_legacy_custom_mapping_not_invoked_by_new_optional_accessor(self):
        class Custom(dict):
            def get(self, key, default=None):
                if key == "link_preview_options":
                    raise AssertionError("unexpected metadata access")
                return super().get(key, default)

        self.assertIsNone(bt.Message.from_dict(self.telegram, Custom(BASE, link_preview_options=OPTIONS)).link_preview_options)
        self.assertIsNone(self.message(Custom(OPTIONS)).link_preview_options)
        self.assertEqual(self.calls, [])

    async def test_native_getupdates_and_send_text_exact_calls_no_url_access(self):
        self.result = {**BASE, "link_preview_options": OPTIONS}
        incoming = (await self.telegram.get_updates(limit=1))[0].message
        self.assertEqual(incoming.link_preview_options, bt.TelegramLinkPreviewOptions(**OPTIONS))
        self.assertEqual(self.calls, [("api.telegram.org", "getUpdates", {"limit": 1})])
        outgoing = await self.telegram.send_text(42, TEXT, disable_web_page_preview=False)
        self.assertEqual(outgoing.link_preview_options, incoming.link_preview_options)
        self.assertEqual(self.calls[-1], ("api.telegram.org", "sendMessage", {
            "chat_id": 42, "text": TEXT, "link_preview_options": {"is_disabled": False},
        }))
        self.assertEqual(len(self.calls), 2)
        incoming = (await self.bale.get_updates(limit=1))[0].message
        self.assertIsNone(incoming.link_preview_options)
        outgoing = await self.bale.send_text(42, TEXT, disable_web_page_preview=False)
        self.assertIsNone(outgoing.link_preview_options)
        self.assertEqual(self.calls[-2:], [
            ("tapi.bale.ai", "getUpdates", {"limit": 1}),
            ("tapi.bale.ai", "sendMessage", {"chat_id": 42, "text": TEXT, "disable_web_page_preview": False}),
        ])
        self.assertEqual(len(self.calls), 4)
