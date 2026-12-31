"""The lexical phone field uses the unchanged native Contact spelling grammar."""

import itertools
import json
import re
import unicodedata
import unittest

import batoon as bt
import httpx
from test_offline_network import block_external_network


class PhoneFieldTests(unittest.TestCase):
    def test_unicode_decimal_digits_preserve_zero_and_explicit_plus_only(self):
        field = bt.FormField.phone_number()
        examples = {
            " ۰۰۰-۱۲۳ ": "000123", "+۰۱ २३": "+0123", "00 012": "00012",
            "𝟎𝟏": "01", "0": "0", "+00": "+00", "0" * 32: "0" * 32,
            " " * 127 + "1": "1", "\u0660\u06f1\u0968": "012",
        }
        for raw, expected in examples.items():
            result = field.parse(raw)
            self.assertTrue(result.ok)
            self.assertEqual(result.value, expected)
            self.assertEqual(bt.Contact(raw, "Synthetic").normalized_phone_number, expected)
            self.assertEqual(field.parse(expected).value, expected)
            self.assertNotIn(expected, repr(result))

    def test_lexical_rejections_input_cap_and_strict_configured_digit_bounds(self):
        field = bt.FormField.phone_number(min_digits=2, max_digits=5)
        scenarios = (
            (None, "missing"), (123, "not_text"), (True, "not_text"),
            ("\ud800", "invalid_unicode"), (" " * 128 + "1", "input_too_large"),
            ("1", "out_of_range"), ("+1", "out_of_range"), ("012345", "out_of_range"),
            ("+", "invalid_phone_number"), ("＋1", "invalid_phone_number"),
            ("+ 1", "invalid_phone_number"), ("1- 2", "invalid_phone_number"),
            ("1  2", "invalid_phone_number"), ("1\u200f2", "invalid_phone_number"),
            ("1\t2", "invalid_phone_number"), ("\t12", "invalid_phone_number"),
            ("  ", "invalid_phone_number"), ("12-", "invalid_phone_number"),
            ("1²", "invalid_phone_number"), ("12#3", "invalid_phone_number"),
            ("1" * 33, "invalid_phone_number"), ("1\u00a02", "invalid_phone_number"),
        )
        for raw, reason in scenarios:
            self.assertEqual((field.parse(raw).value, field.parse(raw).reason), (None, reason))
        for raw in ("+01", "00 0", "00000"):
            self.assertTrue(field.parse(raw).ok)
        for low, high, error in ((True, 9, TypeError), (1, False, TypeError),
                                 (0, 9, ValueError), (4, 3, ValueError), (1, 33, ValueError),
                                 (1.0, 2, TypeError)):
            with self.assertRaises(error):
                bt.FormField.phone_number(min_digits=low, max_digits=high)

        class Hostile(str):
            def encode(self, *args, **kwargs):
                raise AssertionError("must not use custom string hooks")
            def __len__(self):
                raise AssertionError("must not use custom string hooks")
        hostile = Hostile("123")
        self.assertEqual(field.parse(hostile).reason, "not_text")
        self.assertIsNone(bt.Contact(hostile, "Synthetic").normalized_phone_number)

    def test_independent_small_grammar_and_unicode_decimal_characters(self):
        field = bt.FormField.phone_number()
        for count in range(5):
            for tokens in itertools.product(("0", "۲", " ", "-", "+", "\t", "²", "x"), repeat=count):
                raw = "".join(tokens)
                stripped = raw.strip(" ")
                if re.fullmatch(r"\+?\d+(?:[ -]\d+)*", stripped):
                    expected = "".join(str(unicodedata.decimal(c)) if c.isdecimal() else c
                                       for c in stripped if c not in " -")
                else:
                    expected = None
                self.assertEqual(field.parse(raw).value, expected)
                self.assertEqual(bt.Contact(raw, "Synthetic").normalized_phone_number, expected)
        for sample in ("۰", "٠", "०", "０", "𝟎", "𐒠"):
            self.assertEqual(field.parse(sample + "1").value, "01")


class PhoneFieldIntegrationTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.enterContext(block_external_network())
        def unexpected(request):
            self.fail("Lexical phone parsing must not make requests")
        http = httpx.AsyncClient(transport=httpx.MockTransport(unexpected), trust_env=False)
        self.addAsyncCleanup(http.aclose)
        self.bots = tuple(bt.Bot("SYNTHETIC_PHONE_TOKEN", platform=p, http_client=http) for p in ("bale", "telegram"))

    async def test_form_schema_draft_state_restart_and_prompt_reply(self):
        field = bt.FormField.phone_number(min_digits=3, max_digits=7)
        plan = bt.FormSchema({"phone": field, "note": bt.FormField.text(trim=True)})
        accepted = plan.validate({"note": " sample ", "phone": "۰۰۰-۱۲۳"})
        self.assertTrue(accepted.ok)
        self.assertEqual(accepted.values, {"phone": "000123", "note": "sample"})
        bad = plan.validate({"phone": "012-?", "note": "private"})
        self.assertIsNotNone(bad.issues)
        self.assertIn("invalid_phone_number", [i.reason for i in bad.issues])
        for bot in self.bots:
            draft = bt.FormDraft(plan)
            prompt = bt.Message.from_dict(bot, {"message_id": 1, "date": 4, "chat": {"id": -22, "type": "group"}})
            reply = bt.Message.from_dict(bot, {
                "message_id": 2, "date": 5, "chat": {"id": -22, "type": "group"},
                "from": {"id": 9, "first_name": "Synthetic", "is_bot": False},
                "reply_to_message": prompt.raw.copy(), "text": "+۰۰۰ ۱۲۳",
            })
            binding = bt.PromptBinding.from_message(prompt, user_id=9, field=field)
            self.assertEqual(binding.decode(reply).value, "+000123")
            step = draft.submit_reply(reply, bot=bot, chat_id=-22, prompt_id=1, user_id=9)
            self.assertTrue(step.ok)
            self.assertEqual(step.draft.values, {"phone": "+000123"})
            restored = bt.FormDraft(plan, values=json.loads(json.dumps(step.draft.values)))
            self.assertEqual(restored.next_key, "note")
            final = restored.submit("sample").draft
            corrected = final.revise("phone", "۰۱۲-۳۴").draft
            self.assertEqual(corrected.values, {"phone": "01234", "note": "sample"})
            with self.assertRaises(ValueError):
                bt.FormDraft(plan, values={"phone": "۰۱۲۳۴"})

    async def test_command_both_providers_option_value_and_optional_default(self):
        phone = bt.FormField.phone_number(min_digits=3, max_digits=7)
        args = bt.CommandArguments({"customer": bt.FormField.text(), "phone": phone}, defaults={"phone": "000123"})
        with self.assertRaises(ValueError):
            bt.CommandArguments({"customer": bt.FormField.text(), "phone": phone}, defaults={"phone": "۰۰۰۱۲۳"})
        opts = bt.CommandOptions({"phone": phone})
        for bot in self.bots:
            msg = bt.Message.from_dict(bot, {
                "message_id": 1, "chat": {"id": 7, "type": "private"},
                "text": '/book "Test user" "+۰۰۰-۱۲۳"',
            })
            self.assertEqual(args.parse(msg.command_tokens()).values, {"customer": "Test user", "phone": "+000123"})
            msg = bt.Message.from_dict(bot, {"message_id": 1, "chat": {"id": 7, "type": "private"}, "text": '/book "Test user"'})
            self.assertEqual(args.parse(msg.command_tokens()).values, {"customer": "Test user", "phone": "000123"})
            named = opts.parse(bt.CommandTokens(("--phone", "+۰۰۰-۱۲۳"), None))
            self.assertEqual(named.values, {"phone": "+000123"})
            self.assertEqual(args.parse(bt.CommandTokens(("Example", "1--2"), None)).field_reason,
                             "invalid_phone_number")
