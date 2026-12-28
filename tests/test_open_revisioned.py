"""Offline atomic open/resume of revisioned drafts, with deterministic entropy fixtures."""
import asyncio
from pathlib import Path
import tempfile
import unittest
from unittest.mock import AsyncMock, patch

import batoon as bt


class OpenRevisionedTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.directory = self.enterContext(tempfile.TemporaryDirectory())
        self.path = Path(self.directory) / "draft.sqlite3"

    def stores(self):
        return bt.MemoryStateStore(), bt.SQLiteStateStore(self.path, project_key="order")

    async def test_repeat_open_resume_does_not_reset_or_regenerate(self):
        for store in self.stores():
            state = bt.BoundState(store, (42, 7))
            with patch("batoon.state.secrets.randbits", side_effect=[123456789, 987654321]) as random:
                first = await state.open_revisioned("draft", data={"quantity": 1})
                self.assertEqual(first.revision, 123456789)
                self.assertTrue(first.created)
                self.assertEqual(first.snapshot, bt.ConversationState("draft", {
                    "revision": 123456789, "quantity": 1,
                }))
                self.assertNotIn("123456789", repr(first))
                self.assertTrue(await state.update_match("draft", expected_data={"revision": first.revision},
                                                         data={"quantity": 5}))
                second = await state.open_revisioned("draft", data={"quantity": 999})
                self.assertFalse(second.created)
                self.assertEqual(second.revision, first.revision)
                self.assertEqual(second.snapshot.data["quantity"], 5)
                second.snapshot.data["quantity"] = 100
                self.assertEqual((await state.get()).data["quantity"], 5)
                random.assert_called_once_with(63)
                self.assertTrue(await state.clear_match("draft", expected_data={"revision": first.revision}))
                third = await state.open_revisioned("draft", data={"quantity": 2})
                self.assertTrue(third.created)
                self.assertEqual(third.revision, 987654321)
                self.assertEqual(random.call_count, 2)

    async def test_concurrent_commands_only_one_creation_and_one_entropy_call(self):
        memory = bt.MemoryStateStore()
        for first_store, second_store in ((memory, memory), (bt.SQLiteStateStore(self.path, project_key="race"),
                                                           bt.SQLiteStateStore(self.path, project_key="race"))):
            first, second = bt.BoundState(first_store, (42, 7)), bt.BoundState(second_store, (42, 7))
            with patch("batoon.state.secrets.randbits", return_value=123) as random:
                results = await asyncio.gather(
                    first.open_revisioned("draft", data={"quantity": 1}),
                    second.open_revisioned("draft", data={"quantity": 2}),
                )
                self.assertEqual(sorted(r.created for r in results), [False, True])
                self.assertEqual(results[0].snapshot, results[1].snapshot)
                self.assertEqual(results[0].revision, 123)
                random.assert_called_once_with(63)
        self.assertEqual((await bt.SQLiteStateStore(self.path, project_key="race").get(42, 7)).data["revision"], 123)

    async def test_existing_stage_or_invalid_revision_never_overwritten(self):
        for store in self.stores():
            state = bt.BoundState(store, (42, 7))
            with patch("batoon.state.secrets.randbits") as random:
                for stage, data in (
                    ("confirmed", {"revision": 3}), ("draft", {"revision": True}),
                    ("draft", {"revision": -1}), ("draft", {"revision": 2**63}),
                    ("draft", {"revision": 1.0}), ("draft", {"revision": "1"}), ("draft", {}),
                ):
                    await state.set(stage, data=data)
                    self.assertIsNone(await state.open_revisioned("draft", data={"quantity": 3}))
                    self.assertEqual(await state.get(), bt.ConversationState(stage, data))
                random.assert_not_called()

    async def test_revision_key_and_initial_data_preflight_no_file_or_entropy(self):
        disk = bt.SQLiteStateStore(self.path, project_key="order")
        state = bt.BoundState(disk, (42, 7))
        with patch("batoon.state.secrets.randbits") as random:
            for stage, key, data in (
                (None, "revision", {}), ("draft", "", None), ("draft", " ", None),
                ("draft", "x" * 129, {}), ("draft", chr(0xd800), {}),
                ("draft", True, {}), ("draft", "revision", {"revision": 0}),
                ("draft", "v", {"v": None}), ("draft", "v", {"private-marker": object()}),
            ):
                with self.assertRaises((ValueError,TypeError)) as error:
                    await state.open_revisioned(stage, revision_key=key, data=data)
                self.assertNotIn("private-marker", str(error.exception))
                with self.assertRaises((ValueError, TypeError)):
                    await disk.open_revisioned(42, 7, stage, revision_key=key, data=data)
            random.assert_not_called()
        self.assertFalse(self.path.exists())
        with patch("batoon.state.secrets.randbits", return_value=0):
            receipt = await state.open_revisioned("draft", revision_key="v", data={"quantity": 1})
        self.assertEqual((receipt.revision, receipt.snapshot.data), (0, {"v": 0, "quantity": 1}))
        self.assertIsNone(await state.open_revisioned("draft"))  # no implicit key migration

    async def test_namespace_and_actor_isolation(self):
        with patch("batoon.state.secrets.randbits", side_effect=[1, 2, 3, 4]):
            for project, chat, user in (("primary", 42, 7), ("other", 42, 7),
                                        ("primary", 42, 8), ("primary", 43, 7)):
                store = bt.SQLiteStateStore(self.path, project_key=project)
                self.assertTrue((await store.open_revisioned(chat, user, "draft")).created)
        for expected, (project, chat, user) in enumerate(
            (("primary", 42, 7), ("other", 42, 7), ("primary", 42, 8), ("primary", 43, 7)), 1
        ):
            self.assertEqual((await bt.SQLiteStateStore(self.path, project_key=project).get(chat, user)).data,
                             {"revision": expected})

    async def test_custom_capability_and_receipt_mutation_or_subclass_rejected(self):
        class Legacy:
            get, set, clear, transition = (AsyncMock() for _ in range(4))
        legacy = Legacy()
        with self.assertRaises(NotImplementedError):
            await bt.BoundState(legacy, (42, 7)).open_revisioned("draft")
        for mock in (legacy.get, legacy.set, legacy.clear, legacy.transition):
            mock.assert_not_awaited()

        class Custom(bt.RevisionedDraftStateStore):
            get, set, clear = (AsyncMock() for _ in range(3))
            result = None
            async def open_revisioned(self, chat_id, user_id, stage, *, revision_key="revision", data=None):
                if data is not None:
                    data["quantity"] = 999  # cannot change caller's expected initial state
                return self.result

        custom = Custom()
        state = bt.BoundState(custom, (42, 7))
        request = {"quantity": 1}
        class Switching(bt.ConversationState):
            accesses = 0
            @property
            def data(self):
                type(self).accesses += 1
                return {"revision": 2, "quantity": 1}
        malicious = object.__new__(Switching)
        for result in (
            True, bt.RevisionedDraft(bt.ConversationState("wrong", {"revision": 2, "quantity": 1}), 2, True),
            bt.RevisionedDraft(bt.ConversationState("draft", {"revision": 2, "quantity": 999}), 2, True),
            bt.RevisionedDraft(bt.ConversationState("draft", {"revision": True, "quantity": 1}), 1, True),
            bt.RevisionedDraft(bt.ConversationState("draft", {"revision": 3, "quantity": 1}), 2, False),
            bt.RevisionedDraft(bt.ConversationState("draft", {"revision": 2, "quantity": 1}), 2, 1),
            bt.RevisionedDraft(malicious, 2, True),
        ):
            custom.result = result
            with self.assertRaises((TypeError, ValueError)):
                await state.open_revisioned("draft", data=request)
        self.assertEqual(Switching.accesses, 0)
        self.assertEqual(request, {"quantity": 1})
        custom.result = bt.RevisionedDraft(bt.ConversationState("draft", {
            "revision": 2, "quantity": 5,
        }), 2, False)
        receipt = await state.open_revisioned("draft", data=request)
        self.assertFalse(receipt.created)
        self.assertEqual(receipt.snapshot.data["quantity"], 5)
        receipt.snapshot.data["quantity"] = 0
        self.assertEqual(custom.result.snapshot.data["quantity"], 5)
        custom.result = bt.RevisionedDraft(bt.ConversationState("draft", {
            "revision": 2, "quantity": 1,
        }), 2, True)
        self.assertTrue((await state.open_revisioned("draft", data=request)).created)
