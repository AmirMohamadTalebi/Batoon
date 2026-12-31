import asyncio
import copy
import pickle
import unittest
from unittest.mock import patch

import httpx
from test_offline_network import block_external_network

import batoon as bt


def schema():
    return bt.FormSchema({
        "category": bt.FormField.choice(("یک", "دو"), persian_letters=True),
        "quantity": bt.FormField.integer(minimum=1, maximum=10),
        "date": bt.FormField.iso_date(),
        "price": bt.FormField.fixed_decimal(scale=2, minimum="0", maximum="10"),
        "note": bt.FormField.text(trim=True),
    })


class FormDraftSubmitManyTests(unittest.TestCase):
    def test_atomic_submissions_normalize_in_schema_order_and_preserve_prefix(self):
        initial = bt.FormDraft(schema()).submit("يك").draft
        self.assertIsNotNone(initial)
        answers = {"price": "۱.۲", "date": "۲۰۲۷-۰۱-۰۲", "quantity": "۲"}
        step = initial.submit_many(answers)
        self.assertTrue(step.ok)
        self.assertIsNone(step.key)
        self.assertIsNone(step.field_reason)
        answers.clear()
        self.assertEqual(initial.values, {"category": "یک"})
        self.assertEqual(step.draft.values, {
            "category": "یک", "quantity": 2, "date": "2027-01-02", "price": "1.20",
        })
        self.assertEqual(list(step.draft.values), ["category", "quantity", "date", "price"])
        self.assertEqual(step.draft.next_key, "note")
        done = step.draft.submit_many({"note": " done "})
        self.assertTrue(done.ok)
        self.assertTrue(done.draft.complete)
        self.assertEqual(done.draft.values["note"], "done")
        self.assertEqual(done.draft.submit_many({"extra": "x"}).reason, "complete")
        self.assertIsNone(done.draft.submit_many({"extra": "x"}).draft)
        detached_values = done.draft.values
        detached_values.clear()
        self.assertEqual(done.draft.values["quantity"], 2)

    def test_rejected_answers_return_first_schema_order_failure_and_no_draft(self):
        draft = bt.FormDraft(schema()).submit("یک").draft
        first = draft.submit_many({"date": "bad date", "quantity": "SECRET"})
        self.assertEqual((first.key, first.reason, first.field_reason, first.draft),
                         ("quantity", "invalid_input", "invalid_integer", None))
        self.assertNotIn("SECRET", repr(first))
        second = draft.submit_many({"quantity": "2", "date": "bad date"})
        self.assertEqual((second.key, second.reason, second.draft), ("date", "invalid_input", None))
        self.assertEqual(draft.values, {"category": "یک"})
        self.assertEqual(draft.next_key, "quantity")

    def test_invalid_shapes_are_neutral_and_checked_before_answers(self):
        draft = bt.FormDraft(schema()).submit("یک").draft

        class CustomDict(dict):
            pass

        for payload in ([], (), CustomDict(quantity="2"), None):
            with self.subTest(type=type(payload)), self.assertRaises(TypeError):
                draft.submit_many(payload)
        for payload in ({}, {"date": "2027-01-02"}, {"category": "دو"},
                        {"quantity": "SECRET", "date": "bad", "note": "n"},
                        {"quantity": "2", "PRIVATE-UNKNOWN": "SECRET"},
                        {f"x{i}": "" for i in range(33)}, {"\ud800": "SECRET"}):
            with self.subTest(payload_size=len(payload)), self.assertRaises(ValueError) as caught:
                draft.submit_many(payload)
            self.assertNotIn("PRIVATE", str(caught.exception))
            self.assertNotIn("SECRET", str(caught.exception))
        class HostileKey(str):
            armed = False

            def __hash__(self):
                if self.armed:
                    raise AssertionError("must not hash custom key")
                return str.__hash__(self)

            def __eq__(self, other):
                if self.armed:
                    raise AssertionError("must not compare custom key")
                return str.__eq__(self, other)

        hostile = HostileKey("quantity")
        bad = {hostile: "SECRET", "date": "invalid"}
        hostile.armed = True
        with patch.object(bt.FormField, "parse", side_effect=AssertionError("shape first")):
            with self.assertRaises(TypeError):
                draft.submit_many(bad)
            with self.assertRaises(ValueError):
                draft.submit_many({"quantity": "SECRET", "note": "invalid"})
        with self.assertRaises(TypeError):
            draft.submit_many({1: "2"})
        self.assertEqual(draft.values, {"category": "یک"})

    def test_budget_rejection_is_atomic_and_agrees_with_sequential_submissions(self):
        plan = bt.FormSchema({f"field{i}": bt.FormField.text() for i in range(8)})
        large = "😀" * 4096
        draft = bt.FormDraft(plan, values={f"field{i}": large for i in range(6)})
        result = draft.submit_many({"field7": large, "field6": large})
        self.assertEqual((result.key, result.reason, result.field_reason, result.draft),
                         ("field7", "draft_too_large", None, None))
        sequential = draft.submit(large).draft.submit(large)
        self.assertEqual((sequential.key, sequential.reason), (result.key, result.reason))
        self.assertEqual(len(draft.values), 6)
        boundary = draft.submit_many({"field6": large, "field7": "😀" * 4084})
        self.assertTrue(boundary.ok)  # 7*16384 + 8*6-byte keys + 16384-48 = 128 KiB.
        over = draft.submit_many({"field6": large, "field7": "😀" * 4085})
        self.assertEqual((over.key, over.reason), ("field7", "draft_too_large"))

    def test_full_32_field_bound_and_submit_semantics(self):
        plan = bt.FormSchema({f"f{i}": bt.FormField.integer(minimum=1, maximum=32)
                             for i in range(32)})
        draft = bt.FormDraft(plan)
        answers = {f"f{i}": str(i+1) for i in reversed(range(32))}
        batch = draft.submit_many(answers)
        self.assertTrue(batch.ok)
        self.assertTrue(batch.draft.complete)
        for i in range(32):
            draft = draft.submit(str(i+1)).draft
        self.assertEqual(batch.draft.values, draft.values)
        self.assertEqual(batch.draft._bytes, draft._bytes)

    def test_step_privacy_immutability_and_caller_owned_state(self):
        initial = bt.FormDraft(schema()).submit("یک").draft
        batch = initial.submit_many({"quantity": "2", "date": "2027-01-02"})
        self.assertNotIn("2027-01-02", repr(batch))
        self.assertIs(copy.copy(batch), batch)
        self.assertIs(copy.deepcopy(batch), batch)
        with self.assertRaises(TypeError):
            pickle.dumps(batch)

        async def save():
            state = bt.BoundState(bt.MemoryStateStore(), (42, 8))
            await state.set("collect", data={"form": initial.values})
            before = await state.get()
            self.assertEqual(before.data["form"], {"category": "یک"})
            self.assertTrue(await state.transition("collect", "review", data={"form": batch.draft.values}))
            restored = bt.FormDraft(schema(), values=(await state.get()).data["form"])
            self.assertEqual(restored.values, batch.draft.values)
            self.assertEqual(restored.next_key, "price")

        asyncio.run(save())



class FormDraftSubmitManyProviderTests(unittest.IsolatedAsyncioTestCase):
    async def test_native_command_arguments_drive_atomic_submission_on_both_providers(self):
        self.enterContext(block_external_network())

        def forbidden(request):
            self.fail("Local submissions must not make provider requests")

        async with httpx.AsyncClient(transport=httpx.MockTransport(forbidden), trust_env=False) as http:
            for provider in ("bale", "telegram"):
                bot = bt.Bot("SYNTHETIC_LOCAL_TOKEN", platform=provider, http_client=http)
                app = bt.App(bot)
                plan = bt.FormSchema({
                    "city": bt.FormField.text(),
                    "quantity": bt.FormField.integer(minimum=1, maximum=9),
                    "date": bt.FormField.iso_date(),
                })
                bound = bt.BoundState(bt.MemoryStateStore(), (-42, 8))
                await bound.set("collect", data={"form": {"city": "تهران"}})
                outcomes = []

                @app.command("book")
                async def book(message):
                    record = await bound.get()
                    draft = bt.FormDraft(plan, values=record.data["form"])
                    tokens = message.command_tokens()
                    self.assertTrue(tokens.ok)
                    step = draft.submit_many(dict(zip(("quantity", "date"), tokens.tokens, strict=True)))
                    outcomes.append((step.ok, step.key))
                    self.assertEqual((await bound.get()).data["form"], {"city": "تهران"})
                    if step.ok:
                        self.assertTrue(await bound.transition("collect", "review", data={"form": step.draft.values}))

                for identifier, text in ((1, "/book ۳ invalid"), (2, "/book ۳ ۲۰۲۷-۰۱-۰۲")):
                    await app.dispatch({"update_id": identifier, "message": {
                        "message_id": identifier, "date": 4, "text": text,
                        "chat": {"id": -42, "type": "group"},
                        "from": {"id": 8, "is_bot": False, "first_name": "Synthetic"},
                    }})
                self.assertEqual(outcomes, [(False, "date"), (True, None)])
                stored = await bound.get()
                self.assertEqual(stored.state, "review")
                restored = bt.FormDraft(plan, values=stored.data["form"])
                self.assertEqual(restored.values, {"city": "تهران", "quantity": 3, "date": "2027-01-02"})
                self.assertTrue(restored.complete)
