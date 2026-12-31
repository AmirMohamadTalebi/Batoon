"""Deferred offline acceptance fixtures for explicit non-shell command token parsing."""

from dataclasses import FrozenInstanceError
import unittest
from unittest.mock import AsyncMock, Mock, patch

import batoon as bt


class CommandTokensTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.bot = AsyncMock(spec=bt.Bot)

    def message(self, text):
        return bt.Message(7, bt.Chat(42, "private"), text, {}, self.bot)

    def assert_tokens(self, text, tokens):
        result = self.message(text).command_tokens()
        self.assertIsInstance(result, bt.CommandTokens)
        self.assertTrue(result.ok)
        self.assertIsNone(result.reason)
        self.assertEqual(result.tokens, tokens)
        return result

    def assert_failure(self, text, reason):
        result = self.message(text).command_tokens()
        self.assertFalse(result.ok)
        self.assertIsNone(result.tokens)
        self.assertEqual(result.reason, reason)
        self.assertNotIn("synthetic-private-marker", repr(result))
        return result

    def test_persian_quoted_text_empty_arguments_and_unicode_whitespace(self):
        self.assert_tokens('/ticket "ارسال فایل" سطح\u2003فوری', ("ارسال فایل", "سطح", "فوری"))
        self.assert_tokens('/search "آموزش پایتون" تهران', ("آموزش پایتون", "تهران"))
        self.assert_tokens('/search "برنامه\u200cنویسی پایتون"', ("برنامه\u200cنویسی پایتون",))
        self.assert_tokens("/ticket 'خطای نصب'\t۱۲\nبعد", ("خطای نصب", "۱۲", "بعد"))
        self.assert_tokens('/add "" " " \'\' a"b c"d\'e\'', ("", " ", "", "ab cde"))
        self.assert_tokens('/ticket\u2003\u00a0  ', ())
        self.assert_tokens('/ticket', ())
        self.assert_tokens('/ticket "الف\u2003ب"\u2003ج', ("الف\u2003ب", "ج"))
        self.assert_tokens('/ticket "a\'b" \'c"d\'', ("a'b", 'c"d'))
        self.assert_tokens('/ticket "  فاصله  "', ("  فاصله  ",))
        self.assert_tokens('/ticket “curly” «فارسی»', ("“curly”", "«فارسی»"))

    def test_allowed_escapes_inside_and_outside_quotes_preserve_trailing_spaces(self):
        self.assert_tokens(r'/cmd a\ b \"quoted\" \\',
                           ("a b", '"quoted"', "\\"))
        self.assert_tokens(r'''/cmd "a\'b" 'a\"b' ''', ("a'b", 'a"b'))
        self.assert_tokens(r'''/cmd "a\\b" 'c\\d' ''', ("a\\b", "c\\d"))
        self.assert_tokens('/cmd a\\\u2003b', ("a\u2003b",))
        self.assert_tokens('/cmd a\\\t', ("a\t",))
        self.assert_tokens('/cmd a\\ ', ("a ",))
        self.assert_tokens('/cmd \\ ', (" ",))
        self.assert_tokens('/cmd "a\\ "', ("a ",))
        self.assert_tokens('/cmd \\"x', ('"x',))
        # Old raw argument helper still strips the terminal whitespace.
        message = self.message('/cmd a\\ ')
        self.assertEqual(message.command_args, "a\\")
        self.assertEqual(message.command_tokens().tokens, ("a ",))

    def test_literal_non_shell_syntax_no_execution_expansion_or_normalization(self):
        synthetic = '/cmd $HOME $(never-execute) `literal` | & ; > < * ? ~ [x] {x} #tag'
        with patch("os.system", side_effect=AssertionError("tokenizer must not execute shell")), \
                patch("subprocess.Popen", side_effect=AssertionError("tokenizer must not start subprocess")), \
                patch("builtins.open", side_effect=AssertionError("tokenizer must not access filesystem")):
            self.assert_tokens(synthetic, ("$HOME", "$(never-execute)", "`literal`", "|", "&", ";", ">", "<",
                                           "*", "?", "~", "[x]", "{x}", "#tag"))
        self.assert_tokens('/cmd "e\u0301" é ۱۲ -۰', ("e\u0301", "é", "۱۲", "-۰"))
        self.assertEqual(self.bot.mock_calls, [])

    def test_invalid_quotes_escapes_and_invalid_command_never_return_partial_tokens(self):
        for text, reason in (
            ('/cmd ok "synthetic-private-marker', "malformed_quote"),
            ("/cmd ok 'synthetic-private-marker", "malformed_quote"),
            ('/cmd ok a"synthetic-private-marker', "malformed_quote"),
            ('/cmd ok synthetic-private-marker\\', "invalid_escape"),
            (r'/cmd ok synthetic-private-marker\n', "invalid_escape"),
            (r'/cmd ok "synthetic-private-marker\q"', "invalid_escape"),
            (r"/cmd ok 'synthetic-private-marker\t'", "invalid_escape"),
            (r"/cmd ok \$", "invalid_escape"),
            ("synthetic-private-marker", "not_command"),
            (" /cmd value", "not_command"),
            ("/", "not_command"),
            ("/@Bot value", "not_command"),
            ("/cmd@ value", "not_command"),
            ("/cmd@Other@Bot value", "not_command"),
            ("/cmd@bot/name value", "not_command"),
            (None, "not_command"),
            (123, "not_command"),
        ):
            with self.subTest(reason=reason):
                self.assert_failure(text, reason)

        class TextSubclass(str):
            def split(self, *args, **kwargs):
                raise AssertionError("nonplain strings must not run user hooks")
        self.assert_failure(TextSubclass("/cmd hidden"), "not_command")

    def test_entire_input_and_token_count_are_bounded_before_partial_results(self):
        self.assert_tokens('/cmd ' + 'x' * 4091, ('x' * 4091,))
        self.assert_failure('/cmd ' + 'x' * 4092, "input_too_large")
        self.assert_tokens('/cmd ' + '😀' * 4091, ('😀' * 4091,))
        self.assert_failure('/cmd ' + '😀' * 4092, "input_too_large")
        self.assert_failure('x' * 4097, "input_too_large")
        self.assert_failure('/cmd synthetic-private-marker\ud800', "invalid_unicode")
        self.assert_failure('not command \ud800', "invalid_unicode")
        self.assert_tokens('/cmd ' + ' '.join(['""'] * 32), ('',) * 32)
        self.assert_failure('/cmd ' + ' '.join(['""'] * 33), "too_many_tokens")
        self.assert_tokens('/cmd ' + ' '.join(str(i) for i in range(32)), tuple(map(str, range(32))))
        self.assert_failure('/cmd ' + ' '.join(str(i) for i in range(33)), "too_many_tokens")
        # A long command token itself consumes the total budget, not just arguments.
        self.assert_failure('/' + 'x' * 4096, "input_too_large")

    def test_plain_path_whitespace_and_syntax_near_token_cap(self):
        self.assert_tokens("/cmd برای\x1cمتن\u2028ساده\t😀\u200cنه\u0085", ("برای", "متن", "ساده", "😀\u200cنه"))
        prefix = "/cmd " + " ".join(map(str, range(32)))
        self.assert_tokens(prefix + "\u2029\x1c\t ", tuple(map(str, range(32))))
        self.assert_failure(prefix + " extra", "too_many_tokens")
        self.assert_failure(prefix + ' "unterminated', "malformed_quote")
        self.assert_failure(prefix + r" \q", "invalid_escape")
        self.assert_failure(prefix + " extra " + r"\q", "too_many_tokens")
        self.assert_failure(prefix + " extra\ud800", "invalid_unicode")

    def test_internal_lexer_keeps_custom_string_iteration(self):
        from batoon.command_tokens import _tokenize

        class LegacyArguments(str):
            def __iter__(self):
                return iter('"legacy flow"')

        self.assertEqual(_tokenize(LegacyArguments("native spelling")).tokens, ("legacy flow",))

    def test_result_immutable_repr_neutral_and_old_integer_or_raw_helpers_unchanged(self):
        msg = self.message('/cmd "synthetic-private-marker" ""')
        result = msg.command_tokens()
        self.assertEqual(result.tokens, ("synthetic-private-marker", ""))
        self.assertNotIn("synthetic-private-marker", repr(result))
        self.assertEqual(msg.command_args, '"synthetic-private-marker" ""')
        self.assertIsNone(msg.command_int_arg())
        for field, value in (("tokens", ()), ("reason", "not_command")):
            with self.assertRaises((AttributeError, FrozenInstanceError, TypeError)):
                setattr(result, field, value)
        number = self.message("/cmd +۱۲")
        self.assertEqual(number.command_args, "+۱۲")
        self.assertEqual(number.command_tokens().tokens, ("+۱۲",))
        self.assertEqual(number.command_int_arg(minimum=1, maximum=100), 12)
        quoted_number = self.message('/cmd "۱۲"')
        self.assertEqual(quoted_number.command_tokens().tokens, ("۱۲",))
        self.assertIsNone(quoted_number.command_int_arg())
        invalid = self.assert_failure('/cmd "synthetic-private-marker', "malformed_quote")
        self.assertNotIn("synthetic-private-marker", repr(invalid))

    def test_public_result_constructor_consistency_is_not_provenance(self):
        class TextSubclass(str):
            pass

        class TupleSubclass(tuple):
            pass

        for tokens in ((), ("",), ("synthetic-private-marker",), ("x" * 2048, "y" * 2048),
                       ("😀" * 4096,)):
            result = bt.CommandTokens(tokens, None)
            self.assertTrue(result.ok)
            self.assertEqual(result.tokens, tokens)
            self.assertNotIn("synthetic-private-marker", repr(result))
        for reason in ("not_command", "input_too_large", "invalid_unicode", "malformed_quote",
                       "invalid_escape", "too_many_tokens"):
            result = bt.CommandTokens(None, reason)
            self.assertFalse(result.ok)
            self.assertEqual(result.reason, reason)
            self.assertIsNone(result.tokens)

        malformed = (
            (None, None), ([], None), (["synthetic-private-marker"], None), ((True,), None),
            (TupleSubclass(("x",)), None), ((TextSubclass("x"),), None),
            (("synthetic-private-marker",), "invalid_escape"),
            ((), "not_command"), (None, "synthetic-private-marker"),
            (None, True), (None, TextSubclass("not_command")),
            (("",) * 33, None), (("x" * 4097,), None), (("x" * 2048, "y" * 2049), None),
            (("synthetic-private-marker\ud800",), None),
        )
        for index, (tokens, reason) in enumerate(malformed):
            with self.subTest(case=index), self.assertRaises((TypeError, ValueError)) as caught:
                bt.CommandTokens(tokens, reason)
            self.assertNotIn("synthetic-private-marker", str(caught.exception))
            self.assertIsNone(caught.exception.__context__)

    def test_existing_success_and_rejection_cannot_be_reinitialized(self):
        for result in (bt.CommandTokens(("original",), None), bt.CommandTokens(None, "invalid_escape")):
            before = (result.tokens, result.reason, result.ok, repr(result))
            for tokens, reason in ((("new",), None), (None, "not_command"),
                                   (("synthetic-private-marker",), "invalid_escape"),
                                   (None, None)):
                with self.assertRaises(TypeError) as caught:
                    result.__init__(tokens, reason)
                self.assertNotIn("synthetic-private-marker", str(caught.exception))
                self.assertEqual((result.tokens, result.reason, result.ok, repr(result)), before)

    async def test_tokenizer_never_infers_bot_username_registration_or_changes_dispatch(self):
        app = bt.App(self.bot)
        handler, generic = AsyncMock(), AsyncMock()
        condition = Mock(return_value=True)
        app.command("ticket", filter=bt.filters.MessageFilter(condition))(handler)
        app.command("legacy/path")(AsyncMock())
        app.on_message(generic)

        for text in ('/ticket@OtherBot "الف ب"', '/ticket@MyBot "الف ب"', '/unknown "الف ب"',
                     '/legacy/path "الف ب"'):
            with self.subTest(text=text):
                self.assert_tokens(text, ("الف ب",))
        condition.assert_not_called()
        handler.assert_not_called()
        generic.assert_not_called()
        # A syntactically valid targeted command still falls back when the
        # caller has not established the username or has a different one.
        addressed = self.message('/ticket@OtherBot "الف ب"')
        await app.dispatch(bt.Update(1, addressed, {}))
        await app.dispatch(bt.Update(2, addressed, {}), username="MyBot")
        self.assertEqual(generic.await_count, 2)
        handler.assert_not_called()
        condition.assert_not_called()
        # Argument syntax is opt-in. Registered handlers still receive a
        # message whose quoted argument is malformed and choose how to reply.
        malformed = self.message('/ticket "not closed')
        self.assertEqual(malformed.command_tokens().reason, "malformed_quote")
        await app.dispatch(bt.Update(3, malformed, {}), username="MyBot")
        handler.assert_awaited_once_with(malformed)
        condition.assert_called_once_with(malformed)
        self.assertEqual(self.bot.mock_calls, [])
