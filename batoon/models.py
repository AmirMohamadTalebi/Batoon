from __future__ import annotations

from collections.abc import Awaitable, Callable, Iterator, Sequence
from dataclasses import dataclass, field
from enum import Enum
from itertools import islice
import json
import math
from operator import attrgetter
from pathlib import Path
import re
from typing import TYPE_CHECKING, Any, Literal, Self, TypeVar, cast, get_args, overload, NoReturn

from .album import AlbumPhoto, AlbumVideo, AlbumDocument, AlbumAudio
from ._phone_text import _normalize_phone_number
from .command_tokens import CommandTokens, _text_problem, _tokenize
from .keyboard import InlineKeyboard, ReplyKeyboardMarkup, ReplyKeyboardRemove, callback_int, callback_value
from .web_app_json import WebAppJSONResult, _parse_web_app_json
from .telegram_link_preview import TelegramLinkPreviewOptions

if TYPE_CHECKING:
    from .client import Bot, ChatAction
    from .file_download_batch import FileDownloadBatch
    from .text_send_batch import TextSendBatch


def _is_telegram_bot(bot: object) -> bool:
    from .client import _webhook_platform

    return _webhook_platform(bot) == "telegram"


_TELEGRAM_SPECIAL_CONTEXT_FIELDS = frozenset((
    "business_connection_id", "guest_query_id", "direct_messages_topic", "direct_messages_topic_id",
    "receiver_user", "ephemeral_message_id", "ephemeral_message_parameters",
    # Telegram's previous ephemeral-send fields were replaced by the object.
    "receiver_user_id", "callback_query_id",
))

# Telegram Bot API Message fields compatible with an ordinary animation.
# Text-only, special-context and other primary/service-content fields are
# intentionally excluded. Unknown future fields also keep the generic
# compatibility pair ambiguous until their meaning is established.
_TELEGRAM_ANIMATION_ALIAS_FIELDS = frozenset((
    "message_id", "message_thread_id", "from", "sender_chat", "sender_boost_count",
    "sender_tag", "date", "chat", "forward_origin", "is_topic_message",
    "is_automatic_forward", "reply_to_message", "external_reply", "quote",
    "reply_to_story", "reply_to_checklist_task_id", "reply_to_poll_option_id",
    "via_bot", "edit_date", "has_protected_content", "is_from_offline",
    "is_paid_post", "media_group_id", "author_signature", "paid_star_count",
    "effect_id", "animation", "document", "caption", "caption_entities",
    "show_caption_above_media", "has_media_spoiler", "reply_markup",
))

# Bale's official Message schema also reports a compatibility document
# for an animation. Its ordinary metadata differs from Telegram's
# (e.g. legacy forward fields); do not infer one provider's wire schema.
_BALE_ANIMATION_ALIAS_FIELDS = frozenset((
    "message_id", "message_thread_id", "from", "date", "chat", "sender_chat",
    "forward_from", "forward_from_chat", "forward_from_message_id", "forward_date",
    "reply_to_message", "edit_date", "media_group_id", "animation", "document",
    "caption", "caption_entities", "reply_markup",
))
_BALE_ANIMATION_CHAT_FIELDS = frozenset(("id", "type", "title", "username", "first_name", "last_name"))



def _ordinary_telegram_context(bot: object, raw: object) -> bool:
    """Whether a chat/message address may be used in the ordinary bot namespace."""
    return not _is_telegram_bot(bot) or _ordinary_telegram_raw(raw)


def _ordinary_telegram_raw(raw: object) -> bool:
    """Provider-free validation of native ordinary address metadata."""
    # Business/guest chats may have overlapping IDs; channel direct messages
    # require a distinct topic address that ordinary bound helpers do not retain.
    # Ephemeral messages are private inside a chat; an ordinary answer would
    # risk sending publicly. Even malformed presence cannot prove an ordinary
    # chat destination.
    if (type(raw) is not dict
            or any(type(key) is not str or key in _TELEGRAM_SPECIAL_CONTEXT_FIELDS for key in raw)):
        return False
    if "chat" not in raw:
        return True  # Preserve intentionally partial ordinary receipts.
    chat = raw["chat"]
    return (type(chat) is dict and all(type(key) is str for key in chat)
            and "is_direct_messages" not in chat)


def _check_bound_telegram_context_params(bot: object, params: dict[str, Any]) -> None:
    """Validate ordinary typed/bound request selectors before any I/O."""
    if not _is_telegram_bot(bot):
        return
    if _TELEGRAM_SPECIAL_CONTEXT_FIELDS & params.keys():
        raise ValueError(
            "Ordinary typed helpers do not support Telegram business or guest contexts, direct-message topics, "
            "or ephemeral messages."
        )
    from .client import _check_native_positive_id

    topic = params.get("message_thread_id")
    if topic is not None:
        _check_native_positive_id(topic, "message_thread_id")
    reply = params.get("reply_parameters")
    if reply is not None:
        if type(reply) is not dict:
            raise ValueError("Ordinary typed Telegram reply_parameters must be a plain dictionary.")
        # Snapshot before examining keys. Do not execute custom mapping hooks
        # or allow an opaque JSON string to smuggle an ephemeral reply target.
        snapshot = reply.copy()
        if any(type(key) is not str for key in snapshot) or "ephemeral_message_id" in snapshot:
            raise ValueError("Ordinary typed Telegram helpers cannot target an ephemeral reply.")
        _check_native_positive_id(snapshot.get("message_id"), "reply_parameters.message_id")
        if "chat_id" in snapshot:
            from .client import _check_native_telegram_chat_target

            _check_native_telegram_chat_target(bot, snapshot["chat_id"], "reply_parameters.chat_id")
        if "allow_sending_without_reply" in snapshot:
            allow = snapshot["allow_sending_without_reply"]
            if type(allow) is not bool:
                raise TypeError("reply_parameters.allow_sending_without_reply must be a boolean.")
            if allow and "chat_id" in snapshot:
                raise ValueError("Cross-chat Telegram replies cannot allow sending without a reply.")
        params["reply_parameters"] = snapshot


_SendMarkup = InlineKeyboard | ReplyKeyboardMarkup | ReplyKeyboardRemove | dict[str, Any]
_MediaKind = Literal["photo", "video", "document", "audio", "voice", "animation", "sticker"]
_MediaDownloadTargetT = TypeVar("_MediaDownloadTargetT", bound=tuple[Path | str, int])


@dataclass(frozen=True, slots=True, init=False)
class MediaAttachmentInfo:
    """Detached reported attachment metadata; no file content or availability proof."""

    kind: _MediaKind
    file_id: str = field(repr=False)
    file_unique_id: str | None = field(repr=False)
    file_size: int | None

    def __init__(self) -> None:
        raise TypeError("Use Message.inspect_media to obtain attachment metadata.")

    @classmethod
    def _create(
        cls, kind: _MediaKind, file_id: str, file_unique_id: str | None, file_size: int | None,
    ) -> Self:
        result = object.__new__(cls)
        object.__setattr__(result, "kind", kind)
        object.__setattr__(result, "file_id", file_id)
        object.__setattr__(result, "file_unique_id", file_unique_id)
        object.__setattr__(result, "file_size", file_size)
        return result

    def __copy__(self) -> Self:
        return self

    def __deepcopy__(self, memo: object) -> Self:
        return self

    def __reduce_ex__(self, protocol: object) -> NoReturn:
        raise TypeError("Media attachment reports cannot be serialized.")

    def __setstate__(self, state: object) -> None:
        raise TypeError("Media attachment reports cannot be restored.")


class _MarkupDefault(Enum):
    KEEP = "keep"


_WebhookDeliveryStatus = Literal[
    "no_webhook_matches", "webhook_matches", "unexpected_webhook",
    "webhook_missing", "webhook_mismatch", "reported_invalid",
]
_MAX_WEBHOOK_CHECK_CHARS = 4096


@dataclass(frozen=True, slots=True, init=False)
class WebhookDeliveryReport:
    """Local comparison of reported delivery configuration, not delivery proof."""

    status: _WebhookDeliveryStatus

    def __init__(self) -> None:
        raise TypeError("Use WebhookInfo.check_delivery to obtain a report.")

    @classmethod
    def _create(cls, status: _WebhookDeliveryStatus) -> Self:
        result = object.__new__(cls)
        object.__setattr__(result, "status", status)
        return result

    @property
    def matches(self) -> bool:
        return self.status in ("no_webhook_matches", "webhook_matches")

    def __copy__(self) -> Self:
        return self

    def __deepcopy__(self, memo: object) -> Self:
        return self

    def __reduce_ex__(self, protocol: object) -> NoReturn:
        raise TypeError("Webhook delivery reports cannot be serialized.")

    def __setstate__(self, state: object) -> None:
        raise TypeError("Webhook delivery reports cannot be restored.")


@dataclass(frozen=True, slots=True)
class WebhookInfo:
    """Status returned by getWebhookInfo on the selected bot platform.

    Telegram diagnostics are the reported count and most recent error Unix
    times; None means unknown, not zero or a healthy/reachable webhook.
    Telegram documents the pending count as required, but Batoon continues
    to accept legacy URL-only responses. Bale documents only the URL.
    Equality, hashing and repr retain URL/platform-only behavior.
    """
    url: str = field(repr=False)
    platform: Literal["bale", "telegram"] = field(default="bale", kw_only=True, repr=False)
    pending_update_count: int | None = field(default=None, kw_only=True, repr=False, compare=False)
    last_error_date: int | None = field(default=None, kw_only=True, repr=False, compare=False)
    last_synchronization_error_date: int | None = field(default=None, kw_only=True, repr=False, compare=False)

    def __post_init__(self) -> None:
        from .client import _validate_bot_platform
        _validate_bot_platform(self.platform)
        for value in (self.pending_update_count, self.last_error_date, self.last_synchronization_error_date):
            if value is None:
                continue
            if self.platform != "telegram":
                raise ValueError("Webhook queue and error diagnostics are available only on Telegram.")
            if type(value) is not int:
                raise TypeError("Webhook diagnostic values must be plain integers or None.")
            if value < 0:
                raise ValueError("Webhook diagnostic values must be nonnegative.")

    @property
    def is_active(self) -> bool:
        return bool(self.url)


    def check_delivery(self, expected_url: str | None = None) -> WebhookDeliveryReport:
        """Compare reported webhook configuration with an explicit expected endpoint.

        None means no configured webhook is expected. No network request,
        endpoint normalization, reachability check or delivery verification.
        """
        from .client import _is_webhook_endpoint, _validate_bot_platform

        _validate_bot_platform(self.platform)
        if expected_url is not None:
            if type(expected_url) is not str:
                raise TypeError("Expected webhook URL must be a plain string or None.")
            if len(expected_url) > _MAX_WEBHOOK_CHECK_CHARS or not _is_webhook_endpoint(expected_url, platform=self.platform):
                raise ValueError("Expected webhook URL must be a valid bounded HTTPS endpoint.")
        reported = getattr(self, "url", None)
        status: _WebhookDeliveryStatus
        if (
            type(reported) is not str or len(reported) > _MAX_WEBHOOK_CHECK_CHARS
            or (reported != "" and not _is_webhook_endpoint(reported, platform=self.platform))
        ):
            status = "reported_invalid"
        elif reported == "":
            status = "no_webhook_matches" if expected_url is None else "webhook_missing"
        elif expected_url is None:
            status = "unexpected_webhook"
        elif reported == expected_url:
            status = "webhook_matches"
        else:
            status = "webhook_mismatch"
        return WebhookDeliveryReport._create(status)


@dataclass(frozen=True, slots=True)
class Contact:
    """Shared contact card; the contact need not be the message sender."""
    phone_number: str = field(repr=False)
    first_name: str = field(repr=False)
    last_name: str | None = field(default=None, repr=False)
    user_id: int | None = field(default=None, repr=False)

    @property
    def full_name(self) -> str | None:
        """Display available contact name parts; never infer the sender or identity."""
        return _join_name_parts(self.first_name, self.last_name)


    @property
    def normalized_phone_number(self) -> str | None:
        """Normalize a strict, bounded subset of phone-number spelling.

        Retain an explicit leading plus and leading zeros. Allow 1–32 Unicode
        decimal digits separated by single ASCII spaces or hyphens. Ignore
        outer ASCII spaces only. This is not validation or country inference.
        """
        return _normalize_phone_number(self.phone_number)


@dataclass(frozen=True, slots=True)
class LocationPointDistance:
    """Index and approximate spherical distance to an explicit static point."""

    index: int
    distance_meters: float = field(repr=False)


# Stable sort retains the append/input order for exact distance ties.
_LOCATION_DISTANCE_KEY = attrgetter("distance_meters")


@dataclass(frozen=True, slots=True)
class Location:
    """Reported shared point and optional Telegram metadata; no tracking or I/O."""
    latitude: float = field(repr=False)
    longitude: float = field(repr=False)
    horizontal_accuracy: float | None = field(default=None, kw_only=True, repr=False)
    live_period: int | None = field(default=None, kw_only=True, repr=False)
    heading: int | None = field(default=None, kw_only=True, repr=False)
    proximity_alert_radius: int | None = field(default=None, kw_only=True, repr=False)


    def distance_meters_to(self, latitude: float, longitude: float) -> float:
        """Return approximate spherical straight-line meters to an explicit point.

        Use a 6,371 km mean-radius sphere, not terrain, routing or accuracy
        metadata. Both positions must be finite latitude/longitude pairs.
        """
        lat1, lon1 = self.latitude, self.longitude
        if (
            type(lat1) not in (int, float) or type(latitude) not in (int, float)
            or type(lon1) not in (int, float) or type(longitude) not in (int, float)
        ):
            raise TypeError("Location distance requires plain numeric coordinates.")
        if not (-90 <= lat1 <= 90 and -90 <= latitude <= 90
                and -180 <= lon1 <= 180 and -180 <= longitude <= 180):
            raise ValueError("Location distance requires finite coordinates within latitude and longitude bounds.")
        lat1_r, lat2_r = math.radians(lat1), math.radians(latitude)
        delta_lon = math.radians(math.remainder(longitude - lon1, 360)) / 2
        # The two half-chords are computed independently instead of subtracting
        # the squared first chord from 1 near an antipode. A pole has no
        # longitudinal component, irrespective of floating-point cos(pi/2).
        shared = (0.0 if abs(lat1) == 90 or abs(latitude) == 90 else
                  math.sqrt(math.cos(lat1_r) * math.cos(lat2_r)))
        half = math.hypot(math.sin(math.radians(latitude - lat1) / 2), shared * math.sin(delta_lon))
        other = math.hypot(math.sin(math.radians(latitude + lat1) / 2), shared * math.cos(delta_lon))
        return 12_742_000.0 * math.atan2(half, other)

    def rank_points(
        self, points: list[tuple[float, float]] | tuple[tuple[float, float], ...], *,
        limit: int | None = None,
    ) -> tuple[LocationPointDistance, ...]:
        """Rank explicit developer-owned static points by approximate distance.

        Accept 1–128 plain latitude/longitude tuples in a plain list or
        tuple. Validate every point with distance_meters_to() before any
        result is returned, including points omitted by the optional limit.
        Return zero-based indices and approximate spherical meters, sorted
        by computed distance then input index for exact computed ties.
        The optional plain integer limit is 1–128; a limit above the point
        count returns all points. Results retain no coordinates or labels,
        and accuracy metadata is ignored. No current location is inferred;
        no road-distance estimate, routing, tracking or I/O occurs. Distances
        are not a precision or availability guarantee.
        """
        if type(self) is not Location:
            raise TypeError("Point ranking requires a native Location.")
        if limit is not None:
            if type(limit) is not int:
                raise TypeError("Point ranking limit must be an integer or None.")
            if not 1 <= limit <= 128:
                raise ValueError("Point ranking limit must be between 1 and 128.")
        if type(points) not in (list, tuple):
            raise TypeError("Point ranking requires a plain list or tuple of coordinate pairs.")
        if not 1 <= len(points) <= 128:
            raise ValueError("Point ranking requires between 1 and 128 points.")
        snapshot = tuple(points[:129])
        if not 1 <= len(snapshot) <= 128:
            raise ValueError("Point ranking requires between 1 and 128 points.")
        ranked: list[LocationPointDistance] = []
        for index, point in enumerate(snapshot):
            if type(point) is not tuple or len(point) != 2:
                raise TypeError("Point ranking requires plain latitude/longitude pairs.")
            distance = Location.distance_meters_to(self, point[0], point[1])
            ranked.append(LocationPointDistance(index, distance))
        ranked.sort(key=_LOCATION_DISTANCE_KEY)
        return tuple(ranked[:limit])


@dataclass(frozen=True, slots=True)
class Dice:
    """Reported Telegram dice animation and score, not a fairness guarantee."""
    emoji: str = field(repr=False)
    value: int = field(repr=False)


_TELEGRAM_DICE_MAX = {"🎲": 6, "🎯": 6, "🎳": 6, "🏀": 5, "⚽": 5, "🎰": 64}


@dataclass(frozen=True, slots=True)
class PollOption:
    """Reported option text and count; zero may mean the count is unknown."""
    text: str = field(repr=False)
    voter_count: int = field(repr=False)
    persistent_id: str | None = field(default=None, kw_only=True, repr=False)


@dataclass(frozen=True, slots=True, init=False)
class PollTally:
    """Count-only arithmetic on a reported poll, not an inferred result.

    The option counts are in original order and selection count is their
    exact arithmetic sum. The separately reported voter count is retained
    unchanged, even if the two totals differ. Leading indices are zero-based
    and include every option tied for the highest positive reported count.
    All-zero reported counts produce no leading indices because zero may
    indicate unavailable counts. No winner, correctness, unique voters or
    percentages are inferred. Repr contains no option content or counts.
    """

    reported_option_counts: tuple[int, ...] = field(repr=False)
    reported_total_voter_count: int = field(repr=False)
    reported_selection_count: int = field(repr=False)
    leading_option_indices: tuple[int, ...] = field(repr=False)

    def __init__(self) -> None:
        raise TypeError("Use Poll.reported_tally() to obtain a tally.")

    @classmethod
    def _create(cls, counts: tuple[int, ...], total: int) -> Self:
        highest = max(counts)
        result = object.__new__(cls)
        object.__setattr__(result, "reported_option_counts", counts)
        object.__setattr__(result, "reported_total_voter_count", total)
        object.__setattr__(result, "reported_selection_count", sum(counts))
        object.__setattr__(result, "leading_option_indices",
                           tuple(index for index, count in enumerate(counts) if highest > 0 and count == highest))
        return result

    def __copy__(self) -> Self:
        return self

    def __deepcopy__(self, memo: object) -> Self:
        return self

    def __setstate__(self, state: object) -> NoReturn:
        raise TypeError("Poll tallies cannot be restored.")

    def __reduce_ex__(self, protocol: object) -> NoReturn:
        raise TypeError("Poll tallies cannot be serialized.")


@dataclass(frozen=True, slots=True)
class Poll:
    """Detached subset of a reported Telegram poll, never a voting authorization."""
    id: str = field(repr=False)
    question: str = field(repr=False)
    options: tuple[PollOption, ...] = field(repr=False)
    total_voter_count: int = field(repr=False)
    is_closed: bool = field(repr=False)
    is_anonymous: bool = field(repr=False)
    type: Literal["regular", "quiz"] = field(repr=False)
    correct_option_ids: tuple[int, ...] | None = field(default=None, kw_only=True, repr=False)

    def reported_tally(self) -> PollTally:
        """Summarize existing Telegram-reported counts only, without any I/O.

        Use the same local 1–128 options and nonnegative signed-64-bit
        per-count bounds as the reported model. This is not a validation of
        unrelated poll metadata and cannot prove completeness, counts'
        meaning, voter identity or election outcome. No option texts,
        identifiers or quiz answer metadata are inspected or retained.
        """
        if type(self) is not Poll:
            raise TypeError("Poll tally requires a native Poll object.")
        try:
            options, total = self.options, self.total_voter_count
        except AttributeError:
            raise ValueError("Poll tally requires initialized count metadata.") from None
        if type(options) is not tuple or type(total) is not int:
            raise TypeError("Poll tally requires a native option tuple and integer total.")
        if not 1 <= len(options) <= 128 or not 0 <= total < 2**63:
            raise ValueError("Poll tally count metadata is outside its reported bounds.")
        counts: list[int] = []
        for option in options:
            if type(option) is not PollOption:
                raise TypeError("Poll tally requires native PollOption objects.")
            try:
                count = option.voter_count
            except AttributeError:
                raise ValueError("Poll tally requires initialized count metadata.") from None
            if type(count) is not int:
                raise TypeError("Poll tally requires plain integer option counts.")
            if not 0 <= count < 2**63:
                raise ValueError("Poll tally option count is outside its reported bounds.")
            counts.append(count)
        return PollTally._create(tuple(counts), total)

    @classmethod
    def _from_optional_dict(cls, data: object) -> Self | None:
        if type(data) is not dict or any(type(key) is not str for key in data):
            return None
        identifier = data.get("id")
        question = data.get("question")
        options = data.get("options")
        count = data.get("total_voter_count")
        closed, anonymous, kind = data.get("is_closed"), data.get("is_anonymous"), data.get("type")
        if (
            type(identifier) is not str or not _valid_wire_identifier(identifier)
            or type(question) is not str or not 1 <= len(question) <= 300 or not _valid_wire_identifier(question)
            or type(count) is not int or not 0 <= count < 2**63
            or type(closed) is not bool or type(anonymous) is not bool
            or type(kind) is not str or kind not in ("regular", "quiz")
        ):
            return None
        option_snapshot = _telegram_bounded_list(options, minimum=1)
        if option_snapshot is None:
            return None
        parsed: list[PollOption] = []
        for option in option_snapshot:
            if type(option) is not dict or any(type(key) is not str for key in option):
                return None
            text, voters = option.get("text"), option.get("voter_count")
            if (type(text) is not str or not 1 <= len(text) <= 100 or not _valid_wire_identifier(text)
                    or type(voters) is not int or not 0 <= voters < 2**63):
                return None
            persistent = option.get("persistent_id")
            parsed.append(PollOption(text, voters, persistent_id=persistent if (
                type(persistent) is str and _valid_wire_identifier(persistent)
            ) else None))
        # Current Telegram reports plural correct indices. Keep optional unknown
        # or malformed metadata in raw instead of deriving an answer from counts.
        indices = data.get("correct_option_ids")
        correct = None
        if kind == "quiz":
            snapshot = _telegram_bounded_list(indices, minimum=1, maximum=len(parsed))
            if (snapshot is not None
                    and all(type(index) is int and 0 <= index < len(parsed) for index in snapshot)
                    and len(set(snapshot)) == len(snapshot)):
                correct = snapshot
        return cls(identifier, question, tuple(parsed), count, closed, anonymous,
                   cast(Literal["regular", "quiz"], kind),
                   correct_option_ids=correct)


@dataclass(frozen=True, slots=True)
class WebAppData:
    """Untrusted Mini App text; not parsed automatically or executed by Batoon."""
    data: str = field(repr=False)

    def parse_json(self) -> WebAppJSONResult:
        """Explicitly decode bounded untrusted JSON without interpreting its fields.

        Only an object is accepted; the original data remains unchanged.
        Input is limited to 64 KiB of valid UTF-8 (and 65536 code points),
        at most 32 containers of
        nesting and 8192 values/keys/containers. Duplicate keys, lone
        surrogates, out-of-range signed 64-bit integers and nonfinite numbers
        are rejected. Floats use normal finite Python float semantics, not
        exact decimal arithmetic. This is not a schema, authorization,
        identity, provenance or execution check, and performs no I/O.
        """
        return _parse_web_app_json(self.data)


@dataclass(frozen=True, slots=True)
class ForumTopic:
    message_thread_id: int
    name: str


@dataclass(frozen=True, slots=True)
class ForumTopicCreated:
    raw: dict[str, Any] = field(repr=False)


@dataclass(frozen=True, slots=True)
class BotCommand:
    command: str
    description: str


def _wire_string(value: object) -> str | None:
    return value if isinstance(value, str) else None


def _display_name_part(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    part = str.strip(value)
    if not part:
        return None
    try:
        str.encode(part, "utf-8")
    except UnicodeError:
        return None
    return part


def _join_name_parts(first: object, last: object) -> str | None:
    first_part = _display_name_part(first)
    last_part = _display_name_part(last)
    if first_part is None:
        return last_part
    if last_part is None:
        return first_part
    return f"{first_part} {last_part}"


def _wire_bool(value: object) -> bool | None:
    return value if type(value) is bool else None


def _wire_int(value: object) -> int | None:
    return value if type(value) is int else None


def _reported_receipt_identity_conflicts(raw: object, *, chat_id: int, message_id: int) -> bool:
    # Genuine adapter receipts may omit raw fields. Check only explicitly
    # reported identifiers, preserving partial metadata and the typed IDs.
    if not isinstance(raw, dict):
        return False
    reported_message_id = dict.get(raw, "message_id", message_id)
    reported_chat = dict.get(raw, "chat")
    reported_chat_id = dict.get(reported_chat, "id", chat_id) if isinstance(reported_chat, dict) else chat_id
    return (type(reported_message_id) is not int or reported_message_id != message_id
            or type(reported_chat_id) is not int or reported_chat_id != chat_id)


def _validate_wire_text(value: object, name: str) -> None:
    if not isinstance(value, str):
        raise TypeError(f"{name} must be a string.")
    try:
        str.encode(value, "utf-8")
    except UnicodeError:
        pass
    else:
        return
    # Do not keep an encoding exception containing the original private value.
    raise ValueError(f"{name} must be valid UTF-8 text.")


BotSetupField = Literal[
    "id", "is_bot", "can_join_groups", "has_topics_enabled", "allows_users_to_create_topics"
]


@dataclass(frozen=True, slots=True, init=False)
class BotSetupReport:
    """Names of matched, mismatched and unknown reported bot settings."""

    matched: tuple[BotSetupField, ...]
    mismatched: tuple[BotSetupField, ...]
    unknown: tuple[BotSetupField, ...]

    def __init__(self) -> None:
        raise TypeError("Use User.check_bot_setup to obtain a report.")

    @classmethod
    def _create(
        cls, matched: tuple[BotSetupField, ...], mismatched: tuple[BotSetupField, ...],
        unknown: tuple[BotSetupField, ...],
    ) -> Self:
        result = object.__new__(cls)
        object.__setattr__(result, "matched", matched)
        object.__setattr__(result, "mismatched", mismatched)
        object.__setattr__(result, "unknown", unknown)
        return result

    @property
    def ok(self) -> bool:
        return bool(self.matched) and not self.mismatched and not self.unknown

    def __copy__(self) -> Self:
        return self

    def __deepcopy__(self, memo: object) -> Self:
        return self

    def __reduce_ex__(self, protocol: object) -> NoReturn:
        raise TypeError("Bot setup reports cannot be serialized.")

    def __setstate__(self, state: object) -> None:
        raise TypeError("Bot setup reports cannot be restored.")


@dataclass(frozen=True, slots=True)
class User:
    id: int = field(repr=False)
    first_name: str | None = field(default=None, repr=False)
    is_bot: bool | None = None
    last_name: str | None = field(default=None, repr=False)
    username: str | None = field(default=None, repr=False)
    language_code: str | None = field(default=None, repr=False)
    has_main_web_app: bool | None = None
    has_topics_enabled: bool | None = None
    allows_users_to_create_topics: bool | None = None
    can_join_groups: bool | None = None
    raw: dict[str, Any] = field(default_factory=dict, repr=False, compare=False)
    # Telegram-only reported getMe settings, not ordinary sender permissions.
    can_read_all_group_messages: bool | None = field(default=None, kw_only=True)
    supports_inline_queries: bool | None = field(default=None, kw_only=True)

    @property
    def full_name(self) -> str | None:
        """Join available nonblank name parts for display; not a verified identity."""
        return _join_name_parts(self.first_name, self.last_name)

    def check_bot_setup(
        self, *, expected_id: int, can_join_groups: bool | None = None,
        has_topics_enabled: bool | None = None, allows_users_to_create_topics: bool | None = None,
    ) -> BotSetupReport:
        """Compare a reported User with explicit expected bot identity and settings.

        This local comparison does not authenticate a bot, infer permissions,
        or verify that the reported profile is still current.
        """
        if type(expected_id) is not int:
            raise TypeError("Expected bot ID must be an integer.")
        if expected_id <= 0:
            raise ValueError("Expected bot ID must be positive.")
        settings: tuple[tuple[BotSetupField, bool | None], ...] = (
            ("is_bot", True), ("can_join_groups", can_join_groups),
            ("has_topics_enabled", has_topics_enabled),
            ("allows_users_to_create_topics", allows_users_to_create_topics),
        )
        if any(value is not None and type(value) is not bool for _, value in settings):
            raise TypeError("Expected bot options must be booleans or None.")
        matched: list[BotSetupField] = []
        mismatched: list[BotSetupField] = []
        unknown: list[BotSetupField] = []
        reported_id = getattr(self, "id", None)
        if type(reported_id) is not int or reported_id <= 0:
            unknown.append("id")
        elif reported_id == expected_id:
            matched.append("id")
        else:
            mismatched.append("id")
        for name, expected in settings:
            if expected is None:
                continue
            actual = getattr(self, name, None)
            if type(actual) is not bool:
                unknown.append(name)
            elif actual is expected:
                matched.append(name)
            else:
                mismatched.append(name)
        return BotSetupReport._create(tuple(matched), tuple(mismatched), tuple(unknown))

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Self:
        user_id = _wire_int(data["id"])
        if user_id is None:
            raise TypeError("User ID must be an integer.")
        return cls(
            id=user_id,
            first_name=_wire_string(data.get("first_name")),
            is_bot=_wire_bool(data.get("is_bot")),
            last_name=_wire_string(data.get("last_name")),
            username=_wire_string(data.get("username")),
            language_code=_wire_string(data.get("language_code")),
            has_main_web_app=_wire_bool(data.get("has_main_web_app")),
            has_topics_enabled=_wire_bool(data.get("has_topics_enabled")),
            allows_users_to_create_topics=_wire_bool(data.get("allows_users_to_create_topics")),
            can_join_groups=_wire_bool(data.get("can_join_groups")),
            raw=data,
        )


ChatPermissionName = Literal[
    "can_pin_messages", "can_delete_messages", "can_manage_video_chats",
    "can_restrict_members", "can_promote_members", "can_change_info",
    "can_invite_users", "can_post_stories", "can_post_messages", "can_edit_messages",
    "can_send_messages", "can_send_audios", "can_send_documents", "can_send_photos",
    "can_send_videos",
    "can_manage_chat", "can_edit_stories", "can_delete_stories", "can_manage_topics",
    "can_manage_direct_messages", "can_manage_tags", "can_send_welcome_messages",
]
_CHAT_PERMISSION_NAMES = get_args(ChatPermissionName)


@dataclass(frozen=True, slots=True, init=False)
class ChatPermissionReport:
    """Explicit granted, denied and unknown flags from a local member snapshot."""

    granted: tuple[ChatPermissionName, ...]
    denied: tuple[ChatPermissionName, ...]
    unknown: tuple[ChatPermissionName, ...]

    def __init__(self) -> None:
        raise TypeError("Use ChatMember.check_permissions to obtain a report.")

    @classmethod
    def _create(
        cls,
        granted: tuple[ChatPermissionName, ...],
        denied: tuple[ChatPermissionName, ...],
        unknown: tuple[ChatPermissionName, ...],
    ) -> Self:
        result = object.__new__(cls)
        object.__setattr__(result, "granted", granted)
        object.__setattr__(result, "denied", denied)
        object.__setattr__(result, "unknown", unknown)
        return result

    @property
    def all_granted(self) -> bool:
        return bool(self.granted) and not self.denied and not self.unknown

    def __copy__(self) -> Self:
        return self

    def __deepcopy__(self, memo: object) -> Self:
        return self

    def __reduce_ex__(self, protocol: object) -> NoReturn:
        raise TypeError("Chat permission reports cannot be serialized.")

    def __setstate__(self, state: object) -> None:
        raise TypeError("Chat permission reports cannot be restored.")


@dataclass(frozen=True, slots=True)
class ChatMember:
    status: str
    user: User
    can_pin_messages: bool | None = None
    can_delete_messages: bool | None = None
    can_manage_video_chats: bool | None = None
    can_restrict_members: bool | None = None
    can_promote_members: bool | None = None
    can_change_info: bool | None = None
    can_invite_users: bool | None = None
    can_post_stories: bool | None = None
    can_post_messages: bool | None = None
    can_edit_messages: bool | None = None
    is_member: bool | None = None
    can_send_messages: bool | None = None
    can_send_audios: bool | None = None
    can_send_documents: bool | None = None
    can_send_photos: bool | None = None
    can_send_videos: bool | None = None
    raw: dict[str, Any] = field(default_factory=dict, repr=False, compare=False)
    can_manage_chat: bool | None = field(default=None, kw_only=True)
    can_edit_stories: bool | None = field(default=None, kw_only=True)
    can_delete_stories: bool | None = field(default=None, kw_only=True)
    can_manage_topics: bool | None = field(default=None, kw_only=True)
    can_manage_direct_messages: bool | None = field(default=None, kw_only=True)
    can_manage_tags: bool | None = field(default=None, kw_only=True)
    can_send_welcome_messages: bool | None = field(default=None, kw_only=True)
    is_anonymous: bool | None = field(default=None, kw_only=True)
    can_be_edited: bool | None = field(default=None, kw_only=True, repr=False)
    until_date: int | None = field(default=None, kw_only=True, repr=False)

    def check_permissions(self, *names: ChatPermissionName) -> ChatPermissionReport:
        """Classify explicitly reported permission flags, without inferring roles.

        Require one to twenty-two distinct known names. Unknown means missing or
        not a boolean. Neither status, is_member nor is_anonymous implies a permission.
        This is a local snapshot, not a live check or authorization decision.
        """
        if (
            not 1 <= len(names) <= len(_CHAT_PERMISSION_NAMES)
            or any(type(name) is not str or name not in _CHAT_PERMISSION_NAMES for name in names)
            or len(set(names)) != len(names)
        ):
            raise ValueError("Expected distinct known chat permission names.")
        granted: list[ChatPermissionName] = []
        denied: list[ChatPermissionName] = []
        unknown: list[ChatPermissionName] = []
        for name in names:
            value = getattr(self, name, None)
            if value is True:
                granted.append(name)
            elif value is False:
                denied.append(name)
            else:
                unknown.append(name)
        return ChatPermissionReport._create(tuple(granted), tuple(denied), tuple(unknown))

    @classmethod
    def from_dict(cls, data: dict[str, Any], *, telegram: bool = False) -> Self:
        def flag(name: str) -> bool | None:
            value = data.get(name)
            return value if isinstance(value, bool) else None

        editable = None
        expires = None
        if telegram and type(data) is dict and all(type(key) is str for key in data):
            status = data.get("status")
            if type(status) is str:
                if status == "administrator":
                    editable = _wire_bool(data.get("can_be_edited"))
                reported = data.get("until_date")
                if type(reported) is int and 0 <= reported < 2**63:
                    if status in ("restricted", "kicked") or (status == "member" and reported > 0):
                        expires = reported
        return cls(
            status=data["status"],
            user=User.from_dict(data["user"]),
            can_pin_messages=flag("can_pin_messages"),
            can_delete_messages=flag("can_delete_messages"),
            can_manage_video_chats=flag("can_manage_video_chats"),
            can_restrict_members=flag("can_restrict_members"),
            can_promote_members=flag("can_promote_members"),
            can_change_info=flag("can_change_info"),
            can_invite_users=flag("can_invite_users"),
            can_post_stories=flag("can_post_stories"),
            can_post_messages=flag("can_post_messages"),
            can_edit_messages=flag("can_edit_messages"),
            is_member=flag("is_member"),
            can_send_messages=flag("can_send_messages"),
            can_send_audios=flag("can_send_audios"),
            can_send_documents=flag("can_send_documents"),
            can_send_photos=flag("can_send_photos"),
            can_send_videos=flag("can_send_videos"),
            raw=data,
            can_manage_chat=flag("can_manage_chat"),
            can_edit_stories=flag("can_edit_stories"),
            can_delete_stories=flag("can_delete_stories"),
            can_manage_topics=flag("can_manage_topics"),
            can_manage_direct_messages=flag("can_manage_direct_messages"),
            can_manage_tags=flag("can_manage_tags"),
            can_send_welcome_messages=flag("can_send_welcome_messages"),
            is_anonymous=flag("is_anonymous"),
            can_be_edited=editable,
            until_date=expires,
        )


@dataclass(frozen=True, slots=True)
class Chat:
    id: int = field(repr=False)
    type: str | None = None
    title: str | None = field(default=None, repr=False)
    username: str | None = field(default=None, repr=False)
    first_name: str | None = field(default=None, repr=False)
    last_name: str | None = field(default=None, repr=False)

    @property
    def display_name(self) -> str | None:
        """Prefer the reported chat title, otherwise available name parts."""
        return _display_name_part(self.title) or _join_name_parts(self.first_name, self.last_name)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Self:
        return cls(
            id=data["id"],
            type=_wire_string(data.get("type")),
            title=_wire_string(data.get("title")),
            username=_wire_string(data.get("username")),
            first_name=_wire_string(data.get("first_name")),
            last_name=_wire_string(data.get("last_name")),
        )


_TelegramMemberStatus = Literal["creator", "administrator", "member", "restricted", "left", "kicked"]


def _telegram_event_user(value: object) -> User | None:
    # Unlike a full received-message User, these local event reports retain
    # only three scalar fields and never alias raw actor metadata.
    if type(value) is not dict or any(type(key) is not str for key in value):
        return None
    user_id, first, is_bot = value.get("id"), value.get("first_name"), value.get("is_bot")
    if (type(user_id) is not int or not 0 < user_id < 2**52
            or type(first) is not str or not _valid_wire_identifier(first) or type(is_bot) is not bool):
        return None
    return User(id=user_id, first_name=first, is_bot=is_bot)


def _telegram_event_chat(value: object) -> tuple[int, str] | None:
    if type(value) is not dict or any(type(key) is not str for key in value):
        return None
    chat_id, kind = value.get("id"), value.get("type")
    if (type(chat_id) is not int or chat_id == 0 or abs(chat_id) >= 2**52
            or type(kind) is not str or kind not in ("private", "group", "supergroup", "channel")):
        return None
    return chat_id, kind


def _telegram_event_actor(data: dict[str, Any], chat_key: str) -> tuple[User | None, Chat | None] | None:
    # Call only after validating the containing mapping's exact string keys.
    # Presence, including null, is meaningful for mutually exclusive actors.
    has_user, has_chat = "user" in data, chat_key in data
    if has_user == has_chat:
        return None
    if has_user:
        user = _telegram_event_user(data["user"])
        return (user, None) if user is not None else None
    chat = _telegram_event_chat(data[chat_key])
    return (None, Chat(id=chat[0], type=chat[1])) if chat is not None else None


def _telegram_event_message_coordinates(data: dict[str, Any]) -> tuple[int, int, int] | None:
    chat = _telegram_event_chat(data.get("chat"))
    message_id, date = data.get("message_id"), data.get("date")
    if (chat is None or type(message_id) is not int or not 0 < message_id < 2**63
            or type(date) is not int or not 0 < date < 2**63):
        return None
    return chat[0], message_id, date


def _telegram_bounded_list(
    value: object, *, minimum: int = 0, maximum: int = 128,
) -> tuple[Any, ...] | None:
    if type(value) is not list or not minimum <= len(value) <= maximum:
        return None
    # One extra entry detects growth after len(), without unbounded traversal.
    snapshot = tuple(islice(value, maximum + 1))
    return snapshot if minimum <= len(snapshot) <= maximum else None


@dataclass(frozen=True, slots=True)
class ChatMemberChange:
    """Reported Telegram membership transition; not a current authorization decision."""
    chat_id: int = field(repr=False)
    actor: User = field(repr=False)
    target_user_id: int = field(repr=False)
    old_status: _TelegramMemberStatus = field(repr=False)
    new_status: _TelegramMemberStatus = field(repr=False)
    date: int = field(repr=False)
    old_is_member: bool | None = field(default=None, kw_only=True, repr=False)
    new_is_member: bool | None = field(default=None, kw_only=True, repr=False)

    @property
    def membership_transition(self) -> Literal["joined", "left", "unchanged"] | None:
        """Classify the reported Telegram snapshots, not current membership.

        None means membership cannot be determined from both status values.
        A promotion, demotion or restriction does not itself imply joining
        or leaving; a restricted snapshot needs an explicit native flag.
        """
        def membership(status: str, flag: bool | None) -> bool | None:
            if type(status) is not str or (flag is not None and type(flag) is not bool):
                return None
            if status == "restricted":
                return flag
            if status in ("creator", "administrator", "member"):
                return True if flag is not False else None
            if status in ("left", "kicked"):
                return False if flag is not True else None
            return None

        previous = membership(self.old_status, self.old_is_member)
        current = membership(self.new_status, self.new_is_member)
        if previous is None or current is None:
            return None
        if previous == current:
            return "unchanged"
        return "joined" if current else "left"

    @classmethod
    def _from_optional_dict(cls, data: object) -> Self | None:
        if type(data) is not dict or any(type(key) is not str for key in data):
            return None
        chat = _telegram_event_chat(data.get("chat"))
        actor = _telegram_event_user(data.get("from"))
        date = data.get("date")
        if chat is None or actor is None or type(date) is not int or not 0 < date < 2**63:
            return None

        def member(value: object) -> tuple[int, _TelegramMemberStatus, bool | None] | None:
            if type(value) is not dict or any(type(key) is not str for key in value):
                return None
            status = value.get("status")
            user = value.get("user")
            if (type(status) is not str or status not in get_args(_TelegramMemberStatus)
                    or type(user) is not dict or any(type(key) is not str for key in user)):
                return None
            target_id = user.get("id")
            if type(target_id) is not int or not 0 < target_id < 2**52:
                return None
            return target_id, cast(_TelegramMemberStatus, status), _wire_bool(value.get("is_member"))

        old = member(data.get("old_chat_member"))
        new = member(data.get("new_chat_member"))
        if old is None or new is None or old[0] != new[0]:
            return None
        return cls(chat[0], actor, old[0], old[1], new[1], date,
                   old_is_member=old[2], new_is_member=new[2])


@dataclass(frozen=True, slots=True)
class ChatJoinRequest:
    """Reported Telegram request for review; no approval or permission to contact the requester."""
    chat_id: int = field(repr=False)
    user: User = field(repr=False)
    date: int = field(repr=False)
    user_chat_id: int = field(repr=False)
    bio: str | None = field(default=None, kw_only=True, repr=False)

    @property
    def user_id(self) -> int:
        return self.user.id

    @classmethod
    def _from_optional_dict(cls, data: object) -> Self | None:
        if type(data) is not dict or any(type(key) is not str for key in data):
            return None
        chat, user = _telegram_event_chat(data.get("chat")), _telegram_event_user(data.get("from"))
        date, user_chat_id = data.get("date"), data.get("user_chat_id")
        if (chat is None or user is None or type(date) is not int or not 0 < date < 2**63
                or type(user_chat_id) is not int or not 0 < user_chat_id < 2**52):
            return None
        # No invite-link, contact, or query-related metadata is copied into the
        # report. The temporary user_chat_id is reported only, not a send target.
        bio = data.get("bio")
        bio = bio if type(bio) is str and len(bio) <= 4096 and _valid_wire_identifier(bio) else None
        return cls(chat[0], user, date, user_chat_id, bio=bio)


@dataclass(frozen=True, slots=True)
class MessageGenerationStopped:
    """Reported Telegram preview stop request; no cancellation or authorization occurs."""
    chat_id: int = field(repr=False)
    draft_id: int = field(repr=False)
    message_thread_id: int | None = field(default=None, kw_only=True, repr=False)

    @classmethod
    def _from_optional_dict(cls, data: object) -> Self | None:
        # This event can select live application work. Refuse an unfamiliar
        # body scope rather than guessing that it refers to an ordinary draft.
        if (type(data) is not dict or not _ordinary_telegram_raw(data)
                or any(key not in ("chat", "draft_id", "message_thread_id") for key in data)):
            return None
        chat = _telegram_event_chat(data.get("chat"))
        draft_id = data.get("draft_id")
        if (chat is None or chat[1] != "private" or chat[0] <= 0
                or type(draft_id) is not int or draft_id == 0
                or not -(2**63) <= draft_id < 2**63):
            return None
        thread_id = data.get("message_thread_id")
        if ("message_thread_id" in data
                and (type(thread_id) is not int or not 0 < thread_id < 2**31)):
            return None
        return cls(chat[0], draft_id, message_thread_id=thread_id)


@dataclass(frozen=True, slots=True)
class InlineQuery:
    """Reported Telegram inline search, not an attached chat, authorization or response."""
    query_id: str = field(repr=False)
    user: User = field(repr=False)
    query: str = field(repr=False)
    offset: str = field(repr=False)
    chat_type: Literal["sender", "private", "group", "supergroup", "channel"] | None = field(
        default=None, kw_only=True, repr=False,
    )

    @classmethod
    def _from_optional_dict(cls, data: object) -> Self | None:
        if type(data) is not dict or any(type(key) is not str for key in data):
            return None
        identifier, user = data.get("id"), _telegram_event_user(data.get("from"))
        query, offset = data.get("query"), data.get("offset")
        if (type(identifier) is not str or not _valid_wire_identifier(identifier)
                or user is None or type(query) is not str or len(query) > 256
                or type(offset) is not str or len(offset) > 64):
            return None
        try:
            query.encode("utf-8")
            # Both are untrusted opaque text; empty query or offset is meaningful.
            if len(offset.encode("utf-8")) > 64:
                return None
        except UnicodeError:
            return None
        kind = data.get("chat_type")
        chat_type = kind if type(kind) is str and kind in ("sender", "private", "group", "supergroup", "channel") else None
        return cls(identifier, user, query, offset,
                   chat_type=cast(Literal["sender", "private", "group", "supergroup", "channel"] | None, chat_type))


@dataclass(frozen=True, slots=True)
class ChosenInlineResult:
    """Reported Telegram inline selection, not a verified send or permission to edit."""
    result_id: str = field(repr=False)
    user: User = field(repr=False)
    query: str = field(repr=False)
    inline_message_id: str | None = field(default=None, kw_only=True, repr=False)

    @classmethod
    def _from_optional_dict(cls, data: object) -> Self | None:
        if type(data) is not dict or any(type(key) is not str for key in data):
            return None
        identifier, query = data.get("result_id"), data.get("query")
        user = _telegram_event_user(data.get("from"))
        if (type(identifier) is not str or len(identifier) > 64 or not _valid_wire_identifier(identifier)
                or user is None or type(query) is not str or len(query) > 256):
            return None
        try:
            query.encode("utf-8")
            if len(identifier.encode("utf-8")) > 64:
                return None
        except UnicodeError:
            return None
        inline = data.get("inline_message_id")
        inline = inline if type(inline) is str and _valid_wire_identifier(inline) else None
        return cls(identifier, user, query,
                   inline_message_id=inline)


# Current documented Telegram built-in reaction glyphs, including explicit
# emoji-presentation variants for the same glyph. Future kinds stay in raw.
_TELEGRAM_REACTION_EMOJI = frozenset((
    "❤", "❤️", "👍", "👎", "🔥", "🥰", "👏", "😁", "🤔", "🤯", "😱", "🤬", "😢", "🎉", "🤩", "🤮", "💩",
    "🙏", "👌", "🕊", "🕊️", "🤡", "🥱", "🥴", "😍", "🐳", "❤‍🔥", "❤️‍🔥", "🌚", "🌭", "💯", "🤣", "⚡", "🍌", "🏆",
    "💔", "🤨", "😐", "🍓", "🍾", "💋", "🖕", "😈", "😴", "😭", "🤓", "👻", "👨‍💻", "👀", "🎃", "🙈", "😇", "😨",
    "🤝", "✍", "✍️", "🤗", "🫡", "🎅", "🎄", "☃", "☃️", "💅", "🤪", "🗿", "🆒", "💘", "🙉", "🦄", "😘", "💊",
    "🙊", "😎", "👾", "🤷‍♂", "🤷‍♂️", "🤷", "🤷‍♀", "🤷‍♀️", "😡",
))


@dataclass(frozen=True, slots=True)
class ReactionType:
    """Reported Telegram reaction marker, never a payment or authorization receipt."""
    type: Literal["emoji", "custom_emoji", "paid"] = field(repr=False)
    emoji: str | None = field(default=None, kw_only=True, repr=False)
    custom_emoji_id: str | None = field(default=None, kw_only=True, repr=False)

    @classmethod
    def _from_optional_dict(cls, data: object) -> Self | None:
        if type(data) is not dict or any(type(key) is not str for key in data):
            return None
        kind = data.get("type")
        if type(kind) is not str:
            return None
        payload = data.keys() & {"emoji", "custom_emoji_id"}
        if kind == "emoji" and payload == {"emoji"}:
            emoji = data["emoji"]
            if type(emoji) is str and emoji in _TELEGRAM_REACTION_EMOJI:
                return cls("emoji", emoji=emoji)
        elif kind == "custom_emoji" and payload == {"custom_emoji_id"}:
            identifier = data["custom_emoji_id"]
            if type(identifier) is str and len(identifier) <= 128 and _valid_wire_identifier(identifier):
                return cls("custom_emoji", custom_emoji_id=identifier)
        elif kind == "paid" and not payload:
            return cls("paid")
        return None


@dataclass(frozen=True, slots=True)
class MessageReactionChange:
    """Reported Telegram reaction transition, not a verified identity or payment."""
    chat_id: int = field(repr=False)
    message_id: int = field(repr=False)
    date: int = field(repr=False)
    old_reaction: tuple[ReactionType, ...] = field(repr=False)
    new_reaction: tuple[ReactionType, ...] = field(repr=False)
    user: User | None = field(default=None, kw_only=True, repr=False)
    actor_chat: Chat | None = field(default=None, kw_only=True, repr=False)

    @classmethod
    def _from_optional_dict(cls, data: object) -> Self | None:
        if type(data) is not dict or any(type(key) is not str for key in data):
            return None
        coordinates = _telegram_event_message_coordinates(data)
        actor = _telegram_event_actor(data, "actor_chat")
        if coordinates is None or actor is None:
            return None
        chat_id, message_id, date = coordinates
        user, actor_chat = actor

        def reactions(values: object) -> tuple[ReactionType, ...] | None:
            snapshot = _telegram_bounded_list(values)
            if snapshot is None:
                return None
            result: list[ReactionType] = []
            for value in snapshot:
                item = ReactionType._from_optional_dict(value)
                if item is None:
                    return None
                result.append(item)
            # Preserve the reported sequence; do not infer counts or identity.
            return tuple(result)

        old, new = reactions(data.get("old_reaction")), reactions(data.get("new_reaction"))
        if old is None or new is None:
            return None
        return cls(chat_id, message_id, date, old, new, user=user, actor_chat=actor_chat)


@dataclass(frozen=True, slots=True)
class ReactionCount:
    """One reported aggregate count, not a payment or individual actor record."""
    type: ReactionType = field(repr=False)
    total_count: int = field(repr=False)


@dataclass(frozen=True, slots=True)
class MessageReactionCounts:
    """Reported Telegram aggregate reaction snapshot; not a current/live total guarantee."""
    chat_id: int = field(repr=False)
    message_id: int = field(repr=False)
    date: int = field(repr=False)
    reactions: tuple[ReactionCount, ...] = field(repr=False)

    @classmethod
    def _from_optional_dict(cls, data: object) -> Self | None:
        if type(data) is not dict or any(type(key) is not str for key in data):
            return None
        coordinates = _telegram_event_message_coordinates(data)
        snapshot = _telegram_bounded_list(data.get("reactions"))
        if coordinates is None or snapshot is None:
            return None
        chat_id, message_id, date = coordinates
        parsed: list[ReactionCount] = []
        for item in snapshot:
            if type(item) is not dict or any(type(key) is not str for key in item):
                return None
            reaction = ReactionType._from_optional_dict(item.get("type"))
            total = item.get("total_count")
            if reaction is None or type(total) is not int or not 0 <= total < 2**63:
                return None
            parsed.append(ReactionCount(reaction, total))
        # Preserve provider's sequence and each reported count; never infer or
        # deduplicate actors, derive payment amounts, or add totals together.
        return cls(chat_id, message_id, date, tuple(parsed))


@dataclass(frozen=True, slots=True)
class PollAnswer:
    """Reported Telegram answer and actor; an empty selection reports withdrawal."""
    poll_id: str = field(repr=False)
    option_ids: tuple[int, ...] = field(repr=False)
    user: User | None = field(default=None, repr=False)
    voter_chat: Chat | None = field(default=None, repr=False)
    option_persistent_ids: tuple[str, ...] | None = field(default=None, kw_only=True, repr=False)

    @classmethod
    def _from_optional_dict(cls, data: object) -> Self | None:
        if type(data) is not dict or any(type(key) is not str for key in data):
            return None
        identifier = data.get("poll_id")
        snapshot = _telegram_bounded_list(data.get("option_ids"))
        if (type(identifier) is not str or not _valid_wire_identifier(identifier) or snapshot is None
                or any(type(index) is not int or not 0 <= index < 2**63 for index in snapshot)
                or len(set(snapshot)) != len(snapshot)):
            return None
        actor = _telegram_event_actor(data, "voter_chat")
        if actor is None:
            return None
        user, chat = actor
        persistent = data.get("option_persistent_ids")
        persistent_snapshot = None
        candidate = _telegram_bounded_list(persistent, minimum=len(snapshot), maximum=len(snapshot))
        if (candidate is not None
                and all(type(value) is str and _valid_wire_identifier(value) for value in candidate)
                and len(set(candidate)) == len(candidate)):
            persistent_snapshot = candidate
        return cls(identifier, snapshot, user, chat, option_persistent_ids=persistent_snapshot)


@dataclass(frozen=True, slots=True)
class ForwardOrigin:
    """Reported original-message details, not proof of the sender's identity."""

    user: User | None = field(default=None, repr=False)
    chat: Chat | None = field(default=None, repr=False)
    message_id: int | None = field(default=None, repr=False)
    date: int | None = field(default=None, repr=False)
    kind: Literal["user", "hidden_user", "chat", "channel"] | None = field(default=None, kw_only=True)


def _parse_telegram_forward_origin(data: object) -> ForwardOrigin | None:
    """Map the four documented Telegram origin variants without inferring identity."""
    if type(data) is not dict or any(type(key) is not str for key in data):
        return None
    kind = data.get("type")
    date = _wire_int(data.get("date"))
    if type(kind) is not str or date is None or not 0 < date < 2**63:
        return None
    # Retain unknown optional fields on the original raw payload, but reject
    # contradictory known identity coordinates within the discriminated union.
    origin_fields = {"sender_user", "sender_user_name", "sender_chat", "chat", "message_id"}
    expected = {
        "user": {"sender_user"}, "hidden_user": {"sender_user_name"},
        "chat": {"sender_chat"}, "channel": {"chat", "message_id"},
    }.get(kind)
    if expected is None or data.keys() & origin_fields != expected:
        return None
    if kind == "hidden_user":
        name = data.get("sender_user_name")
        if type(name) is not str or not _valid_wire_identifier(name):
            return None
        # The reported display name is not an identity and is intentionally
        # not copied into the typed origin.
        return ForwardOrigin(date=date, kind="hidden_user")
    if kind == "user":
        user = data.get("sender_user")
        if type(user) is not dict or any(type(key) is not str for key in user):
            return None
        user_id = _wire_int(user.get("id"))
        first_name = user.get("first_name")
        if (user_id is None or not 0 < user_id < 2**52 or type(user.get("is_bot")) is not bool
                or type(first_name) is not str or not _valid_wire_identifier(first_name)):
            return None
        return ForwardOrigin(user=User.from_dict(user), date=date, kind="user")
    chat = data.get("sender_chat" if kind == "chat" else "chat")
    if type(chat) is not dict or any(type(key) is not str for key in chat):
        return None
    chat_id = _wire_int(chat.get("id"))
    chat_type = chat.get("type")
    if (chat_id is None or chat_id == 0 or abs(chat_id) >= 2**52 or type(chat_type) is not str
            or chat_type not in ("private", "group", "supergroup", "channel")):
        return None
    if kind == "chat":
        return ForwardOrigin(chat=Chat.from_dict(chat), date=date, kind="chat")
    message_id = _wire_int(data.get("message_id"))
    if chat_type != "channel" or message_id is None or not 0 < message_id < 2**63:
        return None
    return ForwardOrigin(chat=Chat.from_dict(chat), message_id=message_id, date=date, kind="channel")


@dataclass(frozen=True, slots=True)
class ChatPhoto:
    small_file_id: str = field(repr=False)
    small_file_unique_id: str = field(repr=False)
    big_file_id: str = field(repr=False)
    big_file_unique_id: str = field(repr=False)


@dataclass(frozen=True, slots=True)
class ChatFullInfo(Chat):
    photo: ChatPhoto | None = None
    bio: str | None = field(default=None, repr=False)
    description: str | None = field(default=None, repr=False)
    invite_link: str | None = field(default=None, repr=False)
    linked_chat_id: str | None = field(default=None, repr=False)
    raw: dict[str, Any] = field(default_factory=dict, repr=False, compare=False)
    # Native Telegram getChat metadata: absent/malformed remains unknown.
    available_reactions: tuple[ReactionType, ...] | None = field(default=None, kw_only=True, repr=False)
    is_forum: bool | None = field(default=None, kw_only=True)
    is_direct_messages: bool | None = field(default=None, kw_only=True)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Self:
        photo = data.get("photo")
        return cls(
            id=data["id"],
            type=_wire_string(data.get("type")),
            title=_wire_string(data.get("title")),
            username=_wire_string(data.get("username")),
            first_name=_wire_string(data.get("first_name")),
            last_name=_wire_string(data.get("last_name")),
            photo=ChatPhoto(
                small_file_id=photo["small_file_id"],
                small_file_unique_id=photo["small_file_unique_id"],
                big_file_id=photo["big_file_id"],
                big_file_unique_id=photo["big_file_unique_id"],
            ) if isinstance(photo, dict) else None,
            bio=_wire_string(data.get("bio")),
            description=_wire_string(data.get("description")),
            invite_link=_wire_string(data.get("invite_link")),
            linked_chat_id=_wire_string(data.get("linked_chat_id")),
            raw=data,
        )


def _payment_record(
    value: object, *, strings: tuple[str, ...] = (), integers: tuple[str, ...] = (),
) -> dict[str, Any] | None:
    if not isinstance(value, dict):
        return None
    if any(not isinstance(value.get(key), str) for key in strings):
        return None
    if any(type(value.get(key)) is not int for key in integers):
        return None
    return value


@dataclass(frozen=True, slots=True, repr=False)
class Invoice:
    title: str
    description: str
    total_amount: int

    @classmethod
    def _from_optional_dict(cls, value: object) -> Self | None:
        d = _payment_record(value, strings=("title", "description"), integers=("total_amount",))
        return None if d is None else cls(d["title"], d["description"], d["total_amount"])


@dataclass(frozen=True, slots=True, repr=False)
class SuccessfulPayment:
    currency: str
    total_amount: int
    invoice_payload: str
    telegram_payment_charge_id: str
    provider_payment_charge_id: str

    @classmethod
    def _from_optional_dict(cls, value: object) -> Self | None:
        d = _payment_record(value, strings=("currency", "invoice_payload", "telegram_payment_charge_id",
                                             "provider_payment_charge_id"), integers=("total_amount",))
        if d is None:
            return None
        return cls(d["currency"], d["total_amount"], d["invoice_payload"], d["telegram_payment_charge_id"],
                   d["provider_payment_charge_id"])


@dataclass(frozen=True, slots=True, repr=False)
class PreCheckoutQuery:
    id: str
    payer: User
    currency: str
    total_amount: int
    invoice_payload: str
    bot: Bot | None = field(default=None, kw_only=True, repr=False, compare=False)
    update_id: int | None = field(default=None, kw_only=True, repr=False, compare=False)

    @classmethod
    def _from_optional_dict(
        cls, value: object, *, bot: Bot | None = None, update_id: int | None = None,
    ) -> Self | None:
        d = _payment_record(value, strings=("id", "currency", "invoice_payload"), integers=("total_amount",))
        who = _entity_data(d.get("from")) if d is not None else None
        if d is None or who is None:
            return None
        return cls(d["id"], User.from_dict(who), d["currency"], d["total_amount"], d["invoice_payload"],
                   bot=bot, update_id=update_id)


@dataclass(frozen=True, slots=True, repr=False)
class Transaction:
    id: str
    status: str
    user_id: int
    amount: int
    created_at: int
    raw: dict[str, Any] = field(default_factory=dict, repr=False, compare=False)

    @classmethod
    def _from_optional_dict(cls, value: object) -> Self | None:
        d = _payment_record(value, strings=("id", "status"), integers=("userID", "amount", "createdAt"))
        if d is None:
            return None
        return cls(d["id"], d["status"], d["userID"], d["amount"], d["createdAt"], d)


@dataclass(frozen=True, slots=True, repr=False)
class WalletBalance:
    """One reported Bale commercial wallet snapshot, with no authority or freshness guarantee."""

    balance: int
    currency: Literal["IRR"]
    daily_cashout_enabled: bool
    iban: str | None = None


@dataclass(frozen=True, slots=True, repr=False)
class WalletTransaction:
    """A reported Bale wallet ledger record (currency IRR, date in Unix milliseconds)."""

    amount: int
    transaction_type: int
    date: int
    approval_code: int
    credit_debit: Literal[0, 1] | None = None

    @classmethod
    def _from_optional_dict(cls, value: object) -> Self | None:
        if type(value) is not dict:
            return None
        amount, kind = value.get("amount"), value.get("transaction_type")
        date, code = value.get("date"), value.get("approval_code")
        if (type(amount) is not int or type(kind) is not int or type(date) is not int
                or date < 0 or type(code) is not int):
            return None
        flag = value.get("creditDebit")
        if "creditDebit" in value and (type(flag) is not int or flag not in (0, 1)):
            return None
        direction: Literal[0, 1] | None = 0 if flag == 0 else 1 if flag == 1 else None
        return cls(amount, kind, date, code, direction)


def _entity_data(value: object) -> dict[str, Any] | None:
    return value if isinstance(value, dict) and type(value.get("id")) is int else None


def _service_member(value: object) -> User | None:
    data = _entity_data(value)
    if data is None:
        return None
    # Keep the User model's optional-field behavior without accepting type mismatches.
    for names, expected in (
        (("first_name", "last_name", "username", "language_code"), str),
        (("is_bot", "has_main_web_app", "has_topics_enabled",
          "allows_users_to_create_topics", "can_join_groups"), bool),
    ):
        for name in names:
            field_value = data.get(name)
            if field_value is not None and not isinstance(field_value, expected):
                return None
    return User.from_dict(data)


@dataclass(frozen=True, slots=True)
class PhotoSize:
    file_id: str = field(repr=False)
    file_unique_id: str = field(repr=False)
    width: int
    height: int
    file_size: int | None = None

    @staticmethod
    def choose_for_display(
        variants: list[PhotoSize] | tuple[PhotoSize, ...], *,
        min_width: int, min_height: int, max_size: int | None = None,
    ) -> PhotoSize | None:
        """Choose the least-resolution supplied variant meeting display minimums.

        Use at most 256 native detached PhotoSize objects. Minimum width
        and height must be positive plain integers. The optional byte cap
        is a nonnegative plain integer; when provided, variants without a
        reported file size cannot qualify.

        Prefer the smallest reported pixel area satisfying both minimum
        dimensions and the optional cap; for equal areas prefer smaller
        known byte sizes (known before unknown), then original input order.
        Return the original native variant, or None when nothing fits.
        All the supplied dimension and size metadata is validated before
        returning: dimensions are nonnegative plain integers and file sizes
        are nonnegative plain integers or None.

        For synthetic 320x240, 640x480 and 1920x1080 variants, minimum
        400x300 selects 640x480 unless a byte cap excludes it. This is an
        explicit local metadata selection, not a resize, quality guarantee,
        identifier/availability verification or actual file-byte guarantee.
        No file is accessed or downloaded.
        """
        for minimum in (min_width, min_height):
            if type(minimum) is not int:
                raise TypeError("Display minimum dimensions must be plain integers.")
            if minimum <= 0:
                raise ValueError("Display minimum dimensions must be positive.")
        if max_size is not None:
            if type(max_size) is not int:
                raise TypeError("Display max_size must be a plain integer or None.")
            if max_size < 0:
                raise ValueError("Display max_size must be nonnegative.")
        if type(variants) is not list and type(variants) is not tuple:
            raise TypeError("Display photo variants must be a plain list or tuple.")
        if len(variants) > 256:
            raise ValueError("Display photo selection accepts at most 256 variants.")
        snapshot = tuple(variants[:257])
        if len(snapshot) > 256:
            raise ValueError("Display photo selection accepts at most 256 variants.")

        best: PhotoSize | None = None
        best_key: tuple[int, bool, int] | None = None
        for variant in snapshot:
            if type(variant) is not PhotoSize:
                raise TypeError("Display photo selection requires native PhotoSize variants.")
            width, height, size = variant.width, variant.height, variant.file_size
            if type(width) is not int or type(height) is not int:
                raise TypeError("Display photo dimensions must be plain integers.")
            if width < 0 or height < 0:
                raise ValueError("Display photo dimensions must be nonnegative.")
            if size is not None:
                if type(size) is not int:
                    raise TypeError("Display photo size must be a plain integer or None.")
                if size < 0:
                    raise ValueError("Display photo size must be nonnegative.")
            if width < min_width or height < min_height:
                continue
            if max_size is not None and (size is None or size > max_size):
                continue
            key = (width * height, size is None, 0 if size is None else size)
            if best_key is None or key < best_key:
                best, best_key = variant, key
        return best

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Self:
        return cls(
            data["file_id"], data["file_unique_id"], data["width"],
            data["height"], _media_size(data),
        )


@dataclass(frozen=True, slots=True)
class UserProfilePhotos:
    """One reported Telegram profile-photo page; empty groups have no reported sizes."""

    total_count: int
    photos: tuple[tuple[PhotoSize, ...], ...] = field(repr=False)


@dataclass(frozen=True, slots=True)
class File:
    file_id: str = field(repr=False)
    file_unique_id: str = field(repr=False)
    file_size: int | None = None
    file_path: str | None = field(default=None, repr=False)
    raw: dict[str, Any] = field(default_factory=dict, repr=False, compare=False)


@dataclass(frozen=True, slots=True)
class Document:
    file_id: str = field(repr=False)
    file_unique_id: str = field(repr=False)
    file_name: str | None = field(default=None, repr=False)
    mime_type: str | None = None
    file_size: int | None = None

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Self:
        return cls(
            file_id=data["file_id"], file_unique_id=data["file_unique_id"],
            file_name=_media_text(data, "file_name"), mime_type=_media_text(data, "mime_type"),
            file_size=_media_size(data),
        )


@dataclass(frozen=True, slots=True)
class Video:
    file_id: str = field(repr=False)
    file_unique_id: str = field(repr=False)
    width: int
    height: int
    duration: int
    file_name: str | None = field(default=None, repr=False)
    mime_type: str | None = None
    file_size: int | None = None

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Self:
        return cls(
            file_id=data["file_id"], file_unique_id=data["file_unique_id"],
            width=data["width"], height=data["height"], duration=data["duration"],
            file_name=_media_text(data, "file_name"), mime_type=_media_text(data, "mime_type"),
            file_size=_media_size(data),
        )


def _is_http_file_url(value: str) -> bool:
    return str.lstrip(value).casefold().startswith(("http://", "https://"))


def _media_item(raw: object, *, ints: tuple[str, ...] = (), strings: tuple[str, ...] = ()) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    for key in ("file_id", "file_unique_id"):
        value = raw.get(key)
        if not isinstance(value, str) or not str.strip(value):
            return None
        try:
            str.encode(value, "utf-8")
        except UnicodeError:
            return None
        if key == "file_id" and (
            str.lstrip(value).casefold().startswith("attach://") or _is_http_file_url(value)
        ):
            return None
    if any(not isinstance(raw.get(key), str) for key in strings):
        return None
    if any(type(raw.get(key)) is not int or raw[key] < 0 for key in ints):
        return None
    return raw


def _media_size(raw: dict[str, Any]) -> int | None:
    size = raw.get("file_size")
    return size if type(size) is int and size >= 0 else None


def _media_text(raw: dict[str, Any], key: str) -> str | None:
    value = raw.get(key)
    if not isinstance(value, str):
        return None
    # Malformed optional text (e.g. a lone surrogate from a JSON escape)
    # must not prevent using the otherwise valid attachment.
    try:
        str.encode(value, "utf-8")
    except UnicodeError:
        return None
    return value


@dataclass(frozen=True, slots=True)
class Audio:
    file_id: str = field(repr=False)
    file_unique_id: str = field(repr=False)
    duration: int
    title: str | None = field(default=None, repr=False)
    file_name: str | None = field(default=None, repr=False)
    mime_type: str | None = None
    file_size: int | None = None

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Self:
        return cls(data["file_id"], data["file_unique_id"], data["duration"], _media_text(data, "title"),
                   _media_text(data, "file_name"), _media_text(data, "mime_type"), _media_size(data))


@dataclass(frozen=True, slots=True)
class Voice:
    file_id: str = field(repr=False)
    file_unique_id: str = field(repr=False)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Self:
        return cls(data["file_id"], data["file_unique_id"])


@dataclass(frozen=True, slots=True)
class Animation:
    file_id: str = field(repr=False)
    file_unique_id: str = field(repr=False)
    width: int
    height: int
    duration: int
    thumbnail: PhotoSize | None = field(default=None, repr=False)
    file_name: str | None = field(default=None, repr=False)
    mime_type: str | None = None
    file_size: int | None = None

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Self:
        thumb = _media_item(data.get("thumbnail"), ints=("width", "height"))
        thumbnail = (PhotoSize(thumb["file_id"], thumb["file_unique_id"], thumb["width"],
                               thumb["height"], _media_size(thumb)) if thumb is not None else None)
        return cls(data["file_id"], data["file_unique_id"], data["width"], data["height"],
                   data["duration"], thumbnail, _media_text(data, "file_name"), _media_text(data, "mime_type"),
                   _media_size(data))


@dataclass(frozen=True, slots=True)
class Sticker:
    file_id: str = field(repr=False)
    file_unique_id: str = field(repr=False)
    type: str
    width: int
    height: int
    file_size: int | None = None

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Self:
        return cls(data["file_id"], data["file_unique_id"], data["type"], data["width"],
                   data["height"], _media_size(data))


@dataclass(frozen=True, slots=True)
class TelegramStickerSet:
    """Detached reported Telegram sticker-set display metadata."""

    name: str = field(repr=False)
    title: str = field(repr=False)
    sticker_type: str
    stickers: tuple[Sticker, ...] = field(repr=False)
    thumbnail: PhotoSize | None = field(default=None, repr=False)


@dataclass(frozen=True, slots=True)
class ReplyQuoteInfo:
    """Reported ordinary Telegram selected text and its approximate UTF-16 position.

    This is detached inspection metadata, not proof of an authentic, current
    message or permission to act on the quoted text.
    """
    text: str = field(repr=False)
    position_utf16: int
    is_manual: bool
    original_message_id: int = field(repr=False)
    matches_reported_original: bool | None


@dataclass(frozen=True, slots=True)
class MessageEntity:
    """A reported UTF-16 text span, with optional Telegram metadata."""
    type: str = field(repr=False)
    offset: int
    length: int
    url: str | None = field(default=None, kw_only=True, repr=False)
    user: User | None = field(default=None, kw_only=True, repr=False)
    language: str | None = field(default=None, kw_only=True, repr=False)
    custom_emoji_id: str | None = field(default=None, kw_only=True, repr=False)

    def extract(self, text: str | None) -> str | None:
        """Read the span from its original, unmodified text; invalid boundaries return None."""
        encoded = _entity_source(text)
        return self._extract_utf16(encoded) if encoded is not None else None

    def _extract_codepoints(self, text: str) -> str | None:
        # Native validated BMP text contains no surrogate pairs; units equal codepoints.
        if type(self.offset) is not int or type(self.length) is not int:
            return None
        if self.offset < 0 or self.length < 0:
            return None
        end = self.offset + self.length
        if end > len(text):
            return None
        return text[self.offset:end]

    def _extract_utf16(self, encoded: bytes) -> str | None:
        if type(self.offset) is not int or type(self.length) is not int:
            return None
        if self.offset < 0 or self.length < 0:
            return None
        start, end = self.offset * 2, (self.offset + self.length) * 2
        if end > len(encoded):
            return None
        # A low surrogate at the start means the offset splits a pair, even for an empty span.
        if start < len(encoded) and 0xDC <= encoded[start + 1] <= 0xDF:
            return None
        try:
            return encoded[start:end].decode("utf-16-le")
        except UnicodeError:
            return None


def _entity_source(text: str | None) -> bytes | None:
    if not isinstance(text, str):
        return None
    try:
        return text.encode("utf-16-le")  # No BOM: offset zero is the first character.
    except UnicodeError:
        return None


def _telegram_entity_string(value: object) -> str | None:
    # Metadata is copied as reported, not normalized or interpreted.
    if type(value) is not str or not value.strip():
        return None
    try:
        value.encode("utf-8")
    except UnicodeError:
        return None
    return value


def _telegram_entity_user(value: object) -> User | None:
    if type(value) is not dict or any(type(key) is not str for key in value):
        return None
    user_id = value.get("id")
    is_bot = value.get("is_bot")
    first_name = _telegram_entity_string(value.get("first_name"))
    if type(user_id) is not int or not 0 < user_id < 2**52 or type(is_bot) is not bool or first_name is None:
        return None
    # Keep optional malformed metadata unknown, and the original wire object
    # available through both the entity's User.raw and Message.raw.
    return User(
        id=user_id,
        is_bot=is_bot,
        first_name=first_name,
        last_name=_telegram_entity_string(value.get("last_name")),
        username=_telegram_entity_string(value.get("username")),
        language_code=_telegram_entity_string(value.get("language_code")),
        has_main_web_app=_wire_bool(value.get("has_main_web_app")),
        has_topics_enabled=_wire_bool(value.get("has_topics_enabled")),
        allows_users_to_create_topics=_wire_bool(value.get("allows_users_to_create_topics")),
        can_join_groups=_wire_bool(value.get("can_join_groups")),
        raw=value,
    )


def _telegram_entity_chat(value: object) -> Chat | None:
    if type(value) is not dict or any(type(key) is not str for key in value):
        return None
    chat_id, kind = value.get("id"), value.get("type")
    if (type(chat_id) is not int or chat_id == 0 or abs(chat_id) >= 2**52
            or type(kind) is not str or kind not in ("private", "group", "supergroup", "channel")):
        return None
    return Chat(id=chat_id, type=kind, title=_telegram_entity_string(value.get("title")),
                username=_telegram_entity_string(value.get("username")),
                first_name=_telegram_entity_string(value.get("first_name")),
                last_name=_telegram_entity_string(value.get("last_name")))


def _telegram_identity_raw(
    event: object, model: type[Message] | type[CallbackQuery],
) -> tuple[bool, dict[str, Any] | None]:
    """Select safe native Telegram metadata; legacy adapters retain their path."""
    if not issubclass(type(event), model):
        return False, None
    try:
        bot = model.__dict__["_bot"].__get__(event, model)
        telegram = _is_telegram_bot(bot)
    except (AttributeError, TypeError, ValueError):
        return True, None
    if not telegram:
        return False, None
    raw = model.__dict__["raw"].__get__(event, model)
    if type(raw) is not dict or any(type(key) is not str for key in raw):
        return True, None
    return True, raw


def _message_entities(value: object, *, telegram: bool = False) -> tuple[MessageEntity, ...]:
    if not isinstance(value, list) or (telegram and type(value) is not list):
        return ()
    entities = []
    for item in value:
        if not isinstance(item, dict):
            continue
        if telegram and (type(item) is not dict or any(type(key) is not str for key in item)):
            continue
        kind, offset, length = item.get("type"), item.get("offset"), item.get("length")
        if (isinstance(kind, str) and str.strip(kind) and type(offset) is int and offset >= 0
                and type(length) is int and length >= 0):
            # Preserve unknown valid wire kinds, but do not expose malformed
            # labels through typed inspectors or filters (the raw list remains).
            try:
                str.encode(kind, "utf-8")
            except UnicodeError:
                continue
            if telegram and type(kind) is str:
                entities.append(MessageEntity(
                    kind, offset, length,
                    url=_telegram_entity_string(item.get("url")) if kind == "text_link" else None,
                    user=_telegram_entity_user(item.get("user")) if kind == "text_mention" else None,
                    language=_telegram_entity_string(item.get("language")) if kind == "pre" else None,
                    custom_emoji_id=(
                        _telegram_entity_string(item.get("custom_emoji_id")) if kind == "custom_emoji" else None
                    ),
                ))
            else:
                entities.append(MessageEntity(kind, offset, length))
    return tuple(entities)


def _command_text_parts(text: object) -> tuple[str, str] | None:
    if not isinstance(text, str) or not text.startswith("/"):
        return None
    command, *args = text.split(maxsplit=1)
    return command[1:], args[0].strip() if args else ""


def _bounded_command_target(text: object) -> tuple[str, str | None] | None:
    if _text_problem(text) is not None:
        return None
    from .filters import _command_target_parts_from_parts

    return _command_target_parts_from_parts(_command_text_parts(text))


def _validate_command_int_bounds(minimum: int | None, maximum: int | None) -> None:
    for bound in (minimum, maximum):
        if bound is not None and type(bound) is not int:
            raise TypeError("Command argument bounds must be integers or None.")
    if minimum is not None and maximum is not None and minimum > maximum:
        raise ValueError("Command argument minimum cannot exceed maximum.")


def _parse_command_int_argument(argument: str, minimum: int | None, maximum: int | None) -> int | None:
    digits = argument[1:] if argument.startswith(("+", "-")) else argument
    if not 1 <= len(digits) <= 64 or not digits.isdecimal():
        return None
    value = int(argument)
    if (minimum is not None and value < minimum) or (maximum is not None and value > maximum):
        return None
    return value


@dataclass(frozen=True, slots=True)
class Message:
    message_id: int
    chat: Chat
    text: str | None = field(repr=False)
    raw: dict[str, Any] = field(repr=False)
    _bot: Bot = field(repr=False, compare=False)
    update_id: int | None = field(default=None, kw_only=True, compare=False, repr=False)

    def _command_parts(self) -> tuple[str, str] | None:
        return _command_text_parts(self.text)

    @property
    def command_args(self) -> str:
        parts = self._command_parts()
        return parts[1] if parts is not None else ""

    @property
    def command_target(self) -> tuple[str, str | None] | None:
        """Inspect bounded message text's slash command name and optional addressed username.

        Preserve reported spelling; this does not select a handler, verify
        the bot target, validate command arguments or grant permission.
        Invalid or oversized text returns None; captions are not consulted.
        """
        return _bounded_command_target(self.text)

    @property
    def caption_command_target(self) -> tuple[str, str | None] | None:
        """Inspect the caption's bounded slash command target, not message text.

        Return its exact name and optional addressed username, or None for
        absent/malformed/oversized caption. No registration or bot identity
        is inferred, and command arguments are not validated.
        """
        return _bounded_command_target(self.caption)

    @property
    def caption_command_args(self) -> str:
        """Read the stripped remainder of a syntactically valid caption command.

        This does not select a handler or verify the addressed bot. The
        remainder is untrusted text, not validated or executed arguments.
        Ordinary text command accessors remain independent.
        """
        from .filters import _command_target_parts_from_parts

        parts = _command_text_parts(self.caption)
        if parts is None or _command_target_parts_from_parts(parts) is None:
            return ""
        return parts[1]

    def command_tokens(self) -> CommandTokens:
        """Parse bounded, quoted arguments without routing or executing anything.

        Unicode whitespace separates arguments outside matching ASCII single
        or double quotes. Opposite quotes are literal inside a matching pair.
        Adjacent quoted/unquoted segments concatenate; empty quotes can make
        an empty argument. Backslash escapes only itself, either ASCII quote,
        or Unicode whitespace, inside and outside quotes. Other or dangling
        escapes and unclosed quotes reject the whole result.

        The exact plain message text is capped at 4096 code points and 16 KiB
        UTF-8, and at most 32 arguments are returned. This is not shell syntax:
        metacharacters, comments, variables, glob patterns and similar symbols
        are ordinary text; never execute the resulting tokens. Valid addressed
        command syntax is parsed without inferring the target bot or checking
        registration/authorization. Existing command_args is unchanged.
        """
        problem = _text_problem(self.text)
        if problem is not None:
            return CommandTokens(None, problem)
        from .filters import _command_target_parts

        if _command_target_parts(self) is None:
            return CommandTokens(None, "not_command")
        # Do not use command_args: its trailing strip would incorrectly
        # remove a final escaped whitespace character.
        assert type(self.text) is str
        parts = self.text.split(maxsplit=1)
        return _tokenize(parts[1] if len(parts) == 2 else "")

    def caption_command_tokens(self) -> CommandTokens:
        """Parse bounded quoted caption arguments, without selecting a handler.

        Use the same non-shell grammar and limits as command_tokens(), but
        read only the caption. This parses addressed syntax without checking
        bot identity, registration or permissions. caption_command_args
        remains the separate stripped raw remainder.
        """
        caption = self.caption
        problem = _text_problem(caption)
        if problem is not None:
            return CommandTokens(None, problem)
        from .filters import _command_target_parts_from_parts

        assert type(caption) is str
        if _command_target_parts_from_parts(_command_text_parts(caption)) is None:
            return CommandTokens(None, "not_command")
        parts = caption.split(maxsplit=1)
        return _tokenize(parts[1] if len(parts) == 2 else "")

    def command_int_arg(self, *, minimum: int | None = None, maximum: int | None = None) -> int | None:
        """Parse one decimal argument (up to 64 digits) from command-like text.

        Accept an optional ASCII sign and Unicode decimal digits. Return None
        for absent, malformed, oversized or out-of-range arguments. Bounds are
        inclusive. This does not select a registered command, verify the target
        bot, or grant permission to act.
        """
        _validate_command_int_bounds(minimum, maximum)

        # Use the same local command syntax as Router, without creating an
        # import cycle at module initialization or matching bot identity.
        from .filters import _command_target_parts

        if _command_target_parts(self) is None:
            return None
        return _parse_command_int_argument(self.command_args, minimum, maximum)

    def caption_command_int_arg(self, *, minimum: int | None = None, maximum: int | None = None) -> int | None:
        """Parse one signed Unicode decimal argument from a valid caption command.

        Use the same 64-digit and inclusive bounds as command_int_arg, without
        consulting message text, matching a bot target or granting permission.
        """
        _validate_command_int_bounds(minimum, maximum)
        from .filters import _command_target_parts_from_parts

        caption = self.caption
        if type(caption) is not str:
            return None
        parts = _command_text_parts(caption)
        if parts is None or _command_target_parts_from_parts(parts) is None:
            return None
        return _parse_command_int_argument(parts[1], minimum, maximum)

    @property
    def date(self) -> int | None:
        """Reported message send time in Unix seconds, if an integer is present.

        Missing or malformed values return None. No clock, timezone, or
        forwarded original timestamp is substituted.
        """
        return _wire_int(self.raw.get("date"))

    @property
    def edit_date(self) -> int | None:
        """Reported last edit time in Unix seconds, if an integer is present.

        Never infer an edit time from the original send or forwarded timestamp.
        These are reported values, not verified clock or recency information.
        """
        return _wire_int(self.raw.get("edit_date"))

    @property
    def message_thread_id(self) -> int | None:
        thread_id = self.raw.get("message_thread_id")
        return thread_id if type(thread_id) is int else None

    @property
    def media_group_id(self) -> str | None:
        """Read the opaque album identifier reported for this message.

        Absence or malformed metadata returns None. This does not establish
        that any other album item arrived, its order, or a complete album.
        Applications should keep grouping scoped to a chat and choose their
        own completion policy rather than infer one from this identifier.
        """
        value = self.raw.get("media_group_id")
        return value if type(value) is str and _valid_wire_identifier(value) else None

    @property
    def forum_topic_created(self) -> ForumTopicCreated | None:
        event = self.raw.get("forum_topic_created")
        return ForumTopicCreated(raw=event) if isinstance(event, dict) else None

    @property
    def new_chat_members(self) -> tuple[User, ...]:
        """Valid new members in wire order, separate from the service message sender."""
        telegram, raw = _telegram_identity_raw(self, Message)
        if telegram:
            value = raw.get("new_chat_members") if raw is not None else None
            if type(value) is not list:
                return ()
            return tuple(member for item in value if (member := _telegram_entity_user(item)) is not None)
        data = self.raw.get("new_chat_members")
        if not isinstance(data, list):
            return ()
        return tuple(member for item in data if (member := _service_member(item)) is not None)

    @property
    def left_chat_member(self) -> User | None:
        """The member who left or was removed, not the service message sender."""
        telegram, raw = _telegram_identity_raw(self, Message)
        if telegram:
            return _telegram_entity_user(raw.get("left_chat_member")) if raw is not None else None
        return _service_member(self.raw.get("left_chat_member"))

    @property
    def sender(self) -> User | None:
        telegram, raw = _telegram_identity_raw(self, Message)
        if telegram:
            # Even explicit null/malformed sender_chat cannot establish that the
            # fallback User (potentially Telegram's anonymous placeholder) sent it.
            if raw is None or "sender_chat" in raw:
                return None
            return _telegram_entity_user(raw.get("from"))
        # A malformed sender chat is not evidence that the fallback user sent the message.
        if self.raw.get("sender_chat") is not None:
            return None
        data = _entity_data(self.raw.get("from"))
        return User.from_dict(data) if data is not None else None

    @property
    def sender_chat(self) -> Chat | None:
        telegram, raw = _telegram_identity_raw(self, Message)
        if telegram:
            return _telegram_entity_chat(raw.get("sender_chat")) if raw is not None else None
        data = _entity_data(self.raw.get("sender_chat"))
        return Chat.from_dict(data) if data is not None else None

    @property
    def chat_id(self) -> int | None:
        """Destination chat ID, never a sender chat or forwarded origin."""
        chat = self.chat
        return _wire_int(chat.id) if isinstance(chat, Chat) else None

    @property
    def sender_id(self) -> int | None:
        """Current user sender ID, if present; never substitute a chat or forwarded ID."""
        sender = self.sender
        return _wire_int(sender.id) if sender is not None else None

    @property
    def sender_chat_id(self) -> int | None:
        """Current sender chat ID, not the destination or original forwarded chat."""
        sender_chat = self.sender_chat
        return _wire_int(sender_chat.id) if sender_chat is not None else None

    def _telegram_reported_marker(self, name: str) -> tuple[bool, bool, object]:
        """Return lookup safety, field presence and Telegram-only raw marker."""
        from .client import _webhook_platform

        try:
            bot = Message.__dict__["_bot"].__get__(self, Message)
            platform = _webhook_platform(bot)
        except (AttributeError, TypeError, ValueError):
            return False, False, None
        if platform != "telegram":
            return True, False, None
        raw = Message.__dict__["raw"].__get__(self, Message)
        if type(raw) is not dict or any(type(key) is not str for key in raw):
            return False, False, None
        return True, name in raw, raw.get(name)

    def _telegram_automatic_forward_marker(self) -> tuple[bool, bool, object]:
        return Message._telegram_reported_marker(self, "is_automatic_forward")

    @property
    def is_topic_message(self) -> bool | None:
        """True only for Telegram's explicit topic marker, not an inferred topic."""
        safe, present, marker = Message._telegram_reported_marker(self, "is_topic_message")
        return True if safe and present and marker is True else None

    @property
    def is_automatic_forward(self) -> bool | None:
        """True for Telegram's explicit automatic-forward marker, otherwise unknown.

        Only the documented literal True is accepted. An absent, malformed or
        Bale marker cannot establish either forwarding origin or authenticity.
        """
        safe, present, marker = Message._telegram_automatic_forward_marker(self)
        return True if safe and present and marker is True else None

    def _telegram_forward_record(self) -> tuple[bool, ForwardOrigin | None]:
        """Recognize the explicit structured origin only for a native Telegram bot."""
        from .client import _webhook_platform
        try:
            platform = _webhook_platform(self._bot)
        except ValueError:
            # Unknown stored platform cannot authorize a legacy fallback.
            return True, None
        if platform != "telegram":
            return False, None
        raw = self.raw
        # Reject custom mappings and keys before any lookup can invoke their
        # methods or equality operators. Only ordinary absent metadata may
        # use the older Telegram forwarding fields.
        if type(raw) is not dict or any(type(key) is not str for key in raw):
            return True, None
        if "forward_origin" not in raw:
            return False, None
        return True, _parse_telegram_forward_origin(raw["forward_origin"])

    @property
    def forward_from(self) -> User | None:
        structured, origin = self._telegram_forward_record()
        if structured:
            return origin.user if origin is not None else None
        data = _entity_data(self.raw.get("forward_from"))
        return User.from_dict(data) if data is not None else None

    @property
    def forward_from_chat(self) -> Chat | None:
        structured, origin = self._telegram_forward_record()
        if structured:
            return origin.chat if origin is not None else None
        data = _entity_data(self.raw.get("forward_from_chat"))
        return Chat.from_dict(data) if data is not None else None

    @property
    def forward_from_message_id(self) -> int | None:
        structured, origin = self._telegram_forward_record()
        if structured:
            return origin.message_id if origin is not None else None
        return _wire_int(self.raw.get("forward_from_message_id"))

    @property
    def forward_date(self) -> int | None:
        structured, origin = self._telegram_forward_record()
        if structured:
            return origin.date if origin is not None else None
        return _wire_int(self.raw.get("forward_date"))

    @property
    def forward_origin(self) -> ForwardOrigin | None:
        """Read a reported origin, never filling gaps from the current sender.

        Telegram structured forwarding metadata takes precedence over legacy
        fields. An explicitly present malformed origin does not fall back.
        """
        structured, origin = self._telegram_forward_record()
        if structured:
            return origin
        user = self.forward_from
        chat = self.forward_from_chat
        message_id = self.forward_from_message_id
        date = self.forward_date
        if user is None and chat is None and message_id is None and date is None:
            return None
        return ForwardOrigin(user=user, chat=chat, message_id=message_id, date=date)

    def _photo_items(self) -> Iterator[dict[str, Any]]:
        photos = self.raw.get("photo")
        if not isinstance(photos, (list, tuple)):
            return
        for item in photos:
            size = _media_item(item, ints=("width", "height"))
            if size is not None:
                yield size

    @property
    def photo(self) -> tuple[PhotoSize, ...]:
        return tuple(PhotoSize.from_dict(size) for size in self._photo_items())

    @property
    def best_photo(self) -> PhotoSize | None:
        return self.choose_photo()

    def choose_photo(
        self, *, max_width: int | None = None, max_height: int | None = None,
        max_size: int | None = None,
    ) -> PhotoSize | None:
        """Choose a supplied photo variant within optional metadata limits, without I/O.

        Prefer the largest pixel area, preserving message order on ties.
        When max_size is set, exclude variants without a known byte size.
        The advertised size does not replace a download limit.
        """
        for name, limit in (("max_width", max_width), ("max_height", max_height)):
            if limit is not None:
                if type(limit) is not int:
                    raise TypeError(f"{name} must be an integer or None.")
                if limit <= 0:
                    raise ValueError(f"{name} must be positive.")
        if max_size is not None:
            if type(max_size) is not int:
                raise TypeError("max_size must be an integer or None.")
            if max_size < 0:
                raise ValueError("max_size must be non-negative.")
        return max(
            (size for size in self.photo
             if (max_width is None or size.width <= max_width)
             and (max_height is None or size.height <= max_height)
             and (max_size is None or (size.file_size is not None and size.file_size <= max_size))),
            key=lambda size: size.width * size.height,
            default=None,
        )

    @property
    def video(self) -> Video | None:
        data = _media_item(self.raw.get("video"), ints=("width", "height", "duration"))
        return Video.from_dict(data) if data is not None else None

    @property
    def document(self) -> Document | None:
        data = _media_item(self.raw.get("document"))
        return Document.from_dict(data) if data is not None else None

    @property
    def document_thumbnail(self) -> PhotoSize | None:
        """Inspect the optional provider-reported thumbnail of a usable document.

        Malformed or absent metadata is unknown. This local inspection neither
        changes the Document model nor downloads or verifies the preview.
        """
        document = self.raw.get("document")
        if type(document) is not dict or _media_item(document) is None:
            return None
        value = document.get("thumbnail")
        if type(value) is not dict:
            return None
        thumbnail = _media_item(value, ints=("width", "height"))
        return PhotoSize.from_dict(thumbnail) if thumbnail is not None else None

    @property
    def audio(self) -> Audio | None:
        data = _media_item(self.raw.get("audio"), ints=("duration",))
        return Audio.from_dict(data) if data is not None else None

    @property
    def voice(self) -> Voice | None:
        data = _media_item(self.raw.get("voice"))
        return Voice.from_dict(data) if data is not None else None

    @property
    def animation(self) -> Animation | None:
        data = _media_item(self.raw.get("animation"), ints=("width", "height", "duration"))
        return Animation.from_dict(data) if data is not None else None

    @property
    def sticker(self) -> Sticker | None:
        data = _media_item(self.raw.get("sticker"), ints=("width", "height"), strings=("type",))
        return Sticker.from_dict(data) if data is not None else None

    @property
    def invoice(self) -> Invoice | None:
        return Invoice._from_optional_dict(self.raw.get("invoice"))

    @property
    def successful_payment(self) -> SuccessfulPayment | None:
        return SuccessfulPayment._from_optional_dict(self.raw.get("successful_payment"))

    @property
    def contact(self) -> Contact | None:
        item = self.raw.get("contact")
        if not isinstance(item, dict):
            return None
        phone, first = item.get("phone_number"), item.get("first_name")
        if not isinstance(phone, str) or not isinstance(first, str):
            return None
        return Contact(phone, first, _wire_string(item.get("last_name")), _wire_int(item.get("user_id")))

    @property
    def location(self) -> Location | None:
        """Read a shared point; Telegram also supplies optional reported live-location metadata."""
        bot = Message.__dict__["_bot"].__get__(self, Message)
        try:
            telegram = _is_telegram_bot(bot)
        except ValueError:
            return None
        if telegram:
            raw = Message.__dict__["raw"].__get__(self, Message)
            if type(raw) is not dict or any(type(key) is not str for key in raw):
                return None
            item = raw.get("location")
            if type(item) is not dict or any(type(key) is not str for key in item):
                return None
        else:
            item = self.raw.get("location")
            if not isinstance(item, dict):
                return None
        lat, lon = item.get("latitude"), item.get("longitude")
        if (type(lat) is not int and type(lat) is not float) or not -90 <= lat <= 90:
            return None
        if (type(lon) is not int and type(lon) is not float) or not -180 <= lon <= 180:
            return None
        if not telegram:
            return Location(latitude=float(lat), longitude=float(lon))

        def integer(name: str, lower: int, upper: int) -> int | None:
            value = item.get(name)
            return value if type(value) is int and lower <= value <= upper else None

        accuracy = item.get("horizontal_accuracy")
        # Bounds also reject NaN/infinity before conversion. Telegram live_period
        # can exceed one day after an edit and 0x7FFFFFFF denotes indefinite updates.
        horizontal = float(accuracy) if (
            (type(accuracy) is int or type(accuracy) is float) and 0 <= accuracy <= 1500
        ) else None
        return Location(
            latitude=float(lat), longitude=float(lon), horizontal_accuracy=horizontal,
            live_period=integer("live_period", 1, 0x7FFFFFFF),
            heading=integer("heading", 1, 360),
            proximity_alert_radius=integer("proximity_alert_radius", 1, 100000),
        )

    @property
    def dice(self) -> Dice | None:
        """Read a supported Telegram dice result; unknown kinds remain in raw metadata."""
        return Message._telegram_dice_record(self)

    def _telegram_dice_record(self) -> Dice | None:
        bot = Message.__dict__["_bot"].__get__(self, Message)
        try:
            if not _is_telegram_bot(bot):
                return None
        except ValueError:
            return None
        raw = Message.__dict__["raw"].__get__(self, Message)
        if type(raw) is not dict or any(type(key) is not str for key in raw):
            return None
        item = raw.get("dice")
        if type(item) is not dict or any(type(key) is not str for key in item):
            return None
        emoji, value = item.get("emoji"), item.get("value")
        if type(emoji) is not str or type(value) is not int:
            return None
        maximum = _TELEGRAM_DICE_MAX.get(emoji)
        return Dice(emoji, value) if maximum is not None and 1 <= value <= maximum else None

    @property
    def poll(self) -> Poll | None:
        """Read a bounded valid Telegram poll snapshot; unknown details remain in raw."""
        return Message._telegram_poll_record(self)

    def _telegram_poll_record(self) -> Poll | None:
        bot = Message.__dict__["_bot"].__get__(self, Message)
        try:
            if not _is_telegram_bot(bot):
                return None
        except ValueError:
            return None
        raw = Message.__dict__["raw"].__get__(self, Message)
        if type(raw) is not dict or any(type(key) is not str for key in raw):
            return None
        return Poll._from_optional_dict(raw.get("poll"))

    @property
    def web_app_data(self) -> WebAppData | None:
        item = self.raw.get("web_app_data")
        if not isinstance(item, dict) or not isinstance(data := item.get("data"), str):
            return None
        try:
            str.encode(data, "utf-8")
        except UnicodeError:
            return None
        return WebAppData(data)

    @property
    def inline_keyboard(self) -> InlineKeyboard | None:
        """Read a fresh typed reported inline keyboard, without mutation or I/O.

        Missing, malformed, unsupported and non-inline markup returns None.
        Explicitly empty inline markup is a valid empty keyboard.
        """
        raw = self.raw
        if type(raw) is not dict:
            return None
        markup = raw.get("reply_markup")
        if type(markup) is not dict:
            return None
        try:
            return InlineKeyboard.from_dict(markup)
        except (TypeError, ValueError):
            return None

    @property
    def caption(self) -> str | None:
        """Read a text caption; missing or non-text wire values return None."""
        return _wire_string(self.raw.get("caption"))

    @property
    def text_or_caption(self) -> str | None:
        """Read text first, otherwise the caption; preserve explicit empty text.

        This convenience does not change entity coordinates or command routing.
        """
        return self.text if isinstance(self.text, str) else self.caption

    @property
    def link_preview_options(self) -> TelegramLinkPreviewOptions | None:
        """Read reported Telegram text link-preview options without any I/O.

        Missing or malformed objects, non-text messages and Bale return None.
        Explicit empty metadata has unknown fields, not inferred defaults.
        This does not verify whether a preview was displayed or visit its URL.
        """
        telegram, raw = _telegram_identity_raw(self, Message)
        if not telegram or raw is None or type(raw.get("text")) is not str:
            return None
        return TelegramLinkPreviewOptions._from_optional_dict(raw.get("link_preview_options"))

    @property
    def entities(self) -> tuple[MessageEntity, ...]:
        """Typed entities belonging to message.text (not the caption)."""
        return _message_entities(self.raw.get("entities"), telegram=_is_telegram_bot(self._bot))

    @property
    def typed_caption_entities(self) -> tuple[MessageEntity, ...]:
        """Typed counterpart to the existing raw caption_entities accessor."""
        return _message_entities(self.raw.get("caption_entities"), telegram=_is_telegram_bot(self._bot))

    @property
    def caption_entities(self) -> tuple[dict[str, Any], ...]:
        """Raw caption entity objects in wire order, ignoring malformed containers/items."""
        items = self.raw.get("caption_entities")
        if not isinstance(items, (list, tuple)):
            return ()
        return tuple(item for item in items if isinstance(item, dict))

    def entity_spans(
        self, kind: str | None = None, *, caption: bool = False,
    ) -> tuple[tuple[MessageEntity, str], ...]:
        """Pair valid typed entities with their exact UTF-16 text, in wire order.

        Select text or caption explicitly. An exact, case-sensitive kind is
        optional. Keep repeats and metadata; ignore malformed spans instead of
        guessing their position or text. This does not mutate reported data.
        """
        return tuple(self._entity_spans(caption=caption, kind=kind))

    def entity_texts(self, kind: str | None = None, *, caption: bool = False) -> tuple[str, ...]:
        """Extract valid spans in wire order, optionally matching one exact entity type."""
        return tuple(text for _, text in self._entity_spans(caption=caption, kind=kind))

    def entity_types(self, *, caption: bool = False) -> tuple[str, ...]:
        """List distinct entity types with valid spans, in first-appearance order."""
        return tuple(dict.fromkeys(entity.type for entity, _ in self._entity_spans(caption=caption)))

    def _entity_spans(
        self, *, caption: bool, kind: str | None = None,
    ) -> Iterator[tuple[MessageEntity, str]]:
        if kind is not None and not isinstance(kind, str):
            raise TypeError("kind must be a string or None.")
        if type(caption) is not bool:
            raise TypeError("caption must be a boolean.")
        entities = self.typed_caption_entities if caption else self.entities
        if not entities:
            return
        source = self.caption if caption else self.text
        encoded = _entity_source(source)
        if encoded is None:
            return
        if type(source) is str and len(encoded) == 2 * len(source):
            # Strict UTF-16 encoding proves native source text contains no
            # surrogates; equal units and codepoints prove there are no pairs.
            for entity in entities:
                if kind is not None and entity.type != kind:
                    continue
                value = entity._extract_codepoints(source)
                if value is not None:
                    yield entity, value
            return
        for entity in entities:
            if kind is not None and entity.type != kind:
                continue
            value = entity._extract_utf16(encoded)
            if value is not None:
                yield entity, value

    async def download_photo(
        self, destination: Path | str, *, max_size: int | None = None,
        max_width: int | None = None, max_height: int | None = None,
        fit_max_size: bool = False,
    ) -> Path:
        """Download the largest supplied photo variant within optional pixel bounds.

        With fit_max_size=True, require an explicit max_size and select the
        largest eligible variant with a known reported byte size within it.
        Unknown sizes do not qualify. The actual download still enforces the
        same max_size; reported metadata is not proof of transfer size.
        No other variant is attempted after a failure. The default retains
        the original dimension-only selection and independent transfer cap.
        """
        if type(fit_max_size) is not bool:
            raise TypeError("fit_max_size must be a boolean.")
        if fit_max_size:
            if type(max_size) is not int or max_size < 0:
                raise ValueError("fit_max_size requires a non-negative integer max_size.")
            photo = self.choose_photo(max_width=max_width, max_height=max_height, max_size=max_size)
            if (photo is None or type(photo.file_size) is not int
                    or not 0 <= photo.file_size <= max_size):
                raise ValueError("This message has no photo with a known size within the requested limits.")
        elif max_width is None and max_height is None:
            photo = self.best_photo
        else:
            photo = self.choose_photo(max_width=max_width, max_height=max_height)
            if photo is None:
                raise ValueError("This message has no photo within the requested dimensions.")
        return await self._download_attachment(
            photo.file_id if photo else None, "photo", destination, max_size,
        )

    async def download_video(
        self, destination: Path | str, *, max_size: int | None = None,
    ) -> Path:
        video = self.video
        return await self._download_attachment(
            video.file_id if video else None, "video", destination, max_size,
        )

    async def download_document(
        self, destination: Path | str, *, max_size: int | None = None,
    ) -> Path:
        document = self.document
        return await self._download_attachment(
            document.file_id if document else None, "document", destination, max_size,
        )

    async def download_audio(
        self, destination: Path | str, *, max_size: int | None = None,
    ) -> Path:
        audio = self.audio
        return await self._download_attachment(
            audio.file_id if audio else None, "audio", destination, max_size,
        )

    async def download_voice(
        self, destination: Path | str, *, max_size: int | None = None,
    ) -> Path:
        voice = self.voice
        return await self._download_attachment(
            voice.file_id if voice else None, "voice", destination, max_size,
        )

    async def download_animation(
        self, destination: Path | str, *, max_size: int | None = None,
    ) -> Path:
        animation = self.animation
        return await self._download_attachment(
            animation.file_id if animation else None, "animation", destination, max_size,
        )

    async def download_sticker(
        self, destination: Path | str, *, max_size: int | None = None,
    ) -> Path:
        sticker = self.sticker
        return await self._download_attachment(
            sticker.file_id if sticker else None, "sticker", destination, max_size,
        )

    def _media_attachments(self) -> Iterator[tuple[_MediaKind, PhotoSize | Video | Document | Audio | Voice | Animation | Sticker]]:
        attachments: tuple[
            tuple[_MediaKind, PhotoSize | Video | Document | Audio | Voice | Animation | Sticker | None], ...
        ] = (
            ("photo", self.best_photo),
            ("video", self.video),
            ("document", self.document),
            ("audio", self.audio),
            ("voice", self.voice),
            ("animation", self.animation),
            ("sticker", self.sticker),
        )
        for kind, item in attachments:
            if item is not None and item.file_id.strip():
                yield kind, item

    def _media_candidates(self) -> Iterator[tuple[_MediaKind, str]]:
        for kind, item in Message._media_attachments(self):
            yield kind, item.file_id

    def _animation_compatibility_alias(
        self, candidates: tuple[tuple[_MediaKind, str], ...],
    ) -> MediaAttachmentInfo | None:
        """Resolve only a native provider's documented compatibility pair, not general duplicates."""
        # Keep the old selection for native single attachments, custom
        # adapters and unrelated/mixed media. Never compare arbitrary value
        # subclasses to resolve previously ambiguous generic media.
        if (type(self) is not Message or len(candidates) != 2
                or any(type(kind) is not str or type(file_id) is not str
                       for kind, file_id in candidates)
                or candidates[0][0] != "document" or candidates[1][0] != "animation"
                or candidates[0][1] != candidates[1][1]):
            return None
        from .client import Bot
        if type(getattr(self, "_bot", None)) is not Bot:
            return None
        telegram, telegram_raw = _telegram_identity_raw(self, Message)
        if telegram:
            raw = telegram_raw
            allowed = _TELEGRAM_ANIMATION_ALIAS_FIELDS
            if raw is None or _context_message_coordinates(self) is None:
                return None
        else:
            platform = getattr(self._bot, "_platform", None)
            if type(platform) is not str or platform != "bale":
                return None
            raw = self.raw
            allowed = _BALE_ANIMATION_ALIAS_FIELDS
            if type(raw) is not dict or any(type(key) is not str for key in raw):
                return None
            # Validate the explicitly reported native Bale coordinates,
            # without interpreting Telegram-specific chat/topic markers.
            chat = raw.get("chat")
            message_id = raw.get("message_id")
            if (type(chat) is not dict
                    or any(type(key) is not str or key not in _BALE_ANIMATION_CHAT_FIELDS for key in chat)
                    or type(self.chat) is not Chat or type(message_id) is not int
                    or not 0 < message_id < 2**63 or type(self.message_id) is not int
                    or self.message_id != message_id):
                return None
            chat_id, chat_type = chat.get("id"), chat.get("type")
            if (type(chat_id) is not int or not 0 < abs(chat_id) < 2**52
                    or type(self.chat.id) is not int or self.chat.id != chat_id
                    or type(chat_type) is not str or chat_type not in ("private", "group", "channel")
                    or type(self.chat.type) is not str or self.chat.type != chat_type):
                return None
            if "message_thread_id" in raw:
                thread = raw["message_thread_id"]
                if type(thread) is not int or not 0 < thread < 2**63:
                    return None
        # Both providers' new generic shortcut requires an ordinary,
        # consistent message and no unknown or contradictory content.
        if ("chat" not in raw or "message_id" not in raw
                or type(raw.get("date")) is not int or not 0 < raw["date"] < 2**63
                or self.text is not None
                or any(type(key) is not str or key not in allowed for key in raw)):
            return None
        if "caption" in raw:
            caption = raw["caption"]
            if type(caption) is not str or any(0xD800 <= ord(char) <= 0xDFFF for char in caption):
                return None
        document, animation = raw.get("document"), raw.get("animation")
        if (type(document) is not dict or type(animation) is not dict
                or any(type(key) is not str for key in document)
                or any(type(key) is not str for key in animation)
                or _media_item(document) is None
                or _media_item(animation, ints=("width", "height", "duration")) is None):
            return None
        for key in ("file_id", "file_unique_id"):
            doc_id, anim_id = document[key], animation[key]
            if type(doc_id) is not str or type(anim_id) is not str or doc_id != anim_id:
                return None
        if animation["file_id"] != candidates[1][1]:
            return None
        sizes = []
        for record in (document, animation):
            if "file_size" in record:
                size = record["file_size"]
                if type(size) is not int or size < 0 or (not telegram and size >= 2**52):
                    return None
                sizes.append(size)
        if len(sizes) == 2 and sizes[0] != sizes[1]:
            return None
        # Prefer the actual animation field; do not infer missing metadata
        # from its compatibility document or assert equal file contents.
        return MediaAttachmentInfo._create(
            "animation", animation["file_id"], animation["file_unique_id"], _media_size(animation),
        )

    @property
    def media_types(self) -> tuple[_MediaKind, ...]:
        """List locally recognized downloadable attachment types, without I/O.

        Multiple photo sizes count as one type. Presence is based on the
        message metadata and does not guarantee availability for download.
        """
        return tuple(kind for kind, _ in self._media_candidates())

    def media_file_id(self, kind: _MediaKind | None = None) -> str | None:
        """Return a locally reported reusable media ID, without any I/O.

        Choose one supported media kind explicitly, or omit it for the sole
        usable attachment (including an exact native Bale or Telegram animation
        and its matching compatibility document). Photo uses the existing
        best-photo selection. Missing or ambiguous media returns None; this
        does not verify remote availability, reuse permission, file contents
        or identity.
        """
        if kind is not None:
            if type(kind) is not str:
                raise TypeError("kind must be a media type string or None.")
            if kind not in get_args(_MediaKind):
                raise ValueError("kind must be a supported media type.")
            for candidate, file_id in self._media_candidates():
                if candidate == kind:
                    return file_id
            return None
        candidates = tuple(self._media_candidates())
        if len(candidates) == 1:
            return candidates[0][1]
        alias = Message._animation_compatibility_alias(self, candidates)
        return None if alias is None else alias.file_id

    def media_unique_id(self, kind: _MediaKind | None = None) -> str | None:
        """Return the reported unique identifier of a selected native attachment.

        Use the same typed inventory, including the narrow matching native
        animation compatibility alias, and best-photo selection as media_file_id.
        Without a kind, missing or ambiguous media returns None. This is not a
        reusable file_id, content hash, deduplication proof or permission.
        """
        if kind is not None:
            if type(kind) is not str:
                raise TypeError("kind must be a media type string or None.")
            if kind not in get_args(_MediaKind):
                raise ValueError("kind must be a supported media type.")
            for candidate, item in Message._media_attachments(self):
                if candidate == kind:
                    value = item.file_unique_id
                    return value if _valid_wire_identifier(value) else None
            return None
        candidates = tuple(Message._media_attachments(self))
        if len(candidates) != 1:
            if type(self) is not Message or len(candidates) != 2:
                return None
            alias = Message._animation_compatibility_alias(self, tuple((kind, item.file_id) for kind, item in candidates))
            return None if alias is None else alias.file_unique_id
        value = candidates[0][1].file_unique_id
        return value if _valid_wire_identifier(value) else None

    def media_file_size(self, kind: _MediaKind | None = None) -> int | None:
        """Return a selected native attachment's reported nonnegative byte size.

        Use the same typed inventory and best-photo selection as media_unique_id.
        Missing size, missing media or ambiguity returns None. Native Voice
        does not expose a file size. This is only metadata, not a transfer
        size/safety guarantee or a substitute for download max_size.
        """
        if kind is not None:
            if type(kind) is not str:
                raise TypeError("kind must be a media type string or None.")
            if kind not in get_args(_MediaKind):
                raise ValueError("kind must be a supported media type.")
            item = next((item for candidate, item in Message._media_attachments(self) if candidate == kind), None)
        else:
            candidates = tuple(Message._media_attachments(self))
            if len(candidates) != 1:
                if type(self) is not Message or len(candidates) != 2:
                    return None
                alias = Message._animation_compatibility_alias(self, tuple((kind, item.file_id) for kind, item in candidates))
                return None if alias is None else alias.file_size
            item = candidates[0][1]
        if item is None or isinstance(item, Voice):
            return None
        size = item.file_size
        return size if type(size) is int and size >= 0 else None

    def inspect_media(self) -> tuple[MediaAttachmentInfo, ...]:
        """Capture the locally recognized native attachment inventory once."""
        result: list[MediaAttachmentInfo] = []
        for kind, item in Message._media_attachments(self):
            file_id = item.file_id
            if not isinstance(file_id, str) or not _valid_wire_identifier(file_id):
                continue
            unique = item.file_unique_id
            unique_id = str.__str__(unique) if isinstance(unique, str) and _valid_wire_identifier(unique) else None
            size = None if isinstance(item, Voice) else item.file_size
            file_size = size if type(size) is int and size >= 0 else None
            result.append(MediaAttachmentInfo._create(kind, str.__str__(file_id), unique_id, file_size))
        return tuple(result)

    @overload
    def prepare_media_downloads(
        self, targets: dict[_MediaKind, tuple[Path | str, int]], *, max_total_size: int,
    ) -> FileDownloadBatch: ...

    @overload
    def prepare_media_downloads(
        self, targets: dict[_MediaKind, _MediaDownloadTargetT], *, max_total_size: int,
    ) -> FileDownloadBatch: ...

    def prepare_media_downloads(
        self, targets: dict[_MediaKind, _MediaDownloadTargetT], *, max_total_size: int,
    ) -> FileDownloadBatch:
        """Prepare explicitly selected media kinds for a later native download attempt."""
        from .file_download_batch import FileDownloadBatch

        if type(targets) is not dict:
            raise TypeError("Media download targets must be a plain dictionary.")
        if not 1 <= len(targets) <= len(get_args(_MediaKind)):
            raise ValueError("Media download targets require one to seven selected kinds.")
        checked: dict[_MediaKind, tuple[Path | str, int]] = {}
        for kind, target in targets.items():
            if type(kind) is not str or kind not in get_args(_MediaKind):
                raise ValueError("Media download target kind must be supported.")
            if type(target) is not tuple or len(target) != 2:
                raise TypeError("Media download targets must be plain (destination, max_size) tuples.")
            checked[kind] = target
        inventory = Message.inspect_media(self)
        if not checked.keys() <= {item.kind for item in inventory}:
            raise ValueError("This message has no usable media of a selected type.")
        plan: list[tuple[str, Path | str, int]] = []
        for item in inventory:
            if item.kind in checked:
                destination, limit = checked[item.kind]
                plan.append((item.file_id, destination, limit))
        return FileDownloadBatch(self._bot, plan, max_total_size=max_total_size)

    async def download_media(
        self, destination: Path | str, *, max_size: int | None = None,
        kind: _MediaKind | None = None,
    ) -> Path:
        """Download a selected type, sole attachment or matching native animation alias."""
        if kind is not None:
            if type(kind) is not str:
                raise TypeError("kind must be a media type string or None.")
            if kind not in get_args(_MediaKind):
                raise ValueError("kind must be a supported media type.")
            for candidate, file_id in self._media_candidates():
                if candidate == kind:
                    return await self._download_attachment(file_id, candidate, destination, max_size)
            raise ValueError("This message has no downloadable media of the requested type.")

        candidates = tuple(self._media_candidates())
        if not candidates:
            raise ValueError("This message has no downloadable media.")
        if len(candidates) == 1:
            candidate, file_id = candidates[0]
        else:
            alias = Message._animation_compatibility_alias(self, candidates)
            if alias is None:
                raise ValueError("This message has multiple media types. Choose a specific download method.")
            candidate, file_id = "animation", alias.file_id
        return await self._download_attachment(file_id, candidate, destination, max_size)

    async def _download_attachment(
        self, file_id: str | None, kind: str, destination: Path | str, max_size: int | None,
    ) -> Path:
        if file_id is None or not file_id.strip():
            raise ValueError(f"This message has no {kind}.")
        from .client import _check_download_parameters

        _check_download_parameters(file_id, destination, max_size)
        return await self._bot.download_file(file_id, destination, max_size=max_size)

    @classmethod
    def from_dict(
        cls, bot: Bot, data: dict[str, Any], *, update_id: int | None = None,
    ) -> Self:
        return cls(
            data["message_id"], Chat.from_dict(data["chat"]), _wire_string(data.get("text")),
            data, bot, update_id=update_id,
        )

    @classmethod
    def _from_optional_dict(
        cls, bot: Bot, data: object, *, update_id: int | None = None,
    ) -> Self | None:
        if not isinstance(data, dict) or type(data.get("message_id")) is not int:
            return None
        if _entity_data(data.get("chat")) is None:
            return None
        return cls.from_dict(bot, data, update_id=update_id)

    def _telegram_same_reply_scope(self, original: Message) -> bool:
        """Require ordinary, matching reported Telegram chat and topic coordinates."""
        telegram, raw = _telegram_identity_raw(self, Message)
        if not telegram:
            return True
        if raw is None or not issubclass(type(original), Message):
            return False
        original_bot = Message.__dict__["_bot"].__get__(original, Message)
        if original_bot is not Message.__dict__["_bot"].__get__(self, Message):
            return False
        _, original_raw = _telegram_identity_raw(original, Message)
        if original_raw is None:
            return False
        original_id = Message.__dict__["message_id"].__get__(original, Message)
        raw_id, date = original_raw.get("message_id"), original_raw.get("date")
        if (type(original_id) is not int or not 0 < original_id < 2**63
                or type(raw_id) is not int or raw_id != original_id
                or type(date) is not int or not 0 < date < 2**63):
            return False
        chat = Message.__dict__["chat"].__get__(self, Message)
        original_chat = Message.__dict__["chat"].__get__(original, Message)
        if (type(chat) is not Chat or type(original_chat) is not Chat
                or type(chat.id) is not int or chat.id == 0 or abs(chat.id) >= 2**52
                or type(original_chat.id) is not int or original_chat.id != chat.id):
            return False
        reported_original_chat = _telegram_entity_chat(original_raw.get("chat"))
        if (reported_original_chat is None or reported_original_chat.id != original_chat.id
                or reported_original_chat.type != original_chat.type):
            return False
        if "chat" in raw:
            reported_chat = raw["chat"]
            if (type(reported_chat) is not dict or any(type(key) is not str for key in reported_chat)
                    or type(reported_chat.get("id")) is not int or reported_chat["id"] != chat.id):
                return False
        try:
            _, current_thread = Message._telegram_bound_topic(self)
            _, original_thread = Message._telegram_bound_topic(original)
        except (ValueError, TypeError):
            return False
        # Telegram's same-thread attachment does not authorize assuming a
        # different or missing coordinate when only one side reports a topic.
        return current_thread == original_thread

    @property
    def reply_to_message(self) -> Message | None:
        telegram, raw = _telegram_identity_raw(self, Message)
        if not telegram:
            return Message._from_optional_dict(self._bot, self.raw.get("reply_to_message"))
        if raw is None:
            return None
        item = raw.get("reply_to_message")
        bot = Message.__dict__["_bot"].__get__(self, Message)
        if (type(item) is not dict or any(type(key) is not str for key in item)
                or not _ordinary_telegram_context(bot, item)):
            return None
        message_id, date, chat = item.get("message_id"), item.get("date"), item.get("chat")
        if (type(message_id) is not int or not 0 < message_id < 2**63
                or type(date) is not int or not 0 < date < 2**63
                or _telegram_entity_chat(chat) is None
                or (item.get("text") is not None and type(item["text"]) is not str)):
            return None
        original = Message._from_optional_dict(bot, item)
        return original if original is not None and Message._telegram_same_reply_scope(self, original) else None

    @property
    def reply_quote_info(self) -> ReplyQuoteInfo | None:
        """Read a reported ordinary Telegram same-scope quote without requests.

        The sender/server-reported position is approximate. A separate local
        match describes whether the selected text agrees at that position in
        the attached original text/caption, when available. Formatting remains
        in raw; rich/external/ambiguous or malformed quotes return None.
        """
        from ._reply_quote import inspect_quote_record, valid_quote_message_date

        if type(self) is not Message or not _is_telegram_bot(self._bot):
            return None
        try:
            raw = _bound_telegram_raw(self)
            if (raw is None or "chat" not in raw or "message_id" not in raw
                    or not valid_quote_message_date(raw)):
                return None
            _checked_telegram_chat_id(self, raw)
            _checked_telegram_message_id(self, raw)
            _checked_telegram_topic(raw)
        except (ValueError, TypeError):
            return None
        if any(key in raw for key in ("external_reply", "reply_to_story",
                                      "reply_to_checklist_task_id", "reply_to_poll_option_id")):
            return None
        original = self.reply_to_message
        if original is None or original.chat.type != self.chat.type:
            return None
        original_raw = original.raw
        # The existing same-chat reply inspector preserves legacy partial
        # receipt behavior. Quote metadata is narrower: a contradictory type
        # or two incompatible content sources cannot establish a quote scope.
        if ("rich_message" in original_raw or "rich_texts" in original_raw
                or ("text" in original_raw and "caption" in original_raw)):
            return None
        inspected = inspect_quote_record(raw.get("quote"), original_raw)
        if inspected is None:
            return None
        text, position, manual, matches = inspected
        return ReplyQuoteInfo(text, position, manual, original.message_id, matches)

    @property
    def reply_id(self) -> int | None:
        """ID of the attached replied-to message in this chat, if available."""
        original = self.reply_to_message
        if (original is None or type(self.chat.id) is not int or original.chat.id != self.chat.id
                or not Message._ordinary_context(self) or not Message._ordinary_context(original)
                or not Message._telegram_same_reply_scope(self, original)):
            return None
        return original.message_id

    def _same_chat_reply_for_sender(self) -> Message | None:
        current_chat = self.chat_id
        if type(current_chat) is not int:
            return None
        original = self.reply_to_message
        if not isinstance(original, Message) or type(original.message_id) is not int:
            return None
        if (not Message._ordinary_context(self) or not Message._ordinary_context(original)
                or not Message._telegram_same_reply_scope(self, original)):
            return None
        original_chat = original.chat_id
        return original if type(original_chat) is int and original_chat == current_chat else None

    @property
    def reply_sender_id(self) -> int | None:
        """Reported user sender of a usable same-chat attached reply.

        Never substitute the current sender, a sender chat or forwarded author.
        This does not verify ownership, identity or permission to act.
        """
        original = Message._same_chat_reply_for_sender(self)
        return _wire_int(original.sender_id) if original is not None else None

    @property
    def reply_sender_chat_id(self) -> int | None:
        """Reported sender-chat ID of a usable same-chat attached reply.

        Never substitute the reply destination, a user or forwarded origin.
        This describes metadata only, not a live membership or authority check.
        """
        original = Message._same_chat_reply_for_sender(self)
        return _wire_int(original.sender_chat_id) if original is not None else None

    def _ordinary_context(self) -> bool:
        if not issubclass(type(self), Message):
            return True  # Preserve existing structural adapter behavior.
        return _ordinary_telegram_context(
            Message.__dict__["_bot"].__get__(self, Message),
            Message.__dict__["raw"].__get__(self, Message),
        )

    def _require_ordinary_context(self) -> None:
        if not Message._ordinary_context(self):
            raise ValueError("Bound helpers require an ordinary Telegram chat, not a business or guest context, direct-message topic or ephemeral message.")

    def _telegram_bound_topic(self) -> tuple[bool, int | None]:
        """Validate Telegram's reported bound destination before any send."""
        if not issubclass(type(self), Message):
            # Preserve the native descriptor requirement of this topic helper.
            Message.__dict__["_bot"].__get__(self, Message)
        raw = _bound_telegram_raw(self)
        return (False, None) if raw is None else (True, _checked_telegram_topic(raw))

    def _set_bound_topic_default(self, params: dict[str, Any]) -> None:
        # The public accessor maps malformed data to None for inspection. Outbound
        # sends must distinguish that from an update that did not have a topic.
        telegram, thread_id = Message._telegram_bound_topic(self)
        if not telegram:
            thread_id = self.raw.get("message_thread_id")
        if thread_id is not None:
            if type(thread_id) is not int:
                raise TypeError("This message requires an integer topic ID.")
            if params.setdefault("message_thread_id", thread_id) is None:
                raise ValueError("An inherited topic cannot be omitted from a bound send.")

    def _set_reply_defaults(self, params: dict[str, Any]) -> None:
        self._set_bound_topic_default(params)
        if "reply_to_message_id" not in params:
            params["reply_to_message_id"] = self._numeric_message_id()
        elif _is_telegram_bot(self._bot):
            self._numeric_message_id()

    def _numeric_chat_id(self) -> int:
        raw = _bound_telegram_raw(self)
        if raw is not None:
            return _checked_telegram_chat_id(self, raw)
        if type(self.chat.id) is not int:
            raise TypeError("This message requires an integer chat ID.")
        return self.chat.id

    async def get_chat_info(self) -> ChatFullInfo:
        """Read current chat information from Bale without changing anything."""
        return await self._bot.get_chat(self._numeric_chat_id())

    async def get_chat_members_count(self) -> int:
        """Read the count for the whole chat, not just this message's topic."""
        return await self._bot.get_chat_members_count(self._numeric_chat_id())

    async def get_chat_administrators(self, *, return_bots: bool | None = None) -> list[ChatMember]:
        """Read administrators of the whole chat, not just this message's topic.

        Telegram supports explicitly requesting bot administrators.
        """
        if return_bots is None:
            # Preserve the original bound/structural adapter call exactly.
            return await self._bot.get_chat_administrators(self._numeric_chat_id())
        from .client import _administrator_return_bots_options

        chat_id = self._numeric_chat_id()
        options = _administrator_return_bots_options(self._bot, return_bots)
        return await self._bot.get_chat_administrators(chat_id, **options)

    async def get_chat_member(self, user_id: int) -> ChatMember:
        """Read a specified user's membership in this chat, using its current numeric ID."""
        chat_id = self._numeric_chat_id()
        if type(user_id) is not int:
            raise TypeError("user_id must be an integer.")
        return await self._bot.get_chat_member(chat_id, user_id)

    async def get_sender_member(self) -> ChatMember | None:
        """Look up only an explicitly non-bot sender; other sender forms yield None."""
        sender = self.sender
        if sender is None or sender.is_bot is not False or type(sender.id) is not int:
            return None
        return await self._bot.get_chat_member(self._numeric_chat_id(), sender.id)

    async def ask_review(self, delay_seconds: int = 0) -> bool:
        """Explicitly ask Bale to offer its review form to this private sender.

        Use after serving a user. This verifies only local message metadata,
        not identity, consent, form display or submission.
        """
        from .client import Bot, ResponseError, _check_exact_id, _webhook_platform

        if type(self) is not Message or not issubclass(type(self._bot), Bot):
            raise TypeError("ask_review requires a native Message and Bot.")
        if _webhook_platform(self._bot) != "bale":
            raise ValueError("Message.ask_review is available only for Bale.")
        _check_exact_id(delay_seconds, "delay_seconds")
        if delay_seconds < 0:
            raise ValueError("delay_seconds must not be negative.")

        raw, chat = self.raw, self.chat
        if type(raw) is not dict or any(type(key) is not str for key in raw):
            raise ValueError("ask_review requires an ordinary private Bale message.")
        if (
            type(chat) is not Chat or type(chat.type) is not str or chat.type != "private"
            or type(chat.id) is not int or not 0 < chat.id < 2**63
            or type(self.message_id) is not int or not 0 < self.message_id < 2**63
            or type(raw.get("message_id")) is not int or raw["message_id"] != self.message_id
        ):
            raise ValueError("ask_review requires an ordinary private Bale message.")

        reported_chat, sender = raw.get("chat"), raw.get("from")
        if (
            type(reported_chat) is not dict or any(type(key) is not str for key in reported_chat)
            or type(reported_chat.get("type")) is not str or reported_chat["type"] != "private"
            or type(reported_chat.get("id")) is not int or reported_chat["id"] != chat.id
            or type(sender) is not dict or any(type(key) is not str for key in sender)
            or type(sender.get("id")) is not int or sender["id"] != chat.id
            or sender.get("is_bot") is not False
            or any(field in raw for field in (
                "sender_chat", "forward_origin", "forward_from", "forward_from_chat", "forward_from_message_id",
                "forward_date", "forward_sender_name", "forward_signature", "is_automatic_forward",
                "message_thread_id", "is_topic_message", "via_bot",
            ))
        ):
            raise ValueError("ask_review requires the direct non-bot sender of this private Bale chat.")
        result = await self._bot.ask_review(chat.id, delay_seconds)
        if type(result) is not bool:
            raise ResponseError("askReview did not return a boolean result.")
        return result

    async def send_chat_action(self, action: ChatAction) -> bool:
        """Send one status indicator to this chat or its supported Telegram topic."""
        from .client import _BALE_CHAT_ACTIONS, _CHAT_ACTIONS

        if not isinstance(action, str):
            raise TypeError("action must be a string.")
        telegram, thread_id = Message._telegram_bound_topic(self)
        if action not in (_CHAT_ACTIONS if telegram else _BALE_CHAT_ACTIONS):
            raise ValueError("Unsupported chat action.")
        if telegram and thread_id is not None:
            return await self._bot.send_chat_action(
                self._numeric_chat_id(), action, message_thread_id=thread_id,
            )
        # Preserve the old non-topic positional call signature for adapters.
        return await self._bot.send_chat_action(self._chat_id_without_topic(), action)

    async def show_draft(
        self, draft_id: int, text: str, *, can_stop: bool | None = None,
        keep_on_stop: bool | None = None,
    ) -> bool:
        """Show a temporary plain-text Telegram draft in this private chat/topic.

        The preview is ephemeral; call answer separately to send final text.
        Stop requests are reported to the caller, not acted on by the SDK.
        """
        raw = _bound_telegram_raw(self)
        if raw is None:
            raise ValueError("Bound draft previews are available only for Telegram.")
        reported_chat = raw.get("chat")
        chat = Message.__dict__["chat"].__get__(self, Message)
        if type(reported_chat) is not dict or type(chat) is not Chat:
            raise ValueError("Draft previews require an explicitly private Telegram chat.")
        reported_type = reported_chat.get("type")
        typed_chat_type = Chat.__dict__["type"].__get__(chat, Chat)
        if (type(reported_type) is not str or reported_type != "private"
                or type(typed_chat_type) is not str or typed_chat_type != "private"):
            raise ValueError("Draft previews require an explicitly private Telegram chat.")
        chat_id = _checked_telegram_chat_id(self, raw)
        if chat_id <= 0:
            raise ValueError("Draft previews require a positive private chat ID.")
        _checked_telegram_message_id(self, raw)
        thread_id = _checked_telegram_topic(raw)
        if thread_id is not None and thread_id >= 2**31:
            raise ValueError("Draft topic ID must fit a positive signed 32-bit integer.")
        bot = Message.__dict__["_bot"].__get__(self, Message)
        from .client import _draft_stop_options
        options = _draft_stop_options(can_stop, keep_on_stop)
        return await bot.send_message_draft(chat_id, draft_id, text, message_thread_id=thread_id, **options)

    async def typing(self) -> bool:
        """Show a one-shot typing indicator without scheduling any repeated sends."""
        return await self.send_chat_action("typing")

    async def delete(self) -> bool:
        return await self._bot.delete_message(self._numeric_chat_id(), self._numeric_message_id())

    async def set_reaction(self, emoji: str | None, *, is_big: bool = False) -> bool:
        """Set or clear the bot's reaction on this ordinary Telegram message."""
        bot = Message.__dict__["_bot"].__get__(self, Message)
        if not _is_telegram_bot(bot):
            raise ValueError("Typed set_reaction is available only for Telegram.")
        Message._require_ordinary_context(self)
        chat_id, message_id = self._numeric_chat_id(), self._numeric_message_id()
        raw = Message.__dict__["raw"].__get__(self, Message)
        if _reported_receipt_identity_conflicts(raw, chat_id=chat_id, message_id=message_id):
            raise ValueError("This message contains inconsistent Telegram identifiers.")
        return await bot.set_message_reaction(chat_id, message_id, emoji, is_big=is_big)

    async def stop_poll(self) -> Poll:
        """Explicitly close this reported ordinary Telegram poll by message address."""
        from .client import ResponseError

        bot = Message.__dict__["_bot"].__get__(self, Message)
        if not _is_telegram_bot(bot):
            raise ValueError("Typed stop_poll is available only for Telegram.")
        Message._require_ordinary_context(self)
        poll = Message._telegram_poll_record(self)
        if poll is None:
            raise ValueError("This message must contain a valid Telegram poll.")
        chat_id, message_id = self._numeric_chat_id(), self._numeric_message_id()
        raw = Message.__dict__["raw"].__get__(self, Message)
        if _reported_receipt_identity_conflicts(raw, chat_id=chat_id, message_id=message_id):
            raise ValueError("This message contains inconsistent Telegram identifiers.")
        closed = await bot.stop_poll(chat_id, message_id)
        if type(closed) is not Poll or closed.id != poll.id or closed.is_closed is not True:
            raise ResponseError("stopPoll did not return the requested closed poll.")
        return closed

    async def pin(self) -> bool:
        return await self._bot.pin_chat_message(self._numeric_chat_id(), self._numeric_message_id())

    async def unpin(self) -> bool:
        return await self._bot.unpin_chat_message(self._numeric_chat_id(), self._numeric_message_id())

    async def forward_to(
        self, chat_id: int | str, *, message_thread_id: int | None = None,
        disable_notification: bool | None = None, protect_content: bool | None = None,
    ) -> Message:
        """Forward to the requested chat; an explicit destination topic is Telegram-only."""
        from .client import _single_transfer_options

        return await self._bot.forward_message(
            chat_id, self._numeric_chat_id(), self._numeric_message_id(),
            **_single_transfer_options(self._bot, message_thread_id, disable_notification, protect_content),
        )

    async def copy_to(
        self, chat_id: int | str, *, message_thread_id: int | None = None,
        disable_notification: bool | None = None, protect_content: bool | None = None,
    ) -> int:
        """Copy to the requested chat or explicit Telegram destination topic."""
        from .client import _single_transfer_options

        return await self._bot.copy_message(
            chat_id, self._numeric_chat_id(), self._numeric_message_id(),
            **_single_transfer_options(self._bot, message_thread_id, disable_notification, protect_content),
        )

    async def answer(self, text: str, **params: Any) -> Self:
        """Send text to this chat/topic without quoting the incoming message by default."""
        self._set_bound_topic_default(params)
        return await self._send_text(text, params)

    async def reply(self, text: str, **params: Any) -> Self:
        """Send text to this chat/topic, quoting the incoming message by default."""
        self._set_reply_defaults(params)
        return await self._send_text(text, params)

    def prepare_reply_text_batch(
        self, text: str, *, max_chars: int, max_utf8_bytes: int | None = None,
        max_utf16_units: int | None = None,
        final_inline_keyboard: InlineKeyboard | None = None,
    ) -> TextSendBatch:
        """Prepare a local long reply to this native message; send it explicitly.

        Capture the reported message address through the same validated
        MessageHandle used for saved replies. Every chunk quotes that message,
        and any native final_inline_keyboard is detached and included only on
        the last planned part. No network access, remote lookup, authorization
        or delivery occurs during preparation.
        """
        from .message_handle import MessageHandle

        if type(self) is not Message:
            raise TypeError("Text send batch reply requires a native Message.")
        return MessageHandle.from_message(self).prepare_reply_text_batch(
            text, max_chars=max_chars, max_utf8_bytes=max_utf8_bytes,
            max_utf16_units=max_utf16_units,
            final_inline_keyboard=final_inline_keyboard,
        )

    def prepare_reply_text_blocks(
        self, blocks: list[str] | tuple[str, ...], *, max_chars: int,
        separator: str = "\n\n", max_utf8_bytes: int | None = None,
        max_utf16_units: int | None = None, prefix: str = "", suffix: str = "",
        final_inline_keyboard: InlineKeyboard | None = None,
    ) -> TextSendBatch:
        """Prepare a local whole-block reply to this native message.

        For example, three developer-owned product descriptions can remain
        whole rather than being split across messages. Use pack_text_blocks()
        with explicit budgets, capture this message's reported chat, topic
        and reply ID through the existing MessageHandle, and retain any
        detached final keyboard only for the last part.

        The resulting native batch requires 1..64 nonblank parts.
        No block is split; separators are present only within packed parts.
        Literal prefix/suffix surround every part and count against its budgets.
        Preview the prepared parts before choosing whether to send explicitly.
        No network access, remote lookup, authorization or delivery occurs
        during preparation.
        """
        from .message_handle import MessageHandle

        if type(self) is not Message:
            raise TypeError("Text block reply requires a native Message.")
        return MessageHandle.from_message(self).prepare_reply_text_blocks(
            blocks, max_chars=max_chars, separator=separator,
            max_utf8_bytes=max_utf8_bytes, max_utf16_units=max_utf16_units,
            prefix=prefix, suffix=suffix,
            final_inline_keyboard=final_inline_keyboard,
        )

    async def reply_quote(self, text: str, *, quote: str, start: int | None = None,
                          **params: Any) -> Self:
        """Reply to an exact plain-text selection in this ordinary Telegram message.

        The quote must match the reported text or caption verbatim. If it
        occurs more than once, supply its Python character index as start.
        Formatting overlaps, malformed source metadata, other platforms and
        destination overrides are rejected before sending. The helper computes
        Telegram's UTF-16 quote position and does not fall back to an unquoted
        message. Explicit raw reply_parameters remains available for other
        Telegram quote forms.
        """
        from ._reply_quote import plain_quote_position, valid_quote_message_date

        if type(self) is not Message:
            raise TypeError("Typed reply_quote requires a native Message instance.")
        bot = self._bot
        if not _is_telegram_bot(bot):
            raise ValueError("Typed reply_quote is available only for Telegram.")
        raw = _bound_telegram_raw(self)
        if (raw is None or "chat" not in raw or "message_id" not in raw
                or not valid_quote_message_date(raw)):
            raise ValueError("A quote requires the original reported Telegram message address.")
        if {"chat_id", "message_thread_id", "reply_to_message_id", "reply_parameters",
                "allow_sending_without_reply", "quote_position", "quote_entities",
                "quote_parse_mode", "quote_rich_texts"} & params.keys():
            raise TypeError("reply_quote does not permit overriding the quote or destination.")
        # Establish native ordinary identifiers and topic before any request.
        _checked_telegram_chat_id(self, raw)
        message_id = _checked_telegram_message_id(self, raw)
        topic = _checked_telegram_topic(raw)
        if "rich_message" in raw or "rich_texts" in raw:
            raise ValueError("Typed reply_quote does not support rich messages.")
        if "text" in raw and "caption" in raw:
            raise ValueError("The original message contains ambiguous quote sources.")
        if "text" in raw:
            if "caption_entities" in raw:
                raise ValueError("The original message contains ambiguous entity metadata.")
            source = raw["text"]
            typed_text = Message.__dict__["text"].__get__(self, Message)
            if type(source) is not str or type(typed_text) is not str or source != typed_text:
                raise ValueError("The reported and typed original message text disagree.")
            entities = raw.get("entities", [])
        elif "caption" in raw:
            if "entities" in raw:
                raise ValueError("The original message contains ambiguous entity metadata.")
            if Message.__dict__["text"].__get__(self, Message) is not None:
                raise ValueError("The reported and typed original message text disagree.")
            source = raw["caption"]
            entities = raw.get("caption_entities", [])
        else:
            raise ValueError("The original message has no text or caption to quote.")
        position = plain_quote_position(source, entities, quote, start)
        params["reply_parameters"] = {
            "message_id": message_id, "quote": quote, "quote_position": position,
            "allow_sending_without_reply": False,
        }
        if topic is not None:
            params["message_thread_id"] = topic
        return await Message._send_text(self, text, params)

    async def _send_text(self, text: str, params: dict[str, Any]) -> Self:
        from .client import ResponseError, _check_sent_topic

        chat_id = self._numeric_chat_id()
        _validate_wire_text(text, "text")
        if not str.strip(text):
            raise ValueError("text must not be empty or whitespace only.")
        _check_bound_telegram_context_params(self._bot, params)
        self._validate_bound_destination_params(params)
        sent = await self._bot.send_text(chat_id, text, **params)
        # Custom send_text implementations must return a usable typed receipt.
        sent_message_id = getattr(sent, "message_id", None)
        if type(sent_message_id) is not int:
            raise ResponseError("sendMessage did not return a valid message ID.")
        sent_chat_id = getattr(getattr(sent, "chat", None), "id", None)
        if type(sent_chat_id) is not int or sent_chat_id != chat_id:
            raise ResponseError("sendMessage did not return a message from the requested destination.")
        # Check genuine adapter receipts before a subclass can reconstruct the
        # Message with different optional metadata.
        genuine = issubclass(type(sent), Message)
        original_conflict = False
        if genuine:
            if not _ordinary_telegram_context(self._bot, sent.raw):
                raise ResponseError("sendMessage returned a message outside the ordinary chat context.")
            _check_sent_topic("sendMessage", sent.raw, params.get("message_thread_id"))
            # Capture before subclass reconstruction can mutate raw in place;
            # defer raising until after its existing error checks below.
            original_conflict = _reported_receipt_identity_conflicts(sent.raw, chat_id=chat_id,
                                                                     message_id=sent_message_id)
        if isinstance(sent, type(self)):
            if original_conflict:
                raise ResponseError("sendMessage returned inconsistent message identity.")
            return sent
        # Preserve the existing Self contract for Message subclasses.
        typed_sent = type(self)._from_optional_dict(
            self._bot, getattr(sent, "raw", None), update_id=getattr(sent, "update_id", None),
        )
        if typed_sent is None:
            raise ResponseError("sendMessage did not return a message.")
        # An adapted client may return inconsistent raw and typed identities.
        # The reconstructed subclass must not silently change the target.
        if (type(typed_sent.chat.id) is not int or typed_sent.chat.id != chat_id
                or type(typed_sent.message_id) is not int or typed_sent.message_id != sent_message_id):
            raise ResponseError("sendMessage returned inconsistent message identity.")
        if not _ordinary_telegram_context(self._bot, typed_sent.raw):
            raise ResponseError("sendMessage returned a message outside the ordinary chat context.")
        _check_sent_topic("sendMessage", typed_sent.raw, params.get("message_thread_id"))
        # Preserve normal reconstruction errors above, but don't let an
        # adapter subclass hide a contradiction in the original receipt.
        if original_conflict or (issubclass(type(typed_sent), Message)
                and _reported_receipt_identity_conflicts(typed_sent.raw, chat_id=chat_id,
                                                         message_id=sent_message_id)):
            raise ResponseError("sendMessage returned inconsistent message identity.")
        return typed_sent

    @staticmethod
    def _validate_bound_destination_params(params: dict[str, Any]) -> None:
        if "chat_id" in params:
            raise TypeError("Bound message sends cannot override chat_id.")
        for name in ("reply_to_message_id", "message_thread_id"):
            value = params.get(name)
            if value is not None and type(value) is not int:
                raise TypeError(f"{name} must be an integer or None.")

    def _prepare_media_params(self, params: dict[str, Any], *, reply: bool) -> dict[str, Any]:
        self._set_bound_topic_default(params)
        if reply:
            if "reply_to_message_id" not in params:
                params["reply_to_message_id"] = self._numeric_message_id()
            elif _is_telegram_bot(self._bot):
                self._numeric_message_id()
        _check_bound_telegram_context_params(self._bot, params)
        self._validate_bound_destination_params(params)
        caption = params.get("caption")
        if caption is not None:
            if not isinstance(caption, str):
                raise TypeError("caption must be a string or None.")
            _validate_wire_text(caption, "caption")
        markup = params.get("reply_markup")
        if markup is not None and not isinstance(markup, (InlineKeyboard, ReplyKeyboardMarkup, ReplyKeyboardRemove, dict)):
            raise TypeError("reply_markup must be a Batoon keyboard, dictionary or None.")
        return params

    def _media_options(
        self, *, reply: bool, caption: str | None = None, reply_markup: _SendMarkup | None = None,
    ) -> dict[str, Any]:
        params: dict[str, Any] = {}
        if caption is not None:
            params["caption"] = caption
        if reply_markup is not None:
            params["reply_markup"] = reply_markup
        return self._prepare_media_params(params, reply=reply)

    @staticmethod
    def _validate_bound_media_receipt(
        receipt: object, chat_id: int, expected_topic: object = None, *, bot: object = None,
    ) -> None:
        # Preserve legacy duck adapters and mocks, even when they emulate Message.
        if not issubclass(type(receipt), Message):
            return

        from .client import ResponseError, _check_sent_topic

        sent_chat_id = getattr(getattr(receipt, "chat", None), "id", None)
        if type(sent_chat_id) is not int or sent_chat_id != chat_id:
            raise ResponseError("Bound media send returned a message outside the requested destination.")
        sent_message_id = getattr(receipt, "message_id", None)
        if type(sent_message_id) is not int:
            raise ResponseError("Bound media send returned an invalid message ID.")
        raw = getattr(receipt, "raw", None)
        if not _ordinary_telegram_context(bot, raw):
            raise ResponseError("Bound media send returned a message outside the ordinary chat context.")
        _check_sent_topic("Bound media send", raw, expected_topic)
        if _reported_receipt_identity_conflicts(raw, chat_id=chat_id, message_id=sent_message_id):
            raise ResponseError("Bound media send returned inconsistent message identity.")

    async def _send_bound_media(
        self, operation: Callable[..., Awaitable[Message]], chat_id: int, /,
        *args: Any, **params: Any,
    ) -> Message:
        sent = await operation(chat_id, *args, **params)
        self._validate_bound_media_receipt(sent, chat_id, params.get("message_thread_id"), bot=self._bot)
        return sent

    def _validate_bound_album_receipt(
        self, receipt: object, chat_id: int, expected_topic: int | None = None,
    ) -> None:
        if type(receipt) is list:
            from .client import ResponseError

            message_ids: set[int] = set()
            for sent in receipt:
                self._validate_bound_media_receipt(sent, chat_id, expected_topic, bot=self._bot)
                # Only compare validated, genuine Message identities. Do not
                # inspect or reinterpret opaque adapter receipts.
                if issubclass(type(sent), Message):
                    if sent.message_id in message_ids:
                        raise ResponseError("Bound album send returned duplicate message IDs.")
                    message_ids.add(sent.message_id)

    async def answer_photo(
        self, photo: Path | str, *, caption: str | None = None, reply_markup: _SendMarkup | None = None,
    ) -> Message:
        """Send the photo to this chat/topic without quoting this message."""
        return await self._send_bound_media(
            self._bot.send_photo,
            self._numeric_chat_id(), photo,
            **self._media_options(reply=False, caption=caption, reply_markup=reply_markup),
        )

    async def reply_photo(self, photo: Path | str, **params: Any) -> Message:
        """Send the photo to this chat/topic, quoting the message by default."""
        return await self._send_bound_media(
            self._bot.send_photo,
            self._numeric_chat_id(), photo, **self._prepare_media_params(params, reply=True),
        )

    async def answer_video(
        self, video: Path | str, *, caption: str | None = None, reply_markup: _SendMarkup | None = None,
    ) -> Message:
        """Send the video to this chat/topic without quoting this message."""
        return await self._send_bound_media(
            self._bot.send_video,
            self._numeric_chat_id(), video,
            **self._media_options(reply=False, caption=caption, reply_markup=reply_markup),
        )

    async def reply_video(self, video: Path | str, **params: Any) -> Message:
        """Send the video to this chat/topic, quoting the message by default."""
        return await self._send_bound_media(
            self._bot.send_video,
            self._numeric_chat_id(), video, **self._prepare_media_params(params, reply=True),
        )

    async def answer_document(
        self, document: Path | str, *, caption: str | None = None, reply_markup: _SendMarkup | None = None,
    ) -> Message:
        """Send the document to this chat/topic without quoting this message."""
        return await self._send_bound_media(
            self._bot.send_document,
            self._numeric_chat_id(), document,
            **self._media_options(reply=False, caption=caption, reply_markup=reply_markup),
        )

    async def reply_document(self, document: Path | str, **params: Any) -> Message:
        """Send the document to this chat/topic, quoting the message by default."""
        return await self._send_bound_media(
            self._bot.send_document,
            self._numeric_chat_id(), document, **self._prepare_media_params(params, reply=True),
        )

    async def answer_audio(
        self, audio: Path | str, *, caption: str | None = None, reply_markup: _SendMarkup | None = None,
    ) -> Message:
        """Send the audio to this chat/topic without quoting this message."""
        return await self._send_bound_media(
            self._bot.send_audio,
            self._numeric_chat_id(), audio,
            **self._media_options(reply=False, caption=caption, reply_markup=reply_markup),
        )

    async def reply_audio(
        self, audio: Path | str, *, caption: str | None = None, reply_markup: _SendMarkup | None = None,
    ) -> Message:
        """Send the audio to this chat/topic quoting this message."""
        return await self._send_bound_media(
            self._bot.send_audio,
            self._numeric_chat_id(), audio,
            **self._media_options(reply=True, caption=caption, reply_markup=reply_markup),
        )

    async def answer_voice(
        self, voice: Path | str, *, caption: str | None = None, reply_markup: _SendMarkup | None = None,
    ) -> Message:
        """Send the voice to this chat/topic without quoting this message."""
        return await self._send_bound_media(
            self._bot.send_voice,
            self._numeric_chat_id(), voice,
            **self._media_options(reply=False, caption=caption, reply_markup=reply_markup),
        )

    async def reply_voice(
        self, voice: Path | str, *, caption: str | None = None, reply_markup: _SendMarkup | None = None,
    ) -> Message:
        """Send the voice to this chat/topic quoting this message."""
        return await self._send_bound_media(
            self._bot.send_voice,
            self._numeric_chat_id(), voice,
            **self._media_options(reply=True, caption=caption, reply_markup=reply_markup),
        )

    async def answer_animation(
        self, animation: Path | str, *, reply_markup: _SendMarkup | None = None,
    ) -> Message:
        """Send the animation to this chat/topic without quoting this message."""
        return await self._send_bound_media(
            self._bot.send_animation,
            self._numeric_chat_id(), animation,
            **self._media_options(reply=False, reply_markup=reply_markup),
        )

    async def reply_animation(
        self, animation: Path | str, *, reply_markup: _SendMarkup | None = None,
    ) -> Message:
        """Send the animation to this chat/topic quoting this message."""
        return await self._send_bound_media(
            self._bot.send_animation,
            self._numeric_chat_id(), animation,
            **self._media_options(reply=True, reply_markup=reply_markup),
        )

    def _chat_id_without_topic(self) -> int:
        telegram, thread_id = Message._telegram_bound_topic(self)
        if (thread_id if telegram else self.raw.get("message_thread_id")) is not None:
            raise ValueError("This send operation cannot target the message's topic.")
        return self._numeric_chat_id()

    def _numeric_message_id(self) -> int:
        raw = _bound_telegram_raw(self)
        if raw is not None:
            return _checked_telegram_message_id(self, raw)
        if type(self.message_id) is not int:
            raise TypeError("This message requires an integer message ID.")
        if self.message_id <= 0 and _is_telegram_bot(self._bot):
            raise ValueError("Telegram message actions require a positive message ID.")
        return self.message_id

    def _telegram_only_bound_topic_params(self) -> dict[str, int]:
        """Retain a usable Telegram topic; preserve Bale's non-topic-only contract."""
        telegram, thread_id = Message._telegram_bound_topic(self)
        if not telegram and self.raw.get("message_thread_id") is not None:
            raise ValueError("This send operation cannot target the message's topic.")
        return {"message_thread_id": thread_id} if telegram and thread_id is not None else {}

    async def answer_contact(
        self, phone_number: str | int, first_name: str, *, last_name: str | None = None,
        reply_markup: _SendMarkup | None = None,
    ) -> Message:
        """Send a contact card to this chat or supported Telegram topic, not as a quoted reply."""
        return await self._send_bound_media(
            self._bot.send_contact,
            self._numeric_chat_id(), phone_number, first_name,
            last_name=last_name, reply_markup=reply_markup,
            **Message._telegram_only_bound_topic_params(self),
        )

    async def reply_contact(
        self, phone_number: str | int, first_name: str, *, last_name: str | None = None,
        reply_markup: _SendMarkup | None = None,
    ) -> Message:
        """Send a contact card in reply to this message in its chat or supported Telegram topic."""
        return await self._send_bound_media(
            self._bot.send_contact,
            self._numeric_chat_id(), phone_number, first_name, last_name=last_name,
            reply_to_message_id=self._numeric_message_id(), reply_markup=reply_markup,
            **Message._telegram_only_bound_topic_params(self),
        )

    async def answer_location(
        self, latitude: float, longitude: float, *, horizontal_accuracy: float | None = None,
        reply_markup: _SendMarkup | None = None,
        live_period: int | None = None, heading: int | None = None,
        proximity_alert_radius: int | None = None,
    ) -> Message:
        """Send a map point to this chat or supported Telegram topic, not as a quoted reply."""
        from .client import _telegram_live_location_options

        return await self._send_bound_media(
            self._bot.send_location,
            self._numeric_chat_id(), latitude, longitude,
            horizontal_accuracy=horizontal_accuracy, reply_markup=reply_markup,
            **Message._telegram_only_bound_topic_params(self),
            **_telegram_live_location_options(
                self._bot, live_period=live_period, heading=heading, proximity_alert_radius=proximity_alert_radius,
            ),
        )

    async def reply_location(
        self, latitude: float, longitude: float, *, horizontal_accuracy: float | None = None,
        reply_markup: _SendMarkup | None = None,
        live_period: int | None = None, heading: int | None = None,
        proximity_alert_radius: int | None = None,
    ) -> Message:
        """Send a map point in reply to this message in its chat or supported Telegram topic."""
        from .client import _telegram_live_location_options

        return await self._send_bound_media(
            self._bot.send_location,
            self._numeric_chat_id(), latitude, longitude, horizontal_accuracy=horizontal_accuracy,
            reply_to_message_id=self._numeric_message_id(), reply_markup=reply_markup,
            **Message._telegram_only_bound_topic_params(self),
            **_telegram_live_location_options(
                self._bot, live_period=live_period, heading=heading, proximity_alert_radius=proximity_alert_radius,
            ),
        )

    async def answer_media_group(self, media: Sequence[AlbumPhoto | AlbumVideo | AlbumDocument | AlbumAudio]) -> list[Message]:
        """Send an album to this chat or supported Telegram topic without quoting."""
        chat_id = self._numeric_chat_id()
        params = Message._telegram_only_bound_topic_params(self)
        sent = await self._bot.send_media_group(chat_id, media, **params)
        self._validate_bound_album_receipt(sent, chat_id, params.get("message_thread_id"))
        return sent

    async def reply_media_group(self, media: Sequence[AlbumPhoto | AlbumVideo | AlbumDocument | AlbumAudio]) -> list[Message]:
        """Send an album in reply to this message in its chat or supported Telegram topic."""
        chat_id = self._numeric_chat_id()
        params = Message._telegram_only_bound_topic_params(self)
        sent = await self._bot.send_media_group(
            chat_id, media, reply_to_message_id=self._numeric_message_id(), **params,
        )
        self._validate_bound_album_receipt(sent, chat_id, params.get("message_thread_id"))
        return sent

    async def answer_dice(self, emoji: str = "🎲") -> Message:
        """Send an explicit Telegram dice animation in this ordinary chat or topic."""
        return await Message._send_bound_dice(self, emoji, reply=False)

    async def reply_dice(self, emoji: str = "🎲") -> Message:
        """Send one Telegram dice animation quoting this ordinary message."""
        return await Message._send_bound_dice(self, emoji, reply=True)

    async def _send_bound_dice(self, emoji: str, *, reply: bool) -> Message:
        from .client import ResponseError

        if not _is_telegram_bot(self._bot):
            raise ValueError("Typed send_dice is available only for Telegram.")
        if type(emoji) is not str:
            raise TypeError("Dice emoji must be a plain string.")
        if emoji not in _TELEGRAM_DICE_MAX:
            raise ValueError("Unsupported Telegram dice emoji.")
        params = Message._telegram_only_bound_topic_params(self)
        if reply:
            params["reply_to_message_id"] = self._numeric_message_id()
        sent = await self._send_bound_media(self._bot.send_dice, self._numeric_chat_id(), emoji, **params)
        if type(sent) is not Message or sent._bot is not self._bot:
            raise ResponseError("sendDice did not return a native message receipt.")
        dice = Message._telegram_dice_record(sent)
        if dice is None or dice.emoji != emoji:
            raise ResponseError("sendDice did not return the requested valid dice result.")
        return sent

    async def answer_sticker(
        self, sticker: Path | str, *, reply_markup: _SendMarkup | None = None,
    ) -> Message:
        """Send a sticker to this chat or supported Telegram topic without quoting."""
        params: dict[str, Any] = Message._telegram_only_bound_topic_params(self)
        if reply_markup is not None:
            if not _is_telegram_bot(self._bot):
                raise TypeError("reply_markup for sending a sticker is available only on Telegram.")
            params["reply_markup"] = reply_markup
        return await self._send_bound_media(self._bot.send_sticker, self._numeric_chat_id(), sticker, **params)

    async def reply_sticker(
        self, sticker: Path | str, *, reply_markup: _SendMarkup | None = None,
    ) -> Message:
        """Reply to this message with a sticker in its Telegram chat/topic."""
        if not _is_telegram_bot(self._bot):
            raise ValueError("Sticker reply is available only on Telegram.")
        params: dict[str, Any] = Message._telegram_only_bound_topic_params(self)
        params["reply_to_message_id"] = self._numeric_message_id()
        if reply_markup is not None:
            params["reply_markup"] = reply_markup
        return await self._send_bound_media(self._bot.send_sticker, self._numeric_chat_id(), sticker, **params)

    async def edit_text(
        self, text: str, *,
        reply_markup: InlineKeyboard | dict[str, Any] | None | _MarkupDefault = _MarkupDefault.KEEP,
        **params: Any,
    ) -> dict[str, Any] | bool:
        _validate_wire_text(text, "text")
        self._set_edit_markup(params, reply_markup)
        return await self._edit("editMessageText", text=text, **params)

    async def edit_caption(
        self, caption: str, *,
        reply_markup: InlineKeyboard | dict[str, Any] | None | _MarkupDefault = _MarkupDefault.KEEP,
        **params: Any,
    ) -> dict[str, Any] | bool:
        _validate_wire_text(caption, "caption")
        self._set_edit_markup(params, reply_markup)
        return await self._edit("editMessageCaption", caption=caption, **params)

    def _set_edit_markup(
        self, params: dict[str, Any],
        reply_markup: InlineKeyboard | dict[str, Any] | None | _MarkupDefault,
    ) -> None:
        if reply_markup is _MarkupDefault.KEEP:
            existing = self.raw.get("reply_markup")
            if isinstance(existing, dict):
                params["reply_markup"] = existing
        else:
            params["reply_markup"] = self._encode_edit_markup(reply_markup)

    async def edit_reply_markup(
        self, reply_markup: InlineKeyboard | dict[str, Any] | None,
    ) -> dict[str, Any] | bool:
        return await self._edit(
            "editMessageReplyMarkup", reply_markup=self._encode_edit_markup(reply_markup),
        )

    @staticmethod
    def _encode_edit_markup(
        reply_markup: InlineKeyboard | dict[str, Any] | None,
    ) -> dict[str, Any]:
        if reply_markup is None:
            return {"inline_keyboard": []}
        if isinstance(reply_markup, InlineKeyboard):
            return reply_markup.to_dict()
        if isinstance(reply_markup, (ReplyKeyboardMarkup, ReplyKeyboardRemove)):
            raise ValueError("Reply keyboards must be sent with a new message, not an edit.")
        if not isinstance(reply_markup, dict):
            raise TypeError("reply_markup must be an InlineKeyboard, dictionary or None.")
        return reply_markup

    async def _edit(self, method: str, **params: Any) -> dict[str, Any] | bool:
        if params.keys() & {"chat_id", "message_id", "inline_message_id"}:
            raise TypeError("Message edit helpers cannot override the bound message target.")
        # Validate/serialize caller markup before consulting the bound adapter.
        encoded_markup = _serialize_edit_markup(params)
        _check_bound_telegram_context_params(self._bot, params)
        chat_id, message_id = self._numeric_chat_id(), self._numeric_message_id()
        # Record the known topic before awaiting the response. The edit uses
        # the bound chat/message address, not an outbound topic parameter.
        reported_topic = dict.get(self.raw, "message_thread_id") if isinstance(self.raw, dict) else None
        expected_topic = reported_topic if type(reported_topic) is int else None
        _decode_edit_markup(params, encoded_markup, private=_is_telegram_bot(self._bot))
        result = await _call_bound_edit(self._bot, method, chat_id, message_id, expected_topic, params)
        if result is not False and "reply_markup" in params:
            self.raw["reply_markup"] = params["reply_markup"]
        return result


async def _edit_bound_target(
    bot: Bot, method: str, chat_id: int, message_id: int, expected_topic: int | None,
    params: dict[str, Any],
) -> dict[str, Any] | bool:
    """Shared validated edit request; callers separately own any local cache."""
    _check_bound_telegram_context_params(bot, params)
    _prepare_edit_markup(params, private=_is_telegram_bot(bot))
    return await _call_bound_edit(bot, method, chat_id, message_id, expected_topic, params)


def _serialize_edit_markup(params: dict[str, Any]) -> str | None:
    markup = params.get("reply_markup")
    if not isinstance(markup, dict):
        return None
    # Serialize once, before consulting the adapter. Encoder errors may retain
    # private content, so report only a neutral diagnostic without chaining.
    failure: type[TypeError] | type[ValueError] | None = None
    try:
        encoded_markup = json.dumps(markup, ensure_ascii=False, allow_nan=False)
    except TypeError:
        failure = TypeError
    except (ValueError, RecursionError, OverflowError):
        failure = ValueError
    else:
        _validate_wire_text(encoded_markup, "reply_markup")
        return encoded_markup
    if failure is not None:
        raise failure("Typed edit markup must be valid UTF-8 JSON.")
    raise AssertionError("unreachable")


def _decode_edit_markup(params: dict[str, Any], encoded_markup: str | None, *, private: bool) -> None:
    if encoded_markup is None:
        return
    if not private:
        params["reply_markup"] = json.loads(encoded_markup)
        return
    from .client import _unique_json_object

    # Python can serialize distinct keys such as 1 and "1" to the same
    # JSON field. Never cache or send ambiguous Telegram edits.
    failure: type[TypeError] | type[ValueError] | None = None
    try:
        normalized_markup = json.loads(encoded_markup, object_pairs_hook=_unique_json_object)
    except TypeError:
        failure = TypeError
    except (ValueError, RecursionError, OverflowError):
        failure = ValueError
    else:
        params["reply_markup"] = normalized_markup
        return
    if failure is not None:
        raise failure("Typed edit markup must be valid UTF-8 JSON.")


def _prepare_edit_markup(params: dict[str, Any], *, private: bool = False) -> None:
    _decode_edit_markup(params, _serialize_edit_markup(params), private=private)


async def _call_bound_edit(
    bot: Bot, method: str, chat_id: int, message_id: int, expected_topic: int | None,
    params: dict[str, Any],
) -> dict[str, Any] | bool:
    if method == "editMessageText" and _is_telegram_bot(bot):
        from .client import _telegram_link_preview_options

        params = _telegram_link_preview_options(params)
    from .client import _native_telegram_private_path

    if _native_telegram_private_path(bot):
        result = await bot._private_request(method, {"chat_id": chat_id, "message_id": message_id, **params})
    else:
        result = await bot.call(method, chat_id=chat_id, message_id=message_id, **params)
    if not isinstance(result, (dict, bool)):
        from .client import ResponseError

        raise ResponseError(f"{method} did not return an object or boolean result.")
    if isinstance(result, dict):
        if not _ordinary_telegram_context(bot, result):
            from .client import ResponseError

            raise ResponseError(f"{method} returned a result outside the ordinary chat context.")
        # Preserve bool and partial legacy results, but reject confirmation
        # from a response that claims a different (or invalid) target.
        returned_message_id = result.get("message_id", message_id)
        returned_chat = result.get("chat", {})
        returned_chat_id = returned_chat.get("id", chat_id) if isinstance(returned_chat, dict) else None
        if (type(returned_message_id) is not int or returned_message_id != message_id
                or type(returned_chat_id) is not int or returned_chat_id != chat_id):
            from .client import ResponseError

            raise ResponseError(f"{method} returned a result that does not match the edited message.")
        from .client import _check_sent_topic

        # Only explicit, non-null contradictory response evidence can
        # invalidate the known topic; preserve partial and legacy results.
        _check_sent_topic(method, result, expected_topic)
    return result


@dataclass(frozen=True, slots=True)
class CallbackQuery:
    id: str = field(repr=False)
    data: str | None = field(repr=False)
    raw: dict[str, Any] = field(repr=False)
    _bot: Bot = field(repr=False, compare=False)
    update_id: int | None = field(default=None, kw_only=True, compare=False, repr=False)

    @property
    def bale_legacy_answer_client(self) -> bool | None:
        """Classify Bale's reported ASCII '1' callback prefix.

        None means the platform/identifier is unsupported or ambiguous. This
        is a local hint only, not an acknowledgement or visibility guarantee.
        """
        from .client import Bot, _webhook_platform

        if type(self) is not CallbackQuery or not issubclass(type(self._bot), Bot):
            return None
        try:
            if _webhook_platform(self._bot) != "bale":
                return None
        except ValueError:
            return None
        raw, callback_id = self.raw, self.id
        if (type(raw) is not dict or any(type(key) is not str for key in raw)
                or type(callback_id) is not str or not _valid_wire_identifier(callback_id)):
            return None
        reported = raw.get("id")
        if type(reported) is not str or reported != callback_id:
            return None
        return callback_id.startswith("1")

    def _telegram_callback_identifier(self, name: str) -> str | None:
        bot = CallbackQuery.__dict__["_bot"].__get__(self, CallbackQuery)
        try:
            if not _is_telegram_bot(bot):
                return None
        except ValueError:
            return None
        raw = CallbackQuery.__dict__["raw"].__get__(self, CallbackQuery)
        if type(raw) is not dict or any(type(key) is not str for key in raw):
            return None
        value = raw.get(name)
        return value if type(value) is str and _valid_wire_identifier(value) else None

    @property
    def inline_message_id(self) -> str | None:
        """Reported Telegram inline message identifier, not an attached message address."""
        return CallbackQuery._telegram_callback_identifier(self, "inline_message_id")

    @property
    def chat_instance(self) -> str | None:
        """Opaque Telegram conversation correlation key, never a numeric chat ID or authorization."""
        return CallbackQuery._telegram_callback_identifier(self, "chat_instance")

    @property
    def sender(self) -> User | None:
        telegram, raw = _telegram_identity_raw(self, CallbackQuery)
        if telegram:
            # CallbackQuery has a User sender, not a sender_chat alternative.
            # Any contradictory marker disqualifies the fallback actor.
            if raw is None or "sender_chat" in raw:
                return None
            return _telegram_entity_user(raw.get("from"))
        data = _entity_data(self.raw.get("from"))
        return User.from_dict(data) if data is not None else None

    @property
    def sender_id(self) -> int | None:
        """ID of the user who clicked, never the attached message author."""
        sender = self.sender
        return _wire_int(sender.id) if sender is not None else None

    @property
    def message(self) -> Message | None:
        """Return a usable unambiguous attached message, not an inaccessible placeholder."""
        telegram, raw = _telegram_identity_raw(self, CallbackQuery)
        if telegram:
            # Telegram supplies either an attached message or an inline ID.
            # Even malformed inline field presence cannot establish an ordinary
            # target. Validate native keys before any lookup.
            if raw is None:
                return None
            bot = CallbackQuery.__dict__["_bot"].__get__(self, CallbackQuery)
            if not _ordinary_telegram_context(bot, raw) or "inline_message_id" in raw:
                return None
            attachment = raw.get("message")
            if type(attachment) is not dict or not _ordinary_telegram_context(bot, attachment):
                return None
            date = attachment.get("date")
            message_id = attachment.get("message_id")
            if (type(date) is not int or not 0 < date < 2**63
                    or type(message_id) is not int or not 0 < message_id < 2**63
                    or _telegram_entity_chat(attachment.get("chat")) is None):
                return None
            return Message._from_optional_dict(bot, attachment)
        return Message._from_optional_dict(self._bot, self.raw.get("message"))

    @property
    def chat_id(self) -> int | None:
        """Chat of the attached message, if Bale included a usable attachment."""
        message = self.message
        return message.chat_id if message is not None else None

    @property
    def message_id(self) -> int | None:
        """ID of the attached message, if Bale included a usable attachment."""
        message = self.message
        return message.message_id if message is not None else None

    @property
    def message_thread_id(self) -> int | None:
        """Reported topic of the usable attached message, if present."""
        message = self.message
        if (not isinstance(message, Message) or type(message.chat_id) is not int
                or type(message.message_id) is not int):
            return None
        return _wire_int(message.message_thread_id)

    def is_for_message(
        self, message_id: int, *, chat_id: int, thread_id: int | None = None,
    ) -> bool:
        """Compare the reported attached message target, not click authorization.

        When thread_id is supplied, require that exact reported topic. None
        imposes no topic constraint; no message or callback data is inferred.
        """
        if type(message_id) is not int or type(chat_id) is not int:
            raise TypeError("Callback message and chat IDs must be integers.")
        if thread_id is not None and type(thread_id) is not int:
            raise TypeError("Callback thread ID must be an integer or None.")
        telegram, raw = _telegram_identity_raw(self, CallbackQuery)
        if telegram:
            if raw is None:
                return False
            message = CallbackQuery.__dict__["message"].__get__(self, CallbackQuery)
            coordinates = _context_message_coordinates(message)
            if coordinates is None:
                return False
            native_chat, native_id, native_thread = coordinates
            return (native_chat == chat_id and native_id == message_id
                    and (thread_id is None or native_thread == thread_id))
        message = self.message
        if not isinstance(message, Message):
            return False
        attached_chat, attached_id = message.chat_id, message.message_id
        if (type(attached_chat) is not int or attached_chat != chat_id
                or type(attached_id) is not int or attached_id != message_id):
            return False
        if thread_id is None:
            return True
        attached_thread = message.message_thread_id
        return type(attached_thread) is int and attached_thread == thread_id

    def group_value(self, namespace: str) -> str | None:
        """Parse this callback's literal grouped value without authorizing the click."""
        return callback_value(self.data, namespace=namespace)

    def group_int(self, namespace: str, *, minimum: int, maximum: int) -> int | None:
        """Parse a canonical grouped integer within inclusive bounds, without I/O."""
        return callback_int(self.data, namespace=namespace, minimum=minimum, maximum=maximum)

    def _require_attached_message(self) -> Message:
        message = self.message
        if message is None:
            raise ValueError("This callback has no valid attached message.")
        if issubclass(type(message), Message) and message._bot is not self._bot:
            raise ValueError("The attached Message belongs to a different Bot instance.")
        return message

    @staticmethod
    def _check_bound_edit_params(params: dict[str, Any]) -> None:
        if params.keys() & {"chat_id", "message_id", "inline_message_id"}:
            raise TypeError("Callback edit helpers cannot override the attached message target.")

    async def edit_text(
        self, text: str, *,
        reply_markup: InlineKeyboard | dict[str, Any] | None | _MarkupDefault = _MarkupDefault.KEEP,
        **params: Any,
    ) -> dict[str, Any] | bool:
        """Edit the attached message's text; does not answer the callback."""
        message = self._require_attached_message()
        self._check_bound_edit_params(params)
        return await message.edit_text(text, reply_markup=reply_markup, **params)

    async def edit_inline_text(
        self, text: str, *,
        reply_markup: InlineKeyboard | dict[str, Any] | None | _MarkupDefault = _MarkupDefault.KEEP,
        **params: Any,
    ) -> bool:
        """Explicitly edit a Telegram inline target; no attached-message fallback or acknowledgement.

        The opaque reported identifier is not authorization. The caller must
        independently authorize the edit. The service reports True on success.
        """
        from .client import ResponseError, _native_telegram_private_path, _telegram_link_preview_options

        bot = CallbackQuery.__dict__["_bot"].__get__(self, CallbackQuery)
        if not _is_telegram_bot(bot):
            raise ValueError("Inline text editing is available only for Telegram.")
        raw = CallbackQuery.__dict__["raw"].__get__(self, CallbackQuery)
        target = CallbackQuery._telegram_callback_identifier(self, "inline_message_id")
        if (target is None or not _ordinary_telegram_context(bot, raw)
                or {"message", "chat_id", "message_id", "message_thread_id"} & raw.keys()):
            raise ValueError("This callback does not have an unambiguous ordinary Telegram inline target.")
        callback_id = CallbackQuery.__dict__["id"].__get__(self, CallbackQuery)
        reported_id = raw.get("id")
        if (type(callback_id) is not str or type(reported_id) is not str
                or not _valid_wire_identifier(callback_id) or reported_id != callback_id):
            raise ValueError("This callback has inconsistent identifier metadata.")
        if type(text) is not str:
            raise TypeError("text must be a plain string.")
        _validate_wire_text(text, "text")
        if not text.strip():
            raise ValueError("text must not be empty or whitespace only.")
        _check_bound_telegram_context_params(bot, params)
        if params.keys() - {"parse_mode", "entities", "link_preview_options", "disable_web_page_preview"}:
            raise TypeError("Inline text edit options cannot override the callback target or add unsupported fields.")
        if reply_markup is not _MarkupDefault.KEEP:
            markup = Message._encode_edit_markup(reply_markup)
            if (type(markup) is not dict or any(type(key) is not str for key in markup)
                    or markup.keys() != {"inline_keyboard"} or type(markup["inline_keyboard"]) is not list):
                raise TypeError("Inline text edits require inline keyboard markup.")
            params["reply_markup"] = markup
        _prepare_edit_markup(params, private=True)
        params = _telegram_link_preview_options(params)
        if _native_telegram_private_path(bot):
            result = await bot._private_request("editMessageText", {"inline_message_id": target, "text": text, **params})
        else:
            result = await bot.call("editMessageText", inline_message_id=target, text=text, **params)
        if result is not True:
            raise ResponseError("editMessageText did not return True for the inline target.")
        return True

    async def edit_caption(
        self, caption: str, *,
        reply_markup: InlineKeyboard | dict[str, Any] | None | _MarkupDefault = _MarkupDefault.KEEP,
        **params: Any,
    ) -> dict[str, Any] | bool:
        """Edit the attached message's caption; does not answer the callback."""
        message = self._require_attached_message()
        self._check_bound_edit_params(params)
        return await message.edit_caption(caption, reply_markup=reply_markup, **params)

    async def edit_reply_markup(
        self, reply_markup: InlineKeyboard | dict[str, Any] | None,
    ) -> dict[str, Any] | bool:
        """Change or clear the attached message's inline keyboard."""
        return await self._require_attached_message().edit_reply_markup(reply_markup)

    async def delete_attached_message(self) -> bool:
        """Delete the attached message explicitly; does not answer the click."""
        return await self._require_attached_message().delete()

    async def pin_attached_message(self) -> bool:
        """Pin the attached message explicitly; does not answer the click."""
        return await self._require_attached_message().pin()

    async def unpin_attached_message(self) -> bool:
        """Unpin the attached message explicitly; does not answer the click."""
        return await self._require_attached_message().unpin()

    @classmethod
    def from_dict(
        cls, bot: Bot, data: dict[str, Any], *, update_id: int | None = None,
    ) -> Self:
        return cls(data["id"], data.get("data"), data, bot, update_id=update_id)

    async def answer(self, text: str | None = None, *, show_alert: bool = False) -> bool:
        """Acknowledge this click without inferring an attached-message target.

        For a native callback with plain raw data, an explicitly reported ID
        must agree with the typed ID. This is a local consistency check, not
        authorization or deduplication; no retry is attempted.
        """
        params = _callback_answer_params(self.id, text, show_alert)
        if type(self) is CallbackQuery and type(self.raw) is dict and "id" in self.raw:
            reported_id = self.raw["id"]
            if (type(reported_id) is not str
                    or reported_id != str.__str__(params["callback_query_id"])):
                raise ValueError("This callback has inconsistent identifier metadata.")
        return await _answer_callback(self._bot, params)


def _callback_answer_params(callback_id: str, text: str | None, show_alert: bool) -> dict[str, Any]:
    """Build the existing acknowledgement request without performing I/O."""
    _validate_wire_text(callback_id, "Callback ID")
    if not str.strip(callback_id):
        raise ValueError("Callback ID must not be blank.")
    if type(show_alert) is not bool:
        raise TypeError("show_alert must be a boolean.")
    params: dict[str, Any] = {"callback_query_id": callback_id}
    if text is not None:
        _validate_wire_text(text, "text")
        params["text"] = text
    if show_alert:
        params["show_alert"] = True
    return params


async def _answer_callback(bot: Bot, params: dict[str, Any]) -> bool:
    result = await bot.call("answerCallbackQuery", **params)
    if not isinstance(result, bool):
        from .client import ResponseError

        raise ResponseError("answerCallbackQuery did not return a boolean result.")
    return result


UpdateKind = Literal["message", "edited_message", "callback_query", "pre_checkout_query", "unknown", "invalid"]
_UPDATE_LANES = ("message", "edited_message", "callback_query", "pre_checkout_query")


_ContextKind = Literal["message", "edited_message", "callback_query", "pre_checkout_query"]


@dataclass(frozen=True, slots=True, init=False)
class UpdateContext:
    """Detached coordinates of one recognized local event, not authentication."""

    kind: _ContextKind
    sender_id: int | None = field(repr=False)
    sender_chat_id: int | None = field(repr=False)
    chat_id: int | None = field(repr=False)
    message_id: int | None = field(repr=False)
    thread_id: int | None = field(repr=False)

    def __init__(self) -> None:
        raise TypeError("Use Update.context to obtain an event context.")

    @classmethod
    def _create(
        cls, kind: _ContextKind, *, sender_id: int | None = None,
        sender_chat_id: int | None = None, chat_id: int | None = None,
        message_id: int | None = None, thread_id: int | None = None,
    ) -> Self:
        result = object.__new__(cls)
        object.__setattr__(result, "kind", kind)
        object.__setattr__(result, "sender_id", sender_id)
        object.__setattr__(result, "sender_chat_id", sender_chat_id)
        object.__setattr__(result, "chat_id", chat_id)
        object.__setattr__(result, "message_id", message_id)
        object.__setattr__(result, "thread_id", thread_id)
        return result

    def __copy__(self) -> Self:
        return self

    def __deepcopy__(self, memo: object) -> Self:
        return self

    def __reduce_ex__(self, protocol: object) -> NoReturn:
        raise TypeError("Update contexts cannot be serialized.")

    def __setstate__(self, state: object) -> None:
        raise TypeError("Update contexts cannot be restored.")


def _bound_telegram_raw(message: Message) -> dict[str, Any] | None:
    """Validate native ordinary metadata once; None selects the legacy path."""
    if not issubclass(type(message), Message):
        return None
    bot = Message.__dict__["_bot"].__get__(message, Message)
    raw = Message.__dict__["raw"].__get__(message, Message)
    if not _is_telegram_bot(bot):
        return None
    if not _ordinary_telegram_raw(raw):
        raise ValueError("Bound helpers require an ordinary Telegram chat, not a business or guest context, direct-message topic or ephemeral message.")
    return raw


def _checked_telegram_chat_id(message: Message, raw: dict[str, Any]) -> int:
    """Read coordinates from already checked native ordinary metadata."""
    chat = Message.__dict__["chat"].__get__(message, Message)
    if not issubclass(type(chat), Chat):
        raise ValueError("This message contains invalid Telegram chat metadata.")
    chat_id = Chat.__dict__["id"].__get__(chat, Chat)
    if type(chat_id) is not int:
        raise TypeError("This message requires an integer chat ID.")
    if chat_id == 0 or abs(chat_id) >= 2**52:
        raise ValueError("Telegram bound actions require a nonzero bounded chat ID.")
    if "chat" in raw:
        # Ordinary metadata has already established exact, plain nested keys.
        # Comparing only coordinates avoids constructing another Chat and
        # allocating UTF-8 bytes for optional labels that are never used here.
        reported = raw["chat"]
        reported_id, reported_type = reported.get("id"), reported.get("type")
        chat_type = Chat.__dict__["type"].__get__(chat, Chat)
        if (type(reported_id) is not int or reported_id != chat_id
                or type(reported_type) is not str
                or reported_type not in ("private", "group", "supergroup", "channel")
                or (chat_type is not None
                    and (type(chat_type) is not str or chat_type != reported_type))):
            raise ValueError("This message contains inconsistent Telegram identifiers.")
    return chat_id


def _checked_telegram_message_id(message: Message, raw: dict[str, Any]) -> int:
    message_id = Message.__dict__["message_id"].__get__(message, Message)
    if type(message_id) is not int:
        raise TypeError("This message requires an integer message ID.")
    if not 0 < message_id < 2**63:
        raise ValueError("Telegram message actions require a positive message ID within range.")
    if "message_id" in raw and (type(raw["message_id"]) is not int or raw["message_id"] != message_id):
        raise ValueError("This message contains inconsistent Telegram identifiers.")
    return message_id


def _checked_telegram_topic(raw: dict[str, Any]) -> int | None:
    marker = raw.get("is_topic_message")
    if "is_topic_message" in raw and marker is not True:
        raise ValueError("This message has an invalid topic marker.")
    thread_id = raw.get("message_thread_id")
    if thread_id is None:
        if marker is True:
            raise ValueError("This topic message requires a reported topic ID.")
        return None
    if type(thread_id) is not int:
        raise TypeError("This message requires an integer topic ID.")
    if not 0 < thread_id < 2**63:
        raise ValueError("This message requires a positive topic ID within range.")
    return thread_id


def _context_message_coordinates(message: object) -> tuple[int, int, int | None] | None:
    if (
        type(message) is not Message or type(message.raw) is not dict
        or type(message.chat) is not Chat or not _valid_typed_message(message)
    ):
        return None
    if _is_telegram_bot(message._bot):
        raw = message.raw
        if not _ordinary_telegram_raw(raw):
            return None
        try:
            return (_checked_telegram_chat_id(message, raw),
                    _checked_telegram_message_id(message, raw), _checked_telegram_topic(raw))
        except (TypeError, ValueError):
            return None
    chat_id, message_id = message.chat.id, message.message_id
    raw_id = message.raw.get("message_id", message_id)
    if type(raw_id) is not int or raw_id != message_id:
        return None
    if "chat" in message.raw:
        raw_chat = message.raw["chat"]
        if type(raw_chat) is not dict:
            return None
        raw_chat_id = raw_chat.get("id", chat_id)
        if type(raw_chat_id) is not int or raw_chat_id != chat_id:
            return None
    return chat_id, message_id, _wire_int(message.message_thread_id)


@dataclass(frozen=True, slots=True)
class Update:
    update_id: int
    message: Message | None
    raw: dict[str, Any] = field(repr=False)
    callback_query: CallbackQuery | None = None
    edited_message: Message | None = field(default=None, kw_only=True)
    _pre_checkout_bot: Bot | None = field(default=None, kw_only=True, repr=False, compare=False)
    _telegram_channel_bot: Bot | None = field(default=None, init=False, repr=False, compare=False)
    _telegram_unknown_lane: str | None = field(default=None, init=False, repr=False, compare=False)

    @property
    def kind(self) -> UpdateKind:
        """Describe the local event shape without routing or checking authorization."""
        if not isinstance(self.raw, dict) or not _valid_update_id(self.update_id):
            return "invalid"
        if _has_mixed_update_types(self) or _raw_event_problem(self.raw) is not None:
            return "invalid"
        if self.message is not None:
            return "message" if _valid_typed_message(self.message) else "invalid"
        if self.edited_message is not None:
            return "edited_message" if _valid_typed_message(self.edited_message) else "invalid"
        if self.callback_query is not None:
            callback = self.callback_query
            return "callback_query" if _valid_typed_callback(callback) else "invalid"
        if self.raw.get("pre_checkout_query") is not None:
            return "pre_checkout_query"
        # A manually constructed Update can have raw fields without their typed event.
        if any(self.raw.get(lane) is not None for lane in _UPDATE_LANES):
            return "invalid"
        return "unknown"

    def context(self) -> UpdateContext | None:
        """Read reported actor and message coordinates for one known event.

        Check native lane and raw identity consistency, not full payload
        equivalence. Missing coordinates do not prove a private or unthreaded
        event. No routing, authorization, payment decision or receipt occurs.
        """
        if type(self) is not Update or type(self.raw) is not dict or not _valid_update_id(self.update_id):
            return None
        raw_id = self.raw.get("update_id", self.update_id)
        if type(raw_id) is not int or raw_id != self.update_id:
            return None
        events: tuple[tuple[str, Message | CallbackQuery | None, type[Message] | type[CallbackQuery]], ...] = (
            ("message", self.message, Message),
            ("edited_message", self.edited_message, Message),
            ("callback_query", self.callback_query, CallbackQuery),
        )
        for lane, event, event_type in events:
            if event is not None and (
                type(event) is not event_type or type(event.raw) is not dict
                or (lane in self.raw and self.raw[lane] is not event.raw)
                or (event.update_id is not None and (
                    type(event.update_id) is not int or event.update_id != self.update_id
                ))
            ):
                return None
        kind = self.kind
        if kind == "message" or kind == "edited_message":
            message = self.message if kind == "message" else self.edited_message
            coordinates = _context_message_coordinates(message)
            if coordinates is None or message is None:
                return None
            chat_id, message_id, thread_id = coordinates
            sender, sender_chat = message.sender, message.sender_chat
            return UpdateContext._create(
                kind, sender_id=_wire_int(sender.id) if type(sender) is User else None,
                sender_chat_id=_wire_int(sender_chat.id) if type(sender_chat) is Chat else None,
                chat_id=chat_id, message_id=message_id, thread_id=thread_id,
            )
        if kind == "callback_query":
            callback = self.callback_query
            if callback is None or type(callback.id) is not str or not _valid_wire_identifier(callback.id):
                return None
            raw_callback_id = callback.raw.get("id", callback.id)
            if type(raw_callback_id) is not str or raw_callback_id != callback.id:
                return None
            sender = callback.sender
            coordinates = _context_message_coordinates(callback.message)
            telegram, telegram_raw = _telegram_identity_raw(callback, CallbackQuery)
            if telegram and (telegram_raw is None or ("message" in telegram_raw and coordinates is None)):
                sender = None
            attached_chat_id, attached_message_id, attached_thread_id = coordinates or (None, None, None)
            return UpdateContext._create(
                kind, sender_id=_wire_int(sender.id) if type(sender) is User else None,
                chat_id=attached_chat_id, message_id=attached_message_id, thread_id=attached_thread_id,
            )
        if kind == "pre_checkout_query":
            query = self.pre_checkout_query
            if type(query) is not PreCheckoutQuery or type(query.payer) is not User:
                return None
            return UpdateContext._create(kind, sender_id=_wire_int(query.payer.id))
        return None

    def telegram_channel_post(self, *, edited: bool = False) -> Message | None:
        """Read one Telegram channel post from an otherwise unknown event.

        This does not register a handler, authenticate the update, infer a
        user sender or perform any requests.
        """
        from .client import Bot

        if type(edited) is not bool:
            raise TypeError("edited must be a boolean.")
        if type(self) is not Update:
            return None
        lane = "edited_channel_post" if edited else "channel_post"
        bot = self._telegram_channel_bot
        if (_single_telegram_unknown_lane(self.raw) != lane or type(bot) is not Bot
                or bot.platform != "telegram" or self._telegram_unknown_lane != lane):
            return None
        raw_id = self.raw.get("update_id")
        if (not _valid_update_id(raw_id) or not _valid_update_id(self.update_id)
                or raw_id != self.update_id or self.kind != "unknown"):
            return None
        body = self.raw.get(lane)
        if type(body) is not dict or any(type(key) is not str for key in body):
            return None
        message_id, chat, text = body.get("message_id"), body.get("chat"), body.get("text")
        date = body.get("date")
        if (type(message_id) is not int or message_id <= 0 or type(date) is not int or date <= 0
                or type(chat) is not dict
                or any(type(key) is not str for key in chat) or type(chat.get("id")) is not int
                or chat["id"] == 0
                or type(chat.get("type")) is not str or chat["type"] != "channel"
                or (text is not None and type(text) is not str)):
            return None
        message = Message._from_optional_dict(bot, body, update_id=self.update_id)
        if message is None or not _valid_typed_message(message) or not Message._ordinary_context(message):
            return None
        return message

    def _telegram_unknown_event_body(self, lane: Literal["poll", "poll_answer", "chat_member", "my_chat_member", "chat_join_request", "inline_query", "chosen_inline_result", "message_reaction", "message_reaction_count", "stopped_message_generation"]) -> object:
        from .client import Bot

        if type(self) is not Update:
            return None
        bot = self._telegram_channel_bot
        if (_single_telegram_unknown_lane(self.raw) != lane or type(bot) is not Bot
                or bot.platform != "telegram" or self._telegram_unknown_lane != lane):
            return None
        raw_id = self.raw.get("update_id")
        if (not _valid_update_id(raw_id) or not _valid_update_id(self.update_id)
                or raw_id != self.update_id or self.kind != "unknown"):
            return None
        return self.raw.get(lane)

    def telegram_poll_answer(self) -> PollAnswer | None:
        """Read an explicitly bound unknown Telegram poll-answer event, without routing or I/O."""
        return PollAnswer._from_optional_dict(Update._telegram_unknown_event_body(self, "poll_answer"))

    def telegram_poll(self) -> Poll | None:
        """Read a separately reported Telegram poll status, without an attached Message or I/O."""
        return Poll._from_optional_dict(Update._telegram_unknown_event_body(self, "poll"))

    def telegram_chat_member_change(self, *, own_bot: bool = False) -> ChatMemberChange | None:
        """Read an explicitly reported membership transition; own_bot selects the reported lane only."""
        if type(own_bot) is not bool:
            raise TypeError("own_bot must be a boolean.")
        lane: Literal["my_chat_member", "chat_member"] = "my_chat_member" if own_bot else "chat_member"
        return ChatMemberChange._from_optional_dict(Update._telegram_unknown_event_body(self, lane))

    def telegram_chat_join_request(self) -> ChatJoinRequest | None:
        """Read a reported join request for review, without approving, contacting or routing."""
        return ChatJoinRequest._from_optional_dict(Update._telegram_unknown_event_body(self, "chat_join_request"))

    def telegram_inline_query(self) -> InlineQuery | None:
        """Read an explicitly bound Telegram inline search; does not answer or infer a chat ID."""
        return InlineQuery._from_optional_dict(Update._telegram_unknown_event_body(self, "inline_query"))

    def telegram_chosen_inline_result(self) -> ChosenInlineResult | None:
        """Read an explicitly bound Telegram inline selection; no edit, response or tracking occurs."""
        return ChosenInlineResult._from_optional_dict(Update._telegram_unknown_event_body(self, "chosen_inline_result"))

    def telegram_message_reaction(self) -> MessageReactionChange | None:
        """Read an explicitly bound Telegram reaction change; no reply, reaction or analytics occurs."""
        return MessageReactionChange._from_optional_dict(Update._telegram_unknown_event_body(self, "message_reaction"))

    def telegram_message_reaction_count(self) -> MessageReactionCounts | None:
        """Read an explicitly bound Telegram aggregate reaction snapshot; no actors inferred."""
        return MessageReactionCounts._from_optional_dict(Update._telegram_unknown_event_body(self, "message_reaction_count"))

    def telegram_message_generation_stopped(self) -> MessageGenerationStopped | None:
        """Read a bound private Telegram draft stop request; never cancel or send anything."""
        return MessageGenerationStopped._from_optional_dict(
            Update._telegram_unknown_event_body(self, "stopped_message_generation"),
        )

    @property
    def pre_checkout_query(self) -> PreCheckoutQuery | None:
        """Read a pre-checkout event; this neither approves nor rejects it."""
        return PreCheckoutQuery._from_optional_dict(
            self.raw.get("pre_checkout_query"), bot=self._pre_checkout_bot, update_id=self.update_id,
        )

    @classmethod
    def from_dict(cls, bot: Bot, data: dict[str, Any]) -> Self:
        update_id = data["update_id"]
        message_data = data.get("message")
        message = (
            Message.from_dict(bot, message_data, update_id=update_id)
            if isinstance(message_data, dict) else None
        )
        callback_data = data.get("callback_query")
        callback = (
            CallbackQuery.from_dict(bot, callback_data, update_id=update_id)
            if isinstance(callback_data, dict) else None
        )
        edited_message = Message._from_optional_dict(bot, data.get("edited_message"), update_id=update_id)
        if data.get("pre_checkout_query") is not None:
            return cls(update_id, message, data, callback, edited_message=edited_message, _pre_checkout_bot=bot)
        if edited_message is None:
            if cls is Update and type(data) is dict:
                lane = _single_telegram_unknown_lane(data)
                if lane is not None:
                    from .client import Bot
                    if type(bot) is Bot and bot.platform == "telegram":
                        result = cls(update_id, message, data, callback)
                        # This existing owner slot is checked by the router for
                        # all explicitly bound unknown Telegram event lanes.
                        object.__setattr__(result, "_telegram_channel_bot", bot)
                        object.__setattr__(result, "_telegram_unknown_lane", lane)
                        return result
            return cls(update_id, message, data, callback)
        return cls(update_id, message, data, callback, edited_message=edited_message)


_TELEGRAM_UNKNOWN_EVENT_LANES = frozenset((
    "channel_post", "edited_channel_post", "poll_answer", "poll", "chat_member",
    "my_chat_member", "chat_join_request", "inline_query", "chosen_inline_result",
    "message_reaction", "message_reaction_count", "stopped_message_generation",
))


def _single_telegram_unknown_lane(data: object) -> str | None:
    # Select one unambiguous original lane in one traversal. A string key
    # must be checked before any hashing/comparison; null fields remain raw.
    if type(data) is not dict:
        return None
    selected = None
    for key, value in data.items():
        if type(key) is not str:
            return None
        if key == "update_id" or value is None:
            continue
        if selected is not None or key not in _TELEGRAM_UNKNOWN_EVENT_LANES:
            return None
        selected = key
    return selected


def _has_mixed_update_types(event: Update | dict[str, Any]) -> bool:
    """Check only known, non-null event lanes. Preserve unknown fields for inspection."""
    # Retain the original isinstance decisions and all field access ordering
    # for custom Update/dict subclasses, not just exact native instances.
    raw = event.raw if isinstance(event, Update) else event
    message_lane, edit_lane, callback_lane, checkout_lane = _UPDATE_LANES
    message = raw.get(message_lane) is not None
    edited = raw.get(edit_lane) is not None
    callback = raw.get(callback_lane) is not None
    checkout = raw.get(checkout_lane) is not None
    if isinstance(event, Update):
        # A caller can build a typed Update independently of its raw dictionary.
        # Read all fields after raw lookups; each logical lane counts only once.
        typed_message, typed_edit, typed_callback = event.message, event.edited_message, event.callback_query
        message = message or typed_message is not None
        edited = edited or typed_edit is not None
        callback = callback or typed_callback is not None
    # At least two lanes are present within either pair or across both pairs.
    return ((message and edited) or (callback and checkout)
            or ((message or edited) and (callback or checkout)))


def _valid_update_id(value: object) -> bool:
    return type(value) is int and value >= 0


_WIRE_IDENTIFIER_SURROGATE = re.compile(r"[\ud800-\udfff]")


def _valid_wire_identifier(value: object) -> bool:
    """Check a nonblank wire identifier without retaining invalid Unicode."""
    if not isinstance(value, str) or not str.strip(value):
        return False
    native = str.__str__(value)
    # Keep the underlying string conversions, not subclass-defined methods.
    # A nonblank wire identifier has no surrogate code points, but can
    # otherwise include Unicode control or non-printable characters.
    return native.isascii() or _WIRE_IDENTIFIER_SURROGATE.search(native) is None


def _valid_callback_fields(callback_id: object, data: object) -> bool:
    return isinstance(callback_id, str) and (data is None or isinstance(data, str))


def _valid_typed_callback(event: object) -> bool:
    return (
        isinstance(event, CallbackQuery) and isinstance(event.raw, dict)
        and _valid_callback_fields(event.id, event.data)
    )


def _valid_typed_message(event: object) -> bool:
    return (
        isinstance(event, Message) and isinstance(event.chat, Chat) and type(event.chat.id) is int
        and isinstance(event.raw, dict) and type(event.message_id) is int
        and (event.text is None or isinstance(event.text, str))
    )


def _raw_update_problem(item: object) -> str | None:
    """Return only static diagnostics; unknown lanes are intentionally permitted."""
    if not isinstance(item, dict) or not _valid_update_id(item.get("update_id")):
        return "an invalid update identifier"
    if _has_mixed_update_types(item):
        return "an update with multiple known event types"
    return _raw_event_problem(item)


def _raw_event_problem(item: dict[str, Any]) -> str | None:
    for key in ("message", "edited_message"):
        body = item.get(key)
        if body is None:
            continue
        if (not isinstance(body, dict) or type(body.get("message_id")) is not int
                or not isinstance(body.get("chat"), dict) or type(body["chat"].get("id")) is not int
                or (body.get("text") is not None and not isinstance(body["text"], str))):
            return f"an invalid {key}"
    callback = item.get("callback_query")
    if callback is not None and (
        not isinstance(callback, dict)
        or not _valid_callback_fields(callback.get("id"), callback.get("data"))
        or not _valid_wire_identifier(callback["id"])
    ):
        return "an invalid callback query"
    if item.get("pre_checkout_query") is not None:
        query = PreCheckoutQuery._from_optional_dict(item["pre_checkout_query"])
        if query is None or not _valid_wire_identifier(query.id):
            return "an invalid pre-checkout query"
    return None
