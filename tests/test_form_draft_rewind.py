import unittest

import batoon as bt


def schema():
    return bt.FormSchema({
        "category": bt.FormField.choice(("یک", "دو"), persian_letters=True),
        "quantity": bt.FormField.integer(minimum=0, maximum=9),
        "note": bt.FormField.text(trim=True),
    })


class FormDraftRewindTests(unittest.IsolatedAsyncioTestCase):
    async def test_rewind_selected_field_discards_dependent_answers_only_on_new_draft(self):
        plan = schema()
        old = bt.FormDraft(plan, values={"category": "یک", "quantity": 0, "note": "old"})
        rewound = old.rewind("quantity")
        self.assertEqual(rewound.values, {"category": "یک"})
        self.assertEqual(rewound.next_key, "quantity")
        self.assertTrue(old.complete)
        self.assertEqual(old.values, {"category": "یک", "quantity": 0, "note": "old"})
        changed = rewound.submit("۲").draft.submit(" new ").draft
        self.assertEqual(changed.values, {"category": "یک", "quantity": 2, "note": "new"})
        self.assertEqual(old.rewind("category").values, {})
        self.assertEqual(old.rewind("category").next_key, "category")
        self.assertEqual(old.rewind("note").values, {"category": "یک", "quantity": 0})
        state = bt.BoundState(bt.MemoryStateStore(), (42, 8))
        await state.set("review", data={"form": old.values})
        self.assertEqual((await state.get()).data["form"], old.values)
        self.assertTrue(await state.transition("review", "collect", data={"form": rewound.values}))
        self.assertFalse(await state.transition("review", "collect", data={"form": rewound.values}))

    async def test_rewind_requires_already_filled_exact_key(self):
        class CustomText(str):
            pass

        partial = bt.FormDraft(schema(), values={"category": "یک"})
        for key in ("quantity", "note", "PRIVATE", "Category", " ", "PRIVATE\ud800"):
            with self.assertRaises(ValueError) as caught:
                partial.rewind(key)
            self.assertNotIn("PRIVATE", str(caught.exception))
        for key in (False, None, CustomText("category")):
            with self.assertRaises(TypeError):
                partial.rewind(key)
        with self.assertRaises(ValueError):
            bt.FormDraft(schema()).rewind("category")

    async def test_rewind_refunds_aggregate_budget(self):
        plan = bt.FormSchema({str(i): bt.FormField.text() for i in range(8)})
        draft = bt.FormDraft(plan)
        for _ in range(7):
            draft = draft.submit("😀"*4096).draft
        self.assertEqual(draft.submit("😀"*4096).reason, "draft_too_large")
        rewound = draft.rewind("6")
        self.assertEqual(len(rewound.values), 6)
        replacement = rewound.submit("short").draft
        complete = replacement.submit("😀"*4096).draft
        self.assertTrue(complete.complete)
        self.assertEqual(len(draft.values), 7)
        self.assertEqual(draft.values["6"], "😀"*4096)
