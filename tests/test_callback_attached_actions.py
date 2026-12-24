import json
import unittest
from unittest.mock import AsyncMock
import httpx
import batoon as bt


class CallbackAttachedActionTests(unittest.IsolatedAsyncioTestCase):
    async def test_native_wire_target_and_boolean_results_no_ack(self):
        calls = []
        results = iter((True, False, True))
        def respond(request):
            calls.append((request.url.path.rsplit('/', 1)[-1], json.loads(request.content)))
            return httpx.Response(200, json={'ok': True, 'result': next(results)})
        async with httpx.AsyncClient(transport=httpx.MockTransport(respond), trust_env=False) as http:
            bot = bt.Bot('SYNTHETIC_ATTACHED', http_client=http)
            raw = {'id': 'click', 'from': {'id': 7}, 'message': {
                'message_id': 8, 'chat': {'id': -42}, 'message_thread_id': 3,
                'from': {'id': 99}, 'text': 'menu',
            }}
            callback = bt.CallbackQuery.from_dict(bot, raw)
            self.assertIs(await callback.delete_attached_message(), True)
            self.assertIs(await callback.pin_attached_message(), False)
            self.assertIs(await callback.unpin_attached_message(), True)
            self.assertEqual(calls, [(method, {'chat_id': -42, 'message_id': 8}) for method in
                                     ('deleteMessage', 'pinChatMessage', 'unpinChatMessage')])
            self.assertEqual(raw['message']['text'], 'menu')

    async def test_missing_and_malformed_attachment_no_action(self):
        bot = AsyncMock(spec=bt.Bot)
        for attachment in (None, {}, {'chat': {'id': -42}},
                           {'message_id': True, 'chat': {'id': -42}},
                           {'message_id': 8, 'chat': {'id': '42'}},
                           {'message_id': 8, 'chat': {'id': False}}):
            callback = bt.CallbackQuery.from_dict(bot, {'id': 'click', 'message': attachment})
            for method in (callback.delete_attached_message, callback.pin_attached_message,
                           callback.unpin_attached_message):
                with self.assertRaisesRegex(ValueError, 'no valid attached message'):
                    await method()
        self.assertFalse(bot.mock_calls)

    async def test_delegate_propagates_primary_and_no_target_override(self):
        bot = AsyncMock(spec=bt.Bot)
        callback = bt.CallbackQuery.from_dict(bot, {'id': 'click', 'message': {
            'message_id': 8, 'chat': {'id': -42},
        }})
        primary = RuntimeError('synthetic action failure')
        for method, delegate in ((callback.delete_attached_message, bot.delete_message),
                                 (callback.pin_attached_message, bot.pin_chat_message),
                                 (callback.unpin_attached_message, bot.unpin_chat_message)):
            delegate.side_effect = primary
            with self.assertRaises(RuntimeError) as caught:
                await method()
            self.assertIs(caught.exception, primary)
            delegate.assert_awaited_once_with(-42, 8)
            with self.assertRaises(TypeError):
                await method(chat_id=42)
        self.assertEqual(len(bot.mock_calls), 3)
