"""Uninterrupted telephone spelling keeps the original Unicode/lexical grammar."""

import itertools
import random
import unicodedata
import unittest

import batoon as bt


def _reference(raw):
    """Independent scalar state machine, before the native grammar path."""
    if not 1 <= len(raw) <= 128:
        return None
    raw = raw.strip(" ")
    positive = raw.startswith("+")
    digits = []
    pending_separator = False
    for char in raw[1:] if positive else raw:
        digit = unicodedata.decimal(char, -1)
        if digit >= 0:
            digits.append(str(digit))
            if len(digits) > 32:
                return None
            pending_separator = False
        elif char in " -" and digits and not pending_separator:
            pending_separator = True
        else:
            return None
    if not digits or pending_separator:
        return None
    return ("+" if positive else "") + "".join(digits)


class PhoneDecimalFastPathTests(unittest.TestCase):
    def test_every_decimal_digit_through_both_public_apis(self):
        field = bt.FormField.phone_number()
        count = 0
        for cp in range(0x110000):
            char = chr(cp)
            if not char.isdecimal():
                continue
            expected = str(unicodedata.decimal(char))
            for raw, result in ((char, expected), ("+0" + char + "۲", "+0" + expected + "2"),
                                (" " + char + " ", expected), (char * 32, expected * 32)):
                self.assertEqual(bt.Contact(raw, "Synthetic").normalized_phone_number, result)
                self.assertEqual(field.parse(raw).value, result)
            self.assertIsNone(bt.Contact(char * 33, "Synthetic").normalized_phone_number)
            self.assertEqual(field.parse(char * 33).reason, "invalid_phone_number")
            count += 1
        self.assertGreater(count, 500)

    def test_mixed_decimal_and_separators_against_independent_grammar(self):
        field = bt.FormField.phone_number()
        alphabet = ("0", "۲", "٩", "𝟏", " ", "-", "+", "\t", "²", "\ud800")
        for length in range(5):
            for tokens in itertools.product(alphabet, repeat=length):
                raw = "".join(tokens)
                expected = _reference(raw)
                self.assertEqual(bt.Contact(raw, "Synthetic").normalized_phone_number, expected)
                self.assertEqual(field.parse(raw).value, expected)

    def test_random_long_and_valid_separated_spellings(self):
        rng = random.Random(108)
        field = bt.FormField.phone_number()
        digits = ("0", "۱", "٢", "３", "𝟒", "५")
        alphabet = digits + (" ", "-", "+", "x", "\t", "²", "\ud800")
        samples = ["".join(rng.choices(alphabet, k=rng.randrange(132))) for _ in range(4000)]
        for _ in range(500):
            count = rng.randrange(1, 34)
            body = rng.choice(digits)
            for _ in range(count - 1):
                body += rng.choice(("", " ", "-")) + rng.choice(digits)
            samples.append(" " * rng.randrange(4) + rng.choice(("", "+")) + body + " " * rng.randrange(4))
        for raw in samples:
            expected = _reference(raw)
            self.assertEqual(bt.Contact(raw, "Synthetic").normalized_phone_number, expected)
            self.assertEqual(field.parse(raw).value, expected)

    def test_bounds_and_no_input_identity_or_country_inference(self):
        field = bt.FormField.phone_number(min_digits=1, max_digits=32)
        for raw, value in (
            ("+" + "0" * 32, "+" + "0" * 32),
            (" " * 127 + "۱", "1"),
            (" " * 95 + "+" + "۰" * 32, "+" + "0" * 32),
            ("00" + "۰" * 30, "0" * 32),
            ("0-۰ 𝟎", "000"),
        ):
            self.assertEqual(field.parse(raw).value, value)
            contact = bt.Contact(raw, "Synthetic")
            self.assertEqual(contact.phone_number, raw)
            self.assertEqual(contact.normalized_phone_number, value)
        for raw in (" " * 128 + "1", "+ 1", "1-", "1  2", "1²", "＋۱", "+", " ", ""):
            self.assertIsNone(bt.Contact(raw, "Synthetic").normalized_phone_number)
            self.assertFalse(field.parse(raw).ok)
        class CustomText(str):
            def isdecimal(self):
                raise AssertionError("nonplain strings must not be inspected")
        value = CustomText("123")
        self.assertIsNone(bt.Contact(value, "Synthetic").normalized_phone_number)
        self.assertEqual(field.parse(value).reason, "not_text")
