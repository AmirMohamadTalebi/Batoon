"""Deterministic JSON Bot API and native file fixtures using an offline Bot."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
import json
import math
import re
from typing import Any, Literal, NoReturn, Self, cast
from urllib.parse import quote

import httpx

from .client import Bot, _remote_file_parts
from .models import PhotoSize

_METHOD = re.compile(r"[A-Za-z][A-Za-z0-9]{0,63}\Z")
_SYNTHETIC_PHOTO_ID = re.compile(r"synthetic-[A-Za-z0-9_-]{1,118}\Z")
_TOKEN = "BATOON_OFFLINE_SYNTHETIC"
_MAX_BODY = 1024 * 1024
_MAX_TOTAL = 8 * 1024 * 1024
_MAX_STEPS = 256
_MAX_NODES = 32_768
_MAX_DEPTH = 32
_MAX_HEADER_COUNT = 16
_MAX_HEADER_VALUE_BYTES = 4096
_MAX_HEADER_BYTES = 16 * 1024
_MAX_FILE_PATH_CHARS = 1024
_MAX_FILE_PATH_BYTES = 4096
_UPLOAD_METHODS = {
    "sendDocument": "document", "sendPhoto": "photo", "sendVideo": "video",
    "sendAudio": "audio", "sendVoice": "voice", "sendAnimation": "animation",
    "sendSticker": "sticker",
}
_UPLOAD_FIELD = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,63}\Z")
_UPLOAD_CONTENT_TYPE = re.compile(r"multipart/form-data; boundary=[0-9a-f]{32}\Z")
_MAX_UPLOAD_FIELDS = 32
_MAX_UPLOAD_FIELD_BYTES = 64 * 1024
_MAX_UPLOAD_FILENAME_CHARS = 128
_MAX_UPLOAD_CONTENT_BYTES = 512 * 1024
_ALBUM_FIELDS = {"chat_id", "media", "message_thread_id", "reply_to_message_id", "reply_parameters"}
_MAX_ALBUM_ITEMS = 10
_MAX_ALBUM_FILES = 10


def _encode(value: object) -> bytes:
    """Snapshot bounded, plain JSON, preserving numeric kinds and list order."""
    pending = [(value, 0)]
    nodes = characters = 0
    while pending:
        item, depth = pending.pop()
        nodes += 1
        if nodes > _MAX_NODES or depth > _MAX_DEPTH:
            raise ValueError("Offline scenario JSON is too complex.")
        if item is None or type(item) is bool:
            continue
        if type(item) is int:
            if item.bit_length() > 4096:
                raise ValueError("Offline scenario JSON integer is too large.")
            continue
        if type(item) is float:
            if not math.isfinite(item):
                raise ValueError("Offline scenario JSON requires finite numbers.")
            continue
        if type(item) is str:
            characters += len(item)
            if characters > _MAX_BODY:
                raise ValueError("Offline scenario JSON is too large.")
            continue
        available = _MAX_NODES - nodes - len(pending)
        if type(item) is list:
            values = cast(list[object], item)
            if len(values) > available:
                raise ValueError("Offline scenario JSON is too complex.")
            pending.extend((child, depth + 1) for child in values)
        elif type(item) is dict:
            pairs = cast(dict[object, object], item)
            if len(pairs) * 2 > available:
                raise ValueError("Offline scenario JSON is too complex.")
            for key, child in pairs.items():
                if type(key) is not str:
                    raise TypeError("Offline scenario JSON keys must be plain strings.")
                pending.append((key, depth + 1))
                pending.append((child, depth + 1))
        else:
            raise TypeError("Offline scenario fixtures require plain JSON values.")
    encoded = None
    try:
        encoded = json.dumps(
            value, ensure_ascii=False, allow_nan=False, sort_keys=True, separators=(",", ":"),
        ).encode("utf-8")
    except (UnicodeError, ValueError, RecursionError):
        # Do not retain private values in decoder or encoder errors.
        pass
    if encoded is None or len(encoded) > _MAX_BODY:
        raise ValueError("Offline scenario JSON must be valid UTF-8 within the byte limit.")
    return encoded


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON object key.")
        result[key] = value
    return result


def _invalid_constant(value: str) -> NoReturn:
    raise ValueError("Nonfinite JSON number.")


def _header_size(headers: tuple[tuple[str, str], ...]) -> int:
    # All entries are validated ASCII. Count name, value and separators.
    return sum(len(name) + len(value) + 2 for name, value in headers)


def _snapshot_response_headers(headers: tuple[tuple[str, str], ...]) -> tuple[tuple[str, str], ...]:
    # Deliberately allow only the one diagnostic header the SDK consumes.
    # In particular callers cannot change JSON encoding, redirects or cookies.
    if type(headers) is not tuple:
        raise TypeError("Offline scenario response headers must be a plain tuple.")
    if len(headers) > _MAX_HEADER_COUNT:
        raise ValueError("Offline scenario has too many response headers.")
    snapshot: list[tuple[str, str]] = []
    for pair in headers:
        if type(pair) is not tuple or len(pair) != 2:
            raise TypeError("Offline scenario response headers require plain name/value pairs.")
        name, value = pair
        if type(name) is not str or type(value) is not str:
            raise TypeError("Offline scenario response header names and values must be strings.")
        if len(name) != 11 or not name.isascii() or name.lower() != "retry-after":
            raise ValueError("Offline scenario supports only Retry-After response headers.")
        if (len(value) > _MAX_HEADER_VALUE_BYTES or not value.isascii()
                or any(char != "\t" and not " " <= char <= "~" for char in value)):
            raise ValueError("Offline scenario response header values require bounded printable ASCII or tab.")
        snapshot.append((name, value))
    result = tuple(snapshot)
    if _header_size(result) > _MAX_HEADER_BYTES:
        raise ValueError("Offline scenario response headers exceed the byte limit.")
    return result


def _snapshot_file_path(file_path: str) -> str:
    # A reported file path is relative to the fixed synthetic provider URL;
    # never accept a caller-supplied host or an already assembled URL.
    if type(file_path) is not str:
        raise TypeError("Offline scenario file paths must be plain strings.")
    if len(file_path) > _MAX_FILE_PATH_CHARS or any(
        ord(char) < 32 or 127 <= ord(char) <= 159 for char in file_path
    ):
        raise ValueError("Offline scenario file paths require bounded relative text without controls.")
    parts = _remote_file_parts(file_path)
    if parts is None:
        raise ValueError("Offline scenario requires a valid relative file path.")
    encoded = "/".join(quote(part, safe="") for part in parts)
    if len(encoded) > _MAX_FILE_PATH_BYTES:
        raise ValueError("Offline scenario encoded file path exceeds its byte limit.")
    return encoded


def _snapshot_upload_fields(fields: dict[str, str], file_field: str) -> tuple[tuple[str, str], ...]:
    if type(fields) is not dict:
        raise TypeError("Offline scenario upload fields must be a plain dictionary.")
    if not 1 <= len(fields) <= _MAX_UPLOAD_FIELDS:
        raise ValueError("Offline scenario upload has an invalid field count.")
    result: list[tuple[str, str]] = []
    size = 0
    for name, value in fields.items():
        if (type(name) is not str or _UPLOAD_FIELD.fullmatch(name) is None
                or name == file_field):
            raise ValueError("Offline scenario upload requires distinct simple field names.")
        if type(value) is not str:
            raise TypeError("Offline scenario upload field values must be plain wire strings.")
        if len(value) > _MAX_UPLOAD_FIELD_BYTES:
            raise ValueError("Offline scenario upload fields exceed their byte limit.")
        encoded: bytes | None = None
        try:
            encoded = value.encode("utf-8")
        except UnicodeError:
            pass
        if encoded is None:
            raise ValueError("Offline scenario upload field values require valid UTF-8.")
        size += len(name) + len(encoded)
        if len(result) >= _MAX_UPLOAD_FIELDS or size > _MAX_UPLOAD_FIELD_BYTES:
            raise ValueError("Offline scenario upload fields exceed their limit.")
        result.append((name, value))
    if not any(name == "chat_id" for name, _ in result):
        raise ValueError("Offline scenario upload requires an explicit chat_id field.")
    return tuple(result)


def _check_upload_filename(filename: str) -> None:
    if type(filename) is not str:
        raise TypeError("Offline scenario upload filename must be a plain string.")
    if (not 1 <= len(filename) <= _MAX_UPLOAD_FILENAME_CHARS
            or not filename.strip() or filename in (".", "..")
            or any(char in "/\\" or ord(char) < 32 or 127 <= ord(char) <= 159 for char in filename)):
        raise ValueError("Offline scenario upload requires a bounded filename, not a path.")
    try:
        filename.encode("utf-8")
    except UnicodeError:
        pass
    else:
        return
    raise ValueError("Offline scenario upload filename requires valid UTF-8.")


def _snapshot_album_files(
    fields: dict[str, str], files: dict[str, tuple[str, bytes]],
) -> tuple[tuple[str, tuple[str, bytes]], ...]:
    # Only the bounded declared media fixture is decoded, never the incoming
    # multipart body. Match the ordinary native photo/video attachment order.
    if not fields.keys() <= _ALBUM_FIELDS or "media" not in fields:
        raise ValueError("Offline album requires ordinary native form fields including media.")
    entries: Any = None
    try:
        entries = json.loads(fields["media"], object_pairs_hook=_unique_object,
                             parse_constant=_invalid_constant)
    except (ValueError, RecursionError):
        pass
    if type(entries) is not list or not 2 <= len(entries) <= _MAX_ALBUM_ITEMS:
        raise ValueError("Offline album requires two to ten ordinary photo/video entries.")
    names: list[str] = []
    for index, entry in enumerate(entries):
        if type(entry) is not dict or entry.get("type") not in ("photo", "video"):
            raise ValueError("Offline album supports only ordinary photo/video entries.")
        is_video = entry["type"] == "video"
        allowed = {"type", "media", "caption"}
        if is_video:
            allowed.update(("width", "height", "duration", "thumbnail"))
        if not entry.keys() <= allowed:
            raise ValueError("Offline album requires ordinary native entry fields.")
        source = entry.get("media")
        if type(source) is not str or not source.strip():
            raise ValueError("Offline album requires a file ID or native attachment reference.")
        media_name = f"media_{index}"
        local = source == "attach://" + media_name
        if local:
            names.append(media_name)
        elif source.lstrip().casefold().startswith("attach://") or "://" in source:
            raise ValueError("Offline album fixtures support file IDs and native attachments only.")
        if "caption" in entry and (type(entry["caption"]) is not str or len(entry["caption"]) > 1024):
            raise ValueError("Offline album requires ordinary caption text.")
        for key in ("width", "height", "duration"):
            if key in entry and (type(entry[key]) is not int or entry[key] < 0):
                raise ValueError("Offline album video dimensions require nonnegative integers.")
        if "thumbnail" in entry:
            thumb_name = f"thumb_{index}"
            if not local or entry["thumbnail"] != "attach://" + thumb_name:
                raise ValueError("Offline album thumbnail requires a native local-video attachment.")
            names.append(thumb_name)
    # The fixture declares the exact native JSON wire representation, not
    # equivalent alternate whitespace, escaped text, or numeric spellings.
    if json.dumps(entries, ensure_ascii=False, allow_nan=False) != fields["media"]:
        raise ValueError("Offline album requires exact native media JSON wire text.")
    if type(files) is not dict:
        raise TypeError("Offline album files must be a plain dictionary.")
    if not 1 <= len(files) <= _MAX_ALBUM_FILES:
        raise ValueError("Offline album requires one to ten ordered native attachment files.")
    if any(type(name) is not str for name in files):
        raise TypeError("Offline album attachment names must be plain strings.")
    if not 1 <= len(names) <= _MAX_ALBUM_FILES or list(files) != names:
        raise ValueError("Offline album requires one to ten ordered native attachment files.")
    result: list[tuple[str, tuple[str, bytes]]] = []
    size = 0
    for name, pair in files.items():
        if type(name) is not str or type(pair) is not tuple or len(pair) != 2:
            raise TypeError("Offline album files require plain name and filename/bytes pairs.")
        filename, content = pair
        _check_upload_filename(filename)
        if type(content) is not bytes:
            raise TypeError("Offline album file content must be plain bytes.")
        if len(content) > _MAX_UPLOAD_CONTENT_BYTES:
            raise ValueError("Offline album file content exceeds its byte limit.")
        size += len(content)
        if size > _MAX_BODY:
            raise ValueError("Offline album file content exceeds its combined byte limit.")
        result.append((name, (filename, content)))
    return tuple(result)


@dataclass(frozen=True, slots=True, repr=False)
class _AlbumUploadStep:
    fields: tuple[tuple[str, str], ...]
    files: tuple[tuple[str, tuple[str, bytes]], ...]
    response: bytes
    status_code: int


@dataclass(frozen=True, slots=True, repr=False)
class _UploadStep:
    method: str
    fields: tuple[tuple[str, str], ...]
    filename: str
    content: bytes
    response: bytes
    status_code: int


@dataclass(frozen=True, slots=True, repr=False)
class _FileStep:
    encoded_path: str
    response: bytes
    status_code: int


@dataclass(frozen=True, slots=True, repr=False)
class _Step:
    method: str
    params: bytes
    response: bytes
    status_code: int
    network_error: Literal["read", "connect", "timeout"] | None = None
    headers: tuple[tuple[str, str], ...] = ()


class OfflineBotScenario:
    """Script a single offline Bot context and assert its exact request sequence.

    Expectations must be declared before entering bot(). On a normal exit
    all steps must have matched. Any mismatch is sticky, even if a handler
    catches its assertion. An exception escaping the context is not replaced;
    catch expected application/API errors inside the context to check all steps.
    Synthetic network-error steps raise fixed HTTPX exceptions only after
    exact request matching. They are not delivery or retry evidence.
    File response steps match only a native whole-file GET to the fixed
    synthetic provider. They return bounded immutable bytes and do not read
    or write files themselves; an explicit Bot download still writes its
    caller-selected destination under the regular download safeguards. No
    environment token, live HTTP transport or sandbox for application code
    is provided. One-file upload steps match ordinary native document,
    photo, video, audio, voice, animation and sticker send serialization
    using caller-supplied synthetic bytes. Separate album fixtures cover
    ordinary native photo/video multipart albums with synthetic files.
    """

    _platform: Literal["bale", "telegram"]
    _host: str
    _total_size: int
    _matched: int
    _started: bool

    def __init__(self, *, platform: Literal["bale", "telegram"] = "bale") -> None:
        if type(platform) is not str or platform not in ("bale", "telegram"):
            raise ValueError("Offline scenario platform must be bale or telegram.")
        self._platform = platform
        self._host = "api.telegram.org" if platform == "telegram" else "tapi.bale.ai"
        self._steps: list[_Step | _FileStep | _UploadStep | _AlbumUploadStep] = []
        self._total_size = 0
        self._matched = 0
        self._started = False
        self._failure: str | None = None

    @property
    def matched_count(self) -> int:
        """Number of exact matched requests, not a delivery receipt."""
        return self._matched

    @property
    def remaining_count(self) -> int:
        return len(self._steps) - self._matched

    @staticmethod
    def text_update(
        text: str, *, update_id: int, message_id: int, chat_id: int, user_id: int,
        reply_to_message_id: int | None = None,
    ) -> dict[str, Any]:
        """Build one fresh synthetic private-chat text/command update.

        Supply explicit synthetic coordinates; update IDs are nonnegative,
        message/reply IDs are positive and within signed 64-bit range, and
        private chat/sender IDs are positive and below 2**52. The text is
        nonblank, valid Unicode, within 4096 UTF-16 units and may be a slash
        command. The fixture uses a fixed date (1) and synthetic nonbot
        sender name, with no inferred username, entity or group metadata.
        An optional reply reference contains only the distinct message ID,
        same chat and fixed date, not original text or author information.
        This does not dispatch an update, register a request expectation,
        authenticate, retain inputs, read a clock, or perform any I/O.
        """
        from .filters import _ORDINARY_TEXT_INVALID, _ORDINARY_TEXT_MAX_UTF16_BYTES
        from .update_payload import inspect_update_payload

        if type(text) is not str:
            raise TypeError("Offline text update requires plain text.")
        if (len(text) > _ORDINARY_TEXT_MAX_UTF16_BYTES // 2 or not text.strip()
                or _ORDINARY_TEXT_INVALID.search(text) is not None
                or len(text.encode("utf-16-le")) > _ORDINARY_TEXT_MAX_UTF16_BYTES):
            raise ValueError("Offline text update requires bounded nonblank valid text without controls.")
        ids = (update_id, message_id, chat_id, user_id)
        if any(type(value) is not int for value in ids):
            raise TypeError("Offline text update IDs must be plain integers.")
        if (not 0 <= update_id < 2**63 or not 0 < message_id < 2**63
                or not 0 < chat_id < 2**52 or not 0 < user_id < 2**52):
            raise ValueError("Offline text update IDs are outside their fixture ranges.")
        if reply_to_message_id is not None:
            if type(reply_to_message_id) is not int:
                raise TypeError("Offline text update reply ID must be a plain integer.")
            if not 0 < reply_to_message_id < 2**63 or reply_to_message_id == message_id:
                raise ValueError("Offline text update requires a distinct positive bounded reply ID.")
        chat: dict[str, Any] = {"id": chat_id, "type": "private"}
        message: dict[str, Any] = {
            "message_id": message_id, "date": 1, "chat": chat,
            "from": {"id": user_id, "first_name": "Synthetic", "is_bot": False},
            "text": text,
        }
        if reply_to_message_id is not None:
            message["reply_to_message"] = {
                "message_id": reply_to_message_id, "date": 1, "chat": dict(chat),
            }
        payload = {"update_id": update_id, "message": message}
        inspect_update_payload(payload)
        return payload

    @staticmethod
    def text_revision_updates(
        original_text: str, *, update_id: int, message_id: int, chat_id: int,
        user_id: int, edits: list[tuple[int, int, str]] | tuple[tuple[int, int, str], ...],
        reply_to_message_id: int | None = None,
    ) -> tuple[dict[str, Any], ...]:
        """Build a synthetic original private text message and its local edit sequence.

        Supply 1–16 plain tuples of (edited update ID, reported edit date,
        revised text). All update IDs must be explicit, strictly increasing
        within the fixture and in the same nonnegative signed 64-bit range
        as text_update(). Edit dates must be plain integers from 2 through
        2**63-1 in nondecreasing order (the original fixed date is 1;
        same-second edits are allowed). All text and coordinates follow
        text_update()'s existing bounds.

        The first payload is a message; each later payload is an
        edited_message with the same explicit message, chat, sender and
        optional same-chat reply coordinates and an edit_date. Every
        nested dictionary is fresh. Repeated literal text is allowed.
        These are developer-chosen nominal fixture coordinates, not a clock
        lookup, real provider chronology, proof of editing or authorization.
        Nothing is dispatched, registered, sent, stored or fetched.
        """
        from .update_payload import inspect_update_payload

        if type(edits) is not list and type(edits) is not tuple:
            raise TypeError("Offline text revisions require a plain list or tuple of edits.")
        if not 1 <= len(edits) <= 16:
            raise ValueError("Offline text revisions require 1 to 16 edits.")
        snapshot = tuple(edits[:17])
        if not 1 <= len(snapshot) <= 16:
            raise ValueError("Offline text revisions require 1 to 16 edits.")
        original = OfflineBotScenario.text_update(
            original_text, update_id=update_id, message_id=message_id,
            chat_id=chat_id, user_id=user_id, reply_to_message_id=reply_to_message_id,
        )
        previous_id, previous_date = update_id, 1
        payloads = [original]
        for edit in snapshot:
            if type(edit) is not tuple:
                raise TypeError("Offline text revision edits must be plain tuples.")
            if len(edit) != 3:
                raise ValueError("Offline text revision edits require an update ID, date and text.")
            revised_id, revised_date, revised_text = edit
            if type(revised_id) is not int or type(revised_date) is not int:
                raise TypeError("Offline text revision IDs and dates must be plain integers.")
            if not previous_id < revised_id < 2**63:
                raise ValueError("Offline text revision update IDs must increase within their fixture ranges.")
            if not 2 <= revised_date < 2**63 or revised_date < previous_date:
                raise ValueError("Offline text revision dates must be nondecreasing within their fixture ranges.")
            payload = OfflineBotScenario.text_update(
                revised_text, update_id=revised_id, message_id=message_id,
                chat_id=chat_id, user_id=user_id, reply_to_message_id=reply_to_message_id,
            )
            message = payload.pop("message")
            message["edit_date"] = revised_date
            payload["edited_message"] = message
            inspect_update_payload(payload)
            payloads.append(payload)
            previous_id, previous_date = revised_id, revised_date
        return tuple(payloads)

    @staticmethod
    def callback_update(
        data: str, *, update_id: int, callback_id: str, message_id: int,
        chat_id: int, user_id: int, bot_id: int,
    ) -> dict[str, Any]:
        """Build a fresh synthetic ordinary private-chat menu-click update.

        Supply explicit synthetic identifiers: update ID nonnegative and
        message ID positive (both below 2**63); private chat, clicking
        user and message-author bot IDs positive and below 2**52, with
        distinct user and bot IDs. No ID is inferred from another. Data
        is literal plain text of 1–64 UTF-8 bytes; callback ID is nonblank
        plain text of at most 256 UTF-8 bytes. The attached message uses
        fixed date 1 and carries no original text, markup or username.
        The clicking sender and message-author bot are separate synthetic
        users with the fixed labels "Synthetic" and "Synthetic Bot".

        Example: callback_update("help", update_id=1, callback_id="click-1",
        message_id=2, chat_id=42, user_id=7, bot_id=900) builds the click
        fixture for an ordinary offline Help menu test. This only builds
        a dictionary; the caller chooses whether to dispatch it with an
        offline scenario. It does not register or consume expectations,
        authenticate a click, prove a button exists, read a clock or do I/O.
        """
        from .inline_article import _plain_text
        from .keyboard import _check_callback_data
        from .update_payload import inspect_update_payload

        if type(data) is not str:
            raise TypeError("Offline callback update requires plain callback data.")
        _check_callback_data(data)
        _plain_text(callback_id, "Offline callback update ID", 256, max_bytes=256)

        ids = (update_id, message_id, chat_id, user_id, bot_id)
        if any(type(value) is not int for value in ids):
            raise TypeError("Offline callback update numeric IDs must be plain integers.")
        if (not 0 <= update_id < 2**63 or not 0 < message_id < 2**63
                or not 0 < chat_id < 2**52 or not 0 < user_id < 2**52
                or not 0 < bot_id < 2**52):
            raise ValueError("Offline callback update numeric IDs are outside their fixture ranges.")
        if user_id == bot_id:
            raise ValueError("Offline callback update requires distinct synthetic user and bot IDs.")
        payload = {
            "update_id": update_id,
            "callback_query": {
                "id": callback_id, "data": data,
                "from": {"id": user_id, "first_name": "Synthetic", "is_bot": False},
                "message": {
                    "message_id": message_id, "date": 1,
                    "chat": {"id": chat_id, "type": "private"},
                    "from": {"id": bot_id, "first_name": "Synthetic Bot", "is_bot": True},
                },
            },
        }
        inspect_update_payload(payload)
        return payload

    @staticmethod
    def photo_update(
        variants: list[PhotoSize] | tuple[PhotoSize, ...], *,
        update_id: int, message_id: int, chat_id: int, user_id: int,
        caption: str | None = None, reply_to_message_id: int | None = None,
    ) -> dict[str, Any]:
        """Build one fresh synthetic private-chat incoming photo fixture.

        Accept 1–16 native PhotoSize variants in the supplied order. Both
        file ID strings must be explicit synthetic- tokens with a nonempty
        ASCII letters/digits/underscore/hyphen suffix (at most 128 bytes
        total). Width and height are positive plain integers up to 2**31-1;
        reported file size is a nonnegative plain integer below 2**63 or
        None (omit size metadata). Nothing references an actual file.

        An optional literal caption permits empty text, valid Unicode and
        newline/tab characters within 1024 UTF-16 units; other controls
        and surrogates are rejected. None omits the caption field. No plain
        text, entities, media-group/album metadata or actual file bytes are
        added. Private-chat/message/sender/reply coordinates use the same
        explicit synthetic bounds and fixed date/name as text_update().
        Construction neither dispatches nor records/consumes expectations.
        No file open/download/upload, sending or other I/O occurs.
        """
        from .filters import _ORDINARY_TEXT_INVALID
        from .update_payload import inspect_update_payload

        if type(variants) is not list and type(variants) is not tuple:
            raise TypeError("Offline photo variants must be a plain list or tuple.")
        if not 1 <= len(variants) <= 16:
            raise ValueError("Offline photo updates require 1 to 16 variants.")
        snapshot = tuple(variants[:17])
        if not 1 <= len(snapshot) <= 16:
            raise ValueError("Offline photo updates require 1 to 16 variants.")
        photos: list[dict[str, str | int]] = []
        for variant in snapshot:
            if type(variant) is not PhotoSize:
                raise TypeError("Offline photo updates require native PhotoSize variants.")
            try:
                file_id, unique_id = variant.file_id, variant.file_unique_id
                width, height, size = variant.width, variant.height, variant.file_size
            except AttributeError:
                raise ValueError("Offline photo updates require initialized variants.") from None
            for identifier in (file_id, unique_id):
                if type(identifier) is not str:
                    raise TypeError("Offline photo IDs must be plain strings.")
                if len(identifier) > 128 or _SYNTHETIC_PHOTO_ID.fullmatch(identifier) is None:
                    raise ValueError("Offline photo IDs require bounded synthetic- tokens.")
            if type(width) is not int or type(height) is not int:
                raise TypeError("Offline photo dimensions must be plain integers.")
            if not (0 < width < 2**31 and 0 < height < 2**31):
                raise ValueError("Offline photo dimensions are outside their fixture ranges.")
            photo: dict[str, str | int] = {
                "file_id": file_id, "file_unique_id": unique_id,
                "width": width, "height": height,
            }
            if size is not None:
                if type(size) is not int:
                    raise TypeError("Offline photo file size must be a plain integer or None.")
                if not 0 <= size < 2**63:
                    raise ValueError("Offline photo file size is outside its fixture range.")
                photo["file_size"] = size
            photos.append(photo)
        if caption is not None:
            if type(caption) is not str:
                raise TypeError("Offline photo caption must be plain text or None.")
            if (len(caption) > 1024 or _ORDINARY_TEXT_INVALID.search(caption) is not None
                    or len(caption.encode("utf-16-le")) > 2048):
                raise ValueError("Offline photo caption requires bounded valid text without controls.")
        # Reuse the existing coordinate/reply validation and fresh skeleton.
        # The local placeholder text is removed before the fixture is returned.
        payload = OfflineBotScenario.text_update(
            "Synthetic", update_id=update_id, message_id=message_id,
            chat_id=chat_id, user_id=user_id, reply_to_message_id=reply_to_message_id,
        )
        message = payload["message"]
        del message["text"]
        message["photo"] = photos
        if caption is not None:
            message["caption"] = caption
        inspect_update_payload(payload)
        return payload

    def expect(self, method: str, params: dict[str, Any], *, result: Any) -> Self:
        """Expect one JSON POST and a synthetic successful Bot API result."""
        return self.expect_response(method, params, response={"ok": True, "result": result})

    def expect_response(
        self, method: str, params: dict[str, Any], *, response: dict[str, Any],
        status_code: int = 200, headers: tuple[tuple[str, str], ...] = (),
    ) -> Self:
        """Expect one JSON POST with a synthetic JSON response.

        The optional ordered plain tuple supports only Retry-After header
        pairs (case-insensitive name, bounded ASCII value, tabs allowed).
        Duplicate fields and caller order are preserved so the native Bot
        diagnostic can reject malformed or ambiguous delay reports. Response
        JSON, content type, redirect/cookie behavior, and network isolation
        remain unchanged. This does not itself define a retry policy.
        """
        if self._started:
            raise RuntimeError("Offline scenario expectations are already sealed.")
        if type(method) is not str or _METHOD.fullmatch(method) is None:
            raise ValueError("Offline scenario method must be a simple ASCII API name.")
        if type(params) is not dict or type(response) is not dict:
            raise TypeError("Offline scenario request and response must be plain JSON objects.")
        if type(status_code) is not int or not 200 <= status_code <= 599:
            raise ValueError("Offline scenario HTTP status must be an integer from 200 to 599.")
        if len(self._steps) >= _MAX_STEPS:
            raise ValueError("Offline scenario has too many expectations.")
        snapshot = _snapshot_response_headers(headers)
        return self._append_step(_Step(method, _encode(params), _encode(response), status_code, headers=snapshot))

    def expect_network_error(
        self, method: str, params: dict[str, Any], *, kind: Literal["read", "connect", "timeout"] = "read",
    ) -> Self:
        """Match one JSON POST then raise a fixed synthetic network error.

        The request counts as matched, not delivered. The usual Bot error
        classification and retry policy still apply; every subsequent
        request must match another scripted step. No real socket, timeout,
        caller-supplied exception, or response body is involved.
        """
        if self._started:
            raise RuntimeError("Offline scenario expectations are already sealed.")
        if type(method) is not str or _METHOD.fullmatch(method) is None:
            raise ValueError("Offline scenario method must be a simple ASCII API name.")
        if type(params) is not dict:
            raise TypeError("Offline scenario request must be a plain JSON object.")
        if type(kind) is not str or kind not in ("read", "connect", "timeout"):
            raise ValueError("Offline scenario network error kind must be read, connect or timeout.")
        if len(self._steps) >= _MAX_STEPS:
            raise ValueError("Offline scenario has too many expectations.")
        return self._append_step(_Step(method, _encode(params), b"", 0, kind))

    def expect_file_response(
        self, file_path: str, *, content: bytes, status_code: int = 200,
    ) -> Self:
        """Expect one native whole-file GET and return bounded synthetic bytes.

        file_path is the unescaped relative path reported by getFile, not
        a local path or URL. Script getFile itself separately with expect().
        The fixed synthetic origin, encoded relative path, empty GET body
        and whole-file request headers must match in exact script order.
        Only plain immutable bytes and an explicit HTTP status (200–599)
        are supported. No file reads/writes, sockets, arbitrary headers,
        upload or automatic retry are performed by the scenario.
        """
        if self._started:
            raise RuntimeError("Offline scenario expectations are already sealed.")
        if type(content) is not bytes:
            raise TypeError("Offline scenario file responses require plain bytes.")
        if len(content) > _MAX_BODY:
            raise ValueError("Offline scenario file response exceeds its byte limit.")
        if type(status_code) is not int or not 200 <= status_code <= 599:
            raise ValueError("Offline scenario HTTP status must be an integer from 200 to 599.")
        if len(self._steps) >= _MAX_STEPS:
            raise ValueError("Offline scenario has too many expectations.")
        encoded_path = _snapshot_file_path(file_path)
        return self._append_step(_FileStep(encoded_path, content, status_code))

    def expect_file_upload(
        self, method: Literal[
            "sendDocument", "sendPhoto", "sendVideo", "sendAudio", "sendVoice",
            "sendAnimation", "sendSticker",
        ], fields: dict[str, str], *,
        filename: str, content: bytes, response: dict[str, Any], status_code: int = 200,
    ) -> Self:
        """Script one ordinary native one-file multipart upload and JSON response.

        Declare the simple form fields as exact wire strings in native order
        (e.g. caption then chat_id), the filename alone and synthetic file
        bytes. The file field follows the explicitly selected native method.
        HTTPX serializes the expected fixture using the observed normal
        random boundary, so no external MIME parser or native file read is
        needed to compare the request. All other serialization must match.
        Supports sendDocument, sendPhoto, sendVideo, sendAudio, sendVoice,
        sendAnimation and sendSticker, not albums, thumbnails, sticker-pack
        file uploads or arbitrary multipart/HTTP endpoints. These synthetic
        byte fixtures do not validate media codecs or provider acceptance.
        File fixtures are capped at 512 KiB and field text at 64 KiB. Like
        the existing mock transport,
        actual request bodies are already buffered before matching; the local
        request-size check is not a streaming-memory limit.
        """
        if self._started:
            raise RuntimeError("Offline scenario expectations are already sealed.")
        if type(method) is not str or method not in _UPLOAD_METHODS:
            raise ValueError("Offline scenario upload requires a supported native single-file media send method.")
        if type(content) is not bytes:
            raise TypeError("Offline scenario upload file content must be plain bytes.")
        if len(content) > _MAX_UPLOAD_CONTENT_BYTES:
            raise ValueError("Offline scenario upload content exceeds its byte limit.")
        if type(response) is not dict:
            raise TypeError("Offline scenario upload response must be a plain JSON object.")
        if type(status_code) is not int or not 200 <= status_code <= 599:
            raise ValueError("Offline scenario HTTP status must be an integer from 200 to 599.")
        if len(self._steps) >= _MAX_STEPS:
            raise ValueError("Offline scenario has too many expectations.")
        _check_upload_filename(filename)
        snapshot = _snapshot_upload_fields(fields, _UPLOAD_METHODS[method])
        return self._append_step(_UploadStep(method, snapshot, filename, content,
                                             _encode(response), status_code))

    def expect_album_upload(
        self, fields: dict[str, str], *, files: dict[str, tuple[str, bytes]],
        response: dict[str, Any], status_code: int = 200,
    ) -> Self:
        """Script one ordinary native sendMediaGroup multipart fixture.

        Supply the exact ordered form wire strings (including chat_id and
        native media JSON) and ordered attachment names mapped to filename
        and synthetic bytes. Supports 2–10 photo/video items, file IDs mixed
        with 1–10 local attachments (including optional local-video thumbnails).
        Each file is limited to 512 KiB and the serialized multipart body to
        1 MiB. These are fixture limits, not provider or native Bot limits.
        All-ID albums still use expect() with JSON. No file reads, media
        decoding, provider communication or arbitrary multipart methods.
        """
        if self._started:
            raise RuntimeError("Offline scenario expectations are already sealed.")
        if type(response) is not dict:
            raise TypeError("Offline scenario upload response must be a plain JSON object.")
        if type(status_code) is not int or not 200 <= status_code <= 599:
            raise ValueError("Offline scenario HTTP status must be an integer from 200 to 599.")
        if len(self._steps) >= _MAX_STEPS:
            raise ValueError("Offline scenario has too many expectations.")
        snapshot = _snapshot_upload_fields(fields, "")
        attachments = _snapshot_album_files(dict(snapshot), files)
        # All native random boundaries have the same byte length. Reject an
        # over-cap expected multipart body before registering a fixture.
        expected = httpx.Request(
            "POST", f"https://{self._host}/bot{_TOKEN}/sendMediaGroup",
            data=dict(snapshot), files=dict(attachments),
            headers={"content-type": "multipart/form-data; boundary=" + "0" * 32},
        ).read()
        if len(expected) > _MAX_BODY:
            raise ValueError("Offline album fixture exceeds its multipart byte limit.")
        return self._append_step(_AlbumUploadStep(snapshot, attachments, _encode(response), status_code))

    def _append_step(self, step: _Step | _FileStep | _UploadStep | _AlbumUploadStep) -> Self:
        if isinstance(step, _FileStep):
            size = len(step.encoded_path) + len(step.response)
        elif isinstance(step, _UploadStep):
            size = (len(step.content) + len(step.response) + len(step.filename.encode("utf-8"))
                    + sum(len(name) + len(value.encode("utf-8")) for name, value in step.fields))
        elif isinstance(step, _AlbumUploadStep):
            size = (len(step.response)
                    + sum(len(name) + len(filename.encode("utf-8")) + len(content)
                          for name, (filename, content) in step.files)
                    + sum(len(name) + len(value.encode("utf-8")) for name, value in step.fields))
        else:
            size = len(step.params) + len(step.response) + _header_size(step.headers)
        total = self._total_size + size
        if total > _MAX_TOTAL:
            raise ValueError("Offline scenario exceeds its combined fixture byte limit.")
        self._steps.append(step)
        self._total_size = total
        return self

    def _fail(self, reason: str) -> NoReturn:
        if self._failure is None:
            self._failure = f"Offline scenario step {self._matched + 1}: {reason}."
        raise AssertionError(self._failure)

    def _respond(self, request: httpx.Request) -> httpx.Response:
        if self._failure is not None:
            raise AssertionError(self._failure)
        if self.remaining_count == 0:
            self._fail("unexpected extra request")
        step = self._steps[self._matched]
        if isinstance(step, _FileStep):
            return self._respond_file(request, step)
        if isinstance(step, _UploadStep):
            return self._respond_upload(request, step)
        if isinstance(step, _AlbumUploadStep):
            return self._respond_upload(request, step)
        expected_url = httpx.URL(f"https://{self._host}/bot{_TOKEN}/{step.method}")
        if request.method != "POST" or request.url != expected_url:
            self._fail("unexpected request method or destination")
        if (request.headers.get("content-type") != "application/json"
                or "content-encoding" in request.headers):
            self._fail("expected a plain JSON request")
        body = request.content
        if len(body) > _MAX_BODY:
            self._fail("request JSON exceeds byte limit")
        encoded = None
        try:
            decoded = json.loads(body.decode("utf-8"), object_pairs_hook=_unique_object,
                                 parse_constant=_invalid_constant)
            if type(decoded) is dict:
                encoded = _encode(decoded)
        except (UnicodeError, ValueError, TypeError, RecursionError):
            pass
        if encoded is None:
            self._fail("invalid JSON request")
        if encoded != step.params:
            self._fail("request parameters differ")
        self._matched += 1
        if step.network_error == "read":
            raise httpx.ReadError("Synthetic offline network failure.")
        if step.network_error == "connect":
            raise httpx.ConnectError("Synthetic offline network failure.")
        if step.network_error == "timeout":
            raise httpx.ReadTimeout("Synthetic offline network failure.")
        return httpx.Response(step.status_code, headers=[("content-type", "application/json"), *step.headers],
                              content=step.response)

    def _respond_upload(self, request: httpx.Request, step: _UploadStep | _AlbumUploadStep) -> httpx.Response:
        method = step.method if isinstance(step, _UploadStep) else "sendMediaGroup"
        expected_url = httpx.URL(f"https://{self._host}/bot{_TOKEN}/{method}")
        if request.method != "POST" or request.url != expected_url:
            self._fail("unexpected upload request method or destination")
        content_type = request.headers.get("content-type")
        if (content_type is None or _UPLOAD_CONTENT_TYPE.fullmatch(content_type) is None
                or "content-encoding" in request.headers):
            self._fail("expected a native multipart upload")
        body = request.content
        if len(body) > _MAX_BODY:
            self._fail("upload request exceeds byte limit")

        # Reuse HTTPX's ordinary serializer rather than decode arbitrary MIME.
        # This Request is only materialized in memory and is never sent.
        # The sole varying serialization value is the native random boundary.
        expected_body = None
        try:
            expected = httpx.Request(
                "POST", expected_url, data=dict(step.fields),
                files=({_UPLOAD_METHODS[step.method]: (step.filename, step.content)}
                       if isinstance(step, _UploadStep) else dict(step.files)),
                headers={"content-type": content_type},
            )
            expected_body = expected.read()
        except (ValueError, TypeError, UnicodeError):
            pass
        if expected_body is None or expected_body != body:
            self._fail("upload fields or file differ")
        self._matched += 1
        return httpx.Response(step.status_code, headers={"content-type": "application/json"},
                              content=step.response)

    def _respond_file(self, request: httpx.Request, step: _FileStep) -> httpx.Response:
        expected_url = httpx.URL(f"https://{self._host}/file/bot{_TOKEN}/{step.encoded_path}")
        if (request.method != "GET" or request.url != expected_url
                or request.url.raw_path != expected_url.raw_path):
            self._fail("unexpected file request method or destination")
        if (request.headers.get("accept-encoding") != "identity"
                or "range" in request.headers or "if-range" in request.headers
                or "content-encoding" in request.headers):
            self._fail("expected a native whole-file request")
        body = None
        try:
            body = request.content
        except httpx.RequestNotRead:
            pass
        if body != b"":
            self._fail("expected an empty file request body")
        self._matched += 1
        return httpx.Response(step.status_code, headers={"content-type": "application/octet-stream"},
                              content=step.response)

    def assert_complete(self) -> None:
        """Reject any earlier mismatch or unconsumed expectation, without printing data."""
        if self._failure is not None:
            raise AssertionError(self._failure)
        if self.remaining_count:
            raise AssertionError(f"Offline scenario has {self.remaining_count} unconsumed expectation(s).")

    @asynccontextmanager
    async def bot(self) -> AsyncIterator[Bot]:
        """Yield one synthetic native Bot, close its client, then check normal completion."""
        if self._started:
            raise RuntimeError("Offline scenario can only be entered once.")
        self._started = True
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(self._respond), trust_env=False, follow_redirects=False,
        ) as http:
            yield Bot(_TOKEN, platform=self._platform, http_client=http)
        self.assert_complete()
