"""Portable action intent for offline preview. No client, transport, renderer or executor."""
import json
from dataclasses import dataclass, field
from typing import Any, Self


_MAX_JSON_BYTES = 32 * 1024
_MAX_TEXT = 4096
_REPLY = "reply_text"
_TARGET = "triggering_chat"


def _action_palette() -> dict[str, Any]:
    return {"operators": {_REPLY: {"text": {"type": "string", "required": True,
                                            "nonblank": True, "min_codepoints": 1,
                                            "max_codepoints": _MAX_TEXT}}},
            "fixed_target": _TARGET, "max_json_bytes": _MAX_JSON_BYTES}


def _fields(raw: object, first: str, second: str) -> dict[str, Any]:
    # Only JSON-shaped builtins: don't coerce untrusted Python objects or invoke wrappers.
    if (type(raw) is not dict or len(raw) != 2 or any(type(key) is not str for key in raw)
            or raw.keys() != {first, second}):
        raise ValueError("Missing or unsupported action document fields.")
    return raw


def _pairs(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate action document field.")
        result[key] = value
    return result


@dataclass(frozen=True, slots=True, init=False)
class ActionSpec:
    """A validated literal reply, not approval to send it. No execution interface."""
    _text: str = field(repr=False)

    def __init__(self, document: object):
        root = _fields(document, "schema_version", "action")
        if type(root["schema_version"]) is not int or root["schema_version"] != 1:
            raise ValueError("Unsupported action schema version.")
        action = _fields(root["action"], "op", "text")
        if type(action["op"]) is not str or action["op"] != _REPLY:
            raise ValueError("Unsupported action operator.")
        text = action["text"]
        if type(text) is not str or not 1 <= len(text) <= _MAX_TEXT or not text.strip():
            raise ValueError("Reply text must be a nonblank string of at most 4096 characters.")
        if any(0xD800 <= ord(ch) <= 0xDFFF for ch in text):
            raise ValueError("Reply text must contain valid Unicode.")
        object.__setattr__(self, "_text", text)

    @classmethod
    def reply_text(cls, text: str) -> Self:
        """Describe a literal reply to the triggering chat, without sending anything."""
        return cls({"schema_version": 1, "action": {"op": _REPLY, "text": text}})

    @classmethod
    def from_dict(cls, document: dict[str, Any]) -> Self:
        return cls(document)

    @classmethod
    def from_json(cls, text: str) -> Self:
        if type(text) is not str or len(text) > _MAX_JSON_BYTES:
            raise ValueError("Expected an action JSON string no larger than 32 KiB.")
        try:
            if len(text.encode("utf-8")) > _MAX_JSON_BYTES:
                raise ValueError
            data = json.loads(text, object_pairs_hook=_pairs)
        except (ValueError, RecursionError):
            pass
        else:
            return cls(data)
        raise ValueError("Invalid or oversized action JSON.")

    def to_dict(self) -> dict[str, Any]:
        return {"schema_version": 1, "action": {"op": _REPLY, "text": self._text}}

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False, separators=(",", ":"))

    def preview(self) -> dict[str, str]:
        """Fresh display data only. No chat ID lookup and no action invocation."""
        return {"operation": _REPLY, "target": _TARGET, "text": self._text}
