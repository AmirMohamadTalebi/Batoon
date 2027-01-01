"""Literal developer-owned help, independent of parsing or display."""
import unittest
import batoon as bt


class CommandOptionUsageTests(unittest.TestCase):
    def test_order_defaults_aliases_and_roundtrip(self):
        options = bt.CommandOptions(
            {'quantity': bt.FormField.integer(minimum=1, maximum=10),
             'size': bt.FormField.choice(('متوسط', 'بزرگ')),
             'delivery': bt.FormField.iso_date(),
             'note': bt.FormField.text()},
            required=('quantity',), defaults={'size': 'متوسط'},
            flags=('brief', 'preview'),
            aliases={'q': 'quantity', 'b': 'brief', 'qty': 'quantity', 's': 'size'})
        snapshot = options.to_dict()
        expected = (
            '--quantity <INTEGER> (required; aliases: --q, --qty)\n'
            '[--size <CHOICE>] (default configured; aliases: --s)\n'
            '[--delivery <YYYY-MM-DD>]\n'
            '[--note <TEXT>]\n'
            '[--brief] (aliases: --b)\n'
            '[--preview]')
        self.assertEqual(options.usage(), expected)
        self.assertNotIn('متوسط', expected)
        self.assertNotIn('بزرگ', expected)
        self.assertEqual(bt.CommandOptions.from_dict(snapshot).usage(), expected)
        self.assertEqual(options.to_dict(), snapshot)
        result = options.parse(bt.CommandTokens(('--qty=2', '--b'), None))
        self.assertEqual(result.values, {'quantity': 2, 'size': 'متوسط'})
        self.assertEqual(result.flags, ('brief',))
        self.assertEqual(options.usage(), expected)

    def test_all_field_kinds_and_no_value_literals(self):
        options = bt.CommandOptions({
            'integer': bt.FormField.integer(minimum=0, maximum=500),
            'text': bt.FormField.text(),
            'choice': bt.FormField.choice(('private-label',)),
            'date': bt.FormField.iso_date(),
            'decimal': bt.FormField.fixed_decimal(scale=2, minimum='0', maximum='2'),
            'phone': bt.FormField.phone_number(),
            'clock': bt.FormField.clock_time(),
            'email': bt.FormField.email_address(),
            'duration': bt.FormField.duration_minutes(minimum=0, maximum=3000),
        }, defaults={'integer': 427, 'text': 'literal-default', 'duration': 1530})
        self.assertEqual(options.usage().splitlines(), [
            '[--integer <INTEGER>] (default configured)',
            '[--text <TEXT>] (default configured)',
            '[--choice <CHOICE>]',
            '[--date <YYYY-MM-DD>]',
            '[--decimal <DECIMAL>]',
            '[--phone <PHONE>]',
            '[--clock <HH:MM>]',
            '[--email <EMAIL>]',
            '[--duration <MINUTES|H:MM>] (default configured)',
        ])
        self.assertEqual(options.to_dict()['schema_version'], 1)
        self.assertEqual(bt.CommandOptions.from_dict(options.to_dict()).usage(), options.usage())

    def test_flag_only_and_empty_config_unchanged(self):
        flags = bt.CommandOptions({}, flags=('brief', 'full'), aliases={'b': 'brief'})
        self.assertEqual(flags.usage(), '[--brief] (aliases: --b)\n[--full]')
        self.assertEqual(flags.parse(bt.CommandTokens((), None)).flags, ())
        with self.assertRaises(ValueError):
            bt.CommandOptions({})

    def test_maximum_options_and_aliases(self):
        fields = {'field' + str(i): bt.FormField.text() for i in range(24)}
        flags = tuple('flag' + str(i) for i in range(8))
        names = tuple(fields) + flags
        aliases = {'alias' + str(i): name for i, name in enumerate(names)}
        required = tuple(reversed(tuple(fields)[:12]))
        options = bt.CommandOptions(fields, required=required, flags=flags, aliases=aliases)
        lines = options.usage().splitlines()
        self.assertEqual(len(lines), 32)
        for i, name in enumerate(names):
            syntax = '--' + name + (' <TEXT>' if i < 24 else '')
            if i < 12:
                expected = syntax + f' (required; aliases: --alias{i})'
            else:
                expected = '[' + syntax + f'] (aliases: --alias{i})'
            self.assertEqual(lines[i], expected)
        self.assertEqual(bt.CommandOptions.from_dict(options.to_dict()).usage(), options.usage())
