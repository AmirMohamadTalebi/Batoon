"""Offline guarded edit with automatic revision rotation inside native transaction."""
import asyncio
from pathlib import Path
import tempfile
import unittest
from unittest.mock import AsyncMock, patch

import batoon as bt


class ReviseDraftTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.directory = self.enterContext(tempfile.TemporaryDirectory())
        self.path = Path(self.directory) / "draft.sqlite3"

    def stores(self):
        return bt.MemoryStateStore(), bt.SQLiteStateStore(self.path, project_key="edits")

    async def test_rotate_revision_only_on_matching_edit_and_stale_cancel_rejected(self):
        for store in self.stores():
            state = bt.BoundState(store, (42, 7))
            await state.set("draft", data={"revision": 8, "quantity": 1, "keep": ["note"]})
            with patch("batoon.state.secrets.randbelow", return_value=8) as random:
                self.assertIsNone(await state.revise_draft("draft", revision=7, data={"quantity": 99}))
                self.assertIsNone(await state.revise_draft("other", revision=8, data={"quantity": 99}))
                random.assert_not_called()
                edited = await state.revise_draft("draft", revision=8, data={"quantity": 5})
                self.assertEqual(edited.revision, 9)  # previous value excluded without retry
                self.assertFalse(edited.created)
                self.assertEqual(edited.snapshot, bt.ConversationState("draft", {
                    "revision": 9, "quantity": 5, "keep": ["note"],
                }))
                random.assert_called_once_with(2**63 - 1)
                self.assertIsNone(await state.revise_draft("draft", revision=8, data={"quantity": 99}))
                self.assertFalse(await state.clear_match("draft", expected_data={"revision": 8}))
                self.assertTrue(await state.transition_match("draft", "done", expected_data={"revision": 9}))
                edited.snapshot.data["keep"].append("local")
                self.assertEqual((await state.get()).data["keep"], ["note"])
                random.assert_called_once_with(2**63 - 1)

    async def test_revision_boundary_values_and_custom_key(self):
        state = bt.BoundState(bt.MemoryStateStore(), (42, 7))
        for old, draw, new in ((0, 0, 1), (2**63-1, 2**63-2, 2**63-2),
                               (5, 0, 0), (5, 2**63-2, 2**63-1)):
            with self.subTest(old=old, draw=draw):
                await state.set("draft", data={"v": old})
                with patch("batoon.state.secrets.randbelow", return_value=draw):
                    receipt = await state.revise_draft("draft", revision=old, revision_key="v", data={"x": 1})
                self.assertEqual((receipt.revision, receipt.snapshot.data), (new, {"v": new, "x": 1}))
                self.assertNotEqual(old, new)

    async def test_competing_edits_only_one_entropy_call(self):
        memory = bt.MemoryStateStore()
        for first_store, second_store in ((memory, memory), (bt.SQLiteStateStore(self.path, project_key="race"),
                                                           bt.SQLiteStateStore(self.path, project_key="race"))):
            first, second = bt.BoundState(first_store, (42, 7)), bt.BoundState(second_store, (42, 7))
            await first.set("draft", data={"revision": 1, "keep": True})
            with patch("batoon.state.secrets.randbelow", return_value=1) as random:
                results = await asyncio.gather(
                    first.revise_draft("draft", revision=1, data={"value": "a"}),
                    second.revise_draft("draft", revision=1, data={"value": "b"}),
                )
                winners = [result for result in results if result is not None]
                self.assertEqual(len(winners), 1)
                self.assertEqual(await second.get(), winners[0].snapshot)
                self.assertEqual(winners[0].revision, 2)
                random.assert_called_once_with(2**63 - 1)

    async def test_missing_and_invalid_records_no_entropy(self):
        for store in self.stores():
            missing = bt.BoundState(store, (42, 8))
            with patch("batoon.state.secrets.randbelow") as random:
                self.assertIsNone(await missing.revise_draft("draft", revision=0, data={"x": 1}))
                self.assertIsNone(await missing.get())
                for value in (True, 1.0, "1", None, -1):
                    await missing.set("draft", data={"revision": value})
                    self.assertIsNone(await missing.revise_draft("draft", revision=1, data={"x": 1}))
                    self.assertEqual((await missing.get()).data, {"revision": value})
                random.assert_not_called()

    async def test_invalid_input_preflight_no_db_or_entropy(self):
        disk = bt.SQLiteStateStore(self.path, project_key="edits")
        state = bt.BoundState(disk, (42, 7))
        with patch("batoon.state.secrets.randbelow") as random:
            for stage, revision, revision_key, data in (
                (None, 1, "revision", {"x": 1}), ("draft", True, "revision", {"x": 1}),
                ("draft", -1, "revision", {"x": 1}), ("draft", 2**63, "revision", {"x": 1}),
                ("draft", 1, "", {"x": 1}), ("draft", 1, "revision", {}),
                ("draft", 1, "revision", {"revision": 2}), ("draft", 1, "revision", {"x": object()}),
            ):
                with self.assertRaises((ValueError, TypeError)):
                    await state.revise_draft(stage, revision=revision, revision_key=revision_key, data=data)
                with self.assertRaises((ValueError, TypeError)):
                    await disk.revise_draft(42, 7, stage, revision=revision, revision_key=revision_key, data=data)
            random.assert_not_called()
        self.assertFalse(self.path.exists())

    async def test_custom_capability_no_fallback_and_exact_detached_receipt(self):
        class Legacy:
            get, set, clear, update_match = (AsyncMock() for _ in range(4))
        legacy = Legacy()
        with self.assertRaises(NotImplementedError):
            await bt.BoundState(legacy, (42, 7)).revise_draft("draft", revision=1, data={"x": 1})
        legacy.update_match.assert_not_awaited()

        class Custom(bt.RevisingDraftStateStore):
            get, set, clear = (AsyncMock() for _ in range(3))
            result = None
            async def revise_draft(self, chat_id, user_id, stage, *, revision, data, revision_key="revision"):
                data["quantity"] = 999
                return self.result
        custom = Custom()
        state = bt.BoundState(custom, (42, 7))
        edit = {"quantity": 5}
        for result in (
            bt.RevisionedDraft(bt.ConversationState("wrong", {"revision": 2, "quantity": 5}), 2, False),
            bt.RevisionedDraft(bt.ConversationState("draft", {"revision": 1, "quantity": 5}), 1, False),
            bt.RevisionedDraft(bt.ConversationState("draft", {"revision": 2, "quantity": 5}), 2, True),
            bt.RevisionedDraft(bt.ConversationState("draft", {"revision": 2, "quantity": 999}), 2, False),
            bt.RevisionedDraft(bt.ConversationState("draft", {"revision": 2, "quantity": 5.0}), 2, False),
            True,
        ):
            custom.result = result
            with self.assertRaises((ValueError, TypeError)):
                await state.revise_draft("draft", revision=1, data=edit)
        self.assertEqual(edit, {"quantity": 5})
        custom.result = bt.RevisionedDraft(bt.ConversationState("draft", {
            "revision": 2, "quantity": 5, "keep": [1],
        }), 2, False)
        receipt = await state.revise_draft("draft", revision=1, data=edit)
        receipt.snapshot.data["keep"].append(2)
        self.assertEqual(custom.result.snapshot.data["keep"], [1])
