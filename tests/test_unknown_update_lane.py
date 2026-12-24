"""Deferred offline experiment: opt-in handler for accepted unknown updates."""
import unittest
from unittest.mock import AsyncMock

import httpx

import batoon as bt


MSG = {"message_id": 41, "chat": {"id": 82}, "text": "synthetic"}
CHECKOUT = {"id": "SYNTHETIC-Q", "from": {"id": 82}, "currency": "IRR",
            "total_amount": 12, "invoice_payload": "SYNTHETIC-ORDER"}
UNKNOWN = {"update_id": 17, "opaque_future": {"payload": "SYNTHETIC-OPAQUE"}}


class UnknownUpdateLaneTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.bot = AsyncMock(spec=bt.Bot)
        self.app = bt.App(self.bot)

    async def test_default_noop_and_optin_builtin_unknown_variants(self):
        await self.app.dispatch(UNKNOWN)
        seen = []

        @self.app.on_unknown_update
        async def unknown(update):
            seen.append(update)

        payloads = (
            UNKNOWN,
            {"update_id": 0},
            {"update_id": 1, "message": None, "edited_message": None,
             "callback_query": None, "pre_checkout_query": None},
            {"update_id": 2, "channel_post": {"unknown": "opaque"}},
        )
        for payload in payloads:
            await self.app.dispatch(payload)
        typed = bt.Update(7, None, {})
        await self.app.dispatch(typed)
        typed_with_id = bt.Update(8, None, {"update_id": 8, "future": None})
        await self.app.dispatch(typed_with_id)
        self.assertEqual([update.update_id for update in seen], [17, 0, 1, 2, 7, 8])
        self.assertIs(seen[0].raw, UNKNOWN)
        self.assertIs(seen[-2], typed)
        self.assertIs(seen[-1], typed_with_id)
        self.assertTrue(all(update.kind == "unknown" for update in seen))
        self.assertTrue(all(update.message is None and update.callback_query is None for update in seen))
        self.assertNotIn("SYNTHETIC-OPAQUE", repr(seen[0]))
        self.assertEqual(self.bot.mock_calls, [])

    async def test_known_lanes_never_fall_into_unknown_even_without_handler(self):
        unknown = AsyncMock()
        self.app.on_unknown_update(unknown)
        for fields in (
            {"message": MSG}, {"edited_message": MSG},
            {"callback_query": {"id": "SYNTHETIC-ID", "data": "unregistered"}},
            {"pre_checkout_query": CHECKOUT},
            {"message": MSG, "channel_post": {}},
        ):
            await self.app.dispatch({"update_id": 17, **fields})
        unknown.assert_not_called()
        normal, edited, callback, checkout = (AsyncMock() for _ in range(4))
        for register, handler in zip(
            (self.app.on_message, self.app.on_edited_message,
             self.app.on_callback, self.app.on_pre_checkout_query),
            (normal, edited, callback, checkout),
        ):
            register(handler)
        for fields in (
            {"message": MSG}, {"edited_message": MSG},
            {"callback_query": {"id": "SYNTHETIC-ID"}},
            {"pre_checkout_query": CHECKOUT},
        ):
            await self.app.dispatch({"update_id": 18, **fields})
        for handler in (normal, edited, callback, checkout):
            handler.assert_awaited_once()
        unknown.assert_not_called()
        self.assertEqual(self.bot.mock_calls, [])

    async def test_invalid_raw_and_legacy_raw_only_known_lane_remain_excluded(self):
        unknown = AsyncMock()
        self.app.on_unknown_update(unknown)
        for raw in (
            {}, {"update_id": False}, {"update_id": 17, "message": {}},
            {"update_id": 17, "edited_message": {}},
            {"update_id": 17, "callback_query": {"id": ""}},
            {"update_id": 17, "pre_checkout_query": {}},
            {"update_id": 17, "message": MSG, "callback_query": {"id": "x"}},
        ):
            with self.assertRaises(ValueError):
                await self.app.dispatch(raw)
        for raw in (
            {"edited_message": {"message_id": 1}},
            {"edited_message": MSG}, {"message": MSG}, {"callback_query": {"id": "x"}},
        ):
            omitted = bt.Update(17, None, raw)
            self.assertEqual(omitted.kind, "invalid")
            # Deliberately preserve the established manual raw-only no-op.
            await self.app.dispatch(omitted)
        unknown.assert_not_called()
        self.assertEqual(self.bot.mock_calls, [])

    async def test_typed_raw_id_mismatch_and_custom_objects_keep_noop(self):
        unknown = AsyncMock()
        self.app.on_unknown_update(unknown)
        for invalid in (None, True, 17.0, "17", 18, -1):
            typed = bt.Update(17, None, {"update_id": invalid})
            self.assertEqual(typed.kind, "unknown")
            await self.app.dispatch(typed)

        class CustomUpdate(bt.Update):
            @property
            def kind(self):
                return "unknown"

        class CustomDict(dict):
            pass

        await self.app.dispatch(CustomUpdate(17, None, {"edited_message": {}}))
        await self.app.dispatch(CustomUpdate(17, None, {}))
        await self.app.dispatch(bt.Update(17, None, CustomDict()))
        await self.app.dispatch(CustomDict(update_id=17))
        unknown.assert_not_called()
        # Known typed lanes retain their existing contract, including raw ID
        # omission/mismatch. This new guard applies only to unknown.
        normal = AsyncMock()
        self.app.on_message(normal)
        await self.app.dispatch(bt.Update(17, bt.Message.from_dict(self.bot, MSG), {"update_id": "wrong"}))
        normal.assert_awaited_once()
        self.assertEqual(self.bot.mock_calls, [])

    async def test_registration_signatures_and_duplicate_reject_without_replacement(self):
        async def invalid(update, required):
            self.fail("invalid handler")

        async def generator(update):
            yield update

        for bad in (invalid, generator, bt.filters.text, bt.filters.chat_id, None):
            with self.assertRaises(TypeError):
                self.app.on_unknown_update(bad)
        self.assertFalse(self.app.route_summary().unknown_update_handler)
        first = AsyncMock()
        decorator = self.app.on_unknown_update()
        self.assertIs(decorator(first), first)
        with self.assertRaisesRegex(ValueError, "Duplicate on_unknown_update handler"):
            self.app.on_unknown_update(AsyncMock())
        await self.app.dispatch(UNKNOWN)
        first.assert_awaited_once()

    async def test_composition_conflict_and_optional_manifest_metadata(self):
        initial_manifest = self.app.describe_routes()
        initial_summary = self.app.route_summary()
        self.assertNotIn("unknown_update", initial_manifest.to_dict())
        self.assertNotIn("unknown_update_handler", initial_summary.to_dict())
        self.assertEqual(initial_summary.route_count, 0)
        child = bt.Router()
        handler = AsyncMock()
        child.on_unknown_update(handler)
        self.app.include_router(child)
        summary = self.app.route_summary()
        manifest = self.app.describe_routes()
        self.assertTrue(summary.unknown_update_handler)
        self.assertTrue(manifest.unknown_update_registered)
        self.assertEqual(summary.route_count, 1)
        self.assertEqual(manifest.to_dict()["unknown_update"], {"has_handler": True})
        self.assertTrue(summary.to_dict()["unknown_update_handler"])
        self.assertNotIn("unknown_update", initial_manifest.to_dict())
        self.assertNotIn("unknown_update_handler", initial_summary.to_dict())
        self.assertNotIn("unknown_update_handler", summary.__match_args__)
        self.assertNotIn("unknown_update_registered", manifest.__match_args__)
        conflict = bt.Router()
        conflict.on_unknown_update(AsyncMock())
        conflict.command("would-copy")(AsyncMock())
        self.assertEqual(self.app.include_conflicts(conflict)[0].kind, "on_unknown_update")
        with self.assertRaisesRegex(ValueError, "Duplicate on_unknown_update handler"):
            self.app.include_router(conflict)
        self.assertEqual(self.app.describe_routes(), manifest)
        with self.assertRaisesRegex(ValueError, "Duplicate on_unknown_update handler"):
            bt.Router.compose(child, conflict)
        self.assertEqual(child.route_summary().route_count, 1)
        await self.app.dispatch(UNKNOWN)
        handler.assert_awaited_once()

    async def test_polling_success_and_handler_failure_use_existing_offset_contract(self):
        for fail in (False, True):
            calls = []
            error = LookupError("synthetic original handler error")

            def transport(request):
                name = request.url.path.rsplit("/", 1)[-1]
                calls.append(name)
                if name == "getWebhookInfo":
                    result = {"url": ""}
                elif name == "getMe":
                    result = {}
                elif calls.count("getUpdates") == 1:
                    result = [UNKNOWN]
                else:
                    return httpx.Response(400, json={"ok": False, "description": "synthetic stop"})
                return httpx.Response(200, json={"ok": True, "result": result})

            async with httpx.AsyncClient(transport=httpx.MockTransport(transport), trust_env=False) as http:
                app = bt.App(bt.Bot("TEST", http_client=http))
                handler, reporter, store = AsyncMock(), AsyncMock(), AsyncMock(spec=bt.OffsetStore)
                store.load.return_value = 17
                if fail:
                    handler.side_effect = error
                app.on_unknown_update(handler)
                with self.assertRaises(LookupError if fail else bt.APIError) as caught:
                    await app.start(offset_store=store, on_error=reporter)
                handler.assert_awaited_once()
                self.assertEqual(handler.await_args.args[0].kind, "unknown")
                if fail:
                    self.assertIs(caught.exception, error)
                    reporter.assert_awaited_once_with(17, error)
                    store.save.assert_not_called()
                    self.assertEqual(calls, ["getWebhookInfo", "getMe", "getUpdates"])
                else:
                    reporter.assert_not_called()
                    store.save.assert_awaited_once_with(18)
                    self.assertEqual(calls, ["getWebhookInfo", "getMe", "getUpdates", "getUpdates"])


    async def test_old_router_without_new_private_slot_keeps_default_noop(self):
        router = bt.Router()
        del router._unknown_update
        app = bt.App(self.bot, router=router)
        await app.dispatch(UNKNOWN)
        self.assertFalse(app.route_summary().unknown_update_handler)
        self.assertFalse(app.describe_routes().unknown_update_registered)
        child = bt.Router()
        del child._unknown_update
        self.assertEqual(router.include_conflicts(child), ())
        router.include_router(child)
        handler = AsyncMock()
        app.on_unknown_update(handler)
        await app.dispatch(UNKNOWN)
        handler.assert_awaited_once()


if __name__ == "__main__":
    unittest.main()
