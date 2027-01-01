"""Fixed ASCII control classification and ordinary public form-key validation."""
import unittest

from batoon import FormField, FormSchema
from batoon.form_schema import _ASCII_CONTROL_KEY, _key


def reference_key(value):
    if type(value) is not str:
        raise TypeError("Form schema keys must be plain strings.")
    if len(value) > 128:
        raise ValueError("Form schema key exceeds its UTF-8 byte limit.")
    size = None
    try:
        size = len(value.encode("utf-8"))
    except UnicodeError:
        pass
    if size is None:
        raise ValueError("Form schema key must contain valid UTF-8 text.")
    if size > 128:
        raise ValueError("Form schema key exceeds its UTF-8 byte limit.")
    if not value.strip() or any(ord(char) < 32 or ord(char) == 127 for char in value):
        raise ValueError("Form schema keys must be nonblank text without ASCII control characters.")
    return value,size


class FormSchemaKeyScanTests(unittest.TestCase):
    def test_fixed_character_class_matches_all_unicode_codepoints(self):
        # Single-codepoint predicate comparison, no caller-selected regex.
        for codepoint in range(0x110000):
            expected = codepoint < 32 or codepoint == 127
            if (_ASCII_CONTROL_KEY.search(chr(codepoint)) is not None) != expected:
                self.fail(f"Different fixed character predicate at U+{codepoint:04X}")

    def test_key_validation_reference_and_error_order(self):
        class CustomString(str):
            pass
        values = (
            None, 1, True, CustomString("key"), "", " ", "   ",
            "name", "quantity", "نام", "مقدار", "گروه‌ها", "🌱",
            "x"*128, "x"*129, "ی"*64, "ی"*65, "🌱"*32, "🌱"*33,
            "\ud800", "x"*128+"\ud800", "x"*127+"\ud800",
            "x"*130+"\n", "x"*127+"\n", "x\u0080", "x\u0085",
            "x\u00a0", "x\u2003", "x\ufeff", "\u2003",
        )+tuple("x"+chr(i)+"y" for i in range(128))
        for value in values:
            try:
                expected = reference_key(value)
            except (TypeError,ValueError) as before:
                with self.assertRaises(type(before)) as after:
                    _key(value)
                self.assertEqual(str(after.exception),str(before))
            else:
                self.assertEqual(_key(value),expected)

    def test_public_form_schema_config_and_batch_values(self):
        keys=("title","count","نام","مقدار","گروه‌ها","نوع 🌱","x\u0080")
        field=FormField.text(min_length=1,max_length=128)
        schema=FormSchema({key:field for key in keys})
        row={key:"نمونه" for key in keys}
        self.assertEqual(schema.validate(row).values,row)
        self.assertEqual(schema.validate_rows([row]*32).values,(row,)*32)
        self.assertEqual(tuple(schema.validate(row).values),keys)
        for malformed in ("x\x00","x\x1f","x\x7f"):
            with self.assertRaisesRegex(ValueError,"ASCII control"):
                FormSchema({malformed:field})
            with self.assertRaisesRegex(ValueError,"ASCII control"):
                schema.validate({malformed:"نمونه"})
            with self.assertRaisesRegex(ValueError,"ASCII control"):
                schema.validate_rows([row,{malformed:"نمونه"}])


if __name__=="__main__":
    unittest.main()
