import unittest
from unittest.mock import AsyncMock
import batoon as bt


def ids(name):
    return {"file_id":name,"file_unique_id":name+"-u"}


class MediaFileSizeTests(unittest.TestCase):
    def setUp(self):
        self.bot=AsyncMock(spec=bt.Bot)

    def message(self,**fields):
        return bt.Message.from_dict(self.bot,{"message_id":2,"chat":{"id":42},**fields})

    def test_native_size_fields_and_best_photo(self):
        cases=(
            ("photo",[{**ids("small"),"width":10,"height":10,"file_size":90}, {**ids("best"),"width":20,"height":20,"file_size":12}],12),
            ("video",{**ids("v"),"width":10,"height":10,"duration":1,"file_size":13},13),
            ("document",{**ids("d"),"file_size":0},0),
            ("audio",{**ids("a"),"duration":1,"file_size":14},14),
            ("animation",{**ids("an"),"width":10,"height":10,"duration":1,"file_size":15},15),
            ("sticker",{**ids("s"),"width":10,"height":10,"type":"regular","file_size":16},16),
            ("voice",{**ids("vo"),"file_size":17},None),
        )
        for kind,raw,size in cases:
            m=self.message(**{kind:raw})
            self.assertEqual(m.media_file_size(kind),size)
            self.assertEqual(m.media_file_size(),size)
        self.assertEqual(self.bot.mock_calls,[])

    def test_ambiguity_missing_and_no_raw_fallback(self):
        multi=self.message(document={**ids("d"),"file_size":7},audio={**ids("a"),"duration":1,"file_size":7})
        self.assertIsNone(multi.media_file_size())
        self.assertEqual(multi.media_file_size("document"),7)
        self.assertEqual(multi.media_file_size("audio"),7)
        self.assertIsNone(multi.media_file_size("photo"))
        self.assertIsNone(self.message().media_file_size())
        for bad in (None,True,-1,"7",7.0,{}):
            self.assertIsNone(self.message(document={**ids("d"),"file_size":bad}).media_file_size())
        self.assertIsNone(self.message(document={"file_id":"incomplete","file_size":12}).media_file_size())
        self.assertIsNone(self.message(photo=[{**ids("small"),"width":10,"height":10,"file_size":12},
                                                {**ids("best"),"width":20,"height":20}]).media_file_size())
        self.assertEqual(self.bot.mock_calls,[])

    def test_selector_validation_before_native_selection(self):
        class Custom(bt.Message):
            @property
            def best_photo(self):
                raise AssertionError("Invalid kind must not inspect attachments.")
        m=Custom(2,bt.Chat(42),None,{},self.bot)
        for bad in (True,7,[]):
            with self.assertRaises(TypeError):
                m.media_file_size(bad)
        for bad in ("", "DOCUMENT", "unknown"):
            with self.assertRaises(ValueError):
                m.media_file_size(bad)

    def test_malformed_custom_typed_size_does_not_match_bool_alias(self):
        class Custom(bt.Message):
            @property
            def document(self):
                return bt.Document("file","unique",file_size=True)
        m=Custom(2,bt.Chat(42),None,{},self.bot)
        self.assertEqual(m.media_file_id(),"file")
        self.assertIsNone(m.media_file_size())
