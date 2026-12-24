import unittest
from unittest.mock import AsyncMock
import batoon as bt

def ids(value):
    return {"file_id":value,"file_unique_id":"SYNTHETIC_UNIQUE"}

class MediaFileIDTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.bot=AsyncMock(spec=bt.Bot)

    def message(self, **fields):
        return bt.Message.from_dict(self.bot,{"message_id":2,"chat":{"id":42},**fields})

    def test_all_native_kinds_and_best_photo(self):
        cases=(
            ("photo",[{**ids("small"),"width":10,"height":10},{**ids("best"),"width":20,"height":20}],"best"),
            ("video",{**ids("video"),"width":10,"height":10,"duration":1},"video"),
            ("document",ids("document"),"document"),
            ("audio",{**ids("audio"),"duration":1},"audio"),
            ("voice",ids("voice"),"voice"),
            ("animation",{**ids("animation"),"width":10,"height":10,"duration":1},"animation"),
            ("sticker",{**ids("sticker"),"width":10,"height":10,"type":"regular"},"sticker"),
        )
        for kind, raw, expected in cases:
            m=self.message(**{kind:raw})
            self.assertEqual(m.media_types,(kind,))
            self.assertEqual(m.media_file_id(),expected)
            self.assertEqual(m.media_file_id(kind),expected)
        self.assertEqual(self.bot.mock_calls,[])

    def test_missing_ambiguous_and_explicit_kind(self):
        empty=self.message(text="file-like text")
        self.assertIsNone(empty.media_file_id())
        self.assertIsNone(empty.media_file_id("document"))
        multi=self.message(document=ids("same"),voice=ids("same"))
        self.assertEqual(multi.media_types,("document","voice"))
        self.assertIsNone(multi.media_file_id())
        self.assertEqual(multi.media_file_id("document"),"same")
        self.assertEqual(multi.media_file_id("voice"),"same")
        self.assertIsNone(multi.media_file_id("photo"))
        both=self.message(document=ids("doc"),animation={**ids("anim"),"width":10,"height":10,"duration":1})
        self.assertIsNone(both.media_file_id())
        self.assertEqual(both.media_file_id("document"),"doc")
        self.assertEqual(both.media_file_id("animation"),"anim")

    def test_malformed_native_metadata_never_falls_back_to_other_fields(self):
        for bad in (None,True,""," ","https://example.invalid/x","attach://x","PRIVATE\ud800"):
            m=self.message(document=ids(bad),caption="FILE",reply_to_message={"message_id":3,"chat":{"id":42},"document":ids("other")})
            self.assertIsNone(m.media_file_id())
            self.assertIsNone(m.media_file_id("document"))
        self.assertIsNone(self.message(document={"file_id":"missing-unique"}).media_file_id())
        self.assertEqual(self.bot.mock_calls,[])

    def test_selector_validation_before_candidate_read(self):
        class Custom(bt.Message):
            def _media_candidates(self):
                raise AssertionError("Invalid selector must not inspect candidates.")
        m=Custom(2,bt.Chat(42),None,{},self.bot)
        for bad in (True,7,[]):
            with self.assertRaises(TypeError):
                m.media_file_id(bad)
        for bad in ("", "PHOTO", "unsupported"):
            with self.assertRaises(ValueError):
                m.media_file_id(bad)

    async def test_old_download_error_contract_unchanged(self):
        for m in (self.message(),self.message(document=ids("d"),voice=ids("v"))):
            with self.assertRaises(ValueError):
                await m.download_media("synthetic.bin")
        with self.assertRaises(ValueError):
            await self.message(document=ids("d")).download_media("synthetic.bin",kind="voice")
        self.assertEqual(self.bot.mock_calls,[])
