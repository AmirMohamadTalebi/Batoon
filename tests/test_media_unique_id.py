import unittest
from unittest.mock import AsyncMock
import batoon as bt

def ids(value, unique):
    return {"file_id":value,"file_unique_id":unique}

class MediaUniqueIDTests(unittest.TestCase):
    def setUp(self):
        self.bot=AsyncMock(spec=bt.Bot)

    def message(self, **fields):
        return bt.Message.from_dict(self.bot,{"message_id":2,"chat":{"id":42},**fields})

    def test_native_all_kinds_and_best_photo_same_selection(self):
        cases=(
            ("photo",[{**ids("small","small-u"),"width":10,"height":10},{**ids("best","best-u"),"width":20,"height":20}],"best","best-u"),
            ("video",{**ids("v","v-u"),"width":10,"height":10,"duration":1},"v","v-u"),
            ("document",ids("d","d-u"),"d","d-u"),
            ("audio",{**ids("a","a-u"),"duration":1},"a","a-u"),
            ("voice",ids("vo","vo-u"),"vo","vo-u"),
            ("animation",{**ids("an","an-u"),"width":10,"height":10,"duration":1},"an","an-u"),
            ("sticker",{**ids("s","s-u"),"width":10,"height":10,"type":"regular"},"s","s-u"),
        )
        for kind, raw, file_id, unique in cases:
            m=self.message(**{kind:raw})
            self.assertEqual(m.media_file_id(kind),file_id)
            self.assertEqual(m.media_unique_id(kind),unique)
            self.assertEqual(m.media_unique_id(),unique)
        self.assertEqual(self.bot.mock_calls,[])

    def test_ambiguity_by_kind_even_same_unique_value(self):
        multi=self.message(document=ids("one","same-u"),voice=ids("two","same-u"))
        self.assertIsNone(multi.media_unique_id())
        self.assertEqual(multi.media_unique_id("document"),"same-u")
        self.assertEqual(multi.media_unique_id("voice"),"same-u")
        self.assertIsNone(multi.media_unique_id("photo"))
        self.assertIsNone(self.message().media_unique_id())

    def test_missing_malformed_native_ids_no_fallback(self):
        for bad in (None,True,""," ","PRIVATE\ud800"):
            m=self.message(document=ids("file",bad),reply_to_message={"message_id":3,"chat":{"id":42},"document":ids("other","other-u")})
            self.assertIsNone(m.media_unique_id())
            self.assertIsNone(m.media_unique_id("document"))
            self.assertIsNone(m.media_file_id())
        self.assertIsNone(self.message(document=ids("attach://x","valid-u")).media_unique_id())
        self.assertEqual(self.bot.mock_calls,[])

    def test_selector_validation_first(self):
        class Custom(bt.Message):
            @property
            def best_photo(self):
                raise AssertionError("Invalid selector must not inspect attachments.")
        m=Custom(2,bt.Chat(42),None,{},self.bot)
        for bad in (True,7,[]):
            with self.assertRaises(TypeError):
                m.media_unique_id(bad)
        for bad in ("", "DOCUMENT", "unknown"):
            with self.assertRaises(ValueError):
                m.media_unique_id(bad)

    def test_existing_custom_file_id_seam_and_invalid_typed_unique(self):
        class CustomCandidates(bt.Message):
            def _media_candidates(self):
                yield "document", "custom-file-id"
            def _media_attachments(self):
                raise AssertionError("New private name must not override native selection.")
        m=CustomCandidates(2,bt.Chat(42),None,{},self.bot)
        self.assertEqual(m.media_file_id(),"custom-file-id")
        self.assertEqual(m.media_types,("document",))
        self.assertIsNone(m.media_unique_id())
        class CustomDocument(bt.Message):
            @property
            def document(self):
                return bt.Document("file-id", "")
        m=CustomDocument(2,bt.Chat(42),None,{},self.bot)
        self.assertEqual(m.media_file_id(),"file-id")
        self.assertIsNone(m.media_unique_id())
