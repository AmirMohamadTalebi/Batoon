"""Receipt-bound item/navigation decoding with explicit caller actor."""
import copy
import json
import pickle
import unittest

import batoon as bt
import httpx
from test_offline_network import block_external_network


def pager(revision=3):
    return bt.InlineChoicePager({"tea":"Tea","bread":"Bread","coffee":"Coffee"},
                                item_namespace="product",navigation_namespace="pages",
                                revision=revision,page_size=2)


def message_raw(*, message_id=55, chat_id=-42, thread=None, chat_type="group"):
    raw={"message_id":message_id,"date":2,"chat":{"id":chat_id,"type":chat_type}}
    if thread is not None:
        raw["message_thread_id"]=thread
    return raw


def reported_callback(bot, *, data="product:tea", user=7, target=None):
    return bt.CallbackQuery.from_dict(bot,{"id":"synthetic","data":data,
        "from":{"id":user,"is_bot":False,"first_name":"Synthetic"},
        "message":message_raw() if target is None else target})


class InlineChoicePagerBindingTests(unittest.IsolatedAsyncioTestCase):
    def test_local_success_rejection_and_unchanged_raw_decoding(self):
        for provider in ("bale","telegram"):
            bot=bt.Bot("42:SYNTHETIC" if provider=="telegram" else "SYNTHETIC",platform=provider)
            source=pager()
            binding=source.bind_message(bt.Message.from_dict(bot,message_raw()),user_id=7)
            for data,kind,item,page in (
                ("product:tea","item","tea",None),("product:coffee","item","coffee",None),
                ("pages:3:2","navigation",None,2),("pages:3:1","navigation",None,1),
            ):
                result=binding.decode(reported_callback(bot,data=data))
                self.assertTrue(result.ok)
                self.assertEqual((result.kind,result.item_key,result.page_number),(kind,item,page))
                self.assertNotIn(data,repr(result))
            for data,reason in (("product:absent","unknown_item"),("pages:2:2","stale"),
                                ("pages:3:3","out_of_range"),("other:tea","malformed"),
                                ("pages:3:not-a-page","malformed"),("product:","malformed")):
                result=binding.decode(reported_callback(bot,data=data))
                self.assertEqual((result.ok,result.reason,result.kind,result.item_key,result.page_number),
                                 (False,reason,None,None,None))
            # Items remain stable over different pager navigation revisions.
            refreshed=pager(4).bind_message(bt.Message.from_dict(bot,message_raw()),user_id=7)
            self.assertEqual(refreshed.decode(reported_callback(bot)).item_key,"tea")
            self.assertEqual(refreshed.decode(reported_callback(bot,data="pages:3:2")).reason,"stale")
            self.assertEqual(source.decode_navigation("pages:3:2").value,2)
            self.assertEqual(source.decode_item("product:tea"),"tea")

    def test_exact_reported_scope_matches_existing_binding(self):
        for provider in ("bale","telegram"):
            bot=bt.Bot("42:SYNTHETIC" if provider=="telegram" else "SYNTHETIC",platform=provider)
            other=bt.Bot("43:SYNTHETIC" if provider=="telegram" else "SYNTHETIC2",platform=provider)
            target=bt.Message.from_dict(bot,message_raw())
            binding=pager().bind_message(target,user_id=7)
            ordinary=bt.InlineMenuBinding.from_message(target,user_id=7,
                codec=bt.CallbackRevision("pages",revision=3,minimum=1,maximum=2))
            for options,reason in (
                ({"bot":other},"wrong_target"),({"user":9},"wrong_actor"),
                ({"target":message_raw(message_id=56)},"wrong_target"),
                ({"target":message_raw(chat_id=-43)},"wrong_target"),
                ({"target":message_raw(thread=1)},"wrong_target"),
                ({"target":message_raw(chat_type="channel")},"wrong_target"),
            ):
                arguments={"bot":bot,"data":"pages:3:2",**options}
                query=reported_callback(**arguments)
                result=binding.decode(query)
                self.assertEqual(result.reason,reason)
                self.assertEqual(result.reason,ordinary.decode(query).reason)
                arguments["data"]="product:tea"
                result=binding.decode(reported_callback(**arguments))
                self.assertEqual((result.reason,result.item_key,result.page_number),(reason,None,None))
            self.assertEqual(binding.decode(None).reason,"malformed")
            self.assertIs(copy.copy(binding),binding)
            self.assertIs(copy.deepcopy(binding),binding)
            with self.assertRaises(TypeError):
                pickle.dumps(binding)
            with self.assertRaises(TypeError):
                bt.InlineChoicePagerBinding()
            with self.assertRaises(TypeError):
                bt.InlineChoiceClick()
            with self.assertRaises(TypeError):
                pager().bind_message(target,user_id=True)

    def test_explicit_reported_topic_and_detached_menu_receipt(self):
        bot=bt.Bot("42:SYNTHETIC",platform="telegram")
        target=bt.Message.from_dict(bot,message_raw(thread=4,chat_type="supergroup"))
        binding=pager().bind_message(target,user_id=7)
        # The binding captures the reported address at construction, not a
        # caller-mutable reference to the original Message's payload.
        target.raw["message_id"]=90
        query=reported_callback(bot,target=message_raw(thread=4,chat_type="supergroup"))
        self.assertEqual(binding.decode(query).item_key,"tea")
        self.assertEqual(binding.decode(reported_callback(bot,target=message_raw(
            thread=5,chat_type="supergroup"))).reason,"wrong_target")
        self.assertEqual(binding.decode(reported_callback(bot,target=message_raw(
            thread=4,chat_type="group"))).reason,"wrong_target")

    async def test_real_send_receipt_and_group_handlers_both_mock_providers(self):
        self.enterContext(block_external_network())
        calls=[]
        def respond(request):
            method=request.url.path.rsplit("/",1)[-1]
            calls.append((method,json.loads(request.content)))
            if method=="sendMessage":
                return httpx.Response(200,json={"ok":True,"result":message_raw()})
            if method=="editMessageReplyMarkup":
                return httpx.Response(200,json={"ok":True,"result":True})
            self.fail("Unexpected provider operation")
        async with httpx.AsyncClient(transport=httpx.MockTransport(respond),trust_env=False) as http:
            for provider in ("bale","telegram"):
                calls.clear()
                bot=bt.Bot("42:SYNTHETIC" if provider=="telegram" else "SYNTHETIC",
                           platform=provider,http_client=http)
                app=bt.App(bot)
                catalog=pager()
                sent=await bot.send_text(-42,"Choose",reply_markup=catalog.page().keyboard())
                binding=catalog.bind_message(sent,user_id=7)
                selections=[]
                rejected=[]
                async def handle(callback,value):
                    result=binding.decode(callback)
                    if not result.ok:
                        rejected.append(result.reason)
                    elif result.page_number is not None:
                        await callback.edit_reply_markup(catalog.page(result.page_number).keyboard())
                    elif result.item_key is not None:
                        selections.append(result.item_key)
                app.callback_group("pages")(handle)
                app.callback_group("product")(handle)
                for i,(data,user) in enumerate((("pages:3:2",7),("pages:2:2",7),
                    ("product:coffee",7),("product:bread",9),("product:absent",7)),1):
                    await app.dispatch({"update_id":i,"callback_query":{"id":f"synthetic-{i}","data":data,
                        "from":{"id":user,"is_bot":False,"first_name":"Synthetic"},"message":message_raw()}})
                self.assertEqual(selections,["coffee"])
                self.assertEqual(rejected,["stale","wrong_actor","unknown_item"])
                self.assertEqual(len(calls),2)
                self.assertEqual(calls[1],("editMessageReplyMarkup",{
                    "chat_id":-42,"message_id":55,"reply_markup":catalog.page(2).keyboard().to_dict()}))
