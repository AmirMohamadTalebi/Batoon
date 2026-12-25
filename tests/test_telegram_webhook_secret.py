"""Deferred offline secret-header verification and validation fixtures."""
import unittest
from unittest.mock import patch

import batoon as bt


class TelegramWebhookSecretTests(unittest.TestCase):
    def test_exact_case_sensitive_comparison_for_well_formed_values_only(self):
        verify = bt.verify_telegram_webhook_secret
        for expected, supplied, wanted in (
            ("Secret-123_", "Secret-123_", True),
            ("Secret-123_", "secret-123_", False),
            ("Secret-123_", "Secret-124_", False),
            ("a", "a", True),
            ("a" * 256, "a" * 256, True),
            ("a" * 256, "b" * 256, False),
            ("a", "bb", False),
        ):
            with self.subTest(wanted=wanted):
                self.assertIs(verify(expected, supplied), wanted)
        self.assertIn("verify_telegram_webhook_secret", bt.__all__)

    def test_invalid_expected_raises_static_message_without_echoing_secret(self):
        class HostileText(str):
            def __len__(self):
                raise AssertionError("examined custom string")

            def __str__(self):
                raise AssertionError("printed custom string")

        for bad in (None, 42, False, [], b"PRIVATE", HostileText("PRIVATE"), "",
                    "PRIVATE bad", "PRIVATE!", "PRIVATEé", "PRIVATE\ud800", "A" * 257):
            with self.subTest(bad_type=type(bad)):
                with self.assertRaises((TypeError, ValueError)) as caught:
                    bt.verify_telegram_webhook_secret(bad, "valid")
                self.assertNotIn("PRIVATE", str(caught.exception))
                self.assertIsNone(caught.exception.__context__)

    def test_missing_or_malformed_supplied_values_do_not_reach_comparison(self):
        class HostileText(str):
            def __len__(self):
                raise AssertionError("examined custom string")

            def __eq__(self, value):
                raise AssertionError("compared custom string")

        verify = bt.verify_telegram_webhook_secret
        for supplied in (None, 42, True, [], b"valid", HostileText("valid"), "",
                         " valid", "valid ", "val!d", "valid,valid", "v\n", "v\ud800", "A" * 257):
            with self.subTest(supplied_type=type(supplied)), \
                 patch("batoon.telegram_webhook.compare_digest", side_effect=AssertionError("unexpected comparison")):
                self.assertFalse(verify("valid", supplied))
        with patch("batoon.telegram_webhook.compare_digest", return_value=True) as compare:
            self.assertTrue(verify("valid", "valid"))
            compare.assert_called_once_with("valid", "valid")
