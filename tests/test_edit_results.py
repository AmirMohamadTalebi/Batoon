"""Offline edit response and keyboard snapshot tests."""
import asyncio
import json
import unittest

import httpx

import batoon as bt


def keyboard(callback_data):
    return {"inline_keyboard": [[{"text": "راهنما", "callback_data": callback_data}]]}


class EditResultTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.calls = []
        self.status = 200
        self.payload = {"ok": True, "result": True}
        self.before_return = None

        async def handle(request: httpx.Request) -> httpx.Response:
            self.assertEqual(request.method, "POST")
            self.calls.append((
                request.url.path.rsplit("/", 1)[-1],
                json.loads(await request.aread()),
            ))
            if self.before_return is not None:
                await self.before_return()
            return httpx.Response(self.status, json=self.payload)

        http = httpx.AsyncClient(transport=httpx.MockTransport(handle))
        self.addAsyncCleanup(http.aclose)
        self.bot = bt.Bot("synthetic-token", http_client=http)
        self.message = bt.Message.from_dict(self.bot, {
            "message_id": 10, "chat": {"id": 42}, "reply_markup": keyboard("old"),
        })

    def edits(self):
        return (
            ("editMessageText", lambda: self.message.edit_text("متن", reply_markup=keyboard("new"))),
            ("editMessageCaption", lambda: self.message.edit_caption("زیرنویس", reply_markup=keyboard("new"))),
            ("editMessageReplyMarkup", lambda: self.message.edit_reply_markup(None)),
        )

    async def test_bad_success_result_raises_without_cache_update_or_retry(self):
        for method, run in self.edits():
            for bad in (None, 0, 1, "synthetic-private-value", [], [False]):
                self.payload["result"] = bad
                before = len(self.calls)
                with self.subTest(method=method, result_type=type(bad)):
                    with self.assertRaisesRegex(bt.ResponseError, method) as caught:
                        await run()
                    self.assertNotIn("synthetic-private-value", str(caught.exception))
                    self.assertEqual(len(self.calls), before + 1)
                    self.assertEqual(self.calls[-1][0], method)
                    self.assertEqual(self.message.raw["reply_markup"], keyboard("old"))

    async def test_typed_edits_reject_non_dictionary_markup_before_transport(self):
        callback = bt.CallbackQuery.from_dict(self.bot, {
            "id": "synthetic-callback", "message": self.message.raw,
        })
        for target in (self.message, callback):
            for bad in (False, [], "synthetic-private-markup"):
                edits = (
                    lambda: target.edit_text("متن", reply_markup=bad),
                    lambda: target.edit_caption("زیرنویس", reply_markup=bad),
                    lambda: target.edit_reply_markup(bad),
                )
                for edit in edits:
                    with self.assertRaisesRegex(TypeError, "^reply_markup must be") as caught:
                        await edit()
                    self.assertNotIn("synthetic-private-markup", str(caught.exception))
        self.assertEqual(self.calls, [])
        self.assertEqual(self.message.raw["reply_markup"], keyboard("old"))

    async def test_bad_unicode_in_nested_markup_does_not_expose_request_or_change_cache(self):
        callback = bt.CallbackQuery.from_dict(self.bot, {
            "id": "synthetic-callback", "message": self.message.raw,
        })
        for malformed in (
            keyboard("private-markup\ud800"),
            {"inline_keyboard": [[{"private-key\ud800": "value"}]]},
        ):
            for target in (self.message, callback):
                with self.assertRaisesRegex(ValueError, "^reply_markup must be valid UTF-8") as caught:
                    await target.edit_text("private-message", reply_markup=malformed)
                self.assertIs(type(caught.exception), ValueError)
                self.assertIsNone(caught.exception.__cause__)
                self.assertIsNone(caught.exception.__context__)
                self.assertNotIn("private-", str(caught.exception))
                self.assertEqual(self.message.raw["reply_markup"], keyboard("old"))
        self.assertEqual(self.calls, [])

    async def test_edit_result_for_wrong_target_cannot_change_cached_keyboard(self):
        for response in (
            {"message_id": 771}, {"message_id": True}, {"chat": {"id": 772}},
            {"chat": {"id": False}}, {"chat": "unexpected"},
        ):
            self.payload["result"] = response
            for method, edit in self.edits():
                before = len(self.calls)
                with self.assertRaisesRegex(bt.ResponseError, "does not match") as failed:
                    await edit()
                self.assertNotIn("77", str(failed.exception))
                self.assertEqual(len(self.calls), before + 1)
                self.assertEqual(self.calls[-1][0], method)
                self.assertEqual(self.message.raw["reply_markup"], keyboard("old"))

        self.payload["result"] = {"message_id": 10, "chat": {"id": 42}, "extra": "kept"}
        self.assertEqual(await self.message.edit_reply_markup(None), self.payload["result"])
        self.assertEqual(self.message.raw["reply_markup"], {"inline_keyboard": []})

    async def test_false_does_not_replace_or_remove_previous_keyboard(self):
        self.payload["result"] = False
        for method, run in self.edits():
            with self.subTest(method=method):
                self.assertIs(await run(), False)
                self.assertEqual(self.message.raw["reply_markup"], keyboard("old"))
        self.payload["result"] = True
        await self.message.edit_text("بعدی")
        self.assertEqual(self.calls[-1][1]["reply_markup"], keyboard("old"))

    async def test_partial_dict_and_true_work_with_existing_keep_and_remove(self):
        self.payload["result"] = {"synthetic_partial": {"retained": ["آ"]}}
        observed = await self.message.edit_caption("", reply_markup=keyboard("new"))
        self.assertEqual(observed, self.payload["result"])
        self.assertEqual(self.calls[-1], ("editMessageCaption", {
            "chat_id": 42, "message_id": 10, "caption": "", "reply_markup": keyboard("new"),
        }))

        self.payload["result"] = True
        self.assertIs(await self.message.edit_text("متن"), True)
        self.assertEqual(self.calls[-1][1]["reply_markup"], keyboard("new"))
        self.assertIs(await self.message.edit_reply_markup(None), True)
        self.assertEqual(self.calls[-1][1]["reply_markup"], {"inline_keyboard": []})
        self.assertEqual(self.message.raw["reply_markup"], {"inline_keyboard": []})
        self.assertIs(await self.message.edit_text("پس از حذف"), True)
        self.assertEqual(self.calls[-1][1]["reply_markup"], {"inline_keyboard": []})

    async def test_keep_without_existing_keyboard_does_not_add_parameter_or_cache(self):
        msg = bt.Message.from_dict(self.bot, {"message_id": 10, "chat": {"id": 42}})
        self.payload["result"] = {}
        self.assertEqual(await msg.edit_text("بدون منو"), {})
        self.assertEqual(self.calls, [("editMessageText", {
            "chat_id": 42, "message_id": 10, "text": "بدون منو",
        })])
        self.assertNotIn("reply_markup", msg.raw)

    async def test_nested_input_mutation_after_call_does_not_change_keep(self):
        requested = keyboard("submitted")
        await self.message.edit_reply_markup(requested)
        requested["inline_keyboard"][0][0]["callback_data"] = "different"
        requested["inline_keyboard"].append([{"text": "new", "callback_data": "extra"}])
        self.assertEqual(self.message.raw["reply_markup"], keyboard("submitted"))
        await self.message.edit_text("تازه")
        self.assertEqual([call[1]["reply_markup"] for call in self.calls], [
            keyboard("submitted"), keyboard("submitted"),
        ])

    async def test_input_mutated_while_request_pending_does_not_change_cached_submission(self):
        requested = keyboard("original")
        entered, release = asyncio.Event(), asyncio.Event()

        async def wait_for_release():
            entered.set()
            await release.wait()

        self.before_return = wait_for_release
        task = asyncio.create_task(self.message.edit_text("متن", reply_markup=requested))
        try:
            await asyncio.wait_for(entered.wait(), timeout=5)
            self.assertEqual(self.calls[-1][1]["reply_markup"], keyboard("original"))
            self.assertEqual(self.message.raw["reply_markup"], keyboard("old"))
            requested["inline_keyboard"][0][0]["callback_data"] = "changed in flight"
        finally:
            release.set()
            await asyncio.wait_for(task, timeout=5)

        self.assertEqual(self.message.raw["reply_markup"], keyboard("original"))
        await self.message.edit_caption("زیرنویس بعدی")
        self.assertEqual(self.calls[-1][1]["reply_markup"], keyboard("original"))

    async def test_raw_call_and_api_error_are_unchanged(self):
        self.payload["result"] = ["untyped legacy"]
        self.assertEqual(await self.bot.call("editMessageText", chat_id=42, message_id=10, text="خام"),
                         ["untyped legacy"])
        self.status = 400
        self.payload = {"ok": False, "error_code": 400, "description": "Synthetic rejection"}
        with self.assertRaises(bt.APIError) as caught:
            await self.message.edit_reply_markup(None)
        self.assertEqual(caught.exception.error_code, 400)
        self.assertEqual(self.message.raw["reply_markup"], keyboard("old"))
        self.assertEqual(len(self.calls), 2)
