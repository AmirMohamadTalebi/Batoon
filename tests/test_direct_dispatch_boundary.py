"""Raw single-update boundaries using local handlers and fake Bale responses only."""
import unittest
from unittest.mock import AsyncMock

import httpx
import batoon as bt


MSG = {"message_id": 2, "chat": {"id": 3}, "text": "synthetic"}


class DirectDispatchBoundaryTests(unittest.IsolatedAsyncioTestCase):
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
            {"update_id": 1, "callback_query": {"id":"q","data":{"PRIVATE-MARKER":0}}},
            {"update_id": 1, "pre_checkout_query": {}},
        ]
        for raw in bad:
            for dispatch in (app.dispatch, lambda item: app.router.dispatch(app.bot, item)):
                with self.subTest(fields=tuple(raw)), self.assertRaises(ValueError) as ctx:
                    await dispatch(raw)
                self.assertNotIn("PRIVATE-MARKER", str(ctx.exception))
            def fake(request):
                return httpx.Response(200,json={"ok":True,"result":[raw]})
            async with httpx.AsyncClient(transport=httpx.MockTransport(fake)) as http:
                with self.assertRaises(bt.ResponseError):
                    await bt.Bot("TEST",http_client=http).get_updates()
        for h in handlers:
            h.assert_not_awaited()
        self.assertFalse(app.bot.mock_calls)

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
