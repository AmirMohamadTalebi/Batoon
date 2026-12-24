import unittest
from batoon import InlineButton, InlineKeyboard, InlineRow

class RenameCallbacksTests(unittest.TestCase):
    def test_literal_duplicates_preserve_actions_styles_and_layout(self):
        menu = InlineKeyboard(
            InlineRow(InlineButton.callback('old', 'yes', style='success'),
                      InlineButton.callback('case', 'YES'),
                      InlineButton.link('link', 'https://example.invalid')),
            InlineRow(InlineButton.callback('again', 'yes', style='danger'),
                      InlineButton.copy_text('copy', 'yes'),
                      InlineButton.web_app('app', 'https://example.invalid')),
            InlineRow(InlineButton.disabled('old'), InlineButton.callback('group', 'yes:1')),
        )
        before = menu.to_dict()
        labels = {'yes': 'تایید', 'yes:1': ''}
        result = menu.rename_callbacks(labels)
        labels['yes'] = 'changed'
        expected = menu.to_dict()
        expected['inline_keyboard'][0][0]['text'] = 'تایید'
        expected['inline_keyboard'][1][0]['text'] = 'تایید'
        expected['inline_keyboard'][2][1]['text'] = ''
        self.assertEqual(result.to_dict(), expected)
        result.row(InlineButton.disabled('extra'))
        self.assertEqual(menu.to_dict(), before)

    def test_empty_missing_subclass_and_existing_string_subclass(self):
        class Menu(InlineKeyboard):
            pass
        class CallbackData(str):
            def __str__(self):
                raise AssertionError('custom str hook')
            def __hash__(self):
                raise AssertionError('custom hash hook')
        data = CallbackData('yes')
        menu = Menu(InlineRow(InlineButton.callback('old', data, style='primary')))
        result = menu.rename_callbacks({'yes': 'new'})
        self.assertIsInstance(result, Menu)
        wire = result.to_dict()['inline_keyboard'][0][0]
        self.assertEqual(wire['text'], 'new')
        self.assertIs(wire['callback_data'], data)
        self.assertEqual(wire['style'], 'primary')
        for labels in ({}, {'missing': 'new'}):
            copy = menu.rename_callbacks(labels)
            self.assertIsNot(copy, menu)
            self.assertEqual(copy.to_dict(), menu.to_dict())
            copy.row(InlineButton.disabled('extra'))
            self.assertEqual(len(menu.to_dict()['inline_keyboard']), 1)
        self.assertEqual(InlineKeyboard().rename_callbacks({'yes': 'new'}).to_dict(),
                         {'inline_keyboard': []})

    def test_bounded_plain_map_and_neutral_errors_before_layout(self):
        menu = InlineKeyboard(InlineRow(InlineButton.callback('old', 'yes')))
        before = menu.to_dict()
        class Map(dict):
            pass
        class Label(str):
            pass
        for labels in (None, [('yes', 'new')], Map(yes='new'), {1: 'new'},
                       {'yes': None}, {'yes': Label('new')}):
            with self.assertRaises(TypeError):
                menu.rename_callbacks(labels)
        for labels in ({'yes': 'new', '': 'other'}, {'ی' * 33: 'x'},
                       {'yes': 'x' * 4097}, {'yes': 'PRIVATE\ud800'},
                       {str(i): 'x' for i in range(257)},
                       {str(i): '😀' * 4096 for i in range(33)}):
            with self.assertRaises(ValueError) as caught:
                menu.rename_callbacks(labels)
            self.assertNotIn('PRIVATE', str(caught.exception))
            self.assertIsNone(caught.exception.__context__)
            self.assertEqual(menu.to_dict(), before)
        label = '😀' * 4096
        data = 'ی' * 32
        menu = InlineKeyboard(InlineRow(InlineButton.callback('old', data)))
        self.assertEqual(menu.rename_callbacks({data: label}).to_dict()['inline_keyboard'][0][0]['text'], label)

    def test_invalid_colliding_key_never_runs_custom_equality_on_validation(self):
        class Collision:
            armed = False
            def __hash__(self):
                return hash('yes')
            def __eq__(self, other):
                if self.armed:
                    raise AssertionError('custom equality hook')
                return False
        key = Collision()
        labels = {key: 'invalid', 'yes': 'valid'}
        del labels[key]
        labels[key] = 'invalid'
        key.armed = True
        menu = InlineKeyboard()
        with self.assertRaises(TypeError):
            menu.rename_callbacks(labels)
