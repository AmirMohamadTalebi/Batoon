"""Deferred offline regressions for opt-in webhook bytes decoding."""
import json
import unittest
from unittest.mock import AsyncMock, patch

import batoon as bt


class WebhookBodyTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.bot = AsyncMock(spec=bt.Bot)
        self.app = bt.App(self.bot)

    def test_exact_unicode_unknown_fields_and_fresh_mutable_result(self):
        body = '{"update_id":7,"message":{"message_id":9,"chat":{"id":42},"text":"سلام 😀"}, "future":{"x":"\\ud83d\\ude00","list":[null, true, 1, 1.5]}}'.encode()
        parsed = bt.parse_webhook_body(body)
        self.assertEqual(parsed["message"]["text"], "سلام 😀")
        self.assertEqual(parsed["future"], {"x":"😀","list":[None,True,1,1.5]})
        self.assertEqual(self.app.validate_update_payload(parsed), 7)
        parsed["message"]["text"] = "changed"
        self.assertEqual(bt.parse_webhook_body(body)["message"]["text"], "سلام 😀")
        unknown = bt.parse_webhook_body(b'{"update_id":8,"future_event":{"opaque":"value"}}')
        self.assertEqual(unknown["future_event"], {"opaque":"value"})
        self.assertEqual(self.app.validate_update_payload(unknown), 8)
        self.assertEqual(self.bot.mock_calls, [])

    async def test_parse_does_not_dispatch_until_caller_explicitly_invokes(self):
        handler = AsyncMock()
        self.app.on_message(handler)
        body = b'{"update_id":1,"message":{"message_id":2,"chat":{"id":3},"text":"hello"}}'
        payload = bt.parse_webhook_body(body)
        handler.assert_not_called()
        update = self.app.parse_update(payload)
        handler.assert_not_called()
        await self.app.dispatch(update)
        handler.assert_awaited_once()
        self.assertEqual(self.bot.mock_calls, [])

    def test_lexical_invalid_utf8_constants_duplicates_and_context_neutrality(self):
        for body in (
            b'{"update_id":7,"PRIVATE":', b'{"update_id":7,"PRIVATE":"\xff"}',
            b'{"update_id":7,"PRIVATE":1,"PRIVATE":2}',
            b'{"update_id":7,"future":{"PRIVATE":1,"PRIVATE":2}}',
            b'{"update_id":7,"future":[{"PRIVATE":1,"PRIVATE":2}]}',
            b'{"update_id":7,"future":NaN}', b'{"update_id":7,"future":Infinity}',
            b'{"update_id":7,"future":-Infinity}',
            b'{"update_id":7,"future":"PRIVATE\\ud800"}',
            b'{"update_id":7,"PRIVATE\\udfff":null}',
            b'\xef\xbb\xbf{"update_id":7}',
            '{"update_id":7}'.encode("utf-16"),
            '{"update_id":7}'.encode("utf-16-le"),
            b'{"update_id":7} {"update_id":8}',
        ):
            with self.assertRaises(ValueError) as caught:
                bt.parse_webhook_body(body)
            self.assertNotIn("PRIVATE", str(caught.exception))
            self.assertIsNone(caught.exception.__cause__)
            self.assertIsNone(caught.exception.__context__)

    def test_numbers_explicit_local_bounds(self):
        big = b'9'*256
        for sign in (b"", b"-"):
            payload = bt.parse_webhook_body(b'{"update_id":7,"extra":' + sign + big + b'}')
            self.assertEqual(payload["extra"], int(sign+big))
            with self.assertRaises(ValueError):
                bt.parse_webhook_body(b'{"update_id":7,"extra":' + sign + big + b'9}')
        payload = bt.parse_webhook_body(b'{"update_id":7,"extra":1e308,"fraction":-0.125}')
        self.assertEqual(payload["extra"], 1e308)
        self.assertEqual(payload["fraction"], -0.125)
        for token in (b"1e309", b"-1e309"):
            with self.assertRaises(ValueError):
                bt.parse_webhook_body(b'{"update_id":7,"extra":'+token+b'}')

    def test_exact_byte_and_lexical_depth_preflight(self):
        body = b'{"update_id":7}'
        self.assertEqual(bt.parse_webhook_body(body,max_bytes=len(body)), {"update_id":7})
        with patch("batoon.webhook_body.json.loads", side_effect=AssertionError("unexpected JSON parse")):
            with self.assertRaises(ValueError):
                bt.parse_webhook_body(body,max_bytes=len(body)-1)
            too_deep = b'{"update_id":7,"extra":'+ b'['*32 + b'null' + b']'*32 + b'}'
            with self.assertRaises(ValueError):
                bt.parse_webhook_body(too_deep)
        boundary = b'{"update_id":7,"extra":'+ b'['*31+b'null'+b']'*31+b'}'
        self.assertIn("extra",bt.parse_webhook_body(boundary))
        bracket_data = '{"update_id":7,"extra":"'+("["*100)+'"}'
        self.assertEqual(bt.parse_webhook_body(bracket_data.encode())["extra"], "["*100)
        self.assertEqual(bt.parse_webhook_body(body,max_bytes=4*1024*1024), {"update_id":7})

    def test_structure_same_as_decoded_app_validation(self):
        for payload in (
            {}, {"update_id": True}, {"update_id":-1},
            {"update_id":7,"message":{"message_id":1,"chat":{"id":1}},
             "callback_query":{"id":"a"}},
            {"update_id":7,"message":{"message_id":True,"chat":{"id":1}}},
            {"update_id":7,"edited_message":{"message_id":1,"chat":{"id":False}}},
            {"update_id":7,"callback_query":{"id":" "}},
        ):
            with self.assertRaises(ValueError):
                self.app.validate_update_payload(payload)
            with self.assertRaises(ValueError):
                bt.parse_webhook_body(json.dumps(payload).encode())
        for body in (b'null', b'[]', b'"x"', b'1'):
            with self.assertRaises(ValueError):
                bt.parse_webhook_body(body)

    def test_config_and_input_types_are_exact(self):
        class BytesSubclass(bytes):
            def __len__(self):
                raise AssertionError("custom length not allowed")
        class IntegerSubclass(int):
            pass
        for body in ("text", bytearray(), memoryview(b""), BytesSubclass(b"{}")):
            with self.assertRaises(TypeError):
                bt.parse_webhook_body(body)
        for limit in (True, "1024", IntegerSubclass(10)):
            with self.assertRaises(TypeError):
                bt.parse_webhook_body(b"{}", max_bytes=limit)
        for limit in (0,-1,4*1024*1024+1):
            with self.assertRaises(ValueError):
                bt.parse_webhook_body(b"{}", max_bytes=limit)
