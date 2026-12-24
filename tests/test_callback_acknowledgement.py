"""Deferred offline single-attempt callback acknowledgement fixtures."""
import asyncio
import copy
from dataclasses import replace
import pickle
import unittest
from unittest.mock import patch

import batoon as bt


_MARKER = "synthetic-private-callback"


class CallbackAcknowledgementTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.bot = bt.Bot("synthetic-private-token")
        self.addAsyncCleanup(self.bot.aclose)
        self.callback = bt.CallbackQuery.from_dict(self.bot, {"id": _MARKER, "data": "private-choice"})

    async def test_one_shared_attempt_pending_and_terminal(self):
        tracker = bt.CallbackAcknowledgement(self.callback)
        entered, resume = asyncio.Event(), asyncio.Event()

        async def answer(method, **params):
            self.assertEqual(tracker.phase, "attempting")
            self.assertEqual(method, "answerCallbackQuery")
            self.assertEqual(params, {"callback_query_id": _MARKER, "text": "آماده", "show_alert": True})
            entered.set()
            await resume.wait()
            return True

        with patch.object(self.bot, "call", side_effect=answer) as call:
            self.assertEqual(tracker.phase, "idle")
            call.assert_not_awaited()
            pending = asyncio.create_task(tracker.answer("آماده", show_alert=True))
            try:
                await asyncio.wait_for(entered.wait(), 3)
                self.assertEqual(tracker.phase, "attempting")
                with self.assertRaises(RuntimeError) as caught:
                    await tracker.answer()
                self.assertNotIn(_MARKER, str(caught.exception))
            finally:
                resume.set()
            self.assertIs(await pending, True)
            self.assertEqual(tracker.phase, "returned_true")
            with self.assertRaises(RuntimeError):
                await tracker.answer()
            call.assert_awaited_once()

    async def test_invalid_args_do_not_consume_and_false_does(self):
        tracker = bt.CallbackAcknowledgement(self.callback)
        with patch.object(self.bot, "call", return_value=False) as call:
            for text, alert in ((1, False), ("\ud800", False), (None, 1)):
                with self.assertRaises((TypeError, ValueError)):
                    await tracker.answer(text, show_alert=alert)
                self.assertEqual(tracker.phase, "idle")
            call.assert_not_awaited()
            self.assertIs(await tracker.answer(""), False)
            self.assertEqual(tracker.phase, "returned_false")
            with self.assertRaises(RuntimeError):
                await tracker.answer("second")
            call.assert_awaited_once_with("answerCallbackQuery", callback_query_id=_MARKER, text="")

    async def test_escaping_errors_and_bad_result_consume_attempt(self):
        error = bt.NetworkError("synthetic network problem")
        tracker = bt.CallbackAcknowledgement(self.callback)
        with patch.object(self.bot, "call", side_effect=error) as call:
            with self.assertRaises(bt.NetworkError) as caught:
                await tracker.answer()
            self.assertIs(caught.exception, error)
            self.assertEqual(tracker.phase, "uncertain")
            with self.assertRaises(RuntimeError):
                await tracker.answer()
            call.assert_awaited_once()
        tracker = bt.CallbackAcknowledgement(self.callback)
        with patch.object(self.bot, "call", return_value={"private": _MARKER}) as call:
            with self.assertRaises(bt.ResponseError) as caught:
                await tracker.answer()
            self.assertNotIn(_MARKER, str(caught.exception))
            self.assertEqual(tracker.phase, "uncertain")
            with self.assertRaises(RuntimeError):
                await tracker.answer()
            call.assert_awaited_once()

    async def test_cancellation_after_reservation_is_uncertain(self):
        tracker = bt.CallbackAcknowledgement(self.callback)
        entered = asyncio.Event()
        resume = asyncio.Event()

        async def answer(*args, **kwargs):
            entered.set()
            await resume.wait()
            return True

        with patch.object(self.bot, "call", side_effect=answer) as call:
            pending = asyncio.create_task(tracker.answer())
            try:
                await asyncio.wait_for(entered.wait(), 3)
                pending.cancel()
                with self.assertRaises(asyncio.CancelledError):
                    await pending
            finally:
                if not pending.done():
                    pending.cancel()
                    try:
                        await pending
                    except asyncio.CancelledError:
                        pass
            self.assertEqual(tracker.phase, "uncertain")
            with self.assertRaises(RuntimeError):
                await tracker.answer()
            call.assert_awaited_once()

    async def test_ordinary_answer_and_other_trackers_remain_independent(self):
        one = bt.CallbackAcknowledgement(self.callback)
        two = bt.CallbackAcknowledgement(self.callback)
        with patch.object(self.bot, "call", return_value=True) as call:
            self.assertTrue(await one.answer())
            self.assertEqual(two.phase, "idle")
            self.assertTrue(await self.callback.answer())
            self.assertTrue(await self.callback.answer(""))
            self.assertTrue(await two.answer())
            self.assertEqual(call.await_count, 4)
            self.assertEqual(two.phase, "returned_true")

    async def test_capture_consistency_and_lifecycle_redaction(self):
        tracker = bt.CallbackAcknowledgement(self.callback)
        self.assertNotIn(_MARKER, repr(tracker))
        self.assertNotIn("synthetic-private-token", repr(tracker))
        self.assertNotIn("private-choice", repr(tracker))
        with patch.object(self.bot, "call", return_value=True) as call:
            for callback in (
                replace(self.callback, id=" "), replace(self.callback, id=True),
                replace(self.callback, id="\ud800"),
                replace(self.callback, raw={"id": "different"}),
                replace(self.callback, raw={"id": True}),
                replace(self.callback, raw=None),
                replace(self.callback, _bot=object()), object(),
            ):
                with self.assertRaises((ValueError, TypeError)) as caught:
                    bt.CallbackAcknowledgement(callback)
                self.assertNotIn(_MARKER, str(caught.exception))
            partial = bt.CallbackAcknowledgement(replace(self.callback, raw={}))
            self.assertEqual(partial.phase, "idle")
            call.assert_not_awaited()
            self.assertTrue(await tracker.answer())
            for operation in (lambda: copy.copy(tracker), lambda: copy.deepcopy(tracker),
                              lambda: pickle.dumps(tracker), lambda: tracker.__init__(self.callback),
                              lambda: tracker.__setstate__([])):
                with self.assertRaises(TypeError) as caught:
                    operation()
                self.assertNotIn(_MARKER, str(caught.exception))
            self.assertEqual(tracker.phase, "returned_true")
            with self.assertRaises(RuntimeError):
                await tracker.answer()
            call.assert_awaited_once()
