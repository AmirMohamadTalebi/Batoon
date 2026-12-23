"""Deferred offline coverage for typed received-entity filters."""
import unittest
from unittest.mock import AsyncMock

import batoon as bt


def span(kind, offset, length):
    return {"type": kind, "offset": offset, "length": length}


class EntityFilterTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.bot = AsyncMock(spec=bt.Bot)

    def message(self, *, text=None, **raw):
        return bt.Message(7, bt.Chat(5, "group"), text, raw, self.bot)

    def test_exact_span_matching_uses_utf16_and_optional_casefold(self):
        f = bt.filters
        url = "https://example.invalid"
        message = self.message(
            text=f"🌿 @Team #درس {url}",
            entities=[span("mention", 3, 5), span("hashtag", 9, 4), span("url", 14, len(url))],
        )
        self.assertTrue(f.entity("mention").matches(message))
        self.assertTrue(f.entity("mention", text="@Team").matches(message))
        self.assertFalse(f.entity("mention", text="@team").matches(message))
        self.assertTrue(f.entity("mention", text="@team", ignore_case=True).matches(message))
        self.assertFalse(f.entity("mention", text="Team").matches(message))
        self.assertTrue(f.entity("hashtag", text="#درس").matches(message))
        self.assertTrue(f.entity("url", text=url).matches(message))
        self.assertFalse(f.entity("url", text="example.invalid").matches(message))
        self.assertFalse(f.entity("Mention").matches(message))
        self.assertFalse(f.entity("mention").matches(self.message(text="@Team")))

    def test_caption_and_text_semantics_and_forward_compatible_entity_kinds(self):
        f = bt.filters
        message = self.message(text="خبر", caption="🌿 خبر", entities=[span("bold", 0, 3)],
                               caption_entities=[span("future_shape", 3, 3)])
        self.assertTrue(f.entity("bold", text="خبر").matches(message))
        self.assertFalse(f.entity("bold", text="خبر", caption=True).matches(message))
        self.assertFalse(f.entity("future_shape").matches(message))
        self.assertTrue(f.entity("future_shape", caption=True, text="خبر").matches(message))
        self.assertFalse(f.entity("bold", caption=True).matches(
            self.message(caption=12, caption_entities=[span("bold", 0, 0)]),
        ))
        # A visible link label is not a trusted link destination.
        label = self.message(text="دکمه", entities=[{**span("text_link", 0, 4), "url": "https://example.invalid"}])
        self.assertTrue(f.entity("text_link", text="دکمه").matches(label))
        self.assertFalse(f.entity("text_link", text="https://example.invalid").matches(label))

    def test_malformed_spans_and_zero_length_spans_have_distinct_results(self):
        f = bt.filters
        malformed = self.message(
            text="🌿x",
            entities=[span("mention", 1, 0), span("mention", 0, 1),
                      span("mention", 1, 1), span("mention", 2, 9),
                      span("mention", True, 1), span("mention", -1, 0)],
        )
        self.assertFalse(f.entity("mention").matches(malformed))
        self.assertFalse(f.entity("mention", text="").matches(malformed))
        empty = self.message(text="", entities=[span("mention", 0, 0)])
        self.assertTrue(f.entity("mention").matches(empty))
        self.assertTrue(f.entity("mention", text="").matches(empty))
        self.assertFalse(f.entity("mention", text="").matches(self.message(text="")))
        unencodable = self.message(text="\ud800x", entities=[span("mention", 1, 1)])
        self.assertFalse(f.entity("mention").matches(unencodable))

    def test_factory_rejects_bad_options_at_creation(self):
        f = bt.filters
        for kind, options, expected in (
            (None, {}, TypeError), (3, {}, TypeError), ("", {}, ValueError), (" ", {}, ValueError),
            ("mention", {"text": False}, TypeError),
            ("mention", {"caption": "yes"}, TypeError),
            ("mention", {"ignore_case": 1}, TypeError),
        ):
            with self.subTest(kind=kind, options=options), self.assertRaises(expected):
                f.entity(kind, **options)

    async def test_captions_can_route_with_existing_filters_without_network(self):
        f = bt.filters
        app = bt.App(self.bot)
        match, fallback = AsyncMock(), AsyncMock()
        app.on_message(f.group & f.entity("mention", caption=True, text="@demo"))(match)
        app.on_message(fallback)
        payload = {"message_id": 1, "chat": {"id": -4, "type": "group"}, "caption": "🌿 @demo"}
        await app.dispatch({"update_id": 1, "message": payload})
        await app.dispatch({"update_id": 2, "message": {
            **payload, "caption_entities": [span("mention", 3, 5)],
        }})
        match.assert_awaited_once()
        fallback.assert_awaited_once()
        self.assertEqual(self.bot.mock_calls, [])
