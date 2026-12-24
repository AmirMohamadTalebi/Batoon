import unittest
import batoon as bt


def tokens(*parts):
    return bt.CommandTokens(parts, None)


class CommandOptionDiagnosticTests(unittest.TestCase):
    def test_known_option_diagnostics_preserve_reason_and_precedence(self):
        parser = bt.CommandOptions({'first-private': bt.FormField.integer(minimum=1, maximum=9),
                                    'second-private': bt.FormField.text()},
                                   required=('second-private', 'first-private'))
        for parts, reason, option, field_reason in (
            (('--first-private=1', '--first-private=2'), 'duplicate_option', 'first-private', None),
            (('--second-private', '--first-private=1'), 'missing_value', 'second-private', None),
            ((), 'missing_option', 'second-private', None),
            (('--second-private=x',), 'missing_option', 'first-private', None),
            (('--first-private=0',), 'missing_option', 'second-private', None),
            (('--second-private=', '--first-private=0'), 'invalid_value', 'first-private', 'out_of_range'),
            (('--first-private=1', '--second-private='), 'invalid_value', 'second-private', 'too_short'),
        ):
            with self.subTest(reason=reason, option=option):
                result = parser.parse(tokens(*parts))
                self.assertEqual((result.reason, result.option, result.field_reason), (reason, option, field_reason))
                self.assertFalse(result.ok)
                self.assertIsNone(result.values)
                self.assertIsNone(result.positionals)
                self.assertNotIn('private', repr(result))
        result = parser.parse(tokens('--first-private=1', '--second-private=ok'))
        self.assertTrue(result.ok)
        self.assertIsNone(result.option)
        self.assertIsNone(result.field_reason)

    def test_unknown_malformed_and_lexer_rejections_never_expose_input(self):
        parser = bt.CommandOptions({'known': bt.FormField.text()})
        for source, reason in ((tokens('--private-unknown=PRIVATE'), 'unknown_option'),
                               (tokens('--=PRIVATE'), 'invalid_option'),
                               (bt.CommandTokens(None, 'malformed_quote'), 'invalid_tokens')):
            result = parser.parse(source)
            self.assertEqual(result.reason, reason)
            self.assertIsNone(result.option)
            self.assertIsNone(result.field_reason)
            self.assertIsNone(result.values)
            self.assertIsNone(result.positionals)
            self.assertNotIn('private', repr(result))
            self.assertNotIn('PRIVATE', repr(result))

    def test_success_and_error_equality_remain_legacy_value_semantics(self):
        parser = bt.CommandOptions({'a': bt.FormField.text(), 'b': bt.FormField.text()})
        a = parser.parse(tokens('--a'))
        b = parser.parse(tokens('--b'))
        self.assertEqual(a.reason, 'missing_value')
        self.assertEqual(b.reason, 'missing_value')
        self.assertEqual(a, b)
        self.assertEqual(hash(a), hash(b))
        self.assertNotEqual(a.option, b.option)
        with self.assertRaises((AttributeError, TypeError)):
            a.option = 'forged'
