"""Offline opt-in Telegram preview stop control; no SDK cancellation or I/O on read."""
import asyncio
from dataclasses import FrozenInstanceError, replace
import json
import unittest

import httpx
import batoon as bt


def event_body(**extra):
    return {"chat":{"id":42,"type":"private","first_name":"synthetic private label"},
            "draft_id":-9, **extra}


def update_body(**extra):
    return {"update_id":100,"stopped_message_generation":event_body(**extra)}


class TelegramDraftStopTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.posts=[]
        self.received=[]
        def fake(request):
            payload=json.loads(request.content)
            method=request.url.path.rsplit("/",1)[-1]
            self.posts.append((request.url.host,method,payload))
            if method == "sendMessageDraft":
                return httpx.Response(200,json={"ok":True,"result":True})
            if method == "getUpdates":
                return httpx.Response(200,json={"ok":True,"result":self.received})
            self.fail(f"unexpected operation {method}")
        self.http=httpx.AsyncClient(transport=httpx.MockTransport(fake),trust_env=False)
        self.addAsyncCleanup(self.http.aclose)
        self.bot=bt.Bot("1:synthetic",platform="telegram",http_client=self.http)
        self.bale=bt.Bot("synthetic",http_client=self.http)
        self.app=bt.App(self.bot)

    def message(self,**extra):
        return bt.Message.from_dict(self.bot,{"message_id":5,"chat":{"id":42,"type":"private"},**extra})

    async def test_optional_wire_flags_and_defaults(self):
        for options in ({}, {"can_stop":None,"keep_on_stop":None}, {"can_stop":False},
                        {"can_stop":True}, {"can_stop":True,"keep_on_stop":False},
                        {"can_stop":True,"keep_on_stop":True}, {"keep_on_stop":False}):
            for bound in (False,True):
                if bound:
                    result=await self.message(message_thread_id=7).show_draft(-9,"preview",**options)
                else:
                    result=await self.bot.send_message_draft(42,-9,"preview",message_thread_id=7,**options)
                self.assertIs(result, True)
                self.assertEqual(self.posts[-1],("api.telegram.org","sendMessageDraft",{
                    "chat_id":42,"draft_id":-9,"text":"preview","message_thread_id":7,
                    **{k:v for k,v in options.items() if v is not None},
                }))
        self.assertEqual(len(self.posts),14)

    async def test_invalid_flags_rejected_before_io_for_both_calls(self):
        invalid=({"can_stop":0},{"can_stop":1},{"can_stop":"true"},{"can_stop":[]},
                 {"keep_on_stop":0},{"keep_on_stop":"true"},{"keep_on_stop":{}},
                 {"keep_on_stop":True},{"can_stop":False,"keep_on_stop":True})
        for options in invalid:
            for bound in (False,True):
                with self.subTest(options=options,bound=bound):
                    with self.assertRaises((ValueError,TypeError)):
                        if bound:
                            await self.message().show_draft(1,"preview",**options)
                        else:
                            await self.bot.send_message_draft(42,1,"preview",**options)
        with self.assertRaises(ValueError):
            await self.bale.send_message_draft(42,1,"preview",can_stop=True)
        for special in ({"business_connection_id":"x"},{"guest_query_id":"x"},{"chat":{"id":42,"type":"group"}}):
            with self.assertRaises(ValueError):
                await self.message(**special).show_draft(1,"preview",can_stop=True)
        self.assertEqual(self.posts,[])

    async def test_reports_detached_redacted_and_original_native_unknown_lane(self):
        raw=update_body(message_thread_id=3)
        update=self.app.parse_update(raw)
        stop=update.telegram_message_generation_stopped()
        self.assertEqual(stop,bt.MessageGenerationStopped(42,-9,message_thread_id=3))
        self.assertEqual(repr(stop),"MessageGenerationStopped()")
        self.assertEqual(update.kind,"unknown")
        self.assertIsNone(update.context())
        with self.assertRaises(FrozenInstanceError):
            stop.draft_id=8
        self.assertIsNone(bt.Update(100,None,raw).telegram_message_generation_stopped())
        self.assertIsNone(replace(update).telegram_message_generation_stopped())
        self.assertIsNone(bt.Update.from_dict(self.bale,raw).telegram_message_generation_stopped())
        foreign=bt.App(bt.Bot("2:synthetic",platform="telegram",http_client=self.http))
        with self.assertRaisesRegex(ValueError,"different Bot instance"):
            await foreign.dispatch(update)
        raw["stopped_message_generation"]["chat"]["id"]=77
        self.assertEqual(stop.chat_id,42)
        raw["update_id"]=101
        self.assertIsNone(update.telegram_message_generation_stopped())
        self.assertEqual(self.posts,[])

    async def test_unknown_handler_only_matches_full_caller_owned_scope(self):
        # The application deliberately marks only a matching active job. No
        # background task, cancellation, receipt, reply or send is performed
        # by the SDK. Same draft ID in another user/topic is independent.
        own=(42,3,-9); other_user=(43,3,-9); other_topic=(42,4,-9); stale=(42,3,-10)
        pending={key:asyncio.Event() for key in (own,other_user,other_topic,stale)}
        hits=[]
        @self.app.on_unknown_update()
        async def unknown(update):
            report=update.telegram_message_generation_stopped()
            if report is None: return
            key=(report.chat_id,report.message_thread_id,report.draft_id)
            if key in pending:
                pending[key].set()
                hits.append(key)
        await self.app.dispatch(update_body(message_thread_id=3))
        self.assertEqual(hits,[own])
        self.assertTrue(pending[own].is_set())
        self.assertFalse(any(pending[k].is_set() for k in (other_user,other_topic,stale)))
        await self.app.dispatch(update_body(message_thread_id=9))
        self.assertEqual(hits,[own])
        self.assertEqual(self.posts,[])

    def test_exact_bounds_malformed_and_ambiguous_stopped_event(self):
        for chat,draft,topic in ((1,-(2**63),None),(2**52-1,2**63-1,2**31-1)):
            data={"chat":{"id":chat,"type":"private"},"draft_id":draft}
            if topic is not None:data["message_thread_id"]=topic
            report=self.app.parse_update({"update_id":100,"stopped_message_generation":data}).telegram_message_generation_stopped()
            self.assertEqual(report,bt.MessageGenerationStopped(chat,draft,message_thread_id=topic))
        for bad in (None,True,0,[],{"draft_id":7},{"chat":{"id":42,"type":"private"}}):
            self.assertIsNone(self.app.parse_update({"update_id":100,"stopped_message_generation":bad}).telegram_message_generation_stopped())
        for fields in ({"draft_id":0},{"draft_id":True},{"draft_id":"9"},{"draft_id":3.0},
                       {"draft_id":2**63},{"draft_id":-(2**63)-1},{"message_thread_id":None},
                       {"message_thread_id":False},{"message_thread_id":"7"},{"message_thread_id":0},
                       {"message_thread_id":-1},{"message_thread_id":2**31},
                       {"chat":{"id":True,"type":"private"}},{"chat":{"id":-42,"type":"private"}},
                       {"chat":{"id":2**52,"type":"private"}},{"chat":{"id":42,"type":"channel"}},
                       {"chat":{"id":42,"type":"private","is_direct_messages":False}},
                       {"business_connection_id":None},{"guest_query_id":None},{"unknown_scope":None}):
            with self.subTest(fields=fields):
                self.assertIsNone(self.app.parse_update(update_body(**fields)).telegram_message_generation_stopped())
        raw=update_body(message_thread_id=3)
        update=self.app.parse_update(raw)
        for extra in ("poll","channel_post","message","future_lane"):
            raw[extra]={}
            self.assertIsNone(update.telegram_message_generation_stopped())
            del raw[extra]
        raw["stopped_message_generation"]["message_thread_id"]=True
        self.assertIsNone(update.telegram_message_generation_stopped())
        self.assertEqual(self.posts,[])

    async def test_explicit_poll_subscription_and_dispatch(self):
        self.received=[update_body(message_thread_id=7)]
        updates=await self.bot.get_updates(timeout=0,allowed_updates=("message","stopped_message_generation"))
        self.assertEqual(self.posts,[("api.telegram.org","getUpdates",{
            "timeout":0,"allowed_updates":["message","stopped_message_generation"],
        })])
        self.assertEqual(len(updates),1)
        # Native receive already parses and binds the owner. Dispatch keeps
        # the established unknown event route.
        update=updates[0]
        self.assertEqual(update.telegram_message_generation_stopped(),
                         bt.MessageGenerationStopped(42,-9,message_thread_id=7))
        self.assertEqual(len(self.posts),1)
