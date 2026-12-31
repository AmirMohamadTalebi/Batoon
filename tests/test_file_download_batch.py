"""Deferred offline multi-file download batch fixtures."""
import asyncio
import copy
from dataclasses import FrozenInstanceError
import json
import os
from pathlib import Path, PurePosixPath, PureWindowsPath
import pickle
import tempfile
import unittest
from unittest.mock import patch

import httpx
import batoon as bt


_MARKER = "synthetic-private-file"


class FileDownloadBatchTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.root = Path(directory)
        self.calls = []
        self.bodies = {"first": b"ab", "second": b"cde", "third": b""}

        def respond(request: httpx.Request) -> httpx.Response:
            if request.method == "POST" and request.url.path.endswith("/getFile"):
                file_id = json.loads(request.content)["file_id"]
                self.calls.append(("getFile", file_id))
                return httpx.Response(200, json={"ok": True, "result": {"file_path": "media/" + file_id}})
            if request.method == "GET":
                file_id = request.url.path.rsplit("/", 1)[-1]
                self.calls.append(("GET", file_id))
                return httpx.Response(200, content=self.bodies[file_id])
            raise AssertionError("Unexpected synthetic request.")

        self.http = httpx.AsyncClient(transport=httpx.MockTransport(respond), trust_env=False)
        self.addAsyncCleanup(self.http.aclose)
        self.bot = bt.Bot("synthetic-private-token", http_client=self.http)

    async def test_complete_order_and_reserved_limits_including_empty_file(self):
        first, second, third = self.root / "one" / "a", self.root / "b", self.root / "c"
        plan = [("first", first, 3), ("second", second, 3), ("third", third, 0)]
        batch = bt.FileDownloadBatch(self.bot, plan, max_total_size=6)
        plan.clear()
        self.assertEqual(batch.phase, "idle")
        self.assertEqual(batch.attempted_count, 0)
        self.assertEqual(batch.receipts, ())
        self.assertEqual(self.calls, [])
        self.assertFalse(first.parent.exists())
        receipts = await batch.save()
        self.assertEqual(batch.phase, "complete")
        self.assertEqual(batch.attempted_count, 3)
        self.assertEqual(batch.receipts, receipts)
        self.assertEqual([(r.file_index, r.path, r.reserved_max_size) for r in receipts],
                         [(0, first.absolute(), 3), (1, second.absolute(), 3), (2, third.absolute(), 0)])
        self.assertEqual([first.read_bytes(), second.read_bytes(), third.read_bytes()], [b"ab", b"cde", b""])
        self.assertEqual(self.calls, [("getFile", "first"), ("GET", "first"), ("getFile", "second"),
                                      ("GET", "second"), ("getFile", "third"), ("GET", "third")])
        self.assertEqual(batch._plan, ())
        with self.assertRaises(RuntimeError):
            await batch.save()
        self.assertEqual(len(self.calls), 6)

    async def test_second_over_budget_preserves_first_and_stops_before_third(self):
        first, second, third = (self.root / name for name in ("a", "b", "c"))
        batch = bt.FileDownloadBatch(self.bot, [("first", first, 2), ("second", second, 2),
                                                ("third", third, 0)], max_total_size=4)
        with self.assertRaises(bt.FileTooLargeError) as caught:
            await batch.save()
        self.assertEqual(caught.exception.max_size, 2)
        self.assertEqual(batch.phase, "uncertain")
        self.assertEqual(batch.attempted_count, 2)
        self.assertEqual([(r.file_index, r.path) for r in batch.receipts], [(0, first.absolute())])
        self.assertEqual(first.read_bytes(), b"ab")
        self.assertFalse(second.exists())
        self.assertFalse(third.exists())
        self.assertEqual(self.calls, [("getFile", "first"), ("GET", "first"),
                                      ("getFile", "second"), ("GET", "second")])
        self.assertEqual(batch._plan, ())
        with self.assertRaises(RuntimeError):
            await batch.save()
        self.assertEqual(len(self.calls), 4)

    async def test_readonly_preflight_every_path_before_first_request(self):
        first = self.root / "missing" / "a"
        existing = self.root / "b"
        existing.write_bytes(b"do not replace")
        batch = bt.FileDownloadBatch(self.bot, [("first", first, 2), ("second", existing, 3)], max_total_size=5)
        with self.assertRaises(FileExistsError):
            await batch.save()
        self.assertEqual(batch.phase, "rejected")
        self.assertEqual(batch.attempted_count, 0)
        self.assertEqual(batch.receipts, ())
        self.assertEqual(existing.read_bytes(), b"do not replace")
        self.assertFalse(first.parent.exists())
        self.assertEqual(self.calls, [])
        blocked = self.root / "blocker"
        blocked.write_bytes(b"still a file")
        batch = bt.FileDownloadBatch(self.bot, [("first", first, 2), ("second", blocked / "b", 3)],
                                    max_total_size=5)
        with self.assertRaises(NotADirectoryError):
            await batch.save()
        self.assertEqual(batch.phase, "rejected")
        self.assertEqual(batch.attempted_count, 0)
        self.assertEqual(self.calls, [])
        self.assertFalse(first.parent.exists())

    async def test_argument_budget_lexical_conflicts_and_anchor_before_await(self):
        a = self.root / "a"
        for plan, total in (
            ([], 0), ([("first", a, 1)] * 33, 40), ([("first", a, True)], 1),
            ([("first", a, -1)], 1), ([("first", a, 2**63)], 2**63-1),
            ([("first", a, 1)], True), ([("first", a, 1)], 0),
            ([("first", a, 1)], 2**63), ([("first", a, 1), ("second", a, 1)], 2),
            ([("first", self.root / "sub" / ".." / "a", 1), ("second", a, 1)], 2),
            ([("first", a, 1), ("second", a / "child", 1)], 2),
            ([("https://example.invalid", a, 1)], 1), ([("attach://bad", a, 1)], 1),
            ([("first", "", 1)], 1), ([("first", _MARKER + "\ud800", 1)], 1),
            ([("x" * 1025, a, 1)], 1), ([("first", "x" * 4097, 1)], 1),
            ([["first", a, 1]], 1),
            ([("first", "😀" * 2500 + str(index), 0) for index in range(32)], 0),
        ):
            with self.assertRaises((TypeError, ValueError)) as caught:
                bt.FileDownloadBatch(self.bot, plan, max_total_size=total)
            self.assertNotIn(_MARKER, str(caught.exception))
        self.assertEqual(self.calls, [])
        self.assertFalse(a.exists())
        # A nonabsolute result from the local path anchor is rejected before
        # any read-only target preflight or native download invocation.
        with patch.object(Path, "absolute", return_value=Path("relative")):
            with self.assertRaisesRegex(ValueError, "anchored to an absolute path"):
                bt.FileDownloadBatch(self.bot, [("first", a, 1)], max_total_size=1)
        self.assertEqual(self.calls, [])
        lexical = self.root / "sub" / ".." / "a"
        uncollapsed = bt.FileDownloadBatch(self.bot, [("first", lexical, 2)], max_total_size=2)
        self.assertEqual(uncollapsed._plan[0][1], lexical.absolute())
        original = Path.cwd()
        try:
            os.chdir(self.root)
            anchored = Path.cwd() / "anchored"
            batch = bt.FileDownloadBatch(self.bot, [("first", "anchored", 2)], max_total_size=2)
        finally:
            os.chdir(original)
        self.assertEqual(self.calls, [])
        receipt, = await batch.save()
        self.assertEqual(receipt.path, anchored)
        self.assertEqual(receipt.path.read_bytes(), b"ab")

    def test_parts_prefix_matches_pathlib_anchors_and_case(self):
        from batoon.file_download_batch import _lexical_parts, _lexically_overlap

        posix = list(map(PurePosixPath, ("/", "//", "/One", "/one", "/one-child",
                                          "/one/child", "/one/child/file", "//one/child",
                                          "/one/../", "/one/../x", "/نسخه/Σ", "/نسخه/σ")))
        windows = list(map(PureWindowsPath, ("C:/", "C:/One", "c:/one/child", "C:/One-child",
                                             "d:/One", "//host/Share/", "//HOST/sHARE/child",
                                             "//other/Share/child", "//?/C:/One", "//?/c:/One/child",
                                             "C:/نسخه/ΟΣ", "C:/نسخه/Ος/file", "C:/نسخه/Οσ/file")))
        for group in (posix, windows):
            for left in group:
                for right in group:
                    expected = left == right or left in right.parents or right in left.parents
                    self.assertEqual(_lexically_overlap(_lexical_parts(left), _lexical_parts(right)),
                                     expected, (left, right))

    async def test_download_plan_only_compares_entire_normalized_parts(self):
        parent = self.root / "a"
        siblings = bt.FileDownloadBatch(self.bot, [("first", parent, 0),
                                                     ("second", self.root / "a-file", 0)], max_total_size=0)
        self.assertEqual(len(siblings._plan), 2)
        child = parent / "deeper" / "file"
        for left, right in ((parent, child), (child, parent), (parent, parent / "x" / "..")):
            with self.assertRaisesRegex(ValueError, "lexically contain one another"):
                bt.FileDownloadBatch(self.bot, [("first", left, 0), ("second", right, 0)], max_total_size=0)
        self.assertEqual(self.calls, [])
        self.assertFalse(parent.exists())

    async def test_pending_duplicate_and_cancel_after_first_local_success(self):
        first, second, third = (self.root / name for name in ("a", "b", "c"))
        entered, resume = asyncio.Event(), asyncio.Event()

        async def download(file_id, target, *, max_size):
            if file_id == "first":
                return target
            if file_id == "second":
                entered.set()
                await resume.wait()
            raise AssertionError("Unexpected subsequent invocation.")

        batch = bt.FileDownloadBatch(self.bot, [("first", first, 2), ("second", second, 2), ("third", third, 0)],
                                    max_total_size=4)
        with patch.object(self.bot, "download_file", side_effect=download) as call:
            task = asyncio.create_task(batch.save())
            try:
                await asyncio.wait_for(entered.wait(), 3)
                self.assertEqual(batch.phase, "saving")
                self.assertEqual(batch.attempted_count, 2)
                self.assertEqual(batch.receipts[0].path, first.absolute())
                with self.assertRaises(RuntimeError):
                    await batch.save()
                task.cancel()
                with self.assertRaises(asyncio.CancelledError):
                    await task
            finally:
                if not task.done():
                    task.cancel()
                    try:
                        await task
                    except asyncio.CancelledError:
                        pass
            self.assertEqual(batch.phase, "uncertain")
            self.assertEqual(batch.attempted_count, 2)
            self.assertEqual(len(batch.receipts), 1)
            self.assertEqual(call.await_count, 2)

    async def test_native_primary_preserved_and_no_delete_of_failed_published_path(self):
        first, second = self.root / "a", self.root / "b"
        primary = OSError("synthetic post-publication cleanup failure")

        async def download(file_id, target, *, max_size):
            target.write_bytes(b"x")
            if file_id == "second":
                raise primary
            return target

        batch = bt.FileDownloadBatch(self.bot, [("first", first, 2), ("second", second, 3)], max_total_size=5)
        with patch.object(self.bot, "download_file", side_effect=download) as call:
            with self.assertRaises(OSError) as caught:
                await batch.save()
            self.assertIs(caught.exception, primary)
            self.assertEqual(batch.phase, "uncertain")
            self.assertEqual(batch.attempted_count, 2)
            self.assertEqual([r.path for r in batch.receipts], [first.absolute()])
            self.assertEqual(first.read_bytes(), b"x")
            self.assertEqual(second.read_bytes(), b"x")
            self.assertEqual(call.await_count, 2)

    async def test_receipt_identity_lifecycle_and_repr(self):
        target = self.root / _MARKER
        class AdaptedBot(bt.Bot):
            pass
        with self.assertRaises(TypeError):
            bt.FileDownloadBatch(AdaptedBot("synthetic", http_client=self.http), [("first", target, 2)], max_total_size=2)
        batch = bt.FileDownloadBatch(self.bot, [("first", target, 2)], max_total_size=2)
        with patch.object(self.bot, "download_file", return_value=self.root / "wrong") as call:
            with self.assertRaises(bt.ResponseError):
                await batch.save()
            self.assertEqual(batch.phase, "uncertain")
            self.assertEqual(batch.receipts, ())
            call.assert_awaited_once()
        batch = bt.FileDownloadBatch(self.bot, [("first", target, 2)], max_total_size=2)
        receipt, = await batch.save()
        self.assertNotIn(_MARKER, repr(batch))
        self.assertNotIn(_MARKER, repr(receipt))
        self.assertNotIn("synthetic-private-token", repr(batch))
        with self.assertRaises(FrozenInstanceError):
            receipt.file_index = 1
        for value in (batch, receipt):
            for operation in (copy.copy, copy.deepcopy, pickle.dumps):
                with self.assertRaises(TypeError):
                    operation(value)
            with self.assertRaises(TypeError):
                value.__setstate__([])
        with self.assertRaises(TypeError):
            batch.__init__(self.bot, [("first", target, 2)], max_total_size=2)
        with self.assertRaises(TypeError):
            receipt.__init__()
        self.assertEqual(batch.receipts, (receipt,))
