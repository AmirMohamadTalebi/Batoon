"""Read-only preview of already anchored native file download targets."""
from contextlib import chdir
import copy
from dataclasses import FrozenInstanceError
from pathlib import Path
import pickle
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import batoon as bt
from test_offline_network import block_external_network


class FileDownloadPreviewTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(block_external_network())
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).absolute()

    async def test_exact_anchored_targets_and_caps_both_providers_then_explicit_save(self):
        for platform in ("bale", "telegram"):
            origin = self.root / platform
            origin.mkdir()
            (origin / "nested").mkdir()
            other = origin / "different"
            other.mkdir()
            scenario = bt.OfflineBotScenario(platform=platform)
            scenario.expect("getFile", {"file_id": "SYNTHETIC_PRIVATE_FIRST"},
                            result={"file_path": "files/first"})
            scenario.expect_file_response("files/first", content=b"ab")
            scenario.expect("getFile", {"file_id": "SYNTHETIC_PRIVATE_SECOND"},
                            result={"file_path": "files/second"})
            scenario.expect_file_response("files/second", content=b"")
            async with scenario.bot() as bot:
                supplied = [("SYNTHETIC_PRIVATE_FIRST", "receipt.pdf", 5),
                            ("SYNTHETIC_PRIVATE_SECOND", Path("nested") / "empty.txt", 0)]
                with chdir(origin):
                    batch = bt.FileDownloadBatch(bot, supplied, max_total_size=10)
                supplied.clear()
                expected = ((origin / "receipt.pdf", 5), (origin / "nested" / "empty.txt", 0))
                with chdir(other), patch.object(Path, "stat", side_effect=AssertionError("no stat")), \
                     patch.object(Path, "open", side_effect=AssertionError("no file access")), \
                     patch.object(Path, "absolute", side_effect=AssertionError("no re-anchoring")), \
                     patch("batoon.file_download_batch._checked_download_target",
                           side_effect=AssertionError("no preflight")):
                    preview = batch.preview()
                self.assertEqual(preview.targets, expected)
                self.assertEqual(preview.file_count, 2)
                self.assertEqual(preview.reserved_total_max_size, 5)  # Not the configured limit10.
                self.assertEqual(batch.progress, bt.FileDownloadProgress("idle", 2, 0, 0))
                self.assertEqual(scenario.matched_count, 0)
                self.assertNotIn("SYNTHETIC_PRIVATE", repr(preview))
                self.assertNotIn(str(origin), repr(preview))
                self.assertFalse(expected[0][0].exists())
                self.assertFalse(expected[1][0].exists())
                self.assertEqual(batch.preview(), preview)
                # Save explicitly outside the preparation cwd; native plan stays anchored.
                receipts = await batch.save()
                self.assertEqual([(row.path, row.reserved_max_size) for row in receipts], list(expected))
                self.assertEqual(expected[0][0].read_bytes(), b"ab")
                self.assertEqual(expected[1][0].read_bytes(), b"")
                self.assertFalse((other/"receipt.pdf").exists())
                with self.assertRaises(RuntimeError):
                    batch.preview()
                self.assertEqual(batch._plan, ())
                self.assertEqual(preview.targets, expected)
                self.assertEqual(batch.progress, bt.FileDownloadProgress("complete", 2, 2, 2))
            self.assertEqual(scenario.matched_count, 4)

    async def test_native_message_and_album_preparation_yield_same_explicit_preview(self):
        for platform in ("bale", "telegram"):
            scenario = bt.OfflineBotScenario(platform=platform)
            async with scenario.bot() as bot:
                message = bt.Message.from_dict(bot, {"message_id": 3, "date": 1,
                    "chat": {"id": 42, "type": "private"}, "media_group_id": "album",
                    "photo": [{"file_id": "SYNTHETIC_PRIVATE_PHOTO", "file_unique_id": "unique",
                               "width": 10, "height": 20}],
                    "document": {"file_id": "SYNTHETIC_PRIVATE_DOCUMENT", "file_unique_id": "document"},
                })
                target1, target2 = self.root/"one.jpg", self.root/"two.pdf"
                selected = bt.FileDownloadBatch.from_messages(bot, [
                    (message, "photo", target1, 12), (message, "document", target2, 20),
                ], max_total_size=32)
                self.assertEqual(selected.preview().targets, ((target1, 12), (target2, 20)))
                buffer = bt.MediaGroupBuffer()
                photo = message.best_photo
                assert photo is not None
                buffer.collect(message, attachment=photo)
                album = buffer.prepare_download_batch(bot, chat_id=42, media_group_id="album",
                                                       targets={3: (target1, 12)}, max_total_size=12)
                self.assertEqual(album.preview().targets, ((target1, 12),))
                self.assertEqual(album.preview().reserved_total_max_size, 12)
                self.assertEqual(len(buffer.peek(chat_id=42, media_group_id="album")), 1)
                self.assertFalse(target1.exists())
                self.assertFalse(target2.exists())
            self.assertEqual(scenario.matched_count, 0)

    async def test_immutable_explicit_path_snapshot_no_file_ids_and_no_restore(self):
        scenario = bt.OfflineBotScenario()
        async with scenario.bot() as bot:
            target = self.root / "SYNTHETIC_PRIVATE_DESTINATION"
            batch = bt.FileDownloadBatch(bot, [("SYNTHETIC_PRIVATE_ID", target, 7)], max_total_size=10)
            preview = batch.preview()
            self.assertEqual(preview.targets, ((target, 7),))
            self.assertFalse(hasattr(preview, "file_id"))
            self.assertFalse(hasattr(preview, "_bot"))
            self.assertNotIn("SYNTHETIC_PRIVATE", repr(preview))
            self.assertEqual(repr(preview), "FileDownloadPreview(file_count=1, reserved_total_max_size=7)")
            with self.assertRaises(FrozenInstanceError):
                preview.targets = ()
            with self.assertRaises(TypeError):
                bt.FileDownloadPreview()
            with self.assertRaises(TypeError):
                preview.__init__()
            self.assertIs(copy.copy(preview), preview)
            self.assertIs(copy.deepcopy(preview), preview)
            with self.assertRaises(TypeError):
                pickle.dumps(preview)
            with self.assertRaises(TypeError):
                preview.__setstate__(())
            self.assertEqual(batch.preview(), preview)
            self.assertFalse(target.exists())
        self.assertEqual(scenario.matched_count, 0)

    async def test_partial_failure_no_replay_and_releases_original_plan(self):
        for platform in ("bale", "telegram"):
            target1, target2, target3 = (self.root/(platform+name) for name in ("-one", "-two", "-three"))
            scenario = bt.OfflineBotScenario(platform=platform)
            scenario.expect("getFile", {"file_id": "first"}, result={"file_path": "files/first"})
            scenario.expect_file_response("files/first", content=b"one")
            scenario.expect("getFile", {"file_id": "second"}, result={"file_path": "files/second"})
            scenario.expect_file_response("files/second", content=b"over-budget")
            async with scenario.bot() as bot:
                batch = bt.FileDownloadBatch(bot, [("first", target1, 3), ("second", target2, 2),
                                                    ("third", target3, 10)], max_total_size=15)
                preview = batch.preview()
                self.assertEqual(preview.targets, ((target1, 3), (target2, 2), (target3, 10)))
                with self.assertRaises(bt.FileTooLargeError):
                    await batch.save()
                self.assertEqual(batch.progress, bt.FileDownloadProgress("uncertain", 3, 2, 1))
                self.assertEqual([(r.path, r.reserved_max_size) for r in batch.receipts], [(target1, 3)])
                self.assertEqual(target1.read_bytes(), b"one")
                self.assertFalse(target2.exists())
                self.assertFalse(target3.exists())
                self.assertEqual(batch._plan, ())
                with self.assertRaises(RuntimeError):
                    batch.preview()
                with self.assertRaises(RuntimeError):
                    await batch.save()
                self.assertEqual(preview.reserved_total_max_size, 15)
            self.assertEqual(scenario.matched_count, 4)

    async def test_preview_does_not_preflight_existing_target_and_is_unavailable_after_rejection(self):
        scenario = bt.OfflineBotScenario()
        target = self.root/"already-existing"
        target.write_bytes(b"keep me")
        async with scenario.bot() as bot:
            batch = bt.FileDownloadBatch(bot, [("file", target, 7)], max_total_size=7)
            preview = batch.preview()
            self.assertEqual(preview.targets, ((target, 7),))
            with self.assertRaises(FileExistsError):
                await batch.save()
            self.assertEqual(batch.progress, bt.FileDownloadProgress("rejected", 1, 0, 0))
            self.assertEqual(batch._plan, ())
            with self.assertRaises(RuntimeError):
                batch.preview()
            self.assertEqual(target.read_bytes(), b"keep me")
            self.assertEqual(preview.targets, ((target, 7),))
        self.assertEqual(scenario.matched_count, 0)

    async def test_preview_is_native_only_and_unavailable_during_checking(self):
        from batoon.file_download_batch import _checked_download_target
        class CustomBatch(bt.FileDownloadBatch):
            pass
        target = self.root/"native"
        scenario = bt.OfflineBotScenario()
        scenario.expect("getFile", {"file_id": "file"}, result={"file_path": "files/file"})
        scenario.expect_file_response("files/file", content=b"ok")
        async with scenario.bot() as bot:
            custom = CustomBatch(bot, [("file", self.root/"custom", 2)], max_total_size=2)
            with self.assertRaises(TypeError):
                custom.preview()
            batch = bt.FileDownloadBatch(bot, [("file", target, 2)], max_total_size=2)
            def check(path):
                self.assertEqual(batch.phase, "checking")
                with self.assertRaises(RuntimeError):
                    batch.preview()
                return _checked_download_target(path)
            with patch("batoon.file_download_batch._checked_download_target", side_effect=check):
                await batch.save()
            self.assertEqual(target.read_bytes(), b"ok")
        self.assertEqual(scenario.matched_count, 2)
