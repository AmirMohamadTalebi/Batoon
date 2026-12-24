import unittest
from unittest.mock import AsyncMock
import batoon as bt


class MessageRevisionObserveTests(unittest.TestCase):
    def setUp(self):
        self.bot=AsyncMock(spec=bt.Bot)

    def message(self, mid=71, chat=82, **fields):
        return bt.Message.from_dict(self.bot,{"message_id":mid,"chat":{"id":chat},**fields})

    def check(self, observation, status, changed=()):
        self.assertEqual((observation.status,observation.changed_fields),(status,changed))

    def test_first_observation_changed_unchanged_and_revert(self):
        tracker=bt.MessageRevisionTracker()
        original=self.message(text="original",caption="old")
        changed=self.message(text="changed",caption="new",edit_date=2)
        self.check(tracker.observe(original),"unknown")
        self.check(tracker.compare(original),"unchanged")
        self.check(tracker.observe(changed),"changed",("text","caption"))
        self.check(tracker.observe(changed),"unchanged")
        self.check(tracker.compare(original),"changed",("text","caption"))
        self.check(tracker.compare(changed),"unchanged")
        self.check(tracker.observe(original),"changed",("text","caption"))
        self.check(tracker.compare(original),"unchanged")
        self.assertEqual(self.bot.mock_calls,[])

    def test_absence_empty_and_compare_does_not_accept(self):
        tracker=bt.MessageRevisionTracker()
        absent=self.message()
        empty=self.message(text="",caption="")
        self.check(tracker.observe(absent),"unknown")
        self.check(tracker.compare(empty),"changed",("text","caption"))
        self.check(tracker.compare(absent),"unchanged")
        self.check(tracker.observe(empty),"changed",("text","caption"))
        self.check(tracker.observe(self.message(text="",caption=None)),"changed",("caption",))

    def test_capacity_invalid_and_replacement_do_not_evict(self):
        tracker=bt.MessageRevisionTracker(max_messages=1)
        first=self.message(text="first")
        other=self.message(mid=72,text="other")
        self.check(tracker.observe(first),"unknown")
        with self.assertRaises(BufferError):
            tracker.observe(other)
        self.check(tracker.compare(other),"unknown")
        invalid=self.message(text="PRIVATE\ud800")
        with self.assertRaises(ValueError) as caught:
            tracker.observe(invalid)
        self.assertNotIn("PRIVATE",str(caught.exception))
        self.check(tracker.compare(first),"unchanged")
        self.check(tracker.observe(self.message(text="new")),"changed",("text",))
        self.check(tracker.compare(first),"changed",("text",))
        self.assertTrue(tracker.forget(chat_id=82,message_id=71))
        self.check(tracker.observe(other),"unknown")
        self.assertEqual(tracker.clear(),1)

    def test_snapshot_once_and_old_private_snapshot_seam(self):
        class Counting(bt.MessageRevisionTracker):
            calls=0
            def _snapshot(self,message):
                type(self).calls+=1
                return super()._snapshot(message)
        tracker=Counting()
        message=self.message(text="sample")
        self.check(tracker.observe(message),"unknown")
        self.assertEqual(Counting.calls,1)
        self.check(tracker.observe(message),"unchanged")
        self.assertEqual(Counting.calls,2)
        self.check(tracker.compare(message),"unchanged")
        self.assertEqual(Counting.calls,3)
        tracker.remember(message)
        self.assertEqual(Counting.calls,4)
