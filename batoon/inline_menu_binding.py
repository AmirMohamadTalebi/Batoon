"""Local correlation of a reported menu click with an explicit revision."""
from dataclasses import dataclass, field
from typing import Literal, NoReturn

from .callback_revision import CallbackRevision
from .client import Bot
from .keyboard import _check_callback_data
from .message_handle import MessageHandle
from .models import CallbackQuery, Chat, Message, _context_message_coordinates, _telegram_identity_raw

_Reason = Literal['malformed', 'wrong_target', 'wrong_actor', 'stale', 'out_of_range', 'unknown_item']


def _address(value: object) -> int:
    if type(value) is not int:
        raise TypeError('Menu binding IDs must be plain integers.')
    if not -(2**63) <= value < 2**63:
        raise ValueError('Menu binding IDs must fit signed 64-bit integers.')
    return value


def _reported_chat_type(
    reported: dict[str, object], chat: Chat, *, telegram: bool,
) -> tuple[bool, str | None]:
    if 'type' not in reported:
        return not telegram and chat.type is None, None
    kind = reported['type']
    allowed = ('private', 'group', 'supergroup', 'channel') if telegram else ('private', 'group', 'channel')
    if (type(kind) is not str or kind not in allowed
            or type(chat.type) is not str or chat.type != kind):
        return False, None
    return True, kind


def _valid_id(value: object) -> bool:
    if type(value) is not str or not 1 <= len(value) <= 1024 or not value.strip():
        return False
    try:
        value.encode('utf-8')
    except UnicodeError:
        return False
    return True


@dataclass(frozen=True, slots=True, init=False)
class InlineMenuResult:
    """One local matching result; never exposes rejected payloads or IDs in repr."""

    value: int | None = field(repr=False)
    reason: _Reason | None

    def __init__(self) -> None:
        raise TypeError('Use InlineMenuBinding.decode() to obtain a result.')

    def __setstate__(self, state: object) -> None:
        raise TypeError('InlineMenuResult cannot restore serialized state.')

    @classmethod
    def _create(cls, value: int | None, reason: _Reason | None) -> 'InlineMenuResult':
        result = object.__new__(cls)
        object.__setattr__(result, 'value', value)
        object.__setattr__(result, 'reason', reason)
        return result

    @property
    def ok(self) -> bool:
        return self.reason is None


@dataclass(frozen=True, slots=True, init=False)
class InlineMenuBinding:
    """Match one caller-specified bot, message address, actor and revision.

    The constructor accepts an optional topic; None imposes no topic
    constraint. from_message() instead captures the reported topic exactly,
    including no reported topic, and compares known reported chat types. This is
    local reported-metadata correlation, not authentication, authorization,
    freshness, replay prevention or an atomic guard on later state changes.
    An optional explicit list restricts accepted values within the codec's
    range. No routing, acknowledgement, persistence or network action occurs.
    """

    _bot: Bot = field(repr=False)
    _chat: int = field(repr=False)
    _message: int = field(repr=False)
    _user: int = field(repr=False)
    _thread: int | None = field(repr=False)
    _codec: CallbackRevision = field(repr=False)
    _allowed: frozenset[int] | None = field(repr=False)

    def __init__(
        self, bot: Bot, *, chat_id: int, message_id: int, user_id: int,
        codec: CallbackRevision, thread_id: int | None = None,
        allowed_values: tuple[int, ...] | None = None,
    ) -> None:
        if hasattr(self, '_bot'):
            raise TypeError('InlineMenuBinding cannot be initialized more than once.')
        if type(bot) is not Bot or type(codec) is not CallbackRevision:
            raise TypeError('InlineMenuBinding requires a native Bot and CallbackRevision.')
        chat, message, user = _address(chat_id), _address(message_id), _address(user_id)
        thread = None if thread_id is None else _address(thread_id)
        try:
            detached = CallbackRevision(codec.namespace, revision=codec.revision,
                                        minimum=codec.minimum, maximum=codec.maximum)
        except AttributeError:
            raise ValueError('InlineMenuBinding requires an initialized callback revision.') from None
        allowed: frozenset[int] | None = None
        if allowed_values is not None:
            if type(allowed_values) is not tuple:
                raise TypeError('Allowed menu values must be a plain tuple.')
            if not 1 <= len(allowed_values) <= 256:
                raise ValueError('Allowed menu values must contain between 1 and 256 items.')
            selected: set[int] = set()
            for value in allowed_values:
                detached.encode(value)
                if value in selected:
                    raise ValueError('Allowed menu values must be distinct.')
                selected.add(value)
            allowed = frozenset(selected)
        object.__setattr__(self, '_bot', bot)
        object.__setattr__(self, '_chat', chat)
        object.__setattr__(self, '_message', message)
        object.__setattr__(self, '_user', user)
        object.__setattr__(self, '_thread', thread)
        object.__setattr__(self, '_codec', detached)
        object.__setattr__(self, '_allowed', allowed)

    @staticmethod
    def from_message(
        message: Message, *, user_id: int, codec: CallbackRevision,
        allowed_values: tuple[int, ...] | None = None,
    ) -> 'InlineMenuBinding':
        """Capture an ordinary menu Message's reported address and explicit actor.

        The source must contain matching native chat/message IDs and a
        consistent reported chat type. Missing legacy Bale chat type remains
        unknown. Telegram requires a usable (positive-dated) ordinary message.
        Unlike the constructor's wildcard, no reported topic means that
        callbacks must also report no topic. No markup inspection, ownership,
        live menu existence, actor inference, authorization or I/O occurs.
        """
        if type(message) is not Message:
            raise TypeError('InlineMenuBinding requires a native Message.')
        try:
            raw, chat, bot = message.raw, message.chat, message._bot
            message_id = message.message_id
        except AttributeError:
            raise ValueError('InlineMenuBinding requires an initialized message.') from None
        if type(bot) is not Bot:
            raise TypeError('InlineMenuBinding requires a native Bot.')
        if (type(chat) is not Chat or type(raw) is not dict
                or any(type(key) is not str for key in raw)):
            raise ValueError('InlineMenuBinding requires a consistent reported message.')
        try:
            chat_id = chat.id
        except AttributeError:
            raise ValueError('InlineMenuBinding requires an initialized chat.') from None
        reported = raw.get('chat')
        if (type(reported) is not dict or any(type(key) is not str for key in reported)
                or type(reported.get('id')) is not int or type(chat_id) is not int
                or reported['id'] != chat_id or type(raw.get('message_id')) is not int
                or type(message_id) is not int or raw['message_id'] != message_id):
            raise ValueError('InlineMenuBinding requires a consistent reported address.')
        telegram, _ = _telegram_identity_raw(message, Message)
        try:
            valid_type, chat_type = _reported_chat_type(reported, chat, telegram=telegram)
        except AttributeError:
            raise ValueError('InlineMenuBinding requires an initialized chat.') from None
        if not valid_type:
            raise ValueError('InlineMenuBinding requires a consistent reported chat type.')
        if telegram:
            date = raw.get('date')
            if type(date) is not int or not 0 < date < 2**63:
                raise ValueError('InlineMenuBinding requires an accessible reported message.')
        handle = MessageHandle.from_message(message)
        return _ReceiptInlineMenuBinding(
            bot, chat_id=handle.chat_id, message_id=handle.message_id,
            thread_id=handle.thread_id, user_id=user_id, codec=codec,
            allowed_values=allowed_values, chat_type=chat_type,
        )

    def __getstate__(self) -> NoReturn:
        raise TypeError('InlineMenuBinding cannot be serialized.')

    def __setstate__(self, state: object) -> None:
        raise TypeError('InlineMenuBinding cannot restore serialized state.')

    def __reduce_ex__(self, protocol: object) -> NoReturn:
        raise TypeError('InlineMenuBinding cannot be serialized.')

    def decode(self, callback: CallbackQuery) -> InlineMenuResult:
        """Check callback shape, reported target, current actor, then revision."""
        # Preserve exact scope for the public unbound descriptor as well
        # as normal instance dispatch, without new legacy subclass lookups.
        if type(self) is _ReceiptInlineMenuBinding:
            chat_type: str | None = _RECEIPT_CHAT_TYPE_SLOT.__get__(self, _ReceiptInlineMenuBinding)
            return _decode_inline_menu(self, callback, receipt_bound=True, chat_type=chat_type)
        return _decode_inline_menu(self, callback)


@dataclass(frozen=True, slots=True, init=False, repr=False)
class _ReceiptInlineMenuBinding(InlineMenuBinding):
    """Exact receipt scope, separate from the legacy wildcard value type."""

    _chat_type: str | None = field(repr=False)

    def __init__(
        self, bot: Bot, *, chat_id: int, message_id: int, user_id: int,
        codec: CallbackRevision, thread_id: int | None,
        allowed_values: tuple[int, ...] | None, chat_type: str | None,
    ) -> None:
        InlineMenuBinding.__init__(
            self, bot, chat_id=chat_id, message_id=message_id, user_id=user_id,
            codec=codec, thread_id=thread_id, allowed_values=allowed_values,
        )
        object.__setattr__(self, '_chat_type', chat_type)

    def __repr__(self) -> str:
        return 'InlineMenuBinding()'

_RECEIPT_CHAT_TYPE_SLOT = _ReceiptInlineMenuBinding.__dict__['_chat_type']


def _decode_inline_menu(
    self: InlineMenuBinding, callback: CallbackQuery, *,
    receipt_bound: bool = False, chat_type: str | None = None,
) -> InlineMenuResult:
    data, reason = _correlate_inline_menu(self, callback, receipt_bound=receipt_bound, chat_type=chat_type)
    if reason is not None:
        return InlineMenuResult._create(None, reason)
    assert data is not None
    decoded = self._codec.decode(data)
    if decoded.reason is None and self._allowed is not None and decoded.value not in self._allowed:
        return InlineMenuResult._create(None, 'unknown_item')
    return InlineMenuResult._create(decoded.value, decoded.reason)


def _correlate_receipt_menu(binding: InlineMenuBinding, callback: CallbackQuery) -> tuple[str | None, _Reason | None]:
    """Share receipt-bound correlation without interpreting callback payloads."""
    if type(binding) is not _ReceiptInlineMenuBinding:
        raise TypeError('Receipt correlation requires a native receipt-bound menu.')
    chat_type: str | None = _RECEIPT_CHAT_TYPE_SLOT.__get__(binding, _ReceiptInlineMenuBinding)
    return _correlate_inline_menu(binding, callback, receipt_bound=True, chat_type=chat_type)


def _correlate_inline_menu(
    self: InlineMenuBinding, callback: CallbackQuery, *,
    receipt_bound: bool = False, chat_type: str | None = None,
) -> tuple[str | None, _Reason | None]:
    """The existing callback shape, reported target and explicit actor checks."""
    def rejected(reason: _Reason) -> tuple[None, _Reason]:
        return None, reason

    if type(callback) is not CallbackQuery:
        return rejected('malformed')
    try:
        raw, data, identifier, bot = callback.raw, callback.data, callback.id, callback._bot
    except AttributeError:
        return rejected('malformed')
    telegram, telegram_raw = _telegram_identity_raw(callback, CallbackQuery)
    if (type(raw) is not dict or (telegram and telegram_raw is None)
            or not _valid_id(identifier) or type(data) is not str
            or (receipt_bound and any(type(key) is not str for key in raw))):
        return rejected('malformed')
    try:
        _check_callback_data(data)
    except (TypeError, ValueError):
        return rejected('malformed')
    if ('id' in raw and (type(raw['id']) is not str or raw['id'] != identifier)) or (
        'data' in raw and (type(raw['data']) is not str or raw['data'] != data)
    ):
        return rejected('malformed')
    if bot is not self._bot:
        return rejected('wrong_target')
    # Telegram's strict callback attachment rejects inaccessible, inline/
    # ordinary ambiguity and private business/guest/ephemeral contexts.
    attached = callback.message if telegram else None
    if telegram and _context_message_coordinates(attached) is None:
        return rejected('wrong_target')
    reported = raw.get('message')
    if type(reported) is not dict:
        return rejected('wrong_target')
    if receipt_bound and any(type(key) is not str for key in reported):
        return rejected('wrong_target')
    chat = reported.get('chat')
    if (receipt_bound and type(chat) is dict
            and any(type(key) is not str for key in chat)):
        return rejected('wrong_target')
    if type(chat) is not dict or type(chat.get('id')) is not int or chat['id'] != self._chat or (
        type(reported.get('message_id')) is not int or reported['message_id'] != self._message
    ):
        return rejected('wrong_target')
    if not telegram:
        attached = Message._from_optional_dict(self._bot, reported)
    if type(attached) is not Message or type(attached.chat) is not Chat or (
        type(attached.message_id) is not int or attached.message_id != self._message
        or type(attached.chat.id) is not int or attached.chat.id != self._chat
    ):
        return rejected('wrong_target')
    topic = reported.get('message_thread_id')
    if topic is not None and (type(topic) is not int or not -(2**63) <= topic < 2**63):
        return rejected('wrong_target')
    if (self._thread is not None or receipt_bound) and topic != self._thread:
        return rejected('wrong_target')
    if receipt_bound:
        valid_type, kind = _reported_chat_type(chat, attached.chat, telegram=telegram)
        if not valid_type or (chat_type is not None and kind is not None
                              and kind != chat_type):
            return rejected('wrong_target')
    if telegram:
        actor_user = callback.sender
        if "sender_chat" in raw or actor_user is None or actor_user.id != self._user:
            return rejected('wrong_actor')
    else:
        actor = raw.get('from')
        if raw.get('sender_chat') is not None or type(actor) is not dict or (
            (receipt_bound and any(type(key) is not str for key in actor))
            or type(actor.get('id')) is not int or actor['id'] != self._user
        ):
            return rejected('wrong_actor')
    return data, None
