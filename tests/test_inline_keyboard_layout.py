"""Deferred offline regressions for a convenient flat inline keyboard layout."""
import unittest

import batoon as bt


class InlineKeyboardLayoutTests(unittest.TestCase):
    def test_default_preserves_actions_order_and_does_not_mutate_input(self):
        items = [
            bt.InlineButton.callback("انتخاب", "select", style="success"),
            bt.InlineButton.link("راهنما", "https://example.invalid/"),
            bt.InlineButton.disabled("پایان"),
        ]
        before = list(items)
        expected = {"inline_keyboard": [
            [before[0].to_dict(), before[1].to_dict()], [before[2].to_dict()],
        ]}
        keys = bt.InlineKeyboard.from_buttons(items)
        self.assertEqual(items, before)
        items.clear()
        self.assertEqual(keys.to_dict(), expected)

    def test_tuple_width_bounds_and_subclass_preserve_existing_shape(self):
        class CustomKeyboard(bt.InlineKeyboard):
            pass

        items = tuple(bt.InlineButton.callback(str(i), str(i)) for i in range(5))
        for columns, row_lengths in ((1, [1] * 5), (3, [3, 2]), (4, [4, 1])):
            with self.subTest(columns=columns):
                keys = CustomKeyboard.from_buttons(items, columns=columns)
                self.assertIs(type(keys), CustomKeyboard)
                rows = keys.to_dict()["inline_keyboard"]
                self.assertEqual([len(row) for row in rows], row_lengths)
                self.assertEqual([item for row in rows for item in row],
                                 [button.to_dict() for button in items])
        self.assertEqual(bt.InlineKeyboard().to_dict(), {"inline_keyboard": []})

    def test_copy_can_extend_a_template_without_changing_other_layouts(self):
        class CustomKeyboard(bt.InlineKeyboard):
            pass

        base = CustomKeyboard.from_buttons([bt.InlineButton.callback("Help", "help")])
        original = base.to_dict()
        admin = base.copy()
        self.assertIs(type(admin), CustomKeyboard)
        self.assertIsNot(admin, base)
        admin.row(bt.InlineButton.callback("Admin", "admin"))
        self.assertEqual(base.to_dict(), original)
        base.row(bt.InlineButton.callback("Contact", "contact"))
        self.assertEqual(admin.to_dict(), {"inline_keyboard": [
            [{"text": "Help", "callback_data": "help"}],
            [{"text": "Admin", "callback_data": "admin"}],
        ]})
        self.assertEqual(bt.InlineKeyboard().copy().to_dict(), {"inline_keyboard": []})

    def test_compose_keeps_sections_and_independent_rows(self):
        class Menu(bt.InlineKeyboard):
            pass

        first = bt.InlineKeyboard().row(bt.InlineButton.callback("Help", "help"))
        second = bt.InlineKeyboard().row(bt.InlineButton.link("Site", "https://example.invalid/"))
        original_first, original_second = first.to_dict(), second.to_dict()
        combined = Menu.compose(first, bt.InlineKeyboard(), second, first)
        self.assertIs(type(combined), Menu)
        self.assertEqual(combined.to_dict()["inline_keyboard"],
                         original_first["inline_keyboard"] + original_second["inline_keyboard"]
                         + original_first["inline_keyboard"])
        combined.row(bt.InlineButton.callback("Back", "back"))
        first.row(bt.InlineButton.callback("Other", "other"))
        self.assertEqual(combined.to_dict()["inline_keyboard"][0], original_first["inline_keyboard"][0])
        self.assertEqual(second.to_dict(), original_second)
        self.assertEqual(Menu.compose().to_dict(), {"inline_keyboard": []})
        with self.assertRaises(TypeError):
            Menu.compose(second, bt.ReplyKeyboardMarkup(["Help"]))
        self.assertEqual(second.to_dict(), original_second)

    def test_invalid_columns_and_flat_items_are_rejected(self):
        button = bt.InlineButton.callback("ok", "yes")
        cases = (
            ([], 2, ValueError), ((button,), 0, ValueError),
            ((button,), 5, ValueError), ((button,), True, TypeError),
            ((button,), 2.0, TypeError), ("ordinary text", 2, TypeError),
            (b"bytes", 2, TypeError), ((item for item in (button,)), 2, TypeError),
            ([button, bt.KeyboardButton("reply")], 1, TypeError),
            ([button, "plain label"], 2, TypeError),
            ([bt.InlineRow(button)], 2, TypeError),
        )
        for buttons, columns, error in cases:
            with self.subTest(columns=columns, error=error), self.assertRaises(error):
                bt.InlineKeyboard.from_buttons(buttons, columns=columns)
