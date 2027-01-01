"""Ordinary native one-file media fixtures beyond documents and photos."""

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import batoon as bt
from test_offline_network import block_external_network


class OfflineMediaUploadTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(block_external_network())
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)

    @staticmethod
    def response(mid):
        return {"ok": True, "result": {"message_id": mid, "date": 1,
                                      "chat": {"id": 42, "type": "private"}}}

    def fixture(self, filename, content):
        path = self.root / filename
        path.write_bytes(content)
        return path

    async def test_existing_native_media_methods_match_one_ordered_scenario_both_platforms(self):
        video = self.fixture("lesson.mp4", b"synthetic video")
        audio = self.fixture("درس.mp3", b"synthetic audio")
        voice = self.fixture("voice.ogg", b"synthetic voice")
        animation = self.fixture("lesson.gif", b"synthetic animation")
        sticker = self.fixture("sticker.webp", b"synthetic sticker")
        for platform in ("bale", "telegram"):
            with self.subTest(platform=platform):
                scenario = bt.OfflineBotScenario(platform=platform)
                reply = ({"reply_to_message_id": "3"} if platform == "bale"
                         else {"reply_parameters": '{"message_id": 3}'})
                cases = (
                    ("sendVideo", video, {"caption": "فیلم", "chat_id": "42"}, b"synthetic video"),
                    ("sendAudio", audio, {"caption": "درس", **reply, "chat_id": "42"}, b"synthetic audio"),
                    ("sendVoice", voice, {"caption": "صدا", "chat_id": "42"}, b"synthetic voice"),
                    ("sendAnimation", animation, {"chat_id": "42"}, b"synthetic animation"),
                    ("sendSticker", sticker, {"chat_id": "42"}, b"synthetic sticker"),
                )
                for number, (method, path, fields, content) in enumerate(cases, 11):
                    self.assertIs(scenario.expect_file_upload(
                        method, fields, filename=path.name, content=content, response=self.response(number),
                    ), scenario)
                async with scenario.bot() as bot:
                    results = (
                        await bot.send_video(42, video, caption="فیلم"),
                        await bot.send_audio(42, audio, caption="درس", reply_to_message_id=3),
                        await bot.send_voice(42, voice, caption="صدا"),
                        await bot.send_animation(42, animation),
                        await bot.send_sticker(42, sticker),
                    )
                    self.assertEqual(tuple(result.message_id for result in results),
                                     (11, 12, 13, 14, 15))
                scenario.assert_complete()
                self.assertEqual((scenario.matched_count, scenario.remaining_count), (5, 0))

    async def test_wrong_media_method_and_content_keep_sticky_order(self):
        audio = self.fixture("lesson.mp3", b"actual audio")
        for platform in ("bale", "telegram"):
            with self.subTest(platform=platform):
                for expected_method, content, reason in (
                    ("sendVideo", b"actual audio", "unexpected upload request method or destination"),
                    ("sendAudio", b"different", "upload fields or file differ"),
                ):
                    scenario = bt.OfflineBotScenario(platform=platform)
                    scenario.expect_file_upload(expected_method, {"chat_id": "42"}, filename=audio.name,
                                                content=content, response=self.response(1))
                    with self.assertRaisesRegex(AssertionError, reason):
                        async with scenario.bot() as bot:
                            with self.assertRaisesRegex(AssertionError, reason):
                                await bot.send_audio(42, audio)
                    self.assertEqual((scenario.matched_count, scenario.remaining_count), (0, 1))

    async def test_provider_error_remains_single_matched_native_upload(self):
        voice = self.fixture("voice.ogg", b"synthetic voice")
        for platform in ("bale", "telegram"):
            scenario = bt.OfflineBotScenario(platform=platform)
            scenario.expect_file_upload("sendVoice", {"chat_id": "42"}, filename=voice.name,
                                        content=b"synthetic voice", status_code=400,
                                        response={"ok": False, "description": "Synthetic rejection"})
            async with scenario.bot() as bot:
                with self.assertRaises(bt.APIError) as caught:
                    await bot.send_voice(42, voice)
                self.assertEqual(caught.exception.status_code, 400)
            self.assertEqual((scenario.matched_count, scenario.remaining_count), (1, 0))

    def test_allowlist_keeps_file_field_and_combined_cap_contract(self):
        for method, field in (
            ("sendVideo", "video"), ("sendAudio", "audio"), ("sendVoice", "voice"),
            ("sendAnimation", "animation"), ("sendSticker", "sticker"),
        ):
            scenario = bt.OfflineBotScenario()
            with self.assertRaisesRegex(ValueError, "distinct simple field names"):
                scenario.expect_file_upload(method, {"chat_id": "42", field: "identifier"},
                                            filename="fixture.bin", content=b"x", response=self.response(1))
            self.assertEqual(scenario.remaining_count, 0)
            with self.assertRaisesRegex(ValueError, "content exceeds"):
                scenario.expect_file_upload(method, {"chat_id": "42"}, filename="fixture.bin",
                                            content=b"x"*(512*1024+1), response=self.response(1))
            self.assertEqual(scenario.remaining_count, 0)
        for method in ("sendMediaGroup", "uploadStickerFile", "sendVideoNote", "editMessageMedia"):
            scenario = bt.OfflineBotScenario()
            with self.assertRaises(ValueError):
                scenario.expect_file_upload(method, {"chat_id": "42"}, filename="fixture.bin",
                                            content=b"x", response=self.response(1))
            self.assertEqual(scenario.remaining_count, 0)
