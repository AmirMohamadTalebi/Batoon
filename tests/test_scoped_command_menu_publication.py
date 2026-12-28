"""Scoped publication uses only the explicitly selected native Telegram command menu."""
import asyncio
import json
import unittest
from unittest.mock import AsyncMock

import batoon as bt
import httpx


class ScopedCommandMenuTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.calls = []
        def responder(request):
            self.calls.append((request.url.path.rsplit('/', 1)[-1],
                               json.loads(request.content)))
            return httpx.Response(200, json={'ok': True, 'result': True})
        self.http = httpx.AsyncClient(transport=httpx.MockTransport(responder), trust_env=False)
        self.addAsyncCleanup(self.http.aclose)
        self.bale = bt.Bot('SYNTHETIC', http_client=self.http)
        self.telegram = bt.Bot('1:SYNTHETIC', platform='telegram', http_client=self.http)

    def app(self, bot, populated=True):
        app = bt.App(bot)
        if populated:
            app.command('help', description='راهنما')(AsyncMock())
        return app

    async def test_publish_noop_clear_scopes(self):
        scopes = [{'type': kind} for kind in ('default', 'all_private_chats', 'all_group_chats',
                                            'all_chat_administrators')]
        scopes += [{'type': 'chat', 'chat_id': 42}, {'type': 'chat_administrators', 'chat_id': -42},
                   {'type': 'chat_member', 'chat_id': -42, 'user_id': 7}]
        for scope in scopes:
            for language in ('fa', '', None):
                expected = {'scope': scope}
                if language is not None:
                    expected['language_code'] = language
                count = len(self.calls)
                self.assertTrue(await self.app(self.telegram).publish_command_menu(scope=scope, language_code=language))
                self.assertEqual(self.calls[count:], [('setMyCommands', {
                    'commands': [{'command': 'help', 'description': 'راهنما'}], **expected})])
                empty = self.app(self.telegram, populated=False)
                count = len(self.calls)
                self.assertFalse(await empty.publish_command_menu(scope=scope, language_code=language))
                self.assertEqual(len(self.calls), count)
                self.assertTrue(await empty.publish_command_menu(scope=scope, language_code=language,
                                                                 clear_if_empty=True))
                self.assertEqual(self.calls[count:], [('deleteMyCommands', expected)])

    async def test_invalid_options_no_request(self):
        for populated in (False, True):
            telegram = self.app(self.telegram, populated)
            for kwargs in ({'language_code':'FA'}, {'language_code':'fa-IR'}, {'language_code':True},
                           {'scope':{'type':'chat_member','chat_id':42}}, {'scope':{'type':'chat','chat_id':True}},
                           {'scope':{'type':'default','extra':1}}, {'scope':{'type':'unknown'}},
                           {'scope':[]}, {'clear_if_empty':1}):
                count = len(self.calls)
                with self.assertRaises((ValueError,TypeError)):
                    await telegram.publish_command_menu(**kwargs)
                self.assertEqual(len(self.calls),count)
            bale = self.app(self.bale, populated)
            for kwargs in ({'language_code':''}, {'language_code':'fa'}, {'scope':{'type':'default'}}):
                count = len(self.calls)
                with self.assertRaises(ValueError):
                    await bale.publish_command_menu(**kwargs)
                self.assertEqual(len(self.calls),count)

    async def test_detaches_scope_before_preview(self):
        scope = {'type':'chat','chat_id':42}
        class MutatingApp(bt.App):
            def command_menu(self):
                scope['chat_id']=99
                return [bt.BotCommand('help','راهنما')]
        self.assertTrue(await MutatingApp(self.telegram).publish_command_menu(scope=scope))
        self.assertEqual(self.calls[-1][1]['scope'],{'type':'chat','chat_id':42})

    async def test_default_custom_adapter_calls_unchanged(self):
        mock=AsyncMock(spec=bt.Bot)
        mock.set_my_commands.return_value=True
        mock.delete_my_commands.return_value=True
        empty=self.app(mock, populated=False)
        self.assertFalse(await empty.publish_command_menu())
        mock.set_my_commands.assert_not_awaited()
        mock.delete_my_commands.assert_not_awaited()
        self.assertTrue(await empty.publish_command_menu(clear_if_empty=True))
        mock.delete_my_commands.assert_awaited_once_with()
        filled=self.app(mock)
        self.assertTrue(await filled.publish_command_menu())
        mock.set_my_commands.assert_awaited_once_with(filled.command_menu())

    async def test_detaches_scope_before_custom_async_call(self):
        entered=asyncio.Event()
        resume=asyncio.Event()
        observed=[]
        class WaitingBot(bt.Bot):
            async def set_my_commands(self, commands, *, scope=None, language_code=None):
                entered.set()
                await resume.wait()
                observed.append(scope)
                return True
        bot=WaitingBot('1:SYNTHETIC',platform='telegram',http_client=self.http)
        scope={'type':'chat','chat_id':42}
        task=asyncio.create_task(self.app(bot).publish_command_menu(scope=scope))
        await asyncio.wait_for(entered.wait(),timeout=2)
        scope['chat_id']=99
        resume.set()
        self.assertTrue(await asyncio.wait_for(task,timeout=2))
        self.assertEqual(observed,[{'type':'chat','chat_id':42}])
        self.assertEqual(self.calls,[])
