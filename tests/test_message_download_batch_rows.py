"""Explicit multi-message batch preparation against native offline downloads."""
from dataclasses import replace
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import batoon as bt
import httpx
from test_offline_network import block_external_network


def media(name, **fields):
    return {"file_id": name, "file_unique_id": name + "-not-download-id", **fields}


def message(bot, number=1, **fields):
    return bt.Message.from_dict(bot, {
        "message_id": number, "chat": {"id": -42, "type": "group"}, "date": 1, **fields,
    })


class MultiMessageDownloadTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.enterContext(block_external_network())
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.calls = []

        def respond(request):
            if request.method == "POST" and request.url.path.endswith("/getFile"):
                file_id = json.loads(request.content)["file_id"]
                self.calls.append(("getFile", file_id))
                return httpx.Response(200, json={"ok": True, "result": {"file_id": file_id,
                    "file_unique_id": "not-download-id", "file_path": "media/" + file_id}})
            if request.method == "GET":
                file_id = request.url.path.rsplit("/", 1)[-1]
                self.calls.append(("GET", file_id))
                return httpx.Response(200, content=file_id.encode("ascii"))
            raise AssertionError("unexpected request")

        self.http = httpx.AsyncClient(transport=httpx.MockTransport(respond), trust_env=False)
        self.addAsyncCleanup(self.http.aclose)
        self.bots = (
            bt.Bot("SYNTHETIC_BALE", http_client=self.http),
            bt.Bot("1:SYNTHETIC_TELEGRAM", platform="telegram", http_client=self.http),
        )

    async def test_all_seven_native_kinds_multiple_messages_order_detachment_and_explicit_save(self):
        for index, bot in enumerate(self.bots):
            folder = self.root / str(index)
            a = message(bot, 1, photo=[media("small", width=1, height=1),
                media("best", width=5, height=5), media("tie", width=5, height=5),
                {"file_id": "invalid"}], document=media("doc"))
            b = message(bot, 2, video=media("vid", width=3, height=3, duration=1),
                        voice=media("voice"), audio=media("audio", duration=2))
            c = message(bot, 3, animation=media("ani", width=1, height=1, duration=1),
                        sticker=media("sticker", type="regular", width=2, height=2))
            choices = ((b, "voice", "voice"), (a, "document", "doc"),
                       (c, "sticker", "sticker"), (a, "photo", "best"),
                       (b, "video", "vid"), (c, "animation", "ani"), (b, "audio", "audio"))
            rows = [(msg, kind, folder / str(i), len(name)) for i, (msg, kind, name) in enumerate(choices)]
            paths = [row[2] for row in rows]
            expected_ids = [name for _, _, name in choices]
            inspected = []
            original = bt.Message.inspect_media

            def inspect(msg):
                inspected.append(id(msg))
                return original(msg)

            begin = len(self.calls)
            with patch.object(bt.Message, "inspect_media", inspect), patch.object(
                Path, "stat", side_effect=AssertionError("no target stat while preparing")
            ):
                batch = bt.FileDownloadBatch.from_messages(bot, rows, max_total_size=sum(map(len, expected_ids)))
            self.assertEqual(inspected, [id(b), id(a), id(c)])
            self.assertEqual(batch.progress, bt.FileDownloadProgress("idle", 7, 0, 0))
            self.assertFalse(folder.exists())
            self.assertEqual(len(self.calls), begin)
            self.assertNotIn("voice", repr(batch))
            rows.clear()
            for m in (a, b, c):
                m.raw.clear()
            receipts = await batch.save()
            self.assertEqual(batch.progress, bt.FileDownloadProgress("complete", 7, 7, 7))
            self.assertEqual([r.path for r in receipts], paths)
            self.assertEqual([r.reserved_max_size for r in receipts], list(map(len, expected_ids)))
            self.assertEqual([p.read_bytes() for p in paths], [name.encode() for name in expected_ids])
            self.assertEqual(self.calls[begin:], [(action, name) for name in expected_ids
                                                  for action in ("getFile", "GET")])

    async def test_existing_path_rejects_before_request_and_partial_failure_never_replays(self):
        for i, bot in enumerate(self.bots):
            a, b, c = [message(bot, j, document=media(name)) for j, name in
                       enumerate(("one", "oversize", "later"), 1)]
            folder = self.root / f"failure-{i}"
            folder.mkdir()
            existing = folder / "existing"
            existing.write_bytes(b"keep")
            first = folder / "first"
            before = len(self.calls)
            bad = bt.FileDownloadBatch.from_messages(bot, ((a, "document", first, 3),
                (b, "document", existing, 8)), max_total_size=11)
            with self.assertRaises(FileExistsError):
                await bad.save()
            self.assertEqual(bad.progress, bt.FileDownloadProgress("rejected", 2, 0, 0))
            self.assertFalse(first.exists())
            self.assertEqual(existing.read_bytes(), b"keep")
            self.assertEqual(len(self.calls), before)
            second, third = folder / "second", folder / "third"
            batch = bt.FileDownloadBatch.from_messages(bot, ((a, "document", first, 3),
                (b, "document", second, 2), (c, "document", third, 5)), max_total_size=10)
            with self.assertRaises(bt.FileTooLargeError):
                await batch.save()
            self.assertEqual(batch.progress, bt.FileDownloadProgress("uncertain", 3, 2, 1))
            self.assertEqual(first.read_bytes(), b"one")
            self.assertFalse(second.exists())
            self.assertFalse(third.exists())
            self.assertEqual(self.calls[before:], [("getFile", "one"), ("GET", "one"),
                                                   ("getFile", "oversize"), ("GET", "oversize")])
            with self.assertRaises(RuntimeError):
                await batch.save()
            self.assertEqual(len(self.calls), before + 4)

    def test_invalid_selection_rows_kind_paths_sizes_and_foreign_bot_rejected_atomically(self):
        bot, other = self.bots
        a = message(bot, document=media("doc"))
        b = message(other, document=media("foreign"))
        foreign_same_provider = bt.Bot("SYNTHETIC_BALE", http_client=self.http)
        c = message(foreign_same_provider, document=media("foreign_same"))
        name = self.root / "private-marker"
        row = (a, "document", name, 3)
        cases = (
            ([], 10), ([row] * 33, 1000), ([list(row)], 3), ([row[:-1]], 3),
            ([row, (b, "document", name / "child", 1)], 4),
            ([(c, "document", name, 3)], 3), ([(a, "photo", name, 3)], 3),
            ([(a, "PRIVATE", name, 3)], 3), ([(a, None, name, 3)], 3),
            ([(a, "document", name, True)], 3), ([(a, "document", name, -1)], 3),
            ([(a, "document", "", 3)], 3), ([row], 2), ([row], True),
            ([row, row], 6), ([row, (a, "document", name / "sub", 3)], 6),
            ([(None, "document", name, 3)], 3),
        )
        for rows, total in cases:
            with self.assertRaises((TypeError, ValueError)) as caught:
                bt.FileDownloadBatch.from_messages(bot, rows, max_total_size=total)
            self.assertNotIn("private-marker", str(caught.exception))
            self.assertNotIn("PRIVATE", str(caught.exception))
        self.assertEqual(self.calls, [])
        self.assertFalse(name.exists())

    def test_malformed_raw_inventory_and_coordinates_and_hostile_objects(self):
        class HostileDict(dict):
            def get(self, *_):
                raise AssertionError("custom mapping accessed")
        class HostileList(list):
            def __len__(self):
                raise AssertionError("custom list accessed")
        class HostileText(str):
            def strip(self):
                raise AssertionError("custom text accessed")
        class Hostile:
            @property
            def __class__(self):
                raise AssertionError("custom object accessed")
        for bot in self.bots:
            a = message(bot, document=media("doc"))
            path = self.root / "file"
            broken = (
                replace(a, raw=HostileDict(a.raw)), replace(a, raw={**a.raw, "chat": HostileDict(a.raw["chat"])}),
                replace(a, raw={**a.raw, "message_id": 9}), replace(a, message_id=True),
                replace(a, chat=bt.Chat(-43, "group")), replace(a, chat=bt.Chat(-42, "channel")),
                replace(a, raw={**a.raw, "document": HostileDict(a.raw["document"])}),
                replace(a, raw={**a.raw, "document": media(HostileText("doc"))}),
                replace(a, raw={**a.raw, "document": {"file_id": Hostile(), "file_unique_id": "x"}}),
                replace(a, raw={**a.raw, "photo": HostileList()}),
                replace(a, raw={**a.raw, "photo": [Hostile()]}),
                replace(a, raw={**a.raw, "animation": media("a", width=1, height=1, duration=1,
                                                           thumbnail=HostileDict())}),
                replace(a, raw={**a.raw, "photo": [media("x", width=1, height=1)] * 129}),
                replace(a, raw={**a.raw, "document": media("http://example.invalid/a")}),
                replace(a, raw={**a.raw, "document": media("attach://bad")}),
                replace(a, raw={**a.raw, "document": media("x" * 1025)}),
                replace(a, raw={**a.raw, "document": media("x\ud800")}),
                replace(a, raw={**a.raw, "document": {"file_unique_id": "only-unique"}}),
                object.__new__(bt.Message),
            )
            for source in broken:
                with self.assertRaises((TypeError, ValueError)):
                    bt.FileDownloadBatch.from_messages(bot, [(source, "document", path, 5)], max_total_size=5)
        tg = self.bots[1]
        for special in ({"business_connection_id": "special"}, {"guest_query_id": None},
                        {"direct_messages_topic": {}}, {"ephemeral_message_id": 8},
                        {"message_thread_id": True}):
            a = message(tg, document=media("doc"), **special)
            with self.assertRaises((TypeError, ValueError)):
                bt.FileDownloadBatch.from_messages(tg, [(a, "document", self.root / "x", 5)], max_total_size=5)
        self.assertEqual(self.calls, [])

    async def test_duplicate_native_file_ids_distinct_paths_and_row_limit(self):
        bot = self.bots[0]
        a = message(bot, document=media("doc"))
        rows = [(a, "document", self.root / f"file-{i}", 3) for i in range(32)]
        batch = bt.FileDownloadBatch.from_messages(bot, rows, max_total_size=96)
        self.assertEqual(batch.progress.planned_count, 32)
        self.assertEqual(self.calls, [])
        receipts = await batch.save()
        self.assertEqual(len(receipts), 32)
        self.assertEqual(self.calls, [("getFile", "doc"), ("GET", "doc")] * 32)
