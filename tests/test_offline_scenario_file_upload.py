"""Exact ordinary one-file native upload fixtures without live provider calls."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import batoon as bt
from batoon import offline_scenario
from test_offline_network import block_external_network


class OfflineFileUploadTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(block_external_network())
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)

    @staticmethod
    def response(mid=9):
        return {"ok": True, "result": {"message_id": mid, "chat": {"id": 42, "type": "private"},
                                      "date": 1}}

    async def test_ordinary_native_document_and_photo_exact_order_and_bytes_both_providers(self):
        for platform in ("bale", "telegram"):
            scenario = bt.OfflineBotScenario(platform=platform)
            content = b"synthetic receipt\x00\xff"
            file = self.root/"رسید نمونه.pdf"
            file.write_bytes(content)
            photo_content = b"synthetic photo"
            photo = self.root/"photo.jpg"
            photo.write_bytes(photo_content)
            declared = {"caption": "سلام\nرسید 😀", "disable_notification": "true", "chat_id": "42"}
            response = self.response()
            self.assertIs(scenario.expect_file_upload("sendDocument", declared, filename=file.name,
                                                       content=content, response=response), scenario)
            declared.clear()
            response.clear()
            scenario.expect_file_upload("sendPhoto", {"chat_id": "42"}, filename=photo.name,
                                        content=photo_content, response=self.response(10))
            async with scenario.bot() as bot:
                self.assertEqual(scenario.matched_count, 0)
                document = await bot.send_document(42, file, caption="سلام\nرسید 😀", disable_notification=True)
                self.assertEqual(document.message_id, 9)
                picture = await bot.send_photo(42, photo)
                self.assertEqual(picture.message_id, 10)
                self.assertEqual(scenario.matched_count, 2)
            scenario.assert_complete()

    async def test_upload_and_json_and_file_response_keep_one_ordered_script(self):
        for platform in ("bale", "telegram"):
            scenario = bt.OfflineBotScenario(platform=platform)
            file = self.root/"receipt.txt"
            file.write_bytes(b"sample")
            target = self.root/(platform+"-download.txt")
            scenario.expect("getMe", {}, result={"id": 1})
            scenario.expect_file_upload("sendDocument", {"chat_id": "42"}, filename=file.name,
                                        content=b"sample", response=self.response())
            scenario.expect("getFile", {"file_id": "receipt"}, result={"file_path": "samples/receipt"})
            scenario.expect_file_response("samples/receipt", content=b"download")
            async with scenario.bot() as bot:
                self.assertEqual(await bot.get_me(), {"id": 1})
                self.assertEqual((await bot.send_document(42, file)).message_id, 9)
                self.assertEqual(await bot.download_file("receipt", target, max_size=10), target)
                self.assertEqual(target.read_bytes(), b"download")
            self.assertEqual(scenario.matched_count, 4)

    async def test_ordinary_mismatched_fields_order_filename_and_bytes_are_sticky(self):
        path = self.root/"SYNTHETIC_PRIVATE.pdf"
        path.write_bytes(b"SYNTHETIC_PRIVATE_BYTES")
        scenarios = (
            ({"caption": "expected", "chat_id": "42"}, path.name, b"SYNTHETIC_PRIVATE_BYTES"),
            ({"chat_id": "42", "caption": "actual"}, path.name, b"SYNTHETIC_PRIVATE_BYTES"),
            ({"caption": "actual", "chat_id": "42"}, "different.pdf", b"SYNTHETIC_PRIVATE_BYTES"),
            ({"caption": "actual", "chat_id": "42"}, path.name, b"wrong bytes"),
        )
        for platform in ("bale", "telegram"):
            for fields, name, content in scenarios:
                scenario = bt.OfflineBotScenario(platform=platform)
                scenario.expect_file_upload("sendDocument", fields, filename=name,
                                            content=content, response=self.response())
                with self.assertRaisesRegex(AssertionError, "upload fields or file differ") as caught:
                    async with scenario.bot() as bot:
                        # Even if a handler catches the ordinary mismatch,
                        # a normal scenario exit must still fail.
                        with self.assertRaises(AssertionError):
                            await bot.send_document(42, path, caption="actual")
                self.assertNotIn("SYNTHETIC_PRIVATE", str(caught.exception))
                self.assertNotIn("SYNTHETIC_PRIVATE", repr(scenario))
                self.assertEqual((scenario.matched_count, scenario.remaining_count), (0, 1))

    async def test_explicit_api_failure_matches_one_upload_and_does_not_replay(self):
        path = self.root/"receipt.pdf"
        path.write_bytes(b"receipt")
        for platform in ("bale", "telegram"):
            scenario = bt.OfflineBotScenario(platform=platform)
            scenario.expect_file_upload("sendDocument", {"chat_id": "42"}, filename=path.name,
                                        content=b"receipt", status_code=400,
                                        response={"ok": False, "description": "synthetic rejected"})
            async with scenario.bot() as bot:
                with self.assertRaises(bt.APIError) as caught:
                    await bot.send_document(42, path)
                self.assertEqual(caught.exception.status_code, 400)
                self.assertEqual(scenario.matched_count, 1)
            self.assertEqual(scenario.remaining_count, 0)

    async def test_no_implicit_file_access_or_request_on_registration_and_no_missing_expectation(self):
        scenario = bt.OfflineBotScenario()
        with patch.object(Path, "open", side_effect=AssertionError("no file reads")):
            scenario.expect_file_upload("sendDocument", {"chat_id": "42"}, filename="not-opened.pdf",
                                        content=b"fixture", response=self.response())
        self.assertEqual(scenario.matched_count, 0)
        with self.assertRaisesRegex(AssertionError, "unconsumed"):
            async with scenario.bot():
                pass
        with self.assertRaises(RuntimeError):
            scenario.expect_file_upload("sendDocument", {"chat_id": "42"}, filename="not-opened.pdf",
                                        content=b"fixture", response=self.response())

    def test_registration_scope_simple_fields_and_fixture_caps(self):
        scenario = bt.OfflineBotScenario()
        valid = {"filename": "receipt.pdf", "content": b"x", "response": self.response()}
        for method, fields, changes, error in (
            ("sendMediaGroup", {"chat_id": "42"}, {}, ValueError),
            ("uploadStickerFile", {"chat_id": "42"}, {}, ValueError),
            ("sendVideoNote", {"chat_id": "42"}, {}, ValueError),
            ("sendDocument", {}, {}, ValueError),
            ("sendDocument", {"caption": "example"}, {}, ValueError),
            ("sendDocument", {"chat_id": 42}, {}, TypeError),
            ("sendDocument", {"chat_id": "42", "document": "filename"}, {}, ValueError),
            ("sendPhoto", {"chat_id": "42", "bad name": "x"}, {}, ValueError),
            ("sendPhoto", {"chat_id": "42", "caption": "x"*offline_scenario._MAX_UPLOAD_FIELD_BYTES}, {}, ValueError),
            ("sendPhoto", {"chat_id": "42"}, {"filename": "folder/file.jpg"}, ValueError),
            ("sendDocument", {"chat_id": "42"}, {"content": bytearray(b"x")}, TypeError),
            ("sendDocument", {"chat_id": "42"}, {"content": b"x"*(offline_scenario._MAX_UPLOAD_CONTENT_BYTES+1)}, ValueError),
            ("sendDocument", {"chat_id": "42"}, {"response": []}, TypeError),
            ("sendDocument", {"chat_id": "42"}, {"status_code": 199}, ValueError),
        ):
            with self.assertRaises(error):
                scenario.expect_file_upload(method, fields, **(valid | changes))
            self.assertEqual(scenario.remaining_count, 0)

        # The new file bytes and declared field/response sizes participate in
        # the existing combined expectation capacity. No partial append.
        chunk = b"x" * offline_scenario._MAX_UPLOAD_CONTENT_BYTES
        for _ in range(15):
            scenario.expect_file_upload("sendPhoto", {"chat_id": "42"}, filename="photo.jpg",
                                        content=chunk, response=self.response())
        with self.assertRaisesRegex(ValueError, "combined fixture byte limit"):
            scenario.expect_file_upload("sendPhoto", {"chat_id": "42"}, filename="photo.jpg",
                                        content=chunk, response=self.response())
        self.assertEqual(scenario.remaining_count, 15)
