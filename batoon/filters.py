from __future__ import annotations

import re
import unicodedata
from collections.abc import Callable
from inspect import CO_VARARGS, CORO_CREATED, getcoroutinestate, isawaitable
from types import AsyncGeneratorType, CoroutineType, FunctionType, GeneratorType, MethodType
from typing import Any, Literal, TypeGuard, cast, get_args

from ._persian_letters import _fold_persian_letters
from .locale import _normalized_tag
from .models import Chat, Message, User, WebAppData, _MediaKind, _bounded_command_target, _command_text_parts, _context_message_coordinates, _media_size, _valid_wire_identifier


def _sync_filter_result(result: object) -> bool:
    # The dispatch and predicate callers have already checked exact bools.
    # Async generators are truthy, but are not awaitable or synchronous decisions.
    if isawaitable(result) or type(result) is AsyncGeneratorType:
        if type(result) is CoroutineType and getcoroutinestate(result) == CORO_CREATED:
            result.close()
        raise TypeError("Message filter predicates must return a synchronous result.")
    # A forgotten yield makes an ordinary predicate return a truthy generator
    # without ever computing the match decision. Do not iterate or close it.
    if type(result) is GeneratorType:
        raise TypeError("Message filter predicates must return a match result, not a generator. "
                        "Use return instead of yield.")
    if issubclass(type(result), MessageFilter):
        raise TypeError("Message filter predicates must return a match result, not another filter.")
    return cast(bool, result)


def _matches_sync(condition: MessageFilter, message: Message) -> bool:
    result = condition.matches(message)
    # Normal synchronous predicates (including composed filters) return an
    # exact bool. Avoid another Python helper call for this common decision,
    # but keep the complete validation for every other returned object.
    return result if type(result) is bool else _sync_filter_result(result)


class MessageFilter:
    __slots__ = ("_predicate",)

    def __init__(self, matches: Callable[[Message], bool]) -> None:
        if not callable(matches):
            raise TypeError("MessageFilter requires a callable predicate that checks a Message.")
        self._predicate = matches

    def matches(self, message: Message) -> bool:
        result = self._predicate(message)
        return result if type(result) is bool else _sync_filter_result(result)

    def __and__(self, other: MessageFilter) -> MessageFilter:
        if not isinstance(other, MessageFilter):
            return NotImplemented
        return MessageFilter(lambda message: _matches_sync(self, message) and _matches_sync(other, message))

    def __or__(self, other: MessageFilter) -> MessageFilter:
        if not isinstance(other, MessageFilter):
            return NotImplemented
        return MessageFilter(lambda message: _matches_sync(self, message) or _matches_sync(other, message))

    def __invert__(self) -> MessageFilter:
        return MessageFilter(lambda message: not _matches_sync(self, message))


def _has_message_matcher(condition: object) -> bool:
    matcher = getattr(condition, "matches", None)
    if not callable(matcher) or matcher is MessageFilter.matches:
        return False
    # A forgotten constructor call can leave a custom class's ordinary
    # matches(self, message) unbound. Reject known impossible Python signatures
    # before registration while preserving bound, static and class methods.
    positional = 1
    if type(matcher) is MethodType:
        matcher = matcher.__func__
        positional += 1
    if type(matcher) is not FunctionType:
        return True
    code = matcher.__code__
    defaults = matcher.__defaults__
    required = code.co_argcount - (tuple.__len__(defaults) if defaults is not None else 0)
    if positional < required or (positional > code.co_argcount and not (code.co_flags & CO_VARARGS)):
        return False
    keyword_defaults = matcher.__kwdefaults__
    return all(
        keyword_defaults is not None and dict.__contains__(keyword_defaults, name)
        for name in code.co_varnames[code.co_argcount:code.co_argcount + code.co_kwonlyargcount]
    )


def any_of(*conditions: MessageFilter) -> MessageFilter:
    """Match when at least one filter matches, in order; no filters match nothing."""
    if any(not isinstance(condition, MessageFilter) for condition in conditions):
        raise TypeError("any_of() requires MessageFilter objects.")
    return MessageFilter(lambda message: any(_matches_sync(condition, message) for condition in conditions))


def all_of(*conditions: MessageFilter) -> MessageFilter:
    """Match when every filter matches, in order; an empty set is rejected."""
    if not conditions:
        raise ValueError("all_of() needs at least one filter.")
    if any(not isinstance(condition, MessageFilter) for condition in conditions):
        raise TypeError("all_of() requires MessageFilter objects.")
    return MessageFilter(lambda message: all(_matches_sync(condition, message) for condition in conditions))


class Regex(MessageFilter):
    """Match selected text or caption fields using a trusted compiled Python regex."""

    __slots__ = ()

    def __init__(
        self, pattern: str | re.Pattern[str], *, flags: int = 0,
        source: Literal["text", "caption", "text_or_caption"] = "text", max_length: int | None = None,
        fullmatch: bool = False,
    ) -> None:
        if not isinstance(pattern, str) and not (
            isinstance(pattern, re.Pattern) and isinstance(pattern.pattern, str)
        ):
            raise TypeError("Regex requires a string or a compiled text pattern.")
        if not isinstance(flags, int) or isinstance(flags, bool):
            raise TypeError("Regex flags must be an integer or re.RegexFlag.")
        if type(source) is not str:
            raise TypeError("Regex source must be a string.")
        if source not in ("text", "caption", "text_or_caption"):
            raise ValueError("Regex source must be 'text', 'caption' or 'text_or_caption'.")
        if max_length is not None:
            if type(max_length) is not int:
                raise TypeError("Regex max_length must be an integer or None.")
            if max_length < 0:
                raise ValueError("Regex max_length must be non-negative.")
        if type(fullmatch) is not bool:
            raise TypeError("Regex fullmatch must be a boolean.")
        compiled = re.compile(pattern, flags)
        match = compiled.fullmatch if fullmatch else compiled.search

        def matches_value(value: object) -> bool:
            return (isinstance(value, str)
                    and (max_length is None or str.__len__(value) <= max_length)
                    and match(value) is not None)

        def matches(message: Message) -> bool:
            if source == "text":
                return matches_value(message.text)
            if source == "caption":
                return matches_value(message.caption)
            return matches_value(message.text) or matches_value(message.caption)

        super().__init__(matches)


def regex(
    pattern: str | re.Pattern[str], *, flags: int = 0,
    source: Literal["text", "caption", "text_or_caption"] = "text", max_length: int | None = None,
    fullmatch: bool = False,
) -> MessageFilter:
    """Search selected fields, or require a whole-field match with fullmatch=True."""
    return Regex(pattern, flags=flags, source=source, max_length=max_length, fullmatch=fullmatch)


def _literal_alias_size(value: object) -> int | None:
    if type(value) is not str or len(value) > 4096:
        return None
    try:
        size = len(value.encode("utf-8"))
    except UnicodeError:
        return None
    return size if size <= 16 * 1024 else None


def _literal_alias_matcher(values: tuple[str, ...], ignore_case: bool) -> Callable[[object], bool]:
    if type(ignore_case) is not bool:
        raise TypeError("ignore_case must be a boolean.")
    if not 1 <= len(values) <= 128:
        raise ValueError("one_of() requires 1 to 128 literals.")
    total = 0
    normalized = set()
    for value in values:
        if type(value) is not str:
            raise TypeError("one_of() requires plain string literals.")
        size = _literal_alias_size(value)
        if size is None:
            raise ValueError("one_of() requires bounded, valid UTF-8 literals.")
        total += size
        if total > 128 * 1024:
            raise ValueError("one_of() literals exceed the total UTF-8 size limit.")
        normalized.add(value.casefold() if ignore_case else value)
    aliases = frozenset(normalized)

    def matches(value: object) -> bool:
        if type(value) is not str or _literal_alias_size(value) is None:
            return False
        return (value.casefold() if ignore_case else value) in aliases

    return matches


class _TextFilter(MessageFilter):
    __slots__ = ("_get_value",)

    def __init__(
        self, get_value: Callable[[Message], str | None], *,
        presence: Callable[[Message], bool] | None = None,
    ) -> None:
        self._get_value = get_value
        super().__init__(
            presence if presence is not None else lambda message: isinstance(get_value(message), str),
        )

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

        if not ignore_case:
            def matches_literal(message: Message) -> bool:
                content = self._get_value(message)
                if not isinstance(content, str):
                    return False
                return (
                    (value is None or content == value)
                    and (contains is None or contains in content)
                    and (starts_with is None or content.startswith(starts_with))
                    and (ends_with is None or content.endswith(ends_with))
                )

            return MessageFilter(matches_literal)

        # Only small immutable built-in patterns can be folded eagerly. Retain
        # the originals for custom incoming content, whose folded result may
        # observe the identity or evaluation order of freshly folded patterns.
        if all(
            pattern is None or (type(pattern) is str and len(pattern) <= 256)
            for pattern in (value, contains, starts_with, ends_with)
        ):
            folded_value = value.casefold() if value is not None else None
            folded_contains = contains.casefold() if contains is not None else None
            folded_start = starts_with.casefold() if starts_with is not None else None
            folded_end = ends_with.casefold() if ends_with is not None else None

            def matches_folded(message: Message) -> bool:
                content = self._get_value(message)
                if not isinstance(content, str):
                    return False
                actual = content.casefold()
                if type(content) is not str:
                    return (
                        (value is None or actual == value.casefold())
                        and (contains is None or contains.casefold() in actual)
                        and (starts_with is None or actual.startswith(starts_with.casefold()))
                        and (ends_with is None or actual.endswith(ends_with.casefold()))
                    )
                return (
                    (folded_value is None or actual == folded_value)
                    and (folded_contains is None or folded_contains in actual)
                    and (folded_start is None or actual.startswith(folded_start))
                    and (folded_end is None or actual.endswith(folded_end))
                )

            return MessageFilter(matches_folded)

        def matches(message: Message) -> bool:
            content = self._get_value(message)
            if not isinstance(content, str):
                return False
            actual = content.casefold()
            return (
                (value is None or actual == value.casefold())
                and (contains is None or contains.casefold() in actual)
                and (starts_with is None or actual.startswith(starts_with.casefold()))
                and (ends_with is None or actual.endswith(ends_with.casefold()))
            )

        return MessageFilter(matches)

    def one_of(self, *values: str, ignore_case: bool = False) -> MessageFilter:
        """Match any complete literal, optionally using Unicode casefold.

        Accept 1..128 plain strings, each at most 4096 code points and 16 KiB
        UTF-8, with at most 128 KiB total before folding. Missing, non-plain,
        malformed or oversized incoming content never matches. Empty strings
        match only explicitly empty content. No trimming or other normalization.
        """
        matches_value = _literal_alias_matcher(values, ignore_case)
        return MessageFilter(lambda message: matches_value(self._get_value(message)))


text = _TextFilter(lambda message: message.text)
caption = _TextFilter(lambda message: message.caption)

# This opt-in predicate deliberately uses raw field presence, not successful
# decoding: malformed non-None media/service payloads must not trigger replies.
# Keep the AutoBatoon standalone ordinary-text policy exactly in this SDK filter.
_ORDINARY_TEXT_EXCLUDED = tuple((
    "photo video document audio voice animation sticker video_note caption media_group_id "
    "contact location venue poll dice game web_app_data invoice successful_payment "
    "new_chat_members left_chat_member forum_topic_created new_chat_title new_chat_photo "
    "delete_chat_photo pinned_message group_chat_created supergroup_chat_created "
    "channel_chat_created forum_topic_closed forum_topic_reopened forum_topic_edited "
    "migrate_to_chat_id migrate_from_chat_id"
).split())


# Unicode Cc (except TAB, LF and CR), followed by Cs (surrogates).
_ORDINARY_TEXT_INVALID = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\ud800-\udfff]")
_ORDINARY_TEXT_MAX_UTF16_BYTES = 8192


def _ordinary_text_matches(message: Message) -> bool:
    """Match bounded nonblank, non-command ordinary text only."""
    raw = message.raw
    if type(raw) is not dict:
        return False
    for key in _ORDINARY_TEXT_EXCLUDED:
        if raw.get(key) is not None:
            return False
    value = message.text
    if type(value) is str:
        # Every Unicode scalar occupies at least one UTF-16 code unit. Reject
        # oversize inputs before scanning or encoding them, and skip allocating
        # an encoded copy when length is already an exact byte-size measure.
        if (len(value) > _ORDINARY_TEXT_MAX_UTF16_BYTES // 2 or not value.strip()
                or value.startswith("/") or _ORDINARY_TEXT_INVALID.search(value) is not None):
            return False
        return value.isascii() or len(value.encode("utf-16-le")) <= _ORDINARY_TEXT_MAX_UTF16_BYTES
    # Keep the original method and iteration order for string subclasses.
    if not isinstance(value, str) or not value.strip() or value.startswith("/"):
        return False
    if any((unicodedata.category(ch) == "Cc" and ch not in "\r\n\t") or unicodedata.category(ch) == "Cs" for ch in value):
        return False
    return len(value.encode("utf-16-le")) <= _ORDINARY_TEXT_MAX_UTF16_BYTES


ordinary_text = MessageFilter(_ordinary_text_matches)


class _TextOrCaptionFilter(MessageFilter):
    """Match one complete text or caption field, never combine separate fields."""

    __slots__ = ()

    def __init__(self) -> None:
        super().__init__(lambda message: text.matches(message) or caption.matches(message))

    def __call__(
        self, value: str | None = None, *, contains: str | None = None,
        starts_with: str | None = None, ends_with: str | None = None,
        ignore_case: bool = False,
    ) -> MessageFilter:
        """Apply every supplied literal condition to either field independently."""
        return text(value, contains=contains, starts_with=starts_with, ends_with=ends_with,
                    ignore_case=ignore_case) | caption(
            value, contains=contains, starts_with=starts_with, ends_with=ends_with,
            ignore_case=ignore_case,
        )

    def one_of(self, *values: str, ignore_case: bool = False) -> MessageFilter:
        """Match any complete literal in either field independently.

        Uses the same bounds and literal semantics as text.one_of().
        """
        matches_value = _literal_alias_matcher(values, ignore_case)
        return MessageFilter(lambda message: matches_value(message.text) or matches_value(message.caption))


text_or_caption = _TextOrCaptionFilter()


def _persian_label(value: object) -> str | None:
    if type(value) is not str or len(value) > 4096:
        return None
    try:
        size = len(value.encode("utf-8"))
    except UnicodeError:
        return None
    if size > 16 * 1024:
        return None
    return _fold_persian_letters(value)


def persian_text(expected: str) -> MessageFilter:
    """Match a whole message text label with two explicit letter equivalences.

    Arabic yeh (U+064A) and kaf (U+0643) are mapped to Persian yeh (U+06CC)
    and kaf (U+06A9) on both sides. No other character, case, whitespace,
    digit, mark or ZWNJ is changed. Captions are not consulted. The original
    message text is untouched; this is not command routing or authorization.

    Both values must be plain strings of at most 4096 code points and 16 KiB
    UTF-8 before mapping. Invalid configuration raises a neutral error;
    invalid or absent incoming text never matches. Empty text is allowed.
    """
    if type(expected) is not str:
        raise TypeError("persian_text() requires a plain string.")
    normalized = _persian_label(expected)
    if normalized is None:
        raise ValueError("persian_text() requires bounded, valid UTF-8 text.")

    def matches(message: Message) -> bool:
        return _persian_label(message.text) == normalized

    return MessageFilter(matches)


def persian_caption(expected: str) -> MessageFilter:
    """Match a whole caption using only Arabic/Persian yeh and kaf equivalence.

    The same two mappings and bounds as persian_text() apply. Do not inspect
    ordinary message text, infer a media type, trim, fold case or rewrite the
    caption. This is not authorization. Missing/invalid captions do not match.
    Empty plain text is allowed.
    """
    if type(expected) is not str:
        raise TypeError("persian_caption() requires a plain string.")
    normalized = _persian_label(expected)
    if normalized is None:
        raise ValueError("persian_caption() requires bounded, valid UTF-8 text.")

    def matches(message: Message) -> bool:
        return _persian_label(message.caption) == normalized

    return MessageFilter(matches)


def emoji(value: str) -> MessageFilter:
    """Match the exact supplied emoji sequence as the whole message text."""
    if not isinstance(value, str):
        raise TypeError("emoji() requires a string.")
    return text(value)


def entity(
    kind: str, *, text: str | None = None, caption: bool = False, ignore_case: bool = False,
) -> MessageFilter:
    """Match a valid received entity span, optionally requiring its full displayed text."""
    if type(kind) is not str:
        raise TypeError("Entity kind must be a string.")
    if not kind.strip():
        raise ValueError("Entity kind must not be blank.")
    if text is not None and type(text) is not str:
        raise TypeError("Entity text must be a string or None.")
    if type(caption) is not bool or type(ignore_case) is not bool:
        raise TypeError("Entity caption and ignore_case options must be booleans.")

    if text is None:
        return MessageFilter(lambda message: bool(message.entity_texts(kind, caption=caption)))
    if ignore_case:
        folded = text.casefold()
        return MessageFilter(lambda message: any(
            span.casefold() == folded for span in message.entity_texts(kind, caption=caption)
        ))
    return MessageFilter(lambda message: text in message.entity_texts(kind, caption=caption))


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


def message_ids(*ids: int, chat_id: int, thread_id: int | None = None) -> MessageFilter:
    """Match current message IDs inside an explicit reported chat and optional topic."""
    if type(chat_id) is not int:
        raise TypeError("Message chat ID must be an integer.")
    if thread_id is not None and type(thread_id) is not int:
        raise TypeError("Message thread ID must be an integer or None.")
    if not 1 <= len(ids) <= 256:
        raise ValueError("Message ID allowlist requires one to 256 IDs.")
    allowed = _id_allowlist(ids)
    if len(allowed) != len(ids):
        raise ValueError("Message ID allowlist must contain distinct IDs.")

    def matches(message: Message) -> bool:
        coordinates = _context_message_coordinates(message)
        if coordinates is None:
            return False
        current_chat, current_id, current_thread = coordinates
        return current_chat == chat_id and current_id in allowed and (thread_id is None or current_thread == thread_id)

    return MessageFilter(matches)


def thread_id(value: int) -> MessageFilter:
    if type(value) is not int:
        raise TypeError("Thread ID must be an integer.")
    return MessageFilter(lambda message: message.message_thread_id == value)


def chat_threads(*pairs: tuple[int, int]) -> MessageFilter:
    """Match exact (chat ID, thread ID) pairs, not independent ID lists."""
    if any(type(pair) is not tuple or len(pair) != 2 for pair in pairs):
        raise TypeError("chat_threads() requires (chat_id, thread_id) tuples.")
    if any(type(value) is not int for pair in pairs for value in pair):
        raise TypeError("Chat and thread IDs must be integers.")
    allowed = frozenset(pairs)

    def matches(message: Message) -> bool:
        chat_id, thread_id = message.chat.id, message.message_thread_id
        return type(chat_id) is int and type(thread_id) is int and (chat_id, thread_id) in allowed

    return MessageFilter(matches)


def media_group_id(value: str) -> MessageFilter:
    """Match one exact reported album ID; do not infer album completion."""
    if type(value) is not str:
        raise TypeError("Media group ID must be a plain string.")
    if not _valid_wire_identifier(value):
        raise ValueError("Media group ID must be nonblank valid UTF-8 text.")

    def matches(message: Message) -> bool:
        actual = message.media_group_id
        return type(actual) is str and actual == value

    return MessageFilter(matches)


def _has_media_group(message: Message) -> bool:
    actual = message.media_group_id
    return type(actual) is str and _valid_wire_identifier(actual)


def chat_type(value: str) -> MessageFilter:
    if not isinstance(value, str):
        raise TypeError("Chat type must be a string.")
    if not str.strip(value):
        raise ValueError("Chat type must not be blank.")
    return MessageFilter(lambda message: message.chat.type == value)


_BARE_USERNAME_INVALID = re.compile(r"[\s@/\\:]")
_LOCAL_COMMAND_TOKEN_INVALID = re.compile(r"[\s@\ud800-\udfff]")


def _is_bare_username(value: object) -> TypeGuard[str]:
    # Validate routing syntax, not the platform's account naming or ownership rules.
    return (type(value) is str and bool(value) and value.isprintable()
            and _BARE_USERNAME_INVALID.search(value) is None)


def _is_local_command_token(value: str) -> bool:
    """A reachable local key, not the platform's more restrictive published-menu name."""
    if type(value) is str:
        return bool(value) and _LOCAL_COMMAND_TOKEN_INVALID.search(value) is None
    # Keep observable iteration hooks for custom command parser results.
    return bool(value) and not any(
        char == "@" or char.isspace() or 0xD800 <= ord(char) <= 0xDFFF for char in value
    )


def _command_target_parts_from_parts(parts: tuple[str, str] | None) -> tuple[str, str | None] | None:
    if parts is None:
        return None
    name, mention, target = parts[0].partition("@")
    if not _is_local_command_token(name) or (mention and not _is_bare_username(target)):
        return None
    return name, target if mention else None


def _command_target_parts(message: Message) -> tuple[str, str | None] | None:
    return _command_target_parts_from_parts(message._command_parts())


def caption_command(name: str, *, username: str | None = None) -> MessageFilter:
    """Match one local slash command in the caption, not the message text.

    The caller may supply a known bare bot username to match an addressed
    caption (case-insensitive). Without it, addressed captions do not match.
    Bare names match case-insensitively regardless of that optional username.
    This is an ordinary opt-in message filter, not command registration,
    identity discovery, an entity check, or an authorization decision.
    """
    if type(name) is not str:
        raise TypeError("Caption command name must be a plain string.")
    if not _is_local_command_token(name):
        raise ValueError("Caption command name must be valid Unicode with no whitespace or '@'.")
    if username is not None:
        if type(username) is not str:
            raise TypeError("Caption command username must be a plain string or None.")
        if not _is_bare_username(username):
            raise ValueError("Caption command username must be a valid bare username.")
    key = name.casefold()
    known_username = username.casefold() if username is not None else None

    def matches(message: Message) -> bool:
        parts = _command_target_parts_from_parts(_command_text_parts(message.caption))
        if parts is None:
            return False
        command, target = parts
        return command.casefold() == key and (
            target is None or (known_username is not None and target.casefold() == known_username)
        )

    return MessageFilter(matches)


def command_for(username: str, *, include_unaddressed: bool = True) -> MessageFilter:
    """Match bounded text commands addressed to a caller-supplied bot username.

    An unaddressed command matches only when explicitly allowed. No caption
    fallback, routing registration, identity discovery or authorization.
    """
    if type(username) is not str:
        raise TypeError("Command username must be a plain string.")
    if type(include_unaddressed) is not bool:
        raise TypeError("include_unaddressed must be a boolean.")
    if _bounded_sender_label(username) is None or not _is_bare_username(username):
        raise ValueError("Command username must be a valid bounded bare username.")
    key = username.casefold()

    def matches(message: Message) -> bool:
        parts = _bounded_command_target(message.text)
        if parts is None:
            return False
        _, target = parts
        return include_unaddressed if target is None else target.casefold() == key

    return MessageFilter(matches)


def _looks_like_command(message: Message) -> bool:
    parts = _command_target_parts(message)
    return parts is not None and "/" not in parts[0]


def _has_attachment(message: Message) -> bool:
    return (
        bool(message.photo)
        or message.video is not None
        or message.document is not None
        or message.audio is not None
        or message.voice is not None
        or message.animation is not None
        or message.sticker is not None
    )


private = chat_type("private")
group = chat_type("group")
channel = chat_type("channel")
supergroup = chat_type("supergroup")
# Keep the existing group alias exact; this new alias explicitly accepts both.
group_or_supergroup = group | supergroup
is_command = MessageFilter(_looks_like_command)
has_reply = MessageFilter(lambda message: message.reply_to_message is not None)
has_thread = MessageFilter(lambda message: message.message_thread_id is not None)


def _topic_message_matches(message: Message) -> bool:
    safe, present, marker = Message._telegram_reported_marker(message, "is_topic_message")
    return safe and present and marker is True


# Explicit Telegram topic marker, independent of the reported thread ID.
topic_message = MessageFilter(_topic_message_matches)
has_media_group = MessageFilter(_has_media_group)
def _unthreaded_matches(message: Message) -> bool:
    safe, present, _ = Message._telegram_reported_marker(message, "is_topic_message")
    if not safe or present:
        return False
    raw = Message.__dict__["raw"].__get__(message, Message)
    return isinstance(raw, dict) and dict.get(raw, "message_thread_id") is None


# Unlike ~has_thread, this does not treat malformed topic data or an explicit
# Telegram topic marker as absence of a topic.
unthreaded = MessageFilter(_unthreaded_matches)

contact = MessageFilter(lambda message: message.contact is not None)


def _sender_contact_matches(message: Message) -> bool:
    """Compare reported user IDs and usable required text, not authentication."""
    safe_marker, present, _ = Message._telegram_automatic_forward_marker(message)
    if not safe_marker or present:
        return False
    if any(message.raw.get(key) is not None for key in (
        "forward_from", "forward_from_chat", "forward_from_message_id", "forward_date", "forward_origin",
    )):
        # Reject explicit forwarding metadata, even if it is malformed or an
        # opaque origin field we do not otherwise interpret.
        return False
    sender_id = message.sender_id
    shared = message.contact
    if (type(sender_id) is not int or shared is None
            or type(shared.user_id) is not int or shared.user_id != sender_id):
        return False
    for value in (getattr(shared, "phone_number", None), getattr(shared, "first_name", None)):
        if not isinstance(value, str):
            return False
        try:
            str.encode(value, "utf-8")
        except UnicodeError:
            return False
    return True


# Equality of reported IDs and absence of the explicit origin fields is not
# proof that a phone number belongs to the sender, or that forwarding did not
# occur. This filter neither verifies identity nor tracks a keyboard prompt.
sender_contact = MessageFilter(_sender_contact_matches)
location = MessageFilter(lambda message: message.location is not None)
# Recognized reported Telegram dice metadata only; no result-generation or verification.
dice = MessageFilter(lambda message: Message._telegram_dice_record(message) is not None)
# Recognized reported Telegram poll snapshot, not vote or identity verification.
poll = MessageFilter(lambda message: Message._telegram_poll_record(message) is not None)


def _web_app_data_value(message: Message) -> str | None:
    received = message.web_app_data
    return received.data if isinstance(received, WebAppData) else None


# Keep the original presence-only stock filter; configured literal patterns
# inspect the received typed string, without parsing JSON or verifying trust.
web_app_data = _TextFilter(_web_app_data_value, presence=lambda message: message.web_app_data is not None)
# Passive typed event presence only. These filters do not verify a payment,
# authenticate a receipt, answer a pre-checkout query, or make API requests.
invoice = MessageFilter(lambda message: message.invoice is not None)
successful_payment = MessageFilter(lambda message: message.successful_payment is not None)
new_chat_members = MessageFilter(lambda message: bool(message.new_chat_members))
left_chat_member = MessageFilter(lambda message: message.left_chat_member is not None)
forum_topic_created = MessageFilter(lambda message: message.forum_topic_created is not None)
has_sender = MessageFilter(lambda message: message.sender is not None)
has_sender_chat = MessageFilter(lambda message: message.sender_chat is not None)
forwarded = MessageFilter(lambda message: message.forward_origin is not None)


def _automatic_forward_matches(message: Message) -> bool:
    safe, present, marker = Message._telegram_automatic_forward_marker(message)
    return safe and present and marker is True


# Telegram's reported automatic-channel-forward marker, not origin/identity proof.
automatic_forward = MessageFilter(_automatic_forward_matches)


def _no_forward_metadata_matches(message: Message) -> bool:
    safe_marker, present, _ = Message._telegram_automatic_forward_marker(message)
    if not safe_marker or present:
        return False
    raw = message.raw
    return type(raw) is dict and all(raw.get(key) is None for key in (
        "forward_from", "forward_from_chat", "forward_from_message_id", "forward_date", "forward_origin",
    ))


# Absence of these reported fields is not proof of original content or authority.
no_forward_metadata = MessageFilter(_no_forward_metadata_matches)
has_attachment = MessageFilter(_has_attachment)


def media_types(*kinds: _MediaKind, exact: bool = False) -> MessageFilter:
    """Match configured recognized attachment kinds, optionally their exact set.

    This uses Message.media_types, not raw media presence; multiple photo
    sizes are one kind. No remote availability, content safety or permission
    is inferred from reported attachment metadata.
    """
    if type(exact) is not bool:
        raise TypeError("Media types exact must be a boolean.")
    if not 1 <= len(kinds) <= 7:
        raise ValueError("Media types requires one to seven supported kinds.")
    if any(type(kind) is not str for kind in kinds):
        raise TypeError("Media types kinds must be plain strings.")
    supported = get_args(_MediaKind)
    if any(kind not in supported for kind in kinds) or len(set(kinds)) != len(kinds):
        raise ValueError("Media types requires distinct supported kinds.")
    expected = frozenset(kinds)

    def matches(message: Message) -> bool:
        actual = message.media_types
        if (type(actual) is not tuple or not 1 <= len(actual) <= 7
                or any(type(kind) is not str or kind not in supported for kind in actual)):
            return False
        present = frozenset(actual)
        if len(present) != len(actual):
            return False
        return present == expected if exact else expected.issubset(present)

    return MessageFilter(matches)


def joined_member_ids(*ids: int) -> MessageFilter:
    """Match any listed user in the current message's reported join event.

    An empty allowlist matches nothing. The whole event and member list
    remain unchanged; this does not verify live membership or permissions.
    """
    allowed = _id_allowlist(ids)

    def matches(message: Message) -> bool:
        return any(type(member.id) is int and member.id in allowed for member in message.new_chat_members)

    return MessageFilter(matches)


def left_member_ids(*ids: int) -> MessageFilter:
    """Match the current message's reported departed member, not the actor.

    An empty allowlist matches nothing. This does not verify live membership
    or permissions, and does not infer a member from other message metadata.
    """
    allowed = _id_allowlist(ids)

    def matches(message: Message) -> bool:
        member = message.left_chat_member
        return member is not None and type(member.id) is int and member.id in allowed

    return MessageFilter(matches)


def sender_is_bot(value: bool) -> MessageFilter:
    """Match the current user sender's explicit bot flag, not an unknown sender."""
    if type(value) is not bool:
        raise TypeError("Sender is_bot must be a boolean.")

    def matches(message: Message) -> bool:
        sender = message.sender
        return sender is not None and sender.is_bot is value

    return MessageFilter(matches)


def sender_language(tag: str, *, primary: bool = False) -> MessageFilter:
    """Match the current user's explicit language hint, not an inferred identity.

    Uses the same narrow, ASCII language[-Script][-REGION] syntax as
    LocaleCatalog; case-insensitive exact tags match by default. With
    primary=True, compare only both primary language subtags: a configured
    fa-IR then matches fa or fa-AF, for example. It does not choose a fallback
    language, infer nationality or permission, or inspect a forwarded sender,
    sender chat or destination. Missing or invalid current sender hints do
    not match; a bot sender's valid hint is treated the same as any other.
    """
    if type(tag) is not str:
        raise TypeError("Sender language tag must be a plain string.")
    if type(primary) is not bool:
        raise TypeError("Sender language primary must be a boolean.")
    normalized = _normalized_tag(tag)
    if normalized is None:
        raise ValueError("Sender language requires a valid ASCII language, script, or region tag.")
    configured = normalized.split("-", 1)[0] if primary else normalized

    def matches(message: Message) -> bool:
        sender = message.sender
        actual = _normalized_tag(sender.language_code) if sender is not None else None
        if actual is None:
            return False
        return (actual.split("-", 1)[0] if primary else actual) == configured

    return MessageFilter(matches)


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


def sender_chat_id(value: int) -> MessageFilter:
    """Match the current sender chat, not the destination or original forwarded chat."""
    if type(value) is not int:
        raise TypeError("Sender chat ID must be an integer.")

    return sender_chat_ids(value)


def sender_chat_ids(*ids: int) -> MessageFilter:
    """Match one configured current sender chat ID; empty matches nothing."""
    allowed = _id_allowlist(ids)

    def matches(message: Message) -> bool:
        chat = message.sender_chat
        return chat is not None and type(chat.id) is int and chat.id in allowed

    return MessageFilter(matches)


def _bounded_sender_label(value: object) -> str | None:
    if type(value) is not str or len(value) > 128 or not value.strip():
        return None
    try:
        size = len(value.encode("utf-8"))
    except UnicodeError:
        return None
    return value if size <= 512 else None


def sender_chat_type(value: str) -> MessageFilter:
    """Match the current reported sender chat's exact type, not its destination.

    Plain nonblank UTF-8 labels up to 128 code points/512 bytes are permitted,
    including unknown future types. No casefolding, trimming, or substitution
    of a user, forwarded origin, or destination is performed. This describes
    reported metadata, not verified sender identity or permissions.
    """
    if type(value) is not str:
        raise TypeError("Sender chat type must be a plain string.")
    configured = _bounded_sender_label(value)
    if configured is None:
        raise ValueError("Sender chat type must be bounded, nonblank valid UTF-8 text.")

    def matches(message: Message) -> bool:
        chat = message.sender_chat
        return (
            isinstance(chat, Chat) and type(chat.id) is int
            and _bounded_sender_label(chat.type) == configured
        )

    return MessageFilter(matches)


def sender_username(value: str, *, ignore_case: bool = False) -> MessageFilter:
    """Match one reported current user username, never an identity or permission.

    Compare bounded nonblank valid UTF-8 literally; optionally casefold both
    strings. No trimming, @ handling, or substitution from a sender chat,
    forwarded origin or destination is performed.
    """
    if type(value) is not str:
        raise TypeError("Sender username must be a plain string.")
    if type(ignore_case) is not bool:
        raise TypeError("Sender username ignore_case must be a boolean.")
    configured = _bounded_sender_label(value)
    if configured is None:
        raise ValueError("Sender username must be bounded, nonblank valid UTF-8 text.")
    key = configured.casefold() if ignore_case else configured

    def matches(message: Message) -> bool:
        sender = message.sender
        if not isinstance(sender, User) or type(sender.id) is not int:
            return False
        actual = _bounded_sender_label(sender.username)
        return actual is not None and (actual.casefold() if ignore_case else actual) == key

    return MessageFilter(matches)


def forwarded_from(
    *, user_id: int | None = None, chat_id: int | None = None, message_id: int | None = None,
) -> MessageFilter:
    """Match reported origin fields only; original message IDs are scoped to a chat."""
    for label, value in (("user_id", user_id), ("chat_id", chat_id), ("message_id", message_id)):
        if value is not None and type(value) is not int:
            raise TypeError(f"Forward origin {label} must be an integer or None.")
    if message_id is not None and chat_id is None:
        raise ValueError("Forward origin message_id requires chat_id.")
    if user_id is None and chat_id is None:
        raise ValueError("forwarded_from() requires user_id or chat_id.")

    def matches(message: Message) -> bool:
        origin = message.forward_origin
        if origin is None:
            return False
        return (
            (user_id is None or (origin.user is not None and origin.user.id == user_id))
            and (chat_id is None or (origin.chat is not None and origin.chat.id == chat_id))
            and (message_id is None or origin.message_id == message_id)
        )

    return MessageFilter(matches)


def reply_to(
    condition: MessageFilter, *, same_chat: bool = False, same_thread: bool = False,
) -> MessageFilter:
    """Match the attached reply, optionally in the same chat and topic.

    same_thread=True requires an equal numeric destination chat and a present
    equal integer message_thread_id on both messages. Absent or malformed
    topic fields do not match. This compares reported metadata only; it is
    not a permission or authorization check.
    """
    if not _has_message_matcher(condition):
        raise TypeError("reply_to() requires a message filter with matches(message). Call filter factories first.")
    if type(same_chat) is not bool:
        raise TypeError("reply_to() same_chat must be a boolean.")
    if type(same_thread) is not bool:
        raise TypeError("reply_to() same_thread must be a boolean.")

    def matches(message: Message) -> bool:
        original = message.reply_to_message
        if original is None:
            return False
        if same_thread:
            chat_id, original_chat = message.chat_id, original.chat_id
            if type(chat_id) is not int or type(original_chat) is not int or chat_id != original_chat:
                return False
            thread_id, original_thread = message.message_thread_id, original.message_thread_id
            if type(thread_id) is not int or type(original_thread) is not int or thread_id != original_thread:
                return False
        elif same_chat:
            chat_id = message.chat_id
            if chat_id is None or original.chat_id != chat_id:
                return False
        return _matches_sync(condition, original)

    return MessageFilter(matches)



def reply_to_id(message_id: int, *, chat_id: int, thread_id: int | None = None) -> MessageFilter:
    """Match one reported reply target in its explicitly configured chat.

    If thread_id is supplied, both messages must also report that exact topic.
    None imposes no topic constraint. This is not an authorization check.
    """
    if type(message_id) is not int or type(chat_id) is not int:
        raise TypeError("Reply message and chat IDs must be integers.")
    if thread_id is not None and type(thread_id) is not int:
        raise TypeError("Reply thread ID must be an integer or None.")

    def matches(message: Message) -> bool:
        current_chat = message.chat_id
        if type(current_chat) is not int or current_chat != chat_id:
            return False
        original = message.reply_to_message
        if not isinstance(original, Message):
            return False
        original_chat, original_id = original.chat_id, original.message_id
        if (type(original_chat) is not int or original_chat != chat_id
                or type(original_id) is not int or original_id != message_id):
            return False
        if thread_id is None:
            return True
        current_thread, original_thread = message.message_thread_id, original.message_thread_id
        return (type(current_thread) is int and current_thread == thread_id
                and type(original_thread) is int and original_thread == thread_id)

    return MessageFilter(matches)


def reply_quote(
    quote: str | None = None, *, manual_only: bool = False,
    require_original_match: bool = False,
) -> MessageFilter:
    """Match an ordinary Telegram reply with a reported selected-text quote.

    A configured quote is an exact, case-sensitive text comparison; None
    accepts any supported quote. Optional flags require a reported manual
    selection or an exact local match in the attached original text. Neither
    condition proves authenticity, freshness, sender identity or permission.
    """
    if quote is not None:
        if type(quote) is not str:
            raise TypeError("reply_quote expects a string or None.")
        if not 1 <= len(quote) <= 1024:
            raise ValueError("reply_quote text must contain 1 to 1024 characters.")
        try:
            quote.encode("utf-8")
        except UnicodeError:
            raise ValueError("reply_quote text must be valid Unicode.") from None
    if type(manual_only) is not bool or type(require_original_match) is not bool:
        raise TypeError("reply_quote flags must be booleans.")

    def matches(message: Message) -> bool:
        if type(message) is not Message:
            return False
        info = message.reply_quote_info
        return (info is not None
                and (quote is None or info.text == quote)
                and (not manual_only or info.is_manual)
                and (not require_original_match or info.matches_reported_original is True))

    return MessageFilter(matches)


def reply_to_current_sender(*, same_thread: bool = False) -> MessageFilter:
    """Match a same-chat reply to a message with the same reported user sender.

    If same_thread is True, require both messages to report the same exact
    integer topic ID. Missing sender/topic data does not meet that criterion.
    This compares reported sender IDs, not ownership or authorization, and
    does not infer a forwarded author or a user from a sender chat.
    """
    if type(same_thread) is not bool:
        raise TypeError("reply_to_current_sender() same_thread must be a boolean.")

    def matches(message: Message) -> bool:
        chat_id, sender_id = message.chat_id, message.sender_id
        if type(chat_id) is not int or type(sender_id) is not int:
            return False
        original = message.reply_to_message
        if not isinstance(original, Message):
            return False
        original_chat, original_sender = original.chat_id, original.sender_id
        if (type(original_chat) is not int or original_chat != chat_id
                or type(original_sender) is not int or original_sender != sender_id):
            return False
        if not same_thread:
            return True
        thread_id, original_thread = message.message_thread_id, original.message_thread_id
        return type(thread_id) is int and type(original_thread) is int and thread_id == original_thread

    return MessageFilter(matches)


def _bounded_file_name(value: object) -> str | None:
    if type(value) is not str or len(value) > 4096:
        return None
    try:
        size = len(value.encode("utf-8"))
    except UnicodeError:
        return None
    return value if size <= 16 * 1024 else None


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
        if self._field in {"document", "animation"} and isinstance(media, dict):
            sibling = "animation" if self._field == "document" else "document"
            if isinstance(raw.get(sibling), dict):
                # Prefer the usable document only when an incomplete animation
                # marker is hiding it. Preserve raw presence fallback otherwise.
                selected = "document" if message.animation is None and message.document is not None else "animation"
                if self._field != selected:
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
        sticker_type: str | None = None, require_typed: bool = False,
        file_name_ends_with: str | None = None, ignore_file_name_case: bool = False,
        any_variant: bool = False,
    ) -> MessageFilter:
        """Match media metadata; optionally require the corresponding typed attachment.

        By default some filters match raw dictionary presence for compatibility.
        The opt-in rejects incomplete metadata that cannot produce the local
        attachment model. This does not download the file, validate its contents
        or establish that the remote file is available. The existing choice of
        photo variant and animation/document arbitration still apply.
        Only photo with any_variant=True checks all usable reported variants;
        one variant must satisfy every supplied metadata condition. Unknown
        size cannot satisfy size bounds. No variant is returned or downloaded;
        a match is not proof of actual transfer size.

        file_name_ends_with matches a literal suffix, not a path or verified
        extension. ignore_file_name_case explicitly casefolds both the exact
        and suffix filename conditions; all supplied conditions must match.
        These options use plain valid UTF-8 filenames and patterns bounded
        at 4096 code points and 16 KiB, without trimming or inspecting files.
        They do not prove a file's content, format, or safety.
        """
        if type(any_variant) is not bool:
            raise TypeError("Media filter any_variant must be a boolean.")
        if any_variant and self._field != "photo":
            raise ValueError("Media filter any_variant is only supported for photo.")
        if type(require_typed) is not bool:
            raise TypeError("Media filter require_typed must be a boolean.")
        if type(ignore_file_name_case) is not bool:
            raise TypeError("Media filter ignore_file_name_case must be a boolean.")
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
        filename_patterns = file_name_ends_with is not None or ignore_file_name_case
        if filename_patterns:
            required.add("file_name")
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
        if ignore_file_name_case and file_name is None and file_name_ends_with is None:
            raise ValueError("ignore_file_name_case requires a filename condition.")

        expected_name, expected_suffix = file_name, file_name_ends_with
        if filename_patterns:
            for value in (expected_name, expected_suffix):
                if value is not None:
                    if type(value) is not str:
                        raise TypeError("Filename patterns must be plain strings.")
                    if _bounded_file_name(value) is None:
                        raise ValueError("Filename patterns require bounded valid UTF-8 text.")
            if ignore_file_name_case:
                expected_name = expected_name.casefold() if expected_name is not None else None
                expected_suffix = expected_suffix.casefold() if expected_suffix is not None else None
            # The opt-in comparisons below include the exact filename, while
            # default exact-only comparisons continue to use raw equality.
            equalities["file_name"] = None

        def matches_data(data: dict[str, Any]) -> bool:
            for key, low, high in bounds:
                if low is None and high is None:
                    continue
                value = _media_size(data) if key == "file_size" else data.get(key)
                if type(value) is not int or value < 0 or (low is not None and value < low) or (
                    high is not None and value > high
                ):
                    return False
            if filename_patterns:
                actual = _bounded_file_name(data.get("file_name"))
                if actual is None:
                    return False
                if ignore_file_name_case:
                    actual = actual.casefold()
                if expected_name is not None and actual != expected_name:
                    return False
                if expected_suffix is not None and not actual.endswith(expected_suffix):
                    return False
            return all(data.get(key) == value for key, value in equalities.items() if value is not None)

        def matches(message: Message) -> bool:
            if any_variant:
                candidates = iter(message._photo_items())
                first = next(candidates, None)
                if first is None or (caption is not None and message.caption != caption):
                    return False
                return matches_data(first) or any(matches_data(data) for data in candidates)
            data = self._get_media(message)
            if data is None or (caption is not None and message.caption != caption):
                return False
            # Photo selection above already uses _photo_items(), the same
            # validated source as Message.photo; for other kinds use the typed
            # model corresponding to the already-selected raw attachment.
            if require_typed and self._field != "photo" and getattr(message, self._field) is None:
                return False
            return matches_data(data)

        return MessageFilter(matches)


photo = _MediaFilter("photo", "width", "height")
video = _MediaFilter("video", "duration", "width", "height", "mime_type", "file_name")
animation = _MediaFilter("animation", "duration", "width", "height", "mime_type", "file_name")
audio = _MediaFilter("audio", "duration", "mime_type", "file_name", "title")
voice = _MediaFilter("voice", "duration", "mime_type")
document = _MediaFilter("document", "mime_type", "file_name")
sticker = _MediaFilter("sticker", "width", "height", "type")
