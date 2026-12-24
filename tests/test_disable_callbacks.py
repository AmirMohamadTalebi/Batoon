import unittest
from batoon import InlineButton, InlineKeyboard, InlineRow

class DisableCallbacksTests(unittest.TestCase):
    def test_literal_duplicates_keep_layout_and_other_actions(self) -> None:
        menu = InlineKeyboard(
            InlineRow(InlineButton.callback('تایید', 'yes', style='success'),
                      InlineButton.callback('other', 'YES'),
                      InlineButton.link('link', 'https://example.invalid')),
            InlineRow(InlineButton.callback('again', 'yes'),
                      InlineButton.copy_text('copy', 'yes'),
                      InlineButton.web_app('app', 'https://example.invalid')),
            InlineRow(InlineButton.disabled('old'), InlineButton.callback('group', 'yes:1')),
        )
        before = menu.to_dict()
        result = menu.disable_callbacks('yes', 'yes')
        expected = menu.to_dict()
        expected['inline_keyboard'][0][0] = {'text': 'تایید', 'disabled': {}}
        expected['inline_keyboard'][1][0] = {'text': 'again', 'disabled': {}}
        self.assertEqual(result.to_dict(), expected)
        self.assertEqual(menu.to_dict(), before)
        result.row(InlineButton.disabled('extra'))
        self.assertEqual(menu.to_dict(), before)

    def test_empty_missing_and_subclass_layout(self) -> None:
        class Menu(InlineKeyboard):
            pass
        menu = Menu(InlineRow(InlineButton.callback('a', 'a')))
        for selectors in ((), ('missing',)):
            result = menu.disable_callbacks(*selectors)
            self.assertIsInstance(result, Menu)
            self.assertIsNot(result, menu)
            self.assertEqual(result.to_dict(), menu.to_dict())
            result.row(InlineButton.disabled('extra'))
            self.assertEqual(len(menu.to_dict()['inline_keyboard']), 1)
        empty = InlineKeyboard()
        self.assertIsNot(empty.disable_callbacks('a'), empty)
        self.assertEqual(empty.disable_callbacks('a').to_dict(), {'inline_keyboard': []})

    def test_exact_utf8_bounds_and_neutral_invalid_selectors(self) -> None:
        class Custom(str):
            def __hash__(self) -> int:
                raise AssertionError('hash must not run')
        data = 'ی' * 32
        menu = InlineKeyboard(InlineRow(InlineButton.callback('a', data)))
        before = menu.to_dict()
        self.assertEqual(menu.disable_callbacks(*([data] * 256)).to_dict(),
                         {'inline_keyboard': [[{'text': 'a', 'disabled': {}}]]})
        for invalid in ('', 'ی' * 33, 'private-selector\ud800'):
            with self.subTest(kind=type(invalid)):
                with self.assertRaises(ValueError) as caught:
                    menu.disable_callbacks(data, invalid)
                self.assertNotIn('private-selector', str(caught.exception))
                self.assertIsNone(caught.exception.__context__)
                self.assertEqual(menu.to_dict(), before)
        for invalid in (None, True, Custom('private-selector')):
            with self.assertRaises(TypeError):
                menu.disable_callbacks(invalid)  # type: ignore[arg-type]
        with self.assertRaises(ValueError):
            menu.disable_callbacks(*([data] * 257))
        self.assertEqual(menu.to_dict(), before)

    def test_existing_callback_subclass_uses_literal_text(self) -> None:
        class Custom(str):
            def __str__(self) -> str:
                raise AssertionError('custom str hook must not run')
            def __hash__(self) -> int:
                raise AssertionError('custom hash hook must not run')
        menu = InlineKeyboard(InlineRow(InlineButton.callback('a', Custom('yes'))))
        self.assertEqual(menu.disable_callbacks('yes').to_dict(),
                         {'inline_keyboard': [[{'text': 'a', 'disabled': {}}]]})
