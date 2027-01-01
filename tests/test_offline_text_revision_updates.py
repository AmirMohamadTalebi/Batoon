"""Pure synthetic original and edited text fixtures for offline routing."""
import unittest
from unittest.mock import patch

import batoon as bt
from test_offline_network import block_external_network


class OfflineTextRevisionUpdatesTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(block_external_network())

    def coords(self):
        return dict(update_id=1,message_id=8,chat_id=42,user_id=7,reply_to_message_id=9)

    async def test_original_and_edits_route_to_distinct_native_handlers(self):
        for platform in ("bale","telegram"):
            script=bt.OfflineBotScenario(platform=platform)
            seen=[]
            async with script.bot() as bot:
                app=bt.App(bot)
                def observe(kind,message):
                    self.assertEqual((message.message_id,message.chat_id,message.sender_id),(8,42,7))
                    self.assertEqual(message.date,1)
                    self.assertEqual(message.sender.first_name,"Synthetic")
                    self.assertFalse(message.sender.is_bot)
                    self.assertEqual(message.reply_to_message.message_id,9)
                    self.assertEqual(message.reply_to_message.chat_id,42)
                    self.assertIsNone(message.reply_to_message.text)
                    seen.append((kind,message.text,message.update_id,message.edit_date))

                @app.on_message(bt.filters.text)
                async def initial(message):
                    observe("normal",message)

                @app.on_edited_message(bt.filters.text)
                async def revised(message):
                    observe("edited",message)

                updates=script.text_revision_updates("مداد",edits=[(2,2,"دفتر"),(3,2,"کتاب 😀")],
                                                    **self.coords())
                self.assertEqual(seen,[])
                self.assertEqual(script.matched_count,0)
                expected=("message","edited_message","edited_message")
                self.assertEqual(tuple(app.parse_update(x).kind for x in updates),expected)
                for payload in updates:
                    await app.dispatch(payload)
                self.assertEqual(seen,[
                    ("normal","مداد",1,None),
                    ("edited","دفتر",2,2),
                    ("edited","کتاب 😀",3,2)])
                self.assertEqual((script.matched_count,script.remaining_count),(0,0))

    def test_same_coordinates_and_independent_nested_dictionaries(self):
        edits=[(2,2,"edited"),(3,3,"edited")]
        build=bt.OfflineBotScenario.text_revision_updates
        result=build("original",edits=edits,**self.coords())
        other=build("original",edits=tuple(edits),**self.coords())
        def expected_message(text):
            return {"message_id":8,"date":1,"chat":{"id":42,"type":"private"},
                "from":{"id":7,"first_name":"Synthetic","is_bot":False},"text":text,
                "reply_to_message":{"message_id":9,"date":1,"chat":{"id":42,"type":"private"}}}
        expected=(
            {"update_id":1,"message":expected_message("original")},
            {"update_id":2,"edited_message":expected_message("edited")|{"edit_date":2}},
            {"update_id":3,"edited_message":expected_message("edited")|{"edit_date":3}},
        )
        self.assertEqual(result,expected)
        self.assertEqual(other,expected)
        self.assertIsNot(result,other)
        edits.clear()
        result[0]["message"]["chat"]["id"]=999
        result[0]["message"]["from"]["id"]=999
        result[1]["edited_message"]["reply_to_message"]["chat"]["id"]=999
        self.assertEqual(result[2],expected[2])
        self.assertEqual(other,expected)
        self.assertEqual(result[1]["edited_message"]["chat"]["id"],42)
        assert all(bt.inspect_update_payload(p).kind in ("message","edited_message") for p in other)

    def test_reuse_native_text_validation_and_coordinate_bounds(self):
        build=bt.OfflineBotScenario.text_revision_updates
        with patch.object(bt.OfflineBotScenario,"text_update",wraps=bt.OfflineBotScenario.text_update) as shared:
            result=build("original",edits=[(2,2,"next")],**self.coords())
            self.assertEqual(shared.call_count,2)
            self.assertEqual(shared.call_args_list[0].kwargs,self.coords())
            self.assertEqual(shared.call_args_list[1].kwargs,self.coords()|{"update_id":2})
            self.assertIsNotNone(result)
        for key,value in (("update_id",-1),("update_id",2**63),("message_id",0),
                          ("message_id",2**63),("chat_id",0),("chat_id",2**52),("user_id",0),
                          ("user_id",2**52),("reply_to_message_id",8),("reply_to_message_id",0)):
            with self.assertRaises(ValueError):
                build("original",edits=[(2,2,"next")],**(self.coords()|{key:value}))
        for key in self.coords():
            with self.assertRaises(TypeError):
                build("original",edits=[(2,2,"next")],**(self.coords()|{key:True}))
        for text in ("", " \n\t", "x"*4097,"😀"*2049,"\ud800","a\x00b"):
            with self.assertRaises(ValueError):
                build(text,edits=[(2,2,"next")],**self.coords())
            with self.assertRaises(ValueError):
                build("original",edits=[(2,2,text)],**self.coords())
        self.assertEqual(build("😀"*2048,edits=[(2,2,"x"*4096)],**self.coords())[1]["edited_message"]["text"],"x"*4096)
        with self.assertRaises(TypeError):
            build("original",edits=[(2,2,123)],**self.coords())

    def test_edit_count_tuple_shape_ids_dates_and_upper_boundary(self):
        build=bt.OfflineBotScenario.text_revision_updates
        class TupleSubclass(tuple): pass
        class ListSubclass(list): pass
        for edits in (None, {}, ListSubclass([(2,2,"edit")]), [[2,2,"edit"]],
                      [TupleSubclass((2,2,"edit"))]):
            with self.assertRaises(TypeError):
                build("initial",edits=edits,**self.coords())
        for edits in ([],[(2,2)],[(2,2,"a","extra")],
                      [(i+2,i+2,"edit") for i in range(17)]):
            with self.assertRaises(ValueError):
                build("initial",edits=edits,**self.coords())
        for value in (False,1.0,"2"):
            for edits in ([(value,2,"edit")],[(2,value,"edit")]):
                with self.assertRaises(TypeError):
                    build("initial",edits=edits,**self.coords())
        for edits in ([(1,2,"edit")],[(0,2,"edit")],[(2**63,2,"edit")],[(2,1,"edit")],
                      [(2,2**63,"edit")],[(2,3,"edit"),(2,3,"edit")],
                      [(3,3,"edit"),(2,4,"edit")],[(2,3,"edit"),(3,2,"edit")]):
            with self.assertRaises(ValueError):
                build("initial",edits=edits,**self.coords())
        seq=build("initial",edits=[(i+2,2,"edit") for i in range(16)],**self.coords())
        self.assertEqual(len(seq),17)
        maxval=2**63-1
        sequence=build("initial",edits=[(maxval,maxval,"end")],
                       **(self.coords()|{"update_id":maxval-1,"reply_to_message_id":None}))
        self.assertEqual(sequence[-1]["update_id"],maxval)
        self.assertEqual(sequence[-1]["edited_message"]["edit_date"],maxval)
        self.assertNotIn("reply_to_message",sequence[-1]["edited_message"])

    def test_factory_does_not_register_consume_or_seal_steps(self):
        script=bt.OfflineBotScenario()
        script.expect("getUpdates",{"limit":1},result=[])
        script.text_revision_updates("initial",edits=[(2,2,"edit")],**self.coords())
        self.assertEqual((script.matched_count,script.remaining_count),(0,1))
        script.expect("getUpdates",{"limit":2},result=[])
        self.assertEqual((script.matched_count,script.remaining_count),(0,2))


if __name__ == "__main__":
    unittest.main()
