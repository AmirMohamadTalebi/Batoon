"""Deferred offline fixtures for ready filters and payload-safe button reprs."""
import unittest
from unittest.mock import AsyncMock, Mock

import batoon as bt


class ReadyFilterTests(unittest.TestCase):
    def setUp(self):
        self.bot = AsyncMock(spec=bt.Bot)

    def message(self, *, text=None, chat_type=None, **raw):
        return bt.Message(7, bt.Chat(5, chat_type), text, raw, self.bot)

    def test_message_filter_requires_callable_without_running_it(self):
        for invalid in (None, False, 42, "synthetic-private-filter"):
            with self.assertRaisesRegex(TypeError, "requires a callable predicate") as caught:
                bt.filters.MessageFilter(invalid)
            self.assertNotIn("synthetic-private", str(caught.exception))
        predicate = Mock(return_value=True)
        condition = bt.filters.MessageFilter(predicate)
        predicate.assert_not_called()
        message = self.message(text="synthetic")
        self.assertTrue(condition.matches(message))
        predicate.assert_called_once_with(message)

    def test_chat_aliases_match_only_their_own_chat_type(self):
        filters = bt.filters
        ready = {"private": filters.private, "group": filters.group, "channel": filters.channel,
                 "supergroup": filters.supergroup}
        for actual in (None, "private", "group", "channel", "supergroup", "Group"):
            for kind, filter_ in ready.items():
                with self.subTest(actual=actual, kind=kind):
                    message = self.message(chat_type=actual)
                    self.assertIsInstance(filter_, filters.MessageFilter)
                    self.assertEqual(filter_.matches(message), actual == kind)
                    self.assertEqual(filter_.matches(message), filters.chat_type(kind).matches(message))
            self.assertIsInstance(filters.group_or_supergroup, filters.MessageFilter)
            self.assertEqual(filters.group_or_supergroup.matches(self.message(chat_type=actual)),
                             actual in ("group", "supergroup"))

    def test_chat_type_missing_configuration_does_not_match_missing_chat_type(self):
        filters = bt.filters
        for value in (None, False, 7):
            with self.subTest(value=value), self.assertRaisesRegex(TypeError, "Chat type must be a string"):
                filters.chat_type(value)
        for value in ("", " \t"):
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, "Chat type must not be blank"):
                filters.chat_type(value)
        condition = filters.chat_type("future-type")
        self.assertTrue(condition.matches(self.message(chat_type="future-type")))
        self.assertFalse(condition.matches(self.message(chat_type=None)))

    def test_unregistered_commands_are_still_command_shaped(self):
        filters = bt.filters
        regular_text = filters.text & ~filters.is_command
        for text in ("/help", "/HELP@AnotherBot", "/راهنما گزینه", "/unknown\narg"):
            with self.subTest(text=text):
                message = self.message(text=text)
                self.assertTrue(filters.is_command.matches(message))
                self.assertFalse(regular_text.matches(message))
        for text in (None, "", "/", "/ help", " /help", "/@Bot", "/help@", "/help@@Bot",
                     "/docs/routing", "status /help"):
            with self.subTest(text=text):
                message = self.message(text=text, caption="/help")
                self.assertFalse(filters.is_command.matches(message))
                self.assertEqual(regular_text.matches(message), text is not None)

    def test_reply_and_thread_filters_use_validated_typed_message_fields(self):
        filters = bt.filters
        original = {"message_id": 31, "chat": {"id": 5}, "text": "پرسش"}
        invalid = self.message(chat_type="group", reply_to_message={"message_id": True, "chat": {"id": 5}},
                               message_thread_id=True)
        valid = self.message(chat_type="group", reply_to_message=original, message_thread_id=18)
        self.assertFalse(filters.has_reply.matches(invalid))
        self.assertFalse(filters.has_thread.matches(invalid))
        self.assertTrue((filters.group & filters.has_reply & filters.has_thread).matches(valid))

    def test_reply_to_validates_factory_before_receiving_any_message(self):
        filters = bt.filters
        class InstanceMatcher:
            def matches(self, message, *, allow=True):
                return allow

        class ExtraArgument:
            def matches(self, message, value):
                return value

        for invalid in (filters.chat_type, filters.MessageFilter, filters.Regex, None, False,
                        InstanceMatcher, ExtraArgument()):
            with self.assertRaisesRegex(TypeError, r"reply_to\(\) requires a message filter"):
                filters.reply_to(invalid)
        original = {"message_id": 31, "chat": {"id": 5, "type": "group"}}
        incoming = self.message(chat_type="private", reply_to_message=original)
        self.assertTrue(filters.reply_to(filters.chat_type("group")).matches(incoming))
        self.assertFalse(filters.reply_to(filters.chat_type("private")).matches(incoming))

        class GroupMatcher:
            @staticmethod
            def matches(message):
                return message.chat.type == "group"

        class ClassMatcher:
            @classmethod
            def matches(cls, message):
                return message.chat.type == "group"

        self.assertTrue(filters.reply_to(GroupMatcher).matches(incoming))
        self.assertTrue(filters.reply_to(ClassMatcher).matches(incoming))
        self.assertTrue(filters.reply_to(InstanceMatcher()).matches(incoming))
        custom = Mock(spec=["matches"])
        custom.matches.return_value = True
        wrapped = filters.reply_to(custom)
        custom.matches.assert_not_called()
        self.assertFalse(wrapped.matches(self.message(chat_type="private")))
        custom.matches.assert_not_called()
        self.assertTrue(wrapped.matches(incoming))
        custom.matches.assert_called_once()
        self.assertEqual(custom.matches.call_args.args[0].message_id, 31)

    def test_same_chat_reply_filter_skips_nonlocal_or_invalid_attachments(self):
        filters = bt.filters
        predicate = Mock(return_value=True)
        condition = filters.MessageFilter(predicate)
        same_chat = filters.reply_to(condition, same_chat=True)
        original = {"message_id": 31, "chat": {"id": 5}, "text": "synthetic"}
        foreign = {**original, "chat": {"id": 6}}
        invalid = {**original, "chat": {"id": True}}

        for data in (None, invalid, foreign):
            self.assertFalse(same_chat.matches(self.message(reply_to_message=data)))
        self.assertFalse(same_chat.matches(bt.Message(
            7, bt.Chat("5", "group"), None, {"reply_to_message": original}, self.bot,
        )))
        predicate.assert_not_called()
        for option in (None, 1, "true"):
            with self.assertRaisesRegex(TypeError, "same_chat.*boolean"):
                filters.reply_to(condition, same_chat=option)
        self.assertTrue(same_chat.matches(self.message(reply_to_message=original)))
        predicate.assert_called_once()
        self.assertEqual(predicate.call_args.args[0].chat_id, 5)
        predicate.reset_mock()

        # The existing default still matches a usable attachment in a different chat.
        self.assertTrue(filters.reply_to(condition).matches(self.message(reply_to_message=foreign)))
        predicate.assert_called_once()
        self.assertEqual(predicate.call_args.args[0].chat_id, 6)
        self.assertFalse(self.bot.mock_calls)

    def test_regex_selects_only_one_field_with_no_fallback(self):
        filters = bt.filters
        text_only = self.message(text="سفارش ۴۲", caption=7)
        caption_only = self.message(caption="سفارش ۴۲")
        for build in (filters.Regex, filters.regex):
            default = build(r"سفارش \d+")
            caption = build(r"سفارش \d+", source="caption")
            self.assertTrue(default.matches(text_only))
            self.assertFalse(default.matches(caption_only))
            self.assertTrue(caption.matches(caption_only))
            self.assertFalse(caption.matches(text_only))
            self.assertFalse(caption.matches(self.message(text="سفارش ۴۲")))
            with self.assertRaises(ValueError):
                build("x", source="other")
            with self.assertRaises(TypeError):
                build("x", source=None)

    def test_regex_fullmatch_is_explicit_and_backward_compatible(self):
        for build in (bt.filters.Regex, bt.filters.regex):
            pattern = r"سفارش \d+"
            search = build(pattern)
            exact = build(pattern, fullmatch=True)
            selected = self.message(text="سفارش ۴۲")
            containing = self.message(text="وضعیت سفارش ۴۲!")
            self.assertTrue(search.matches(containing))
            self.assertTrue(exact.matches(selected))
            self.assertFalse(exact.matches(containing))
            self.assertFalse(exact.matches(self.message(text="سفارش ۴۲\n")))
            caption = build(pattern, fullmatch=True, source="caption", max_length=10)
            self.assertTrue(caption.matches(self.message(caption="سفارش ۴۲")))
            self.assertFalse(caption.matches(self.message(text="سفارش ۴۲")))
            self.assertFalse(caption.matches(self.message(caption="سفارش ۴۲۳۴۵")))
            for invalid in (None, 1, "true"):
                with self.assertRaisesRegex(TypeError, "fullmatch"):
                    build(pattern, fullmatch=invalid)

    def test_text_or_caption_literal_filter_preserves_independent_fields(self):
        either = bt.filters.text_or_caption
        self.assertIsInstance(either, bt.filters.MessageFilter)
        self.assertTrue(either.matches(self.message(text="")))
        self.assertTrue(either.matches(self.message(caption="")))
        self.assertFalse(either.matches(self.message(caption=42)))
        self.assertTrue(either("HELP", ignore_case=True).matches(self.message(text="other", caption="help")))
        self.assertTrue(either(contains="order", starts_with="new").matches(
            self.message(text="new order", caption="other")))
        self.assertFalse(either(contains="order", starts_with="new").matches(
            self.message(text="new", caption="order")))
        self.assertTrue((either & ~bt.filters.is_command).matches(self.message(caption="/start")))
        with self.assertRaises(TypeError):
            either(contains=False)
        with self.assertRaises(TypeError):
            either(ignore_case=1)
        self.assertFalse(self.bot.mock_calls)

    def test_regex_text_or_caption_checks_each_field_independently(self):
        for build in (bt.filters.Regex, bt.filters.regex):
            either = build(r"سفارش \d+", source="text_or_caption", fullmatch=True, max_length=10)
            self.assertTrue(either.matches(self.message(text="سفارش ۴۲")))
            self.assertTrue(either.matches(self.message(caption="سفارش ۴۲")))
            self.assertTrue(either.matches(self.message(text="متن دیگر", caption="سفارش ۴۲")))
            self.assertTrue(either.matches(self.message(text="سفارش ۴۲", caption=42)))
            self.assertTrue(either.matches(self.message(text=42, caption="سفارش ۴۲")))
            self.assertFalse(either.matches(self.message(text="سفارش", caption="۴۲")))
            self.assertFalse(either.matches(self.message(text="سفارش ۴۲۳۴۵")))
            self.assertFalse(either.matches(self.message()))


class ButtonPrivacyTests(unittest.TestCase):
    def test_inline_repr_and_nested_row_hide_all_label_and_action_strings(self):
        label = "private-label"
        callback = bt.InlineButton.callback(label, "private-callback", style="primary")
        link = bt.InlineButton.link(label, "https://example.invalid/private-link")
        copy = bt.InlineButton.copy_text(label, "private-copy")
        app = bt.InlineButton.web_app(label, "https://example.invalid/private-app")
        row = bt.InlineRow(callback, link, copy, app)
        for value in (callback, link, copy, app, row, bt.InlineButton.disabled(label)):
            self.assertNotIn("private-", repr(value))
        self.assertEqual(row.to_list(), [
            {"text": label, "callback_data": "private-callback", "style": "primary"},
            {"text": label, "url": "https://example.invalid/private-link"},
            {"text": label, "copy_text": {"text": "private-copy"}},
            {"text": label, "web_app": {"url": "https://example.invalid/private-app"}},
        ])
        self.assertNotEqual(callback, bt.InlineButton.callback(label, "other", style="primary"))

    def test_keyboard_label_validation_is_early_and_does_not_echo_input(self):
        for make in (
            lambda label: bt.InlineButton.callback(label, "example"),
            bt.InlineButton.disabled,
            bt.KeyboardButton,
            lambda label: bt.ReplyKeyboardMarkup().row(label),
        ):
            for malformed in (False, 42, ["private-label"]):
                with self.assertRaisesRegex(TypeError, "button text must be a string"):
                    make(malformed)
            with self.assertRaisesRegex(ValueError, "button text must be valid UTF-8") as caught:
                make("private-label\ud800")
            self.assertNotIn("private-label", str(caught.exception))
            self.assertIsNone(caught.exception.__context__)

        label = "  گزینهٔ نمونه 🌿  "
        self.assertEqual(bt.InlineButton.callback(label, "example").to_dict()["text"], label)
        self.assertEqual(bt.ReplyKeyboardMarkup().row(label).to_dict()["keyboard"], [[label]])

    def test_inline_ordinary_link_validates_string_without_rewriting(self):
        for make in (lambda url: bt.InlineButton.link("راهنما", url),
                     lambda url: bt.InlineButton("راهنما", url=url)):
            for malformed in (False, 42, {"private-url": True}):
                with self.assertRaisesRegex(TypeError, "Inline link URL must be a string"):
                    make(malformed)
            with self.assertRaisesRegex(ValueError, "Inline link URL cannot be blank"):
                make("  ")
            with self.assertRaisesRegex(ValueError, "Inline link URL must be valid UTF-8") as caught:
                make("private-url\ud800")
            self.assertNotIn("private-url", str(caught.exception))
            self.assertIsNone(caught.exception.__context__)
            url = "http://example.invalid/راهنما?q=%20"
            self.assertEqual(make(url).to_dict()["url"], url)
        with self.assertRaisesRegex(TypeError, "Inline link URL must be a string"):
            bt.InlineButton.link("راهنما", None)
        self.assertEqual(bt.InlineButton("راهنما", callback_data="help", url=None).to_dict()["callback_data"], "help")

    def test_reply_repr_hides_label_and_app_url_but_preserves_markup(self):
        label, url = "private-label", "https://example.invalid/private-reply-app"
        button = bt.KeyboardButton.web_app(label, url, style="success")
        self.assertNotIn("private-", repr(button))
        self.assertNotIn("private-", repr(bt.KeyboardButton.contact(label)))
        self.assertEqual(bt.ReplyKeyboardMarkup([button]).to_dict(), {
            "keyboard": [[{"text": label, "web_app": {"url": url}, "style": "success"}]],
        })
        self.assertNotEqual(button, bt.KeyboardButton.web_app("other", url, style="success"))
