import json
import unittest

import batoon as bt


def snapshot():
    return {"schema_version": 1, "options": [["help", "یک"], ["cancel", "لغو"], ["next", "ادامه"]],
            "columns": 2, "trim": True, "persian_letters": True}


class ReplyChoiceSnapshotTests(unittest.IsolatedAsyncioTestCase):
    async def test_roundtrip_order_matching_settings_and_detachment(self):
        locale = bt.LocaleCatalog({"fa": {"help": "یک", "cancel": "لغو", "next": "ادامه"},
                                   "en": {"help": "One", "cancel": "Cancel", "next": "Next"}}, default="fa")
        menu = bt.ReplyChoiceMenu.from_catalog(locale, ["help", "cancel", "next"], language_code="fa",
                                              columns=2, trim=True, persian_letters=True)
        wire = menu.to_dict()
        self.assertEqual(wire, snapshot())
        restored = bt.ReplyChoiceMenu.from_dict(json.loads(json.dumps(wire)))
        self.assertEqual(restored, menu)
        self.assertEqual(restored.keyboard().to_dict(), {"keyboard": [["یک", "لغو"], ["ادامه"]]})
        self.assertEqual(restored.parse(" يك ").value, "help")
        self.assertEqual(restored.parse("One").reason, "not_a_choice")
        wire["options"][0][1] = "changed"
        wire["options"].clear()
        wire["trim"] = False
        self.assertEqual(restored.to_dict(), snapshot())
        other = restored.to_dict()
        other["options"][1][0] = "changed"
        self.assertEqual(restored.labels, {"help": "یک", "cancel": "لغو", "next": "ادامه"})
        strict = bt.ReplyChoiceMenu.from_dict({**snapshot(), "trim": False, "persian_letters": False})
        self.assertEqual(strict.parse(" يك ").reason, "not_a_choice")
        self.assertFalse(strict.to_dict()["trim"])
        self.assertFalse(strict.to_dict()["persian_letters"])

    async def test_saved_local_options_and_subclass_self(self):
        class CustomMenu(bt.ReplyChoiceMenu):
            pass
        state = bt.BoundState(bt.MemoryStateStore(), (-42, 7))
        menu = CustomMenu.from_dict(snapshot())
        self.assertIsInstance(menu, CustomMenu)
        await state.set("choose", data={"displayed_menu": menu.to_dict()})
        record = await state.get()
        restored = bt.ReplyChoiceMenu.from_dict(record.data["displayed_menu"])
        result = restored.parse(" يك ")
        self.assertEqual(result.value, "help")
        self.assertTrue(await state.transition("choose", "selected", data={"action": result.value}))
        self.assertEqual(await state.get(), bt.ConversationState("selected", {"action": "help"}))

    async def test_closed_shape_version_types_collision_and_bounds(self):
        class CustomDict(dict):
            pass

        class CustomList(list):
            pass

        for invalid in (None, [], CustomDict(snapshot()), {**snapshot(), "schema_version": True},
                        {**snapshot(), "columns": True}, {**snapshot(), "trim": 1},
                        {**snapshot(), "persian_letters": "yes"}, {**snapshot(), "options": ()},
                        {**snapshot(), "options": CustomList(snapshot()["options"])},
                        {**snapshot(), "options": [("a", "x")]}, {**snapshot(), "options": [[1, "x"]]},
                        {**snapshot(), "options": [["a", None]]}):
            with self.assertRaises(TypeError):
                bt.ReplyChoiceMenu.from_dict(invalid)
        for invalid in ({}, {**snapshot(), "unknown": "PRIVATE"}, {**snapshot(), "schema_version": 2},
                        {**snapshot(), "columns": 0}, {**snapshot(), "options": []},
                        {**snapshot(), "options": [["a"]]}, {**snapshot(), "options": [["a", "x", "y"]]},
                        {**snapshot(), "options": [["a", "x"], ["a", "y"]]},
                        {**snapshot(), "options": [["a", "یک"], ["b", "يك"]]},
                        {**snapshot(), "options": [["a", " trimmed "]]},
                        {**snapshot(), "options": [["a", "PRIVATE\ud800"]]},
                        {**snapshot(), "options": [[str(i), str(i)] for i in range(65)]},
                        {**snapshot(), "options": [[str(i), "😀"*4095+chr(65+i)] for i in range(33)]}):
            with self.assertRaises(ValueError) as caught:
                bt.ReplyChoiceMenu.from_dict(invalid)
            self.assertNotIn("PRIVATE", str(caught.exception))
