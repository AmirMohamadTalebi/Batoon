"""Pure synthetic incoming photo metadata for ordinary offline routing tests."""
import unittest
from unittest.mock import patch

import batoon as bt
from test_offline_network import block_external_network


class OfflinePhotoUpdateTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(block_external_network())

    def coords(self):
        return dict(update_id=1, message_id=2, chat_id=42, user_id=7)

    def variants(self):
        return [
            bt.PhotoSize("synthetic-small","synthetic-small-unique",320,240,1200),
            bt.PhotoSize("synthetic-large","synthetic-large-unique",640,480),
        ]

    async def test_photo_caption_routing_and_local_selection_both_platforms(self):
        for platform in ("bale", "telegram"):
            scene = bt.OfflineBotScenario(platform=platform)
            variants = self.variants()
            seen = []
            async with scene.bot() as bot:
                app = bt.App(bot)

                @app.on_message(bt.filters.ordinary_text)
                async def ordinary(message):
                    seen.append("ordinary")

                @app.on_message(bt.filters.text)
                async def text(message):
                    seen.append("text")

                @app.on_message(bt.filters.photo & bt.filters.caption("درس 😀"))
                async def photo(message):
                    seen.append("photo")
                    self.assertEqual((message.sender_id,message.chat_id,message.message_id), (7,42,2))
                    self.assertEqual(message.update_id,1)
                    self.assertEqual(message.sender.first_name,"Synthetic")
                    self.assertFalse(message.sender.is_bot)
                    self.assertIsNone(message.text)
                    self.assertEqual(message.caption,"درس 😀")
                    self.assertEqual(message.photo,tuple(variants))
                    self.assertEqual(message.choose_photo(),variants[1])
                    self.assertEqual(message.choose_photo(max_width=320),variants[0])
                    self.assertEqual(message.choose_photo(max_size=1200),variants[0])
                    self.assertEqual(message.reply_to_message.message_id,9)
                    self.assertIsNone(message.reply_to_message.text)
                    self.assertFalse(bt.filters.ordinary_text.matches(message))
                    self.assertFalse(bt.filters.text.matches(message))
                    self.assertTrue(bt.filters.photo.matches(message))

                payload = scene.photo_update(variants,caption="درس 😀",
                                             reply_to_message_id=9,**self.coords())
                self.assertEqual(seen,[])
                self.assertEqual(scene.matched_count,0)
                self.assertEqual(app.parse_update(payload).kind,"message")
                await app.dispatch(payload)
                self.assertEqual(seen,["photo"])
                # Empty caption is a present literal, unlike missing caption.
                empty = bt.Message.from_dict(bot,scene.photo_update(
                    variants,caption="",**self.coords())["message"])
                missing = bt.Message.from_dict(bot,scene.photo_update(
                    variants,**self.coords())["message"])
                self.assertEqual(empty.caption,"")
                self.assertIsNone(missing.caption)
                self.assertEqual((scene.matched_count,scene.remaining_count),(0,0))

    def test_exact_shape_order_and_fresh_material(self):
        variants = self.variants()
        coords = self.coords() | {"reply_to_message_id": 9}
        factory = bt.OfflineBotScenario.photo_update
        payload = factory(variants,caption="",**coords)
        other = factory(tuple(variants),caption="",**coords)
        expected = {
            "update_id":1,"message":{
                "message_id":2,"date":1,"chat":{"id":42,"type":"private"},
                "from":{"id":7,"first_name":"Synthetic","is_bot":False},
                "reply_to_message":{"message_id":9,"date":1,"chat":{"id":42,"type":"private"}},
                "photo":[{"file_id":"synthetic-small","file_unique_id":"synthetic-small-unique",
                          "width":320,"height":240,"file_size":1200},
                         {"file_id":"synthetic-large","file_unique_id":"synthetic-large-unique",
                          "width":640,"height":480}],"caption":"",
            },
        }
        self.assertEqual(payload,expected)
        self.assertEqual(other,expected)
        self.assertIsNot(payload,other)
        variants.clear()
        payload["message"]["photo"][0]["file_id"]="changed"
        payload["message"]["chat"]["id"]=999
        payload["message"]["from"]["id"]=888
        self.assertEqual(payload["message"]["reply_to_message"]["chat"]["id"],42)
        self.assertEqual(other,expected)
        self.assertNotIn("caption",factory(self.variants(),**coords)["message"])
        self.assertEqual(bt.inspect_update_payload(other).kind,"message")
        self.assertEqual(bt.OfflineBotScenario.text_update(
            "/start",**self.coords())["message"]["text"],"/start")

    def test_literal_caption_bounds_and_no_extra_fields(self):
        build=bt.OfflineBotScenario.photo_update
        for text in (""," ","\t\r\n","line\nnext","a"*1024,"😀"*512):
            payload=build(self.variants(),caption=text,**self.coords())["message"]
            self.assertEqual(payload["caption"],text)
            self.assertEqual(set(payload),{"message_id","date","chat","from","photo","caption"})
        for text in ("a"*1025,"😀"*513,"\ud800","bad\x00text","bad\x7ftext"):
            with self.assertRaises(ValueError):
                build(self.variants(),caption=text,**self.coords())
        for text in (False,123,b"caption"):
            with self.assertRaises(TypeError):
                build(self.variants(),caption=text,**self.coords())

    def test_native_variants_and_synthetic_identifier_boundaries(self):
        build=bt.OfflineBotScenario.photo_update
        make=lambda **changes: bt.PhotoSize(**(dict(file_id="synthetic-id",
            file_unique_id="synthetic-unique",width=320,height=240,file_size=None)|changes))
        for key in ("file_id","file_unique_id"):
            for text in ("actual-id","synthetic-","synthetic-/path","synthetic-https://example.invalid",
                         "synthetic-أ","synthetic-a ","synthetic-a\n","synthetic-"+ "x"*119):
                with self.assertRaises(ValueError):
                    build([make(**{key:text})],**self.coords())
            for value in (None,1,False):
                with self.assertRaises(TypeError):
                    build([make(**{key:value})],**self.coords())
            max_id="synthetic-"+"x"*118
            self.assertEqual(build([make(**{key:max_id})],**self.coords())["message"]["photo"][0][key],max_id)
        for key in ("width","height"):
            for value in (-1,0,2**31):
                with self.assertRaises(ValueError):
                    build([make(**{key:value})],**self.coords())
            for value in (True,1.0,"320"):
                with self.assertRaises(TypeError):
                    build([make(**{key:value})],**self.coords())
        for value in (-1,2**63):
            with self.assertRaises(ValueError):
                build([make(file_size=value)],**self.coords())
        for value in (True,"1",1.0):
            with self.assertRaises(TypeError):
                build([make(file_size=value)],**self.coords())
        photos=build([make(width=2**31-1,height=2**31-1,file_size=2**63-1),
                      make(file_size=0)],**self.coords())["message"]["photo"]
        self.assertEqual(photos[0]["file_size"],2**63-1)
        self.assertEqual(photos[1]["file_size"],0)
        for count in (0,17):
            with self.assertRaises(ValueError):
                build([make()]*count,**self.coords())
        self.assertEqual(len(build([make()]*16,**self.coords())["message"]["photo"]),16)
        class NativeSubclass(bt.PhotoSize):
            pass
        for bad in ({"file_id":"synthetic-id"},[{}],[NativeSubclass("synthetic-a","synthetic-b",1,1)]):
            with self.assertRaises(TypeError):
                build(bad,**self.coords())

    def test_exact_text_factory_coordinate_rules_and_expectations(self):
        scene=bt.OfflineBotScenario()
        with patch.object(bt.OfflineBotScenario,"text_update",wraps=bt.OfflineBotScenario.text_update) as shared:
            scene.photo_update(self.variants(),reply_to_message_id=9,**self.coords())
            shared.assert_called_once_with("Synthetic",reply_to_message_id=9,**self.coords())
        for name,value in (("update_id",-1),("update_id",2**63),("message_id",0),
                           ("message_id",2**63),("chat_id",0),("chat_id",2**52),
                           ("user_id",0),("user_id",2**52),("reply_to_message_id",2),
                           ("reply_to_message_id",0)):
            with self.assertRaises(ValueError):
                scene.photo_update(self.variants(),**(self.coords()|{name:value}))
        for name in ("update_id","message_id","chat_id","user_id","reply_to_message_id"):
            with self.assertRaises(TypeError):
                scene.photo_update(self.variants(),**(self.coords()|{name:True}))
        scene.expect("getUpdates",{"limit":1},result=[])
        scene.photo_update(self.variants(),**self.coords())
        self.assertEqual((scene.matched_count,scene.remaining_count),(0,1))
        scene.expect("getUpdates",{"limit":2},result=[])
        self.assertEqual((scene.matched_count,scene.remaining_count),(0,2))


if __name__ == "__main__":
    unittest.main()
