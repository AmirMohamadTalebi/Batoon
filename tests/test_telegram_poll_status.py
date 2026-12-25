"""Deferred, mock-only checks of separate Telegram poll status reading."""
from dataclasses import replace
import unittest

import httpx
import batoon as bt


def poll(**extra):
    return {"id": "SYNTHETIC_POLL", "question": "Synthetic?", "options": [
        {"text": "Yes", "voter_count": 4}, {"text": "No", "voter_count": 2},
    ], "total_voter_count": 6, "is_closed": True, "is_anonymous": True, "type": "regular", **extra}


class TelegramPollStatusTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        client = httpx.AsyncClient(transport=httpx.MockTransport(
            lambda request: self.fail("poll status inspection must not send requests")
        ), trust_env=False)
        self.addAsyncCleanup(client.aclose)
        self.telegram = bt.Bot("10:TG_SYNTHETIC", http_client=client, platform="telegram")
        self.bale = bt.Bot("BALE_SYNTHETIC", http_client=client)
        self.app = bt.App(self.telegram)
        self.foreign = bt.App(bt.Bot("11:OTHER_SYNTHETIC", http_client=client, platform="telegram"))

    async def test_same_owner_unknown_handler_reads_closure_without_message(self):
        seen = []
        @self.app.on_unknown_update()
        async def handler(update):
            self.assertEqual(update.kind, "unknown")
            self.assertIsNone(update.message)
            self.assertIsNone(update.context())
            self.assertIsNone(update.telegram_poll_answer())
            seen.append(update.telegram_poll())

        raw = {"update_id": 1, "poll": poll()}
        update = self.app.parse_update(raw)
        await self.app.dispatch(update)
        self.assertEqual(seen, [bt.Poll("SYNTHETIC_POLL", "Synthetic?", (
            bt.PollOption("Yes", 4), bt.PollOption("No", 2),
        ), 6, True, True, "regular")])
        raw["poll"]["is_closed"] = False
        self.assertTrue(seen[0].is_closed)
        self.assertFalse(update.telegram_poll().is_closed)
        with self.assertRaisesRegex(ValueError, "different Bot instance"):
            await self.foreign.dispatch(update)

    async def test_native_binding_raw_identity_and_mutation_guards(self):
        raw = {"update_id": 1, "poll": poll()}
        update = self.app.parse_update(raw)
        self.assertIsNone(bt.Update(1, None, raw).telegram_poll())
        self.assertIsNone(replace(update).telegram_poll())
        self.assertIsNone(bt.Update.from_dict(self.bale, raw).telegram_poll())
        raw["update_id"] = 2
        self.assertIsNone(update.telegram_poll())
        raw["update_id"] = 1
        raw["poll_answer"] = {"poll_id": "X", "option_ids": [], "user": {
            "id": 71, "first_name": "Synthetic", "is_bot": False,
        }}
        self.assertIsNone(update.telegram_poll())
        self.assertIsNone(update.telegram_poll_answer())
        del raw["poll"]
        self.assertIsNone(update.telegram_poll_answer())
        answer_update = self.app.parse_update(raw)
        raw["poll"] = poll()
        del raw["poll_answer"]
        self.assertIsNone(answer_update.telegram_poll())

    async def test_invalid_or_mixed_lane_and_hostile_keys(self):
        for raw in ({"update_id": 1, "poll": poll(is_closed=1)}, {"update_id": 1, "poll": []},
                    {"update_id": 1, "poll": poll(), "unknown": {}},
                    {"update_id": 1, "poll": poll(), "message": {"message_id": 7, "chat": {"id": 42}}}):
            self.assertIsNone(bt.Update.from_dict(self.telegram, raw).telegram_poll())
        class HostileKey:
            def __hash__(self):
                return hash("update_id")

            def __eq__(self, other):
                raise AssertionError("custom key compared")

        raw = {"update_id": 1, "poll": poll()}
        update = self.app.parse_update(raw)
        raw.pop("update_id")
        raw[HostileKey()] = 1
        self.assertIsNone(update.telegram_poll())
