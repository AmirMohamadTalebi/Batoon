"""Explicit, ephemeral accepted message-content baselines for local comparison."""
from __future__ import annotations

import hmac
import secrets
import struct
from dataclasses import dataclass
from typing import Literal, NoReturn

from .models import Chat, Message, _is_telegram_bot

_ChangedField = Literal["text", "caption"]
_RevisionStatus = Literal["unknown", "unchanged", "changed"]
_MAX_TEXT = 65536
_MAX_BYTES = 256 * 1024


def _identifier(value: object) -> int:
    if type(value) is not int:
        raise TypeError("An exact integer identifier is required.")
    if not -(2**63) <= value < 2**63:
        raise ValueError("Identifier exceeds the local integer range.")
    return value


def _content(value: object) -> bytes | None:
    if value is None:
        return None
    if type(value) is not str:
        raise TypeError("Message content must be an exact string or None.")
    if len(value) > _MAX_TEXT:
        raise ValueError("Message content exceeds the local size limit.")
    encoded: bytes | None = None
    try:
        encoded = value.encode("utf-8")
    except UnicodeError:
        pass
    if encoded is None or len(encoded) > _MAX_BYTES:
        raise ValueError("Invalid or oversized message content.")
    return encoded


@dataclass(frozen=True, slots=True, init=False)
class MessageRevisionObservation:
    """Only comparison status and field names, never content, digests or IDs."""

    status: _RevisionStatus
    changed_fields: tuple[_ChangedField, ...]

    def __init__(self) -> None:
        raise TypeError("Observations are created by MessageRevisionTracker.")

    @classmethod
    def _create(
        cls, status: _RevisionStatus, changed_fields: tuple[_ChangedField, ...] = (),
    ) -> MessageRevisionObservation:
        result = object.__new__(cls)
        object.__setattr__(result, "status", status)
        object.__setattr__(result, "changed_fields", changed_fields)
        return result

    def __copy__(self) -> MessageRevisionObservation:
        return self

    def __deepcopy__(self, memo: object) -> MessageRevisionObservation:
        return self

    def __reduce_ex__(self, protocol: object) -> NoReturn:
        raise TypeError("Message observations cannot be serialized.")

    def __setstate__(self, state: object) -> None:
        raise TypeError("Message observations cannot be restored.")


def _compare_digests(previous: tuple[bytes, bytes] | None,
                     digests: tuple[bytes, bytes]) -> MessageRevisionObservation:
    if previous is None:
        return MessageRevisionObservation._create("unknown")
    changed: list[_ChangedField] = []
    if not hmac.compare_digest(previous[0], digests[0]):
        changed.append("text")
    if not hmac.compare_digest(previous[1], digests[1]):
        changed.append("caption")
    return MessageRevisionObservation._create("changed" if changed else "unchanged", tuple(changed))


class MessageRevisionTracker:
    """Compare reported text/caption against a caller-accepted baseline.

    Keep one instance per trusted bot/account scope, used from one synchronous
    caller context. Remember only after the application's own acceptance policy.
    Compare never updates the baseline. This does not distinguish an edit from
    a stale/repeated event, verify identity, authenticate data or infer order/time.

    A fresh local ephemeral key protects fixed-size HMAC digests per field and
    reported chat/message pair; no content or message object is retained. This
    is not anonymization or protection against in-process access. No persistence,
    automatic eviction, timers, network I/O or cross-thread/process coordination.
    Raw strings must be valid Unicode, each at most 65536 code points/256 KiB.
    """

    __slots__ = ("_key", "_baselines", "_max_messages")

    def __init__(self, *, max_messages: int = 1024) -> None:
        if hasattr(self, "_baselines"):
            raise TypeError("The tracker is already initialized.")
        if type(max_messages) is not int:
            raise TypeError("Tracker capacity must be an exact integer.")
        if not 1 <= max_messages <= 16384:
            raise ValueError("Tracker capacity exceeds the local range.")
        self._key = secrets.token_bytes(32)
        self._max_messages = max_messages
        self._baselines: dict[tuple[int, int], tuple[bytes, bytes]] = {}

    def __copy__(self) -> MessageRevisionTracker:
        raise TypeError("Message trackers cannot be copied.")

    def __deepcopy__(self, memo: object) -> MessageRevisionTracker:
        raise TypeError("Message trackers cannot be copied.")

    def __getstate__(self) -> object:
        raise TypeError("Message trackers cannot be serialized.")

    def __reduce__(self) -> NoReturn:
        raise TypeError("Message trackers cannot be serialized.")

    def __reduce_ex__(self, protocol: object) -> NoReturn:
        raise TypeError("Message trackers cannot be serialized.")

    def __setstate__(self, state: object) -> None:
        raise TypeError("Message trackers cannot be restored.")

    def _snapshot(self, message: Message) -> tuple[tuple[int, int], tuple[bytes, bytes]]:
        if type(message) is not Message or type(message.raw) is not dict or type(message.chat) is not Chat:
            raise TypeError("Native message and destination metadata are required.")
        Message._require_ordinary_context(message)
        chat_id = _identifier(message.chat_id)
        message_id = _identifier(message.message_id)
        if message_id <= 0 and _is_telegram_bot(message._bot):
            raise ValueError("Telegram message history requires a positive message ID.")
        raw = message.raw
        if "message_id" in raw and _identifier(raw["message_id"]) != message_id:
            raise ValueError("Contradictory reported message identifier.")
        if "chat" in raw:
            chat = raw["chat"]
            if type(chat) is not dict:
                raise TypeError("Invalid reported destination chat.")
            if "id" in chat and _identifier(chat["id"]) != chat_id:
                raise ValueError("Contradictory reported destination identifier.")
        text_value = message.text
        text = _content(text_value)
        # _content accepted an exact immutable string (or None), so its bytes
        # can be reused when the same object is also present in another field.
        if "text" in raw:
            reported = raw["text"]
            if reported is not text_value and _content(reported) != text:
                raise ValueError("Contradictory reported message text.")
        caption_value = raw.get("caption")
        caption = text if caption_value is text_value else _content(caption_value)
        # Fixed domain, signed 64-bit identity, distinct field discriminator,
        # then exact missing/present tag and the entire UTF-8 field remainder.
        prefix = b"batoon-message-revision-v1\x00" + struct.pack(">qq", chat_id, message_id)

        def digest(field_tag: bytes, content: bytes | None) -> bytes:
            framed = (prefix + field_tag + b"\x00" if content is None
                      else b"".join((prefix, field_tag, b"\x01", content)))
            return hmac.digest(self._key, framed, "sha256")

        return (chat_id, message_id), (digest(b"t", text), digest(b"c", caption))

    def remember(self, message: Message) -> None:
        """Insert or replace a baseline only when the caller accepts this message.

        A full tracker raises BufferError for a new ID, without eviction.
        """
        identity, digests = self._snapshot(message)
        if identity not in self._baselines and len(self._baselines) >= self._max_messages:
            raise BufferError("Message tracker capacity reached.")
        self._baselines[identity] = digests

    def compare(self, message: Message) -> MessageRevisionObservation:
        """Compare with the last remembered baseline without modifying it."""
        identity, digests = self._snapshot(message)
        previous = self._baselines.get(identity)
        return _compare_digests(previous, digests)

    def observe(self, message: Message) -> MessageRevisionObservation:
        """Compare and replace the accepted baseline in one local operation.

        Only call after the application accepts this message. The first
        accepted observation is unknown and establishes a baseline. No order,
        time, replay, identity or authorization is inferred. compare remains
        available for inspecting an edit without accepting it.
        """
        identity, digests = self._snapshot(message)
        previous = self._baselines.get(identity)
        if previous is None and len(self._baselines) >= self._max_messages:
            raise BufferError("Message tracker capacity reached.")
        observation = _compare_digests(previous, digests)
        self._baselines[identity] = digests
        return observation

    def forget(self, *, chat_id: int, message_id: int) -> bool:
        """Remove one baseline; report whether it existed."""
        identity = (_identifier(chat_id), _identifier(message_id))
        return self._baselines.pop(identity, None) is not None

    def clear(self) -> int:
        """Remove every baseline and return the removed count."""
        removed = len(self._baselines)
        self._baselines.clear()
        return removed
