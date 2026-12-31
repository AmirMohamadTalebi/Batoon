"""Localized inline labels with explicit, stable callback IDs."""

from collections import UserDict
import json
import unittest
from unittest.mock import patch

import batoon as bt
import httpx
from test_offline_network import block_external_network


class CatalogKeyboardTests(unittest.TestCase):
    def catalog(self):
        return bt.LocaleCatalog({
            "en": {"support.hours":"Hours","support.contact":"Contact","support.help":"Help",
                   "twin":"Help","template":"Count {n}","blank":"not blank"},
            "fa": {"support.hours":"ساعات کاری"},
            "fa-IR": {"support.contact":"تماس","blank":""},
        },default="en")

    def test_exact_primary_default_fallback_and_literal_stable_callback_payloads(self):
        class Keyboard(bt.InlineKeyboard):
            pass
        catalog=self.catalog()
        choices={"hours":"support.hours","contact":"support.contact","help":"support.help",
                 "again":"twin","count":"template"}
        localized=Keyboard.from_catalog_choices(catalog,choices,namespace="support",language_code="FA-ir",columns=2)
        default=Keyboard.from_catalog_choices(catalog,choices,namespace="support",language_code="en",columns=2)
        self.assertIsInstance(localized,Keyboard)
        self.assertEqual(localized.to_dict(),{"inline_keyboard":[
            [{"callback_data":"support:hours","text":"ساعات کاری"},
             {"callback_data":"support:contact","text":"تماس"}],
            [{"callback_data":"support:help","text":"Help"},{"callback_data":"support:again","text":"Help"}],
            [{"callback_data":"support:count","text":"Count {n}"}],
        ]})
        def payloads(menu):
            return [b["callback_data"] for row in menu.to_dict()["inline_keyboard"] for b in row]
        self.assertEqual(payloads(localized),payloads(default))
        self.assertEqual(default.to_dict()["inline_keyboard"][0][0]["text"],"Hours")
        choices.clear()
        self.assertEqual(payloads(localized),["support:hours","support:contact","support:help","support:again","support:count"])
        self.assertEqual(bt.InlineKeyboard.from_dict(localized.to_dict()).to_dict(),localized.to_dict())

    def test_native_callback_and_columns_limits_and_explicit_long_catalog_key(self):
        key="long catalog key "*7
        catalog=bt.LocaleCatalog({"en":{key:"Label"}},default="en")
        value="😀"*15+"ab"
        choices={value:key}
        actual=bt.InlineKeyboard.from_catalog_choices(catalog,choices,namespace="n")
        self.assertEqual(actual.to_dict(),bt.InlineKeyboard.from_callback_choices(
            {value:"Label"},namespace="n").to_dict())
        with self.assertRaises(ValueError):
            bt.InlineKeyboard.from_catalog_choices(catalog,{value+"x":key},namespace="n")
        maximum={f"id{i}":key for i in range(256)}
        # Same count/column contracts as the existing native grouped factory.
        for columns in range(1,5):
            localized=bt.InlineKeyboard.from_catalog_choices(catalog,maximum,namespace="n",columns=columns)
            self.assertEqual(localized.to_dict(),bt.InlineKeyboard.from_callback_choices(
                {k:"Label" for k in maximum},namespace="n",columns=columns).to_dict())
        with self.assertRaises(ValueError):
            bt.InlineKeyboard.from_catalog_choices(catalog,{f"i{i}":key for i in range(257)},namespace="n")
        for namespace,columns,error in (("",1,ValueError),("a:b",1,ValueError),("a",True,TypeError),
                                          ("a",0,ValueError),("a",5,ValueError)):
            with self.assertRaises(error):
                bt.InlineKeyboard.from_catalog_choices(catalog,choices,namespace=namespace,columns=columns)

    def test_missing_invalid_blank_and_hostile_custom_objects(self):
        class CustomCatalog(bt.LocaleCatalog):
            def text(self,*args,**kwargs):
                raise AssertionError("must not read custom catalog")
        class Hostile(str):
            armed=False
            def __hash__(self):
                if self.armed: raise AssertionError("must not hash custom key")
                return str.__hash__(self)
            def __eq__(self,other):
                if self.armed: raise AssertionError("must not compare custom key")
                return str.__eq__(self,other)
            def strip(self):
                raise AssertionError("must not read custom locale hint")
        catalog=self.catalog()
        for choices,error in (({},ValueError),(UserDict({"hours":"support.hours"}),TypeError),
                              ({True:"support.hours"},TypeError),({"hours":None},TypeError),
                              ({"hours":Hostile("support.hours")},TypeError),({"hours":"PRIVATE-unknown"},KeyError),
                              ({"":"support.hours"},ValueError),({"bad\ud800":"support.hours"},ValueError),
                              ({"empty":"blank"},ValueError)):
            with self.assertRaises(error) as caught:
                bt.InlineKeyboard.from_catalog_choices(catalog,choices,namespace="support",language_code="fa-IR")
            self.assertNotIn("PRIVATE",str(caught.exception))
        hostile=Hostile("hours");choices={hostile:"support.hours"};hostile.armed=True
        with self.assertRaises(TypeError):
            bt.InlineKeyboard.from_catalog_choices(catalog,choices,namespace="support")
        with self.assertRaises(TypeError):
            bt.InlineKeyboard.from_catalog_choices(CustomCatalog({"en":{"k":"Label"}},default="en"),{"id":"k"},namespace="n")
        # Invalid non-native hints follow catalog's existing default fallback.
        result=bt.InlineKeyboard.from_catalog_choices(catalog,{"id":"support.hours"},
                                                       namespace="n",language_code=Hostile("fa"))
        self.assertEqual(result.to_dict()["inline_keyboard"][0][0]["text"],"Hours")

    def test_mapping_snapshotted_before_catalog_lookups(self):
        catalog=self.catalog()
        choices={"a":"support.hours","b":"support.contact"}
        original_text=bt.LocaleCatalog.text
        def resolve(self,key,**kwargs):
            choices.clear()
            return original_text(self,key,**kwargs)
        with patch.object(bt.LocaleCatalog,"text",resolve):
            result=bt.InlineKeyboard.from_catalog_choices(catalog,choices,namespace="n")
        self.assertEqual(result.to_dict()["inline_keyboard"],[
            [{"text":"Hours","callback_data":"n:a"},{"text":"Contact","callback_data":"n:b"}]
        ])


class CatalogKeyboardProviderTests(unittest.IsolatedAsyncioTestCase):
    async def test_native_send_and_literal_callback_dispatch_both_providers(self):
        self.enterContext(block_external_network())
        for provider in ("bale","telegram"):
            calls=[]
            def respond(request):
                method=request.url.path.rsplit("/",1)[-1]
                data=json.loads(request.content)
                calls.append((method,data))
                self.assertEqual(method,"sendMessage")
                return httpx.Response(200,json={"ok":True,"result":{
                    "message_id":11,"date":2,"chat":{"id":42,"type":"private"},
                }})
            async with httpx.AsyncClient(transport=httpx.MockTransport(respond),trust_env=False) as http:
                bot=bt.Bot("SYNTHETIC_CATALOG",platform=provider,http_client=http)
                app=bt.App(bot)
                seen=[]
                @app.callback_group("support")
                async def click(callback,value):
                    seen.append((callback.group_value("support"),value))
                catalog=bt.LocaleCatalog({"en":{"support.hours":"Hours","support.contact":"Contact"},
                                          "fa":{"support.hours":"راهنما","support.contact":"راهنما"}},default="en")
                choices={"hours":"support.hours","contact":"support.contact"}
                update_id=0
                for hint in ("en","fa","fa-IR"):
                    keyboard=bt.InlineKeyboard.from_catalog_choices(catalog,choices,namespace="support",language_code=hint)
                    before=len(calls)
                    await bot.send_text(42,"Choose",reply_markup=keyboard)
                    self.assertEqual(calls[-1],("sendMessage",{"chat_id":42,"text":"Choose","reply_markup":keyboard.to_dict()}))
                    for row in keyboard.to_dict()["inline_keyboard"]:
                        for button in row:
                            update_id+=1
                            await app.dispatch({"update_id":update_id,"callback_query":{
                                "id":f"synthetic-{update_id}","data":button["callback_data"],
                                "from":{"id":42,"is_bot":False,"first_name":"Synthetic"},
                                "message":{"message_id":11,"date":2,"chat":{"id":42,"type":"private"}},
                            }})
                    self.assertEqual(len(calls),before+1)
                self.assertEqual(seen,[("hours","hours"),("contact","contact")]*3)
                self.assertEqual(len(calls),3)
