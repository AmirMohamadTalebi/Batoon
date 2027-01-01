"""Pure arithmetic over ordinary synthetic reported poll models."""
from dataclasses import FrozenInstanceError, replace
import unittest

import batoon as bt
from test_offline_network import block_external_network


def payload(counts=(3, 3, 1), total=4):
    return {
        "id": "SYNTHETIC_POLL", "question": "درس بعدی؟",
        "options": [{"text": f"گزینه {i}", "voter_count": count} for i, count in enumerate(counts)],
        "total_voter_count": total, "is_closed": True, "is_anonymous": True,
        "type": "quiz", "correct_option_ids": [2],
    }


class PollTallyTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(block_external_network())

    async def test_native_message_and_standalone_poll_same_count_only_tally(self):
        scene = bt.OfflineBotScenario(platform="telegram")
        raw = payload()
        async with scene.bot() as bot:
            message = bt.Message.from_dict(bot, {"message_id": 2, "chat": {"id": 42}, "poll": raw})
            update = bt.App(bot).parse_update({"update_id": 1, "poll": raw})
            poll = message.poll
            other = update.telegram_poll()
            self.assertIsInstance(poll, bt.Poll)
            self.assertIsInstance(other, bt.Poll)
            tally = poll.reported_tally()
            self.assertEqual(other.reported_tally(), tally)
            self.assertEqual(tally.reported_option_counts, (3, 3, 1))
            self.assertEqual(tally.reported_total_voter_count, 4)
            self.assertEqual(tally.reported_selection_count, 7)
            self.assertEqual(tally.leading_option_indices, (0, 1))
            self.assertEqual(poll.correct_option_ids, (2,))
            self.assertEqual(repr(tally), "PollTally()")
            raw["options"][0]["voter_count"] = 99
            self.assertEqual(tally.reported_option_counts, (3, 3, 1))
            self.assertEqual(poll.reported_tally(), tally)
            with self.assertRaises(FrozenInstanceError):
                tally.reported_selection_count = 1
        self.assertEqual(scene.matched_count, 0)

    def test_positive_ties_original_indices_and_zero_unknown(self):
        for counts, total, leader in (
            ((0, 0), 8, ()), ((0, 1, 2, 2), 3, (2, 3)), ((5, 0, 1, 5), 8, (0, 3)),
            ((1,), 0, (0,)), ((0,), 0, ()),
        ):
            poll = bt.Poll("synthetic", "question", tuple(bt.PollOption("choice", count) for count in counts),
                           total, False, False, "regular")
            tally = poll.reported_tally()
            self.assertEqual(tally.reported_option_counts, counts)
            self.assertEqual(tally.reported_total_voter_count, total)
            self.assertEqual(tally.reported_selection_count, sum(counts))
            self.assertEqual(tally.leading_option_indices, leader)

    def test_exact_arithmetic_and_native_bounds(self):
        largest = 2**63 - 1
        option = bt.PollOption("synthetic", largest)
        poll = bt.Poll("synthetic", "question", (option,) * 128, largest, True, True, "regular")
        tally = poll.reported_tally()
        self.assertEqual(tally.reported_selection_count, 128 * largest)
        self.assertEqual(tally.leading_option_indices, tuple(range(128)))
        for candidate in (replace(poll, options=()), replace(poll, options=(option,) * 129),
                          replace(poll, total_voter_count=-1), replace(poll, total_voter_count=2**63),
                          replace(poll, options=(bt.PollOption("x", -1),)),
                          replace(poll, options=(bt.PollOption("x", 2**63),))):
            with self.assertRaises(ValueError):
                candidate.reported_tally()
        for candidate in (replace(poll, options=[option]), replace(poll, options=(None,)),
                          replace(poll, total_voter_count=True),
                          replace(poll, options=(bt.PollOption("x", False),))):
            with self.assertRaises(TypeError):
                candidate.reported_tally()
