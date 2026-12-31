"""Local typed reply matching for a caller-owned active prompt."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Generic, Literal, NoReturn, TypeVar, cast

from .client import Bot
from .form_schema import _copy_rule, _MAX_CONFIG_BYTES
from .forms import FormField, FormReason
from .message_handle import MessageHandle
from .models import Chat, Message, _context_message_coordinates, _ordinary_telegram_context, _telegram_identity_raw

_T = TypeVar('_T', int, str)
_Reason = Literal['wrong_target', 'wrong_actor', 'invalid_input']


# Explicit other primary content cannot be a plain-text reply. Ordinary
# message metadata (including forwarding, entities and reply markup) is
# deliberately not included. Unknown keys are not rejected.
_PROMPT_TEXT_CONFLICT_FIELDS = frozenset((
    'caption', 'caption_entities', 'photo', 'animation', 'audio', 'document',
    'sticker', 'video', 'voice', 'rich_message', 'rich_texts', 'contact', 'location',
    'new_chat_members', 'left_chat_member', 'invoice', 'successful_payment',
    'web_app_data', 'forum_topic_created',
))
_TELEGRAM_PROMPT_TEXT_CONFLICT_FIELDS = frozenset((
    'live_photo', 'paid_media', 'story', 'video_note', 'widget', 'checklist',
    'dice', 'game', 'poll', 'venue', 'chat_owner_left', 'chat_owner_changed',
    'new_chat_title', 'new_chat_photo', 'delete_chat_photo', 'group_chat_created',
    'supergroup_chat_created', 'channel_chat_created', 'message_auto_delete_timer_changed',
    'migrate_to_chat_id', 'migrate_from_chat_id', 'pinned_message', 'refunded_payment',
    'users_shared', 'chat_shared', 'gift', 'unique_gift', 'gift_upgrade_sent',
    'connected_website', 'write_access_allowed', 'passport_data',
    'proximity_alert_triggered', 'boost_added', 'chat_background_set',
    'checklist_tasks_done', 'checklist_tasks_added', 'community_chat_added',
    'community_chat_joined', 'community_chat_removed', 'direct_message_price_changed',
    'forum_topic_edited', 'forum_topic_closed', 'forum_topic_reopened',
    'general_forum_topic_hidden', 'general_forum_topic_unhidden', 'giveaway_created',
    'giveaway', 'giveaway_winners', 'giveaway_completed', 'managed_bot_created',
    'paid_message_price_changed', 'paid_messages_waived', 'poll_option_added',
    'poll_option_deleted', 'suggested_post_approved', 'suggested_post_approval_failed',
    'suggested_post_declined', 'suggested_post_paid', 'suggested_post_refunded',
    'ton_wallet_transfer', 'video_chat_scheduled', 'video_chat_started',
    'video_chat_ended', 'video_chat_participants_invited',
))


def _address(value: object) -> int:
    if type(value) is not int:
        raise TypeError('Prompt binding IDs must be plain integers.')
    if not -(2**63) <= value < 2**63:
        raise ValueError('Prompt binding IDs must fit signed 64-bit integers.')
    return value


def _reported_target(raw: object, chat_id: int, message_id: int) -> bool:
    if type(raw) is not dict or any(type(key) is not str for key in raw):
        return False
    chat = raw.get('chat')
    return (type(chat) is dict and all(type(key) is str for key in chat)
            and type(chat.get('id')) is int and chat['id'] == chat_id
            and type(raw.get('message_id')) is int and raw['message_id'] == message_id)


def _reported_chat_type(raw: dict[str, Any], chat: Chat, *, telegram: bool) -> tuple[bool, str | None]:
    """Compare explicit reported chat types, preserving missing legacy Bale metadata."""
    reported = raw['chat']  # _reported_target established the exact mapping.
    if 'type' not in reported:
        # A missing type is legacy Bale metadata, not evidence of a match.
        # Do not let an independently altered typed chat invent a type.
        return not telegram and chat.type is None, None
    kind = reported['type']
    allowed = ('private', 'group', 'supergroup', 'channel') if telegram else ('private', 'group', 'channel')
    if (type(kind) is not str or kind not in allowed
            or type(chat.type) is not str or chat.type != kind):
        return False, None
    return True, kind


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

    Explicit reported chat types must be valid and consistent; omitted
    legacy Bale type metadata remains unknown. A supplied topic must match
    both messages. None imposes no topic constraint, not proof of an
    unthreaded conversation. The caller chooses
    the expected actor and must independently authorize and guard state changes.
    No proof of identity, freshness, replay prevention or network action.
    """

    _bot: Bot = field(repr=False)
    _chat: int = field(repr=False)
    _prompt: int = field(repr=False)
    _user: int = field(repr=False)
    _thread: int | None = field(repr=False)
    _field: FormField[_T] = field(repr=False)
    _match_unthreaded: bool = field(repr=False)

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
        object.__setattr__(self, '_match_unthreaded', False)
        # The native rule-copy factory preserves the configured value type.
        object.__setattr__(self, '_field', cast(FormField[_T], detached))

    @classmethod
    def from_message(
        cls, prompt: Message, *, user_id: int, field: FormField[_T],
    ) -> PromptBinding[_T]:
        """Bind to an existing typed prompt and the caller's explicit actor and rule.

        Capture the prompt's own Bot and reported chat/message IDs and topic.
        With no reported topic, this factory requires that both reply sides
        have no topic, unlike the constructor's optional wildcard. No send,
        identity inference, authorization, or state changes occur.
        """
        if type(prompt) is not Message:
            raise TypeError('PromptBinding requires a native Message.')
        try:
            handle = MessageHandle.from_message(prompt)
            raw, chat = prompt.raw, prompt.chat
        except AttributeError:
            raise ValueError('PromptBinding requires an initialized prompt.') from None
        if (type(chat) is not Chat
                or not _reported_target(raw, handle.chat_id, handle.message_id)
                or not Message._ordinary_context(prompt)):
            raise ValueError('PromptBinding requires a consistent reported prompt.')
        valid_type, _ = _reported_chat_type(raw, chat, telegram=_telegram_identity_raw(prompt, Message)[0])
        if not valid_type:
            raise ValueError('PromptBinding requires a consistent reported chat type.')
        result = cls(
            handle._bot, chat_id=handle.chat_id, prompt_id=handle.message_id,
            thread_id=handle.thread_id, user_id=user_id, field=field,
        )
        object.__setattr__(result, '_match_unthreaded', handle.thread_id is None)
        return result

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
        if type(reported) is not dict or not _reported_target(reported, self._chat, self._prompt):
            return rejected('wrong_target')
        attached = message.reply_to_message if telegram else Message._from_optional_dict(self._bot, reported)
        if (type(attached) is not Message or not Message._ordinary_context(attached) or type(attached.chat) is not Chat
                or type(attached.chat.id) is not int or attached.chat.id != self._chat
                or type(attached.message_id) is not int or attached.message_id != self._prompt):
            return rejected('wrong_target')
        if telegram and _context_message_coordinates(attached) is None:
            return rejected('wrong_target')
        current_valid, current_type = _reported_chat_type(raw, chat, telegram=telegram)
        original_valid, original_type = _reported_chat_type(reported, attached.chat, telegram=telegram)
        if (not current_valid or not original_valid
                or (current_type is not None and original_type is not None and current_type != original_type)):
            return rejected('wrong_target')
        current_thread = raw.get('message_thread_id')
        original_thread = attached.raw.get('message_thread_id')
        if self._match_unthreaded and (current_thread is not None or original_thread is not None):
            return rejected('wrong_target')
        if not (_topic_matches(current_thread, self._thread) and _topic_matches(original_thread, self._thread)):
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
        elif text is not None:
            # The typed value cannot invent text absent from the reported message.
            return rejected('invalid_input')
        if type(text) is str and (
            not _PROMPT_TEXT_CONFLICT_FIELDS.isdisjoint(raw)
            or (telegram and not _TELEGRAM_PROMPT_TEXT_CONFLICT_FIELDS.isdisjoint(raw))
        ):
            return rejected('invalid_input')
        result = self._field.parse(text)
        if not result.ok:
            return rejected('invalid_input', result.reason)
        return PromptResult[_T]._create(result.value, None)
