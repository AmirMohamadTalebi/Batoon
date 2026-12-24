import unittest
from unittest.mock import patch

import httpx
import batoon as bt


def raw(text="یک", *, prompt=8, user=7, thread=3):
    return {"message_id": 10, "chat": {"id": -42}, "from": {"id": user}, "text": text,
            "message_thread_id": thread, "reply_to_message": {"message_id": prompt,
                "chat": {"id": -42}, "message_thread_id": thread, "from": {"id": 99}}}


class ReplyChoiceParseReplyTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        def deny(request):
            self.fail("unexpected network in local menu reply")
        http = httpx.AsyncClient(transport=httpx.MockTransport(deny), trust_env=False)
        self.addAsyncCleanup(http.aclose)
        self.bot = bt.Bot("synthetic-menu-reply", http_client=http)
        self.config = {"bot": self.bot, "chat_id": -42, "prompt_id": 8, "user_id": 7, "thread_id": 3}
        catalog = bt.LocaleCatalog({"fa": {"help": "یک", "cancel": "لغو"},
                                    "en": {"help": "One", "cancel": "Cancel"}}, default="fa")
        menu = bt.ReplyChoiceMenu.from_catalog(catalog, ["help", "cancel"], language_code="fa",
                                              trim=True, persian_letters=True)
        self.menu = bt.ReplyChoiceMenu.from_dict(menu.to_dict())

    def parse(self, body):
        return self.menu.parse_reply(bt.Message.from_dict(self.bot, body), **self.config)

    async def test_native_prompt_match_and_restored_label_parsed_once(self):
        parse = bt.FormField.parse
        calls = []
        def observe(field, value):
            calls.append(value)
            return parse(field, value)
        with patch.object(bt.FormField, "parse", observe):
            self.assertEqual(self.parse(raw(user=8)).reason, "wrong_actor")
            self.assertEqual(calls, [])
            report = self.parse(raw(" يك "))
            self.assertTrue(report.ok)
            self.assertEqual(report.value, "help")
        self.assertEqual(calls, [" يك "])
        for payload, reason, field_reason in (
            (raw("One"), "invalid_input", "not_a_choice"), (raw("PRIVATE"), "invalid_input", "not_a_choice"),
            (raw(prompt=9), "wrong_target", None), (raw(thread=4), "wrong_target", None),
            (raw(user=8), "wrong_actor", None),
        ):
            result = self.parse(payload)
            self.assertEqual((result.reason, result.field_reason), (reason, field_reason))
            self.assertIsNone(result.value)
            self.assertNotIn("PRIVATE", repr(result))
        unquoted = raw()
        del unquoted["reply_to_message"]
        self.assertEqual(self.parse(unquoted).reason, "wrong_target")
        self.assertEqual(self.menu.parse("یک").value, "help")

    async def test_local_reply_selection_never_changes_explicit_state(self):
        state = bt.BoundState(bt.MemoryStateStore(), (-42, 7))
        await state.set("choose", data={"menu": self.menu.to_dict()})
        before = await state.get()
        restored = bt.ReplyChoiceMenu.from_dict(before.data["menu"])
        result = restored.parse_reply(bt.Message.from_dict(self.bot, raw("لغو")), **self.config)
        self.assertEqual(result.value, "cancel")
        self.assertEqual(await state.get(), before)
        self.assertTrue(await state.transition("choose", "selected", data={"choice": result.value}))
        self.assertFalse(await state.transition("choose", "selected", data={"choice": result.value}))
