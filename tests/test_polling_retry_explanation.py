"""Deferred offline acceptance fixtures for pure receive-retry diagnostics."""

from dataclasses import FrozenInstanceError
import unittest
from unittest.mock import patch

import batoon as bt
from batoon.router import _polling_retry_delay


def api(status, code=None, hint=None):
    return bt.APIError(status, code, "synthetic-private-marker", retry_after=hint)


class PollingRetryExplanationTests(unittest.TestCase):
    def assert_decision(self, error, failures, wait, reason, delay):
        decision = bt.explain_polling_retry(error, failures=failures, max_rate_limit_wait=wait)
        self.assertIsInstance(decision, bt.PollingRetryDecision)
        self.assertEqual((decision.reason, decision.delay_seconds, decision.will_retry),
                         (reason, delay, delay is not None))
        self.assertNotIn("synthetic-private-marker", repr(decision))
        return decision

    def assert_rejected(self, error, error_type, **kwargs):
        with self.assertRaises(error_type) as caught:
            bt.explain_polling_retry(error, **kwargs)
        self.assertNotIn("synthetic-private-marker", str(caught.exception))
        self.assertIsNone(caught.exception.__context__)

    def test_network_and_server_backoff_three_prior_failure_budget(self):
        for failures in (0, 1, 2):
            self.assert_decision(bt.NetworkError("synthetic-private-marker"), failures, None,
                                 "network_backoff", 1 << failures)
            for status, code in ((500, None), (503, 429), (599, 7)):
                self.assert_decision(api(status, code, 40), failures, 60,
                                     "server_backoff", 1 << failures)
        for failures in (3, 4, 10**80):
            for error in (bt.NetworkError("synthetic-private-marker"), api(503), api(429, 429, 1), api(403)):
                self.assert_decision(error, failures, 60, "retry_limit_reached", None)
        # Shared retry count is a caller-provided count of consecutive
        # receive failures, not an attempt multiplier or a counter here.
        self.assert_decision(api(429, hint=4), 0, 60, "rate_limit_wait", 4)
        self.assert_decision(api(503), 1, 60, "server_backoff", 2)
        self.assert_decision(api(200, 429, 5), 2, 60, "rate_limit_wait", 5)
        self.assert_decision(api(429, hint=1), 3, 60, "retry_limit_reached", None)
        self.assert_decision(api(503), 0, None, "server_backoff", 1)

    def test_rate_limit_status_or_http200_api429_and_opt_in_reason_distinctions(self):
        for status, code in ((429, None), (429, 403), (200, 429)):
            for failures in (0, 1, 2):
                self.assert_decision(api(status, code, 1), failures, 1, "rate_limit_wait", 1)
                self.assert_decision(api(status, code, 60), failures, 60, "rate_limit_wait", 60)
                self.assert_decision(api(status, code, 7), failures, 7, "rate_limit_wait", 7)
                self.assert_decision(api(status, code, 8), failures, 7, "rate_limit_hint_exceeds_limit", None)
                self.assert_decision(api(status, code, 61), failures, 60, "rate_limit_hint_exceeds_limit", None)
                self.assert_decision(api(status, code), failures, 60, "rate_limit_hint_missing", None)
                self.assert_decision(api(status, code, 1), failures, None, "rate_limit_disabled", None)
                self.assert_decision(api(status, code), failures, None, "rate_limit_disabled", None)
        # API code 429 on HTTP status other than 200 isn't a rate-limit
        # override. HTTP 5xx backoff and ordinary API rejection stay distinct.
        for status in (0, -1, 199, 201, 400, 401, 403, 499, 600, 999):
            self.assert_decision(api(status, 429, 3), 0, 60, "non_retryable_api_error", None)
        self.assert_decision(api(200, 400, 7), 0, 60, "non_retryable_api_error", None)
        self.assert_decision(api(503, 429, 3), 0, 60, "server_backoff", 1)

    def test_invalid_rate_limit_hints_normalized_as_missing_not_a_wait(self):
        for hint in (None, True, False, 0, -1, 1.5, "3", [], "synthetic-private-marker"):
            with self.subTest(hint_type=type(hint)):
                error = api(429, 429, hint)
                self.assert_decision(error, 0, 60, "rate_limit_hint_missing", None)
                # Custom code may mutate an exception after construction.
                # The public explanation must never treat an invalid hint
                # as a valid delay, even when bypassing constructor cleanup.
                error.retry_after = hint
                self.assert_decision(error, 0, 60, "rate_limit_hint_missing", None)
                self.assert_decision(error, 0, None, "rate_limit_disabled", None)

        class IntSubclass(int):
            pass
        malformed = api(429, 429)
        malformed.retry_after = IntSubclass(2)
        self.assert_decision(malformed, 0, 60, "rate_limit_hint_missing", None)
        del malformed.retry_after
        self.assert_decision(malformed, 0, 60, "rate_limit_hint_missing", None)
        self.assert_decision(malformed, 0, None, "rate_limit_disabled", None)

    def test_public_diagnostic_delay_parity_with_existing_stock_polling_rule(self):
        errors = [bt.NetworkError("synthetic-private-marker")]
        errors += [api(status, code, hint)
                   for status in (200, 201, 400, 429, 499, 500, 503, 599, 600)
                   for code in (None, 429, 403)
                   for hint in (None, 1, 6, 60, 61)]
        for error in errors:
            for failures in (0, 1, 2, 3, 4):
                for wait in (None, 1, 6, 60):
                    expected = _polling_retry_delay(error, failures, wait)
                    decision = bt.explain_polling_retry(error, failures=failures, max_rate_limit_wait=wait)
                    self.assertEqual(decision.delay_seconds, expected)
                    self.assertEqual(decision.will_retry, expected is not None)

    def test_argument_and_metadata_validation_neutral_even_when_exhausted(self):
        class IntSubclass(int):
            pass
        valid = api(429, 429, 3)
        for failures in (None, True, False, "3", 1.0, IntSubclass(1), []):
            self.assert_rejected(valid, TypeError, failures=failures)
        for failures in (-1, -100):
            self.assert_rejected(valid, ValueError, failures=failures)
        for wait in (True, False, "4", 1.0, IntSubclass(4), []):
            self.assert_rejected(valid, TypeError, failures=3, max_rate_limit_wait=wait)
        for wait in (0, -1, 61, 10**80):
            self.assert_rejected(valid, ValueError, failures=3, max_rate_limit_wait=wait)
        for error in (None, RuntimeError("synthetic-private-marker"), bt.ResponseError("synthetic-private-marker"),
                      "synthetic-private-marker", 7):
            self.assert_rejected(error, TypeError, failures=0)
        for status in (None, False, "synthetic-private-marker", 429.0, IntSubclass(429)):
            self.assert_rejected(api(status, 429, 3), TypeError, failures=3)
        for code in (True, "synthetic-private-marker", 429.0, IntSubclass(429), []):
            self.assert_rejected(api(429, code, 3), TypeError, failures=3)
        for name in ("status_code", "error_code"):
            malformed = api(429, 429, 3)
            delattr(malformed, name)
            self.assert_rejected(malformed, TypeError, failures=3)
        with self.assertRaises(TypeError):
            bt.explain_polling_retry(valid)
        with self.assertRaises(TypeError):
            bt.explain_polling_retry(valid, 0)

    def test_decision_is_pure_immutable_and_does_not_retain_error_or_descriptions(self):
        error = api(429, 429, 4)
        with patch("asyncio.sleep", side_effect=AssertionError("explanation must not sleep")), \
                patch("httpx.AsyncClient", side_effect=AssertionError("explanation must not create a client")), \
                patch("builtins.open", side_effect=AssertionError("explanation must not access filesystem")):
            decision = self.assert_decision(error, 1, 4, "rate_limit_wait", 4)
        original = (decision.reason, decision.delay_seconds, decision.will_retry, repr(decision))
        error.description = "changed"
        error.args = ("changed",)
        error.status_code = 403
        error.retry_after = None
        self.assertEqual((decision.reason, decision.delay_seconds, decision.will_retry, repr(decision)), original)
        self.assertNotIn("synthetic-private-marker", repr(decision))
        self.assertNotIn("changed", repr(decision))
        for field, value in (("delay_seconds", 100), ("reason", "non_retryable_api_error"), ("will_retry", False)):
            with self.assertRaises((AttributeError, FrozenInstanceError, TypeError)):
                setattr(decision, field, value)
        with self.assertRaises(TypeError):
            bt.PollingRetryDecision()
        with self.assertRaises(TypeError):
            decision.__init__()
        self.assertEqual((decision.reason, decision.delay_seconds, decision.will_retry, repr(decision)), original)
        # APIError subclasses remain API errors, not a new identity category.
        self.assert_decision(bt.FileUnavailableError(404, None, "synthetic-private-marker"),
                             0, None, "non_retryable_api_error", None)
        # Existing runtime logic gives NetworkError precedence even when
        # an unusual exception subclass is also an APIError.
        class DualError(bt.NetworkError, bt.APIError):
            pass
        dual = DualError(429, 429, "synthetic-private-marker", retry_after=4)
        del dual.status_code
        self.assert_decision(dual, 1, None, "network_backoff", 2)
