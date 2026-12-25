"""Deferred synthetic native regular-poll sending fixtures."""
import json
import unittest

import httpx

import batoon as bt


class TelegramSendPollTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.calls = []
        self.echo_poll_text = True
        self.raw = {
            "message_id": 8, "chat": {"id": -10012345, "type": "supergroup"}, "message_thread_id": 9,
            "poll": {"id": "synthetic-poll", "type": "regular", "is_anonymous": True,
                     "allows_multiple_answers": False, "question": "Synthetic?",
                     "options": [{"text": "A", "voter_count": 0}],
                     "total_voter_count": 0, "is_closed": False},
        }

        def transport(request):
            payload = json.loads(request.content)
            self.calls.append((request.url.path.rsplit("/", 1)[-1], payload, request.url.host))
            poll = self.raw.get("poll")
            if self.echo_poll_text and isinstance(poll, dict):
                if "question" in poll:
                    poll["question"] = payload["question"]
                if "options" in poll:
                    poll["options"] = [{"text": option["text"], "voter_count": 0}
                                       for option in payload["options"]]
            return httpx.Response(200, json={"ok": True, "result": self.raw})

        self.http = httpx.AsyncClient(transport=httpx.MockTransport(transport))
        self.addAsyncCleanup(self.http.aclose)
        self.telegram = bt.Bot("synthetic", platform="telegram", http_client=self.http)
        self.bale = bt.Bot("synthetic", http_client=self.http)

    async def test_native_input_poll_option_shape_and_provider_defaults(self):
        sent = await self.telegram.send_poll(-10012345, "زبان؟", ["پایتون", "بله"])
        self.assertEqual(sent.message_id, 8)
        self.assertEqual(sent.poll.id, "synthetic-poll")
        self.assertEqual(self.calls, [
            ("sendPoll", {"chat_id": -10012345, "question": "زبان؟", "type": "regular",
                          "options": [{"text": "پایتون"}, {"text": "بله"}]}, "api.telegram.org")
        ])

    async def test_explicit_choices_and_topic(self):
        self.raw["poll"].update(is_anonymous=False, allows_multiple_answers=True)
        sent = await self.telegram.send_poll(-10012345, "Choose", ("A",),
                                             is_anonymous=False, allows_multiple_answers=True,
                                             message_thread_id=9)
        self.assertEqual(sent.chat.id, -10012345)
        self.assertEqual(self.calls[0][1], {
            "chat_id": -10012345, "question": "Choose", "type": "regular",
            "options": [{"text": "A"}], "is_anonymous": False,
            "allows_multiple_answers": True, "message_thread_id": 9,
        })

    async def test_invalid_args_and_bale_rejected_before_io(self):
        for question, options in (
            ("", ["A"]), ("x" * 301, ["A"]), ("\ud800", ["A"]),
            ("Q", []), ("Q", ["A"] * 13), ("Q", ["x" * 101]), ("Q", [" "]),
            ("Q", ["\ud800"]), ("Q", ["A", 1]), ("Q", "not a list"),
        ):
            with self.assertRaises((ValueError, TypeError)):
                await self.telegram.send_poll(-10012345, question, options)
        for kwargs in ({"is_anonymous": 1}, {"allows_multiple_answers": 0},
                       {"message_thread_id": True}, {"message_thread_id": 0}):
            with self.assertRaises((ValueError, TypeError)):
                await self.telegram.send_poll(-10012345, "Q", ["A"], **kwargs)
        with self.assertRaisesRegex(ValueError, "only for Telegram"):
            await self.bale.send_poll(-10012345, "Q", ["A"])
        for zero in (0, "0", "00", "-0", "+000"):
            with self.assertRaisesRegex(ValueError, "must not be zero"):
                await self.telegram.send_poll(zero, "Q", ["A"])
        self.assertEqual(self.calls, [])

    async def test_bounded_snapshot_of_options(self):
        class EndlessOptions(list):
            def __iter__(self):
                while True:
                    yield "A"

        with self.assertRaisesRegex(ValueError, "1–12"):
            await self.telegram.send_poll(-10012345, "Q", EndlessOptions())
        self.assertEqual(self.calls, [])
        await self.telegram.send_poll(-10012345, "Q", ["A"] * 12)
        self.assertEqual(len(self.calls[0][1]["options"]), 12)

    async def test_wrong_destination_topic_or_reported_privacy_fail_without_retry(self):
        self.raw["chat"]["id"] = 42
        with self.assertRaisesRegex(bt.ResponseError, "destination"):
            await self.telegram.send_poll(-10012345, "Q", ["A"])
        self.raw["chat"]["id"] = -10012345
        with self.assertRaisesRegex(bt.ResponseError, "topic"):
            await self.telegram.send_poll(-10012345, "Q", ["A"], message_thread_id=10)
        self.raw["poll"]["is_anonymous"] = False
        with self.assertRaisesRegex(bt.ResponseError, "regular poll settings"):
            await self.telegram.send_poll(-10012345, "Q", ["A"])
        del self.raw["poll"]
        with self.assertRaises(bt.ResponseError):
            await self.telegram.send_poll(-10012345, "Q", ["A"])
        self.assertEqual(len(self.calls), 4)

    async def test_special_context_or_malformed_typed_poll_receipt_never_returned(self):
        for key in ("business_connection_id", "guest_query_id", "direct_messages_topic_id"):
            self.raw[key] = "synthetic"
            with self.assertRaisesRegex(bt.ResponseError, "ordinary Telegram context"):
                await self.telegram.send_poll(-10012345, "Q", ["A"])
            del self.raw[key]
        self.raw["chat"]["is_direct_messages"] = True
        with self.assertRaisesRegex(bt.ResponseError, "ordinary Telegram context"):
            await self.telegram.send_poll(-10012345, "Q", ["A"])
        del self.raw["chat"]["is_direct_messages"]
        del self.raw["poll"]["options"]
        with self.assertRaisesRegex(bt.ResponseError, "regular poll settings"):
            await self.telegram.send_poll(-10012345, "Q", ["A"])
        self.assertEqual(len(self.calls), 5)

    async def test_unrelated_question_missing_or_reordered_options_fail_without_retry(self):
        self.echo_poll_text = False
        for question, options in (
            ("other-private-question", ["A", "B"]),
            ("Q", ["A"]),
            ("Q", ["A", "different-private-option"]),
            ("Q", ["B", "A"]),
        ):
            self.raw["poll"]["question"] = question
            self.raw["poll"]["options"] = [{"text": option, "voter_count": 0} for option in options]
            with self.assertRaisesRegex(bt.ResponseError, "requested question and ordered options") as caught:
                await self.telegram.send_poll(-10012345, "Q", ["A", "B"])
            self.assertNotIn("private", str(caught.exception))
        self.assertEqual(len(self.calls), 4)
