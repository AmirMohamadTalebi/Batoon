"""Offline tests for refreshed multi-selections and sparse menu correlation."""

import unittest

import batoon as bt
import httpx
from test_offline_network import block_external_network


class ReplaceMultiSelectItems(unittest.TestCase):
    def test_refresh_reorders_selection_and_only_future_revision_can_toggle(self):
        old = bt.InlineMultiSelect({1: "One", 20: "Two", 3: "Three", 4: "Four"}, namespace="items",
                                   selected=(1, 3), minimum=2, maximum=3, revision=2, columns=1)
        original_snapshot = old.to_dict()
        items = {3: "سه", 20: "دو", 1: "یک", 5: "پنج"}
        refreshed = old.replace_items(items, next_revision=3)
        items.clear()
        self.assertEqual(refreshed.selected, (3, 1))
        self.assertEqual(list(refreshed.labels), [3, 20, 1, 5])
        self.assertEqual(refreshed.revision, 3)
        self.assertTrue(refreshed.ready)
        self.assertEqual(refreshed.to_dict()["minimum"], 2)
        self.assertEqual(refreshed.to_dict()["maximum"], 3)
        self.assertEqual(refreshed.to_dict()["columns"], 1)
        self.assertEqual(old.to_dict(), original_snapshot)
        old_data = old.keyboard().to_dict()["inline_keyboard"][0][0]["callback_data"]
        self.assertEqual(refreshed.toggle(old_data, next_revision=4).reason, "stale")
        fresh_data = refreshed.keyboard().to_dict()["inline_keyboard"][0][0]["callback_data"]
        selected = refreshed.toggle(fresh_data, next_revision=4).menu
        self.assertEqual(selected.selected, (1,))
        self.assertFalse(selected.ready)
        self.assertEqual(bt.InlineMultiSelect.from_dict(refreshed.to_dict()).to_dict(), refreshed.to_dict())

    def test_reject_stale_bad_revision_missing_choice_and_reduced_capacity(self):
        old = bt.InlineMultiSelect({1: "a", 3: "b"}, namespace="items", selected=(1,), revision=4)
        for next_revision, exception in ((True, TypeError), (4, ValueError), (3, ValueError)):
            with self.assertRaises(exception):
                old.replace_items({1: "x", 3: "y"}, next_revision=next_revision)
        for items, exception in (({3: "y", 4: "z"}, ValueError), ({1: "x"}, ValueError),
                                 ({1: "a", True: "y"}, ValueError), ({1: "a", 3: "\ud800"}, ValueError),
                                 ([(1, "a"), (3, "b")], TypeError)):
            with self.assertRaises(exception):
                old.replace_items(items, next_revision=5)
        self.assertEqual(old.selected, (1,))
        self.assertEqual(old.revision, 4)


class SparseMenuBinding(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.enterContext(block_external_network())
        def unexpected(request):
            self.fail("Correlating an inline menu must not send any requests")
        http = httpx.AsyncClient(transport=httpx.MockTransport(unexpected), trust_env=False)
        self.addAsyncCleanup(http.aclose)
        self.bots = tuple(bt.Bot("SYNTHETIC_MENU_TOKEN", platform=p, http_client=http) for p in ("bale", "telegram"))
        self.codec = bt.CallbackRevision("shop", revision=3, minimum=1, maximum=256)

    def callback(self, bot, data, *, actor=4, chat=-2, thread=3):
        return bt.CallbackQuery.from_dict(bot, {
            "id": "synthetic-click", "data": data, "from": {"id": actor, "is_bot": False, "first_name": "Test"},
            "message": {"message_id": 7, "date": 8, "chat": {"id": chat, "type": "group"}, "message_thread_id": thread},
        })

    def test_explicit_sparse_ids_leave_legacy_default_and_reason_order_intact(self):
        for bot in self.bots:
            default = bt.InlineMenuBinding(bot, chat_id=-2, message_id=7, user_id=4, thread_id=3, codec=self.codec)
            sparse = bt.InlineMenuBinding(bot, chat_id=-2, message_id=7, user_id=4, thread_id=3, codec=self.codec,
                                          allowed_values=(5, 91, 200))
            for value in (5, 91, 200):
                self.assertEqual(sparse.decode(self.callback(bot, self.codec.encode(value))).value, value)
            missing = self.codec.encode(8)
            self.assertEqual(default.decode(self.callback(bot, missing)).value, 8)
            self.assertEqual(sparse.decode(self.callback(bot, missing)).reason, "unknown_item")
            self.assertEqual(sparse.decode(self.callback(bot, missing, actor=99)).reason, "wrong_actor")
            self.assertEqual(sparse.decode(self.callback(bot, missing, chat=-5)).reason, "wrong_target")
            self.assertEqual(sparse.decode(self.callback(bot, missing, thread=5)).reason, "wrong_target")
            early = bt.CallbackRevision("shop", revision=2, minimum=1, maximum=256)
            self.assertEqual(sparse.decode(self.callback(bot, early.encode(8))).reason, "stale")
            above = bt.CallbackRevision("shop", revision=3, minimum=1, maximum=300)
            self.assertEqual(sparse.decode(self.callback(bot, above.encode(299))).reason, "out_of_range")

    def test_allowlist_is_exact_bounded_native_and_distinct(self):
        for values, error in (
            ([], TypeError), ((), ValueError), ((1, 1), ValueError),
            ((True,), TypeError), ((257,), ValueError), (tuple(range(257)), ValueError),
        ):
            with self.assertRaises(error):
                bt.InlineMenuBinding(self.bots[0], chat_id=-2, message_id=7, user_id=4,
                                     codec=self.codec, allowed_values=values)
        dense = bt.InlineMenuBinding(self.bots[0], chat_id=-2, message_id=7, user_id=4,
                                     codec=self.codec, allowed_values=tuple(range(1, 257)))
        self.assertEqual(dense.decode(self.callback(self.bots[0], self.codec.encode(256))).value, 256)
