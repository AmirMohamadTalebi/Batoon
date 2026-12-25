"""Deferred MockTransport fixtures for explicit closing of a Telegram poll."""
import json
import unittest

import httpx

import batoon as bt


def reported_poll(*, closed=False, identifier="synthetic-poll"):
    return {
        "id": identifier, "type": "regular", "is_anonymous": True,
        "question": "Synthetic?", "options": [{"text": "A", "voter_count": 1}],
        "total_voter_count": 1, "is_closed": closed,
    }


class TelegramStopPollTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.calls = []
        self.result = reported_poll(closed=True)

        def transport(request):
            self.calls.append((request.url.path.rsplit("/", 1)[-1],
                               json.loads(request.content), request.url.host))
            return httpx.Response(200, json={"ok": True, "result": self.result})

        self.http = httpx.AsyncClient(transport=httpx.MockTransport(transport))
        self.addAsyncCleanup(self.http.aclose)
        self.telegram = bt.Bot("synthetic", platform="telegram", http_client=self.http)
        self.bale = bt.Bot("synthetic", http_client=self.http)

    def message(self, bot=None):
        return bt.Message.from_dict(self.telegram if bot is None else bot, {
            "message_id": 8, "chat": {"id": -10012345, "type": "supergroup"}, "poll": reported_poll(),
        })

    async def test_native_close_once_returning_closed_poll(self):
        stopped = await self.telegram.stop_poll(-10012345, 8)
        self.assertIsInstance(stopped, bt.Poll)
        self.assertIs(stopped.is_closed, True)
        self.assertEqual(self.calls, [
            ("stopPoll", {"chat_id": -10012345, "message_id": 8}, "api.telegram.org")
        ])

    async def test_bound_close_preserves_old_snapshot_and_checks_poll_identity(self):
        message = self.message()
        result = await message.stop_poll()
        self.assertEqual(result.id, "synthetic-poll")
        self.assertIs(message.poll.is_closed, False)
        self.result = reported_poll(closed=True, identifier="different-poll")
        with self.assertRaisesRegex(bt.ResponseError, "requested closed poll"):
            await message.stop_poll()
        self.assertEqual(len(self.calls), 2)

    async def test_preflight_invalid_ids_bale_context_and_no_poll(self):
        for chat in (0, "0", "-00", "+0", False, ""):
            with self.assertRaises((ValueError, TypeError)):
                await self.telegram.stop_poll(chat, 8)
        for message_id in (0, -8, True, "8"):
            with self.assertRaises((ValueError, TypeError)):
                await self.telegram.stop_poll(-10012345, message_id)
        with self.assertRaisesRegex(ValueError, "only for Telegram"):
            await self.bale.stop_poll(-10012345, 8)
        with self.assertRaisesRegex(ValueError, "only for Telegram"):
            await self.message(self.bale).stop_poll()
        for key in ("business_connection_id", "guest_query_id", "direct_messages_topic_id"):
            message = self.message()
            message.raw[key] = "synthetic"
            with self.assertRaisesRegex(ValueError, "ordinary Telegram chat"):
                await message.stop_poll()
        message = self.message()
        del message.raw["poll"]
        with self.assertRaisesRegex(ValueError, "valid Telegram poll"):
            await message.stop_poll()
        message = self.message()
        message.raw["message_id"] = 9
        with self.assertRaisesRegex(ValueError, "inconsistent Telegram identifiers"):
            await message.stop_poll()
        self.assertEqual(self.calls, [])

    async def test_missing_malformed_or_open_poll_is_not_a_success_or_retried(self):
        malformed = reported_poll(closed=True)
        del malformed["options"]
        for result in (True, reported_poll(closed=False), malformed):
            self.result = result
            with self.assertRaisesRegex(bt.ResponseError, "valid closed poll"):
                await self.telegram.stop_poll(-10012345, 8)
        self.assertEqual(len(self.calls), 3)
