"""Opt-in local decoding of an already-read webhook body."""
from __future__ import annotations

import json
import math
from typing import Any

from .action_spec import _json_nesting_is_bounded
from .client import _reject_update_json_constant, _unique_json_object
from .models import _raw_update_problem

_MAX_BYTES = 4 * 1024 * 1024
_DEFAULT_MAX_BYTES = 1024 * 1024
_MAX_DEPTH = 32
_MAX_INTEGER_DIGITS = 256


# The CLI can opt in to a stable coarse reason without re-decoding the body
# or echoing even a purported parser exception. The public parser continues
# to raise exactly the existing neutral ValueError messages. These keys are
# its closed native diagnostics, including the fixed _raw_update_problem
# results. An unknown message must fail closed to the generic reason.
_WEBHOOK_BODY_ERROR_REASONS = {
    "Webhook body exceeds the selected byte limit.": "body_too_large",
    "Webhook body must be UTF-8 without a BOM.": "utf8_bom",
    "Invalid or oversized webhook JSON.": "invalid_json_or_bounds",
    "Webhook body must contain one JSON object.": "not_json_object",
    "Webhook body contains invalid Unicode.": "invalid_unicode",
    "Cannot parse an invalid update identifier.": "invalid_update_id",
    "Cannot parse an update with multiple known event types.": "mixed_known_events",
    "Cannot parse an invalid message.": "invalid_message",
    "Cannot parse an invalid edited_message.": "invalid_edited_message",
    "Cannot parse an invalid callback query.": "invalid_callback_query",
    "Cannot parse an invalid pre-checkout query.": "invalid_pre_checkout_query",
}


def _webhook_body_error_reason(error: BaseException) -> str:
    # Do not stringify unknown exceptions or inspect external payloads.
    if type(error) is ValueError and len(error.args) == 1 and type(error.args[0]) is str:
        return _WEBHOOK_BODY_ERROR_REASONS.get(error.args[0], "invalid_update")
    return "invalid_update"


def _integer(token: str) -> int:
    if len(token) - int(token.startswith("-")) > _MAX_INTEGER_DIGITS:
        raise ValueError("JSON integer exceeds the local digit limit.")
    return int(token)


def _float(token: str) -> float:
    value = float(token)
    if not math.isfinite(value):
        raise ValueError("JSON number exceeds the local finite float range.")
    return value


def _valid_unicode(value: object) -> bool:
    # Called only on a fresh native JSON tree after bounded lexical nesting.
    if type(value) is str:
        return not any(0xD800 <= ord(char) <= 0xDFFF for char in value)
    if type(value) is list:
        return all(_valid_unicode(item) for item in value)
    if type(value) is dict:
        return all(_valid_unicode(key) and _valid_unicode(item) for key, item in value.items())
    return True


def parse_webhook_body(body: bytes, *, max_bytes: int = _DEFAULT_MAX_BYTES) -> dict[str, Any]:
    """Decode one already-read UTF-8 JSON object and validate its update structure.

    The caller owns transport read limits, HTTP authentication and dispatch.
    This function does not read a request, decompress content, validate a
    signature, claim a receipt, send an acknowledgement, or run a handler.

    Local bounds: caller-selected 1 byte to 4 MiB cap (default 1 MiB), no BOM,
    maximum 32 nested containers and 256 integer digits, finite Python floats
    (including rejection of valid JSON exponents overflowing that range).
    Duplicate keys, non-JSON constants and lone escaped surrogates are rejected
    throughout the tree. Unknown event fields remain intact. These are local
    parser restrictions, not claimed Bale transport limits.

    The returned fresh mutable dict contains raw untrusted data; do not log it
    indiscriminately. Error messages and decode exception chaining are neutral;
    this is not protection against inspecting arguments/traceback locals.
    """
    if type(max_bytes) is not int:
        raise TypeError("Webhook byte limit must be an exact integer.")
    if not 1 <= max_bytes <= _MAX_BYTES:
        raise ValueError("Webhook byte limit exceeds the local range.")
    if type(body) is not bytes:
        raise TypeError("Webhook body must be exact bytes.")
    if len(body) > max_bytes:
        raise ValueError("Webhook body exceeds the selected byte limit.")
    if body.startswith(b"\xef\xbb\xbf"):
        raise ValueError("Webhook body must be UTF-8 without a BOM.")
    parsed: object
    try:
        text = body.decode("utf-8")
        if not _json_nesting_is_bounded(text, _MAX_DEPTH):
            raise ValueError
        parsed = json.loads(text, object_pairs_hook=_unique_json_object,
                            parse_constant=_reject_update_json_constant,
                            parse_int=_integer, parse_float=_float)
    except (ValueError, RecursionError, OverflowError):
        pass
    else:
        if type(parsed) is not dict:
            raise ValueError("Webhook body must contain one JSON object.")
        if not _valid_unicode(parsed):
            raise ValueError("Webhook body contains invalid Unicode.")
        problem = _raw_update_problem(parsed)
        if problem is not None:
            raise ValueError(f"Cannot parse {problem}.")
        return parsed
    raise ValueError("Invalid or oversized webhook JSON.")
