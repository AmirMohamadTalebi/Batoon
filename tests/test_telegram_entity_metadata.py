"""Deferred offline fixtures for reported Telegram text-entity metadata."""

import unittest
from unittest.mock import AsyncMock

import batoon as bt
import httpx

from test_offline_network import block_external_network


def entity(kind, **fields):
    return {"type": kind, "offset": 1, "length": 2, **fields}


class TelegramEntityMetadataTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.enterContext(block_external_network())

        def no_request(request):
            self.fail("Entity inspection must not send requests.")

        http = httpx.AsyncClient(transport=httpx.MockTransport(no_request), trust_env=False)
        self.addAsyncCleanup(http.aclose)
        self.telegram = bt.Bot("SYNTHETIC_TG_ENTITIES", platform="telegram", http_client=http)
        self.bale = bt.Bot("SYNTHETIC_BALE_ENTITIES", http_client=http)

    def message(self, bot, **fields):
        return bt.Message.from_dict(bot, {
            "message_id": 8, "chat": {"id": 42}, "text": "A😀", "caption": "B🌿", **fields,
        })

    async def test_reported_metadata_with_exact_kind_and_utf16_spans(self):
        user = {"id": 74, "is_bot": False, "first_name": "Synthetic", "username": "private_fixture"}
        rows = [
            entity("text_link", url="https://example.invalid/private-link"),
            entity("text_mention", user=user),
            entity("pre", language="private_language"),
            entity("custom_emoji", custom_emoji_id="private_emoji"),
            entity("future", url="https://example.invalid/not-a-link", user=user,
                   language="fixture", custom_emoji_id="fixture"),
            entity("date_time", unix_time=123, date_time_format="w"),
        ]
        message = self.message(self.telegram, entities=rows, caption_entities=rows)
        for typed, text in ((message.entities, message.text), (message.typed_caption_entities, message.caption)):
            link, mention, code, emoji, future, date = typed
            self.assertEqual(link.url, rows[0]["url"])
            self.assertEqual(link.extract(text), text[1:])
            self.assertEqual(mention.user.id, 74)
            self.assertIs(mention.user.is_bot, False)
            self.assertEqual(mention.user.first_name, "Synthetic")
            self.assertIs(mention.user.raw, user)
            self.assertEqual(code.language, "private_language")
            self.assertEqual(emoji.custom_emoji_id, "private_emoji")
            for value in (future, date):
                self.assertIsNone(value.url)
                self.assertIsNone(value.user)
                self.assertIsNone(value.language)
                self.assertIsNone(value.custom_emoji_id)
            output = repr(typed)
            for private in ("private-link", "private_fixture", "Synthetic", "private_language", "private_emoji"):
                self.assertNotIn(private, output)
        self.assertIs(message.raw["entities"], rows)
        self.assertIs(message.caption_entities[0], rows[0])
        self.assertEqual(message.entity_texts("text_link"), ("😀",))
        self.assertEqual(message.entity_texts("text_link", caption=True), ("🌿",))

    async def test_bad_optional_fields_preserve_span_and_raw(self):
        default_user = {"id": 74, "is_bot": False, "first_name": "Fixture"}
        bad_users = [None, False, [], {},
                     {**default_user, "id": True}, {**default_user, "id": 0},
                     {**default_user, "id": "74"}, {**default_user, "is_bot": 0},
                     {**default_user, "first_name": " "}, {**default_user, "first_name": "\ud800"},
                     {key: value for key, value in default_user.items() if key != "is_bot"}]
        for kind, field, invalid in (
            ("text_link", "url", [None, " ", True, 7, "\ud800"]),
            ("pre", "language", [None, "", False, [], "\ud800"]),
            ("custom_emoji", "custom_emoji_id", ["  ", 2, True, {}, "\ud800"]),
            ("text_mention", "user", bad_users),
        ):
            for bad in invalid:
                with self.subTest(kind=kind, bad=bad):
                    rows = [entity(kind, **{field: bad})]
                    message = self.message(self.telegram, entities=rows)
                    self.assertEqual(message.entities, (bt.MessageEntity(kind, 1, 2),))
                    self.assertEqual(message.entities[0].extract(message.text), "😀")
                    self.assertIsNone(getattr(message.entities[0], field))
                    self.assertIs(message.raw["entities"], rows)
        user = {**default_user, "username": "\ud800", "last_name": 7, "language_code": False}
        typed = self.message(self.telegram, entities=[entity("text_mention", user=user)]).entities[0].user
        self.assertIsNotNone(typed)
        self.assertIsNone(typed.username)
        self.assertIsNone(typed.last_name)
        self.assertIsNone(typed.language_code)

    async def test_bale_structural_adapter_and_positional_constructor_unchanged(self):
        user = {"id": 45, "is_bot": False, "first_name": "Fixture"}
        rows = [entity("text_link", url="https://example.invalid"),
                entity("text_mention", user=user), entity("pre", language="python"),
                entity("custom_emoji", custom_emoji_id="synthetic")]
        adapter = AsyncMock(spec=bt.Bot)
        for bot in (self.bale, adapter):
            message = self.message(bot, entities=rows, caption_entities=rows)
            expected = tuple(bt.MessageEntity(row["type"], 1, 2) for row in rows)
            self.assertEqual(message.entities, expected)
            self.assertEqual(message.typed_caption_entities, expected)
            self.assertEqual(message.entities[0].extract(message.text), "😀")
        self.assertFalse(adapter.mock_calls)
        self.assertEqual(bt.MessageEntity("pre", 1, 2), bt.MessageEntity("pre", 1, 2, language=None))
        self.assertNotEqual(bt.MessageEntity("pre", 1, 2), bt.MessageEntity("pre", 1, 2, language="python"))
        with self.assertRaises(TypeError):
            bt.MessageEntity("pre", 1, 2, "python")
