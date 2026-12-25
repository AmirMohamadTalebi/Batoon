"""Deferred offline coverage of opt-in access to unknown Telegram channel posts."""
from dataclasses import replace
import unittest

import httpx

import batoon as bt


def post(**extra):
    return {"message_id": 25, "chat": {"id": -10042, "type": "channel"},
            "date": 123, "text": "نمونه", **extra}


class TelegramChannelPostTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        def no_request(request):
            raise AssertionError("channel post inspection must not send requests")

        self.http = httpx.AsyncClient(transport=httpx.MockTransport(no_request), trust_env=False)
        self.addAsyncCleanup(self.http.aclose)
        self.telegram = bt.Bot("10:TG_SYNTHETIC", platform="telegram", http_client=self.http)
        self.app = bt.App(self.telegram)
        self.bale = bt.Bot("BALE_SYNTHETIC", http_client=self.http)

    async def test_real_unknown_handler_reads_fresh_and_edited_channel_posts(self):
        seen = []

        @self.app.on_unknown_update()
        async def unknown(update):
            self.assertEqual(update.kind, "unknown")
            self.assertIsNone(update.context())
            self.assertIsNone(update.message)
            self.assertIsNone(update.edited_message)
            for edited in (False, True):
                msg = update.telegram_channel_post(edited=edited)
                if msg is not None:
                    self.assertIs(type(msg), bt.Message)
                    self.assertIs(msg._bot, self.telegram)
                    self.assertEqual((msg.message_id, msg.chat.id, msg.chat.type),
                                     (25, -10042, "channel"))
                    self.assertEqual(msg.update_id, update.update_id)
                    self.assertEqual(msg.text, "نمونه")
                    self.assertIsNone(msg.sender)
                    seen.append((edited, update.update_id))

        await self.app.dispatch({"update_id": 1, "channel_post": post()})
        await self.app.dispatch(self.app.parse_update({"update_id": 2, "edited_channel_post": post()}))
        self.assertEqual(seen, [(False, 1), (True, 2)])

    def test_provider_binding_no_fallback_to_manually_constructed_update_or_bale(self):
        raw = {"update_id": 1, "channel_post": post()}
        owned = bt.Update.from_dict(self.telegram, raw)
        unbound = bt.Update(1, None, raw)
        self.assertEqual(owned, unbound)
        self.assertEqual(repr(owned), repr(unbound))
        self.assertIsNone(unbound.telegram_channel_post())
        self.assertIsNone(replace(owned).telegram_channel_post())
        self.assertIsNone(bt.Update.from_dict(self.bale, raw).telegram_channel_post())
        self.assertIsNone(owned.telegram_channel_post(edited=True))
        for bad in (None, 0, 1, "true"):
            with self.assertRaises(TypeError):
                owned.telegram_channel_post(edited=bad)

    async def test_foreign_bound_update_is_rejected_before_unknown_handler(self):
        foreign_bot = bt.Bot("11:OTHER_SYNTHETIC", http_client=self.http, platform="telegram")
        foreign_app = bt.App(foreign_bot)
        seen = []

        @foreign_app.on_unknown_update()
        async def unknown(update):
            seen.append(update)

        owned = self.app.parse_update({"update_id": 1, "channel_post": post()})
        with self.assertRaisesRegex(ValueError, "different Bot instance"):
            await foreign_app.dispatch(owned)
        self.assertEqual(seen, [])
        unbound = bt.Update(2, None, {"update_id": 2, "future": {"x": 1}})
        await foreign_app.dispatch(unbound)
        self.assertEqual(seen, [unbound])

    def test_malformed_and_mixed_lanes_or_inconsistent_raw_id_return_none(self):
        for raw in (
            {"update_id": 1, "channel_post": []},
            {"update_id": 1, "channel_post": post(message_id=True)},
            {"update_id": 1, "channel_post": post(message_id=0)},
            {"update_id": 1, "channel_post": {key: value for key, value in post().items() if key != "date"}},
            {"update_id": 1, "channel_post": post(date=False)},
            {"update_id": 1, "channel_post": post(date=0)},
            {"update_id": 1, "channel_post": post(date=-1)},
            {"update_id": 1, "channel_post": post(date="123")},
            {"update_id": 1, "channel_post": post(date=123.0)},
            {"update_id": 1, "channel_post": post(chat={"id": -10042, "type": "group"})},
            {"update_id": 1, "channel_post": post(chat={"id": True, "type": "channel"})},
            {"update_id": 1, "channel_post": post(chat={"id": 0, "type": "channel"})},
            {"update_id": 1, "channel_post": post(text=42)},
            {"update_id": 1, "channel_post": post(), "edited_channel_post": post()},
            {"update_id": 1, "channel_post": post(), "message": post()},
            {"update_id": 1, "channel_post": post(), "inline_query": {}},
            {"update_id": True, "channel_post": post()},
        ):
            with self.subTest(raw=raw):
                update = bt.Update.from_dict(self.telegram, raw)
                self.assertIsNone(update.telegram_channel_post())
                self.assertIsNone(update.telegram_channel_post(edited=True))

        raw = {"update_id": 1, "channel_post": post()}
        update = self.app.parse_update(raw)
        raw["update_id"] = 2
        self.assertIsNone(update.telegram_channel_post())
        raw["update_id"] = 1
        raw["edited_channel_post"] = post()
        self.assertIsNone(update.telegram_channel_post())
        self.assertIsNone(update.telegram_channel_post(edited=True))

    def test_mutated_raw_collision_is_rejected_before_key_equality(self):
        class HostileKey:
            armed = False

            def __hash__(self):
                return hash("update_id")

            def __eq__(self, other):
                if self.armed:
                    raise AssertionError("executable key equality")
                return False

        raw = {"update_id": 1, "channel_post": post()}
        owned = self.app.parse_update(raw)
        key = HostileKey()
        raw.pop("update_id")
        raw[key] = 1
        key.armed = True
        self.assertIsNone(owned.telegram_channel_post())
        self.assertIsNone(owned.telegram_channel_post(edited=True))
