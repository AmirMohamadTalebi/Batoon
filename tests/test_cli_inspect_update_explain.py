"""Opt-in, coarse local diagnostic reasons without update contents."""
import contextlib
import io
import json
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from batoon import __main__ as cli
from batoon import webhook_body
from test_offline_network import block_external_network


class InspectUpdateExplainTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(block_external_network())

    def run_input(self, stream, *, explain):
        stdout, stderr = io.StringIO(), io.StringIO()
        args = ("inspect-update", "--explain") if explain else ("inspect-update",)
        with patch.object(cli.sys, "stdin", stream), contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            result = cli.main(args)
        self.assertEqual(stderr.getvalue(), "")
        self.assertNotIn("SYNTHETIC_PRIVATE", stdout.getvalue())
        self.assertNotIn("987654321", stdout.getvalue())
        return result, json.loads(stdout.getvalue())

    def check(self, body, reason, *, kind=None):
        expected_status = "valid" if reason is None else "invalid"
        expected_rc = 0 if reason is None else 1
        prior = {"status": expected_status, "kind": kind}
        self.assertEqual(self.run_input(SimpleNamespace(buffer=io.BytesIO(body)), explain=False),
                         (expected_rc, prior))
        with patch.object(webhook_body, "parse_webhook_body", wraps=webhook_body.parse_webhook_body) as decode:
            self.assertEqual(self.run_input(SimpleNamespace(buffer=io.BytesIO(body)), explain=True),
                             (expected_rc, {**prior, "reason": reason}))
            decode.assert_called_once_with(body)

    def test_valid_common_lanes_and_future_unknown(self):
        for update, kind in (
            ({"update_id": 987654321, "message": {"message_id": 1, "chat": {"id": 2}, "text": "سلام SYNTHETIC_PRIVATE"}}, "message"),
            ({"update_id": 987654321, "edited_message": {"message_id": 1, "chat": {"id": 2}}}, "edited_message"),
            ({"update_id": 987654321, "callback_query": {"id": "synthetic", "data": "SYNTHETIC_PRIVATE"}}, "callback_query"),
            ({"update_id": 987654321, "future_event": {"text": "SYNTHETIC_PRIVATE"}}, "unknown"),
        ):
            self.check(json.dumps(update, ensure_ascii=False).encode("utf-8"), None, kind=kind)

    def test_structural_reasons_match_existing_native_validation(self):
        examples = (
            ({"message": {"message_id": 1, "chat": {"id": 2}}}, "invalid_update_id",
             "Cannot parse an invalid update identifier."),
            ({"update_id": 987654321, "message": {}, "callback_query": {}}, "mixed_known_events",
             "Cannot parse an update with multiple known event types."),
            ({"update_id": 987654321, "message": {"message_id": 1, "chat": {}, "text": "SYNTHETIC_PRIVATE"}},
             "invalid_message", "Cannot parse an invalid message."),
            ({"update_id": 987654321, "edited_message": {}}, "invalid_edited_message",
             "Cannot parse an invalid edited_message."),
            ({"update_id": 987654321, "callback_query": {}}, "invalid_callback_query",
             "Cannot parse an invalid callback query."),
            ({"update_id": 987654321, "pre_checkout_query": {}}, "invalid_pre_checkout_query",
             "Cannot parse an invalid pre-checkout query."),
        )
        for payload, reason, old_message in examples:
            with self.subTest(reason=reason):
                body = json.dumps(payload).encode()
                self.check(body, reason)
                with self.assertRaises(ValueError) as caught:
                    webhook_body.parse_webhook_body(body)
                self.assertIs(type(caught.exception), ValueError)
                self.assertEqual(str(caught.exception), old_message)
                self.assertIsNone(caught.exception.__context__)

    def test_local_decode_and_size_reasons(self):
        examples = (
            (b'{"update_id":987654321,"future":', "invalid_json_or_bounds",
             "Invalid or oversized webhook JSON."),
            (b'\xffSYNTHETIC_PRIVATE', "invalid_json_or_bounds", "Invalid or oversized webhook JSON."),
            (b'', "invalid_json_or_bounds", "Invalid or oversized webhook JSON."),
            (b'\xef\xbb\xbf{"update_id":987654321}', "utf8_bom",
             "Webhook body must be UTF-8 without a BOM."),
            (b'["SYNTHETIC_PRIVATE"]', "not_json_object", "Webhook body must contain one JSON object."),
            (b'{"update_id":987654321,"text":"\\ud800"}', "invalid_unicode",
             "Webhook body contains invalid Unicode."),
            (b' ' * (webhook_body._DEFAULT_MAX_BYTES + 1), "body_too_large",
             "Webhook body exceeds the selected byte limit."),
        )
        for body, reason, old_message in examples:
            with self.subTest(reason=reason):
                self.check(body, reason)
                with self.assertRaises(ValueError) as caught:
                    webhook_body.parse_webhook_body(body)
                self.assertEqual(str(caught.exception), old_message)
                self.assertIsNone(caught.exception.__context__)

    def test_missing_or_unavailable_stdin_is_not_decoder_failure(self):
        broken = io.BytesIO(b"")
        broken.close()
        for stream in (None, io.StringIO("SYNTHETIC_PRIVATE"), SimpleNamespace(buffer=broken),
                       SimpleNamespace(buffer=SimpleNamespace(read=lambda n: "SYNTHETIC_PRIVATE"))):
            with patch.object(webhook_body, "parse_webhook_body", side_effect=AssertionError("no decode")):
                self.assertEqual(self.run_input(stream, explain=True), (1, {
                    "status": "invalid", "kind": None, "reason": "input_unavailable",
                }))
                self.assertEqual(self.run_input(stream, explain=False), (1, {
                    "status": "invalid", "kind": None,
                }))

    def test_unknown_local_error_falls_back_without_stringifying(self):
        class OtherError(ValueError):
            def __str__(self):
                raise AssertionError("never stringify unknown exception")
        for error in (ValueError("SYNTHETIC_PRIVATE"), TypeError("SYNTHETIC_PRIVATE"),
                      OtherError("SYNTHETIC_PRIVATE")):
            with patch.object(webhook_body, "parse_webhook_body", side_effect=error):
                self.assertEqual(self.run_input(SimpleNamespace(buffer=io.BytesIO(b"{}")), explain=True),
                                 (1, {"status":"invalid", "kind":None, "reason":"invalid_update"}))
        # Default remains the old response without reason lookup.
        with patch.object(webhook_body, "parse_webhook_body", side_effect=ValueError("SYNTHETIC_PRIVATE")), \
             patch.object(webhook_body, "_webhook_body_error_reason", side_effect=AssertionError("no explanation")):
            self.assertEqual(self.run_input(SimpleNamespace(buffer=io.BytesIO(b"{}")), explain=False),
                             (1, {"status":"invalid", "kind":None}))
