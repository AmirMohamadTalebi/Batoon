import copy
import pickle
import unittest
from unittest.mock import patch

import httpx
import batoon as bt


def raw(data="catalog:2:1", *, chat=-42, mid=8, user=7, topic=3):
    return {"id": "click", "data": data, "from": {"id": user}, "message": {
        "message_id": mid, "chat": {"id": chat}, "message_thread_id": topic, "from": {"id": 7},
    }}


class InlineMultiSelectCallbackTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        def deny(request):
            self.fail("unexpected network in local selection")
        http = httpx.AsyncClient(transport=httpx.MockTransport(deny), trust_env=False)
        self.addAsyncCleanup(http.aclose)
        self.bot = bt.Bot("synthetic-multi", http_client=http)
        self.menu = bt.InlineMultiSelect({1: "one", 5: "five", 9: "nine"}, namespace="catalog", revision=2, maximum=1)
        self.config = {"bot": self.bot, "chat_id": -42, "message_id": 8, "user_id": 7, "thread_id": 3}

    def toggle(self, body, *, menu=None, next_revision=3):
        if menu is None:
            menu = self.menu
        return menu.toggle_callback(bt.CallbackQuery.from_dict(self.bot, body), next_revision=next_revision, **self.config)

    async def test_native_target_actor_before_single_decode_and_old_unchanged(self):
        decode = bt.CallbackRevision.decode
        calls = []
        def observe(codec, data):
            calls.append(data)
            return decode(codec, data)
        with patch.object(bt.CallbackRevision, "decode", observe):
            self.assertEqual(self.toggle(raw(chat=-43)).reason, "wrong_target")
            self.assertEqual(self.toggle(raw(user=8)).reason, "wrong_actor")
            self.assertEqual(calls, [])
            step = self.toggle(raw())
        self.assertEqual(calls, ["catalog:2:1"])
        self.assertTrue(step.ok)
        self.assertEqual(step.menu.selected, (1,))
        self.assertEqual(step.menu.revision, 3)
        self.assertEqual(self.menu.selected, ())
        self.assertEqual(step.menu, self.menu.toggle("catalog:2:1", next_revision=3).menu)
        self.assertEqual(self.toggle(raw("catalog:3:5"), menu=step.menu, next_revision=4).reason, "selection_limit")

    async def test_neutral_failures_and_next_revision_first(self):
        missing = raw()
        del missing["from"]
        for body, reason in ((raw(mid=9), "wrong_target"), (raw(topic=None), "wrong_target"),
                             (raw("catalog:1:100"), "stale"), (raw("catalog:2:100"), "out_of_range"),
                             (raw("catalog:2:4"), "unknown_item"), (raw("PRIVATE"), "malformed"),
                             (missing, "wrong_actor")):
            result = self.toggle(body)
            self.assertEqual(result.reason, reason)
            self.assertIsNone(result.menu)
            self.assertNotIn("PRIVATE", repr(result))
        with patch.object(bt.CallbackRevision, "decode", side_effect=AssertionError("must not decode")):
            with self.assertRaises(ValueError):
                self.toggle(raw(), next_revision=2)
        step = self.toggle(raw())
        self.assertIs(copy.copy(step), step)
        with self.assertRaises(TypeError):
            bt.InlineMultiSelectCallbackStep()
        with self.assertRaises(TypeError):
            pickle.dumps(step)

    async def test_explicit_state_change_only(self):
        state = bt.BoundState(bt.MemoryStateStore(), (-42, 7))
        await state.set("select", data={"revision": 2, "selected": []})
        before = await state.get()
        step = self.toggle(raw())
        self.assertEqual(await state.get(), before)
        self.assertTrue(await state.transition("select", "selected",
            data={"revision": step.menu.revision, "selected": list(step.menu.selected)}))
        self.assertFalse(await state.transition("select", "selected",
            data={"revision": step.menu.revision, "selected": list(step.menu.selected)}))
