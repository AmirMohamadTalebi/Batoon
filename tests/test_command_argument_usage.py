"""Literal developer positional help; no command parsing or display action."""
import unittest

import batoon as bt


class CommandArgumentUsageTests(unittest.TestCase):
    def test_all_nine_field_kinds_order_and_trailing_defaults(self):
        arguments = bt.CommandArguments({
            "integer":bt.FormField.integer(minimum=0,maximum=100),
            "text":bt.FormField.text(),
            "choice":bt.FormField.choice(("configured-only","alternate")),
            "date":bt.FormField.iso_date(),
            "decimal":bt.FormField.fixed_decimal(scale=2,minimum="0",maximum="9"),
            "phone":bt.FormField.phone_number(),
            "clock":bt.FormField.clock_time(),
            "email":bt.FormField.email_address(),
            "duration":bt.FormField.duration_minutes(minimum=0,maximum=3000),
        }, defaults={"duration":1530,"email":"sample@example.invalid"})
        expected=(
            "<integer:INTEGER> (required)\n"
            "<text:TEXT> (required)\n"
            "<choice:CHOICE> (required)\n"
            "<date:YYYY-MM-DD> (required)\n"
            "<decimal:DECIMAL> (required)\n"
            "<phone:PHONE> (required)\n"
            "<clock:HH:MM> (required)\n"
            "[<email:EMAIL>] (default configured)\n"
            "[<duration:MINUTES|H:MM>] (default configured)"
        )
        self.assertEqual(arguments.usage(),expected)
        self.assertNotIn("configured-only",expected)
        self.assertNotIn("alternate",expected)
        self.assertNotIn("sample@example.invalid",expected)
        self.assertNotIn("1530",expected)
        snapshot=arguments.to_dict()
        recovered=bt.CommandArguments.from_dict(snapshot)
        self.assertEqual(recovered.usage(),expected)
        self.assertEqual(recovered.to_dict(),snapshot)
        parsed=arguments.parse(bt.CommandTokens(("2","نمونه","configured-only","2030-01-01","2.5","001","09:30"),None))
        self.assertTrue(parsed.ok)
        self.assertEqual(parsed.values["duration"],1530)
        self.assertEqual(parsed.values["email"],"sample@example.invalid")
        self.assertEqual(arguments.usage(),expected)
        self.assertEqual(arguments.to_dict(),snapshot)

    def test_unicode_and_punctuation_keys_are_literal_display_labels(self):
        keys=("تعداد","item-count","نام محصول","a:b","a'b","a[2]","line\u2028break",
              "direction\u200fmark","🌱 label","a\\b")
        arguments=bt.CommandArguments({key:bt.FormField.text() for key in keys})
        expected=[
            "<تعداد:TEXT> (required)",
            "<item-count:TEXT> (required)",
            "<'نام محصول':TEXT> (required)",
            "<'a:b':TEXT> (required)",
            '<"a\'b":TEXT> (required)',
            "<'a[2]':TEXT> (required)",
            "<'line\\u2028break':TEXT> (required)",
            "<'direction\\u200fmark':TEXT> (required)",
            "<'🌱 label':TEXT> (required)",
            "<'a\\\\b':TEXT> (required)",
        ]
        self.assertEqual(arguments.usage().splitlines(),expected)
        self.assertNotIn("\u2028",arguments.usage())
        self.assertNotIn("\u200f",arguments.usage())
        self.assertEqual(bt.CommandArguments.from_dict(arguments.to_dict()).usage(),arguments.usage())

    def test_no_defaults_all_defaults_and_maximum_order(self):
        fields={f"field{i}":bt.FormField.text() for i in range(32)}
        arguments=bt.CommandArguments(fields)
        self.assertEqual(arguments.usage().splitlines(),
                         [f"<field{i}:TEXT> (required)" for i in range(32)])
        optional=bt.CommandArguments(fields,defaults={key:"sample-value" for key in reversed(fields)})
        self.assertEqual(optional.usage().splitlines(),
                         [f"[<field{i}:TEXT>] (default configured)" for i in range(32)])
        self.assertNotIn("sample-value",optional.usage())
        self.assertEqual(optional.parse(bt.CommandTokens((),None)).values,
                         {key:"sample-value" for key in fields})


if __name__=="__main__":
    unittest.main()
