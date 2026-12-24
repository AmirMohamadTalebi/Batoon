import unittest
from dataclasses import FrozenInstanceError, replace
from unittest.mock import patch

import httpx
import batoon as bt


def raw(text="۲", *, mid=10, chat=-42, user=7, prompt=8, topic=3, prompt_topic=3):
    return {"message_id": mid, "chat": {"id": chat}, "from": {"id": user}, "text": text,
            "message_thread_id": topic, "reply_to_message": {"message_id": prompt,
                "chat": {"id": -42}, "message_thread_id": prompt_topic, "from": {"id": 99}}}


class FormDraftSubmitReplyTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        def deny(request):
            self.fail("unexpected network in local form submission")
        http = httpx.AsyncClient(transport=httpx.MockTransport(deny), trust_env=False)
        self.addAsyncCleanup(http.aclose)
        self.bot = bt.Bot("synthetic-form-draft", http_client=http)
        self.other = bt.Bot("synthetic-other-form", http_client=http)
        self.config = {"bot": self.bot, "chat_id": -42, "prompt_id": 8, "user_id": 7, "thread_id": 3}
        self.schema = bt.FormSchema({
            "quantity": bt.FormField.integer(minimum=0, maximum=3),
            "note": bt.FormField.text(trim=True),
        })

    def submit(self, draft, value, *, bot=None, **options):
        message = bt.Message.from_dict(self.bot if bot is None else bot, value)
        return draft.submit_reply(message, **{**self.config, **options})

    async def test_native_integer_and_string_fields_parse_once(self):
        draft = bt.FormDraft(self.schema)
        parse = bt.FormField.parse
        calls = []

        def observe(field, value):
            calls.append(value)
            return parse(field, value)
        with patch.object(bt.FormField, "parse", observe):
            step = self.submit(draft, raw("۰"))
            self.assertTrue(step.ok)
            self.assertEqual(step.key, "quantity")
            self.assertEqual(step.draft.values, {"quantity": 0})
            self.assertEqual(draft.values, {})
            second = self.submit(step.draft, raw(" note ", prompt=9), prompt_id=9)
        self.assertEqual(calls, ["۰", " note "])
        self.assertTrue(second.ok)
        self.assertEqual(second.draft.values, {"quantity": 0, "note": "note"})
        self.assertTrue(second.draft.complete)
        self.assertEqual(step.draft.values, {"quantity": 0})
        self.assertEqual(second.draft.submit_reply(None, bot=None, chat_id=True, prompt_id=8, user_id=7).reason, "complete")

    async def test_rejection_reason_order_and_no_raw_echo(self):
        draft = bt.FormDraft(self.schema)
        for value, reason, field_reason in (
            (raw("PRIVATE", prompt=9, user=8), "wrong_target", None),
            (raw("PRIVATE", user=8), "wrong_actor", None),
            (raw("PRIVATE"), "invalid_input", "invalid_integer"),
            (raw("۴"), "invalid_input", "out_of_range"),
            (raw(None), "invalid_input", "missing"),
            (raw(topic=None), "wrong_target", None),
            (raw(prompt_topic=4), "wrong_target", None),
            ({**raw(), "sender_chat": {"id": -42}}, "wrong_actor", None),
        ):
            result = self.submit(draft, value)
            self.assertEqual((result.reason, result.field_reason), (reason, field_reason))
            self.assertIsNone(result.draft)
            self.assertNotIn("PRIVATE", repr(result))
            self.assertEqual(draft.values, {})
        self.assertEqual(self.submit(draft, raw(), bot=self.other).reason, "wrong_target")
        inconsistent = replace(bt.Message.from_dict(self.bot, raw("۱")), text="2")
        self.assertEqual(draft.submit_reply(inconsistent, **self.config).reason, "invalid_input")
        self.assertTrue(self.submit(draft, raw(topic=None, prompt_topic=99), thread_id=None).ok)

    async def test_aggregate_cap_and_explicit_state_no_auto_store(self):
        plan = bt.FormSchema({str(i): bt.FormField.text() for i in range(8)})
        draft = bt.FormDraft(plan)
        for _ in range(7):
            draft = draft.submit("😀"*4096).draft
        step = self.submit(draft, raw("😀"*4096))
        self.assertEqual((step.reason, step.draft), ("draft_too_large", None))
        self.assertEqual(len(draft.values), 7)
        state = bt.BoundState(bt.MemoryStateStore(), (-42, 7))
        initial = bt.FormDraft(self.schema)
        await state.set("collect", data={"form": initial.values})
        step = self.submit(initial, raw())
        self.assertEqual((await state.get()).data["form"], {})
        self.assertTrue(await state.transition("collect", "next", data={"form": step.draft.values}))
        self.assertFalse(await state.transition("collect", "next", data={"form": step.draft.values}))
        with self.assertRaises(FrozenInstanceError):
            step.reason = "complete"
        with self.assertRaises(TypeError):
            bt.FormDraftReplyStep()
        with self.assertRaises(TypeError):
            step.__init__()
        with self.assertRaises(TypeError):
            step.__setstate__([])
