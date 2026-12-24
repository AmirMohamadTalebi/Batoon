import json
import unittest

import batoon as bt


def snapshot():
    return {"schema_version": 1, "items": [[9, "نه"], [-1, "منفی"], [5, "پنج"]],
            "selected": [9, 5], "namespace": "choose", "revision": 7,
            "minimum": 1, "maximum": 2, "columns": 2}


class InlineMultiSelectSnapshotTests(unittest.IsolatedAsyncioTestCase):
    async def test_roundtrip_order_revision_and_detachment(self):
        wire = snapshot()
        menu = bt.InlineMultiSelect.from_dict(wire)
        restored = bt.InlineMultiSelect.from_dict(json.loads(json.dumps(menu.to_dict())))
        self.assertEqual(restored, menu)
        self.assertEqual(restored.keyboard().to_dict(), menu.keyboard().to_dict())
        self.assertEqual(restored.to_dict(), snapshot())
        wire["items"][0][1] = "changed"
        wire["selected"].clear()
        output = restored.to_dict()
        output["items"].clear()
        output["selected"].clear()
        self.assertEqual(restored.to_dict(), snapshot())
        self.assertEqual(restored.toggle("choose:6:9", next_revision=8).reason, "stale")
        self.assertEqual(restored.toggle("choose:7:-1", next_revision=8).reason, "selection_limit")
        updated = restored.toggle("choose:7:9", next_revision=8).menu
        self.assertEqual(updated.selected, (5,))
        self.assertEqual(restored.selected, (9, 5))

    async def test_subclass_restore_and_explicit_state_progress(self):
        class CustomMenu(bt.InlineMultiSelect):
            pass
        menu = CustomMenu.from_dict(snapshot())
        self.assertIsInstance(menu, CustomMenu)
        state = bt.BoundState(bt.MemoryStateStore(), (42, 7))
        await state.set("choose", data={"menu": menu.to_dict()})
        before = await state.get()
        restored = bt.InlineMultiSelect.from_dict(before.data["menu"])
        step = restored.toggle("choose:7:9", next_revision=8)
        self.assertEqual(await state.get(), before)
        self.assertTrue(await state.transition("choose", "selected", data={"menu": step.menu.to_dict()}))
        self.assertFalse(await state.transition("choose", "selected", data={"menu": step.menu.to_dict()}))
        result = bt.InlineMultiSelect.from_dict((await state.get()).data["menu"])
        self.assertEqual(result.selected, (5,))
        self.assertEqual(result.revision, 8)

    async def test_closed_shape_strict_types_duplicate_and_budget(self):
        class CustomDict(dict):
            pass
        class CustomList(list):
            pass
        for invalid in (
            None, [], CustomDict(snapshot()), {**snapshot(), "schema_version": True},
            {**snapshot(), "revision": True}, {**snapshot(), "minimum": True}, {**snapshot(), "maximum": None},
            {**snapshot(), "columns": False}, {**snapshot(), "namespace": 1},
            {**snapshot(), "items": tuple(snapshot()["items"])},
            {**snapshot(), "selected": tuple(snapshot()["selected"])},
            {**snapshot(), "items": CustomList(snapshot()["items"])},
            {**snapshot(), "items": [(1, "x")]}, {**snapshot(), "items": [[True, "x"]]},
            {**snapshot(), "items": [[1, None]]}, {**snapshot(), "selected": [True]},
        ):
            with self.assertRaises(TypeError):
                bt.InlineMultiSelect.from_dict(invalid)
        for invalid in (
            {}, {**snapshot(), "unknown": "PRIVATE"}, {**snapshot(), "schema_version": 2},
            {**snapshot(), "revision": -1}, {**snapshot(), "columns": 5}, {**snapshot(), "items": []},
            {**snapshot(), "items": [[9]]}, {**snapshot(), "items": [[9, "a"], [9, "b"]]},
            {**snapshot(), "selected": [9, 9]}, {**snapshot(), "selected": [4]},
            {**snapshot(), "items": [[9, "PRIVATE\ud800"], [5, "other"]]},
            {**snapshot(), "items": [[i,"x"] for i in range(65)]},
            {**snapshot(), "items": [[i,"😀"*4094] for i in range(32)], "selected": [], "minimum": 0}
        ):
            with self.assertRaises(ValueError) as caught:
                bt.InlineMultiSelect.from_dict(invalid)
            self.assertNotIn("PRIVATE", str(caught.exception))
