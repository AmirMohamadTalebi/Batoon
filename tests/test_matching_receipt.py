"""Regression fixtures for exact, detached guarded merge receipts."""
import unittest
from unittest.mock import AsyncMock

import batoon as bt


class MatchingReceiptTests(unittest.IsolatedAsyncioTestCase):
    async def test_unpatched_guards_and_patch_required_for_both_operations(self):
        class Custom(bt.MatchingUpdateStateStore, bt.MatchingTransitionStateStore):
            get, set, clear = (AsyncMock() for _ in range(3))
            result = None
            async def update_match(self, chat_id, user_id, expected, *, expected_data, data):
                # Hostile adapter cannot change original expectations.
                expected_data["revision"] = 99
                data["quantity"] = 55
                return self.result
            async def transition_match(self, chat_id, user_id, expected, new_state, *, expected_data, data=None):
                expected_data["revision"] = 99
                if data is not None:
                    data["quantity"] = 55
                return self.result

        custom = Custom()
        state = bt.BoundState(custom, (42, 7))
        guard, patch = {"revision": 1}, {"quantity": 2}
        for stage, call in (
            ("draft", lambda: state.update_match("draft", expected_data=guard, data=patch)),
            ("done", lambda: state.transition_match("draft", "done", expected_data=guard, data=patch)),
        ):
            for values in ({"quantity": 2}, {"revision": 99, "quantity": 2},
                           {"revision": True, "quantity": 2}, {"revision": 1.0, "quantity": 2},
                           {"revision": 1, "quantity": 55}, {"revision": 1, "quantity": 2.0},
                           {"revision": 1}):
                custom.result = bt.ConversationState(stage, values)
                with self.subTest(stage=stage, values=values), self.assertRaises(ValueError):
                    await call()
            custom.result = bt.ConversationState(stage, {"revision": 1, "quantity": 2, "keep": ["safe"]})
            receipt = await call()
            if stage == "draft":
                self.assertEqual(receipt, custom.result)
                receipt.data["keep"].append("local")
                self.assertEqual(custom.result.data["keep"], ["safe"])
            else:
                self.assertIs(receipt, True)
            custom.result = None
            self.assertIs(await call(), None if stage == "draft" else False)
        self.assertEqual(guard, {"revision": 1})
        self.assertEqual(patch, {"quantity": 2})

    async def test_overwritten_guard_judged_by_patch_and_exact_nested_values(self):
        class Custom(bt.MatchingUpdateStateStore, bt.MatchingTransitionStateStore):
            get, set, clear = (AsyncMock() for _ in range(3))
            result = None
            async def update_match(self, *args, **kwargs):
                return self.result
            async def transition_match(self, *args, **kwargs):
                return self.result

        custom = Custom()
        state = bt.BoundState(custom, (42, 7))
        guard = {"revision": 1, "actor": "private"}
        patch = {"revision": 2, "details": {"x": True, "y": [2, False]}}
        for stage, call in (
            ("draft", lambda: state.update_match("draft", expected_data=guard, data=patch)),
            ("done", lambda: state.transition_match("draft", "done", expected_data=guard, data=patch)),
        ):
            custom.result = bt.ConversationState(stage, {
                "revision": 2, "actor": "private", "details": {"y": [2, False], "x": True},
            })
            self.assertTrue(await call())
            for wrong in (
                {"revision": 1, "actor": "private", "details": patch["details"]},
                {"revision": 2, "details": patch["details"]},
                {"revision": 2, "actor": "private", "details": {"x": 1, "y": [2, False]}},
            ):
                custom.result = bt.ConversationState(stage, wrong)
                with self.assertRaises(ValueError) as error:
                    await call()
                self.assertNotIn("private", str(error.exception))

    async def test_subclass_receipt_rejected_before_access_and_boolean_aliases(self):
        class Switching(bt.ConversationState):
            accesses = 0

            @property
            def data(self):
                type(self).accesses += 1
                return {"revision": 2 if self.accesses == 1 else 999}

        malicious = object.__new__(Switching)
        class Custom(bt.MatchingUpdateStateStore, bt.MatchingTransitionStateStore):
            get, set, clear = (AsyncMock() for _ in range(3))
            result = None
            async def update_match(self, *args, **kwargs):
                return self.result
            async def transition_match(self, *args, **kwargs):
                return self.result

        custom = Custom()
        state = bt.BoundState(custom, (42, 7))
        for result in (malicious, True, False, 1):
            custom.result = result
            with self.assertRaisesRegex(TypeError, "native ConversationState"):
                await state.update_match("draft", expected_data={"revision": 1}, data={"revision": 2})
            with self.assertRaisesRegex(TypeError, "native ConversationState"):
                await state.transition_match("draft", "done", expected_data={"revision": 1}, data={"revision": 2})
        self.assertEqual(Switching.accesses, 0)
