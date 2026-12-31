"""Opt-in local reported actor/chat admission budget, not service throttling."""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from time import monotonic_ns
from types import MemberDescriptorType
from typing import Any, Literal, NoReturn, cast

from .client import Bot
from .models import CallbackQuery, Chat, Message, Update, _context_message_coordinates, _telegram_identity_raw

_AdmissionStatus = Literal["permitted", "limited", "no_current_actor", "capacity"]
_BudgetStatus = Literal["permitted", "limited", "capacity"]
_SECOND = 1_000_000_000
_NATIVE_CALLBACK_BOT_SLOT: object = CallbackQuery.__dict__["_bot"]


def _identifier(value: object) -> int:
    if type(value) is not int:
        raise TypeError("An exact integer identifier is required.")
    if not -(2**63) <= value < 2**63:
        raise ValueError("Identifier exceeds the local integer range.")
    return value


def _limit(value: object, maximum: int) -> int:
    if type(value) is not int:
        raise TypeError("Rate gate limits must be exact integers.")
    if not 1 <= value <= maximum:
        raise ValueError("Rate gate limit exceeds the local range.")
    return value


def _read_clock(watermark: int | None) -> int:
    now = monotonic_ns()
    if type(now) is not int or not 0 <= now < 2**63 or (watermark is not None and now < watermark):
        raise ValueError("Invalid local monotonic clock reading.")
    return now


def _native_callback_has_sender_chat(
    event: Message | CallbackQuery, raw: dict[str, Any], *, native_slot_at_entry: bool,
) -> bool:
    # Called only on the legacy Bale branch after validating native raw
    # dictionary storage. Do not add arbitrary equality/hash calls for
    # existing unknown keys just to check a newly recognized marker.
    if (not native_slot_at_entry or type(event) is not CallbackQuery
            or type(_NATIVE_CALLBACK_BOT_SLOT) is not MemberDescriptorType
            or CallbackQuery.__dict__.get("_bot") is not _NATIVE_CALLBACK_BOT_SLOT):
        return False
    for key, value in dict.items(raw):
        if type(key) is str and key == "sender_chat" and value is not None:
            # No extra descriptor invocation on an adapted callback, or
            # even a native callback without the new marker. Read only the
            # captured native slot, not any replacement __get__ hook.
            try:
                slot = cast(MemberDescriptorType, _NATIVE_CALLBACK_BOT_SLOT)
                return type(slot.__get__(event, CallbackQuery)) is Bot
            except AttributeError:
                return False
    return False


@dataclass(frozen=True, slots=True, init=False)
class MessageRateDecision:
    """Local admission status, with a rounded-up wait only when limited."""

    status: _AdmissionStatus
    retry_after_seconds: int | None

    def __init__(self) -> None:
        raise TypeError("Use MessageRateGate to obtain an admission decision.")

    @classmethod
    def _create(
        cls, status: _AdmissionStatus, retry_after_seconds: int | None = None,
    ) -> MessageRateDecision:
        result = object.__new__(cls)
        object.__setattr__(result, "status", status)
        object.__setattr__(result, "retry_after_seconds", retry_after_seconds)
        return result

    def __copy__(self) -> MessageRateDecision:
        return self

    def __deepcopy__(self, memo: object) -> MessageRateDecision:
        return self

    def __reduce_ex__(self, protocol: object) -> NoReturn:
        raise TypeError("Rate gate decisions cannot be serialized.")

    def __setstate__(self, state: object) -> None:
        raise TypeError("Rate gate decisions cannot be restored.")


@dataclass(frozen=True, slots=True)
class MessageRateBudget:
    """Detached local rate budget; never a reservation, service quota or permission."""

    status: _BudgetStatus
    limit: int
    used: int | None
    remaining: int | None
    next_expiry_after_seconds: int | None


class MessageRateGate:
    """Admit a bounded number of local calls per reported current user/chat.

    Use a separate instance for each caller-owned bot/account and route policy,
    in a single synchronous caller context. Call only where the application
    decides admission is relevant; reported IDs do not authenticate or
    authorize the caller. This is neither a service limit nor bot-wide,
    cross-thread/process/distributed/restart protection. No sleep, scheduling,
    network, replies, dispatch, replay detection, or automatic active eviction.

    Only permitted calls consume an event. At the exact window boundary the
    event expires. A limited decision's wait is rounded up to whole seconds and
    is only a local estimate, not a reservation or guarantee of next admission.
    Expired keys unrelated to the current actor are removed by explicit prune.
    Local clock readings must be nondecreasing nonnegative signed64 nanoseconds.
    """

    __slots__ = ("_max_events", "_window_ns", "_max_keys", "_events", "_watermark")

    def __init__(self, *, max_events: int, window_seconds: int, max_keys: int = 512) -> None:
        if hasattr(self, "_events"):
            raise TypeError("The rate gate is already initialized.")
        events = _limit(max_events, 128)
        window = _limit(window_seconds, 86400)
        keys = _limit(max_keys, 4096)
        if events * keys > 65536:
            raise ValueError("Combined rate gate event limit is too large.")
        self._max_events = events
        self._window_ns = window * _SECOND
        self._max_keys = keys
        self._events: dict[tuple[int, int], deque[int]] = {}
        self._watermark: int | None = None

    def __copy__(self) -> MessageRateGate:
        raise TypeError("Rate gates cannot be copied.")

    def __deepcopy__(self, memo: object) -> MessageRateGate:
        raise TypeError("Rate gates cannot be copied.")

    def __getstate__(self) -> object:
        raise TypeError("Rate gates cannot be serialized.")

    def __reduce__(self) -> NoReturn:
        raise TypeError("Rate gates cannot be serialized.")

    def __reduce_ex__(self, protocol: object) -> NoReturn:
        raise TypeError("Rate gates cannot be serialized.")

    def __setstate__(self, state: object) -> None:
        raise TypeError("Rate gates cannot be restored.")

    def _now(self) -> int:
        now = _read_clock(self._watermark)
        self._watermark = now
        return now

    def _expire(self, events: deque[int], now: int) -> None:
        cutoff = now - self._window_ns
        while events and events[0] <= cutoff:
            events.popleft()

    def admit(self, message: Message) -> MessageRateDecision:
        """Check and consume one local admission, without running any handler."""
        if type(message) is not Message or type(message.raw) is not dict or type(message.chat) is not Chat:
            raise TypeError("Native message and destination metadata are required.")
        telegram, telegram_raw = _telegram_identity_raw(message, Message)
        if telegram and (telegram_raw is None or _context_message_coordinates(message) is None):
            return MessageRateDecision._create("no_current_actor")
        if not Message._ordinary_context(message):
            return MessageRateDecision._create("no_current_actor")
        chat_id = _identifier(message.chat_id)
        raw = message.raw
        if "chat" in raw:
            chat = raw["chat"]
            if type(chat) is not dict:
                raise TypeError("Invalid reported destination chat.")
            if "id" in chat and _identifier(chat["id"]) != chat_id:
                raise ValueError("Contradictory reported destination identifier.")
        if telegram:
            actor = message.sender
            if actor is None:
                return MessageRateDecision._create("no_current_actor")
            user_id = actor.id
        else:
            sender = raw.get("from")
            if raw.get("sender_chat") is not None or type(sender) is not dict:
                return MessageRateDecision._create("no_current_actor")
            reported_id = sender.get("id")
            if type(reported_id) is not int or not -(2**63) <= reported_id < 2**63:
                return MessageRateDecision._create("no_current_actor")
            user_id = reported_id
        return MessageRateGate._admit_key(self, chat_id, user_id)

    def admit_callback(self, callback: CallbackQuery) -> MessageRateDecision:
        """Consume the same local bucket for a reported clicker and attached chat.

        Only a usable attached message supplies the chat; never use its author
        as the clicker. Missing/malformed metadata consumes nothing. For a
        native Bale callback, a non-null outer sender_chat does not establish
        a current user actor; an attached message's author is separate. This
        is not callback authentication, acknowledgement, replay or a service limit.
        """
        native_slot_at_entry = CallbackQuery.__dict__.get("_bot") is _NATIVE_CALLBACK_BOT_SLOT
        if type(callback) is not CallbackQuery or type(callback.raw) is not dict:
            raise TypeError("Native callback metadata is required.")
        telegram, telegram_raw = _telegram_identity_raw(callback, CallbackQuery)
        if telegram:
            if telegram_raw is None or "sender_chat" in telegram_raw:
                return MessageRateDecision._create("no_current_actor")
            actor = callback.sender
            message = callback.message
            if actor is None or _context_message_coordinates(message) is None:
                return MessageRateDecision._create("no_current_actor")
            user_id = actor.id
        else:
            raw = callback.raw
            sender = raw.get("from")
            if type(sender) is not dict:
                return MessageRateDecision._create("no_current_actor")
            # A native Bale callback reports a User as its clicker. An
            # outer sender_chat cannot establish that the fallback User
            # clicked; the attached message's sender_chat is separate.
            # Preserve the legacy Bale interpretation of explicit null.
            if _native_callback_has_sender_chat(callback, raw, native_slot_at_entry=native_slot_at_entry):
                return MessageRateDecision._create("no_current_actor")
            reported_id = sender.get("id")
            if type(reported_id) is not int or not -(2**63) <= reported_id < 2**63:
                return MessageRateDecision._create("no_current_actor")
            user_id = reported_id
            attached = raw.get("message")
            if type(attached) is not dict or type(attached.get("chat")) is not dict:
                return MessageRateDecision._create("no_current_actor")
            message = callback.message
        if type(message) is not Message or type(message.chat) is not Chat or type(message.message_id) is not int:
            return MessageRateDecision._create("no_current_actor")
        chat_id = message.chat_id
        if type(chat_id) is not int or not -(2**63) <= chat_id < 2**63:
            return MessageRateDecision._create("no_current_actor")
        return MessageRateGate._admit_key(self, chat_id, user_id)

    def admit_update(self, update: Update) -> MessageRateDecision:
        """Consume the same local actor/chat budget from a native Update."""
        key = MessageRateGate._update_key(update)
        if key is None:
            return MessageRateDecision._create("no_current_actor")
        return MessageRateGate._admit_key(self, *key)

    def inspect_update(self, update: Update) -> MessageRateDecision:
        """Preview the same reported actor/chat budget without spending it.

        Does not allocate, prune or advance the clock watermark. A permitted
        preview is not a reservation, authorization or promise of admission.
        """
        key = MessageRateGate._update_key(update)
        if key is None:
            return MessageRateDecision._create("no_current_actor")
        return MessageRateGate.inspect(self, chat_id=key[0], user_id=key[1])

    @staticmethod
    def _update_key(update: Update) -> tuple[int, int] | None:
        native_slot_at_entry = CallbackQuery.__dict__.get("_bot") is _NATIVE_CALLBACK_BOT_SLOT
        if type(update) is not Update:
            raise TypeError("A native Update is required.")
        context = Update.context(update)
        if context is None or context.kind not in ("message", "edited_message", "callback_query"):
            return None
        chat_id, user_id = context.chat_id, context.sender_id
        if (
            type(chat_id) is not int or not -(2**63) <= chat_id < 2**63
            or type(user_id) is not int or not -(2**63) <= user_id < 2**63
            or context.sender_chat_id is not None
        ):
            return None
        event: Message | CallbackQuery | None
        if context.kind == "callback_query":
            event = update.callback_query
        else:
            event = update.message if context.kind == "message" else update.edited_message
        if event is None or type(event.raw) is not dict:
            return None
        telegram, telegram_raw = _telegram_identity_raw(
            event, CallbackQuery if context.kind == "callback_query" else Message,
        )
        if telegram:
            if telegram_raw is None or "sender_chat" in telegram_raw:
                return None
            actor = event.sender
            if actor is None or actor.id != user_id:
                return None
            return chat_id, user_id
        raw = event.raw
        sender = raw.get("from")
        if type(sender) is not dict or type(sender.get("id")) is not int or sender["id"] != user_id:
            return None
        if context.kind == "callback_query":
            if _native_callback_has_sender_chat(event, raw, native_slot_at_entry=native_slot_at_entry):
                return None
            attached = raw.get("message")
            if type(attached) is not dict or type(attached.get("chat")) is not dict:
                return None
        elif raw.get("sender_chat") is not None:
            return None
        return chat_id, user_id

    def _admit_key(self, chat_id: int, user_id: int) -> MessageRateDecision:
        now = self._now()
        key = (chat_id, user_id)
        events = self._events.get(key)
        if events is None:
            if len(self._events) >= self._max_keys:
                return MessageRateDecision._create("capacity")
            self._events[key] = deque((now,))
            return MessageRateDecision._create("permitted")
        self._expire(events, now)
        if len(events) >= self._max_events:
            remaining = events[0] + self._window_ns - now
            return MessageRateDecision._create("limited", (remaining + _SECOND - 1) // _SECOND)
        events.append(now)
        return MessageRateDecision._create("permitted")

    def inspect(self, *, chat_id: int, user_id: int) -> MessageRateDecision:
        """Preview a known actor/chat's current local budget without consuming it."""
        key = (_identifier(chat_id), _identifier(user_id))
        now = _read_clock(self._watermark)
        events = self._events.get(key)
        if events is None:
            if len(self._events) >= self._max_keys:
                return MessageRateDecision._create("capacity")
            return MessageRateDecision._create("permitted")
        cutoff = now - self._window_ns
        # The public writer only appends in monotonic order after expiring
        # old entries and checking the cap. A full deque is limited only if
        # its oldest entry is still live; any expiry frees at least one slot.
        if type(events) is deque:
            count = len(events)
            if count <= self._max_events:
                if count == self._max_events and events[0] > cutoff:
                    remaining = events[0] + self._window_ns - now
                    return MessageRateDecision._create("limited", (remaining + _SECOND - 1) // _SECOND)
                return MessageRateDecision._create("permitted")
        # Defensive compatibility for an overlength or custom private
        # replacement. Preserve the old traversal rather than infer its
        # ordering or invoke its length/index hooks.
        live = 0
        oldest: int | None = None
        for stamp in events:
            if stamp > cutoff:
                live += 1
                if oldest is None:
                    oldest = stamp
        if live >= self._max_events and oldest is not None:
            remaining = oldest + self._window_ns - now
            return MessageRateDecision._create("limited", (remaining + _SECOND - 1) // _SECOND)
        return MessageRateDecision._create("permitted")

    def inspect_budget(self, *, chat_id: int, user_id: int) -> MessageRateBudget:
        """Read counts and the earliest live admission's local expiry estimate.

        Does not allocate a key, prune, consume, or advance the clock watermark.
        Expiry is rounded up; a permitted snapshot can still admit now. For a
        missing key blocked by capacity, counts/expiry are unknown, not zero
        quota. Caller-known identifiers do not authenticate the actor.
        """
        key = (_identifier(chat_id), _identifier(user_id))
        now = _read_clock(self._watermark)
        events = self._events.get(key)
        limit = self._max_events
        if events is None:
            if len(self._events) >= self._max_keys:
                return MessageRateBudget("capacity", limit, None, None, None)
            return MessageRateBudget("permitted", limit, 0, limit, None)
        cutoff = now - self._window_ns
        live = 0
        oldest: int | None = None
        if type(events) is not deque or len(events) > limit:
            # Defensive private replacement: match inspect's old traversal;
            # public writes cannot produce this state.
            for stamp in events:
                if stamp > cutoff:
                    live += 1
                    if oldest is None:
                        oldest = stamp
        elif events and events[0] > cutoff:
            live, oldest = len(events), events[0]
        elif events and events[-1] > cutoff:
            # All-live/all-expired are constant time. Only a mixed window
            # needs traversal; monotonic order lets us stop at first expiry.
            for stamp in reversed(events):
                if stamp <= cutoff:
                    break
                live += 1
                oldest = stamp
        remaining = max(0, limit - live)
        expiry = ((oldest + self._window_ns - now + _SECOND - 1) // _SECOND
                  if oldest is not None else None)
        return MessageRateBudget("permitted" if remaining else "limited", limit, live, remaining, expiry)

    def prune(self) -> int:
        """Remove expired admissions and empty actor keys; return removed key count."""
        now = self._now()
        empty = []
        for key, events in self._events.items():
            self._expire(events, now)
            if not events:
                empty.append(key)
        for key in empty:
            del self._events[key]
        return len(empty)

    def forget(self, *, chat_id: int, user_id: int) -> bool:
        """Explicitly remove one reported actor/chat's admissions."""
        key = (_identifier(chat_id), _identifier(user_id))
        return self._events.pop(key, None) is not None
