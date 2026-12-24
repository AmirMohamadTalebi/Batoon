import unittest
from unittest.mock import AsyncMock
import batoon as bt

def ids(kind):
    return {"file_id":kind,"file_unique_id":kind+"-u"}
PHOTO={**ids("photo"),"width":10,"height":10}
VIDEO={**ids("video"),"width":10,"height":10,"duration":1}
ANIMATION={**ids("animation"),"width":10,"height":10,"duration":1}

class MediaTypesFilterTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.bot=AsyncMock(spec=bt.Bot)
        self.app=bt.App(self.bot)

    def message(self, **fields):
        return bt.Message.from_dict(self.bot,{"message_id":2,"chat":{"id":42},**fields})

    def test_subset_and_exact_set_order_independent(self):
        one=self.message(document=ids("document"))
        multi=self.message(document=ids("document"),video=VIDEO)
        self.assertTrue(bt.filters.media_types("document").matches(one))
        self.assertTrue(bt.filters.media_types("document").matches(multi))
        self.assertFalse(bt.filters.media_types("document",exact=True).matches(multi))
        self.assertTrue(bt.filters.media_types("video","document",exact=True).matches(multi))
        self.assertFalse(bt.filters.media_types("video","document").matches(one))
        self.assertFalse(bt.filters.media_types("document").matches(self.message()))
        group=self.message(photo=[PHOTO,{**PHOTO,"width":20,"height":20}])
        self.assertTrue(bt.filters.media_types("photo",exact=True).matches(group))
        both=self.message(document=ids("document"),animation=ANIMATION)
        self.assertTrue(bt.filters.media_types("animation","document",exact=True).matches(both))
        self.assertEqual(self.bot.mock_calls,[])

    def test_no_raw_or_nested_fallback_and_legacy_filter_unchanged(self):
        malformed=self.message(document={"file_id":"missing-unique"})
        self.assertFalse(bt.filters.media_types("document").matches(malformed))
        self.assertTrue(bt.filters.document.matches(malformed))
        nested=self.message(reply_to_message={"message_id":3,"chat":{"id":42},"document":ids("other")})
        self.assertFalse(bt.filters.media_types("document").matches(nested))
        for bad in (None,True,"", "https://example.invalid/x", "attach://x", "PRIVATE\ud800"):
            self.assertFalse(bt.filters.media_types("document").matches(self.message(document={"file_id":bad,"file_unique_id":"u"})))

    def test_configuration_and_uncalled_factory_guard(self):
        for kinds in ((),("document","document"),("unsupported",),("DOCUMENT",),tuple(["document"]*8)):
            with self.assertRaises(ValueError):
                bt.filters.media_types(*kinds)
        for kinds in ((True,),([],),(None,)):
            with self.assertRaises(TypeError):
                bt.filters.media_types(*kinds)
        with self.assertRaises(TypeError):
            bt.filters.media_types("document",exact=1)
        with self.assertRaisesRegex(TypeError,"uncalled filter factory"):
            self.app.on_message(bt.filters.media_types)
        with self.assertRaisesRegex(TypeError,"does not accept message filters"):
            self.app.on_callback(bt.filters.media_types)

    def test_custom_malformed_inventory_false_and_read_once(self):
        class StrSubclass(str):
            pass
        class TupleSubclass(tuple):
            pass
        class Custom(bt.Message):
            reads=0
            result=()
            @property
            def media_types(self):
                type(self).reads+=1
                return type(self).result
        m=Custom(2,bt.Chat(42),None,{},self.bot)
        f=bt.filters.media_types("document")
        for bad in (None,True,["document"],TupleSubclass(("document",)),("document",True),
                    ("document", "document"),("document","unknown"),(StrSubclass("document"),),tuple(["document"]*8)):
            Custom.result=bad
            before=Custom.reads
            self.assertFalse(f.matches(m))
            self.assertEqual(Custom.reads,before+1)
        Custom.result=("document","video")
        self.assertTrue(f.matches(m))
        self.assertFalse(bt.filters.media_types("document",exact=True).matches(m))

    async def test_real_document_only_route_and_fallback(self):
        selected,fallback=AsyncMock(),AsyncMock()
        self.app.on_message(bt.filters.media_types("document",exact=True))(selected)
        self.app.on_message(fallback)
        for raw in (self.message(document=ids("document")).raw,
                    self.message(document=ids("document"),video=VIDEO).raw,
                    self.message(document={"file_id":"incomplete"}).raw):
            await self.app.dispatch({"update_id":1,"message":raw})
        selected.assert_awaited_once()
        self.assertEqual(fallback.await_count,2)
        self.assertEqual(self.bot.mock_calls,[])
