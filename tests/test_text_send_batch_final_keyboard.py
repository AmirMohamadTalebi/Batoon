"""Opt-in final inline keyboard on actual mocked native text delivery."""
import asyncio
import json
import unittest

import batoon as bt
import httpx
from test_offline_network import block_external_network


class TextSendFinalKeyboardTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.enterContext(block_external_network())
        self.calls = []
        self.pause_at = None
        self.fail_at = None
        self.duplicate_at = None
        self.entered = asyncio.Event()
        self.resume = asyncio.Event()

        async def respond(request):
            body = json.loads(await request.aread())
            self.calls.append(body)
            index = len(self.calls)
            if index == self.pause_at:
                self.entered.set()
                await self.resume.wait()
            if index == self.fail_at:
                return httpx.Response(400, json={"ok": False, "description": "synthetic failure"})
            raw = {"message_id": 1 if index == self.duplicate_at else index,
                "date": 1, "chat": {"id": body["chat_id"], "type": "group"}}
            if "message_thread_id" in body:
                raw["message_thread_id"] = body["message_thread_id"]
            return httpx.Response(200, json={"ok": True, "result": raw})

        self.http = httpx.AsyncClient(transport=httpx.MockTransport(respond), trust_env=False)
        self.addAsyncCleanup(self.http.aclose)
        self.bots = (
            bt.Bot("SYNTHETIC_BALE", http_client=self.http),
            bt.Bot("1:SYNTHETIC_TELEGRAM", platform="telegram", http_client=self.http),
        )

    def reset(self):
        self.calls.clear()
        self.pause_at = self.fail_at = self.duplicate_at = None
        self.entered = asyncio.Event()
        self.resume = asyncio.Event()

    @staticmethod
    def expected_body(bot, text, topic, reply, keyboard=None):
        body = {"chat_id": -42, "text": text}
        if topic is not None:
            body["message_thread_id"] = topic
        if reply is not None:
            if bot.platform == "telegram":
                body["reply_parameters"] = {"message_id": reply}
            else:
                body["reply_to_message_id"] = reply
        if keyboard is not None:
            body["reply_markup"] = keyboard
        return body

    async def test_final_chunk_only_exact_wire_controls_and_completed_handles(self):
        for bot in self.bots:
            for topic in (None, 3):
                for reply in (None, 8):
                    self.reset()
                    one = bt.InlineButton.callback("ادامه", "next", style="primary")
                    keyboard = bt.InlineKeyboard().row(one, bt.InlineButton.link("Help", "https://example.invalid"))
                    expected = keyboard.to_dict()
                    batch = bt.TextSendBatch.from_text(
                        bot, chat_id=-42, text="abcdef", max_chars=2, thread_id=topic,
                        reply_to_message_id=reply, final_inline_keyboard=keyboard,
                    )
                    self.assertEqual(self.calls, [])
                    self.assertEqual(batch.progress, bt.TextSendProgress("idle", 3, 0, 0))
                    object.__setattr__(one, "callback_data", "mutated")
                    keyboard._rows.clear()
                    keyboard.row(bt.InlineButton.callback("New", "different"))
                    receipts = await batch.send()
                    self.assertEqual(self.calls, [
                        self.expected_body(bot, "ab", topic, reply),
                        self.expected_body(bot, "cd", topic, reply),
                        self.expected_body(bot, "ef", topic, reply, expected),
                    ])
                    self.assertEqual(batch.progress, bt.TextSendProgress("complete", 3, 3, 3))
                    self.assertEqual([(r.part_index, r.message_id) for r in receipts], [(0, 1), (1, 2), (2, 3)])
                    self.assertEqual([(h.chat_id, h.message_id, h.thread_id) for h in batch.completed_handles],
                                     [(-42, 1, topic), (-42, 2, topic), (-42, 3, topic)])
                    self.assertIsNone(batch._final_inline_keyboard)
                    self.assertEqual(batch._parts, ())
                    self.assertNotIn("next", repr(batch))

    async def test_single_empty_and_existing_native_button_shapes(self):
        for bot in self.bots:
            for keyboard in (
                bt.InlineKeyboard(),
                bt.InlineKeyboard().row(bt.InlineButton.copy_text("Copy", "value"),
                    bt.InlineButton.web_app("Open", "https://example.invalid/mini"),
                    bt.InlineButton.disabled("Unavailable")),
            ):
                self.reset()
                batch = bt.TextSendBatch(bot, chat_id=-42, texts=("single",),
                                         final_inline_keyboard=keyboard)
                expected = keyboard.to_dict()
                await batch.send()
                self.assertEqual(self.calls, [self.expected_body(bot, "single", None, None, expected)])
            self.reset()
            batch = bt.TextSendBatch.from_text(bot, chat_id=-42, text="x" * 60 + "\n",
                max_chars=60, final_inline_keyboard=bt.InlineKeyboard().row(bt.InlineButton.callback("OK", "ok")))
            planned = batch._parts
            self.assertEqual(len(planned), 2)
            await batch.send()
            self.assertEqual("".join(row["text"] for row in self.calls), "x" * 60 + "\n")
            self.assertNotIn("reply_markup", self.calls[0])
            self.assertEqual(self.calls[1]["reply_markup"], {"inline_keyboard": [[{"text": "OK", "callback_data": "ok"}]]})

    async def test_failure_cancellation_and_duplicate_receipt_never_send_final_early_or_retry(self):
        for bot in self.bots:
            for failure in ("api-before", "duplicate-before", "cancel-before", "api-final", "cancel-final"):
                self.reset()
                final = failure.endswith("final")
                stop = 3 if final else 2
                if failure.startswith("api"):
                    self.fail_at = stop
                    expected_error = bt.APIError
                elif failure.startswith("duplicate"):
                    self.duplicate_at = stop
                    expected_error = bt.ResponseError
                else:
                    self.pause_at = stop
                    expected_error = asyncio.CancelledError
                keyboard = bt.InlineKeyboard().row(bt.InlineButton.callback("OK", "ok"))
                batch = bt.TextSendBatch(bot, chat_id=-42, texts=("a", "b", "c"),
                                         thread_id=3, reply_to_message_id=8, final_inline_keyboard=keyboard)
                task = asyncio.create_task(batch.send())
                if failure.startswith("cancel"):
                    await asyncio.wait_for(self.entered.wait(), 2)
                    self.assertEqual(batch.progress.attempted_count, stop)
                    task.cancel()
                with self.assertRaises(expected_error):
                    await task
                self.assertEqual(len(self.calls), stop)
                for row in self.calls[:-1]:
                    self.assertNotIn("reply_markup", row)
                if final:
                    self.assertEqual(self.calls[-1]["reply_markup"], keyboard.to_dict())
                else:
                    self.assertNotIn("reply_markup", self.calls[-1])
                self.assertEqual(batch.progress, bt.TextSendProgress("uncertain", 3, stop, stop - 1))
                self.assertEqual(len(batch.completed_handles), stop - 1)
                self.assertIsNone(batch._final_inline_keyboard)
                with self.assertRaises(RuntimeError):
                    await batch.send()
                self.assertEqual(len(self.calls), stop)

    def test_invalid_snapshot_native_field_and_size_guards_no_request(self):
        class HostileKeyboard(bt.InlineKeyboard):
            def to_dict(self):
                raise AssertionError("subclass hook")
        class HostileList(list):
            def __len__(self):
                raise AssertionError("list hook")
        class HostileText(str):
            def strip(self):
                raise AssertionError("text hook")
        class HostileButton(bt.InlineButton):
            def to_dict(self):
                raise AssertionError("button hook")

        good = bt.InlineButton.callback("a", "a")
        too_many = bt.InlineKeyboard(*(bt.InlineRow(good) for _ in range(65)))
        large = bt.InlineButton.callback("ش" * 4096, "a")
        over_total = bt.InlineKeyboard(*(bt.InlineRow(large, large, large, large) for _ in range(33)))
        bad_actions = bt.InlineButton.callback("a", "a")
        object.__setattr__(bad_actions, "url", "https://example.invalid")
        bad_bool = bt.InlineButton.callback("a", "a")
        object.__setattr__(bad_bool, "is_disabled", 1)
        bad_text = bt.InlineButton.callback("a", "a")
        object.__setattr__(bad_text, "text", HostileText("a"))
        bad_surrogate = bt.InlineButton.callback("a", "a")
        object.__setattr__(bad_surrogate, "text", "PRIVATE\ud800")
        oversized = bt.InlineButton.callback("a", "a")
        object.__setattr__(oversized, "text", "x" * 4097)
        hostile_rows = bt.InlineKeyboard()
        hostile_rows._rows = HostileList()
        malformed_row = object.__new__(bt.InlineRow)
        cases = (
            {}, True, HostileKeyboard(), object.__new__(bt.InlineKeyboard), hostile_rows,
            too_many, over_total, bt.InlineKeyboard(malformed_row),
            *(bt.InlineKeyboard().row(button) for button in
              (bad_actions, bad_bool, bad_text, bad_surrogate, oversized, HostileButton("x", callback_data="x"),
               object.__new__(bt.InlineButton))),
        )
        for bot in self.bots:
            for bad in cases:
                for factory in (
                    lambda: bt.TextSendBatch(bot, chat_id=-42, texts=("a", "b"), final_inline_keyboard=bad),
                    lambda: bt.TextSendBatch.from_text(bot, chat_id=-42, text="ab", max_chars=1,
                                                      final_inline_keyboard=bad),
                ):
                    with self.assertRaises((TypeError, ValueError)) as caught:
                        factory()
                    self.assertNotIn("PRIVATE", str(caught.exception))
        self.assertEqual(self.calls, [])

    async def test_legacy_subclass_old_constructor_and_no_new_dynamic_lookup(self):
        history = []
        class LegacyBatch(bt.TextSendBatch):
            @property
            def _final_inline_keyboard(self):
                raise AssertionError("must not access new slot/property on legacy subclass")
            def __getattribute__(self, name):
                if name == "_final_inline_keyboard":
                    raise AssertionError("must not use new dynamic lookup")
                return super().__getattribute__(name)
            def __init__(self, bot, *, chat_id, texts, thread_id=None, reply_to_message_id=None):
                history.append((chat_id, texts, thread_id, reply_to_message_id))
                super().__init__(bot, chat_id=chat_id, texts=texts, thread_id=thread_id,
                                 reply_to_message_id=reply_to_message_id)

        for bot in self.bots:
            self.reset()
            legacy = LegacyBatch.from_text(bot, chat_id=-42, text="abcd", max_chars=2,
                                            thread_id=3, reply_to_message_id=8, final_inline_keyboard=None)
            self.assertIsInstance(legacy, LegacyBatch)
            await legacy.send()
            self.assertEqual(self.calls, [self.expected_body(bot, "ab", 3, 8),
                                          self.expected_body(bot, "cd", 3, 8)])
            self.assertEqual(history[-1], (-42, ("ab", "cd"), 3, 8))
            with self.assertRaises(TypeError):
                LegacyBatch.from_text(bot, chat_id=-42, text="a", max_chars=1,
                                      final_inline_keyboard=bt.InlineKeyboard())
            self.assertEqual(len(self.calls), 2)
