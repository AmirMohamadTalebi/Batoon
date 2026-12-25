"""Deferred offline regressions for native Telegram actor and target correlation."""
import unittest

import batoon as bt
import httpx
from test_offline_network import block_external_network


class TelegramLocalActorGuards(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.enterContext(block_external_network())
        http = httpx.AsyncClient(transport=httpx.MockTransport(lambda request: self.fail("no request")),
                                 trust_env=False)
        self.addAsyncCleanup(http.aclose)
        self.telegram = bt.Bot("10:TG_SYNTHETIC", platform="telegram", http_client=http)
        self.bale = bt.Bot("BALE_SYNTHETIC", http_client=http)
        self.actor = {"id": 7, "is_bot": False, "first_name": "Fixture"}
        self.chat = {"id": 42, "type": "private"}
        self.prompt = {"message_id": 11, "date": 123, "chat": self.chat}
        self.codec = bt.CallbackRevision("menu", revision=2, minimum=0, maximum=3)

    def message_raw(self, **fields):
        return {"message_id": 12, "date": 123, "chat": self.chat,
                "from": self.actor, "text": "2", "reply_to_message": self.prompt, **fields}

    def callback_raw(self, **fields):
        return {"id": "test", "data": self.codec.encode(2), "from": self.actor,
                "message": self.prompt, **fields}

    def invalid_actors(self):
        return (
            {"from": {"id": 7}}, {"from": {"id": 7, "is_bot": False}},
            {"from": {"id": 7, "first_name": "Fixture"}}, {"from": {**self.actor, "is_bot": 0}},
            {"from": {**self.actor, "first_name": " "}}, {"from": {**self.actor, "id": True}},
            {"from": {**self.actor, "id": 0}}, {"from": {**self.actor, "id": 2**52}},
            {"sender_chat": None}, {"sender_chat": {}}, {"sender_chat": {"id": 42, "type": "channel"}},
        )

    def test_strict_rate_gate_invalid_native_actor_never_consumes_any_bucket(self):
        app = bt.App(self.telegram)
        for fields in self.invalid_actors():
            gate = bt.MessageRateGate(max_events=1, window_seconds=60)
            message = bt.Message.from_dict(self.telegram, self.message_raw(**fields))
            query = bt.CallbackQuery.from_dict(self.telegram, self.callback_raw(**fields))
            self.assertEqual(gate.admit(message).status, "no_current_actor")
            self.assertEqual(gate.admit_callback(query).status, "no_current_actor")
            for event in ({"message": message.raw}, {"callback_query": query.raw}):
                update = app.parse_update({"update_id": 1, **event})
                self.assertEqual(gate.admit_update(update).status, "no_current_actor")
            valid = bt.Message.from_dict(self.telegram, self.message_raw())
            self.assertEqual(gate.admit(valid).status, "permitted")
            self.assertEqual(gate.admit(valid).status, "limited")

    def test_prompt_and_inline_menu_actor_validation_and_strict_targets(self):
        prompt = bt.PromptBinding(self.telegram, chat_id=42, prompt_id=11, user_id=7,
                                  field=bt.FormField.integer(minimum=0, maximum=3))
        menu = bt.InlineMenuBinding(self.telegram, chat_id=42, message_id=11, user_id=7, codec=self.codec)
        for fields in self.invalid_actors():
            message = bt.Message.from_dict(self.telegram, self.message_raw(**fields))
            query = bt.CallbackQuery.from_dict(self.telegram, self.callback_raw(**fields))
            self.assertEqual(prompt.decode(message).reason, "wrong_actor")
            self.assertEqual(menu.decode(query).reason, "wrong_actor")
        for fields in ({"date": 0}, {"ephemeral_message_id": 8}, {"business_connection_id": "special"},
                       {"guest_query_id": None}, {"direct_messages_topic": {"topic_id": 8}}):
            query = bt.CallbackQuery.from_dict(self.telegram, self.callback_raw(message={**self.prompt, **fields}))
            self.assertEqual(menu.decode(query).reason, "wrong_target")
        for value in (None, "", "inline"):
            query = bt.CallbackQuery.from_dict(self.telegram, self.callback_raw(inline_message_id=value))
            self.assertEqual(menu.decode(query).reason, "wrong_target")
        self.assertEqual(prompt.decode(bt.Message.from_dict(self.telegram, self.message_raw())).value, 2)
        self.assertEqual(menu.decode(bt.CallbackQuery.from_dict(self.telegram, self.callback_raw())).value, 2)

    def test_bale_legacy_id_only_actor_and_explicit_null_sender_chat_preserved(self):
        fields = {"from": {"id": 7}, "sender_chat": None}
        message = bt.Message.from_dict(self.bale, self.message_raw(**fields))
        query = bt.CallbackQuery.from_dict(self.bale, self.callback_raw(**fields))
        gate = bt.MessageRateGate(max_events=2, window_seconds=60)
        self.assertEqual(gate.admit(message).status, "permitted")
        self.assertEqual(gate.admit_callback(query).status, "permitted")
        prompt = bt.PromptBinding(self.bale, chat_id=42, prompt_id=11, user_id=7,
                                  field=bt.FormField.integer(minimum=0, maximum=3))
        menu = bt.InlineMenuBinding(self.bale, chat_id=42, message_id=11, user_id=7, codec=self.codec)
        self.assertEqual(prompt.decode(message).value, 2)
        self.assertEqual(menu.decode(query).value, 2)
