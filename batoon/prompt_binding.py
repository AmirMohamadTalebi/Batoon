"""Local typed reply matching for a caller-owned active prompt."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Generic, Literal, NoReturn, TypeVar, cast

from .client import Bot
from .form_schema import _copy_rule, _MAX_CONFIG_BYTES
from .forms import FormField, FormReason
from .models import Chat, Message, _context_message_coordinates, _ordinary_telegram_context, _telegram_identity_raw

_T = TypeVar('_T', int, str)
_Reason = Literal['wrong_target', 'wrong_actor', 'invalid_input']


def _address(value: object) -> int:
    if type(value) is not int:
        raise TypeError('Prompt binding IDs must be plain integers.')
    if not -(2**63) <= value < 2**63:
        raise ValueError('Prompt binding IDs must fit signed 64-bit integers.')
    return value


def _reported_target(raw: object, chat_id: int, message_id: int) -> bool:
    if type(raw) is not dict:
        return False
    chat = raw.get('chat')
    return (type(chat) is dict and type(chat.get('id')) is int and chat['id'] == chat_id
            and type(raw.get('message_id')) is int and raw['message_id'] == message_id)


def _topic_matches(topic: object, expected: int | None) -> bool:
    if topic is None:
        return expected is None
    if type(topic) is not int or not -(2**63) <= topic < 2**63:
        return False
    return expected is None or topic == expected


@dataclass(frozen=True, slots=True, init=False)
class PromptResult(Generic[_T]):
    """One typed reply outcome, with no raw input or value in repr."""

    value: _T | None = field(repr=False)
    reason: _Reason | None
    field_reason: FormReason | None

    def __init__(self) -> None:
        raise TypeError('Use PromptBinding.decode() to obtain a result.')

    def __setstate__(self, state: object) -> None:
        raise TypeError('PromptResult cannot restore serialized state.')

    @classmethod
    def _create(cls, value: _T | None, reason: _Reason | None,
                field_reason: FormReason | None = None) -> PromptResult[_T]:
        result = object.__new__(cls)
        object.__setattr__(result, 'value', value)
        object.__setattr__(result, 'reason', reason)
        object.__setattr__(result, 'field_reason', field_reason)
        return result

    @property
    def ok(self) -> bool:
        return self.reason is None


@dataclass(frozen=True, slots=True, init=False)
class PromptBinding(Generic[_T]):
    """Match one reported reply to a caller-specified prompt and parse its text.

    A supplied topic must match both messages. None imposes no topic
    constraint, not proof of an unthreaded conversation. The caller chooses
    the expected actor and must independently authorize and guard state changes.
    No proof of identity, freshness, replay prevention or network action.
    """

    _bot: Bot = field(repr=False)
    _chat: int = field(repr=False)
    _prompt: int = field(repr=False)
    _user: int = field(repr=False)
    _thread: int | None = field(repr=False)
    _field: FormField[_T] = field(repr=False)

    def __init__(
        self, bot: Bot, *, chat_id: int, prompt_id: int, user_id: int,
        field: FormField[_T], thread_id: int | None = None,
    ) -> None:
        if hasattr(self, '_bot'):
            raise TypeError('PromptBinding cannot be initialized more than once.')
        if type(bot) is not Bot:
            raise TypeError('PromptBinding requires a native Bot.')
        chat, prompt, user = _address(chat_id), _address(prompt_id), _address(user_id)
        thread = None if thread_id is None else _address(thread_id)
        detached, _ = _copy_rule(field, budget=_MAX_CONFIG_BYTES)
        object.__setattr__(self, '_bot', bot)
        object.__setattr__(self, '_chat', chat)
        object.__setattr__(self, '_prompt', prompt)
        object.__setattr__(self, '_user', user)
        object.__setattr__(self, '_thread', thread)
        # The native rule-copy factory preserves the configured value type.
        object.__setattr__(self, '_field', cast(FormField[_T], detached))

    def __getstate__(self) -> NoReturn:
        raise TypeError('PromptBinding cannot be serialized.')

    def __setstate__(self, state: object) -> None:
        raise TypeError('PromptBinding cannot restore serialized state.')

    def __reduce_ex__(self, protocol: object) -> NoReturn:
        raise TypeError('PromptBinding cannot be serialized.')

    def decode(self, message: Message) -> PromptResult[_T]:
        """Check reported target, current actor, then the explicit text rule."""
        def rejected(reason: _Reason, field_reason: FormReason | None = None) -> PromptResult[_T]:
            return PromptResult[_T]._create(None, reason, field_reason)

        if type(message) is not Message:
            return rejected('wrong_target')
        try:
            raw, chat, mid, bot = message.raw, message.chat, message.message_id, message._bot
        except AttributeError:
            return rejected('wrong_target')
        telegram, telegram_raw = _telegram_identity_raw(message, Message)
        if telegram and (telegram_raw is None or _context_message_coordinates(message) is None):
            return rejected('wrong_target')
        if (bot is not self._bot or type(chat) is not Chat or type(chat.id) is not int or chat.id != self._chat
                or type(mid) is not int or not -(2**63) <= mid < 2**63
                or not Message._ordinary_context(message)
                or not _reported_target(raw, self._chat, mid)):
            return rejected('wrong_target')
        reported = raw.get('reply_to_message')
        if telegram and not _ordinary_telegram_context(bot, reported):
            return rejected('wrong_target')
        if not _reported_target(reported, self._chat, self._prompt):
            return rejected('wrong_target')
        attached = message.reply_to_message if telegram else Message._from_optional_dict(self._bot, reported)
        if (type(attached) is not Message or not Message._ordinary_context(attached) or type(attached.chat) is not Chat
                or type(attached.chat.id) is not int or attached.chat.id != self._chat
                or type(attached.message_id) is not int or attached.message_id != self._prompt):
            return rejected('wrong_target')
        if telegram and _context_message_coordinates(attached) is None:
            return rejected('wrong_target')
        if not (_topic_matches(raw.get('message_thread_id'), self._thread)
                and _topic_matches(attached.raw.get('message_thread_id'), self._thread)):
            return rejected('wrong_target')
        if telegram:
            actor_user = message.sender
            if actor_user is None or actor_user.id != self._user:
                return rejected('wrong_actor')
        else:
            actor = raw.get('from')
            if (raw.get('sender_chat') is not None or type(actor) is not dict
                    or type(actor.get('id')) is not int or actor['id'] != self._user):
                return rejected('wrong_actor')
        text = message.text
        if 'text' in raw:
            reported_text = raw['text']
            if not ((reported_text is None and text is None)
                    or (type(reported_text) is str and type(text) is str and reported_text == text)):
                return rejected('invalid_input')
        result = self._field.parse(text)
        if not result.ok:
            return rejected('invalid_input', result.reason)
        return PromptResult[_T]._create(result.value, None)
