"""Deferred, mock-only checks of reported Telegram poll snapshots."""
from dataclasses import FrozenInstanceError
from itertools import islice
import unittest
from unittest.mock import patch

import httpx
import batoon as bt


def poll_payload(**extra):
    return {"id": "SYNTHETIC_POLL", "question": "Synthetic question?", "options": [
        {"text": "First", "voter_count": 0, "persistent_id": "FIRST"},
        {"text": "Second", "voter_count": 4, "persistent_id": "SECOND"},
    ], "total_voter_count": 2, "is_closed": True, "is_anonymous": False, "type": "quiz", **extra}


class TelegramPollTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        client = httpx.AsyncClient(transport=httpx.MockTransport(
            lambda request: self.fail("poll inspection must not send requests")
        ), trust_env=False)
        self.addAsyncCleanup(client.aclose)
        self.telegram = bt.Bot("10:TG_SYNTHETIC", http_client=client, platform="telegram")
        self.bale = bt.Bot("BALE_SYNTHETIC", http_client=client)

    def message(self, bot, **extra):
        return bt.Message.from_dict(bot, {"message_id": 7, "chat": {"id": 42}, **extra})

    async def test_reported_quiz_snapshot_detached_and_private(self):
        raw = poll_payload(correct_option_ids=[1, 0], other_field="unmodeled")
        message = self.message(self.telegram, poll=raw)
        report = message.poll
        self.assertEqual(report, bt.Poll("SYNTHETIC_POLL", "Synthetic question?", (
            bt.PollOption("First", 0, persistent_id="FIRST"),
            bt.PollOption("Second", 4, persistent_id="SECOND"),
        ), 2, True, False, "quiz", correct_option_ids=(1, 0)))
        self.assertTrue(bt.filters.poll.matches(message))
        self.assertEqual(repr(report), "Poll()")
        self.assertEqual(repr(report.options[0]), "PollOption()")
        self.assertIs(message.raw["poll"], raw)
        raw["options"][0]["text"] = "Changed"
        raw["correct_option_ids"].append(99)
        self.assertEqual(report.options[0].text, "First")
        self.assertEqual(report.correct_option_ids, (1, 0))
        self.assertIsNone(message.poll.correct_option_ids)
        with self.assertRaises(FrozenInstanceError):
            report.is_closed = False
        with self.assertRaises(FrozenInstanceError):
            report.options[0].voter_count = 1

    async def test_malformed_required_fields_and_options_reject_snapshot(self):
        cases = {"id": (True, "", "\ud800"), "question": ("", "x"*301, "\ud800"),
                 "options": ([], (), [None], ["option"], [{"text": "x", "voter_count": True}],
                             [{"text": "x"*101, "voter_count": 1}], [{"text": "\ud800", "voter_count": 1}],
                             [{"text": "x", "voter_count": 1}]*129),
                 "total_voter_count": (True, -1, 1.0, 2**63), "is_closed": (1, None),
                 "is_anonymous": ("false", 0), "type": (True, "other")}
        for field, values in cases.items():
            for value in values:
                raw = poll_payload(**{field: value})
                message = self.message(self.telegram, poll=raw)
                self.assertIsNone(message.poll)
                self.assertFalse(bt.filters.poll.matches(message))
                self.assertIs(message.raw["poll"], raw)

    async def test_optional_correct_indices_are_not_inferred(self):
        for extra in ({}, {"correct_option_id": 1}, {"correct_option_ids": [1, 1]},
                      {"correct_option_ids": []}, {"correct_option_ids": [True]},
                      {"correct_option_ids": [2]}, {"correct_option_ids": [-1]},
                      {"correct_option_ids": [0], "type": "regular"}):
            report = self.message(self.telegram, poll=poll_payload(**extra)).poll
            self.assertIsNotNone(report)
            self.assertIsNone(report.correct_option_ids)
        optional = poll_payload(options=[{"text": "A", "voter_count": 0},
                                         {"text": "B", "voter_count": 0, "persistent_id": 4}])
        self.assertEqual(tuple(option.persistent_id for option in self.message(self.telegram, poll=optional).poll.options),
                         (None, None))
        self.assertIsNone(self.message(self.bale, poll=poll_payload()).poll)
        self.assertFalse(bt.filters.poll.matches(self.message(self.bale, poll=poll_payload())))

    async def test_bounded_snapshot_rechecks_growth_and_preserves_human_text(self):
        raw = poll_payload(question="  Question / title\nline two  ", options=[
            {"text": "  First /\nsecond  ", "voter_count": 0},
        ] * 128, correct_option_ids=[0])
        message = self.message(self.telegram, poll=raw)
        self.assertEqual(len(message.poll.options), 128)
        self.assertEqual(message.poll.question, raw["question"])
        self.assertEqual(message.poll.options[0].text, raw["options"][0]["text"])

        def grow_options(values, limit):
            if values is raw["options"]:
                values.append({"text": "Added", "voter_count": 0})
            return islice(values, limit)

        with patch("batoon.models.islice", side_effect=grow_options):
            self.assertIsNone(message.poll)
        raw["options"].pop()

        def grow_indices(values, limit):
            if values is raw["correct_option_ids"]:
                values.extend(range(129))
            return islice(values, limit)

        with patch("batoon.models.islice", side_effect=grow_indices):
            report = message.poll
            self.assertIsNotNone(report)
            self.assertIsNone(report.correct_option_ids)

    async def test_hostile_mapping_keys_do_not_trigger_lookup(self):
        class HostileKey:
            def __hash__(self):
                return hash("text")

            def __eq__(self, other):
                raise AssertionError("custom key compared")

        raw = {"poll": poll_payload(options=[{HostileKey(): "First", "voter_count": 0}])}
        message = bt.Message(7, bt.Chat(42), None, raw, self.telegram)
        self.assertIsNone(message.poll)
        self.assertFalse(bt.filters.poll.matches(message))
