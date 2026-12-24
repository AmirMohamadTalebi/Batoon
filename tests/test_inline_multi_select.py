import copy
import pickle
import unittest
from dataclasses import FrozenInstanceError

import batoon as bt


class InlineMultiSelectTests(unittest.IsolatedAsyncioTestCase):
    async def test_canonical_selection_toggle_revision_and_ready(self):
        items = {5: "پنج", 1: "یک", 9: "نه"}
        menu = bt.InlineMultiSelect(items, namespace="choose", revision=2, selected=(9, 5), minimum=1, maximum=2)
        self.assertEqual(menu.selected, (5, 9))
        self.assertTrue(menu.ready)
        self.assertEqual(menu.keyboard().to_dict(), {"inline_keyboard": [
            [{"text": "✓ پنج", "callback_data": "choose:2:5"}, {"text": "○ یک", "callback_data": "choose:2:1"}],
            [{"text": "✓ نه", "callback_data": "choose:2:9"}],
        ]})
        limited = menu.toggle("choose:2:1", next_revision=3)
        self.assertEqual((limited.reason, limited.menu), ("selection_limit", None))
        step = menu.toggle("choose:2:5", next_revision=3)
        self.assertTrue(step.ok)
        self.assertEqual(step.menu.selected, (9,))
        self.assertEqual(step.menu.revision, 3)
        self.assertEqual(menu.selected, (5, 9))
        self.assertEqual(step.menu.toggle("choose:2:1", next_revision=4).reason, "stale")
        updated = step.menu.toggle("choose:3:1", next_revision=4).menu
        self.assertEqual(updated.selected, (1, 9))
        empty = bt.InlineMultiSelect(items, namespace="choose", revision=2, minimum=1)
        self.assertFalse(empty.ready)
        self.assertTrue(empty.toggle("choose:2:1", next_revision=3).menu.ready)

    async def test_decode_rejections_next_revision_validation_and_budget(self):
        menu = bt.InlineMultiSelect({5: "پنج", 1: "یک", 9: "نه"}, namespace="choose", revision=2)
        for data, reason in ((None, "malformed"), ("PRIVATE", "malformed"), ("choose:02:1", "malformed"),
                             ("choose:1:100", "stale"), ("choose:2:100", "out_of_range"),
                             ("choose:2:4", "unknown_item")):
            step = menu.toggle(data, next_revision=3)
            self.assertEqual(step.reason, reason)
            self.assertIsNone(step.menu)
            self.assertNotIn("PRIVATE", repr(step))
        for rev in (2, 1, 2**63, True):
            with self.assertRaises((ValueError, TypeError)):
                menu.toggle("choose:2:1", next_revision=rev)
        tight = bt.InlineMultiSelect({1: "a"}, namespace="x"*60, revision=1)
        with self.assertRaises(ValueError):
            tight.toggle("x"*60 + ":1:1", next_revision=10)
        self.assertEqual(tight.revision, 1)
        self.assertEqual(tight.selected, ())

    async def test_strict_bounds_fresh_values_and_factory_only_results(self):
        class CustomText(str):
            pass
        for items, options in (
            ({True: "x"}, {}), ({1: CustomText("x")}, {}), ({1: "x"}, {"selected": [1]}),
            ({1: "x"}, {"minimum": True}), ({}, {}), ({2**63: "x"}, {}),
            ({1: " "}, {}), ({1: "x"*4095}, {}), ({1: "PRIVATE\ud800"}, {}),
            ({i: "x" for i in range(65)}, {}), ({i: "😀"*4094 for i in range(33)}, {}),
            ({1: "x"}, {"selected": (2,)}), ({1: "x", 2: "y"}, {"selected": (1, 1)}),
            ({1: "x"}, {"minimum": 1, "maximum": 0}),
        ):
            with self.assertRaises((TypeError, ValueError)) as caught:
                bt.InlineMultiSelect(items, namespace="choose", revision=1, **options)
            self.assertNotIn("PRIVATE", str(caught.exception))
        labels = {1: "PRIVATE"}
        menu = bt.InlineMultiSelect(labels, namespace="choose", revision=2)
        labels.clear()
        menu.labels.clear()
        keyboard = menu.keyboard()
        keyboard.row(bt.InlineButton.disabled("more"))
        self.assertEqual(menu.labels, {1: "PRIVATE"})
        self.assertNotIn("PRIVATE", repr(menu))
        self.assertEqual(len(menu.keyboard().to_dict()["inline_keyboard"]), 1)
        step = menu.toggle("choose:2:1", next_revision=3)
        self.assertIs(copy.copy(menu), menu)
        self.assertIs(copy.deepcopy(step), step)
        with self.assertRaises(FrozenInstanceError):
            menu._selected = ()
        with self.assertRaises(TypeError):
            menu.__init__({}, namespace="x", revision=0)
        with self.assertRaises(TypeError):
            bt.InlineMultiSelectStep()
        with self.assertRaises(TypeError):
            pickle.dumps(menu)

    async def test_exact_render_budget_and_explicit_state_no_storage_effect(self):
        items = {i: "😀"*4094 for i in range(32)}
        with self.assertRaises(ValueError):
            bt.InlineMultiSelect(items, namespace="x", revision=9)
        items[0] = "😀"*4080+"aa"
        menu = bt.InlineMultiSelect(items, namespace="x", revision=9)
        total = sum(len(button["text"].encode("utf-8"))+len(button["callback_data"].encode("utf-8"))
                    for row in menu.keyboard().to_dict()["inline_keyboard"] for button in row)
        self.assertEqual(total, 512*1024)
        with self.assertRaises(ValueError):
            menu.toggle("x:9:0", next_revision=10)
        self.assertEqual(menu.revision, 9)
        self.assertEqual(menu.selected, ())

        items = {5: "پنج", 9: "نه"}
        menu = bt.InlineMultiSelect(items, namespace="choose", revision=2)
        state = bt.BoundState(bt.MemoryStateStore(), (42, 7))
        await state.set("choose", data={"revision": menu.revision, "selected": list(menu.selected)})
        before = await state.get()
        step = menu.toggle("choose:2:5", next_revision=3)
        self.assertEqual(await state.get(), before)
        self.assertTrue(await state.transition("choose", "selected",
            data={"revision": step.menu.revision, "selected": list(step.menu.selected)}))
        current = await state.get()
        restored = bt.InlineMultiSelect(items, namespace="choose", revision=current.data["revision"],
                                       selected=tuple(current.data["selected"]))
        self.assertEqual(restored.selected, (5,))
        self.assertEqual(restored.toggle("choose:2:5", next_revision=4).reason, "stale")
