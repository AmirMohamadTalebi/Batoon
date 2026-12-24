"""Local SQLite state tests; all files and values are synthetic."""
import asyncio
import sqlite3
import tempfile
import threading
import unittest
from contextlib import closing, contextmanager
from pathlib import Path
from unittest.mock import AsyncMock, patch

import batoon as bt


class SQLiteStateTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "state.sqlite3"
        self.store = bt.SQLiteStateStore(self.path, project_key="course-support")

    async def test_lazy_creation_reopen_and_offset_table_independence(self):
        self.assertFalse(self.path.exists())
        self.assertIsNone(await self.store.get(-42, 5))
        self.assertTrue(self.path.exists())
        offsets = bt.SQLiteOffsetStore(self.path)
        await offsets.save(123)
        await self.store.set(-42, 5, "started", data={"topic": "آموزش"})

        reopened = bt.SQLiteStateStore(str(self.path), project_key="course-support")
        self.assertEqual(await reopened.get(-42, 5), bt.ConversationState("started", {"topic": "آموزش"}))
        self.assertEqual(await offsets.load(), 123)
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute("PRAGMA integrity_check").fetchone(), ("ok",))

    async def test_peek_does_not_initialize_missing_database_or_state_table(self):
        path = self.path.with_name("state #%.sqlite3")
        store = bt.SQLiteStateStore(path, project_key="course-support")
        self.assertIsNone(await store.peek(-42, 5))
        self.assertFalse(path.exists())
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("CREATE TABLE unrelated (value TEXT)")
            db.execute("INSERT INTO unrelated VALUES ('untouched')")
        self.assertIsNone(await store.peek(-42, 5))
        with closing(sqlite3.connect(path)) as db:
            self.assertEqual(db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall(),
                             [("unrelated",)])
        await store.set(-42, 5, "waiting", data={"choice": ["course"]})
        snapshot = await store.peek(-42, 5)
        self.assertEqual(snapshot, bt.ConversationState("waiting", {"choice": ["course"]}))
        snapshot.data["choice"].clear()
        self.assertEqual(await store.peek(-42, 5), bt.ConversationState("waiting", {"choice": ["course"]}))
        self.assertIsNone(await store.peek(-42, 6))
        other = bt.SQLiteStateStore(path, project_key="Course-support")
        self.assertIsNone(await other.peek(-42, 5))
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("UPDATE batoon_conversation_state_v1 SET data = ?", ("not-json",))
        with self.assertRaisesRegex(ValueError, "Stored conversation state is invalid"):
            await store.peek(-42, 5)

    async def test_new_app_recovers_injected_sqlite_state_without_contacting_bot(self):
        synthetic_bot = AsyncMock(spec=bt.Bot)
        first = bt.App(synthetic_bot, state_store=self.store)
        await first.state.set(-42, 5, "step-one", data={"choice": "math"})
        second = bt.App(
            synthetic_bot, state_store=bt.SQLiteStateStore(self.path, project_key="course-support"),
        )
        self.assertEqual(
            await second.state.get(-42, 5),
            bt.ConversationState("step-one", {"choice": "math"}),
        )
        self.assertEqual(synthetic_bot.mock_calls, [])

    async def test_exact_chat_user_and_project_isolation_including_case(self):
        other = bt.SQLiteStateStore(self.path, project_key="Course-support")
        await self.store.set(-42, 5, "one")
        await self.store.set(-42, 6, "other user")
        await self.store.set(-43, 5, "other chat")
        await other.set(-42, 5, "other project")
        self.assertTrue(await self.store.clear(-42, 5))
        self.assertFalse(await self.store.clear(-42, 5))
        self.assertIsNone(await self.store.get(-42, 5))
        self.assertEqual((await self.store.get(-42, 6)).state, "other user")
        self.assertEqual((await self.store.get(-43, 5)).state, "other chat")
        self.assertEqual((await other.get(-42, 5)).state, "other project")

    async def test_large_ids_are_bound_as_lossless_decimal_text(self):
        chat_id, user_id = -(2**85), 2**80
        await self.store.set(chat_id, user_id, "large")
        self.assertEqual(await self.store.get(chat_id, user_id), bt.ConversationState("large", {}))
        with closing(sqlite3.connect(self.path)) as db:
            stored = db.execute(
                "SELECT chat_id, user_id, typeof(chat_id), typeof(user_id) "
                "FROM batoon_conversation_state_v1"
            ).fetchone()
        self.assertEqual(stored, (str(chat_id), str(user_id), "text", "text"))

    async def test_text_values_bind_as_data_and_snapshots_are_detached(self):
        suspicious = "x'); DROP TABLE local_other; --"
        payload = {"nested": [suspicious]}
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("CREATE TABLE local_other (value TEXT)")
            db.execute("INSERT INTO local_other VALUES (?)", ("untouched",))
        await self.store.set(-42, 5, suspicious, data=payload)
        payload["nested"].append("after write")
        old = await self.store.get(-42, 5)
        self.assertNotIn(suspicious, repr(old))
        self.assertEqual(old.data, {"nested": [suspicious]})
        old.data["nested"].clear()
        self.assertEqual(
            await self.store.get(-42, 5),
            bt.ConversationState(suspicious, {"nested": [suspicious]}),
        )
        await self.store.clear(-42, 5)
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute("SELECT value FROM local_other").fetchall(), [("untouched",)])

    async def test_concurrent_writes_to_distinct_keys_and_last_committed_same_key(self):
        separate = bt.SQLiteStateStore(self.path, project_key="course-support")
        await asyncio.gather(*(
            (self.store if n % 2 else separate).set(-42, n, f"state-{n}", data={"index": n})
            for n in range(20)
        ))
        records = await asyncio.gather(*(separate.get(-42, n) for n in range(20)))
        self.assertEqual(
            records, [bt.ConversationState(f"state-{n}", {"index": n}) for n in range(20)],
        )

        first_done = asyncio.Event()

        async def first():
            await self.store.set(-42, 0, "first")
            first_done.set()

        async def last():
            await first_done.wait()
            await separate.set(-42, 0, "last", data={"kept": True})

        await asyncio.gather(last(), first())
        self.assertEqual(await self.store.get(-42, 0), bt.ConversationState("last", {"kept": True}))
        self.assertEqual((await self.store.get(-42, 1)).state, "state-1")

    async def test_invalid_input_never_creates_file_or_replaces_previous_state(self):
        with self.assertRaisesRegex(TypeError, "chat_id and user_id"):
            await self.store.set(True, 5, "no")
        with self.assertRaisesRegex(TypeError, "chat_id and user_id"):
            await self.store.clear(-42, "5")
        with self.assertRaisesRegex(ValueError, "state must not be blank"):
            await self.store.set(-42, 5, " ")
        self.assertFalse(self.path.exists())
        await self.store.set(-42, 5, "original")
        cyclic = {}
        cyclic["cyclic"] = cyclic
        for invalid, typ in (
            (cyclic, ValueError), ({"x": float("nan")}, ValueError),
            ({"x": object()}, TypeError), ({4: "not string"}, TypeError),
        ):
            with self.assertRaises(typ):
                await self.store.set(-42, 5, "not saved", data=invalid)
        self.assertEqual(await self.store.get(-42, 5), bt.ConversationState("original", {}))

    def test_explicit_key_and_persistent_path_are_required(self):
        with self.assertRaisesRegex(TypeError, "project_key"):
            bt.SQLiteStateStore(self.path)
        for invalid in ("", "blank space", "_start", "a" * 65, "tok:synthetic", "آ"):
            with self.assertRaisesRegex(ValueError, "project_key"):
                bt.SQLiteStateStore(self.path, project_key=invalid)
        with self.assertRaisesRegex(TypeError, "project_key"):
            bt.SQLiteStateStore(self.path, project_key=42)
        for invalid in ("", " ", ":memory:", Path(":memory:"), ".", "..", "bad\0path"):
            with self.assertRaisesRegex(ValueError, "persistent SQLite file"):
                bt.SQLiteStateStore(invalid, project_key="approved")
        self.assertFalse(self.path.exists())

    async def test_invalid_stored_state_is_reported_without_raw_contents(self):
        await self.store.set(-42, 5, "private", data={"secret": "synthetic"})
        with closing(sqlite3.connect(self.path)) as db:
            for raw in ('{"hidden": NaN}', '{"hidden": [}', '["hidden"]', "null", '{"hidden": 1, "hidden": 2}'):
                with self.subTest(raw=raw), db:
                    db.execute("UPDATE batoon_conversation_state_v1 SET data = ?", (raw,))
                with self.assertRaisesRegex(ValueError, "^Stored conversation state is invalid\\.$") as caught:
                    await self.store.get(-42, 5)
                self.assertNotIn("hidden", str(caught.exception))

    async def test_incompatible_schema_rejected_and_not_replaced(self):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("CREATE TABLE batoon_conversation_state_v1 (synthetic_private_column TEXT)")
            db.execute("INSERT INTO batoon_conversation_state_v1 VALUES (?)", ("keep",))

        with self.assertRaisesRegex(sqlite3.DatabaseError, "^Incompatible Batoon conversation state table\\.$"):
            await self.store.set(-42, 5, "no")
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute("SELECT * FROM batoon_conversation_state_v1").fetchall(), [("keep",)])

    async def test_existing_trigger_cannot_modify_unrelated_table(self):
        await self.store.set(-42, 5, "keep")
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("CREATE TABLE local_other (value TEXT)")
            db.execute("INSERT INTO local_other VALUES ('untouched')")
            db.execute("""
                CREATE TRIGGER unexpected AFTER DELETE ON batoon_conversation_state_v1
                BEGIN DELETE FROM local_other; END
            """)
        with self.assertRaisesRegex(sqlite3.DatabaseError, "^Incompatible Batoon conversation state table\\.$"):
            await self.store.clear(-42, 5)
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute("SELECT value FROM local_other").fetchall(), [("untouched",)])
            kept = db.execute("SELECT state FROM batoon_conversation_state_v1").fetchall()
            self.assertEqual(kept, [("keep",)])

    async def test_schema_check_and_all_mutations_hold_one_writer_reservation(self):
        await self.store.set(-42, 5, "old", data={"previous": True})
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("CREATE TABLE unrelated (value TEXT)")
            db.execute("INSERT INTO unrelated VALUES ('keep')")

        real_connect = self.store._connect

        @contextmanager
        def try_external_schema_change(*args, **kwargs):
            with real_connect(*args, **kwargs) as checked:
                # The schema/trigger checks have finished; try to change the
                # table from a second connection before the mutation starts.
                with closing(sqlite3.connect(self.path, timeout=0)) as attacker, attacker:
                    with self.assertRaisesRegex(sqlite3.OperationalError, "locked"):
                        attacker.execute("""
                            CREATE TRIGGER unexpected AFTER UPDATE ON batoon_conversation_state_v1
                            BEGIN DELETE FROM unrelated; END
                        """)
                yield checked

        with patch.object(self.store, "_connect", side_effect=try_external_schema_change):
            await self.store.set(-42, 5, "waiting", data={"previous": True})
            self.assertTrue(await self.store.transition_merge(-42, 5, "waiting", "confirm",
                                                              data={"answer": 2}))
            self.assertIsNotNone(await self.store.update_data(-42, 5, {"more": 3}))
            self.assertIsNotNone(await self.store.remove_data(-42, 5, "more"))
            self.assertTrue(await self.store.transition(-42, 5, "confirm", "finish"))
            self.assertTrue(await self.store.clear_if(-42, 5, "finish"))
            await self.store.set(-42, 5, "one more")
            self.assertTrue(await self.store.clear(-42, 5))
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute("SELECT value FROM unrelated").fetchall(), [("keep",)])

    async def test_cancelled_awaiter_can_commit_after_an_immediate_read_and_later_write(self):
        await self.store.set(-42, 5, "initial")
        independent = bt.SQLiteStateStore(self.path, project_key="course-support")
        started, release, completed = (threading.Event() for _ in range(3))
        real_set = self.store._set

        def controlled_set(*args):
            started.set()
            try:
                if not release.wait(5):
                    raise TimeoutError("test did not release worker")
                real_set(*args)
            finally:
                completed.set()

        with patch.object(self.store, "_set", side_effect=controlled_set) as worker:
            task = asyncio.create_task(self.store.set(-42, 5, "committed"))
            try:
                self.assertTrue(await asyncio.to_thread(started.wait, 5))
                task.cancel()
                with self.assertRaises(asyncio.CancelledError):
                    await task
                # A query can finish even while the cancelled writer is in flight.
                self.assertEqual(await independent.get(-42, 5), bt.ConversationState("initial", {}))
                await independent.set(-42, 5, "later")
                self.assertEqual(await independent.get(-42, 5), bt.ConversationState("later", {}))
            finally:
                release.set()
                self.assertTrue(await asyncio.to_thread(completed.wait, 5))
            self.assertEqual(worker.call_count, 1)
        self.assertEqual(await self.store.get(-42, 5), bt.ConversationState("committed", {}))
