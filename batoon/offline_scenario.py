"""Deterministic JSON-only Bot API scripts using a synthetic offline Bot."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
import json
import math
import re
from typing import Any, Literal, NoReturn, Self, cast

import httpx

from .client import Bot

_METHOD = re.compile(r"[A-Za-z][A-Za-z0-9]{0,63}\Z")
_TOKEN = "BATOON_OFFLINE_SYNTHETIC"
_MAX_BODY = 1024 * 1024
_MAX_TOTAL = 8 * 1024 * 1024
_MAX_STEPS = 256
_MAX_NODES = 32_768
_MAX_DEPTH = 32


def _encode(value: object) -> bytes:
    """Snapshot bounded, plain JSON, preserving numeric kinds and list order."""
    pending = [(value, 0)]
    nodes = characters = 0
    while pending:
        item, depth = pending.pop()
        nodes += 1
        if nodes > _MAX_NODES or depth > _MAX_DEPTH:
            raise ValueError("Offline scenario JSON is too complex.")
        if item is None or type(item) is bool:
            continue
        if type(item) is int:
            if item.bit_length() > 4096:
                raise ValueError("Offline scenario JSON integer is too large.")
            continue
        if type(item) is float:
            if not math.isfinite(item):
                raise ValueError("Offline scenario JSON requires finite numbers.")
            continue
        if type(item) is str:
            characters += len(item)
            if characters > _MAX_BODY:
                raise ValueError("Offline scenario JSON is too large.")
            continue
        available = _MAX_NODES - nodes - len(pending)
        if type(item) is list:
            values = cast(list[object], item)
            if len(values) > available:
                raise ValueError("Offline scenario JSON is too complex.")
            pending.extend((child, depth + 1) for child in values)
        elif type(item) is dict:
            pairs = cast(dict[object, object], item)
            if len(pairs) * 2 > available:
                raise ValueError("Offline scenario JSON is too complex.")
            for key, child in pairs.items():
                if type(key) is not str:
                    raise TypeError("Offline scenario JSON keys must be plain strings.")
                pending.append((key, depth + 1))
                pending.append((child, depth + 1))
        else:
            raise TypeError("Offline scenario fixtures require plain JSON values.")
    encoded = None
    try:
        encoded = json.dumps(
            value, ensure_ascii=False, allow_nan=False, sort_keys=True, separators=(",", ":"),
        ).encode("utf-8")
    except (UnicodeError, ValueError, RecursionError):
        # Do not retain private values in decoder or encoder errors.
        pass
    if encoded is None or len(encoded) > _MAX_BODY:
        raise ValueError("Offline scenario JSON must be valid UTF-8 within the byte limit.")
    return encoded


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON object key.")
        result[key] = value
    return result


def _invalid_constant(value: str) -> NoReturn:
    raise ValueError("Nonfinite JSON number.")


@dataclass(frozen=True, slots=True, repr=False)
class _Step:
    method: str
    params: bytes
    response: bytes
    status_code: int
    network_error: Literal["read", "connect", "timeout"] | None = None


class OfflineBotScenario:
    """Script a single offline Bot context and assert its exact JSON request sequence.

    Expectations must be declared before entering bot(). On a normal exit
    all steps must have matched. Any mismatch is sticky, even if a handler
    catches its assertion. An exception escaping the context is not replaced;
    catch expected application/API errors inside the context to check all steps.
    Synthetic network-error steps raise fixed HTTPX exceptions only after
    exact request matching. They are not delivery or retry evidence.
    No environment token, live HTTP transport, file
    download/upload simulation, or sandbox for application code is provided.
    """

    _platform: Literal["bale", "telegram"]
    _host: str
    _total_size: int
    _matched: int
    _started: bool

    def __init__(self, *, platform: Literal["bale", "telegram"] = "bale") -> None:
        if type(platform) is not str or platform not in ("bale", "telegram"):
            raise ValueError("Offline scenario platform must be bale or telegram.")
        self._platform = platform
        self._host = "api.telegram.org" if platform == "telegram" else "tapi.bale.ai"
        self._steps: list[_Step] = []
        self._total_size = 0
        self._matched = 0
        self._started = False
        self._failure: str | None = None

    @property
    def matched_count(self) -> int:
        """Number of exact matched requests, not a delivery receipt."""
        return self._matched

    @property
    def remaining_count(self) -> int:
        return len(self._steps) - self._matched

    def expect(self, method: str, params: dict[str, Any], *, result: Any) -> Self:
        """Expect one JSON POST and a synthetic successful Bot API result."""
        return self.expect_response(method, params, response={"ok": True, "result": result})

    def expect_response(
        self, method: str, params: dict[str, Any], *, response: dict[str, Any],
        status_code: int = 200,
    ) -> Self:
        """Expect one JSON POST with an explicit synthetic JSON response object."""
        if self._started:
            raise RuntimeError("Offline scenario expectations are already sealed.")
        if type(method) is not str or _METHOD.fullmatch(method) is None:
            raise ValueError("Offline scenario method must be a simple ASCII API name.")
        if type(params) is not dict or type(response) is not dict:
            raise TypeError("Offline scenario request and response must be plain JSON objects.")
        if type(status_code) is not int or not 200 <= status_code <= 599:
            raise ValueError("Offline scenario HTTP status must be an integer from 200 to 599.")
        if len(self._steps) >= _MAX_STEPS:
            raise ValueError("Offline scenario has too many expectations.")
        return self._append_step(_Step(method, _encode(params), _encode(response), status_code))

    def expect_network_error(
        self, method: str, params: dict[str, Any], *, kind: Literal["read", "connect", "timeout"] = "read",
    ) -> Self:
        """Match one JSON POST then raise a fixed synthetic network error.

        The request counts as matched, not delivered. The usual Bot error
        classification and retry policy still apply; every subsequent
        request must match another scripted step. No real socket, timeout,
        caller-supplied exception, or response body is involved.
        """
        if self._started:
            raise RuntimeError("Offline scenario expectations are already sealed.")
        if type(method) is not str or _METHOD.fullmatch(method) is None:
            raise ValueError("Offline scenario method must be a simple ASCII API name.")
        if type(params) is not dict:
            raise TypeError("Offline scenario request must be a plain JSON object.")
        if type(kind) is not str or kind not in ("read", "connect", "timeout"):
            raise ValueError("Offline scenario network error kind must be read, connect or timeout.")
        if len(self._steps) >= _MAX_STEPS:
            raise ValueError("Offline scenario has too many expectations.")
        return self._append_step(_Step(method, _encode(params), b"", 0, kind))

    def _append_step(self, step: _Step) -> Self:
        total = self._total_size + len(step.params) + len(step.response)
        if total > _MAX_TOTAL:
            raise ValueError("Offline scenario exceeds its combined fixture byte limit.")
        self._steps.append(step)
        self._total_size = total
        return self

    def _fail(self, reason: str) -> NoReturn:
        if self._failure is None:
            self._failure = f"Offline scenario step {self._matched + 1}: {reason}."
        raise AssertionError(self._failure)

    def _respond(self, request: httpx.Request) -> httpx.Response:
        if self._failure is not None:
            raise AssertionError(self._failure)
        if self.remaining_count == 0:
            self._fail("unexpected extra request")
        step = self._steps[self._matched]
        expected_url = httpx.URL(f"https://{self._host}/bot{_TOKEN}/{step.method}")
        if request.method != "POST" or request.url != expected_url:
            self._fail("unexpected request method or destination")
        if (request.headers.get("content-type") != "application/json"
                or "content-encoding" in request.headers):
            self._fail("expected a plain JSON request")
        body = request.content
        if len(body) > _MAX_BODY:
            self._fail("request JSON exceeds byte limit")
        encoded = None
        try:
            decoded = json.loads(body.decode("utf-8"), object_pairs_hook=_unique_object,
                                 parse_constant=_invalid_constant)
            if type(decoded) is dict:
                encoded = _encode(decoded)
        except (UnicodeError, ValueError, TypeError, RecursionError):
            pass
        if encoded is None:
            self._fail("invalid JSON request")
        if encoded != step.params:
            self._fail("request parameters differ")
        self._matched += 1
        if step.network_error == "read":
            raise httpx.ReadError("Synthetic offline network failure.")
        if step.network_error == "connect":
            raise httpx.ConnectError("Synthetic offline network failure.")
        if step.network_error == "timeout":
            raise httpx.ReadTimeout("Synthetic offline network failure.")
        return httpx.Response(step.status_code, headers={"content-type": "application/json"},
                              content=step.response)

    def assert_complete(self) -> None:
        """Reject any earlier mismatch or unconsumed expectation, without printing data."""
        if self._failure is not None:
            raise AssertionError(self._failure)
        if self.remaining_count:
            raise AssertionError(f"Offline scenario has {self.remaining_count} unconsumed expectation(s).")

    @asynccontextmanager
    async def bot(self) -> AsyncIterator[Bot]:
        """Yield one synthetic native Bot, close its client, then check normal completion."""
        if self._started:
            raise RuntimeError("Offline scenario can only be entered once.")
        self._started = True
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(self._respond), trust_env=False, follow_redirects=False,
        ) as http:
            yield Bot(_TOKEN, platform=self._platform, http_client=http)
        self.assert_complete()
