"""Synthetic routing only; none of these handlers sends a financial decision."""
import unittest
from functools import partial
from unittest.mock import AsyncMock

import batoon as bt


def precheckout(update_id=17):
    return {"update_id": update_id, "pre_checkout_query": {"id": "SYNTHETIC-Q", "from": {"id": 8},
            "currency": "IRR", "total_amount": 100, "invoice_payload": "SYNTHETIC-ORDER"}}


class PreCheckoutRoutingTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.bot = AsyncMock(spec=bt.Bot)
        self.app = bt.App(self.bot)

    async def test_opt_in_separate_lane_no_implicit_answer(self):
        normal, edited, cb = AsyncMock(), AsyncMock(), AsyncMock()
        self.app.on_message(normal)
        self.app.on_edited_message(edited)
        self.app.on_callback(cb)
        self.app.command("start")(normal)
        await self.app.dispatch(precheckout())
        seen = []
        @self.app.on_pre_checkout_query
        async def receive(q):
            seen.append((q.bot is self.bot, q.update_id, q.id, q.total_amount))
        await self.app.dispatch(precheckout(0))
        await self.app.router.dispatch(self.bot, bt.Update.from_dict(self.bot, precheckout(4)))
        self.assertEqual(seen, [(True, 0, "SYNTHETIC-Q", 100), (True, 4, "SYNTHETIC-Q", 100)])
        for handler in (normal, edited, cb):
            handler.assert_not_awaited()
        self.assertFalse(self.bot.mock_calls)
        await self.app.dispatch({"update_id": 18, "message": {"message_id": 7, "chat": {"id": 7}}})
        normal.assert_awaited_once()
        self.assertEqual(len(seen), 2)

    async def test_typed_owner_required_and_legacy_constructors_still_inspectable(self):
        handler = AsyncMock()
        self.app.on_pre_checkout_query(handler)
        other = AsyncMock(spec=bt.Bot)
        wrong = bt.Update.from_dict(other, precheckout())
        manual = bt.Update(17, None, precheckout(), None)
        self.assertEqual(manual.pre_checkout_query.invoice_payload, "SYNTHETIC-ORDER")
        self.assertIsNone(manual.pre_checkout_query.bot)
        self.assertEqual(bt.Update.__match_args__, ("update_id", "message", "raw", "callback_query"))
        q = bt.PreCheckoutQuery("manual", bt.User(9), "IRR", 1, "private")
        self.assertIsNone(q.update_id)
        self.assertIsNone(q.bot)
        for event in (manual, wrong):
            with self.assertRaises(ValueError):
                await self.app.dispatch(event)
        handler.assert_not_awaited()
        self.assertFalse(self.bot.mock_calls)
        self.assertFalse(other.mock_calls)

    async def test_invalid_or_ambiguous_precheckout_fails_before_other_handlers(self):
        handlers = [AsyncMock() for _ in range(4)]
        for register, handler in zip((self.app.on_pre_checkout_query, self.app.on_message,
                                      self.app.on_edited_message, self.app.on_callback), handlers):
            register(handler)
        raw_message = {"message_id": 1, "chat": {"id": 42}}
        for extra in ({"message": raw_message}, {"edited_message": raw_message},
                      {"callback_query": {"id": "x"}}, {"pre_checkout_query": {}},
                      {"pre_checkout_query": "bad"}, {"update_id": False}):
            with self.subTest(keys=list(extra)), self.assertRaises(ValueError):
                await self.app.dispatch({**precheckout(), **extra})
        for handler in handlers:
            handler.assert_not_awaited()
        self.assertFalse(self.bot.mock_calls)

    async def test_malformed_wire_identifier_rejected_at_every_dispatch_boundary(self):
        handler = AsyncMock()
        self.app.on_pre_checkout_query(handler)
        for bad_id in ("", " \t", "PRIVATE-MARKER\ud800", "PRIVATE-MARKER\udfff"):
            raw = precheckout()
            raw["pre_checkout_query"]["id"] = bad_id
            # Passive inspection still preserves provider data; routing is stricter.
            typed = bt.Update.from_dict(self.bot, raw)
            self.assertEqual(typed.pre_checkout_query.id, bad_id)
            self.assertEqual(typed.kind, "invalid")
            for validate in (self.app.validate_update_payload, self.app.parse_update):
                with self.assertRaisesRegex(ValueError, "^Cannot parse an invalid pre-checkout query") as caught:
                    validate(raw)
                self.assertNotIn("PRIVATE-MARKER", str(caught.exception))
                self.assertIsNone(caught.exception.__context__)
            for update, error in ((raw, "^Cannot dispatch an invalid pre-checkout query"),
                                  (typed, "^Malformed pre-checkout event")):
                with self.assertRaisesRegex(ValueError, error) as caught:
                    await self.app.dispatch(update)
                self.assertNotIn("PRIVATE-MARKER", str(caught.exception))
                self.assertIsNone(caught.exception.__context__)
        handler.assert_not_called()
        raw = precheckout()
        raw["pre_checkout_query"]["id"] = "شناسه-آزمایشی-😀"
        self.assertEqual(self.app.validate_update_payload(raw), 17)
        parsed = self.app.parse_update(raw)
        self.assertEqual(parsed.kind, "pre_checkout_query")
        await self.app.dispatch(parsed)
        handler.assert_awaited_once()
        self.assertEqual(handler.await_args.args[0].id, raw["pre_checkout_query"]["id"])
        self.assertFalse(self.bot.mock_calls)

    async def test_invalid_precheckout_identifier_rejects_complete_polled_batch(self):
        import json
        import httpx

        valid = {"update_id": 17, "message": {"message_id": 7, "chat": {"id": 8}, "text": "valid-prefix"}}
        bad = precheckout(18)
        bad["pre_checkout_query"]["id"] = "PRIVATE-MARKER\ud800"
        calls = []

        def fake(request):
            method = request.url.path.rsplit("/", 1)[-1]
            calls.append(method)
            if len(calls) > 4:
                self.fail("Invalid batch must not retry")
            result = [valid, bad] if method == "getUpdates" else {"url": ""} if method == "getWebhookInfo" else {}
            # Escaped malformed Unicode reaches the JSON decoder without a
            # local fixture encoder attempting to emit an invalid UTF-8 scalar.
            return httpx.Response(200, content=json.dumps(
                {"ok": True, "result": result}, ensure_ascii=True,
            ).encode("ascii"))

        async with httpx.AsyncClient(transport=httpx.MockTransport(fake)) as http:
            app = bt.App(bt.Bot("TEST", http_client=http))
            normal, checkout, hook = AsyncMock(), AsyncMock(), AsyncMock()
            store = AsyncMock(spec=bt.OffsetStore)
            store.load.return_value = 17
            app.on_message(normal)
            app.on_pre_checkout_query(checkout)
            with self.assertRaisesRegex(bt.ResponseError, "invalid pre-checkout query") as caught:
                await app.bot.get_updates()
            self.assertNotIn("PRIVATE-MARKER", str(caught.exception))
            self.assertIsNone(caught.exception.__context__)
            with self.assertRaisesRegex(bt.ResponseError, "invalid pre-checkout query") as caught:
                await app.start(offset_store=store, on_error=hook)
            self.assertNotIn("PRIVATE-MARKER", str(caught.exception))
            self.assertIsNone(caught.exception.__context__)
            self.assertEqual(calls, ["getUpdates", "getWebhookInfo", "getMe", "getUpdates"])
            for handler in (normal, checkout, hook, store.save):
                handler.assert_not_called()

    async def test_invalid_signature_is_rejected_before_registration(self):
        async def missing():
            pass

        async def needs_order(query, *, order):
            pass

        for handler in (missing, needs_order):
            with self.assertRaisesRegex(TypeError, r"^on_pre_checkout_query handler must accept \(query\)"):
                self.app.on_pre_checkout_query(handler)

        for handler in (bt.filters.text, bt.filters.chat_type, partial(bt.filters.regex, "x")):
            with self.assertRaisesRegex(TypeError, "does not accept message filters"):
                self.app.on_pre_checkout_query(handler)
            self.assertFalse(self.app.route_summary().pre_checkout_handler)

        seen = AsyncMock()

        class Receiver:
            async def receive(self, query, /, *, audit=False):
                await seen(query.update_id, audit)

        self.app.on_pre_checkout_query(Receiver().receive)
        await self.app.dispatch(precheckout())
        seen.assert_awaited_once_with(17, False)
        self.assertFalse(self.bot.mock_calls)

    async def test_empty_parentheses_does_not_claim_precheckout_slot_until_applied(self):
        first = self.app.on_pre_checkout_query()
        second = self.app.router.on_pre_checkout_query()
        self.assertFalse(self.app.route_summary().pre_checkout_handler)
        with self.assertRaises(TypeError):
            first(bt.filters.text)
        self.assertFalse(self.app.route_summary().pre_checkout_handler)
        handler, duplicate = AsyncMock(), AsyncMock()
        self.assertIs(first(handler), handler)
        self.assertTrue(self.app.route_summary().pre_checkout_handler)
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            second(duplicate)
        with self.assertRaises(TypeError):
            self.app.on_pre_checkout_query(None)
        await self.app.dispatch(precheckout())
        handler.assert_awaited_once()
        duplicate.assert_not_awaited()
        self.assertFalse(self.bot.mock_calls)

    async def test_duplicate_handler_and_include_fail_atomically(self):
        first, second, orphan_cmd = AsyncMock(), AsyncMock(), AsyncMock()
        section = bt.Router()
        self.assertIs(section.on_pre_checkout_query(first), first)
        self.app.include_router(section)
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            self.app.on_pre_checkout_query(second)
        other = bt.Router()
        other.command("orphan")(orphan_cmd)
        other.on_pre_checkout_query(second)
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            self.app.include_router(other)
        await self.app.dispatch({"update_id": 9, "message": {"message_id": 1, "chat": {"id": 2}, "text": "/orphan"}})
        await self.app.dispatch(precheckout())
        orphan_cmd.assert_not_awaited()
        first.assert_awaited_once()
        second.assert_not_awaited()
        self.assertFalse(self.bot.mock_calls)

    async def test_polling_propagates_handler_error_without_ack_or_financial_call(self):
        error = RuntimeError("handler stopped")
        handler = AsyncMock(side_effect=error)
        self.app.on_pre_checkout_query(handler)
        self.bot.call.side_effect = [{"url": ""}, [precheckout()]]
        self.bot.get_me.return_value = {"username": "synthetic"}
        store = AsyncMock(spec=bt.OffsetStore)
        store.load.return_value = 17
        with self.assertRaises(RuntimeError) as caught:
            await bt.start_polling(self.bot, self.app.router, offset_store=store)
        self.assertIs(caught.exception, error)
        store.save.assert_not_awaited()
        self.assertEqual([c.args[0] for c in self.bot.call.await_args_list], ["getWebhookInfo", "getUpdates"])
        self.bot.answer_pre_checkout_query.assert_not_awaited()
