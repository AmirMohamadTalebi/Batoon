"""Ordinary local display-name reads preserve the original name composition."""
import itertools
import unittest

from batoon import Chat, ChatFullInfo, Contact, User


def reference_part(value):
    if not isinstance(value, str):
        return None
    part = str.strip(value)
    if not part:
        return None
    try:
        str.encode(part, "utf-8")
    except UnicodeError:
        return None
    return part


def reference_join(first, last):
    parts = (reference_part(first), reference_part(last))
    return " ".join(part for part in parts if part is not None) or None


class DisplayNameFastPathTests(unittest.TestCase):
    def test_ordinary_names_and_title_precedence(self):
        variants = (
            None, "", " ", " Mina ", "Sara", " علی ", "رضایی", "😊",
            "e\u0301", "\u2003مریم\u00a0", "\tمینا\n", "نام خانوادگی",
            "نام" * 100, "Example" * 100, 42, [],
        )
        for first, last in itertools.product(variants, repeat=2):
            expected = reference_join(first, last)
            user = User(1, first_name=first, last_name=last)
            contact = Contact("00-SYNTHETIC", first, last)
            for result in (user.full_name, contact.full_name):
                self.assertEqual(result, expected)
                self.assertIs(type(result), type(expected))
            for title in (None, " ", " گروه تمرین ", "Mixed 🌱"):
                chat_expected = reference_part(title) or expected
                for model in (Chat, ChatFullInfo):
                    chat = model(2, title=title, first_name=first, last_name=last)
                    self.assertEqual(chat.display_name, chat_expected)
                    self.assertIs(type(chat.display_name), type(chat_expected))
        # Values remain detached and original wire spelling is unchanged.
        raw = {"id": 4, "first_name": " علی ", "last_name": "رضایی", "username": "example"}
        user = User.from_dict(raw)
        self.assertEqual(user.full_name, "علی رضایی")
        self.assertIs(user.raw, raw)
        self.assertEqual(raw["first_name"], " علی ")


if __name__ == "__main__":
    unittest.main()
