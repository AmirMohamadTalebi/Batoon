"""Prompt correlation must not accept explicitly contradictory chat identities."""
from dataclasses import replace
import unittest
from unittest.mock import patch

import httpx
import batoon as bt


class PromptBindingChatTypeTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        def forbidden(_):
            self.fail("local binding must not send network requests")

        self.http = httpx.AsyncClient(transport=httpx.MockTransport(forbidden), trust_env=False)
        self.addAsyncCleanup(self.http.aclose)
        self.bale = bt.Bot("synthetic", http_client=self.http)
        self.telegram = bt.Bot("1:synthetic", platform="telegram", http_client=self.http)
        self.field = bt.FormField.integer(minimum=1, maximum=10)

    def raw(self, *, current="group", original="group", thread=3, prompt_thread=3):
        data = {
            "message_id": 10, "date": 1, "chat": {"id": -42, "type": current},
            "from": {"id": 7, "first_name": "Mock", "is_bot": False},
            "text": "۲", "message_thread_id": thread,
            "reply_to_message": {
                "message_id": 8, "date": 1, "chat": {"id": -42, "type": original},
                "text": "quantity?", "message_thread_id": prompt_thread,
            },
        }
        return data

    def binding(self, bot, *, thread_id=3):
        return bt.PromptBinding(bot, chat_id=-42, prompt_id=8, user_id=7,
                                field=self.field, thread_id=thread_id)

    def assert_wrong_target(self, binding, message):
        result = binding.decode(message)
        self.assertFalse(result.ok)
        self.assertEqual(result.reason, "wrong_target")
        self.assertIsNone(result.value)
        self.assertIsNone(result.field_reason)

    def test_explicit_mismatch_both_providers_before_actor_or_value(self):
        for bot in (self.bale, self.telegram):
            binding = self.binding(bot)
            for raw in (self.raw(current="group", original="channel"),
                        self.raw(current="private", original="group"),
                        self.raw(current="channel", original="private")):
                # Invalid actor/text must not hide a contradictory target.
                raw["from"]["id"] = 99
                raw["text"] = "PRIVATE malformed quantity"
                message = bt.Message.from_dict(bot, raw)
                with patch.object(bt.FormField, "parse", side_effect=AssertionError("must not parse value")):
                    self.assert_wrong_target(binding, message)

    def test_explicit_malformed_types_and_typed_raw_inconsistency(self):
        class CustomText(str):
            pass

        for bot in (self.bale, self.telegram):
            binding = self.binding(bot)
            for kind in (None, False, 42, "", " ", "unknown", "\ud800", CustomText("group")):
                for raw in (self.raw(current=kind), self.raw(original=kind)):
                    self.assert_wrong_target(binding, bt.Message.from_dict(bot, raw))
            exact = bt.Message.from_dict(bot, self.raw())
            for altered in (replace(exact, chat=bt.Chat(-42, "channel")),
                            replace(exact, chat=bt.Chat(-42, None))):
                self.assert_wrong_target(binding, altered)
            # Guard native exact chat mappings before looking at keys.
            class CustomDict(dict):
                pass
            for key, raw in (("current", self.raw()), ("original", self.raw())):
                if key == "current":
                    raw["chat"] = CustomDict(raw["chat"])
                else:
                    raw["reply_to_message"]["chat"] = CustomDict(raw["reply_to_message"]["chat"])
                self.assert_wrong_target(binding, bt.Message.from_dict(bot, raw))

    def test_legacy_bale_omission_and_valid_same_types(self):
        binding = self.binding(self.bale)
        for omit_current, omit_original in ((True, True), (True, False), (False, True)):
            raw = self.raw()
            if omit_current:
                del raw["chat"]["type"]
            if omit_original:
                del raw["reply_to_message"]["chat"]["type"]
            message = bt.Message.from_dict(self.bale, raw)
            self.assertEqual(binding.decode(message).value, 2)
            if omit_current:
                self.assert_wrong_target(binding, replace(message, chat=bt.Chat(-42, "group")))
        for kind in ("private", "group", "channel"):
            self.assertEqual(binding.decode(bt.Message.from_dict(self.bale, self.raw(current=kind, original=kind))).value, 2)
        self.assert_wrong_target(binding, bt.Message.from_dict(self.bale, self.raw(current="supergroup", original="supergroup")))
        telegram = self.binding(self.telegram)
        for kind in ("private", "group", "supergroup", "channel"):
            self.assertEqual(telegram.decode(bt.Message.from_dict(self.telegram, self.raw(current=kind, original=kind))).value, 2)
        for side in ("current", "original"):
            raw = self.raw()
            if side == "current":
                del raw["chat"]["type"]
            else:
                del raw["reply_to_message"]["chat"]["type"]
            self.assert_wrong_target(telegram, bt.Message.from_dict(self.telegram, raw))

    def test_existing_topic_wildcard_unchanged(self):
        for bot in (self.bale, self.telegram):
            raw = self.raw(thread=3, prompt_thread=4)
            message = bt.Message.from_dict(bot, raw)
            self.assert_wrong_target(self.binding(bot), message)
            wildcard = self.binding(bot, thread_id=None)
            if bot is self.bale:
                self.assertEqual(wildcard.decode(message).value, 2)
            else:
                # The existing native Telegram reply accessor itself rejects
                # an attached message with a contradictory current topic.
                self.assert_wrong_target(wildcard, message)
            self.assertEqual(wildcard.decode(bt.Message.from_dict(bot, self.raw())).value, 2)
            mismatch = bt.Message.from_dict(bot, self.raw(current="group", original="channel",
                                                          thread=3, prompt_thread=4))
            self.assert_wrong_target(self.binding(bot, thread_id=None), mismatch)

    async def test_real_form_handler_no_state_advance_from_contradictory_prompt(self):
        for bot in (self.bale, self.telegram):
            app = bt.App(bot)
            state = app.state_for_ids(-42, 7)
            await state.set("quantity")
            draft = bt.FormDraft(bt.FormSchema({"quantity": self.field}))
            rejected = []

            @app.on_message(bt.filters.text)
            async def submit(message):
                step = draft.submit_reply(message, bot=bot, chat_id=-42, prompt_id=8,
                                          user_id=7, thread_id=3)
                if step.ok:
                    self.assertIsNotNone(step.draft)
                    await app.state_for(message).transition("quantity", "review", data=step.draft.values)
                else:
                    rejected.append(step.reason)
                    self.assertIsNone(step.draft)

            with patch.object(bt.FormField, "parse", side_effect=AssertionError("must not parse bad target")):
                await app.dispatch({"update_id": 1, "message": self.raw(current="group", original="channel")})
            self.assertEqual(rejected, ["wrong_target"])
            self.assertEqual(draft.values, {})
            self.assertEqual(await state.get(), bt.ConversationState("quantity", {}))
            await app.dispatch({"update_id": 2, "message": self.raw()})
            self.assertEqual(await state.get(), bt.ConversationState("review", {"quantity": 2}))
