"""Pure inspection of an ordinary decoded update, without binding a Bot."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal, NoReturn

from .models import _raw_update_problem

_PayloadKind = Literal["message", "edited_message", "callback_query", "pre_checkout_query", "unknown"]


@dataclass(frozen=True, slots=True, init=False)
class UpdatePayloadInfo:
    """Reported update identifier and local event lane; no raw payload retained."""

    update_id: int = field(repr=False)
    kind: _PayloadKind

    def __init__(self) -> None:
        raise TypeError("Use inspect_update_payload to obtain update information.")

    @classmethod
    def _create(cls, update_id: int, kind: _PayloadKind) -> UpdatePayloadInfo:
        result = object.__new__(cls)
        object.__setattr__(result, "update_id", update_id)
        object.__setattr__(result, "kind", kind)
        return result

    def __copy__(self) -> UpdatePayloadInfo:
        return self

    def __deepcopy__(self, memo: object) -> UpdatePayloadInfo:
        return self

    def __reduce_ex__(self, protocol: object) -> NoReturn:
        raise TypeError("Update information cannot be serialized.")

    def __setstate__(self, state: object) -> None:
        raise TypeError("Update information cannot be restored.")


def inspect_update_payload(payload: dict[str, Any]) -> UpdatePayloadInfo:
    """Validate an ordinary decoded update and report its known local lane.

    Accept a plain JSON-decoded dictionary, not arbitrary mapping adapters.
    Top-level field names must be exact strings.
    Use the same structural checks as App.validate_update_payload; unknown
    fields and an otherwise unknown lane remain valid. No Bot, typed Message,
    handler, network or receipt binding is performed. This does not read or
    authenticate a request, limit transport bytes, or verify external delivery.
    Use parse_webhook_body for strict decoding of an already-read body.
    The reported ID is available explicitly; do not log it indiscriminately.
    """
    if type(payload) is not dict:
        raise ValueError("Cannot parse an invalid update identifier.")
    if any(type(key) is not str for key in payload):
        raise ValueError("Update field names must be plain strings.")
    problem = _raw_update_problem(payload)
    if problem is not None:
        raise ValueError(f"Cannot parse {problem}.")
    update_id = payload["update_id"]
    assert type(update_id) is int
    kind: _PayloadKind = "unknown"
    if payload.get("message") is not None:
        kind = "message"
    elif payload.get("edited_message") is not None:
        kind = "edited_message"
    elif payload.get("callback_query") is not None:
        kind = "callback_query"
    elif payload.get("pre_checkout_query") is not None:
        kind = "pre_checkout_query"
    return UpdatePayloadInfo._create(update_id, kind)
