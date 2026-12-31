"""Immutable choice pagination, revisioned navigation and exact mocked wire use."""
import copy
import json
import pickle
import unittest

import batoon as bt
import httpx
from test_offline_network import block_external_network


class InlineChoicePagerTests(unittest.IsolatedAsyncioTestCase):
    async def test_exact_first_middle_last_and_navigation_only_revision(self):
        pager = bt.InlineChoicePager(
            {"a":"چای","b":"قهوه","c":"آب","d":"آب","e":"شیر"},
            item_namespace="product", navigation_namespace="pages", revision=7,
            page_size=2, columns=2, previous_text="قبلی",next_text="بعدی",
        )
        self.assertEqual((pager.page_count,pager.item_count,pager.revision),(3,5,7))
        first,middle,last=pager.page(),pager.page(2),pager.page(3)
        self.assertEqual((first.number,middle.number,last.number),(1,2,3))
        self.assertEqual((first.page_count,middle.page_count,last.page_count),(3,3,3))
        self.assertEqual((first.item_keys,middle.item_keys,last.item_keys),(("a","b"),("c","d"),("e",)))
        self.assertEqual(first.keyboard().to_dict(),{"inline_keyboard":[[
            {"text":"چای","callback_data":"product:a"},{"text":"قهوه","callback_data":"product:b"}],
            [{"text":"بعدی","callback_data":"pages:7:2"}],
        ]})
        self.assertEqual(middle.keyboard().to_dict(),{"inline_keyboard":[[
            {"text":"آب","callback_data":"product:c"},{"text":"آب","callback_data":"product:d"}],
            [{"text":"قبلی","callback_data":"pages:7:1"},{"text":"بعدی","callback_data":"pages:7:3"}],
        ]})
        self.assertEqual(last.keyboard().to_dict(),{"inline_keyboard":[[
            {"text":"شیر","callback_data":"product:e"}],[{"text":"قبلی","callback_data":"pages:7:2"}],
        ]})
        self.assertEqual(pager.decode_navigation("pages:7:3").value,3)
        for data,reason in (("pages:6:2","stale"),("pages:7:4","out_of_range"),
                            ("pages:7:0","out_of_range"),("pages:7:02","malformed"),
                            ("product:a","malformed"),("PRIVATE","malformed"),(None,"malformed")):
            result=pager.decode_navigation(data)
            self.assertEqual((result.value,result.reason),(None,reason))
            self.assertNotIn("PRIVATE",repr(result))
        self.assertEqual(pager.decode_item("product:e"),"e")
        self.assertIsNone(pager.decode_item("product:unknown"))
        self.assertIsNone(pager.decode_item("pages:7:2"))
        refreshed=bt.InlineChoicePager([("e","Milk"),("b","Coffee"),("c","Water")],
            item_namespace="product",navigation_namespace="pages",revision=8,page_size=1)
        self.assertEqual(refreshed.decode_navigation("pages:7:2").reason,"stale")
        self.assertEqual(refreshed.page(1).keyboard().to_dict()["inline_keyboard"][0][0]["callback_data"],"product:e")
        self.assertEqual(refreshed.decode_item("product:e"),"e")
        self.assertIsNone(refreshed.decode_item("product:a"))
        self.assertIsNone(pager.decode_item("product:e:extra"))

    async def test_page_layout_matches_native_reference_across_sizes_and_columns(self):
        for count in (1,2,5,8,17,64):
            items={str(i):f"Item {i}" for i in range(count)}
            buttons=[bt.InlineButton.callback_group(label,"item",key) for key,label in items.items()]
            for size in (1,2,7,8,64):
                pages=(count+size-1)//size
                codec=bt.CallbackRevision("page",revision=1,minimum=1,maximum=pages)
                for columns in (1,2,4):
                    pager=bt.InlineChoicePager(items,item_namespace="item",navigation_namespace="page",
                                                revision=1,page_size=size,columns=columns)
                    self.assertEqual(pager.page_count,pages)
                    self.assertEqual(tuple(key for page_number in range(1,pages+1) for key in pager.page(page_number).item_keys),
                                     tuple(items))
                    for number in range(1,pages+1):
                        native=bt.InlineKeyboard.paginate_revisioned(buttons,codec=codec,page=number,
                                                                      page_size=size,columns=columns)
                        self.assertEqual(pager.page(number).keyboard().to_dict(),native.to_dict())

    async def test_configuration_and_native_page_size_limits(self):
        class BadDict(dict):
            pass
        class BadKey(str):
            pass
        kwargs={"item_namespace":"items","navigation_namespace":"pages","revision":1}
        for choices,error in (({},ValueError),([],ValueError),((),ValueError),
                              ({"": "label"},ValueError),({" ":"label"},ValueError),
                              ({"x":" "},ValueError),({BadKey("x"):"x"},TypeError),
                              (BadDict(x="x"),TypeError),([["x","x"]],TypeError),
                              ([("PRIVATE","a"),("PRIVATE","b")],ValueError),
                              ([("a","x"),("b",12)],TypeError),({"x":"PRIVATE\ud800"},ValueError),
                              ({"x":"a"*4097},ValueError),({str(i):"a" for i in range(257)},ValueError),
                              ({str(i):"😀"*4096 for i in range(33)},ValueError)):
            with self.subTest(error=error),self.assertRaises(error) as caught:
                bt.InlineChoicePager(choices,**kwargs)
            self.assertNotIn("PRIVATE",str(caught.exception))
        for options,error in (({"navigation_namespace":"items"},ValueError),
                              ({"item_namespace":"a:b"},ValueError),({"revision":True},TypeError),
                              ({"revision":-1},ValueError),({"navigation_namespace":"x"*62},ValueError),
                              ({"page_size":0},ValueError),({"page_size":257},ValueError),
                              ({"page_size":True},TypeError),({"columns":5},ValueError),
                              ({"previous_text":" "},ValueError),({"next_text":"😀"*4097},ValueError)):
            with self.assertRaises(error):
                bt.InlineChoicePager({"a":"A"},**(kwargs|options))
        with self.assertRaises(ValueError):
            bt.InlineChoicePager({"ش"*30:"A"},item_namespace="xxxx",navigation_namespace="pages",revision=1)
        exact=bt.InlineChoicePager({str(i):"X" for i in range(256)},**kwargs,page_size=256,columns=4)
        self.assertEqual(len(exact.page().keyboard().to_dict()["inline_keyboard"]),64)
        self.assertEqual(exact.page_count,1)
        with self.assertRaises(ValueError):
            bt.InlineChoicePager({str(i):"X" for i in range(256)},**kwargs,page_size=255,columns=4)
        # A navigation row counts against the native row budget.
        with self.assertRaises(ValueError):
            bt.InlineChoicePager({str(i):"X" for i in range(65)},**kwargs,page_size=64,columns=1)
        valid=bt.InlineChoicePager({str(i):"X" for i in range(65)},**kwargs,page_size=63,columns=1)
        self.assertEqual(len(valid.page().keyboard().to_dict()["inline_keyboard"]),64)
        for number,data_type in ((0,ValueError),(3,ValueError),(-1,ValueError),(True,TypeError),
                                 ("1",TypeError)):
            with self.assertRaises(data_type):
                valid.page(number)

    async def test_detached_fresh_keyboard_and_private_repr(self):
        choices=[("PRIVATE-ITEM","PRIVATE-LABEL"),("other","نام")]
        pager=bt.InlineChoicePager(choices,item_namespace="PRIVATE-GROUP",navigation_namespace="pages",
                                    revision=2,page_size=1)
        choices.clear()
        first=pager.page()
        wire=first.keyboard().to_dict()
        original=first.keyboard()
        first_button=original._rows[0].buttons[0]
        object.__setattr__(first_button,"callback_data","changed")
        original.row(bt.InlineButton.callback("a","b"))
        self.assertEqual(first.keyboard().to_dict(),wire)
        self.assertIs(copy.copy(first),first)
        self.assertIs(copy.deepcopy(first),first)
        self.assertIs(copy.copy(pager),pager)
        self.assertIs(copy.deepcopy(pager),pager)
        for value in (first,pager):
            self.assertNotIn("PRIVATE",repr(value))
            with self.assertRaises(TypeError):
                pickle.dumps(value)
        with self.assertRaises(TypeError):
            bt.InlineChoicePage()
        with self.assertRaises(TypeError):
            pager.__init__({},item_namespace="a",navigation_namespace="b",revision=0)
        self.assertEqual(first.item_keys,("PRIVATE-ITEM",))

    async def test_actual_mocked_send_edit_and_group_dispatch_with_explicit_guards(self):
        self.enterContext(block_external_network())
        calls=[]
        def respond(request):
            method=request.url.path.rsplit("/",1)[-1]
            body=json.loads(request.content)
            calls.append((method,body))
            if method=="sendMessage":
                return httpx.Response(200,json={"ok":True,"result":{
                    "message_id":55,"date":2,"chat":{"id":-42,"type":"group"},
                }})
            if method=="editMessageReplyMarkup":
                return httpx.Response(200,json={"ok":True,"result":True})
            self.fail("Unexpected mock provider operation")

        async with httpx.AsyncClient(transport=httpx.MockTransport(respond),trust_env=False) as http:
            for provider in ("bale","telegram"):
                calls.clear()
                bot=bt.Bot("42:SYNTHETIC_PAGER" if provider=="telegram" else "SYNTHETIC_PAGER",
                           platform=provider,http_client=http)
                app=bt.App(bot)
                pager=bt.InlineChoicePager({"tea":"Tea","coffee":"Coffee","bread":"Bread"},
                    item_namespace="product",navigation_namespace="pages",revision=3,page_size=2)
                await bot.send_text(-42,"Choose",reply_markup=pager.page().keyboard())
                self.assertEqual(len(calls),1)
                self.assertEqual(calls[0],("sendMessage",{"chat_id":-42,"text":"Choose",
                                                        "reply_markup":pager.page().keyboard().to_dict()}))
                selections=[]
                rejected=[]
                def owned(cb):
                    return cb.chat_id==-42 and cb.message_id==55 and cb.sender_id==7

                @app.callback_group("pages")
                async def page(cb,value):
                    if not owned(cb):
                        rejected.append("wrong")
                        return
                    parsed=pager.decode_navigation(cb.data)
                    if not parsed.ok:
                        rejected.append(parsed.reason)
                        return
                    await cb.edit_reply_markup(pager.page(parsed.value).keyboard())

                @app.callback_group("product")
                async def item(cb,value):
                    if owned(cb):
                        key=pager.decode_item(cb.data)
                        if key is not None:
                            selections.append(key)

                for i,(data,user) in enumerate((("pages:3:2",7),("pages:2:2",7),
                                               ("pages:3:3",7),("pages:3:1",9),
                                               ("product:bread",7),("product:absent",7),
                                               ("product:coffee",9)),start=1):
                    await app.dispatch({"update_id":i,"callback_query":{
                        "id":f"synthetic-{i}","data":data,
                        "from":{"id":user,"is_bot":False,"first_name":"Synthetic"},
                        "message":{"message_id":55,"date":2,"chat":{"id":-42,"type":"group"}},
                    }})
                self.assertEqual(rejected,["stale","out_of_range","wrong"])
                self.assertEqual(selections,["bread"])
                self.assertEqual(len(calls),2)
                self.assertEqual(calls[1],("editMessageReplyMarkup",{
                    "chat_id":-42,"message_id":55,"reply_markup":pager.page(2).keyboard().to_dict(),
                }))
