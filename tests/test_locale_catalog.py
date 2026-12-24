"""Deferred offline regression coverage for explicitly supplied locale text."""

import unittest
from unittest.mock import AsyncMock

import batoon as bt


def sender(user_id=7, language=None):
    return {"id": user_id, "first_name": "Synthetic", "language_code": language}


def message(bot, **raw):
    return bt.Message(7, bt.Chat(42, "private"), "سلام", raw, bot)


def callback(bot, **raw):
    return bt.CallbackQuery("synthetic-query", "choice", raw, bot)


def translations():
    return {
        "EN": {"welcome": "  Welcome {name}!\n", "hint": "Try again", "empty": "",
               "case": "lower", "Case": "upper"},
        "FA": {"welcome": "خوش آمدید", "hint": "دوباره تلاش کنید", "empty": ""},
        "fa-IR": {"welcome": "سلام به شما", "empty": " "},
        "AR": {"welcome": "أهلاً"},
        "en-US": {"welcome": "Hello"},
        "sr": {"welcome": "Primary Serbian"},
        "sr-Latn": {"welcome": "Script only"},
        "sr-Cyrl-RS": {"welcome": "Exact Serbian"},
    }


class LocaleCatalogTests(unittest.TestCase):
    def setUp(self):
        self.bot = AsyncMock(spec=bt.Bot)

    def test_exact_primary_default_fallback_by_key_and_case_insensitive_region(self):
        catalog = bt.LocaleCatalog(translations(), default="eN")
        self.assertEqual(catalog.default, "en")
        for code, key, expected in (
            ("FA-ir", "welcome", "سلام به شما"),
            ("fa-IR", "hint", "دوباره تلاش کنید"),
            ("fa-AF", "welcome", "خوش آمدید"),
            ("AR-eg", "welcome", "أهلاً"),
            ("ar-EG", "hint", "Try again"),
            ("en-us", "welcome", "Hello"),
            ("EN-GB", "welcome", "  Welcome {name}!\n"),
            ("SR-cYRL-rs", "welcome", "Exact Serbian"),
            ("sr-Latn", "welcome", "Script only"),
            ("sr-Latn-ME", "welcome", "Primary Serbian"),
            ("fa-IR", "empty", " "),
            ("fa", "empty", ""),
            ("en", "case", "lower"), ("en", "Case", "upper"),
        ):
            with self.subTest(code=code, key=key):
                self.assertEqual(catalog.text(key, language_code=code), expected)
        self.assertFalse(self.bot.mock_calls)

    def test_unknown_or_malformed_runtime_locale_falls_back_without_guessing(self):
        class UnexpectedString(str):
            def lower(self):
                raise AssertionError("Should not invoke custom locale operations")

        catalog = bt.LocaleCatalog(translations(), default="en")
        for code in (None, "", " ", "xx", " fa", "fa ", "fa_IR", "fa--IR", "fa-IR-extra",
                     "fa-ایران", "fa-Latn-1234", "fa-USA", "fa-private-foo", "synthetic-private\ud800",
                     "f", "en" * 10000, 7, True, [], {"x": "fa"}, UnexpectedString("fa")):
            with self.subTest(code_type=type(code)):
                self.assertEqual(catalog.text("welcome", language_code=code), "  Welcome {name}!\n")
        self.assertEqual(catalog.text("welcome"), "  Welcome {name}!\n")
        self.assertFalse(self.bot.mock_calls)

    def test_explicit_caller_uses_only_current_message_sender_or_clicker(self):
        catalog = bt.LocaleCatalog(translations(), default="en")

        def welcome(event):
            current_user = event.sender
            return catalog.text("welcome", language_code=current_user.language_code if current_user else None)

        # The helper receives a hint explicitly; a forward, anonymous origin,
        # missing user or malformed sender cannot supply somebody else's hint.
        self.assertEqual(welcome(message(self.bot, **{"from": sender(language="ar-EG"),
                                                      "forward_from": sender(8, "fa-IR")})), "أهلاً")
        self.assertEqual(welcome(message(self.bot, forward_from=sender(8, "fa-IR"))), "  Welcome {name}!\n")
        self.assertEqual(welcome(message(self.bot, **{"from": sender(language="fa-IR"),
                                                      "sender_chat": {"id": 5}})), "  Welcome {name}!\n")
        self.assertEqual(welcome(message(self.bot, **{"from": sender(True, "fa-IR")})), "  Welcome {name}!\n")
        self.assertEqual(welcome(message(self.bot, **{"from": sender(language="invalid_private")})),
                         "  Welcome {name}!\n")
        attached = {"message_id": 7, "chat": {"id": 42}, "from": sender(9000, "fa-IR")}
        self.assertEqual(welcome(callback(self.bot, **{"from": sender(language="ar"),
                                                       "message": attached})), "أهلاً")
        self.assertEqual(welcome(callback(self.bot, message=attached)), "  Welcome {name}!\n")
        self.assertFalse(self.bot.mock_calls)

    def test_preserves_literal_supplied_strings_and_detaches_configuration(self):
        values = {"en": {"a": "  {literal}\n", "b": " ", "c": ""},
                  "fa": {"a": "متن اصلی"}}
        catalog = bt.LocaleCatalog(values, default="EN")
        values["fa"]["a"] = "modified"
        values["en"]["a"] = "modified"
        values["en"]["extra"] = "new"
        values["ar"] = {"a": "new"}
        self.assertEqual(catalog.text("a", language_code="fa"), "متن اصلی")
        self.assertEqual(catalog.text("a", language_code="ar"), "  {literal}\n")
        self.assertEqual(catalog.text("b"), " ")
        self.assertEqual(catalog.text("c"), "")
        with self.assertRaises((AttributeError, TypeError)):
            catalog.default = "fa"
        self.assertNotIn("متن اصلی", repr(catalog))
        self.assertNotIn("{literal}", repr(catalog))
        with self.assertRaises(KeyError):
            catalog.text("extra")

    def test_limited_script_region_grammar_and_explicit_regional_default(self):
        catalog = bt.LocaleCatalog({
            "en-US": {"welcome": "regional default"},
            "EN": {"welcome": "primary"},
            "fa-IR": {"welcome": "regional fa"},
            "es-419": {"welcome": "numeric region"},
            "zh-Hant-TW": {"welcome": "script region"},
        }, default="EN-us")
        self.assertEqual(catalog.default, "en-us")
        self.assertEqual(catalog.text("welcome", language_code="en-GB"), "primary")
        self.assertEqual(catalog.text("welcome", language_code="unknown"), "regional default")
        self.assertEqual(catalog.text("welcome", language_code="fa-AF"), "regional default")
        self.assertEqual(catalog.text("welcome", language_code="ES-419"), "numeric region")
        self.assertEqual(catalog.text("welcome", language_code="ZH-hANT-tw"), "script region")

    def test_invalid_config_and_bounds_are_neutral_and_fail_before_use(self):
        class DictSubclass(dict):
            pass

        private = "synthetic-private-marker"
        configurations = (
            ({}, "en"),
            ({"en": {}}, "en"),
            ({"en": {"a": "x"}}, private),
            ({"en": {"a": "x"}, "EN": {"a": "y"}}, "en"),
            ({"en": {"a": "x"}, "fa_ir": {"a": "y"}}, "en"),
            ({"en": {"a": "x"}, "fa-IR-private": {"a": "y"}}, "en"),
            ({"en": {"a": "x"}, "fa": {"b": private}}, "en"),
            ({"en": {"a": private + "\ud800"}}, "en"),
            ({"en": {private + "\ud800": "x"}}, "en"),
            ({"en": {private + "\n": "x"}}, "en"),
            ({"en": {private + "\x7f": "x"}}, "en"),
            ({"en": {" ": private}}, "en"),
            ({"en": {"آ" * 65: private}}, "en"),
            ({"en": {"a": "آ" * 8193}}, "en"),
            ({"en": {"a": True}}, "en"),
            ({"en": {7: private}}, "en"),
            ({"en": DictSubclass({"a": private})}, "en"),
            (DictSubclass({"en": {"a": private}}), "en"),
            ({"en": {f"k{i}": "x" for i in range(129)}}, "en"),
            ({"en": {f"k{i}": "x" * (16 * 1024) for i in range(33)}}, "en"),
            ({**{"en": {"a": "x"}}, **{f"en-{i:03d}": {"a": "x"} for i in range(32)}}, "en"),
        )
        for index, (config, default) in enumerate(configurations):
            with self.subTest(case=index):
                with self.assertRaises((TypeError, ValueError)) as caught:
                    bt.LocaleCatalog(config, default=default)
                self.assertNotIn(private, str(caught.exception))
                self.assertIsNone(caught.exception.__context__)

    def test_key_validation_distinguishes_invalid_and_missing_without_echo(self):
        catalog = bt.LocaleCatalog({"en": {"a": "literal"}}, default="en")
        missing = "synthetic-private-marker"
        with self.assertRaises(KeyError) as caught:
            catalog.text(missing, language_code="fa")
        self.assertNotIn(missing, str(caught.exception))
        self.assertIsNone(caught.exception.__context__)
        for key in (False, None, " ", missing + "\ud800", missing + "\n", "x" * 129):
            with self.subTest(key_type=type(key)), self.assertRaises((TypeError, ValueError)) as malformed:
                catalog.text(key)
            self.assertNotIn(missing, str(malformed.exception))
            self.assertIsNone(malformed.exception.__context__)

    def test_coverage_counts_same_exact_primary_default_resolution(self):
        catalog = bt.LocaleCatalog(translations(), default="EN")
        for hint, expected in (
            ("FA-ir", (2, 1, 2)), ("fa", (3, 0, 2)), ("fa-AF", (0, 3, 2)),
            ("en", (5, 0, 0)), ("en-US", (1, 4, 0)), ("en-GB", (0, 5, 0)),
            ("sr-Latn-ME", (0, 1, 4)), ("sr-Latn", (1, 0, 4)),
            ("sr-Cyrl-RS", (1, 0, 4)), ("ar-EG", (0, 1, 4)), ("xy", (0, 0, 5)),
        ):
            with self.subTest(hint=hint):
                report = catalog.coverage(language_code=hint)
                self.assertEqual((report.exact, report.primary, report.default), expected)
                self.assertEqual(report.total, 5)
        self.assertEqual(catalog.text("empty", language_code="fa"), "")
        self.assertEqual(catalog.text("empty", language_code="FA-ir"), " ")
        self.assertFalse(self.bot.mock_calls)

    def test_coverage_invalid_hint_neutral_and_regional_default(self):
        class UnexpectedString(str):
            def lower(self):
                raise AssertionError("Should not invoke custom locale operations")

        catalog = bt.LocaleCatalog(
            {"en-US": {"private-key": "secret-answer", "b": ""}, "en": {"b": ""}, "fa": {}},
            default="en-US"
        )
        for hint in (None, "fa_IR", " en-US", "private\ud800", True, [], UnexpectedString("en-US"), "fa"):
            report = catalog.coverage(language_code=hint)
            self.assertEqual((report.exact, report.primary, report.default, report.total), (0, 0, 2, 2))
            self.assertNotIn("private-key", repr(report))
            self.assertNotIn("secret-answer", repr(report))
        report = catalog.coverage(language_code="en-GB")
        self.assertEqual((report.exact, report.primary, report.default), (0, 1, 1))
        self.assertEqual(catalog.coverage(language_code="EN-us").exact, 2)
        self.assertFalse(self.bot.mock_calls)

    def test_coverage_bounded_detached_immutable_report(self):
        values = {"en": {f"k{i}": "x" for i in range(128)}, "fa": {"k0": ""}}
        catalog = bt.LocaleCatalog(values, default="en")
        values["fa"].clear()
        report = catalog.coverage(language_code="fa")
        self.assertEqual((report.exact, report.primary, report.default, report.total), (1, 0, 127, 128))
        with self.assertRaises((AttributeError, TypeError)):
            report.exact = 0
        with self.assertRaises(TypeError):
            bt.LocaleCoverage()
        with self.assertRaises(TypeError):
            report.__init__()
        with self.assertRaises(TypeError):
            report.__setstate__([])
