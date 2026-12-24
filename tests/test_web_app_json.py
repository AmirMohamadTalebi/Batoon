"""Deferred, offline explicit Mini App JSON decoding acceptance fixtures."""
from dataclasses import FrozenInstanceError
import json
import unittest

import httpx

import batoon as bt
from test_offline_network import block_external_network


_MARKER = "synthetic-private-web-app-marker"


def parse(value):
    return bt.WebAppData(value).parse_json()


class WebAppJSONTests(unittest.TestCase):
    def test_explicit_object_parse_is_detached_typed_and_original_unchanged(self):
        expected = {"form": {"name": _MARKER, "items": [1, False, None, "سلام 😀", {"x": 1.25}]},
                    "empty": "", "zero": 0}
        raw = json.dumps(expected, ensure_ascii=False, indent=2)
        incoming = bt.WebAppData(raw)
        result = incoming.parse_json()
        self.assertIsInstance(result, bt.WebAppJSONResult)
        self.assertTrue(result.ok)
        self.assertIsNone(result.reason)
        self.assertEqual(result.payload, expected)
        self.assertEqual(incoming.data, raw)
        detached = result.payload
        detached["form"]["items"].append("new")
        detached["form"]["name"] = "changed"
        detached.clear()
        self.assertEqual(result.payload, expected)
        self.assertNotIn(_MARKER, repr(result))
        self.assertNotIn(_MARKER, repr(incoming))
        self.assertEqual(parse("{}").payload, {})
        self.assertTrue(parse("{}").ok)

    def test_rejects_non_object_and_invalid_json_with_neutral_result(self):
        for raw in ("[]", "null", "true", "12", '"text"', "1.25"):
            with self.subTest(raw=raw):
                result = parse(raw)
                self.assertEqual(result.reason, "not_object")
                self.assertFalse(result.ok)
                self.assertIsNone(result.payload)
        for raw in ("", _MARKER, '{"x":}', '{"x":1,}', '{"x":"\\q"}', '{"x":[]',
                    '{"x":1} {}', '{"x":[}', 7, None, b"{}"):
            with self.subTest(raw=raw):
                result = parse(raw)
                self.assertEqual(result.reason, "invalid_json")
                self.assertFalse(result.ok)
                self.assertIsNone(result.payload)
                self.assertNotIn(_MARKER, repr(result))
        subclass = type("CustomString", (str,), {})
        self.assertEqual(parse(subclass("{}")).reason, "invalid_json")

    def test_duplicate_keys_at_any_level_and_unicode_escape_validation(self):
        for raw in ('{"x":1,"x":2}', '{"x":1,"\\u0078":2}',
                    '{"nested":{"x":1,"x":2}}', '{"list":[{"x":1,"x":2}]}'):
            self.assertEqual(parse(raw).reason, "duplicate_key")
        for raw in ('{"x":"\\ud800"}', '{"\\udfff":1}', '{"list":["\\ud800x"]}',
                    '{"x":"' + _MARKER + '\ud800"}'):
            result = parse(raw)
            self.assertEqual(result.reason, "invalid_unicode")
            self.assertIsNone(result.payload)
            self.assertNotIn(_MARKER, repr(result))
        pair = parse('{"x":"\\ud83d\\ude00"}')
        self.assertEqual(pair.payload, {"x": "😀"})

    def test_signed64_integers_finite_float_and_no_nonfinite_constant(self):
        valid = f'{{"min":{-2**63},"max":{2**63-1},"n":1.25e2,"zero":-0,"f":-0.0,"b":false}}'
        payload = parse(valid).payload
        self.assertEqual(payload, {"min": -2**63, "max": 2**63-1, "n": 125.0, "zero": 0, "f": -0.0, "b": False})
        self.assertIs(type(payload["min"]), int)
        self.assertIs(type(payload["n"]), float)
        self.assertIs(type(payload["b"]), bool)
        for number in (str(-2**63-1), str(2**63), "9" * 10000, "NaN", "Infinity", "-Infinity", "1e309", "-1e309"):
            result = parse('{"x":' + number + '}')
            self.assertEqual(result.reason, "invalid_number")
            self.assertIsNone(result.payload)

    def test_input_bytes_nesting_and_node_budgets_are_precise(self):
        for char, count in (("a", 65536 - 8), ("😀", (65536 - 8) // 4)):
            valid = '{"x":"' + char * count + '"}'
            self.assertEqual(len(valid.encode("utf-8")), 65536)
            self.assertTrue(parse(valid).ok)
            self.assertEqual(parse('{"x":"' + char * (count + 1) + '"}').reason, "input_too_large")
        self.assertEqual(parse(" " * 65537).reason, "input_too_large")
        depth31 = '{"x":' + "[" * 31 + "0" + "]" * 31 + "}"
        depth32 = '{"x":' + "[" * 32 + "0" + "]" * 32 + "}"
        self.assertTrue(parse(depth31).ok)
        self.assertEqual(parse(depth32).reason, "too_deep")
        text = 'literal quote " and slash \\ and ' + "[[{{" * 100
        self.assertEqual(parse(json.dumps({"x": text})).payload, {"x": text})
        # Root, key and list container are 3 nodes; each scalar counts once.
        self.assertTrue(parse(json.dumps({"x": [0] * 8189}, separators=(",", ":"))).ok)
        self.assertEqual(parse(json.dumps({"x": [0] * 8190}, separators=(",", ":"))).reason, "too_many_values")
        # Object keys count too, not only containers and values.
        self.assertTrue(parse(json.dumps({str(i): None for i in range(4095)}, separators=(",", ":"))).ok)
        self.assertEqual(parse(json.dumps({str(i): None for i in range(4096)}, separators=(",", ":"))).reason, "too_many_values")

    def test_factory_only_result_and_ordinary_immutability(self):
        valid = parse(json.dumps({"name": _MARKER}))
        bad = parse(_MARKER)
        for result in (valid, bad):
            with self.assertRaises((FrozenInstanceError, AttributeError, TypeError)):
                result.reason = "not_object"
            with self.assertRaises(TypeError):
                result.__init__()
            with self.assertRaises(TypeError):
                result.__setstate__([])
            self.assertNotIn(_MARKER, repr(result))
        with self.assertRaises(TypeError):
            bt.WebAppJSONResult()
        self.assertTrue(valid.ok)
        self.assertEqual(valid.payload, {"name": _MARKER})
        self.assertEqual(bad.reason, "invalid_json")
        self.assertIsNone(bad.payload)


class WebAppJSONHandlerTests(unittest.IsolatedAsyncioTestCase):
    async def test_real_mini_app_message_handler_keeps_schema_actor_and_state_guard_explicit(self):
        self.enterContext(block_external_network())
        def never_send(_):
            self.fail("Local Mini App JSON fixture must not send requests")
        http = httpx.AsyncClient(transport=httpx.MockTransport(never_send), trust_env=False)
        self.addAsyncCleanup(http.aclose)
        app = bt.App(bt.Bot("SYNTHETIC_WEB_APP", http_client=http))
        state = app.state_for_ids(-42, 7)
        await state.set("select")
        seen = []

        @app.on_message(bt.filters.web_app_data)
        async def submit(message):
            if message.sender_id != 7 or message.chat_id != -42:
                return
            incoming = message.web_app_data
            result = incoming.parse_json()
            if not result.ok:
                seen.append(result.reason)
                return
            payload = result.payload
            # Local parsing is not a schema or permission decision. The app
            # checks the exact fields, their types and allowed values itself.
            if (payload.keys() != {"item", "quantity"} or type(payload["item"]) is not int
                    or type(payload["quantity"]) is not int or payload["item"] not in (1, 2)
                    or not 1 <= payload["quantity"] <= 9):
                seen.append("invalid_fields")
                return
            seen.append(await app.state_for(message).transition("select", "review", data=payload))
            self.assertEqual(incoming.data, message.raw["web_app_data"]["data"])

        async def dispatch(update_id, data, actor=7):
            await app.dispatch({"update_id": update_id, "message": {
                "message_id": update_id, "chat": {"id": -42}, "from": {"id": actor},
                "web_app_data": {"data": data, "unknown": True},
            }})
        await dispatch(1, '{"item":1,"quantity":2}', actor=8)
        await dispatch(2, '{"item":1,"item":2,"quantity":2}')
        await dispatch(3, '{"item":1,"quantity":true}')
        await dispatch(4, '{"item":2,"quantity":3}')
        await dispatch(5, '{"item":1,"quantity":2}')
        self.assertEqual(seen, ["duplicate_key", "invalid_fields", True, False])
        record = await state.get()
        self.assertEqual(record.state, "review")
        self.assertEqual(record.data, {"item": 2, "quantity": 3})
