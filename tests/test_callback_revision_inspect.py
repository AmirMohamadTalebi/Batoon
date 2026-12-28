"""Reported revision-only inspection and guarded real-router workflow (offline)."""
import tempfile
import unittest
from pathlib import Path

import httpx
import batoon as bt


class RevisionInspectTests(unittest.TestCase):
    def test_existing_wire_and_inspection_independent_of_current_revision(self):
        old = bt.CallbackRevision("order", revision=7, minimum=0, maximum=1)
        data = old.encode(1)
        self.assertEqual(data, "order:7:1")
        token = bt.CallbackRevision.inspect(data, namespace="order", minimum=0, maximum=1)
        self.assertIsInstance(token, bt.CallbackRevisionToken)
        self.assertEqual((token.revision, token.value), (7, 1))
        self.assertEqual(repr(token), "CallbackRevisionToken()")
        self.assertTrue(old.decode(data).ok)
        current = bt.CallbackRevision("order", revision=8, minimum=0, maximum=1)
        self.assertEqual(current.decode(data).reason, "stale")
        # Existing stale-before-current-range policy is preserved.
        self.assertEqual(current.decode("order:7:99").reason, "stale")
        self.assertIsNone(bt.CallbackRevision.inspect("order:7:99", namespace="order", minimum=0, maximum=1))
        with self.assertRaises(TypeError):
            bt.CallbackRevisionToken()

    def test_malformed_range_and_configuration_validation(self):
        for invalid in (
            None, 7, b"order:7:1", "other:7:1", "order:7:+1", "order:07:1",
            "order:7:01", "order:7:1:2", "order:-1:1", "order:7:۱",
            "order:7:1" + chr(0xd800), "order:" + "1" * 100, f"order:{2**63}:1",
            "order:7:2",
        ):
            with self.subTest(kind=type(invalid)):
                self.assertIsNone(bt.CallbackRevision.inspect(invalid, namespace="order", minimum=0, maximum=1))
        for namespace, minimum, maximum in (
            (True, 0, 1), ("", 0, 1), ("x:y", 0, 1), ("order", True, 1),
            ("order", 3, 1), ("order", 0, 2**63), ("x" * 62, 0, 1),
        ):
            with self.assertRaises((ValueError, TypeError)):
                bt.CallbackRevision.inspect("order:7:1", namespace=namespace, minimum=minimum, maximum=maximum)


class RevisionGuardedWorkflowTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.http = httpx.AsyncClient(transport=httpx.MockTransport(
            lambda _request: self.fail("guarded revision workflow must not perform requests")
        ), trust_env=False)
        self.addAsyncCleanup(self.http.aclose)
        self.directory = self.enterContext(tempfile.TemporaryDirectory())
        self.path = Path(self.directory) / "state.sqlite3"

    @staticmethod
    def callback(index, data, *, actor=7, message_id=15):
        return {"update_id": index, "callback_query": {
            "id": f"synthetic-{index}", "data": data,
            "from": {"id": actor, "first_name": "Fixture", "is_bot": False},
            "message": {"message_id": message_id, "date": 12,
                        "chat": {"id": 42, "type": "private"},
                        "from": {"id": 9000, "is_bot": True, "first_name": "FixtureBot"}},
        }}

    async def test_no_preliminary_read_real_callback_routes_both_platforms_and_backends(self):
        class CountMemory(bt.MemoryStateStore):
            reads = 0
            async def get(self, *args, **kwargs):
                self.reads += 1
                return await super().get(*args, **kwargs)

        class CountSQLite(bt.SQLiteStateStore):
            reads = 0
            async def get(self, *args, **kwargs):
                self.reads += 1
                return await super().get(*args, **kwargs)

        for platform in ("bale", "telegram"):
            for store in (CountMemory(), CountSQLite(self.path, project_key=platform)):
                app = bt.App(bt.Bot("synthetic", platform=platform, http_client=self.http), state_store=store)
                outcomes = []
                state = app.state_for_ids(42, 7)
                await state.set("draft", data={"revision": 1, "quantity": 1})
                await state.update_match("draft", expected_data={"revision": 1},
                                         data={"revision": 2, "quantity": 5})
                old = bt.CallbackRevision("order", revision=1, minimum=0, maximum=1)
                new = bt.CallbackRevision("order", revision=2, minimum=0, maximum=1)

                @app.callback_group("order")
                async def action(callback, _suffix):
                    # Independent caller-defined actor and target authorization;
                    # neither the payload nor reported token is a permission check.
                    attached = callback.message
                    if callback.sender_id != 7 or attached is None or attached.chat.id != 42 or attached.message_id != 15:
                        outcomes.append("unauthorized")
                        return
                    token = bt.CallbackRevision.inspect(callback.data, namespace="order", minimum=0, maximum=1)
                    if token is None:
                        outcomes.append("malformed")
                        return
                    bound = app.state_for(callback)
                    if token.value == 1:
                        outcomes.append(await bound.transition_match(
                            "draft", "confirmed", expected_data={"revision": token.revision}))
                    else:
                        outcomes.append(await bound.clear_match("draft", expected_data={"revision": token.revision}))

                for index, data, actor, target in (
                    (1, old.encode(0), 7, 15),  # stale cancel
                    (2, old.encode(1), 7, 15),  # stale confirm
                    (3, new.encode(1), 8, 15),  # wrong actor
                    (4, new.encode(1), 7, 16),  # wrong target
                    (5, "order:2:99", 7, 15),   # out of range
                    (6, new.encode(1), 7, 15),  # current confirm
                    (7, new.encode(1), 7, 15),  # repeated action
                ):
                    await app.dispatch(self.callback(index, data, actor=actor, message_id=target))
                self.assertEqual(outcomes, [False, False, "unauthorized", "unauthorized", "malformed", True, False])
                self.assertEqual(store.reads, 0)  # all guards happened inside atomic mutations
                self.assertEqual(await state.get(), bt.ConversationState("confirmed", {
                    "revision": 2, "quantity": 5,
                }))
