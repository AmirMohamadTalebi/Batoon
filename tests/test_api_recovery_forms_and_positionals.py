"""Public API recovery for prompt receipts, draft edits and typed positions."""

from dataclasses import replace
import unittest
from unittest.mock import AsyncMock, patch

import batoon as bt
import httpx
from test_offline_network import block_external_network


class PromptReceiptTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.enterContext(block_external_network())
        def unexpected(request):
            self.fail("A prompt binding must not send a request")
        http = httpx.AsyncClient(transport=httpx.MockTransport(unexpected), trust_env=False)
        self.addAsyncCleanup(http.aclose)
        self.bots = tuple(bt.Bot("SYNTHETIC_RECEIPT_TOKEN", platform=p, http_client=http) for p in ("bale", "telegram"))
        self.field = bt.FormField.integer(minimum=1, maximum=9)

    def receipt(self, bot, *, thread=4, **changes):
        raw = {
            "message_id": 100, "date": 1, "chat": {"id": -4, "type": "group"},
            "from": {"id": 88, "is_bot": True, "first_name": "Test"},
            "text": "Quantity?", **changes,
        }
        if thread is not None:
            raw["message_thread_id"] = thread
        return bt.Message.from_dict(bot, raw)

    def reply(self, receipt, *, bot=None, actor=7, thread=4, original=None):
        raw = {
            "message_id": 101, "date": 1, "chat": {"id": -4, "type": "group"},
            "from": {"id": actor, "is_bot": False, "first_name": "Test"}, "text": "۲",
            "reply_to_message": receipt.raw.copy() if original is None else original,
        }
        if thread is not None:
            raw["message_thread_id"] = thread
        return bt.Message.from_dict(receipt._bot if bot is None else bot, raw)

    def test_bound_target_actor_and_topic_for_both_providers(self):
        for bot in self.bots:
            prompt = self.receipt(bot)
            binding = bt.PromptBinding.from_message(prompt, user_id=7, field=self.field)
            self.assertEqual(binding.decode(self.reply(prompt)).value, 2)
            self.assertEqual(binding.decode(self.reply(prompt, actor=8)).reason, "wrong_actor")
            self.assertEqual(binding.decode(self.reply(prompt, thread=5)).reason, "wrong_target")
            self.assertEqual(binding.decode(self.reply(prompt, original={**prompt.raw, "message_id": 9})).reason, "wrong_target")
            other = self.bots[1] if bot is self.bots[0] else self.bots[0]
            self.assertEqual(binding.decode(self.reply(prompt, bot=other)).reason, "wrong_target")
            reply = self.reply(prompt)
            prompt.raw["message_id"] = 99
            self.assertEqual(binding.decode(reply).value, 2)

    def test_fails_closed_for_malformed_receipts_or_explicit_actor(self):
        for bot in self.bots:
            prompt = self.receipt(bot)
            for invalid in (
                replace(prompt, message_id=9), replace(prompt, chat=bt.Chat(-9, "group")),
                replace(prompt, raw={}), self.receipt(bot, thread=True),
                self.receipt(bot, chat={"id": -4, "type": "unknown"}),
            ):
                with self.assertRaises((TypeError, ValueError)):
                    bt.PromptBinding.from_message(invalid, user_id=7, field=self.field)
            with self.assertRaises(TypeError):
                bt.PromptBinding.from_message(prompt, user_id=True, field=self.field)
        telegram = self.bots[1]
        with self.assertRaises(ValueError):
            bt.PromptBinding.from_message(
                self.receipt(telegram, business_connection_id="synthetic"), user_id=7, field=self.field,
            )

    def test_factory_unthreaded_target_is_not_constructor_wildcard(self):
        for bot in self.bots:
            prompt = self.receipt(bot, thread=None)
            factory = bt.PromptBinding.from_message(prompt, user_id=7, field=self.field)
            self.assertEqual(factory.decode(self.reply(prompt, thread=None)).value, 2)
            threaded = self.reply(prompt, thread=4, original={**prompt.raw, "message_thread_id": 4})
            self.assertEqual(factory.decode(threaded).reason, "wrong_target")
            legacy = bt.PromptBinding(bot, chat_id=-4, prompt_id=100, user_id=7, field=self.field)
            self.assertEqual(legacy.decode(threaded).value, 2)


class FormDraftRevisions(unittest.TestCase):
    def test_correct_only_one_existing_answer_and_parse_once(self):
        schema = bt.FormSchema({
            "city": bt.FormField.text(), "quantity": bt.FormField.integer(minimum=1, maximum=9),
            "note": bt.FormField.text(trim=True),
        })
        draft = bt.FormDraft(schema, values={"city": "تهران", "quantity": 2, "note": "Keep"})
        original_parse = bt.FormField.parse
        hits = []
        def parse(rule, raw):
            hits.append(raw)
            return original_parse(rule, raw)
        with patch.object(bt.FormField, "parse", new=parse):
            step = draft.revise("quantity", "۳")
        self.assertEqual(hits, ["۳"])
        self.assertTrue(step.ok)
        self.assertTrue(step.draft.complete)
        self.assertEqual(list(step.draft.values), ["city", "quantity", "note"])
        self.assertEqual(tuple(step.draft.values.values()), ("تهران", 3, "Keep"))
        self.assertEqual(draft.values["quantity"], 2)
        self.assertEqual(bt.FormDraft(schema, values=step.draft.values).values, step.draft.values)
        error = step.draft.revise("quantity", "PRIVATE")
        self.assertEqual((error.reason, error.draft, error.key), ("invalid_input", None, "quantity"))
        self.assertNotIn("PRIVATE", repr(error))

    def test_prefix_and_budget_are_unchanged_except_for_correction(self):
        schema = bt.FormSchema({str(i): bt.FormField.text() for i in range(8)})
        full = "😀" * 4096
        draft = bt.FormDraft(schema, values={**{str(i): full for i in range(7)}, "7": "short"})
        self.assertEqual(draft.revise("7", full).reason, "draft_too_large")
        shorter = draft.revise("0", "x").draft
        self.assertTrue(shorter.revise("7", full).ok)
        self.assertEqual(draft.values["0"], full)
        prefix = bt.FormDraft(schema, values={"0": "old"})
        self.assertEqual(prefix.revise("0", "new").draft.next_key, "1")
        for key in ("1", "UNKNOWN"):
            with self.assertRaisesRegex(ValueError, "already-filled"):
                prefix.revise(key, "new")


class TypedPositionals(unittest.TestCase):
    def setUp(self):
        self.enterContext(block_external_network())
        self.schema = bt.CommandArguments({
            "city": bt.FormField.text(), "quantity": bt.FormField.integer(minimum=1, maximum=4),
            "date": bt.FormField.iso_date(),
        })

    def message(self, raw, platform):
        bot = AsyncMock(spec=bt.Bot)
        bot._platform = platform
        return bt.Message.from_dict(bot, {"message_id": 1, "chat": {"id": 7, "type": "private"}, "text": raw})

    def test_native_lexer_and_option_leftovers(self):
        for platform in ("bale", "telegram"):
            example = {"city": "Tehran Center", "quantity": 2, "date": "2027-01-02"}
            message = self.message('/reserve "Tehran Center" ۲ 2027-01-02', platform)
            self.assertEqual(self.schema.parse(message.command_tokens()).values, example)
            options = bt.CommandOptions({"mode": bt.FormField.choice(("easy", "fast"))})
            tokens = self.message('/reserve --mode easy "Tehran Center" ۲ 2027-01-02', platform).command_tokens()
            named = options.parse(tokens)
            self.assertEqual(named.values, {"mode": "easy"})
            result = self.schema.parse(named)
            self.assertEqual(result.values, example)
            changed = result.values
            changed["city"] = "Changed"
            self.assertEqual(result.values, example)
            self.assertNotIn("Tehran Center", repr(result))

    def test_rejections_discard_all_partial_values(self):
        for value, reason in (
            ('/reserve "Unclosed', "invalid_tokens"), ('/reserve only ۲', "wrong_count"),
            ('/reserve "a" ۲ 2027-04-20 extra', "wrong_count"),
        ):
            result = self.schema.parse(self.message(value, "bale").command_tokens())
            self.assertEqual((result.reason, result.values), (reason, None))
        value = self.schema.parse(self.message('/reserve "PRIVATE" 99 2027-03-03', "bale").command_tokens())
        self.assertEqual((value.reason, value.key, value.values), ("invalid_value", "quantity", None))
        self.assertNotIn("PRIVATE", repr(value))
        self.assertIsNotNone(value.field_reason)
        bad = bt.CommandOptions({"mode": bt.FormField.text()}).parse(bt.CommandTokens(("--unknown",), None))
        self.assertEqual(self.schema.parse(bad).reason, "invalid_tokens")
        self.assertEqual(self.schema.parse(object.__new__(bt.CommandTokens)).reason, "invalid_tokens")
