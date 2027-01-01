"""Synthetic local keyboard re-layout: no send, no provider."""
from itertools import permutations
import unittest

import batoon as bt
from test_offline_network import block_external_network


class KeyboardRelayoutTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(block_external_network())

    def test_inline_store_menu_all_actions_and_independent_layout(self):
        products = bt.InlineButton.callback("محصولات", "products", style="primary")
        help_button = bt.InlineButton.link("راهنما", "https://example.invalid/help")
        checkout = bt.InlineButton.callback("خرید", "checkout", style="success")
        app = bt.InlineButton.web_app("اپ", "https://example.invalid/app")
        copy_button = bt.InlineButton.copy_text("کپی", "code")
        disabled = bt.InlineButton.disabled("ناموجود")
        kb = bt.InlineKeyboard(bt.InlineRow(products, checkout), bt.InlineRow(help_button, app),
                               bt.InlineRow(copy_button, disabled))
        original = kb.to_dict()
        relaid = kb.relayout((0, 2), (1,), (3, 5, 4))
        expected = [[products, help_button], [checkout], [app, disabled, copy_button]]
        self.assertEqual(relaid.to_dict(), {
            "inline_keyboard": [[button.to_dict() for button in row] for row in expected]
        })
        for actual_row, expected_row in zip(relaid._rows, expected, strict=True):
            for actual, wanted in zip(actual_row.buttons, expected_row, strict=True):
                self.assertIs(actual, wanted)
        self.assertEqual(kb.to_dict(), original)
        relaid.row(bt.InlineButton.callback("جدید", "new"))
        self.assertEqual(kb.to_dict(), original)
        kb.row(bt.InlineButton.callback("قدیمی", "old"))
        self.assertEqual(len(relaid.to_dict()["inline_keyboard"]), 4)

    def test_reply_keeps_plain_and_typed_buttons_even_duplicate_labels(self):
        typed = bt.KeyboardButton("یکسان", style="primary")
        contact = bt.KeyboardButton.contact("CONTACT")
        location = bt.KeyboardButton.location("LOCATION", style="success")
        app = bt.KeyboardButton.web_app("APP", "https://example.invalid/app")
        kb = bt.ReplyKeyboardMarkup(("یکسان", typed), (contact, location, app))
        before = kb.to_dict()
        relaid = kb.relayout((1, 0), (4, 3, 2))
        self.assertEqual(relaid.to_dict(), {"keyboard": [
            [typed.to_dict(), "یکسان"], [app.to_dict(), location.to_dict(), contact.to_dict()]
        ]})
        self.assertIs(relaid._rows[0][0], typed)
        self.assertIs(relaid._rows[1][2], contact)
        relaid.row("new")
        self.assertEqual(kb.to_dict(), before)

    def test_permutations_preserve_all_duplicate_callback_positions(self):
        buttons = [bt.InlineButton.callback(str(i), "same") for i in range(5)]
        kb = bt.InlineKeyboard.from_buttons(buttons, columns=3)
        for order in permutations(range(5)):
            relaid = kb.relayout(order[:2], order[2:4], order[4:])
            self.assertEqual([button for row in relaid.to_dict()["inline_keyboard"] for button in row],
                             [buttons[i].to_dict() for i in order])

    def test_invalid_plans_leave_source_unchanged(self):
        for kb in (bt.InlineKeyboard.from_buttons([bt.InlineButton.callback(str(i), str(i))
                                                   for i in range(3)]),
                   bt.ReplyKeyboardMarkup(("a", "b", "c"))):
            before = kb.to_dict()
            for plan in ((), ((0, 1),), ((0, 1, 1),), ((0, 1, 3),), ((-1, 0, 1),),
                         ((0, 1, 2), ()), ((0, 1, 2), (0,))):
                with self.assertRaises(ValueError):
                    kb.relayout(*plan)
                self.assertEqual(kb.to_dict(), before)
            for plan in (([0, 1, 2],), ((False, 1, 2),), (("0", 1, 2),), ((0.0, 1, 2),)):
                with self.assertRaises(TypeError):
                    kb.relayout(*plan)
                self.assertEqual(kb.to_dict(), before)

    def test_bounds_and_empty_builder(self):
        inline = bt.InlineKeyboard()
        self.assertEqual(inline.relayout().to_dict(), inline.to_dict())
        with self.assertRaises(ValueError):
            inline.relayout((0,))
        reply = bt.ReplyKeyboardMarkup()
        empty = reply.relayout()
        with self.assertRaises(ValueError):
            empty.to_dict()
        empty.row("ready")
        with self.assertRaises(ValueError):
            reply.to_dict()

        buttons = [bt.InlineButton.callback(str(i), str(i)) for i in range(256)]
        inline = bt.InlineKeyboard.from_buttons(buttons, columns=4)
        plan = tuple(tuple(range(i + 3, i - 1, -1)) for i in range(0, 256, 4))
        self.assertEqual(len(inline.relayout(*plan).to_dict()["inline_keyboard"]), 64)
        with self.assertRaises(ValueError):
            inline.relayout(tuple(range(5)), *plan[1:])
        inline.row(bt.InlineButton.disabled("extra"))
        with self.assertRaises(ValueError):
            inline.relayout(*plan)

        reply = bt.ReplyKeyboardMarkup.from_buttons([str(i) for i in range(256)], columns=64)
        result = reply.relayout(*plan)
        self.assertEqual(len(result.to_dict()["keyboard"]), 64)
        with self.assertRaises(ValueError):
            reply.relayout(tuple(range(65)))
        with self.assertRaises(ValueError):
            bt.ReplyKeyboardMarkup(tuple(str(i) for i in range(65))).relayout()
        with self.assertRaises(ValueError):
            bt.ReplyKeyboardMarkup(*(("a",) for _ in range(65))).relayout()
        with self.assertRaises(ValueError):
            bt.ReplyKeyboardMarkup.from_buttons([str(i) for i in range(257)], columns=64).relayout()


if __name__ == "__main__":
    unittest.main()
