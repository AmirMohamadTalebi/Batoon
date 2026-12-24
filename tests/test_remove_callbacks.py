import unittest
from batoon import InlineButton, InlineKeyboard, InlineRow


class RemoveCallbacksTests(unittest.TestCase):
    def test_literal_duplicates_removed_empty_rows_dropped(self):
        menu = InlineKeyboard(
            InlineRow(InlineButton.callback('remove', 'yes', style='success'),
                      InlineButton.callback('case', 'YES'),
                      InlineButton.link('link', 'https://example.invalid', style='primary')),
            InlineRow(InlineButton.callback('all', 'yes'), InlineButton.callback('again', 'yes')),
            InlineRow(InlineButton.copy_text('copy', 'yes'),
                      InlineButton.web_app('app', 'https://example.invalid'),
                      InlineButton.disabled('old'), InlineButton.callback('group', 'yes:1')),
        )
        before = menu.to_dict()
        result = menu.remove_callbacks('yes', 'yes')
        self.assertEqual(result.to_dict(), {'inline_keyboard': [before['inline_keyboard'][0][1:], before['inline_keyboard'][2]]})
        self.assertEqual(menu.to_dict(), before)
        result.row(InlineButton.disabled('extra'))
        self.assertEqual(menu.to_dict(), before)
        all_removed = InlineKeyboard(InlineRow(InlineButton.callback('a', 'a'))).remove_callbacks('a')
        self.assertEqual(all_removed.to_dict(), {'inline_keyboard': []})

    def test_empty_missing_subclass_and_existing_callback_subclass(self):
        class Menu(InlineKeyboard):
            pass
        class CallbackData(str):
            def __str__(self):
                raise AssertionError('custom str hook')
            def __hash__(self):
                raise AssertionError('custom hash hook')
        menu = Menu(InlineRow(InlineButton.callback('old', CallbackData('yes'))))
        for selectors in ((), ('missing',)):
            result = menu.remove_callbacks(*selectors)
            self.assertIsInstance(result, Menu)
            self.assertIsNot(result, menu)
            self.assertEqual(result.to_dict(), menu.to_dict())
            result.row(InlineButton.disabled('extra'))
            self.assertEqual(len(menu.to_dict()['inline_keyboard']), 1)
        self.assertEqual(menu.remove_callbacks('yes').to_dict(), {'inline_keyboard': []})
        self.assertEqual(InlineKeyboard().remove_callbacks('yes').to_dict(), {'inline_keyboard': []})

    def test_selector_bounds_neutral_errors_and_original_unchanged(self):
        class Selector(str):
            def __hash__(self):
                raise AssertionError('custom hash hook')
        data = 'ی' * 32
        menu = InlineKeyboard(InlineRow(InlineButton.callback('a', data)))
        before = menu.to_dict()
        self.assertEqual(menu.remove_callbacks(*([data] * 256)).to_dict(), {'inline_keyboard': []})
        for invalid in ('', 'ی' * 33, 'private-selector\ud800'):
            with self.assertRaises(ValueError) as caught:
                menu.remove_callbacks(data, invalid)
            self.assertNotIn('private-selector', str(caught.exception))
            self.assertIsNone(caught.exception.__context__)
            self.assertEqual(menu.to_dict(), before)
        for invalid in (None, True, Selector('private-selector')):
            with self.assertRaises(TypeError):
                menu.remove_callbacks(invalid)
        with self.assertRaises(ValueError):
            menu.remove_callbacks(*([data] * 257))
        self.assertEqual(menu.to_dict(), before)
