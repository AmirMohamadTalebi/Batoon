"""Raw single-update boundaries using local handlers and fake Bale responses only."""
import json
import unittest
from unittest.mock import AsyncMock, Mock, patch

import httpx
import batoon as bt


MSG = {"message_id": 2, "chat": {"id": 3}, "text": "synthetic"}


class DirectDispatchBoundaryTests(unittest.IsolatedAsyncioTestCase):
    async def test_validate_update_payload_returns_id_without_binding_or_dispatch(self):
        bot = AsyncMock(spec=bt.Bot)
        app = bt.App(bot)
        handler = AsyncMock()
        app.on_message(handler)
        with patch.object(bt.Update, "from_dict", side_effect=AssertionError("Must not bind an Update")):
            self.assertEqual(app.validate_update_payload({"update_id": 0, "message": MSG}), 0)
            self.assertEqual(app.validate_update_payload({"update_id": 4, "future": {"x": 1}}), 4)
            for raw in ({}, {"update_id": False}, {"update_id": -1},
                        {"update_id": 1, "message": MSG, "edited_message": MSG},
                        {"update_id": 1, "callback_query": {"id": "q", "data": {"private": 1}}}):
                with self.assertRaisesRegex(ValueError, "Cannot parse") as caught:
                    app.validate_update_payload(raw)
                self.assertNotIn("private", str(caught.exception))
        handler.assert_not_awaited()
        self.assertFalse(bot.mock_calls)

    async def test_parse_update_binds_valid_models_without_dispatch_and_rejects_bad_shapes(self):
        bot = AsyncMock(spec=bt.Bot)
        app = bt.App(bot)
        handlers = [AsyncMock() for _ in range(4)]
        for register, handler in zip((app.on_message, app.on_edited_message,
                                      app.on_callback, app.on_pre_checkout_query), handlers):
            register(handler)
        predicate = Mock()
        async def filtered(message):
            self.fail("Parsing must not route a message.")
        # A regular filter predicate is deliberately never called by parse.
        def condition(message):
            predicate(message)
            return False
        app.on_message(bt.filters.MessageFilter(condition))(filtered)

        valid_cases = (
            ({"update_id": 0, "message": MSG, "future": {"marker": 1}}, "message"),
            ({"update_id": 1, "edited_message": MSG}, "edited_message"),
            ({"update_id": 2, "callback_query": {"id": "q", "data": "sample"}}, "callback_query"),
            ({"update_id": 3, "pre_checkout_query": {"id": "q", "from": {"id": 9},
              "currency": "IRR", "total_amount": 1, "invoice_payload": "synthetic"}}, "pre_checkout_query"),
            ({"update_id": 4, "message": None, "future": {"marker": 1}}, "unknown"),
        )
        parsed = []
        for raw, kind in valid_cases:
            event = app.parse_update(raw)
            self.assertIsInstance(event, bt.Update)
            self.assertIs(event.raw, raw)
            self.assertEqual(event.update_id, raw["update_id"])
            self.assertEqual(event.kind, kind)
            parsed.append(event)

        for raw in ([], {}, {"update_id": False}, {"update_id": -1},
                    {"update_id": 5, "message": {}}, {"update_id": 5, "edited_message": {}},
                    {"update_id": 5, "message": {**MSG, "text": {"PRIVATE-MARKER": 1}}},
                    {"update_id": 5, "callback_query": {}},
                    {"update_id": 5, "callback_query": {"id": "q", "data": []}},
                    {"update_id": 5, "callback_query": {"id": "", "data": "sample"}},
                    {"update_id": 5, "callback_query": {"id": " \t", "data": "sample"}},
                    {"update_id": 5, "callback_query": {"id": "PRIVATE-MARKER\ud800", "data": "sample"}},
                    {"update_id": 5, "pre_checkout_query": {}},
                    {"update_id": 5, "message": MSG, "callback_query": {"id": "q"}}):
            with self.assertRaisesRegex(ValueError, "^Cannot parse") as caught:
                app.parse_update(raw)
            self.assertNotIn("PRIVATE-MARKER", str(caught.exception))

        predicate.assert_not_called()
        for handler in handlers:
            handler.assert_not_awaited()
        self.assertFalse(bot.mock_calls)
        self.assertIs(parsed[0].message._bot, bot)
        self.assertEqual(parsed[0].message.update_id, 0)
        self.assertIs(parsed[2].callback_query._bot, bot)
        self.assertIs(parsed[3].pre_checkout_query.bot, bot)
        # Unknown lane is a compatible no-op, not an invalid event.
        await app.dispatch(parsed[4])
        for handler in handlers:
            handler.assert_not_awaited()

    async def test_raw_bad_ids_and_known_fields_fail_before_all_handlers_just_like_polling(self):
        app = bt.App(AsyncMock(spec=bt.Bot))
        handlers = [AsyncMock() for _ in range(4)]
        for register, h in zip((app.on_message, app.on_edited_message, app.on_callback, app.on_pre_checkout_query), handlers):
            register(h)
        bad = [
            {"message": MSG}, *[{"update_id": x, "message": MSG} for x in (False, None, -1, "7", 1.0)],
            {"update_id": 1, "message": {"chat": {"id":3}}},
            {"update_id": 1, "message": {"message_id":2,"chat":{}}},
            {"update_id": 1, "message": {**MSG,"text":{}}},
            {"update_id": 1, "edited_message": {}},
            {"update_id": 1, "callback_query": {"data": "sample"}},
            {"update_id": 1, "callback_query": {"id":4}},
            {"update_id": 1, "callback_query": {"id": "", "data": "sample"}},
            {"update_id": 1, "callback_query": {"id": " \t", "data": "sample"}},
            {"update_id": 1, "callback_query": {"id": "PRIVATE-MARKER\ud800", "data": "sample"}},
            {"update_id": 1, "callback_query": {"id":"q","data":{"PRIVATE-MARKER":0}}},
            {"update_id": 1, "pre_checkout_query": {}},
        ]
        for raw in bad:
            for dispatch in (app.dispatch, lambda item: app.router.dispatch(app.bot, item)):
                with self.subTest(fields=tuple(raw)), self.assertRaises(ValueError) as ctx:
                    await dispatch(raw)
                self.assertNotIn("PRIVATE-MARKER", str(ctx.exception))
            def fake(request):
                return httpx.Response(
                    200, content=json.dumps({"ok": True, "result": [raw]}, ensure_ascii=True).encode("ascii"),
                )
            async with httpx.AsyncClient(transport=httpx.MockTransport(fake)) as http:
                with self.assertRaises(bt.ResponseError):
                    await bt.Bot("TEST",http_client=http).get_updates()
        for h in handlers:
            h.assert_not_awaited()
        self.assertFalse(app.bot.mock_calls)

    async def test_typed_and_raw_callback_fields_rejected_before_dispatch(self):
        def no_http(_):
            self.fail("Inspecting a callback must not use HTTP.")

        async with httpx.AsyncClient(transport=httpx.MockTransport(no_http)) as client:
            app = bt.App(bt.Bot("synthetic-test-token", http_client=client))
            exact, group, fallback = AsyncMock(), AsyncMock(), AsyncMock()
            app.callback("topic:exact")(exact)
            app.callback_group("topic")(group)
            app.on_callback(fallback)
            cases = (
                ("private-id", []), ("private-id", {"private-field": 1}),
                ("private-id", 4), ("private-id", False),
                (7, "topic:exact"), ([], "topic:any"), (None, None),
                ("", "topic:exact"), (" \t", "topic:any"),
                ("private-id\ud800", "topic:exact"),
            )
            for callback_id, data in cases:
                raw = {"update_id": 17, "callback_query": {"id": callback_id, "data": data}}
                typed = bt.Update.from_dict(app.bot, raw)
                self.assertEqual(typed.kind, "invalid")
                for event in (raw, typed):
                    with self.assertRaises(ValueError) as ctx:
                        await app.dispatch(event)
                    self.assertEqual(str(ctx.exception), "Cannot dispatch an invalid callback query.")
                    self.assertIsNone(ctx.exception.__context__)
            exact.assert_not_awaited()
            group.assert_not_awaited()
            fallback.assert_not_awaited()

            # Manually constructed, correctly owned callbacks need no raw update, sender
            # or origin ID; inbound strings do not acquire outgoing button byte limits.
            for data, expected in (
                (None, fallback), ("", fallback), ("topic:exact", exact),
                ("topic:a:b", group), ("unmatched" * 12, fallback),
            ):
                callback = bt.CallbackQuery("", data, {}, app.bot)
                await app.dispatch(bt.Update(17, None, {}, callback))
                if expected is group:
                    group.assert_awaited_once_with(callback, "a:b")
                else:
                    expected.assert_awaited_once_with(callback)
                for handler in (exact, group, fallback):
                    self.assertEqual(handler.await_count, int(handler is expected))
                    handler.reset_mock()
                self.assertIsNone(callback.update_id)

    async def test_non_mapping_typed_callback_data_cannot_reach_handlers(self):
        bot = AsyncMock(spec=bt.Bot)
        app = bt.App(bot)
        exact, grouped, fallback = AsyncMock(), AsyncMock(), AsyncMock()
        app.callback("topic:exact")(exact)
        app.callback_group("topic")(grouped)
        app.on_callback(fallback)

        for raw in (None, ["synthetic-private-marker"], "synthetic-private-marker", False):
            for data in ("topic:exact", "topic:other", "unmatched"):
                callback = bt.CallbackQuery("", data, raw, bot)
                update = bt.Update(17, None, {}, callback)
                self.assertEqual(update.kind, "invalid")
                with self.assertRaisesRegex(ValueError, "invalid callback query") as caught:
                    await app.dispatch(update)
                self.assertNotIn("synthetic-private-marker", str(caught.exception))

        for handler in (exact, grouped, fallback):
            handler.assert_not_awaited()
        # Correctly shaped synthetic callbacks still need no raw update payload.
        callback = bt.CallbackQuery("", "topic:exact", {}, bot)
        update = bt.Update(18, None, {}, callback)
        self.assertEqual(update.kind, "callback_query")
        await app.dispatch(update)
        exact.assert_awaited_once_with(callback)
        self.assertFalse(bot.mock_calls)

    async def test_typed_id_checked_without_requiring_raw_id_or_rebinding_synthetic_message(self):
        bot, other = AsyncMock(spec=bt.Bot), AsyncMock(spec=bt.Bot)
        app = bt.App(bot)
        handler = AsyncMock()
        app.on_message(handler)
        detached = bt.Message.from_dict(bot, MSG)
        for value in (False,-1,1.5,None,"7"):
            with self.assertRaises(ValueError):
                await app.dispatch(bt.Update(value, detached, {}))
        handler.assert_not_awaited()
        await app.dispatch(bt.Update(0,detached,{},None))
        handler.assert_awaited_once_with(detached)
        self.assertIsNone(detached.update_id)
        with self.assertRaisesRegex(ValueError, "different Bot"):
            await app.dispatch(bt.Update(0,bt.Message.from_dict(other,MSG),{}))
        self.assertEqual(handler.await_count,1)

    async def test_typed_message_chat_id_checked_before_dispatch_not_during_inspection(self):
        bot = AsyncMock(spec=bt.Bot)
        app = bt.App(bot)
        normal, edited = AsyncMock(), AsyncMock()
        app.on_message(normal)
        app.on_edited_message(edited)

        for invalid in (True, 7.0, "not-a-chat-id", None):
            body = {**MSG, "chat": {"id": invalid}}
            typed = bt.Update.from_dict(bot, {"update_id": 4, "message": body})
            self.assertIs(typed.message.chat.id, invalid)
            # Also cover an edited Message explicitly constructed outside the raw decoder.
            for event in (typed, bt.Update(4, None, {}, edited_message=typed.message)):
                with self.assertRaisesRegex(ValueError, r"^Cannot dispatch a message with an invalid chat identifier\.$"):
                    await app.dispatch(event)
        normal.assert_not_awaited()
        edited.assert_not_awaited()
        for chat_id in (0, -9, 2**52):
            for invalid_user in (True, 7.0, "not-a-user-id"):
                body = {**MSG, "chat": {"id": chat_id}, "from": {"id": invalid_user}}
                msg = bt.Message.from_dict(bot, body)
                self.assertIsNone(msg.sender)
                await app.dispatch(bt.Update(6, msg, {}))
                await app.dispatch(bt.Update(6, None, {}, edited_message=msg))
                self.assertIs(normal.await_args.args[0], msg)
                self.assertIs(edited.await_args.args[0], msg)
        self.assertFalse(bot.mock_calls)

    async def test_unknown_only_valid_raw_and_typed_optional_edit_inspection_remain_supported(self):
        bot = AsyncMock(spec=bt.Bot)
        app = bt.App(bot)
        normal, edited = AsyncMock(),AsyncMock()
        app.on_message(normal); app.on_edited_message(edited)
        await app.dispatch({"update_id":0,"future":{"content":"anything"}})
        invalid_edit={"update_id":1,"edited_message":{"message_id":1}}
        with self.assertRaises(ValueError):
            await app.dispatch(invalid_edit)
        typed=bt.Update.from_dict(bot,invalid_edit)
        self.assertIs(typed.raw,invalid_edit)
        self.assertIsNone(typed.edited_message)
        await app.dispatch(typed)
        normal.assert_not_awaited();edited.assert_not_awaited()
        await app.dispatch({"update_id":0,"message":MSG,"future":{},"edited_message":None})
        self.assertEqual(normal.await_args.args[0].update_id,0)
        await app.dispatch({"update_id":8,"edited_message":MSG})
        self.assertEqual(edited.await_args.args[0].update_id,8)
