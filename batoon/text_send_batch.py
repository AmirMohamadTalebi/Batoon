"""Explicit, local progress for one sequential text-send attempt."""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from threading import Lock
from typing import Literal, NoReturn, Self

from .client import Bot, ResponseError, _check_sent_topic
from .inline_keyboard_snapshot import _MAX_ROWS, _MAX_STRING_CHARS
from .keyboard import InlineButton, InlineKeyboard, InlineRow
from .message_handle import MessageHandle
from .models import Chat, Message
from .text_chunks import split_text


TextSendBatchPhase = Literal["idle", "sending", "complete", "uncertain"]
_MAX_PARTS = 64
_MAX_CODEPOINTS = 65536
_MAX_UTF8_BYTES = 256 * 1024


def _nonblank_partition(
    text: str, *, max_chars: int, max_utf8_bytes: int | None, max_utf16_units: int | None,
) -> tuple[str, ...] | None:
    """Find a bounded lossless sendable partition of already validated text.

    For each end, a sliding window gives the smallest feasible start under
    every Unicode budget. The most recent non-whitespace character gives
    the largest start that makes the part nonblank. Both bounds move only
    forward. A monotonic deque keeps the least number of prior parts in
    that interval, yielding a minimum-count partition in O(n) time and
    O(n) storage, capped at the existing 65,536-character input limit.
    """
    if not text.strip():
        return None

    def widths(char: str) -> tuple[int, int]:
        scalar = ord(char)
        return (1 if scalar <= 0x7F else 2 if scalar <= 0x7FF else 3 if scalar <= 0xFFFF else 4,
                1 if scalar <= 0xFFFF else 2)

    fixed_window: int | None = None
    if type(text) is str:
        if max_utf8_bytes is None and max_utf16_units is None:
            fixed_window = max_chars
        elif text.isascii():
            # For ASCII each code point uses one byte and one UTF-16 unit.
            fixed_window = max_chars
            if max_utf8_bytes is not None:
                fixed_window = min(fixed_window, max_utf8_bytes)
            if max_utf16_units is not None:
                fixed_window = min(fixed_window, max_utf16_units)

    length = len(text)
    unreachable = _MAX_PARTS + 1
    counts = [unreachable] * (length + 1)
    previous = [-1] * (length + 1)
    counts[0] = 0
    eligible: deque[int] = deque()
    left = next_candidate = used_bytes = used_units = 0
    for end, char in enumerate(text, 1):
        if fixed_window is not None:
            # No width accounting is needed when the viable left boundary
            # depends only on the exact number of code points.
            left = end - fixed_window if end > fixed_window else 0
        else:
            byte_width, unit_width = widths(char)
            used_bytes += byte_width
            used_units += unit_width
            while (end - left > max_chars
                   or (max_utf8_bytes is not None and used_bytes > max_utf8_bytes)
                   or (max_utf16_units is not None and used_units > max_utf16_units)):
                byte_width, unit_width = widths(text[left])
                used_bytes -= byte_width
                used_units -= unit_width
                left += 1
        # Each possible start is added once when a new nonblank character
        # makes it eligible. Equal-cost ties use the later cut.
        if not char.isspace():
            while next_candidate < end:
                candidate = next_candidate
                next_candidate += 1
                if candidate < left or counts[candidate] >= _MAX_PARTS:
                    continue
                while eligible and counts[eligible[-1]] >= counts[candidate]:
                    eligible.pop()
                eligible.append(candidate)
        while eligible and eligible[0] < left:
            eligible.popleft()
        if eligible:
            start = eligible[0]
            counts[end] = counts[start] + 1
            previous[end] = start
    if counts[length] > _MAX_PARTS:
        return None
    parts: list[str] = []
    end = length
    while end:
        start = previous[end]
        parts.append(text[start:end])
        end = start
    return tuple(reversed(parts))


def _address_id(value: object) -> int:
    if type(value) is not int:
        raise TypeError("Text send batch IDs must be plain integers.")
    if not -(2 ** 63) <= value < 2 ** 63:
        raise ValueError("Text send batch IDs must fit signed 64-bit integers.")
    return value


def _parts_snapshot(texts: object) -> tuple[str, ...]:
    if type(texts) is not list and type(texts) is not tuple:
        raise TypeError("Text send batch requires a plain list or tuple of text parts.")
    if not 1 <= len(texts) <= _MAX_PARTS:
        raise ValueError("Text send batch requires 1 to 64 parts.")
    # Bound the snapshot even if a caller mutates its list during validation.
    raw = tuple(texts[:_MAX_PARTS + 1])
    if not 1 <= len(raw) <= _MAX_PARTS:
        raise ValueError("Text send batch requires 1 to 64 parts.")
    chars = byte_count = 0
    result: list[str] = []
    for part in raw:
        if type(part) is not str:
            raise TypeError("Text send batch requires plain string parts.")
        chars += len(part)
        if chars > _MAX_CODEPOINTS:
            raise ValueError("Text send batch exceeds its text size limit.")
        if not part.strip():
            raise ValueError("Text send batch parts must not be empty or whitespace only.")
        size: int | None = None
        try:
            size = len(part.encode("utf-8"))
        except UnicodeError:
            pass
        if size is None:
            raise ValueError("Text send batch parts must be valid UTF-8.")
        byte_count += size
        if byte_count > _MAX_UTF8_BYTES:
            raise ValueError("Text send batch exceeds its UTF-8 size limit.")
        result.append(part)
    return tuple(result)


@dataclass(frozen=True, slots=True, init=False)
class TextSendReceipt:
    """One locally completed, validated send receipt, not delivery proof."""

    part_index: int
    chat_id: int = field(repr=False)
    message_id: int = field(repr=False)

    def __init__(self) -> None:
        raise TypeError("Use TextSendBatch to obtain a text send receipt.")

    @classmethod
    def _create(cls, index: int, chat_id: int, message_id: int) -> TextSendReceipt:
        item = object.__new__(cls)
        object.__setattr__(item, "part_index", index)
        object.__setattr__(item, "chat_id", chat_id)
        object.__setattr__(item, "message_id", message_id)
        return item

    def __copy__(self) -> NoReturn:
        raise TypeError("Text send receipts cannot be copied.")

    def __deepcopy__(self, memo: object) -> NoReturn:
        raise TypeError("Text send receipts cannot be copied.")

    def __getstate__(self) -> NoReturn:
        raise TypeError("Text send receipts cannot be serialized.")

    def __setstate__(self, state: object) -> NoReturn:
        raise TypeError("Text send receipts cannot restore serialized state.")

    def __reduce__(self) -> NoReturn:
        raise TypeError("Text send receipts cannot be serialized.")

    def __reduce_ex__(self, protocol: object) -> NoReturn:
        raise TypeError("Text send receipts cannot be serialized.")


def _receipt(result: object, *, index: int, bot: Bot, chat_id: int, topic: int | None) -> TextSendReceipt:
    if type(result) is not Message or type(result.chat) is not Chat or result._bot is not bot:
        raise ResponseError("Text send batch did not receive a native message receipt.")
    if type(result.chat.id) is not int or result.chat.id != chat_id:
        raise ResponseError("Text send batch returned a message outside the requested chat.")
    message_id = result.message_id
    if type(message_id) is not int or not -(2 ** 63) <= message_id < 2 ** 63:
        raise ResponseError("Text send batch returned an invalid message ID.")
    if message_id <= 0 and bot.platform == "telegram":
        raise ResponseError("Text send batch did not receive a usable Telegram message ID.")
    # Native send_text already checks the requested destination/topic. Check
    # minimal receipt consistency too before exposing saved address metadata.
    raw = result.raw
    if type(raw) is not dict:
        raise ResponseError("Text send batch returned invalid message metadata.")
    if not Message._ordinary_context(result):
        raise ResponseError("Text send batch returned a message outside the ordinary chat context.")
    if "message_id" in raw and (type(raw["message_id"]) is not int or raw["message_id"] != message_id):
        raise ResponseError("Text send batch returned inconsistent message identity.")
    if "chat" in raw:
        reported = raw["chat"]
        if type(reported) is not dict:
            raise ResponseError("Text send batch returned invalid chat metadata.")
        if "id" in reported and (type(reported["id"]) is not int or reported["id"] != chat_id):
            raise ResponseError("Text send batch returned inconsistent chat identity.")
    _check_sent_topic("sendMessage", raw, topic)
    return TextSendReceipt._create(index, chat_id, message_id)


def _snapshot_final_keyboard(keyboard: InlineKeyboard) -> tuple[InlineRow, ...]:
    """Validate a bounded exact native keyboard and detach all its fields."""
    if type(keyboard) is not InlineKeyboard:
        raise TypeError("The final inline keyboard must be native.")
    try:
        source = keyboard._rows
    except AttributeError:
        raise ValueError("The final inline keyboard must be initialized.") from None
    if type(source) is not list:
        raise TypeError("The final inline keyboard must contain native rows.")
    if len(source) > _MAX_ROWS:
        raise ValueError("The final inline keyboard exceeds its row limit.")
    rows = tuple(source[:_MAX_ROWS + 1])
    if len(rows) > _MAX_ROWS:
        raise ValueError("The final inline keyboard exceeds its row limit.")
    detached: list[InlineRow] = []
    for row in rows:
        if type(row) is not InlineRow:
            raise TypeError("The final inline keyboard requires native rows.")
        try:
            buttons = row.buttons
        except AttributeError:
            raise ValueError("The final inline keyboard requires initialized rows.") from None
        if type(buttons) is not tuple:
            raise TypeError("The final inline keyboard requires native row buttons.")
        if not 1 <= len(buttons) <= InlineRow.MAX_BUTTONS:
            raise ValueError("The final inline keyboard has an invalid row size.")
        copied: list[InlineButton] = []
        for item in buttons:
            if type(item) is not InlineButton:
                raise TypeError("The final inline keyboard requires native buttons.")
            try:
                text, callback, url, copy_value, web_app, disabled, style = (
                    item.text, item.callback_data, item.url, item.copy_value,
                    item.web_app_url, item.is_disabled, item.style,
                )
            except AttributeError:
                raise ValueError("The final inline keyboard requires initialized buttons.") from None
            if type(text) is not str or type(disabled) is not bool:
                raise TypeError("The final inline keyboard has invalid button fields.")
            for value in (text, callback, url, copy_value, web_app, style):
                if value is not None:
                    if type(value) is not str:
                        raise TypeError("The final inline keyboard requires plain text fields.")
                    if len(value) > _MAX_STRING_CHARS:
                        raise ValueError("The final inline keyboard exceeds its text limit.")
            # Reconstruct first, so a mutated/forged button with contradictory
            # actions cannot silently pick a single action during to_dict().
            copied.append(InlineButton(
                text, callback_data=callback, url=url, copy_value=copy_value,
                web_app_url=web_app, is_disabled=disabled, style=style,
            ))
        detached.append(InlineRow(*copied))
    # The same native snapshot parser enforces the per-field and aggregate
    # UTF-8 limits, including its exact wire-action shape.
    checked = InlineKeyboard.from_dict(InlineKeyboard(*detached).to_dict())
    return tuple(checked._rows)


@dataclass(frozen=True, slots=True)
class TextSendProgress:
    """One immutable count-only view of a local send, not delivery confirmation."""

    phase: TextSendBatchPhase
    planned_count: int
    attempted_count: int
    completed_count: int


@dataclass(frozen=True, slots=True, init=False)
class TextSendPreview:
    """Exact idle text plan and final-keyboard position, without target data.

    Reading parts explicitly exposes the caller's prepared text. Repr omits
    it. The immutable snapshot may outlive the batch's attempt if the caller
    retains it; it is not a send, delivery or retry receipt.
    """

    parts: tuple[str, ...] = field(repr=False)
    final_inline_keyboard_part_index: int | None

    def __init__(self) -> None:
        raise TypeError("Use TextSendBatch.preview() to obtain a preview.")

    @property
    def part_count(self) -> int:
        return len(self.parts)

    @classmethod
    def _create(cls, parts: tuple[str, ...], final_index: int | None) -> TextSendPreview:
        result = object.__new__(cls)
        object.__setattr__(result, "parts", parts)
        object.__setattr__(result, "final_inline_keyboard_part_index", final_index)
        return result

    def __copy__(self) -> TextSendPreview:
        return self

    def __deepcopy__(self, memo: object) -> TextSendPreview:
        return self

    def __reduce_ex__(self, protocol: object) -> NoReturn:
        raise TypeError("Text send previews cannot be serialized.")

    def __setstate__(self, state: object) -> NoReturn:
        raise TypeError("Text send previews cannot be restored.")


class TextSendBatch:
    """One explicit, sequential attempt to send already prepared text parts.

    Local bounds are 1..64 parts, aggregate 65536 code points/256 KiB UTF-8;
    this is not a Bale service-size guarantee. All parts must be nonblank.
    The constructor accepts prepared parts; from_text() explicitly splits text.
    Every part uses the same optional explicit reply ID, not a reply chain.
    An optional native final_inline_keyboard is sent only with the last planned
    part; it is validated and detached up front. No implicit sending, markup,
    target, authorization or retry is provided.
    Use a single native Bot on its owning async loop. A failed or cancelled
    attempt may already have reached the service: inspect local progress,
    do not infer remote delivery or automatically recreate the batch.
    """

    __slots__ = ("_lock", "_bot", "_chat", "_topic", "_reply", "_parts", "_planned", "_phase", "_attempted", "_receipts", "_final_inline_keyboard")

    def __init__(
        self, bot: Bot, *, chat_id: int, texts: list[str] | tuple[str, ...], thread_id: int | None = None,
        reply_to_message_id: int | None = None, final_inline_keyboard: InlineKeyboard | None = None,
    ) -> None:
        if hasattr(self, "_lock"):
            raise TypeError("TextSendBatch cannot be initialized more than once.")
        if type(bot) is not Bot:
            raise TypeError("TextSendBatch requires a native Bot.")
        chat = _address_id(chat_id)
        topic = None if thread_id is None else _address_id(thread_id)
        reply = None if reply_to_message_id is None else _address_id(reply_to_message_id)
        if reply is not None and reply <= 0 and bot.platform == "telegram":
            raise ValueError("Telegram text send batch reply_to_message_id must be positive.")
        parts = _parts_snapshot(texts)
        if final_inline_keyboard is not None and type(self) is not TextSendBatch:
            raise TypeError("A final inline keyboard requires a native TextSendBatch.")
        if type(self) is TextSendBatch:
            self._final_inline_keyboard = (None if final_inline_keyboard is None
                                           else _snapshot_final_keyboard(final_inline_keyboard))
        self._lock = Lock()
        self._bot = bot
        self._chat = chat
        self._topic = topic
        self._reply = reply
        self._parts = parts
        self._planned = len(parts)
        self._phase: TextSendBatchPhase = "idle"
        self._attempted = 0
        self._receipts: list[TextSendReceipt] = []

    @classmethod
    def from_text(
        cls, bot: Bot, *, chat_id: int, text: str, max_chars: int,
        max_utf8_bytes: int | None = None, max_utf16_units: int | None = None,
        thread_id: int | None = None, reply_to_message_id: int | None = None,
        final_inline_keyboard: InlineKeyboard | None = None,
    ) -> Self:
        """Prepare losslessly split text for a later explicit send attempt.

        Use caller-chosen Unicode budgets, not service-size limits. The
        batch requires 1..64 nonblank chunks. When the ordinary native
        split creates whitespace-only parts or exceeds the part-count cap,
        try a bounded, lossless nonblank partition under the same limits.
        Existing accepted splits remain unchanged. Reject if no sendable
        partition exists;
        nothing is trimmed or discarded, and no markup or grapheme
        guarantee is made for the split itself. An explicitly supplied native
        final_inline_keyboard is detached and sent only with the final planned
        part. This opt-in is native TextSendBatch only, not a custom subclass
        construction contract.
        """
        if type(bot) is not Bot:
            raise TypeError("TextSendBatch requires a native Bot.")
        chat = _address_id(chat_id)
        topic = None if thread_id is None else _address_id(thread_id)
        reply = None if reply_to_message_id is None else _address_id(reply_to_message_id)
        if reply is not None and reply <= 0 and bot.platform == "telegram":
            raise ValueError("Telegram text send batch reply_to_message_id must be positive.")
        parts = split_text(text, max_chars=max_chars, max_utf8_bytes=max_utf8_bytes,
                           max_utf16_units=max_utf16_units)
        # Preserve ordinary accepted plans, existing rejection order when
        # no fallback exists, and the legacy subclass construction seam.
        if cls is TextSendBatch and (len(parts) > _MAX_PARTS or any(not part.strip() for part in parts)):
            balanced = _nonblank_partition(
                text, max_chars=max_chars, max_utf8_bytes=max_utf8_bytes,
                max_utf16_units=max_utf16_units,
            )
            if balanced is not None:
                parts = balanced
        if final_inline_keyboard is not None:
            if cls is not TextSendBatch:
                raise TypeError("A final inline keyboard requires a native TextSendBatch.")
            return cls(bot, chat_id=chat, texts=parts, thread_id=topic,
                       reply_to_message_id=reply, final_inline_keyboard=final_inline_keyboard)
        if reply is None:
            return cls(bot, chat_id=chat, texts=parts, thread_id=topic)
        return cls(bot, chat_id=chat, texts=parts, thread_id=topic, reply_to_message_id=reply)

    @property
    def phase(self) -> TextSendBatchPhase:
        with self._lock:
            return self._phase

    @property
    def attempted_count(self) -> int:
        """Local send invocations begun, not wire or delivery acknowledgements."""
        with self._lock:
            return self._attempted

    @property
    def progress(self) -> TextSendProgress:
        """Read phase and all local counts together without text, IDs or I/O."""
        with self._lock:
            return TextSendProgress(self._phase, self._planned, self._attempted, len(self._receipts))

    def preview(self) -> TextSendPreview:
        """Inspect the actual native text plan before the first send attempt.

        Return the already prepared parts, including any nonblank rebalance,
        and the zero-based final-inline-keyboard part index or None. No
        keyboard content, destination, I/O, re-splitting or mutation occurs.
        Once an attempt starts, preview is unavailable; the batch retains its
        existing progress/receipt behavior and releases planned text when the
        attempt ends. Previously returned previews remain caller-owned.
        """
        if type(self) is not TextSendBatch:
            raise TypeError("Text send preview requires a native TextSendBatch.")
        with self._lock:
            if self._phase != "idle":
                raise RuntimeError("Text send batch preview is only available before an attempt.")
            final_index = len(self._parts) - 1 if self._final_inline_keyboard is not None else None
            return TextSendPreview._create(self._parts, final_index)

    @property
    def receipts(self) -> tuple[TextSendReceipt, ...]:
        """Immutable snapshot of locally completed, validated receipts."""
        with self._lock:
            return tuple(self._receipts)

    @property
    def completed_handles(self) -> tuple[MessageHandle, ...]:
        """Create native saved addresses for the locally completed receipts.

        Capture the existing validated receipts together, even during a send
        or after a partial failure. Each address binds the original Bot and
        requested chat/topic, but the returned message ID for that completed
        part (not the batch's original reply target). A None topic remains
        unspecified; no additional remote metadata is inferred.

        This is a local snapshot, not delivery or current-existence proof.
        No edit, deletion, cleanup, resend or other request takes place.
        """
        with self._lock:
            receipts = tuple(self._receipts)
            bot, topic = self._bot, self._topic
        # Construct the detached addresses outside the lock. The native
        # handle validates address types/limits without network access.
        return tuple(
            MessageHandle(bot, chat_id=receipt.chat_id, message_id=receipt.message_id, thread_id=topic)
            for receipt in receipts
        )

    def __repr__(self) -> str:
        with self._lock:
            return f"TextSendBatch(phase={self._phase!r}, attempted={self._attempted}, completed={len(self._receipts)})"

    async def send(self) -> tuple[TextSendReceipt, ...]:
        """Reserve this batch once; stop on first error and propagate it unchanged."""
        with self._lock:
            if self._phase != "idle":
                raise RuntimeError("Text send batch has already been attempted.")
            self._phase = "sending"
            parts = self._parts
            # Only native instances ever have opt-in metadata. A legacy
            # subclass continues to use its original dynamic accesses.
            final_rows = self._final_inline_keyboard if type(self) is TextSendBatch else None
        try:
            for index, text in enumerate(parts):
                with self._lock:
                    self._attempted += 1
                if final_rows is not None and index == len(parts) - 1:
                    params: dict[str, InlineKeyboard | int] = {
                        "reply_markup": InlineKeyboard(*final_rows),
                    }
                    if self._topic is not None:
                        params["message_thread_id"] = self._topic
                    if self._reply is not None:
                        params["reply_to_message_id"] = self._reply
                    sent = await self._bot.send_text(self._chat, text, **params)
                elif self._reply is None:
                    if self._topic is None:
                        sent = await self._bot.send_text(self._chat, text)
                    else:
                        sent = await self._bot.send_text(self._chat, text, message_thread_id=self._topic)
                elif self._topic is None:
                    sent = await self._bot.send_text(self._chat, text, reply_to_message_id=self._reply)
                else:
                    sent = await self._bot.send_text(
                        self._chat, text, message_thread_id=self._topic, reply_to_message_id=self._reply
                    )
                receipt = _receipt(sent, index=index, bot=self._bot, chat_id=self._chat, topic=self._topic)
                with self._lock:
                    if any(previous.message_id == receipt.message_id for previous in self._receipts):
                        raise ResponseError("Text send batch returned duplicate message IDs.")
                    self._receipts.append(receipt)
        except BaseException:
            with self._lock:
                self._phase = "uncertain"
                self._parts = ()
                if type(self) is TextSendBatch:
                    self._final_inline_keyboard = None
            raise
        with self._lock:
            self._phase = "complete"
            self._parts = ()
            if type(self) is TextSendBatch:
                self._final_inline_keyboard = None
            return tuple(self._receipts)

    def __copy__(self) -> NoReturn:
        raise TypeError("Text send batches cannot be copied.")

    def __deepcopy__(self, memo: object) -> NoReturn:
        raise TypeError("Text send batches cannot be copied.")

    def __getstate__(self) -> NoReturn:
        raise TypeError("Text send batches cannot be serialized.")

    def __setstate__(self, state: object) -> NoReturn:
        raise TypeError("Text send batches cannot restore serialized state.")

    def __reduce__(self) -> NoReturn:
        raise TypeError("Text send batches cannot be serialized.")

    def __reduce_ex__(self, protocol: object) -> NoReturn:
        raise TypeError("Text send batches cannot be serialized.")
