from __future__ import annotations

from collections.abc import Callable
from typing import Any

from .models import Message, _media_size


class MessageFilter:
    __slots__ = ("_predicate",)

    def __init__(self, matches: Callable[[Message], bool]) -> None:
        self._predicate = matches

    def matches(self, message: Message) -> bool:
        return self._predicate(message)

    def __and__(self, other: MessageFilter) -> MessageFilter:
        if not isinstance(other, MessageFilter):
            return NotImplemented
        return MessageFilter(lambda message: self.matches(message) and other.matches(message))

    def __or__(self, other: MessageFilter) -> MessageFilter:
        if not isinstance(other, MessageFilter):
            return NotImplemented
        return MessageFilter(lambda message: self.matches(message) or other.matches(message))

    def __invert__(self) -> MessageFilter:
        return MessageFilter(lambda message: not self.matches(message))


class _TextFilter(MessageFilter):
    __slots__ = ("_get_value",)

    def __init__(self, get_value: Callable[[Message], str | None]) -> None:
        self._get_value = get_value
        super().__init__(lambda message: isinstance(get_value(message), str))

    def __call__(
        self, value: str | None = None, *, contains: str | None = None,
        starts_with: str | None = None, ends_with: str | None = None,
        ignore_case: bool = False,
    ) -> MessageFilter:
        """Match all supplied literal text conditions, optionally ignoring case."""
        for name, pattern in (("value", value), ("contains", contains),
                              ("starts_with", starts_with), ("ends_with", ends_with)):
            if pattern is not None and not isinstance(pattern, str):
                raise TypeError(f"{name} must be a string or None.")
        if type(ignore_case) is not bool:
            raise TypeError("ignore_case must be a boolean.")

        def normalize(text: str) -> str:
            return text.casefold() if ignore_case else text

        def matches(message: Message) -> bool:
            content = self._get_value(message)
            if not isinstance(content, str):
                return False
            actual = normalize(content)
            return (
                (value is None or actual == normalize(value))
                and (contains is None or normalize(contains) in actual)
                and (starts_with is None or actual.startswith(normalize(starts_with)))
                and (ends_with is None or actual.endswith(normalize(ends_with)))
            )

        return MessageFilter(matches)


text = _TextFilter(lambda message: message.text)
caption = _TextFilter(lambda message: message.caption)


def emoji(value: str) -> MessageFilter:
    """Match the exact supplied emoji sequence as the whole message text."""
    return text(value)


def _id_allowlist(ids: tuple[int, ...]) -> frozenset[int]:
    if any(type(value) is not int for value in ids):
        raise TypeError("Allowlist IDs must be integers.")
    return frozenset(ids)


def chat_id(value: int) -> MessageFilter:
    if type(value) is not int:
        raise TypeError("Chat ID must be an integer.")
    return chat_ids(value)


def chat_ids(*ids: int) -> MessageFilter:
    """Match any listed chat ID; an empty list matches nothing."""
    allowed = _id_allowlist(ids)

    def matches(message: Message) -> bool:
        chat = message.chat.id
        return type(chat) is int and chat in allowed

    return MessageFilter(matches)


def thread_id(value: int) -> MessageFilter:
    if type(value) is not int:
        raise TypeError("Thread ID must be an integer.")
    return MessageFilter(lambda message: message.message_thread_id == value)


def chat_type(value: str) -> MessageFilter:
    return MessageFilter(lambda message: message.chat.type == value)


contact = MessageFilter(lambda message: message.contact is not None)
location = MessageFilter(lambda message: message.location is not None)
web_app_data = MessageFilter(lambda message: message.web_app_data is not None)
new_chat_members = MessageFilter(lambda message: bool(message.new_chat_members))
left_chat_member = MessageFilter(lambda message: message.left_chat_member is not None)
forum_topic_created = MessageFilter(lambda message: message.forum_topic_created is not None)
has_sender = MessageFilter(lambda message: message.sender is not None)


def sender_id(value: int) -> MessageFilter:
    if type(value) is not int:
        raise TypeError("Sender ID must be an integer.")

    def matches(message: Message) -> bool:
        sender = message.sender
        return sender is not None and sender.id == value

    return MessageFilter(matches)


def sender_ids(*ids: int) -> MessageFilter:
    """Match any listed user sender ID; an empty list matches nothing."""
    allowed = _id_allowlist(ids)

    def matches(message: Message) -> bool:
        sender = message.sender
        return sender is not None and type(sender.id) is int and sender.id in allowed

    return MessageFilter(matches)


def reply_to(condition: MessageFilter) -> MessageFilter:
    def matches(message: Message) -> bool:
        original = message.reply_to_message
        return original is not None and condition.matches(original)

    return MessageFilter(matches)


class _MediaFilter(MessageFilter):
    def __init__(self, field: str, *extra_fields: str) -> None:
        super().__init__(self._matches_media)
        self._field = field
        self._fields = {"file_size", "file_id", "file_unique_id", *extra_fields}

    def _matches_media(self, message: Message) -> bool:
        return self._get_media(message) is not None

    def _get_media(self, message: Message) -> dict[str, Any] | None:
        raw = message.raw
        media = raw.get(self._field)
        if self._field == "document" and isinstance(raw.get("animation"), dict):
            return None
        if self._field == "photo":
            return max(
                message._photo_items(),
                key=lambda item: item["width"] * item["height"],
                default=None,
            )
        return media if isinstance(media, dict) else None

    def __call__(
        self, *, min_size: int | None = None, max_size: int | None = None,
        min_duration: int | None = None, max_duration: int | None = None,
        min_width: int | None = None, max_width: int | None = None,
        min_height: int | None = None, max_height: int | None = None,
        mime_type: str | None = None, file_name: str | None = None,
        file_id: str | None = None, file_unique_id: str | None = None,
        caption: str | None = None, title: str | None = None,
        sticker_type: str | None = None,
    ) -> MessageFilter:
        bounds = (
            ("file_size", min_size, max_size), ("duration", min_duration, max_duration),
            ("width", min_width, max_width), ("height", min_height, max_height),
        )
        equalities = {
            "mime_type": mime_type, "file_name": file_name, "file_id": file_id,
            "file_unique_id": file_unique_id, "title": title, "type": sticker_type,
        }
        required = {key for key, low, high in bounds if low is not None or high is not None}
        required.update(key for key, value in equalities.items() if value is not None)
        if unsupported := required - self._fields:
            raise ValueError(f"{self._field} does not support: {', '.join(sorted(unsupported))}")
        for key, low, high in bounds:
            if (low is not None and type(low) is not int) or (high is not None and type(high) is not int):
                raise TypeError(f"{key} bounds must be integers.")
            if (low is not None and low < 0) or (high is not None and high < 0):
                raise ValueError(f"{key} bounds must be non-negative.")
            if low is not None and high is not None and low > high:
                raise ValueError(f"{key} minimum cannot exceed its maximum.")
        for key, value in (*equalities.items(), ("caption", caption)):
            if value is not None and not isinstance(value, str):
                raise TypeError(f"{key} must be a string.")

        def matches(message: Message) -> bool:
            data = self._get_media(message)
            if data is None or (caption is not None and message.caption != caption):
                return False
            for key, low, high in bounds:
                if low is None and high is None:
                    continue
                value = _media_size(data) if self._field == "photo" and key == "file_size" else data.get(key)
                if type(value) is not int or (low is not None and value < low) or (
                    high is not None and value > high
                ):
                    return False
            return all(data.get(key) == value for key, value in equalities.items() if value is not None)

        return MessageFilter(matches)


photo = _MediaFilter("photo", "width", "height")
video = _MediaFilter("video", "duration", "width", "height", "mime_type", "file_name")
animation = _MediaFilter("animation", "duration", "width", "height", "mime_type", "file_name")
audio = _MediaFilter("audio", "duration", "mime_type", "file_name", "title")
voice = _MediaFilter("voice", "duration", "mime_type")
document = _MediaFilter("document", "mime_type", "file_name")
sticker = _MediaFilter("sticker", "width", "height", "type")
