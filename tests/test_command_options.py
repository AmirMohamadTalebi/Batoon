import unittest
from unittest.mock import AsyncMock
import batoon as bt


def tokens(*parts):
    return bt.CommandTokens(parts, None)


def options():
    return bt.CommandOptions({'city': bt.FormField.text(),
                              'limit': bt.FormField.integer(minimum=-9, maximum=9),
                              'name': bt.FormField.text(min_length=0)}, required=('city',))


class CommandOptionsTests(unittest.IsolatedAsyncioTestCase):
    def test_literal_positionals_terminator_and_canonical_values(self):
        parser = options()
        result = parser.parse(tokens('first', '--limit', '-۲', '--city=تهران', '--name=',
                                     '-3', '--', '--city', '--literal'))
        self.assertTrue(result.ok)
        self.assertIsNone(result.reason)
        self.assertEqual(result.values, {'city': 'تهران', 'limit': -2, 'name': ''})
        self.assertEqual(list(result.values), ['city', 'limit', 'name'])
        self.assertEqual(result.positionals, ('first', '-3', '--city', '--literal'))
        value = result.values
        value['city'] = 'changed'
        self.assertEqual(result.values['city'], 'تهران')
        self.assertEqual(parser.parse(tokens('--city=--literal')).values, {'city': '--literal'})
        self.assertEqual(parser.parse(tokens('--city', 'تهران')).positionals, ())
        empty = bt.CommandOptions({'x': bt.FormField.text()}).parse(tokens())
        self.assertTrue(empty.ok)
        self.assertEqual(empty.values, {})
        self.assertEqual(empty.positionals, ())

    def test_rejections_no_partial_or_private_input(self):
        parser = options()
        for parts, reason in ((('--city',), 'missing_value'),
                              (('--city', '--'), 'missing_value'),
                              (('--city', '--name=x'), 'missing_value'),
                              (('--city=x', '--city=y'), 'duplicate_option'),
                              (('--City=x',), 'unknown_option'),
                              (('--private-option=x',), 'unknown_option'),
                              (('--=private-text',), 'invalid_option'),
                              (('--۱=x',), 'invalid_option'),
                              (('--city=x', '--limit=10'), 'invalid_value'),
                              (('--city=',), 'invalid_value'),
                              (('--limit=1', '--'), 'missing_option')):
            with self.subTest(reason=reason):
                result = parser.parse(tokens(*parts))
                self.assertFalse(result.ok)
                self.assertEqual(result.reason, reason)
                self.assertIsNone(result.values)
                self.assertIsNone(result.positionals)
                self.assertNotIn('private', repr(result))
        for token_result in (None, ['--city=x'], bt.CommandTokens(None, 'malformed_quote'),
                             object.__new__(bt.CommandTokens)):
            self.assertEqual(parser.parse(token_result).reason, 'invalid_tokens')

    def test_config_detachment_bounds_and_immutability(self):
        fields = {'city': bt.FormField.text()}
        parser = bt.CommandOptions(fields, required=('city',))
        fields.clear()
        self.assertEqual(parser.parse(tokens('--city=x')).values, {'city': 'x'})
        for fields, required in (({}, ()), ({'a' * 33: bt.FormField.text()}, ()),
                                  ({'۱': bt.FormField.text()}, ()), ({'a b': bt.FormField.text()}, ()),
                                  ({'-a': bt.FormField.text()}, ()), ({'a': bt.FormField.text()}, ('x',)),
                                  ({'a': bt.FormField.text()}, ('a', 'a')),
                                  ({str(i): bt.FormField.text() for i in range(33)}, ())):
            with self.assertRaises(ValueError):
                bt.CommandOptions(fields, required=required)
        for fields, required in (([], ()), ({1: bt.FormField.text()}, ()),
                                 ({'a': object()}, ()), ({'a': bt.FormField.text()}, ['a']),
                                 ({'a': bt.FormField.text()}, (False,))):
            with self.assertRaises(TypeError):
                bt.CommandOptions(fields, required=required)
        result = parser.parse(tokens('--city=x'))
        with self.assertRaises(TypeError):
            parser.__init__({'a': bt.FormField.text()})
        with self.assertRaises(TypeError):
            result.__init__()
        with self.assertRaises(TypeError):
            result.__setstate__([])
        self.assertEqual(result.values, {'city': 'x'})
        self.assertNotIn('city', repr(parser))
        self.assertNotIn('city', repr(result))

    async def test_real_command_route_and_caption_tokens_without_io(self):
        bot = AsyncMock(spec=bt.Bot)
        app = bt.App(bot)
        parser = options()
        seen = []
        @app.command('search')
        async def handler(message):
            seen.append(parser.parse(message.command_tokens()).values)
        await app.dispatch({'update_id': 1, 'message': {'message_id': 1, 'chat': {'id': -42},
                           'text': '/search --city "تهران بزرگ" --limit=-2'}})
        self.assertEqual(seen, [{'city': 'تهران بزرگ', 'limit': -2}])
        message = bt.Message.from_dict(bot, {'message_id': 2, 'chat': {'id': -42},
                                             'caption': '/search --city "تهران بزرگ"'})
        self.assertEqual(parser.parse(message.caption_command_tokens()).values, {'city': 'تهران بزرگ'})
        self.assertFalse(bot.mock_calls)
