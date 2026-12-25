"""Deferred, mock-only checks of explicit Telegram inline query inspection."""
from dataclasses import FrozenInstanceError, replace
import unittest

import httpx
import batoon as bt


def query(**extra):
    return {"id": "SYNTHETIC_QUERY", "from": {"id": 71, "first_name": "SYNTHETIC_USER", "is_bot": False},
            "query": "  پرسش /\nنمونه  ", "offset": "001:A", "chat_type": "sender", **extra}


class TelegramInlineQueryTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        client = httpx.AsyncClient(transport=httpx.MockTransport(
            lambda request: self.fail("inline query inspection must not send requests")
        ), trust_env=False)
        self.addAsyncCleanup(client.aclose)
        self.telegram = bt.Bot("10:TG_SYNTHETIC", http_client=client, platform="telegram")
        self.bale = bt.Bot("BALE_SYNTHETIC", http_client=client)
        self.app = bt.App(self.telegram)
        self.foreign = bt.App(bt.Bot("11:OTHER_SYNTHETIC", http_client=client, platform="telegram"))

    async def test_reported_text_offset_chat_type_detached_and_private(self):
        data = query(location={"latitude": 0, "longitude": 0})
        raw = {"update_id": 1, "inline_query": data}
        update = self.app.parse_update(raw)
        report = update.telegram_inline_query()
        self.assertEqual(update.kind, "unknown")
        self.assertIsNone(update.context())
        self.assertEqual(report, bt.InlineQuery("SYNTHETIC_QUERY", bt.User(71, "SYNTHETIC_USER", False),
                                               "  پرسش /\nنمونه  ", "001:A", chat_type="sender"))
        self.assertEqual(repr(report), "InlineQuery()")
        self.assertFalse(hasattr(report, "location"))
        self.assertFalse(hasattr(report, "chat_id"))
        self.assertIs(update.raw["inline_query"], data)
        data["from"]["first_name"] = "Changed"
        self.assertEqual(report.user.first_name, "SYNTHETIC_USER")
        with self.assertRaises(FrozenInstanceError):
            report.offset = "other"
        for kind in ("sender", "private", "group", "supergroup", "channel"):
            item = self.app.parse_update({"update_id": 1, "inline_query": query(query="", offset="", chat_type=kind)}).telegram_inline_query()
            self.assertEqual((item.query, item.offset, item.chat_type), ("", "", kind))

    async def test_owner_lane_identity_and_explicit_unknown_handler(self):
        raw = {"update_id": 1, "inline_query": query()}
        update = self.app.parse_update(raw)
        self.assertIsNone(bt.Update(1, None, raw).telegram_inline_query())
        self.assertIsNone(replace(update).telegram_inline_query())
        self.assertIsNone(bt.Update.from_dict(self.bale, raw).telegram_inline_query())
        with self.assertRaisesRegex(ValueError, "different Bot instance"):
            await self.foreign.dispatch(update)
        seen = []
        @self.app.on_unknown_update()
        async def handler(event):
            seen.append(event.telegram_inline_query())
        await self.app.dispatch(update)
        self.assertEqual(len(seen), 1)
        self.assertIsNotNone(seen[0])
        raw["update_id"] = 2
        self.assertIsNone(update.telegram_inline_query())
        raw["update_id"] = 1
        raw["poll"] = {}
        self.assertIsNone(update.telegram_inline_query())
        del raw["inline_query"]
        self.assertIsNone(update.telegram_poll())

    async def test_required_metadata_and_optional_chat_type(self):
        cases = {"id": ("", True, "\ud800"),
                 "from": ({"id": True, "first_name": "Name", "is_bot": False}, {"id": 71}),
                 "query": (None, True, "\ud800", "x"*257),
                 "offset": (None, True, "\ud800", "x"*65, "😀"*17)}
        for field, values in cases.items():
            for value in values:
                raw = {"update_id": 1, "inline_query": query(**{field: value})}
                self.assertIsNone(self.app.parse_update(raw).telegram_inline_query())
        for kind in (None, True, "", "unknown"):
            report = self.app.parse_update({"update_id": 1, "inline_query": query(chat_type=kind)}).telegram_inline_query()
            self.assertIsNotNone(report)
            self.assertIsNone(report.chat_type)
        report = self.app.parse_update({"update_id": 1, "inline_query": query(query="😀"*256, offset="😀"*16)}).telegram_inline_query()
        self.assertEqual((len(report.query), len(report.offset.encode("utf-8"))), (256, 64))
