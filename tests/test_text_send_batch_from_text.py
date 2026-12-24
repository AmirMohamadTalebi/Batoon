import json
import unittest
from unittest.mock import patch
import httpx
import batoon as bt


class TextSendBatchFromTextTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.calls = []
        def respond(request):
            data = json.loads(request.content)
            self.calls.append(data)
            return httpx.Response(200, json={'ok': True, 'result': {
                'message_id': len(self.calls), 'chat': {'id': data['chat_id']},
                'message_thread_id': data.get('message_thread_id'),
            }})
        self.http = httpx.AsyncClient(transport=httpx.MockTransport(respond), trust_env=False)
        self.addAsyncCleanup(self.http.aclose)
        self.bot = bt.Bot('SYNTHETIC_TEXT_PREPARE', http_client=self.http)

    async def test_exact_split_and_explicit_native_send_order(self):
        text = 'Aی😀B\nCی😀D'
        kwargs = {'max_chars': 4, 'max_utf8_bytes': 8, 'max_utf16_units': 4}
        expected = bt.split_text(text, **kwargs)
        self.assertEqual(''.join(expected), text)
        batch = bt.TextSendBatch.from_text(self.bot, chat_id=-42, thread_id=7, text=text, **kwargs)
        self.assertEqual(batch.phase, 'idle')
        self.assertEqual(batch.attempted_count, 0)
        self.assertEqual(batch.receipts, ())
        self.assertEqual(self.calls, [])
        receipts = await batch.send()
        self.assertEqual(self.calls, [{'chat_id': -42, 'text': part, 'message_thread_id': 7} for part in expected])
        self.assertEqual(''.join(item['text'] for item in self.calls), text)
        for item in self.calls:
            self.assertTrue(bt.measure_text(item['text']).fits(max_codepoints=4, max_utf8_bytes=8, max_utf16_units=4))
        self.assertEqual([r.part_index for r in receipts], list(range(len(expected))))
        self.assertEqual(batch.phase, 'complete')

    async def test_whole_plan_rejects_empty_blank_too_many_and_invalid_limits(self):
        for text, options in (('', {'max_chars': 1}), (' ', {'max_chars': 1}),
                              ('a  b', {'max_chars': 1}), ('x' * 65, {'max_chars': 1}),
                              ('😀', {'max_chars': 1, 'max_utf8_bytes': 3}),
                              ('x', {'max_chars': True}), ('x', {'max_chars': 1, 'max_utf16_units': 0}),
                              ('PRIVATE\ud800', {'max_chars': 4}), ('x' * 65537, {'max_chars': 4096})):
            with self.assertRaises((TypeError, ValueError)) as caught:
                bt.TextSendBatch.from_text(self.bot, chat_id=-42, text=text, **options)
            self.assertNotIn('PRIVATE', str(caught.exception))
            self.assertEqual(self.calls, [])
        maximum = bt.TextSendBatch.from_text(self.bot, chat_id=-42, text='x'*64, max_chars=1)
        self.assertEqual(maximum.phase, 'idle')
        self.assertEqual(self.calls, [])

    async def test_native_bot_and_target_before_split_and_subclass_self(self):
        class OtherBot(bt.Bot):
            pass
        class Batch(bt.TextSendBatch):
            pass
        with patch('batoon.text_send_batch.split_text', side_effect=AssertionError('split must not run')) as split:
            for bot, chat, topic, error in ((OtherBot('synthetic', http_client=self.http), -42, None, TypeError),
                                             (self.bot, True, None, TypeError),
                                             (self.bot, -42, False, TypeError),
                                             (self.bot, 2**63, None, ValueError)):
                with self.assertRaises(error):
                    bt.TextSendBatch.from_text(bot, chat_id=chat, thread_id=topic, text='x', max_chars=1)
            split.assert_not_called()
        batch = Batch.from_text(self.bot, chat_id=-42, text='ok', max_chars=2)
        self.assertIsInstance(batch, Batch)
        self.assertEqual(batch.phase, 'idle')
        self.assertEqual(self.calls, [])
