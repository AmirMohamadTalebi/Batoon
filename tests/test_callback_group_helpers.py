import unittest
from unittest.mock import AsyncMock
import batoon as bt
from batoon.keyboard import callback_int, callback_value

class CallbackGroupHelperTests(unittest.IsolatedAsyncioTestCase):
    def test_literal_and_integer_results_match_native_helpers(self):
        bot = AsyncMock(spec=bt.Bot)
        for data in (None, True, [], b'cat:1', '', 'other:1', 'cat:', 'cat:0',
                     'cat:-3', 'cat:3', 'cat:4', 'cat:01', 'cat:-0', 'cat:+1',
                     'cat:۱', 'cat: 1', 'cat:1:2', 'cat: ', 'cat:\ud800',
                     'cat:' + 'ش' * 31, 'cat::second'):
            callback = bt.CallbackQuery.from_dict(bot, {'id': 'click', 'data': data})
            self.assertEqual(callback.group_value('cat'), callback_value(data, namespace='cat'))
            self.assertEqual(callback.group_int('cat', minimum=-3, maximum=3),
                             callback_int(data, namespace='cat', minimum=-3, maximum=3))
        namespace = 'ش' * 31
        button = bt.InlineButton.callback_group('کالا', namespace, 1)
        callback = bt.CallbackQuery.from_dict(bot, {'id': 'click', 'data': button.callback_data})
        self.assertEqual(callback.group_value(namespace), '1')
        self.assertEqual(callback.group_int(namespace, minimum=1, maximum=1), 1)
        self.assertFalse(bot.mock_calls)

    def test_programmer_errors_even_when_data_missing(self):
        bot = AsyncMock(spec=bt.Bot)
        callback = bt.CallbackQuery.from_dict(bot, {'id': 'click'})
        for namespace, error in ((None, TypeError), ('', ValueError), ('x:y', ValueError),
                                 ('SYNTHETIC_PRIVATE\ud800', ValueError)):
            with self.assertRaises(error) as caught:
                callback.group_value(namespace)
            self.assertNotIn('SYNTHETIC_PRIVATE', str(caught.exception))
            with self.assertRaises(error):
                callback.group_int(namespace, minimum=0, maximum=1)
        for minimum, maximum, error in ((True, 1, TypeError), (0, False, TypeError),
                                        (2, 1, ValueError), (0, 1.5, TypeError)):
            with self.assertRaises(error):
                callback.group_int('cat', minimum=minimum, maximum=maximum)
        with self.assertRaises(TypeError):
            callback.group_int('', minimum=True, maximum=1)
        self.assertFalse(bot.mock_calls)

    async def test_real_route_and_typed_data_no_raw_fallback(self):
        bot = AsyncMock(spec=bt.Bot)
        app = bt.App(bot)
        seen = []
        @app.callback_group('cat')
        async def change(callback, value):
            seen.append((callback.group_value('cat'),
                         callback.group_int('cat', minimum=1, maximum=3)))
        for index, value in enumerate((2, '02', 4), 1):
            button = bt.InlineButton.callback_group('کالا', 'cat', value)
            await app.dispatch({'update_id': index, 'callback_query': {
                'id': 'click', 'data': button.callback_data,
            }})
        self.assertEqual(seen, [('2', 2), ('02', None), ('4', None)])
        callback = bt.CallbackQuery('click', None, {'data': 'cat:1'}, bot)
        self.assertIsNone(callback.group_value('cat'))
        self.assertIsNone(callback.group_int('cat', minimum=1, maximum=3))
        self.assertFalse(bot.mock_calls)
