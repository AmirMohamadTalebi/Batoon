"""Deferred, mock-only checks of explicit Telegram chosen-inline events."""
from dataclasses import FrozenInstanceError, replace
import unittest

import httpx
import batoon as bt


def chosen(**extra):
    return {"result_id": "SYNTHETIC_RESULT", "from": {"id": 71, "first_name": "SYNTHETIC_USER", "is_bot": False},
            "query": "  پرسش /\nنمونه  ", "inline_message_id": "OPAQUE_INLINE", **extra}


class TelegramChosenInlineTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        client = httpx.AsyncClient(transport=httpx.MockTransport(
            lambda request: self.fail("chosen inline result inspection must not send requests")
        ), trust_env=False)
        self.addAsyncCleanup(client.aclose)
        self.telegram = bt.Bot("10:TG_SYNTHETIC", http_client=client, platform="telegram")
        self.bale = bt.Bot("BALE_SYNTHETIC", http_client=client)
        self.app = bt.App(self.telegram)
        self.foreign = bt.App(bt.Bot("11:OTHER_SYNTHETIC", http_client=client, platform="telegram"))

    async def test_reported_selection_detached_private_and_location_raw(self):
        data = chosen(location={"latitude": 0, "longitude": 0})
        raw = {"update_id": 1, "chosen_inline_result": data}
        update = self.app.parse_update(raw)
        report = update.telegram_chosen_inline_result()
        self.assertEqual(update.kind, "unknown")
        self.assertIsNone(update.context())
        self.assertEqual(report, bt.ChosenInlineResult("SYNTHETIC_RESULT", bt.User(71, "SYNTHETIC_USER", False),
                                                       "  پرسش /\nنمونه  ", inline_message_id="OPAQUE_INLINE"))
        self.assertEqual(repr(report), "ChosenInlineResult()")
        self.assertFalse(hasattr(report, "location"))
        self.assertFalse(hasattr(report, "chat_id"))
        self.assertIs(update.raw["chosen_inline_result"], data)
        data["from"]["first_name"] = "Changed"
        self.assertEqual(report.user.first_name, "SYNTHETIC_USER")
        with self.assertRaises(FrozenInstanceError):
            report.inline_message_id = "other"

    async def test_same_owner_unknown_handler_and_original_lane(self):
        raw = {"update_id": 1, "chosen_inline_result": chosen()}
        update = self.app.parse_update(raw)
        self.assertIsNone(bt.Update(1, None, raw).telegram_chosen_inline_result())
        self.assertIsNone(replace(update).telegram_chosen_inline_result())
        self.assertIsNone(bt.Update.from_dict(self.bale, raw).telegram_chosen_inline_result())
        with self.assertRaisesRegex(ValueError, "different Bot instance"):
            await self.foreign.dispatch(update)
        seen = []
        @self.app.on_unknown_update()
        async def handler(event):
            seen.append(event.telegram_chosen_inline_result())
            self.assertIsNone(event.telegram_inline_query())
        await self.app.dispatch(update)
        self.assertEqual(len(seen), 1)
        self.assertIsNotNone(seen[0])
        raw["update_id"] = 2
        self.assertIsNone(update.telegram_chosen_inline_result())
        raw["update_id"] = 1
        raw["inline_query"] = {"id": "QUERY", "query": "", "offset": "", "from": chosen()["from"]}
        self.assertIsNone(update.telegram_chosen_inline_result())
        del raw["chosen_inline_result"]
        self.assertIsNone(update.telegram_inline_query())
        query_update = self.app.parse_update(raw)
        raw["chosen_inline_result"] = chosen()
        del raw["inline_query"]
        self.assertIsNone(query_update.telegram_chosen_inline_result())

    async def test_required_metadata_and_optional_inline_identifier(self):
        cases = {"result_id": ("", True, "\ud800", "x"*65, "😀"*17),
                 "from": ({"id": True, "first_name": "Name", "is_bot": False}, {"id": 71}),
                 "query": (None, True, "\ud800", "x"*257)}
        for field, values in cases.items():
            for value in values:
                raw = {"update_id": 1, "chosen_inline_result": chosen(**{field: value})}
                self.assertIsNone(self.app.parse_update(raw).telegram_chosen_inline_result())
        for value in (None, True, "", "\ud800", 7):
            report = self.app.parse_update({"update_id": 1, "chosen_inline_result": chosen(query="", inline_message_id=value)}).telegram_chosen_inline_result()
            self.assertEqual(report.query, "")
            self.assertIsNone(report.inline_message_id)
        report = self.app.parse_update({"update_id": 1, "chosen_inline_result": chosen(query="😀"*256, result_id="😀"*16)}).telegram_chosen_inline_result()
        self.assertEqual((len(report.query), len(report.result_id.encode("utf-8"))), (256, 64))
