import unittest
from batoon import InlineButton, InlineKeyboard, InlineRow


class ReplaceCallbacksTests(unittest.TestCase):
    def test_duplicates_replace_once_preserve_other_actions_and_layout(self):
        menu = InlineKeyboard(
            InlineRow(InlineButton.callback('old', 'old', style='success'),
                      InlineButton.callback('next', 'next'),
                      InlineButton.link('link', 'https://example.invalid')),
            InlineRow(InlineButton.callback('again', 'old'),
                      InlineButton.copy_text('copy', 'old'),
                      InlineButton.disabled('old')),
        )
        before = menu.to_dict()
        newer = InlineButton.callback('new', 'next', style='danger')
        final = InlineButton.web_app('form', 'https://example.invalid/form', style='primary')
        mapping = {'old': newer, 'next': final}
        result = menu.replace_callbacks(mapping)
        expected = menu.to_dict()
        expected['inline_keyboard'][0][0] = newer.to_dict()
        expected['inline_keyboard'][0][1] = final.to_dict()
        expected['inline_keyboard'][1][0] = newer.to_dict()
        self.assertEqual(result.to_dict(), expected)
        mapping.clear()
        newer.__init__('changed', callback_data='changed')
        self.assertEqual(result.to_dict(), expected)
        result.row(InlineButton.disabled('extra'))
        self.assertEqual(menu.to_dict(), before)

    def test_empty_missing_subclass_and_existing_callback_subclass(self):
        class Menu(InlineKeyboard):
            pass
        class CallbackData(str):
            def __str__(self):
                raise AssertionError('custom str hook')
            def __hash__(self):
                raise AssertionError('custom hash hook')
        menu = Menu(InlineRow(InlineButton.callback('old', CallbackData('yes'))))
        for mapping in ({}, {'missing': InlineButton.disabled('new')}):
            result = menu.replace_callbacks(mapping)
            self.assertIsInstance(result, Menu)
            self.assertIsNot(result, menu)
            self.assertEqual(result.to_dict(), menu.to_dict())
            result.row(InlineButton.disabled('extra'))
            self.assertEqual(len(menu.to_dict()['inline_keyboard']), 1)
        self.assertEqual(menu.replace_callbacks({'yes': InlineButton.disabled('new')}).to_dict(),
                         {'inline_keyboard': [[{'text': 'new', 'disabled': {}}]]})

    def test_exact_native_replacements_bounds_and_neutral_invalid(self):
        menu = InlineKeyboard(InlineRow(InlineButton.callback('old', 'yes')))
        before = menu.to_dict()
        class Mapping(dict):
            pass
        class Button(InlineButton):
            pass
        class Text(str):
            pass
        for mapping in (None, Mapping(), {'yes': {}}, {'yes': Button.disabled('new')},
                        {True: InlineButton.disabled('new')},
                        {'yes': InlineButton.disabled(Text('new'))}):
            with self.assertRaises(TypeError):
                menu.replace_callbacks(mapping)
        forged = InlineButton.callback('bad', 'x')
        object.__setattr__(forged, 'url', 'https://example.invalid')
        malformed = InlineButton.disabled('bad')
        object.__setattr__(malformed, 'text', 'PRIVATE\ud800')
        for mapping in ({'yes': object.__new__(InlineButton)}, {'yes': forged}, {'yes': malformed},
                        {'yes': InlineButton.disabled('x' * 4097)},
                        {'': InlineButton.disabled('new')}, {'ی' * 33: InlineButton.disabled('new')},
                        {str(i): InlineButton.disabled('new') for i in range(257)},
                        {str(i): InlineButton.disabled('😀' * 4096) for i in range(33)}):
            with self.assertRaises(ValueError) as caught:
                menu.replace_callbacks(mapping)
            self.assertNotIn('PRIVATE', str(caught.exception))
            self.assertEqual(menu.to_dict(), before)
        data = 'ی' * 32
        label = '😀' * 4096
        menu = InlineKeyboard(InlineRow(InlineButton.callback('old', data)))
        self.assertEqual(menu.replace_callbacks({data: InlineButton.disabled(label)}).to_dict(),
                         {'inline_keyboard': [[{'text': label, 'disabled': {}}]]})

    def test_invalid_key_collision_before_row_lookup(self):
        class Collision:
            armed = False
            def __hash__(self):
                return hash('yes')
            def __eq__(self, other):
                if self.armed:
                    raise AssertionError('custom equality hook')
                return False
        key = Collision()
        mapping = {key: InlineButton.disabled('bad'), 'yes': InlineButton.disabled('new')}
        del mapping[key]
        mapping[key] = InlineButton.disabled('bad')
        key.armed = True
        with self.assertRaises(TypeError):
            InlineKeyboard().replace_callbacks(mapping)
