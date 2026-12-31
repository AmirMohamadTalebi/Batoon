"""Paging preserves global multi-selection rules and native wire revision."""
import copy
import json
import pickle
import unittest

import batoon as bt
import httpx
from test_offline_network import block_external_network


def menu():
    return bt.InlineMultiSelect({5:"چای",91:"نان",200:"قهوه",300:"شیر",500:"پنیر"},
                                namespace="items", revision=3, minimum=2, maximum=3, selected=(91,))


class InlineMultiSelectPagesTests(unittest.IsolatedAsyncioTestCase):
    def test_global_selection_across_pages_bounds_and_revision(self):
        current=menu()
        pages=current.pages(navigation_namespace="pages",page_size=2)
        self.assertEqual((pages.page_count,pages.revision),(3,3))
        self.assertEqual(pages.page(1).item_ids,(5,91))
        self.assertEqual(pages.page(1).selected_ids,(91,))
        self.assertEqual(pages.page(2).item_ids,(200,300))
        self.assertEqual(pages.page(2).selected_ids,())
        self.assertEqual(pages.page(3).item_ids,(500,))
        self.assertEqual(pages.decode_navigation("pages:3:2").value,2)
        self.assertFalse(current.ready)
        moved=current.toggle("items:3:200",next_revision=4).menu
        self.assertEqual(moved.selected,(91,200))
        self.assertTrue(moved.ready)
        next_pages=moved.pages(navigation_namespace="pages",page_size=2)
        self.assertEqual(next_pages.page(1).selected_ids,(91,))
        self.assertEqual(next_pages.page(2).selected_ids,(200,))
        self.assertEqual(next_pages.decode_navigation("pages:3:2").reason,"stale")
        self.assertEqual(moved.toggle("items:3:5",next_revision=5).reason,"stale")
        self.assertEqual(pages.page(2).selected_ids,())
        self.assertEqual(current.selected,(91,))
        third=moved.toggle("items:4:500",next_revision=5).menu
        self.assertEqual(third.selected,(91,200,500))
        self.assertEqual(third.toggle("items:5:5",next_revision=6).reason,"selection_limit")
        fourth=third.toggle("items:5:91",next_revision=6).menu
        self.assertEqual(fourth.selected,(200,500))
        self.assertTrue(fourth.ready)
        fifth=fourth.toggle("items:6:200",next_revision=7).menu
        self.assertEqual(fifth.selected,(500,))
        self.assertFalse(fifth.ready)

    def test_native_layout_parity_and_fresh_keyboard(self):
        for n in (1,2,5,16,64):
            for columns in (1,2,3,4):
                source=bt.InlineMultiSelect({i:f"Item{i}" for i in range(n)},namespace="items",
                    revision=8,selected=tuple(range(0,n,2)),columns=columns)
                before=source.keyboard().to_dict()
                buttons=tuple(button for row in source.keyboard()._rows for button in row.buttons)
                for size in (1,2,5,16,64):
                    count=(n+size-1)//size
                    codec=bt.CallbackRevision("pages",revision=8,minimum=1,maximum=count)
                    pages=source.pages(navigation_namespace="pages",page_size=size,
                                       previous_text="قبل",next_text="بعد")
                    self.assertEqual(pages.page_count,count)
                    for num in range(1,count+1):
                        expected=bt.InlineKeyboard.paginate_revisioned(buttons,codec=codec,
                            page=num,page_size=size,columns=columns,previous_text="قبل",next_text="بعد").to_dict()
                        page=pages.page(num)
                        self.assertEqual(page.keyboard().to_dict(),expected)
                        self.assertEqual(page.selected_ids,tuple(i for i in page.item_ids if i%2==0))
                        edited=page.keyboard()
                        edited.row(bt.InlineButton.callback("extra","extra"))
                        self.assertEqual(page.keyboard().to_dict(),expected)
                    self.assertEqual(source.keyboard().to_dict(),before)
        single=bt.InlineMultiSelect({5:"One"},namespace="items",revision=1)
        self.assertEqual(single.pages(navigation_namespace="pages").page().keyboard().to_dict(),
                         single.keyboard().to_dict())

    def test_localized_refresh_preserves_ids_and_navigation_revision(self):
        catalog=bt.LocaleCatalog({"fa":{"tea":"چای","bread":"نان","coffee":"قهوه"},
                                  "en":{"tea":"Tea","bread":"Bread","coffee":"Coffee"}},default="fa")
        items={5:"tea",91:"bread",200:"coffee"}
        original=bt.InlineMultiSelect.from_catalog(catalog,items,namespace="items",
            revision=3,selected=(91,),minimum=1,maximum=2)
        pages=original.pages(navigation_namespace="pages",page_size=1)
        self.assertEqual(pages.page(2).keyboard().to_dict()["inline_keyboard"][0][0]["text"],"✓ نان")
        refreshed=original.replace_catalog_items(catalog,{200:"coffee",91:"bread",5:"tea"},
            language_code="en",next_revision=4)
        new=refreshed.pages(navigation_namespace="pages",page_size=1)
        self.assertEqual(new.page(1).item_ids,(200,))
        self.assertEqual(new.page(2).item_ids,(91,))
        self.assertEqual(new.page(2).selected_ids,(91,))
        self.assertEqual(new.page(2).keyboard().to_dict()["inline_keyboard"][0][0]["text"],"✓ Bread")
        self.assertEqual(new.decode_navigation("pages:3:2").reason,"stale")
        self.assertEqual(refreshed.toggle("items:3:91",next_revision=5).reason,"stale")
        self.assertTrue(refreshed.ready)
        self.assertEqual(pages.page(2).keyboard().to_dict()["inline_keyboard"][0][0]["text"],"✓ نان")

    def test_configuration_rejections_and_immutability(self):
        source=menu()
        for kwargs,error in (
            ({"navigation_namespace":"items"},ValueError),
            ({"navigation_namespace":"bad:name"},ValueError),
            ({"navigation_namespace":False},TypeError),
            ({"page_size":0},ValueError),({"page_size":65},ValueError),
            ({"page_size":True},TypeError),({"previous_text":False},TypeError),
            ({"next_text":""},ValueError),({"next_text":"x"*4097},ValueError),
        ):
            with self.subTest(kwargs=kwargs),self.assertRaises(error):
                source.pages(**({"navigation_namespace":"pages"}|kwargs))
        pages=source.pages(navigation_namespace="pages",page_size=2)
        for number,error in ((0,ValueError),(4,ValueError),(True,TypeError),("1",TypeError)):
            with self.assertRaises(error):
                pages.page(number)
        for data,reason in (("pages:2:2","stale"),("pages:3:4","out_of_range"),
                            ("items:3:5","malformed"),("pages:3:02","malformed")):
            self.assertEqual(pages.decode_navigation(data).reason,reason)
        for obj in (pages,pages.page()):
            self.assertIs(copy.copy(obj),obj)
            self.assertIs(copy.deepcopy(obj),obj)
            with self.assertRaises(TypeError):
                pickle.dumps(obj)
        with self.assertRaises(TypeError):
            bt.InlineMultiSelectPages()
        with self.assertRaises(TypeError):
            bt.InlineMultiSelectPage()
        # Native keyboard snapshot budget still includes navigation labels.
        heavy=bt.InlineMultiSelect({**{i:"😀"*4094 for i in range(31)},31:"x"},namespace="items",revision=1)
        # A one-page split uses no navigation, so the same original data fits.
        self.assertEqual(heavy.pages(navigation_namespace="pages",page_size=32).page_count,1)
        with self.assertRaises(ValueError):
            heavy.pages(navigation_namespace="pages",page_size=31,next_text="😀"*4096)

    async def test_native_send_and_explicit_cross_page_toggle_both_providers(self):
        self.enterContext(block_external_network())
        calls=[]
        def respond(request):
            method=request.url.path.rsplit("/",1)[-1]
            calls.append((method,json.loads(request.content)))
            if method=="sendMessage":
                return httpx.Response(200,json={"ok":True,"result":{"message_id":55,"date":2,
                    "chat":{"id":-42,"type":"group"}}})
            if method=="editMessageReplyMarkup":
                return httpx.Response(200,json={"ok":True,"result":True})
            self.fail("Unexpected provider operation")
        async with httpx.AsyncClient(transport=httpx.MockTransport(respond),trust_env=False) as http:
            for provider in ("bale","telegram"):
                calls.clear()
                bot=bt.Bot("42:SYNTHETIC" if provider=="telegram" else "SYNTHETIC",
                           platform=provider,http_client=http)
                app=bt.App(bot)
                current=menu()
                pages=current.pages(navigation_namespace="pages",page_size=2)
                page_number=1
                await bot.send_text(-42,"Choose",reply_markup=pages.page().keyboard())
                rejected=[]
                @app.callback_group("pages")
                async def navigate(cb,value):
                    nonlocal page_number
                    if cb.sender_id!=7 or cb.chat_id!=-42 or cb.message_id!=55:
                        return
                    result=pages.decode_navigation(cb.data)
                    if not result.ok:
                        rejected.append(result.reason)
                        return
                    page_number=result.value
                    await cb.edit_reply_markup(pages.page(page_number).keyboard())
                @app.callback_group("items")
                async def select(cb,value):
                    nonlocal current,pages
                    step=current.toggle_callback(cb,bot=bot,chat_id=-42,message_id=55,user_id=7,
                                                 next_revision=current.revision+1)
                    if not step.ok:
                        rejected.append(step.reason)
                        return
                    current=step.menu
                    pages=current.pages(navigation_namespace="pages",page_size=2)
                    await cb.edit_reply_markup(pages.page(page_number).keyboard())
                for i,data in enumerate(("pages:3:2","items:3:200","pages:3:3","pages:4:3","items:4:500",
                                         "items:4:91"),1):
                    await app.dispatch({"update_id":i,"callback_query":{"id":f"synthetic-{i}","data":data,
                        "from":{"id":7,"is_bot":False,"first_name":"Synthetic"},
                        "message":{"message_id":55,"date":2,"chat":{"id":-42,"type":"group"}}}})
                self.assertEqual(current.selected,(91,200,500))
                self.assertTrue(current.ready)
                self.assertEqual(rejected,["stale","stale"])
                self.assertEqual(len(calls),5)
                self.assertEqual(calls[-1][1]["reply_markup"],pages.page(3).keyboard().to_dict())
