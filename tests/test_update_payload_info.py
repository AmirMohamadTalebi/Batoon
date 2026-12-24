import copy
from dataclasses import FrozenInstanceError
import unittest
from unittest.mock import AsyncMock, patch
import batoon as bt


class UpdatePayloadInfoTests(unittest.TestCase):
    def test_all_known_lanes_and_unknown_without_binding(self):
        message={"message_id":9,"chat":{"id":42},"text":"PRIVATE-TEXT"}
        checkout={"id":"PRIVATE-Q","from":{"id":8},"currency":"IRR","total_amount":1,"invoice_payload":"PRIVATE"}
        cases=(
            ({"update_id":17,"message":message},"message"),
            ({"update_id":17,"edited_message":message},"edited_message"),
            ({"update_id":17,"callback_query":{"id":"PRIVATE-C","data":"private"}},"callback_query"),
            ({"update_id":17,"pre_checkout_query":checkout},"pre_checkout_query"),
            ({"update_id":17,"message":None,"callback_query":None,"future":{"x":1}},"unknown"),
            ({"update_id":17},"unknown"),
        )
        with patch.object(bt.Bot,"__init__",side_effect=AssertionError("no Bot")), \
             patch.object(bt.Update,"from_dict",side_effect=AssertionError("no Update binding")), \
             patch.object(bt.Message,"from_dict",side_effect=AssertionError("no Message binding")):
            for payload,kind in cases:
                info=bt.inspect_update_payload(payload)
                self.assertEqual((info.update_id,info.kind),(17,kind))
                self.assertNotIn("PRIVATE",repr(info))
        self.assertEqual(bt.inspect_update_payload({"update_id":0}).update_id,0)
        self.assertEqual(bt.inspect_update_payload({"update_id":2**1024}).update_id,2**1024)

    def test_structural_errors_identical_to_app_on_plain_inputs(self):
        app=bt.App(AsyncMock(spec=bt.Bot))
        message={"message_id":9,"chat":{"id":42}}
        for payload in ({},{"update_id":True},{"update_id":-1},{"update_id":"17"},
                        {"update_id":17,"message":{}},{"update_id":17,"edited_message":{"message_id":1,"chat":{"id":False}}},
                        {"update_id":17,"callback_query":{"id":"PRIVATE\ud800"}},
                        {"update_id":17,"pre_checkout_query":{}},
                        {"update_id":17,"message":message,"callback_query":{"id":"PRIVATE"}}):
            errors=[]
            for validate in (bt.inspect_update_payload,app.validate_update_payload):
                with self.assertRaises(ValueError) as caught:
                    validate(payload)
                self.assertNotIn("PRIVATE",str(caught.exception))
                errors.append(str(caught.exception))
            self.assertEqual(errors[0],errors[1])
        self.assertEqual(app.bot.mock_calls,[])

    def test_plain_top_level_and_detached_immutable_metadata(self):
        class Hostile(dict):
            def get(self,*args):
                raise AssertionError("custom mapping hook")
        for bad in (None,[],"PRIVATE",Hostile(update_id=17)):
            with self.assertRaises(ValueError) as caught:
                bt.inspect_update_payload(bad)
            self.assertNotIn("PRIVATE",str(caught.exception))
        raw={"update_id":123456789,"message":{"message_id":1,"chat":{"id":42}}}
        info=bt.inspect_update_payload(raw)
        raw.clear()
        self.assertEqual((info.update_id,info.kind),(123456789,"message"))
        self.assertNotIn("123456789",repr(info))
        self.assertIs(copy.copy(info),info)
        self.assertIs(copy.deepcopy(info),info)
        with self.assertRaises(FrozenInstanceError):
            info.kind="unknown"
        for operation in (lambda:info.__init__(),lambda:info.__setstate__([]),lambda:bt.UpdatePayloadInfo()):
            with self.assertRaises(TypeError):
                operation()
        self.assertEqual(info.kind,"message")

    def test_strict_bytes_parser_composes_without_binding(self):
        payload=bt.parse_webhook_body(b'{"update_id":17,"future":{"opaque":true}}')
        info=bt.inspect_update_payload(payload)
        self.assertEqual((info.update_id,info.kind),(17,"unknown"))

    def test_non_json_top_level_keys_rejected_before_lookup(self):
        class Name(str):
            pass
        class CollidingKey:
            armed = False
            def __hash__(self):
                return hash("update_id")
            def __eq__(self, other):
                if self.armed:
                    raise AssertionError("custom key comparison")
                return False
        key = CollidingKey()
        raw = {key: "PRIVATE", "update_id": 17}
        key.armed = True
        for bad in (raw, {"update_id": 17, 1: None}, {"update_id": 17, Name("future"): None}):
            with self.assertRaisesRegex(ValueError, "plain strings") as caught:
                bt.inspect_update_payload(bad)
            self.assertNotIn("PRIVATE", str(caught.exception))
        self.assertEqual(bt.inspect_update_payload({"update_id": 17, "future": {"opaque": True}}).kind, "unknown")
