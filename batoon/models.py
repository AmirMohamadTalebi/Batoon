from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, field
from enum import Enum
import json
from pathlib import Path
from typing import TYPE_CHECKING, Any, Self

from .keyboard import InlineKeyboard

if TYPE_CHECKING:
    from .client import Bot


class _MarkupDefault(Enum):
    KEEP = "keep"


@dataclass(frozen=True, slots=True)
class WebhookInfo:
    """Status returned by the Bale getWebhookInfo method."""
    url: str = field(repr=False)

    @property
    def is_active(self) -> bool:
        return bool(self.url)


@dataclass(frozen=True, slots=True)
class Contact:
    """Shared contact card; the contact need not be the message sender."""
    phone_number: str = field(repr=False)
    first_name: str = field(repr=False)
    last_name: str | None = field(default=None, repr=False)
    user_id: int | None = field(default=None, repr=False)


@dataclass(frozen=True, slots=True)
class Location:
    """Point shared in a message, in degrees."""
    latitude: float = field(repr=False)
    longitude: float = field(repr=False)


@dataclass(frozen=True, slots=True)
class WebAppData:
    """Untrusted text from a Mini App; not parsed or executed by Batoon."""
    data: str = field(repr=False)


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


@dataclass(frozen=True, slots=True)
class User:
    id: int
    first_name: str | None = None
    is_bot: bool | None = None
    last_name: str | None = None
    username: str | None = None
    language_code: str | None = None
    has_main_web_app: bool | None = None
    has_topics_enabled: bool | None = None
    allows_users_to_create_topics: bool | None = None
    can_join_groups: bool | None = None
    raw: dict[str, Any] = field(default_factory=dict, repr=False, compare=False)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Self:
        return cls(
            id=data["id"],
            first_name=data.get("first_name"),
            is_bot=data.get("is_bot"),
            last_name=data.get("last_name"),
            username=data.get("username"),
            language_code=data.get("language_code"),
            has_main_web_app=data.get("has_main_web_app"),
            has_topics_enabled=data.get("has_topics_enabled"),
            allows_users_to_create_topics=data.get("allows_users_to_create_topics"),
            can_join_groups=data.get("can_join_groups"),
            raw=data,
        )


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

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Self:
        def flag(name: str) -> bool | None:
            value = data.get(name)
            return value if isinstance(value, bool) else None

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
        )


@dataclass(frozen=True, slots=True)
class Chat:
    id: int
    type: str | None = None
    title: str | None = None
    username: str | None = None
    first_name: str | None = None
    last_name: str | None = None

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Self:
        return cls(
            id=data["id"],
            type=data.get("type"),
            title=data.get("title"),
            username=data.get("username"),
            first_name=data.get("first_name"),
            last_name=data.get("last_name"),
        )


@dataclass(frozen=True, slots=True)
class ChatPhoto:
    small_file_id: str
    small_file_unique_id: str
    big_file_id: str
    big_file_unique_id: str


@dataclass(frozen=True, slots=True)
class ChatFullInfo(Chat):
    photo: ChatPhoto | None = None
    bio: str | None = None
    description: str | None = None
    invite_link: str | None = field(default=None, repr=False)
    linked_chat_id: str | None = None
    raw: dict[str, Any] = field(default_factory=dict, repr=False, compare=False)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Self:
        photo = data.get("photo")
        invite_link = data.get("invite_link")
        linked_chat_id = data.get("linked_chat_id")
        return cls(
            id=data["id"],
            type=data.get("type"),
            title=data.get("title"),
            username=data.get("username"),
            first_name=data.get("first_name"),
            last_name=data.get("last_name"),
            photo=ChatPhoto(
                small_file_id=photo["small_file_id"],
                small_file_unique_id=photo["small_file_unique_id"],
                big_file_id=photo["big_file_id"],
                big_file_unique_id=photo["big_file_unique_id"],
            ) if isinstance(photo, dict) else None,
            bio=data.get("bio"),
            description=data.get("description"),
            invite_link=invite_link if isinstance(invite_link, str) else None,
            linked_chat_id=linked_chat_id if isinstance(linked_chat_id, str) else None,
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
    file_id: str
    file_unique_id: str
    width: int
    height: int
    file_size: int | None = None

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Self:
        return cls(
            data["file_id"], data["file_unique_id"], data["width"],
            data["height"], _media_size(data),
        )


@dataclass(frozen=True, slots=True)
class File:
    file_id: str
    file_unique_id: str
    file_size: int | None = None
    file_path: str | None = None
    raw: dict[str, Any] = field(default_factory=dict, repr=False, compare=False)


@dataclass(frozen=True, slots=True)
class Document:
    file_id: str
    file_unique_id: str
    file_name: str | None = None
    mime_type: str | None = None
    file_size: int | None = None

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Self:
        return cls(
            file_id=data["file_id"], file_unique_id=data["file_unique_id"],
            file_name=data.get("file_name"), mime_type=data.get("mime_type"),
            file_size=data.get("file_size"),
        )


@dataclass(frozen=True, slots=True)
class Video:
    file_id: str
    file_unique_id: str
    width: int
    height: int
    duration: int
    file_name: str | None = None
    mime_type: str | None = None
    file_size: int | None = None

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Self:
        return cls(
            file_id=data["file_id"], file_unique_id=data["file_unique_id"],
            width=data["width"], height=data["height"], duration=data["duration"],
            file_name=data.get("file_name"), mime_type=data.get("mime_type"),
            file_size=data.get("file_size"),
        )


def _media_item(raw: object, *, ints: tuple[str, ...] = (), strings: tuple[str, ...] = ()) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    if any(not isinstance(raw.get(key), str) for key in ("file_id", "file_unique_id", *strings)):
        return None
    if any(type(raw.get(key)) is not int or raw[key] < 0 for key in ints):
        return None
    return raw


def _media_size(raw: dict[str, Any]) -> int | None:
    size = raw.get("file_size")
    return size if type(size) is int and size >= 0 else None


def _media_text(raw: dict[str, Any], key: str) -> str | None:
    value = raw.get(key)
    return value if isinstance(value, str) else None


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
class MessageEntity:
    """A text span described by Bale in UTF-16 code units."""
    type: str = field(repr=False)
    offset: int
    length: int

    def extract(self, text: str | None) -> str | None:
        """Read the span from its original, unmodified text; invalid boundaries return None."""
        if not isinstance(text, str) or type(self.offset) is not int or type(self.length) is not int:
            return None
        if self.offset < 0 or self.length < 0:
            return None
        try:
            encoded = text.encode("utf-16-le")  # No BOM: offset zero starts at the first character.
            start, end = self.offset * 2, (self.offset + self.length) * 2
            if end > len(encoded):
                return None
            # A low surrogate at the start means the offset splits a pair, even for an empty span.
            if start < len(encoded) and 0xDC <= encoded[start + 1] <= 0xDF:
                return None
            return encoded[start:end].decode("utf-16-le")
        except UnicodeError:
            return None


def _message_entities(value: object) -> tuple[MessageEntity, ...]:
    if not isinstance(value, list):
        return ()
    entities = []
    for item in value:
        if not isinstance(item, dict):
            continue
        kind, offset, length = item.get("type"), item.get("offset"), item.get("length")
        if (isinstance(kind, str) and kind and type(offset) is int and offset >= 0
                and type(length) is int and length >= 0):
            entities.append(MessageEntity(kind, offset, length))
    return tuple(entities)


@dataclass(frozen=True, slots=True)
class Message:
    message_id: int
    chat: Chat
    text: str | None
    raw: dict[str, Any] = field(repr=False)
    _bot: Bot = field(repr=False, compare=False)
    update_id: int | None = field(default=None, kw_only=True, compare=False, repr=False)

    def _command_parts(self) -> tuple[str, str] | None:
        if not isinstance(self.text, str) or not self.text.startswith("/"):
            return None
        command, *args = self.text.split(maxsplit=1)
        return command[1:], args[0].strip() if args else ""

    @property
    def command_args(self) -> str:
        parts = self._command_parts()
        return parts[1] if parts is not None else ""

    @property
    def message_thread_id(self) -> int | None:
        thread_id = self.raw.get("message_thread_id")
        return thread_id if type(thread_id) is int else None

    @property
    def forum_topic_created(self) -> ForumTopicCreated | None:
        event = self.raw.get("forum_topic_created")
        return ForumTopicCreated(raw=event) if isinstance(event, dict) else None

    @property
    def new_chat_members(self) -> tuple[User, ...]:
        """Valid new members in wire order, separate from the service message sender."""
        data = self.raw.get("new_chat_members")
        if not isinstance(data, list):
            return ()
        return tuple(member for item in data if (member := _service_member(item)) is not None)

    @property
    def left_chat_member(self) -> User | None:
        """The member who left or was removed, not the service message sender."""
        return _service_member(self.raw.get("left_chat_member"))

    @property
    def sender(self) -> User | None:
        # A malformed sender chat is not evidence that the fallback user sent the message.
        if self.raw.get("sender_chat") is not None:
            return None
        data = _entity_data(self.raw.get("from"))
        return User.from_dict(data) if data is not None else None

    @property
    def sender_chat(self) -> Chat | None:
        data = _entity_data(self.raw.get("sender_chat"))
        return Chat.from_dict(data) if data is not None else None

    @property
    def forward_from(self) -> User | None:
        data = _entity_data(self.raw.get("forward_from"))
        return User.from_dict(data) if data is not None else None

    @property
    def forward_from_chat(self) -> Chat | None:
        data = _entity_data(self.raw.get("forward_from_chat"))
        return Chat.from_dict(data) if data is not None else None

    @property
    def forward_from_message_id(self) -> int | None:
        return self.raw.get("forward_from_message_id")

    @property
    def forward_date(self) -> int | None:
        return self.raw.get("forward_date")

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
        return max(self.photo, key=lambda size: size.width * size.height, default=None)

    @property
    def video(self) -> Video | None:
        data = self.raw.get("video")
        return Video.from_dict(data) if isinstance(data, dict) else None

    @property
    def document(self) -> Document | None:
        data = self.raw.get("document")
        return Document.from_dict(data) if isinstance(data, dict) else None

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
        last, user_id = item.get("last_name"), item.get("user_id")
        return Contact(phone, first, last if isinstance(last, str) else None,
                       user_id if type(user_id) is int else None)

    @property
    def location(self) -> Location | None:
        item = self.raw.get("location")
        if not isinstance(item, dict):
            return None
        lat, lon = item.get("latitude"), item.get("longitude")
        if (type(lat) is not int and type(lat) is not float) or not -90 <= lat <= 90:
            return None
        if (type(lon) is not int and type(lon) is not float) or not -180 <= lon <= 180:
            return None
        return Location(latitude=float(lat), longitude=float(lon))

    @property
    def web_app_data(self) -> WebAppData | None:
        item = self.raw.get("web_app_data")
        if isinstance(item, dict) and isinstance(item.get("data"), str):
            return WebAppData(item["data"])
        return None

    @property
    def caption(self) -> str | None:
        return self.raw.get("caption")

    @property
    def entities(self) -> tuple[MessageEntity, ...]:
        """Typed entities belonging to message.text (not the caption)."""
        return _message_entities(self.raw.get("entities"))

    @property
    def typed_caption_entities(self) -> tuple[MessageEntity, ...]:
        """Typed counterpart to the existing raw caption_entities accessor."""
        return _message_entities(self.raw.get("caption_entities"))

    @property
    def caption_entities(self) -> tuple[dict[str, Any], ...]:
        return tuple(self.raw.get("caption_entities", ()))

    async def download_photo(
        self, destination: Path | str, *, max_size: int | None = None,
    ) -> Path:
        photo = self.best_photo
        if photo is None:
            raise ValueError("This message has no photo.")
        return await self._bot.download_file(photo.file_id, destination, max_size=max_size)

    async def download_video(
        self, destination: Path | str, *, max_size: int | None = None,
    ) -> Path:
        video = self.video
        if video is None:
            raise ValueError("This message has no video.")
        return await self._bot.download_file(video.file_id, destination, max_size=max_size)

    async def download_document(
        self, destination: Path | str, *, max_size: int | None = None,
    ) -> Path:
        document = self.document
        if document is None:
            raise ValueError("This message has no document.")
        return await self._bot.download_file(document.file_id, destination, max_size=max_size)

    @classmethod
    def from_dict(
        cls, bot: Bot, data: dict[str, Any], *, update_id: int | None = None,
    ) -> Self:
        return cls(data["message_id"], Chat.from_dict(data["chat"]), data.get("text"), data, bot, update_id=update_id)

    @classmethod
    def _from_optional_dict(
        cls, bot: Bot, data: object, *, update_id: int | None = None,
    ) -> Self | None:
        if not isinstance(data, dict) or type(data.get("message_id")) is not int:
            return None
        if _entity_data(data.get("chat")) is None:
            return None
        return cls.from_dict(bot, data, update_id=update_id)

    @property
    def reply_to_message(self) -> Message | None:
        return Message._from_optional_dict(self._bot, self.raw.get("reply_to_message"))

    def _set_reply_defaults(self, params: dict[str, Any]) -> None:
        params.setdefault("reply_to_message_id", self.message_id)
        thread_id = self.message_thread_id
        if thread_id is not None:
            params.setdefault("message_thread_id", thread_id)

    async def delete(self) -> bool:
        return await self._bot.delete_message(self.chat.id, self.message_id)

    async def pin(self) -> bool:
        return await self._bot.pin_chat_message(self.chat.id, self.message_id)

    async def unpin(self) -> bool:
        return await self._bot.unpin_chat_message(self.chat.id, self.message_id)

    async def forward_to(self, chat_id: int | str) -> Message:
        return await self._bot.forward_message(chat_id, self.chat.id, self.message_id)

    async def copy_to(self, chat_id: int | str) -> int:
        return await self._bot.copy_message(chat_id, self.chat.id, self.message_id)

    async def reply(self, text: str, **params: Any) -> Self:
        self._set_reply_defaults(params)
        result = await self._bot.send_message(self.chat.id, text, **params)
        sent = type(self)._from_optional_dict(self._bot, result)
        if sent is None:
            from .client import ResponseError

            raise ResponseError("sendMessage did not return a message.")
        return sent

    async def reply_photo(self, photo: Path | str, **params: Any) -> Message:
        self._set_reply_defaults(params)
        return await self._bot.send_photo(self.chat.id, photo, **params)

    async def reply_video(self, video: Path | str, **params: Any) -> Message:
        self._set_reply_defaults(params)
        return await self._bot.send_video(self.chat.id, video, **params)

    async def reply_document(self, document: Path | str, **params: Any) -> Message:
        self._set_reply_defaults(params)
        return await self._bot.send_document(self.chat.id, document, **params)

    async def edit_text(
        self, text: str, *,
        reply_markup: InlineKeyboard | dict[str, Any] | None | _MarkupDefault = _MarkupDefault.KEEP,
        **params: Any,
    ) -> dict[str, Any] | bool:
        self._set_edit_markup(params, reply_markup)
        return await self._edit("editMessageText", text=text, **params)

    async def edit_caption(
        self, caption: str, *,
        reply_markup: InlineKeyboard | dict[str, Any] | None | _MarkupDefault = _MarkupDefault.KEEP,
        **params: Any,
    ) -> dict[str, Any] | bool:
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
        return reply_markup

    async def _edit(self, method: str, **params: Any) -> dict[str, Any] | bool:
        markup = params.get("reply_markup")
        if isinstance(markup, dict):
            # Cache the detached JSON value sent in this request, not the caller's objects.
            params["reply_markup"] = json.loads(json.dumps(markup, allow_nan=False))
        result = await self._bot.call(
            method, chat_id=self.chat.id, message_id=self.message_id, **params,
        )
        if not isinstance(result, (dict, bool)):
            from .client import ResponseError

            raise ResponseError(f"{method} did not return an object or boolean result.")
        if result is not False and "reply_markup" in params:
            self.raw["reply_markup"] = params["reply_markup"]
        return result


@dataclass(frozen=True, slots=True)
class CallbackQuery:
    id: str
    data: str | None
    raw: dict[str, Any] = field(repr=False)
    _bot: Bot = field(repr=False, compare=False)
    update_id: int | None = field(default=None, kw_only=True, compare=False, repr=False)

    @property
    def sender(self) -> User | None:
        data = _entity_data(self.raw.get("from"))
        return User.from_dict(data) if data is not None else None

    @property
    def message(self) -> Message | None:
        return Message._from_optional_dict(self._bot, self.raw.get("message"))

    @classmethod
    def from_dict(
        cls, bot: Bot, data: dict[str, Any], *, update_id: int | None = None,
    ) -> Self:
        return cls(data["id"], data.get("data"), data, bot, update_id=update_id)

    async def answer(self, text: str | None = None, *, show_alert: bool = False) -> bool:
        params: dict[str, Any] = {"callback_query_id": self.id}
        if text is not None:
            params["text"] = text
        if show_alert:
            params["show_alert"] = True
        result = await self._bot.call("answerCallbackQuery", **params)
        if not isinstance(result, bool):
            from .client import ResponseError

            raise ResponseError("answerCallbackQuery did not return a boolean result.")
        return result


@dataclass(frozen=True, slots=True)
class Update:
    update_id: int
    message: Message | None
    raw: dict[str, Any] = field(repr=False)
    callback_query: CallbackQuery | None = None
    edited_message: Message | None = field(default=None, kw_only=True)
    _pre_checkout_bot: Bot | None = field(default=None, kw_only=True, repr=False, compare=False)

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
            return cls(update_id, message, data, callback)
        return cls(update_id, message, data, callback, edited_message=edited_message)


def _has_mixed_update_types(event: Update | dict[str, Any]) -> bool:
    """Check only known, non-null event lanes. Preserve unknown fields for inspection."""
    lanes = ("message", "edited_message", "callback_query", "pre_checkout_query")
    raw = event.raw if isinstance(event, Update) else event
    present = {lane for lane in lanes if raw.get(lane) is not None}
    if isinstance(event, Update):
        # A caller can build a typed Update independently of its raw dictionary.
        for name, value in (("message", event.message), ("edited_message", event.edited_message),
                            ("callback_query", event.callback_query)):
            if value is not None:
                present.add(name)
    return len(present) > 1


def _valid_update_id(value: object) -> bool:
    return type(value) is int and value >= 0


def _valid_callback_fields(callback_id: object, data: object) -> bool:
    return isinstance(callback_id, str) and (data is None or isinstance(data, str))


def _raw_update_problem(item: object) -> str | None:
    """Return only static diagnostics; unknown lanes are intentionally permitted."""
    if not isinstance(item, dict) or not _valid_update_id(item.get("update_id")):
        return "an invalid update identifier"
    if _has_mixed_update_types(item):
        return "an update with multiple known event types"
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
    ):
        return "an invalid callback query"
    if item.get("pre_checkout_query") is not None:
        query = PreCheckoutQuery._from_optional_dict(item["pre_checkout_query"])
        if query is None or not query.id.strip():
            return "an invalid pre-checkout query"
    return None
