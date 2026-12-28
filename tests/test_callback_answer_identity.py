"""Explicit native reported callback ID must agree before acknowledgement."""
import json
import unittest
from dataclasses import replace
from unittest.mock import AsyncMock

import batoon as bt
import httpx

class CallbackAnswerIdentityTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.calls=[]
        def reply(request):
            self.calls.append((request.url.path.rsplit('/',1)[-1],json.loads(request.content)))
            return httpx.Response(200,json={'ok':True,'result':True})
        self.http=httpx.AsyncClient(transport=httpx.MockTransport(reply),trust_env=False)
        self.addAsyncCleanup(self.http.aclose)
        self.bots=(bt.Bot('synthetic',http_client=self.http),
                   bt.Bot('1:synthetic',platform='telegram',http_client=self.http))

    async def test_native_mismatch_and_mutation_before_request(self):
        class CustomStr(str): pass
        for bot in self.bots:
            item=bt.CallbackQuery.from_dict(bot,{'id':'click-original','data':'confirm'})
            self.assertTrue(await item.answer())
            self.assertEqual(self.calls[-1],('answerCallbackQuery',{'callback_query_id':'click-original'}))
            count=len(self.calls)
            with self.assertRaisesRegex(ValueError,'inconsistent identifier') as cm:
                await replace(item,id='PRIVATE-other').answer()
            self.assertNotIn('PRIVATE',str(cm.exception))
            for bad in (None,False,23,'','PRIVATE-other','PRIVATE-\ud800',[],CustomStr('click-original')):
                item.raw['id']=bad
                with self.assertRaisesRegex(ValueError,'inconsistent identifier'):
                    await item.answer()
            self.assertEqual(len(self.calls),count)

    async def test_legacy_and_ack_independent_target(self):
        for bot in self.bots:
            for extra in ({},{'inline_message_id':'synthetic-inline'},
                          {'message':{'message_id':17,'chat':{'id':42},'date':0}},
                          {'inline_message_id':'inline','message':{'message_id':17,'chat':{'id':42}}},
                          {'business_connection_id':'mock'}):
                item=bt.CallbackQuery('legacy',None,extra,bot)
                self.assertTrue(await item.answer('',show_alert=True))
                self.assertEqual(self.calls[-1],('answerCallbackQuery',{
                    'callback_query_id':'legacy','text':'','show_alert':True}))
            self.assertTrue(await bot.call('answerCallbackQuery',callback_query_id='raw'))
            self.assertEqual(self.calls[-1][1]['callback_query_id'],'raw')

    async def test_legacy_adapter_subclasses_and_validation_order(self):
        class CustomCallback(bt.CallbackQuery): pass
        class CustomRaw(dict): pass
        for bot in self.bots:
            self.assertTrue(await CustomCallback('custom',None,{'id':'other'},bot).answer())
            self.assertTrue(await bt.CallbackQuery('custom',None,CustomRaw(id='other'),bot).answer())
            mismatch=bt.CallbackQuery('click',None,{'id':'other'},bot)
            count=len(self.calls)
            with self.assertRaisesRegex(TypeError,'show_alert'):
                await mismatch.answer(show_alert=1)
            with self.assertRaises(TypeError):
                await mismatch.answer(1)
            with self.assertRaisesRegex(ValueError,'Callback ID must not be blank'):
                await replace(mismatch,id=' ').answer()
            self.assertEqual(len(self.calls),count)
        adapter=AsyncMock(spec=bt.Bot)
        adapter.call.return_value=False
        self.assertIs(await bt.CallbackQuery('adapter',None,{},adapter).answer(),False)
        adapter.call.assert_awaited_once_with('answerCallbackQuery',callback_query_id='adapter')

    async def test_str_subclass_cannot_spoof_comparison(self):
        class Spoof(str):
            def __eq__(self, _): return True
            def __str__(self): return 'click-original'
        for bot in self.bots:
            item=bt.CallbackQuery('click-original',None,{'id':'click-original'},bot)
            count=len(self.calls)
            with self.assertRaisesRegex(ValueError,'inconsistent identifier'):
                await replace(item,id=Spoof('other')).answer()
            self.assertEqual(len(self.calls),count)
            self.assertTrue(await replace(item,id=Spoof('click-original')).answer())
