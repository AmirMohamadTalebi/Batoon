"""Explicit saved-message operations without fabricating an incoming message."""
from __future__ import annotations

from collections.abc import Sequence
from dataclasses import FrozenInstanceError
from enum import Enum
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal, Self, NoReturn

from .album import AlbumPhoto, AlbumVideo, AlbumDocument, AlbumAudio
from .client import (Bot, ChatAction, ResponseError, _BALE_CHAT_ACTIONS, _CHAT_ACTIONS,
                     _check_file_reference, _check_sent_topic, _single_transfer_options,
                     _snapshot_media_group, _transfer_topic_params)
from .keyboard import InlineKeyboard, ReplyKeyboardMarkup, ReplyKeyboardRemove
from .models import (
    Chat, Message, _SendMarkup, _bound_telegram_raw, _checked_telegram_chat_id,
    _checked_telegram_message_id, _checked_telegram_topic, _edit_bound_target,
    _ordinary_telegram_context, _reported_receipt_identity_conflicts, _validate_wire_text,
)
from .state import _JSONValue

if TYPE_CHECKING:
    from .text_send_batch import TextSendBatch


class _HandleMarkupDefault(Enum):
    OMIT = "omit"


def _address_id(value: object) -> int:
    if type(value) is not int:
        raise TypeError("Message handle IDs must be integers.")
    if not -(2 ** 63) <= value < 2 ** 63:
        raise ValueError("Message handle IDs must fit signed 64-bit integers.")
    return value


def _snapshot_platform(bot: Bot) -> Literal["bale", "telegram"]:
    """Read only the native instance's stored platform, not custom descriptors."""
    if not issubclass(type(bot), Bot):
        raise TypeError("MessageHandle requires a Bot.")
    # Use the known base instance-dictionary descriptor directly; a subclass
    # can override _platform, __dict__, or __getattribute__. None is not a
    # valid provider. Older subclasses without the stored field remain Bale.
    storage = Bot.__dict__["__dict__"].__get__(bot, Bot)
    for key, value in dict.items(storage):
        if type(key) is str and key == "_platform":
            if type(value) is str:
                if value == "bale":
                    return "bale"
                if value == "telegram":
                    return "telegram"
            raise ValueError("Invalid Bot platform for message handle snapshot.")
    return "bale"


class MessageHandle:
    """Explicit local address for editing or removing a saved message.

    The address is not proof of existence, ownership, permissions or
    freshness. Store only its primitive IDs and explicitly bind a Bot again.
    """

    __slots__ = ("_bot", "chat_id", "message_id", "thread_id")
    _bot: Bot
    chat_id: int
    message_id: int
    thread_id: int | None

    def __setattr__(self, name: str, value: object) -> None:
        raise FrozenInstanceError("MessageHandle is immutable.")

    def __delattr__(self, name: str) -> None:
        raise FrozenInstanceError("MessageHandle is immutable.")

    def __repr__(self) -> str:
        return "MessageHandle()"

    def __init__(
        self, bot: Bot, *, chat_id: int, message_id: int, thread_id: int | None = None,
    ) -> None:
        if hasattr(self, "_bot"):
            raise TypeError("MessageHandle cannot be initialized more than once.")
        if not issubclass(type(bot), Bot):
            raise TypeError("MessageHandle requires a Bot.")
        chat = _address_id(chat_id)
        message = _address_id(message_id)
        telegram = _snapshot_platform(bot) == "telegram"
        if telegram:
            if message <= 0:
                raise ValueError("Telegram message handles require a positive message ID.")
            if chat == 0 or abs(chat) >= 2**52:
                raise ValueError("Telegram message handles require a nonzero chat ID within range.")
        topic = None if thread_id is None else _address_id(thread_id)
        if topic is not None and topic <= 0 and telegram:
            raise ValueError("Telegram message handles require a positive topic ID.")
        object.__setattr__(self, "_bot", bot)
        object.__setattr__(self, "chat_id", chat)
        object.__setattr__(self, "message_id", message)
        object.__setattr__(self, "thread_id", topic)

    @classmethod
    def from_message(cls, message: Message) -> Self:
        """Capture a typed message's address using its own Bot, without I/O."""
        if not issubclass(type(message), Message):
            raise TypeError("MessageHandle requires a typed Message.")
        bot = Message.__dict__["_bot"].__get__(message, Message)
        telegram_raw = _bound_telegram_raw(message)
        if telegram_raw is not None:
            # Native provider and ordinary metadata are checked once, before
            # reading all three coordinates in their original validation order.
            chat_id = _checked_telegram_chat_id(message, telegram_raw)
            message_id = _checked_telegram_message_id(message, telegram_raw)
            topic = _checked_telegram_topic(telegram_raw)
            return cls(bot, chat_id=chat_id, message_id=message_id, thread_id=topic)
        # The ordinary context helper intentionally permits structural adapters;
        # the handle still requires a genuine Bot before legacy address checks.
        _snapshot_platform(bot)
        if not issubclass(type(message.chat), Chat):
            raise TypeError("MessageHandle requires a typed Message.")
        chat_id = _address_id(message.chat.id)
        message_id = _address_id(message.message_id)
        raw = message.raw
        if type(raw) is not dict:
            raise TypeError("MessageHandle requires plain message data.")
        if "message_id" in raw and _address_id(raw["message_id"]) != message_id:
            raise ValueError("MessageHandle has inconsistent message identity.")
        if "chat" in raw:
            chat = raw["chat"]
            if type(chat) is not dict:
                raise TypeError("MessageHandle requires plain chat data.")
            if "id" in chat and _address_id(chat["id"]) != chat_id:
                raise ValueError("MessageHandle has inconsistent chat identity.")
        telegram, topic = Message._telegram_bound_topic(message)
        if not telegram:
            topic = raw.get("message_thread_id")
        return cls(message._bot, chat_id=chat_id, message_id=message_id, thread_id=topic)

    def to_dict(self) -> dict[str, _JSONValue]:
        """Return a provider-bound address without the Bot or message content.

        Bale retains the original v1 shape; Telegram uses v2 with a platform
        discriminator. This does not identify a bot account within a platform.
        """
        record: dict[str, _JSONValue] = {
            "schema_version": 1, "chat_id": self.chat_id,
            "message_id": self.message_id, "thread_id": self.thread_id,
        }
        if _snapshot_platform(self._bot) == "telegram":
            record["schema_version"] = 2
            record["platform"] = "telegram"
        return record

    @classmethod
    def from_dict(cls, bot: Bot, payload: object) -> Self:
        """Restore an explicit address using the caller's Bot; no I/O."""
        fields = {"schema_version", "chat_id", "message_id", "thread_id"}
        if type(payload) is not dict:
            raise TypeError("Message handle snapshot must be a plain dictionary.")
        v2_fields = fields | {"platform"}
        if len(payload) not in (len(fields), len(v2_fields)):
            raise ValueError("Invalid message handle snapshot fields.")
        record: dict[str, object] = {}
        for key, value in payload.items():
            if type(key) is not str or len(key) > 32 or key not in v2_fields:
                raise ValueError("Invalid message handle snapshot fields.")
            record[key] = value
        if not fields <= record.keys():
            raise ValueError("Invalid message handle snapshot fields.")
        version = record["schema_version"]
        if type(version) is not int:
            raise TypeError("Message handle snapshot version must be an integer.")
        platform: Literal["bale", "telegram"]
        if version == 1:
            if record.keys() != fields:
                raise ValueError("Invalid message handle snapshot fields.")
            platform = "bale"
        elif version == 2:
            if record.keys() != v2_fields:
                raise ValueError("Invalid message handle snapshot fields.")
            saved_platform = record["platform"]
            if type(saved_platform) is not str or saved_platform != "telegram":
                raise ValueError("Invalid message handle snapshot platform.")
            platform = "telegram"
        else:
            raise ValueError("Unsupported message handle snapshot version.")
        if _snapshot_platform(bot) != platform:
            raise ValueError("Message handle snapshot belongs to a different bot platform.")
        chat = _address_id(record["chat_id"])
        message = _address_id(record["message_id"])
        raw_thread = record["thread_id"]
        thread = None if raw_thread is None else _address_id(raw_thread)
        return cls(bot, chat_id=chat, message_id=message, thread_id=thread)

    async def edit_text(
        self, text: str, *,
        reply_markup: InlineKeyboard | dict[str, Any] | None | _HandleMarkupDefault = _HandleMarkupDefault.OMIT,
        **params: Any,
    ) -> dict[str, Any] | bool:
        """Edit text; omit markup unless explicitly supplied, with no local cache."""
        _validate_wire_text(text, "text")
        if reply_markup is not _HandleMarkupDefault.OMIT:
            params["reply_markup"] = Message._encode_edit_markup(reply_markup)
        return await self._edit("editMessageText", text=text, **params)

    async def edit_caption(
        self, caption: str, *,
        reply_markup: InlineKeyboard | dict[str, Any] | None | _HandleMarkupDefault = _HandleMarkupDefault.OMIT,
        **params: Any,
    ) -> dict[str, Any] | bool:
        """Edit a caption; omit markup unless explicitly supplied."""
        _validate_wire_text(caption, "caption")
        if reply_markup is not _HandleMarkupDefault.OMIT:
            params["reply_markup"] = Message._encode_edit_markup(reply_markup)
        return await self._edit("editMessageCaption", caption=caption, **params)

    async def edit_reply_markup(self, reply_markup: InlineKeyboard | dict[str, Any] | None) -> dict[str, Any] | bool:
        """Change or clear markup; None explicitly sends an empty inline keyboard."""
        return await self._edit("editMessageReplyMarkup", reply_markup=Message._encode_edit_markup(reply_markup))

    async def _edit(self, method: str, **params: Any) -> dict[str, Any] | bool:
        if params.keys() & {"chat_id", "message_id", "inline_message_id", "message_thread_id"}:
            raise TypeError("MessageHandle edit helpers cannot override the bound message target.")
        return await _edit_bound_target(self._bot, method, self.chat_id, self.message_id, self.thread_id, params)

    async def delete(self) -> bool:
        return await self._bot.delete_message(self.chat_id, self.message_id)

    async def pin(self) -> bool:
        return await self._bot.pin_chat_message(self.chat_id, self.message_id)

    async def unpin(self) -> bool:
        return await self._bot.unpin_chat_message(self.chat_id, self.message_id)

    async def send_chat_action(self, action: ChatAction) -> bool:
        """Send one transient status indicator to the saved chat or Telegram topic.

        The saved message ID is not sent. No repeated indicators are scheduled,
        and a reported success does not guarantee that a client displays one.
        """
        if not isinstance(action, str):
            raise TypeError("action must be a string.")
        telegram = _snapshot_platform(self._bot) == "telegram"
        if action not in (_CHAT_ACTIONS if telegram else _BALE_CHAT_ACTIONS):
            raise ValueError("Unsupported chat action.")
        if self.thread_id is not None:
            if not telegram:
                raise ValueError("Saved chat actions cannot target a Bale topic.")
            return await self._bot.send_chat_action(
                self.chat_id, action, message_thread_id=self.thread_id,
            )
        return await self._bot.send_chat_action(self.chat_id, action)

    async def typing(self) -> bool:
        """Send a one-shot typing indicator before a deferred reply."""
        return await self.send_chat_action("typing")

    async def forward_to(
        self, chat_id: int | str, *, message_thread_id: int | None = None,
        disable_notification: bool | None = None, protect_content: bool | None = None,
    ) -> Message:
        """Forward the saved source, optionally to an explicit Telegram destination topic."""
        return await self._bot.forward_message(
            chat_id, self.chat_id, self.message_id,
            **_single_transfer_options(self._bot, message_thread_id, disable_notification, protect_content),
        )

    async def copy_to(
        self, chat_id: int | str, *, message_thread_id: int | None = None,
        disable_notification: bool | None = None, protect_content: bool | None = None,
    ) -> int:
        """Copy the saved source and return the reported message ID."""
        return await self._bot.copy_message(
            chat_id, self.chat_id, self.message_id,
            **_single_transfer_options(self._bot, message_thread_id, disable_notification, protect_content),
        )

    async def reply_text(self, text: str, *, reply_markup: _SendMarkup | None = None) -> Message:
        """Explicitly send text using the saved chat, topic and reply message ID."""
        _validate_wire_text(text, "text")
        if not str.strip(text):
            raise ValueError("text must not be empty or whitespace only.")
        params: dict[str, Any] = {"reply_to_message_id": self.message_id}
        if self.thread_id is not None:
            params["message_thread_id"] = self.thread_id
        if reply_markup is not None:
            if not isinstance(reply_markup, (InlineKeyboard, ReplyKeyboardMarkup, ReplyKeyboardRemove, dict)):
                raise TypeError("reply_markup must be a supported keyboard or dictionary.")
            params["reply_markup"] = reply_markup
        sent = await self._bot.send_text(self.chat_id, text, **params)
        return MessageHandle._validate_reply_receipt(self, sent, "sendMessage")

    def _structured_reply_options(
        self, reply_markup: _SendMarkup | None, *, operation: str,
    ) -> dict[str, Any]:
        if self.thread_id is not None and _snapshot_platform(self._bot) != "telegram":
            raise ValueError("Saved structured replies cannot target a Bale topic.")
        params: dict[str, Any] = {
            "reply_to_message_id": self.message_id,
            **_transfer_topic_params(self._bot, self.thread_id, operation=operation),
        }
        if reply_markup is not None:
            if not isinstance(reply_markup, (InlineKeyboard, ReplyKeyboardMarkup, ReplyKeyboardRemove, dict)):
                raise TypeError("reply_markup must be a supported keyboard or dictionary.")
            params["reply_markup"] = reply_markup
        return params

    async def reply_contact(
        self, phone_number: str | int, first_name: str, *, last_name: str | None = None,
        reply_markup: _SendMarkup | None = None,
    ) -> Message:
        """Send an explicitly supplied contact card as a reply to the saved message.

        The contact is caller-supplied; this does not infer phone numbers or
        identity from the saved message or perform contact lookup.
        """
        params = self._structured_reply_options(reply_markup, operation="sending a contact")
        if last_name is not None:
            params["last_name"] = last_name
        sent = await self._bot.send_contact(self.chat_id, phone_number, first_name, **params)
        return MessageHandle._validate_reply_receipt(self, sent, "sendContact")

    async def reply_location(
        self, latitude: float, longitude: float, *, horizontal_accuracy: float | None = None,
        reply_markup: _SendMarkup | None = None,
    ) -> Message:
        """Reply to the saved message with one explicitly supplied static map point.

        No location lookup, tracking, live location or repeated send occurs.
        """
        params = self._structured_reply_options(reply_markup, operation="sending a location")
        if horizontal_accuracy is not None:
            params["horizontal_accuracy"] = horizontal_accuracy
        sent = await self._bot.send_location(self.chat_id, latitude, longitude, **params)
        return MessageHandle._validate_reply_receipt(self, sent, "sendLocation")

    def prepare_reply_text_batch(
        self, text: str, *, max_chars: int, max_utf8_bytes: int | None = None,
        max_utf16_units: int | None = None,
        final_inline_keyboard: InlineKeyboard | None = None,
    ) -> TextSendBatch:
        """Split a saved-message reply locally for a later explicit batch send.

        Every part quotes the same saved message in its stored chat and topic.
        An optional native final_inline_keyboard is snapshotted now and sent
        only with the last planned part. This does not send, check the remote
        message, or add automatic retries.
        """
        from .text_send_batch import TextSendBatch

        return TextSendBatch.from_text(
            self._bot, chat_id=self.chat_id, text=text, max_chars=max_chars,
            max_utf8_bytes=max_utf8_bytes, max_utf16_units=max_utf16_units,
            thread_id=self.thread_id, reply_to_message_id=self.message_id,
            final_inline_keyboard=final_inline_keyboard,
        )

    def prepare_reply_text_blocks(
        self, blocks: list[str] | tuple[str, ...], *, max_chars: int,
        separator: str = "\n\n", max_utf8_bytes: int | None = None,
        max_utf16_units: int | None = None, prefix: str = "", suffix: str = "",
        final_inline_keyboard: InlineKeyboard | None = None,
    ) -> TextSendBatch:
        """Prepare a saved-message reply from complete developer-owned text blocks.

        Pack consecutive whole blocks with pack_text_blocks() under the
        explicit budgets; never split a block to make it fit. Separators
        appear within packed parts, not between separately sent messages.
        Literal prefix/suffix surround every part and count against its budgets.
        The native batch requires 1..64 parts; an empty, invalid, unfit or
        over-cap plan raises rather than clipping or splitting records.

        Every part quotes the same saved message in its stored chat and
        topic. Any native final_inline_keyboard is detached by the existing
        batch constructor and reserved for the last planned part only.
        Inspect preview() and explicitly choose whether to send. No send,
        remote lookup, authorization or automatic retry occurs here.
        """
        from .text_block_packing import pack_text_blocks
        from .text_send_batch import TextSendBatch

        parts = pack_text_blocks(
            blocks, max_chars=max_chars, separator=separator,
            max_utf8_bytes=max_utf8_bytes, max_utf16_units=max_utf16_units,
            prefix=prefix, suffix=suffix,
        )
        return TextSendBatch(
            self._bot, chat_id=self.chat_id, texts=parts,
            thread_id=self.thread_id, reply_to_message_id=self.message_id,
            final_inline_keyboard=final_inline_keyboard,
        )

    async def reply_media(
        self, kind: Literal["photo", "video", "document"], media: Path | str, *,
        caption: str | None = None, reply_markup: _SendMarkup | None = None,
    ) -> Message:
        """Reply to the saved message with a photo, video, or document."""
        if type(kind) is not str:
            raise TypeError("Saved reply media kind must be a plain string.")
        if kind not in ("photo", "video", "document"):
            raise ValueError("Saved reply media kind must be photo, video, or document.")
        if not isinstance(media, (Path, str)):
            raise TypeError("Media must be a pathlib.Path or a string.")
        params: dict[str, Any] = {"reply_to_message_id": self.message_id}
        if self.thread_id is not None:
            params["message_thread_id"] = self.thread_id
        if caption is not None:
            _validate_wire_text(caption, "caption")
            params["caption"] = caption
        if reply_markup is not None:
            if not isinstance(reply_markup, (InlineKeyboard, ReplyKeyboardMarkup, ReplyKeyboardRemove, dict)):
                raise TypeError("reply_markup must be a supported keyboard or dictionary.")
            params["reply_markup"] = reply_markup
        if type(media) is str:
            _check_file_reference(media, kind)
        if kind == "photo":
            sent = await self._bot.send_photo(self.chat_id, media, **params)
            method = "sendPhoto"
        elif kind == "video":
            sent = await self._bot.send_video(self.chat_id, media, **params)
            method = "sendVideo"
        else:
            sent = await self._bot.send_document(self.chat_id, media, **params)
            method = "sendDocument"
        return MessageHandle._validate_reply_receipt(self, sent, method)

    async def reply_audio(
        self, audio: Path | str, *, caption: str | None = None, reply_markup: _SendMarkup | None = None,
    ) -> Message:
        """Explicitly send audio to the saved chat/topic, quoting the saved message."""
        return await MessageHandle._reply_documented_media(
            self, "audio", audio, caption=caption, reply_markup=reply_markup,
        )

    async def reply_voice(
        self, voice: Path | str, *, caption: str | None = None, reply_markup: _SendMarkup | None = None,
    ) -> Message:
        """Explicitly send a voice message quoting the saved message."""
        return await MessageHandle._reply_documented_media(
            self, "voice", voice, caption=caption, reply_markup=reply_markup,
        )

    async def reply_animation(
        self, animation: Path | str, *, reply_markup: _SendMarkup | None = None,
    ) -> Message:
        """Explicitly send an animation quoting the saved message."""
        return await MessageHandle._reply_documented_media(
            self, "animation", animation, caption=None, reply_markup=reply_markup,
        )

    async def _reply_documented_media(
        self, kind: Literal["audio", "voice", "animation"], media: Path | str, *,
        caption: str | None, reply_markup: _SendMarkup | None,
    ) -> Message:
        # Match the existing saved-media preflight. Provider-specific
        # constraints and upload handling remain in the native send methods.
        if not isinstance(media, (Path, str)):
            raise TypeError("Media must be a pathlib.Path or a string.")
        params: dict[str, Any] = {"reply_to_message_id": self.message_id}
        if self.thread_id is not None:
            params["message_thread_id"] = self.thread_id
        if caption is not None:
            _validate_wire_text(caption, "caption")
            params["caption"] = caption
        if reply_markup is not None:
            if not isinstance(reply_markup, (InlineKeyboard, ReplyKeyboardMarkup, ReplyKeyboardRemove, dict)):
                raise TypeError("reply_markup must be a supported keyboard or dictionary.")
            params["reply_markup"] = reply_markup
        if type(media) is str:
            _check_file_reference(media, kind)
        if kind == "audio":
            sent = await self._bot.send_audio(self.chat_id, media, **params)
            method = "sendAudio"
        elif kind == "voice":
            sent = await self._bot.send_voice(self.chat_id, media, **params)
            method = "sendVoice"
        else:
            sent = await self._bot.send_animation(self.chat_id, media, **params)
            method = "sendAnimation"
        return MessageHandle._validate_reply_receipt(self, sent, method)

    async def reply_media_group(self, media: Sequence[AlbumPhoto | AlbumVideo | AlbumDocument | AlbumAudio]) -> list[Message]:
        """Reply to a saved message, including a supported Telegram destination topic."""
        if self.thread_id is not None and _snapshot_platform(self._bot) != "telegram":
            raise ValueError("Saved album replies do not support a configured topic.")
        items = _snapshot_media_group(self._bot, media)
        if not items:
            raise ValueError("Add at least one photo or video to the album.")
        sent = await self._bot.send_media_group(
            self.chat_id, items, reply_to_message_id=self.message_id,
            **_transfer_topic_params(self._bot, self.thread_id, operation="sending a media group"),
        )
        if type(sent) is not list or len(sent) != len(items):
            raise ResponseError("sendMediaGroup returned an unexpected message list.")
        message_ids: set[int] = set()
        for item in sent:
            receipt = MessageHandle._validate_reply_receipt(self, item, "sendMediaGroup")
            if type(receipt.raw) is not dict or receipt._bot is not self._bot:
                raise ResponseError("sendMediaGroup returned an invalid saved-album receipt.")
            if receipt.message_id in message_ids:
                raise ResponseError("sendMediaGroup returned duplicate message IDs.")
            message_ids.add(receipt.message_id)
        return sent

    def _validate_reply_receipt(self, sent: Message, method: str) -> Message:
        if not issubclass(type(sent), Message) or type(sent.message_id) is not int:
            raise ResponseError(f"{method} did not return a valid message ID.")
        if not issubclass(type(sent.chat), Chat) or type(sent.chat.id) is not int or sent.chat.id != self.chat_id:
            raise ResponseError(f"{method} did not return a message from the requested destination.")
        if not _ordinary_telegram_context(self._bot, sent.raw):
            raise ResponseError(f"{method} returned a message outside the ordinary chat context.")
        _check_sent_topic(method, sent.raw, self.thread_id)
        if _reported_receipt_identity_conflicts(sent.raw, chat_id=self.chat_id, message_id=sent.message_id):
            raise ResponseError(f"{method} returned inconsistent message identity.")
        return sent

    def __getstate__(self) -> None:
        raise TypeError("MessageHandle cannot be serialized.")

    def __setstate__(self, state: object) -> None:
        raise TypeError("MessageHandle cannot restore serialized state.")

    def __reduce_ex__(self, protocol: object) -> NoReturn:
        raise TypeError("MessageHandle cannot be serialized.")

    def __reduce__(self) -> NoReturn:
        raise TypeError("MessageHandle cannot be serialized.")
