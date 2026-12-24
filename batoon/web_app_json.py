"""Bounded, opt-in JSON decoding for untrusted Mini App data."""
from dataclasses import dataclass, field
import json
import math
from typing import Literal, NoReturn, cast

from .state import _JSONValue

_MAX_BYTES = 64 * 1024
_MAX_DEPTH = 32
_MAX_NODES = 8192
_MIN_I64 = -(2**63)
_MAX_I64 = 2**63 - 1
_Reason = Literal[
    "invalid_json", "not_object", "input_too_large", "invalid_unicode", "duplicate_key",
    "too_deep", "too_many_values", "invalid_number",
]


class _Reject(ValueError):
    def __init__(self, reason: _Reason) -> None:
        super().__init__(reason)
        self.reason = reason


def _nesting_problem(text: str) -> _Reason | None:
    # Like the small declarative JSON decoders, bound containers before the
    # recursive standard parser runs. Distinguish depth from broken syntax.
    closing: list[str] = []
    quoted = escaped = False
    for char in text:
        if quoted:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                quoted = False
        elif char == '"':
            quoted = True
        elif char in "{[":
            if len(closing) >= _MAX_DEPTH:
                return "too_deep"
            closing.append("}" if char == "{" else "]")
        elif char in "}]":
            if not closing or closing.pop() != char:
                return "invalid_json"
    return "invalid_json" if quoted or closing else None


def _pairs(pairs: list[tuple[str, object]]) -> dict[str, object]:
    value: dict[str, object] = {}
    for key, item in pairs:
        if key in value:
            raise _Reject("duplicate_key")
        value[key] = item
    return value


def _integer(token: str) -> int:
    if len(token) > 20:
        raise _Reject("invalid_number")
    number = int(token)
    if not _MIN_I64 <= number <= _MAX_I64:
        raise _Reject("invalid_number")
    return number


def _floating(token: str) -> float:
    number = float(token)
    if not math.isfinite(number):
        raise _Reject("invalid_number")
    return number


def _constant(token: str) -> NoReturn:
    raise _Reject("invalid_number")


def _validate_tree(root: object) -> None:
    nodes = 0

    def visit(value: object) -> None:
        nonlocal nodes
        nodes += 1
        if nodes > _MAX_NODES:
            raise _Reject("too_many_values")
        if type(value) is str:
            # The input may contain ASCII escape sequences for lone surrogates
            # that the decoder accepts as invalid Unicode in strings or keys.
            if any(0xD800 <= ord(char) <= 0xDFFF for char in value):
                raise _Reject("invalid_unicode")
        elif type(value) is dict:
            for key, item in value.items():
                visit(key)
                visit(item)
        elif type(value) is list:
            for item in value:
                visit(item)

    visit(root)


@dataclass(frozen=True, slots=True, init=False)
class WebAppJSONResult:
    """Immutable decoding outcome; raw input, keys and values are hidden from repr."""

    _json: str | None = field(repr=False)
    reason: _Reason | None

    def __init__(self) -> None:
        raise TypeError("Use WebAppData.parse_json() to obtain a Mini App JSON result.")

    @classmethod
    def _create(cls, encoded: str | None, reason: _Reason | None) -> "WebAppJSONResult":
        result = object.__new__(cls)
        object.__setattr__(result, "_json", encoded)
        object.__setattr__(result, "reason", reason)
        return result

    def __setstate__(self, state: object) -> NoReturn:
        raise TypeError("WebAppJSONResult cannot be restored by mutating its fields.")

    @property
    def ok(self) -> bool:
        return self.reason is None

    @property
    def payload(self) -> dict[str, _JSONValue] | None:
        """Fresh detached JSON object on success, or None after rejection."""
        return None if self._json is None else cast(dict[str, _JSONValue], json.loads(self._json))


def _parse_web_app_json(data: object) -> WebAppJSONResult:
    if type(data) is not str:
        return WebAppJSONResult._create(None, "invalid_json")
    if len(data) > _MAX_BYTES:
        return WebAppJSONResult._create(None, "input_too_large")
    try:
        size = len(data.encode("utf-8"))
    except UnicodeError:
        return WebAppJSONResult._create(None, "invalid_unicode")
    if size > _MAX_BYTES:
        return WebAppJSONResult._create(None, "input_too_large")
    problem = _nesting_problem(data)
    if problem is not None:
        return WebAppJSONResult._create(None, problem)
    try:
        value = json.loads(data, object_pairs_hook=_pairs, parse_int=_integer,
                           parse_float=_floating, parse_constant=_constant)
        if type(value) is not dict:
            return WebAppJSONResult._create(None, "not_object")
        _validate_tree(value)
        encoded = json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    except _Reject as error:
        return WebAppJSONResult._create(None, error.reason)
    except (ValueError, RecursionError):
        return WebAppJSONResult._create(None, "invalid_json")
    return WebAppJSONResult._create(encoded, None)
