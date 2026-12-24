import copy
import pickle
import unittest
from dataclasses import FrozenInstanceError

import batoon as bt


def schema():
    return bt.FormSchema({
        "category": bt.FormField.choice(("یک", "دو"), persian_letters=True),
        "quantity": bt.FormField.integer(minimum=0, maximum=9),
        "date": bt.FormField.iso_date(),
        "price": bt.FormField.fixed_decimal(scale=2, minimum="0", maximum="10"),
        "note": bt.FormField.text(trim=True),
    })


class FormDraftTests(unittest.IsolatedAsyncioTestCase):
    async def test_step_by_step_and_canonical_results(self):
        plan = schema()
        draft = bt.FormDraft(plan)
        failed = draft.submit("PRIVATE")
        self.assertFalse(failed.ok)
        self.assertIsNone(failed.draft)
        self.assertEqual((failed.reason, failed.field_reason, failed.key), ("invalid_input", "not_a_choice", "category"))
        self.assertNotIn("PRIVATE", repr(failed))
        self.assertEqual(draft.values, {})
        expected = {}
        for key, raw, canonical in (
            ("category", "يك", "یک"), ("quantity", "۰", 0), ("date", "۲۰۲۶-۱۲-۲۴", "2026-12-24"),
            ("price", "۱.۲", "1.20"), ("note", " note ", "note"),
        ):
            self.assertEqual(draft.next_key, key)
            step = draft.submit(raw)
            self.assertTrue(step.ok)
            self.assertIsNone(step.reason)
            self.assertIsNone(step.field_reason)
            self.assertEqual(step.key, key)
            self.assertEqual(draft.values, expected)
            expected[key] = canonical
            draft = step.draft
            self.assertEqual(draft.values, expected)
        self.assertTrue(draft.complete)
        self.assertIsNone(draft.next_key)
        self.assertEqual(draft.submit("extra").reason, "complete")
        self.assertIsNone(draft.submit("extra").draft)
        self.assertEqual(list(draft.values), list(expected))
        draft.values.clear()
        self.assertEqual(bt.FormDraft(plan, values=expected).values, expected)

    async def test_restore_canonical_configured_prefix_and_immutability(self):
        plan = schema()
        supplied = {"quantity": 0, "category": "یک"}
        draft = bt.FormDraft(plan, values=supplied)
        self.assertEqual(list(draft.values), ["category", "quantity"])
        supplied.clear()
        object.__setattr__(plan, "_fields", ())
        self.assertEqual(draft.next_key, "date")
        for invalid in (
            {"quantity": 0}, {"category": "یک", "date": "2026-12-24"}, {"unknown": "PRIVATE"},
            {"category": "يك"}, {"category": "یک", "quantity": "0"},
            {"category": "یک", "quantity": 10**65},
            {"category": "یک", "quantity": 0, "date": "۲۰۲۶-۱۲-۲۴"},
            {"category": "یک", "quantity": 0, "date": "2026-12-24", "price": "1.2"},
            {"category": "یک", "quantity": 0, "date": "2026-12-24", "price": "1.20", "note": " padded "},
        ):
            with self.assertRaises(ValueError) as caught:
                bt.FormDraft(schema(), values=invalid)
            self.assertNotIn("PRIVATE", str(caught.exception))

        class CustomDict(dict):
            pass

        for invalid in (CustomDict(), [], {"category": "یک", "quantity": False}, {1: "x"}, {"category": None}):
            with self.assertRaises(TypeError):
                bt.FormDraft(schema(), values=invalid)
        with self.assertRaises(FrozenInstanceError):
            draft._values = ()
        with self.assertRaises(TypeError):
            draft.__init__(schema())
        step = draft.submit("2026-12-24")
        with self.assertRaises(TypeError):
            bt.FormDraftStep()
        with self.assertRaises(TypeError):
            step.__init__()
        for result in (draft, step):
            self.assertIs(copy.copy(result), result)
            self.assertIs(copy.deepcopy(result), result)
            with self.assertRaises(TypeError):
                pickle.dumps(result)

    async def test_aggregate_bound_and_explicit_state_progress(self):
        plan = bt.FormSchema({f"field{i}": bt.FormField.text() for i in range(8)})
        draft = bt.FormDraft(plan)
        for _ in range(7):
            step = draft.submit("😀"*4096)
            self.assertTrue(step.ok)
            draft = step.draft
        step = draft.submit("😀"*4096)
        self.assertEqual((step.reason, step.draft), ("draft_too_large", None))
        self.assertEqual(len(draft.values), 7)
        with self.assertRaises(ValueError):
            bt.FormDraft(plan, values={f"field{i}": "😀"*4096 for i in range(8)})

        state = bt.BoundState(bt.MemoryStateStore(), (42, 8))
        first = bt.FormDraft(schema()).submit("یک").draft
        await state.set("collect", data={"form": first.values})
        record = await state.get()
        restored = bt.FormDraft(schema(), values=record.data["form"])
        result = restored.submit("۰")
        self.assertTrue(result.ok)
        self.assertEqual(await state.get(), record)
        self.assertTrue(await state.transition("collect", "review", data={"form": result.draft.values}))
        self.assertFalse(await state.transition("collect", "review", data={"form": result.draft.values}))
