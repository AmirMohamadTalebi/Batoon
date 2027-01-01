import json
from collections.abc import AsyncIterator, Callable, Iterator, Mapping, Sequence
from contextlib import asynccontextmanager, contextmanager
from dataclasses import replace
from errno import ENOTDIR
from inspect import getattr_static
from itertools import islice
import os
from pathlib import Path
import re
from secrets import token_hex
import stat
from tempfile import NamedTemporaryFile
from threading import Lock
from time import time
from types import FunctionType, GetSetDescriptorType, MethodType, TracebackType
from typing import Any, BinaryIO, Literal, Self, TypeVar, get_args
from urllib.parse import quote, urlsplit
import zlib

import httpx

from ._upload import _open_upload_stream
from .keyboard import InlineKeyboard, ReplyKeyboardMarkup, ReplyKeyboardRemove
from .chat_menu_button import ChatMenuButton
from .bot_profile_snapshot import BotProfileSnapshot
from .chat_default_permissions import TelegramChatDefaultPermissions
from .models import (
    BotCommand, ChatFullInfo, ChatMember, ChatPhoto, File, ForumTopic, Message, Poll, ReactionType, Transaction, Update, User, UserProfilePhotos, WalletBalance, WalletTransaction, WebhookInfo, PhotoSize, Sticker, TelegramStickerSet,
    _TELEGRAM_DICE_MAX, _TELEGRAM_REACTION_EMOJI, _check_bound_telegram_context_params,
    _is_http_file_url, _media_item, _ordinary_telegram_context, _raw_update_problem,
)
from .album import AlbumPhoto, AlbumVideo, AlbumDocument, AlbumAudio, _extended_album_kind, _prepare_album
from .invoices import LabeledPrice, _invoice_fields, _text
from .inline_article import InlineArticle, _plain_text as _inline_plain_text
from .telegram_webhook import _validate_telegram_webhook_secret

API_BASE_URL = "https://tapi.bale.ai"
_TELEGRAM_API_BASE_URL = "https://api.telegram.org"
_BALE_TOKEN_ENV = "BALE_BOT_TOKEN"
_TELEGRAM_TOKEN_ENV = "TELEGRAM_BOT_TOKEN"


class _DefaultTokenEnv(str):
    """Distinguish an omitted variable from explicit values, including None."""


_DEFAULT_TOKEN_ENV: str = _DefaultTokenEnv(_BALE_TOKEN_ENV)


ChatAction = Literal[
    "typing", "upload_photo", "record_video", "upload_video",
    "record_voice", "upload_voice", "choose_sticker",
    "upload_document", "find_location", "record_video_note", "upload_video_note",
]
_BALE_CHAT_ACTIONS = (
    "typing", "upload_photo", "record_video", "upload_video",
    "record_voice", "upload_voice", "choose_sticker",
)
_CHAT_ACTIONS = get_args(ChatAction)
_PERCENT_ESCAPE = re.compile(r"%[0-9A-Fa-f]{2}")
_WIRE_SURROGATE = re.compile(r"[\ud800-\udfff]")


_ReplyMarkup = InlineKeyboard | ReplyKeyboardMarkup | ReplyKeyboardRemove | dict[str, Any]


def _check_location_value(name: str, value: float, minimum: float, maximum: float) -> None:
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        raise TypeError(f"{name} must be an int or float.")
    # A bounded comparison also rejects NaN and infinity.
    if not minimum <= value <= maximum:
        raise ValueError(f"{name} must be between {minimum:g} and {maximum:g}.")


def _check_reply_ids(params: Mapping[str, Any]) -> None:
    for key in ("reply_to_message_id", "message_thread_id"):
        value = params.get(key)
        if value is not None and type(value) is not int:
            raise TypeError(f"{key} must be an integer or None.")


def _telegram_reply_parameters(params: dict[str, Any]) -> dict[str, Any]:
    """Translate legacy typed reply options without mutating the source dictionary."""
    translated = params.copy()
    # Typed text replies use Telegram's current ReplyParameters shape.
    # Do not silently combine caller-supplied native and legacy options.
    has_legacy_reply = "reply_to_message_id" in translated
    has_legacy_allow = "allow_sending_without_reply" in translated
    if "reply_parameters" in translated and (has_legacy_reply or has_legacy_allow):
        raise TypeError("Do not combine reply_parameters with legacy reply options.")
    reply_id = translated.pop("reply_to_message_id", None)
    allow: bool | None = None
    if has_legacy_allow:
        allow = translated.pop("allow_sending_without_reply")
        if type(allow) is not bool:
            raise TypeError("allow_sending_without_reply must be a boolean.")
        if reply_id is None:
            raise ValueError("allow_sending_without_reply requires a reply_to_message_id.")
    if reply_id is not None:
        _check_native_positive_id(reply_id, "reply_to_message_id")
        reply_parameters: dict[str, Any] = {"message_id": reply_id}
        if allow is not None:
            reply_parameters["allow_sending_without_reply"] = allow
        translated["reply_parameters"] = reply_parameters
    return translated


def _transfer_topic_params(
    bot: object, topic: int | None, *, operation: str = "forwarding or copying",
) -> dict[str, int]:
    """Validate an explicit Telegram destination topic, never a source topic."""
    if topic is None:
        return {}
    if _webhook_platform(bot) != "telegram":
        raise TypeError(f"message_thread_id for {operation} is available only on Telegram.")
    _check_native_positive_id(topic, "message_thread_id")
    return {"message_thread_id": topic}


def _transfer_boolean_options(bot: object, **options: bool | None) -> dict[str, bool]:
    result = {}
    for name, value in options.items():
        if value is None:
            continue
        if _webhook_platform(bot) != "telegram":
            raise TypeError(f"{name} for forwarding or copying is available only on Telegram.")
        if type(value) is not bool:
            raise TypeError(f"{name} must be a boolean or None.")
        result[name] = value
    return result


def _administrator_return_bots_options(bot: object, return_bots: bool | None) -> dict[str, bool]:
    if return_bots is None:
        return {}
    if type(return_bots) is not bool:
        raise TypeError("return_bots must be a boolean or None.")
    if _webhook_platform(bot) != "telegram":
        raise TypeError("return_bots for chat administrators is available only on Telegram.")
    return {"return_bots": return_bots}


def _single_transfer_options(
    bot: object, topic: int | None, disable_notification: bool | None, protect_content: bool | None,
) -> dict[str, Any]:
    return {
        **_transfer_topic_params(bot, topic),
        **_transfer_boolean_options(bot, disable_notification=disable_notification, protect_content=protect_content),
    }


_TELEGRAM_MESSAGE_BATCH_MAX = 100


def _snapshot_telegram_message_ids(message_ids: Sequence[int], *, strictly_increasing: bool) -> list[int]:
    if not isinstance(message_ids, Sequence) or isinstance(message_ids, (str, bytes, bytearray, memoryview)):
        raise TypeError("message_ids must be a sequence of integers.")
    snapshot = list(islice(message_ids, _TELEGRAM_MESSAGE_BATCH_MAX + 1))
    if not 1 <= len(snapshot) <= _TELEGRAM_MESSAGE_BATCH_MAX:
        raise ValueError("message_ids must contain 1–100 IDs.")
    previous = 0
    for value in snapshot:
        _check_native_positive_id(value, "message_ids item")
        if strictly_increasing and value <= previous:
            raise ValueError("message_ids must be in strictly increasing order.")
        previous = value
    return snapshot


def _snapshot_media_group(
    bot: object, media: Sequence[AlbumPhoto | AlbumVideo | AlbumDocument | AlbumAudio],
) -> tuple[AlbumPhoto | AlbumVideo | AlbumDocument | AlbumAudio, ...]:
    if not isinstance(media, Sequence) or isinstance(media, (str, bytes, bytearray, memoryview)):
        raise TypeError("media must be a sequence of AlbumPhoto or AlbumVideo items.")
    if _webhook_platform(bot) != "telegram":
        items = tuple(media)
        if any(_extended_album_kind(item) is not None for item in items):
            raise ValueError("Document and audio albums are available only on Telegram.")
        return items
    declared_count = len(media)
    if not 2 <= declared_count <= 10:
        raise ValueError("Telegram media groups require 2 to 10 items.")
    # A custom or changing Sequence can disagree with len(). Snapshot no more
    # than one extra item, before any upload file is opened.
    items = tuple(islice(media, 11))
    if len(items) != declared_count:
        raise ValueError("Telegram media group size changed or does not match the sequence.")
    kinds = {_extended_album_kind(item) for item in items}
    if kinds - {None} and len(kinds) != 1:
        raise ValueError("Telegram document and audio albums must contain only documents or only audio, respectively.")
    return items


def _telegram_link_preview_options(params: dict[str, Any]) -> dict[str, Any]:
    """Translate Telegram's legacy preview flag only for typed text helpers."""
    if "disable_web_page_preview" not in params:
        return params
    if "link_preview_options" in params:
        raise TypeError("Do not combine link_preview_options with disable_web_page_preview.")
    disabled = params["disable_web_page_preview"]
    if type(disabled) is not bool:
        raise TypeError("disable_web_page_preview must be a boolean.")
    translated = params.copy()
    del translated["disable_web_page_preview"]
    translated["link_preview_options"] = {"is_disabled": disabled}
    return translated


def _check_exact_id(value: object, field: str) -> None:
    if type(value) is not int:
        raise TypeError(f"{field} must be an integer.")


def _check_native_positive_id(value: object, field: str) -> None:
    if type(value) is not int:
        raise TypeError(f"{field} must be an integer.")
    if not 0 < value < 2**63:
        raise ValueError(f"{field} must be positive and fit a signed 64-bit integer.")


def _draft_stop_options(can_stop: bool | None, keep_on_stop: bool | None) -> dict[str, bool]:
    result: dict[str, bool] = {}
    for name, value in (("can_stop", can_stop), ("keep_on_stop", keep_on_stop)):
        if value is not None:
            if type(value) is not bool:
                raise TypeError(f"{name} must be a boolean or None.")
            result[name] = value
    if keep_on_stop is True and can_stop is not True:
        raise ValueError("keep_on_stop requires can_stop=True.")
    return result


def _wire_unicode(value: str) -> bool:
    if type(value) is str:
        # Exact ASCII strings cannot contain a surrogate. Scan other ordinary
        # strings without allocating encoded bytes or Python per-character
        # iterator values; retain subclass iteration semantics below.
        return value.isascii() or _WIRE_SURROGATE.search(value) is None
    return not any(0xD800 <= ord(char) <= 0xDFFF for char in value)


def _check_wire_unicode(value: str, field: str) -> None:
    if not _wire_unicode(value):
        raise ValueError(f"{field} must contain valid Unicode text.")


_T = TypeVar("_T")


def _upload_filesystem_call(operation: Callable[[], _T], field: str) -> _T:
    # Native errors carry the source filename (including a private directory).
    # Retain useful standard types and errno without chaining the original.
    try:
        return operation()
    except FileNotFoundError as error:
        sanitized: OSError = FileNotFoundError(error.errno, f"{field} file was not found.")
    except NotADirectoryError as error:
        sanitized = NotADirectoryError(error.errno, f"{field} parent is not a directory.")
    except IsADirectoryError as error:
        sanitized = IsADirectoryError(error.errno, f"{field} must point to a regular local file, not a directory.")
    except PermissionError as error:
        sanitized = PermissionError(error.errno, f"{field} file cannot be accessed.")
    except OSError as error:
        sanitized = OSError(error.errno, f"{field} file could not be inspected or opened.")
    raise sanitized


def _check_upload_path(path: Path, field: str) -> None:
    _check_wire_unicode(path.name, f"{field} filename")
    try:
        os.fsencode(path)
    except UnicodeError:
        encodable = False
    else:
        encodable = True
    if not encodable:
        # Only the basename goes over the wire; the local directory may have
        # filesystem-valid byte escapes, but must be representable locally.
        raise ValueError(f"{field} path cannot be represented in the local filesystem encoding.")
    _check_upload_mode(_upload_filesystem_call(path.stat, field).st_mode, field)


def _check_upload_mode(mode: int, field: str) -> None:
    if stat.S_ISDIR(mode):
        raise IsADirectoryError(f"{field} must point to a regular local file, not a directory.")
    if not stat.S_ISREG(mode):
        raise ValueError(f"{field} must point to a regular local file.")


@contextmanager
def _open_upload_file(path: Path, field: str) -> Iterator[BinaryIO]:
    # Keep preflight and open aimed at the same path even if another thread
    # changes the process working directory. Do not resolve symlinks.
    anchored = _upload_filesystem_call(path.absolute, field)
    _check_upload_path(anchored, field)
    with _upload_filesystem_call(lambda: _open_upload_stream(anchored), field) as stream:
        # The path's preflight may no longer describe the opened file.
        opened_mode = _upload_filesystem_call(lambda: os.fstat(stream.fileno()), field).st_mode
        _check_upload_mode(opened_mode, field)
        yield stream


def _check_file_reference(value: object, field: str) -> None:
    if not isinstance(value, str):
        raise TypeError(f"{field} must be a string.")
    if not value.strip() or value.lstrip().casefold().startswith("attach://"):
        raise ValueError(f"{field} must be a nonblank file ID or URL, not an attachment placeholder.")
    _check_wire_unicode(value, field)


def _check_download_file_id(value: str) -> None:
    _check_file_reference(value, "file_id")
    if _is_http_file_url(value):
        raise ValueError("file_id must be a Bale file ID, not a download URL.")


def _check_download_parameters(file_id: str, destination: Path | str, max_size: int | None) -> None:
    """Validate the pure download arguments, without filesystem or network access."""
    _check_download_file_id(file_id)
    _check_download_destination_parameters(destination, max_size)


def _check_download_destination_parameters(destination: Path | str, max_size: int | None) -> None:
    if not isinstance(destination, (Path, str)):
        raise TypeError("destination must be a pathlib.Path or a string.")
    if not str(destination).strip() or "\0" in str(destination):
        raise ValueError("destination must be a valid, nonblank local file path.")
    if max_size is not None and (type(max_size) is not int or max_size < 0):
        raise ValueError("max_size must be a non-negative integer.")


def _checked_download_target(destination: Path | str) -> Path:
    """Read-only preflight of a native download destination."""
    # Anchor before any await. Unlike resolve(), absolute() leaves a final
    # symlink intact for the no-overwrite check and preserves path semantics.
    target = Path(destination).absolute()
    try:
        os.fsencode(target)
    except UnicodeError:
        encoding_valid = False
    else:
        encoding_valid = True
    if not encoding_valid:
        # Do not keep a codec exception that contains the private path.
        raise ValueError("destination cannot be represented in the local filesystem encoding.")
    if target.is_symlink() or target.exists():
        raise FileExistsError(target)
    parent = target.parent
    while True:
        try:
            parent_mode = parent.stat().st_mode
        except FileNotFoundError:
            # A missing directory can be created after response validation,
            # but mkdir cannot replace an existing link to a missing target,
            # including one above an otherwise missing chain of directories.
            if parent.is_symlink():
                raise NotADirectoryError(
                    ENOTDIR, "Download destination parent is a dangling symlink.", parent,
                ) from None
            if parent == parent.parent:
                raise
            parent = parent.parent
        else:
            if not stat.S_ISDIR(parent_mode):
                raise NotADirectoryError(
                    ENOTDIR, "Download destination parent is not a directory.", parent,
                )
            break

    return target


def _remote_file_parts(value: object) -> list[str] | None:
    if not isinstance(value, str) or not value.strip() or "\\" in value or not _wire_unicode(value):
        return None
    parts = value.split("/")
    return None if any(part in {"", ".", ".."} for part in parts) else parts


def _file_download_retry_after(response: httpx.Response) -> int | None:
    if response.status_code not in {429, 503}:
        return None
    delay = response.headers.get("Retry-After", "").strip()
    if not delay.isascii() or not delay.isdecimal():
        return None
    # Match APIError's positive delay-seconds contract. Do not interpret dates,
    # combined fields or huge numbers from the server.
    delay = delay.lstrip("0")
    return int(delay) if 0 < len(delay) <= 10 else None


# A diagnostic must not add dynamic hooks to a failed response from an
# injected client. These built-in descriptors let the optional hint inspect
# known instance storage without calling Response/Headers accessors. Unknown
# HTTPX representations remain supported by the old error path, without a hint.
_HTTPX_RESPONSE_CLASS = httpx.Response
_HTTPX_HEADERS_CLASS = httpx.Headers
_NATIVE_TYPE_DICT = type.__dict__["__dict__"]
_NATIVE_TYPE_MRO = type.__dict__["__mro__"]
_HTTPX_RESPONSE_STORAGE = _NATIVE_TYPE_DICT.__get__(_HTTPX_RESPONSE_CLASS).get("__dict__")
_HTTPX_HEADERS_STORAGE = _NATIVE_TYPE_DICT.__get__(_HTTPX_HEADERS_CLASS).get("__dict__")
_HTTPX_HEADERS_RAW = _NATIVE_TYPE_DICT.__get__(_HTTPX_HEADERS_CLASS).get("raw")
_HTTPX_RESPONSE_JSON = _NATIVE_TYPE_DICT.__get__(_HTTPX_RESPONSE_CLASS).get("json")
_HTTPX_RESPONSE_CONTENT = _NATIVE_TYPE_DICT.__get__(_HTTPX_RESPONSE_CLASS).get("content")
_NATIVE_JSON_LOADS = json.loads
_NATIVE_JSON_DECODER = json.JSONDecoder


def _httpx_error_storage(
    value: object, cls: type, storage_descriptor: object,
    *, instance_fields: tuple[str, ...], extra_members: dict[str, object],
) -> dict[str, object] | None:
    if type(value) is not cls or type(storage_descriptor) is not GetSetDescriptorType:
        return None
    expected = {"__dict__": storage_descriptor, "__getattribute__": object.__getattribute__,
                **extra_members}
    # Both class and instance checks avoid descriptor execution, including a
    # metaclass overlay. A class-level field or custom lookup is ineligible.
    absent = {"__getattr__", *instance_fields}
    wanted = set(expected) | absent
    members: dict[str, object] = {}
    for entry in _NATIVE_TYPE_MRO.__get__(cls):
        for key, member in _NATIVE_TYPE_DICT.__get__(entry).items():
            if type(key) is not str:
                return None
            if key in wanted and key not in members:
                members[key] = member
    if any(key in members for key in absent):
        return None
    if any(key not in members or members[key] is not member for key, member in expected.items()):
        return None
    storage = storage_descriptor.__get__(value, cls)
    if type(storage) is not dict:
        return None
    snapshot: dict[str, object] = {}
    for key, member in dict.items(storage):
        if type(key) is not str:
            return None
        if key in extra_members or key in {"__getattribute__", "__getattr__", "__dict__"}:
            return None
        if key in instance_fields:
            snapshot[key] = member
    return snapshot if len(snapshot) == len(instance_fields) else None


def _native_httpx_buffered_json_response(response: httpx.Response) -> bool:
    """Use new JSON decoder options only on the original buffered parser."""
    if (httpx.Response is not _HTTPX_RESPONSE_CLASS or type(response) is not _HTTPX_RESPONSE_CLASS
            or type(_HTTPX_RESPONSE_JSON) is not FunctionType
            or _HTTPX_RESPONSE_JSON.__module__ != "httpx._models"
            or _HTTPX_RESPONSE_JSON.__qualname__ != "Response.json"
            or _HTTPX_RESPONSE_JSON.__globals__.get("jsonlib") is not json
            or type(_HTTPX_RESPONSE_CONTENT) is not property
            or type(_HTTPX_RESPONSE_CONTENT.fget) is not FunctionType
            or _HTTPX_RESPONSE_CONTENT.fget.__module__ != "httpx._models"
            or _HTTPX_RESPONSE_CONTENT.fget.__qualname__ != "Response.content"
            or json.loads is not _NATIVE_JSON_LOADS or json.JSONDecoder is not _NATIVE_JSON_DECODER):
        return False
    try:
        fields = _httpx_error_storage(
            response, _HTTPX_RESPONSE_CLASS, _HTTPX_RESPONSE_STORAGE,
            instance_fields=("_content",),
            extra_members={"json": _HTTPX_RESPONSE_JSON, "content": _HTTPX_RESPONSE_CONTENT},
        )
    except (AttributeError, KeyError, RuntimeError, TypeError):
        return False
    return fields is not None and type(fields["_content"]) is bytes


def _reported_http_retry_after_seconds(response: httpx.Response) -> int | None:
    """Read a single positive delay-seconds header; never infer a retry policy."""
    if (httpx.Response is not _HTTPX_RESPONSE_CLASS or httpx.Headers is not _HTTPX_HEADERS_CLASS
            or type(_HTTPX_HEADERS_RAW) is not property):
        return None
    try:
        fields = _httpx_error_storage(
            response, _HTTPX_RESPONSE_CLASS, _HTTPX_RESPONSE_STORAGE,
            instance_fields=("status_code", "headers"), extra_members={},
        )
        if fields is None:
            return None
        status = fields["status_code"]
        if type(status) is not int or status not in {429, 503}:
            return None
        header_fields = _httpx_error_storage(
            fields["headers"], _HTTPX_HEADERS_CLASS, _HTTPX_HEADERS_STORAGE,
            instance_fields=("_list",), extra_members={"raw": _HTTPX_HEADERS_RAW},
        )
        if header_fields is None:
            return None
        entries = header_fields["_list"]
        if type(entries) is not list:
            return None
        reported: bytes | None = None
        # HTTPX 0.28/0.29 retain (original, normalized, value) byte triples.
        # Do not call raw(), iterate another type, or decode arbitrary data.
        for item in entries:
            if type(item) is not tuple or len(item) != 3:
                return None
            original, name, value = item
            if (type(original) is not bytes or type(name) is not bytes or type(value) is not bytes
                    or original.lower() != name):
                return None
            if name == b"retry-after":
                if reported is not None:
                    return None
                reported = value
    except (AttributeError, KeyError, RuntimeError, TypeError):
        # Optional diagnostic only: malformed/custom storage cannot replace
        # the existing provider APIError or lose its original retry metadata.
        return None
    if reported is None:
        return None
    delay = reported.strip(b" \t")
    if not delay.isdigit():
        return None
    delay = delay.lstrip(b"0")
    return int(delay) if 0 < len(delay) <= 10 else None


def _normalized_download_length(value: str) -> str:
    """Compare HTTP length declarations without converting unbounded integers."""
    expected = None
    for declaration in value.split(","):
        decimal = declaration.strip(" 	")
        if not decimal.isascii() or not decimal.isdecimal():
            raise ResponseError("File download returned an invalid Content-Length.")
        normalized = decimal.lstrip("0") or "0"
        if expected is not None and normalized != expected:
            raise ResponseError("File download returned conflicting Content-Length values.")
        expected = normalized
    # split() always produces at least one declaration for validation above.
    assert expected is not None
    return expected


def _check_file_download_status(
    status: int, *, retry_after: int | None = None, http_retry_after_seconds: int | None = None,
) -> None:
    if status in {404, 410}:
        raise FileUnavailableError(status, None, "Bale file is unavailable.")
    if not 200 <= status < 300:
        raise APIError(status, None, "Bale file download failed.", retry_after=retry_after,
                       http_retry_after_seconds=http_retry_after_seconds)
    if status != 200:
        raise ResponseError(f"Expected a complete file download (HTTP 200), got HTTP {status}.")


_FILE_GZIP_CHUNK_SIZE = 64 * 1024


async def _file_download_chunks(response: httpx.Response, encoding: str) -> AsyncIterator[bytes]:
    if encoding not in {"gzip", "x-gzip"} or response.is_stream_consumed:
        # Keep HTTPX semantics for other codings and custom preloaded responses:
        # we cannot validate framing once the encoded bytes are gone.
        async for decoded in response.aiter_bytes():
            yield decoded
        return

    # HTTPX's gzip flush does not require the gzip trailer to have arrived.
    # Inspect the raw stream so a consistent HTTP length alone cannot let a
    # truncated gzip representation be published as a complete local file.
    decoder = zlib.decompressobj(16 + zlib.MAX_WBITS)
    try:
        async for raw in response.aiter_raw():
            view = memoryview(raw)
            for start in range(0, len(view), _FILE_GZIP_CHUNK_SIZE):
                pending: bytes | memoryview = view[start:start + _FILE_GZIP_CHUNK_SIZE]
                while True:
                    if decoder.eof:
                        decoder = zlib.decompressobj(16 + zlib.MAX_WBITS)
                    decoded = decoder.decompress(pending, _FILE_GZIP_CHUNK_SIZE)
                    # At eof, zlib verified the member checksum and size. Any
                    # remaining wire bytes must begin another complete member.
                    pending = decoder.unused_data if decoder.eof else decoder.unconsumed_tail
                    if decoded:
                        yield decoded
                    if not pending and (decoder.eof or len(decoded) < _FILE_GZIP_CHUNK_SIZE):
                        break
    except zlib.error:
        # Do not retain input-bearing diagnostics from a decoder.
        pass
    else:
        if decoder.eof:
            return
    raise ResponseError("File download returned an invalid or incomplete gzip response.")


_TELEGRAM_CHAT_PERMISSION_FIELDS = frozenset((
    "can_send_messages", "can_send_audios", "can_send_documents", "can_send_photos",
    "can_send_videos", "can_send_video_notes", "can_send_voice_notes", "can_send_polls",
    "can_send_other_messages", "can_add_web_page_previews", "can_react_to_messages",
    "can_edit_tag", "can_change_info", "can_invite_users", "can_pin_messages", "can_manage_topics",
))


def _check_native_telegram_chat_target(bot: object, target: object, field: str = "chat_id") -> None:
    """Reject ambiguous native typed Telegram targets without coercion."""
    if _webhook_platform(bot) != "telegram":
        return
    if type(target) is int:
        if target == 0:
            raise ValueError(f"{field} must not be zero.")
        if abs(target) < 2**52:
            return
    elif type(target) is str:
        # Keep supported decimal-string spellings (including leading zeros)
        # but cap raw size and compare only the significant digits.
        if len(target) <= 64:
            if re.fullmatch(r"@[A-Za-z0-9_]{1,32}", target):
                return
            digits = target.removeprefix("-")
            if digits.isascii() and digits.isdecimal():
                significant = digits.lstrip("0")
                if not significant:
                    raise ValueError(f"{field} must not be zero.")
                if len(significant) <= 16 and int(significant) < 2**52:
                    return
            if target.startswith("+") and target[1:] and all(char == "0" for char in target[1:]):
                raise ValueError(f"{field} must not be zero.")
    else:
        raise TypeError(f"{field} must be a plain integer or string.")
    raise ValueError(f"{field} must be a bounded Telegram identifier or @username.")


def _check_telegram_member_target(chat_id: object, user_id: object) -> None:
    if type(chat_id) is int:
        if chat_id == 0 or abs(chat_id) >= 2**52:
            raise ValueError("chat_id must be a nonzero Telegram identifier.")
    elif type(chat_id) is str:
        # Plain username or bounded decimal address, without coercion.
        if not re.fullmatch(r"@[A-Za-z0-9_]{1,32}", chat_id):
            if (not re.fullmatch(r"-?[1-9][0-9]{0,15}", chat_id)
                    or abs(int(chat_id)) >= 2**52):
                raise ValueError("chat_id must be a Telegram identifier or @username.")
    else:
        raise TypeError("chat_id must be a plain integer or string.")
    if type(user_id) is not int:
        raise TypeError("user_id must be an integer.")
    if not 0 < user_id < 2**52:
        raise ValueError("user_id must be a positive Telegram identifier.")


def _check_telegram_finite_until_date(until_date: int) -> None:
    _check_exact_id(until_date, "until_date")
    now = time()
    # Telegram interprets durations outside 30 seconds to 366 days as
    # indefinite. Give the local clock check a conservative margin.
    if not now + 60 <= until_date <= now + 366 * 86400 - 60:
        raise ValueError("until_date must be safely within the next 366 days and at least 60 seconds away.")


def _snapshot_telegram_chat_permissions(permissions: object) -> dict[str, bool]:
    if type(permissions) is not dict:
        raise TypeError("Telegram permissions must be a plain dictionary.")
    if len(permissions) != len(_TELEGRAM_CHAT_PERMISSION_FIELDS):
        raise ValueError("Telegram restrictions require all 16 supported permission flags.")
    try:
        # Bound actual materialization even if another thread changes the
        # caller's dict after len(). Never hash a custom key into a new mapping.
        rows = tuple(islice(dict.items(permissions), len(_TELEGRAM_CHAT_PERMISSION_FIELDS) + 1))
    except RuntimeError:
        raise ValueError("Telegram permissions changed during inspection.") from None
    if (len(rows) != len(_TELEGRAM_CHAT_PERMISSION_FIELDS)
            or any(type(key) is not str for key, _ in rows)
            or {key for key, _ in rows} != _TELEGRAM_CHAT_PERMISSION_FIELDS):
        raise ValueError("Telegram restrictions require all 16 supported permission flags.")
    if any(type(value) is not bool for _, value in rows):
        raise TypeError("Telegram permission flags must be booleans.")
    return dict(rows)


def _check_chat_target(value: object, field: str = "chat_id") -> None:
    if isinstance(value, bool) or not isinstance(value, (int, str)):
        raise TypeError(f"{field} must be an integer or a string.")
    if isinstance(value, str):
        if not value.strip():
            raise ValueError(f"{field} must not be blank.")
        _check_wire_unicode(value, field)


def _matches_media_destination(target: int | str, received: int) -> bool:
    if isinstance(target, int):
        return target == received
    digits = str.removeprefix(target, "-")
    if not digits.isascii() or not digits.isdecimal():
        return True  # A username/address does not establish a numeric chat ID.
    # Preserve the request's original string and compare without parsing an
    # arbitrarily large value from configuration as a Python integer.
    magnitude = digits.lstrip("0") or "0"
    canonical = "-" + magnitude if str.startswith(target, "-") and magnitude != "0" else magnitude
    return str(received) == canonical


def _matches_typed_destination(bot: object, target: int | str, received: int) -> bool:
    if _webhook_platform(bot) == "telegram" and (
        type(received) is not int or received == 0 or abs(received) >= 2**52
    ):
        return False
    return _matches_media_destination(target, received)


def _check_topic_chat(value: object) -> None:
    _check_chat_target(value)
    if isinstance(value, str):
        digits = value.removeprefix("-")
        if not digits.isascii() or not digits.isdecimal():
            raise ValueError("chat_id must identify a numeric chat for this topic operation.")


def _check_admin_text(value: object, field: str, max_chars: int, *, empty: bool, nonblank: bool) -> None:
    if not isinstance(value, str):
        raise TypeError(f"{field} must be a string.")
    minimum = 0 if empty else 1
    if not minimum <= len(value) <= max_chars:
        raise ValueError(f"{field} must contain {minimum}–{max_chars} characters.")
    if nonblank and value and not value.strip():
        raise ValueError(f"{field} must not be whitespace only.")
    _check_wire_unicode(value, field)


def _validate_profile_value(
    value: object, field: Literal["name", "description", "short_description"], *, telegram: bool,
) -> None:
    """Shared local profile limits; no language lookup or remote state check."""
    if field == "name":
        _check_admin_text(value, field, 64, empty=telegram, nonblank=True)
    elif field == "description":
        _check_admin_text(value, field, 512, empty=True, nonblank=False)
    else:
        _check_admin_text(value, field, 120 if telegram else 255, empty=True, nonblank=False)


def _add_cleanup_note(error: BaseException, note: str) -> None:
    # A custom exception may reject notes; annotation must never obscure it.
    try:
        BaseException.add_note(error, note)
    except Exception:
        pass


class BatoonError(Exception):
    """Base error for Batoon clients."""


class NetworkError(BatoonError):
    """The request did not receive an HTTP response."""


class ResponseError(BatoonError):
    """The provider returned a response outside the expected format."""


def _file_metadata(result: object, method: str, *, exact: bool = False) -> File:
    """Decode reported File fields; preserve the legacy getFile adapter path."""
    if (exact and (type(result) is not dict or any(type(key) is not str for key in result))
            or not isinstance(result, dict)):
        raise ResponseError(f"{method} did not return file metadata.")
    returned_id = result.get("file_id")
    unique_id = result.get("file_unique_id")
    if ((exact and (type(returned_id) is not str or type(unique_id) is not str))
            or not isinstance(returned_id, str) or not isinstance(unique_id, str)
            or not returned_id.strip() or not unique_id.strip()
            or returned_id.lstrip().casefold().startswith("attach://")
            or _is_http_file_url(returned_id)
            or not _wire_unicode(returned_id) or not _wire_unicode(unique_id)):
        raise ResponseError(f"{method} did not return the required file identifiers.")
    size = result.get("file_size")
    path = result.get("file_path")
    return File(
        file_id=returned_id,
        file_unique_id=unique_id,
        file_size=size if (type(size) is int and size >= 0
                           and (not exact or size < 2**52)) else None,
        file_path=path if ((not exact or type(path) is str) and isinstance(path, str)
                           and _remote_file_parts(path) is not None) else None,
        raw=result,
    )


def _check_sent_topic(method: str, raw: object, expected: object) -> None:
    if type(expected) is not int or not isinstance(raw, dict):
        return
    # Some responses omit this optional field; only explicit, non-null evidence
    # can contradict the requested topic.
    returned = dict.get(raw, "message_thread_id")
    if returned is not None and (type(returned) is not int or returned != expected):
        raise ResponseError(f"{method} returned a message outside the requested topic.")


class APIError(BatoonError):
    """The provider rejected the request.

    migrate_to_chat_id is a reported Telegram migration hint on the native
    typed request path, not a verified destination or permission to resend.
    Batoon does not automatically retarget, retry or update stored chat IDs.

    http_retry_after_seconds separately reports a single positive HTTP
    Retry-After delay (up to ten significant decimal digits) on native
    private API requests and file downloads returning HTTP 429 or 503.
    Absent, duplicate, zero, malformed, excessive or HTTP-date values are
    unknown (None). This does not replace retry_after or change polling,
    imply that resending is safe, or guarantee when service will resume.
    """

    def __init__(
        self, status_code: int, error_code: int | None, description: str, *, retry_after: int | None = None,
        migrate_to_chat_id: int | None = None,
        http_retry_after_seconds: int | None = None,
    ):
        self.status_code = status_code
        self.error_code = error_code
        self.description = description
        self.retry_after: int | None = retry_after if type(retry_after) is int and retry_after > 0 else None
        self.migrate_to_chat_id: int | None = (
            migrate_to_chat_id if type(migrate_to_chat_id) is int
            and migrate_to_chat_id != 0 and abs(migrate_to_chat_id) < 2**52 else None
        )
        self.http_retry_after_seconds: int | None = (
            http_retry_after_seconds if type(http_retry_after_seconds) is int
            and 0 < http_retry_after_seconds <= 9_999_999_999
            and type(status_code) is int and status_code in {429, 503} else None
        )
        super().__init__(description)


class FileUnavailableError(APIError):
    """Bale reported that a remote file is unavailable."""


class FileTooLargeError(BatoonError):
    """A download exceeded the configured byte limit."""

    def __init__(self, max_size: int, received_size: int) -> None:
        self.max_size = max_size
        self.received_size = received_size
        super().__init__(f"File download exceeded the {max_size}-byte limit.")


def _is_webhook_endpoint(url: str, *, platform: Literal["bale", "telegram"] = "bale") -> bool:
    _validate_bot_platform(platform)
    # urlsplit removes some controls before splitting and accepts fragments/userinfo.
    # Validate the original text so the exact outgoing value cannot differ from it.
    if (not url or "\\" in url or "#" in url
            or any(char.isspace() or ord(char) < 0x20 or 0x7F <= ord(char) <= 0x9F
                   or 0xD800 <= ord(char) <= 0xDFFF for char in url)):
        return False
    try:
        parsed = urlsplit(url)
        if (parsed.scheme != "https" or not parsed.hostname or parsed.username is not None
                or parsed.password is not None or parsed.netloc.endswith(":")):
            return False
        if parsed.netloc.startswith("["):
            suffix = parsed.netloc.partition("]")[2]
            if suffix and not suffix.startswith(":"):
                return False
        supported_ports = (None, 443, 80, 88, 8443) if platform == "telegram" else (None, 443, 88)
        return parsed.port in supported_ports
    except ValueError:
        return False


def _webhook_info(
    result: object, *, platform: Literal["bale", "telegram"] = "bale",
    include_diagnostics: bool = False,
) -> WebhookInfo:
    _validate_bot_platform(platform)
    url = result.get("url") if isinstance(result, dict) else None
    if not isinstance(url, str) or (url != "" and not _is_webhook_endpoint(url, platform=platform)):
        raise ResponseError("getWebhookInfo did not return a valid webhook URL string.")
    # Keep polling's existing URL-only check and legacy adapter semantics.
    # These fields are opt-in only for the public status read, and never
    # infer health from missing or malformed provider diagnostic values.
    if not include_diagnostics or platform != "telegram" or type(result) is not dict:
        return WebhookInfo(url=url, platform=platform)
    diagnostics: dict[str, int] = {}
    try:
        for key, value in dict.items(result):
            # Do not resolve custom dictionary methods or compare custom keys.
            if (type(key) is str and key in {
                "pending_update_count", "last_error_date", "last_synchronization_error_date",
            } and type(value) is int and value >= 0):
                diagnostics[key] = value
    except RuntimeError:
        # An adapter's changing dictionary is not diagnostic evidence.
        diagnostics.clear()
    return WebhookInfo(
        url=url, platform=platform,
        pending_update_count=diagnostics.get("pending_update_count"),
        last_error_date=diagnostics.get("last_error_date"),
        last_synchronization_error_date=diagnostics.get("last_synchronization_error_date"),
    )


_MAX_UPDATE_BATCH = 100


def _check_update_batch_size(result: object, limit: int) -> None:
    # Count every returned row, even identical replays or malformed rows. The
    # whole result must be rejected before validation, binding or dispatch.
    if isinstance(result, list) and len(result) > limit:
        raise ResponseError(f"getUpdates returned more than {limit} updates.")


def _validated_update_batch(result: object) -> list[dict[str, Any]]:
    """Validate the complete batch before callers route or acknowledge any update."""
    if not isinstance(result, list):
        raise ResponseError("getUpdates did not return an array of updates.")
    seen: dict[int, dict[str, Any]] = {}
    for item in result:
        problem = _raw_update_problem(item)
        if problem:
            raise ResponseError(f"getUpdates returned {problem}.")
        previous = seen.setdefault(item["update_id"], item)
        if previous is not item:
            # Polling already skips identical replays. A conflicting repeat must
            # not silently consume a different event when that cursor advances.
            # JSON comparison ignores key order but keeps bools distinct from ints.
            try:
                identical = json.dumps(previous, sort_keys=True, allow_nan=False) == json.dumps(
                    item, sort_keys=True, allow_nan=False,
                )
            except (TypeError, ValueError, RecursionError):
                identical = False
            if not identical:
                raise ResponseError("getUpdates returned conflicting events with the same update identifier.")
    return result


def _unique_json_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("An API JSON object contained an ambiguous repeated field.")
        result[key] = value
    return result


def _reject_update_json_constant(_value: str) -> None:
    """Reject the non-JSON NaN/Infinity tokens accepted by Python by default."""
    raise ValueError("An update response contained an invalid JSON constant.")

def _validate_private_payload(params: Mapping[str, Any]) -> None:
    failure: type[TypeError] | type[ValueError] | None = None
    try:
        # A caller may use raw nested markup with typed media/contact helpers.
        # Reject malformed wire values before HTTPX can expose the whole JSON in an encoding error.
        json.dumps(params, ensure_ascii=False, allow_nan=False).encode("utf-8")
    except TypeError:
        failure = TypeError
    except (ValueError, RecursionError, OverflowError):
        failure = ValueError
    if failure is not None:
        # The encoder exception can hold the private request body in .object or its traceback.
        raise failure("Typed API parameters must be valid UTF-8 JSON.")


def _redact_token_echo(description: str, token: str, path_token: str) -> str:
    encoded = {path_token, quote(token, safe="")} - {token}
    description = description.replace(token, "[redacted]")
    if not encoded:
        return description
    # Hex letters in URL escapes are case-insensitive; the secret itself is not.
    # A same-length search copy keeps unrelated escapes unchanged in the returned text.
    search = _PERCENT_ESCAPE.sub(lambda match: match[0].upper(), description)
    parts: list[str] = []
    cursor = 0
    positions = {form: offset for form in encoded if (offset := search.find(form)) != -1}
    while positions:
        form, position = min(positions.items(), key=lambda pair: (pair[1], -len(pair[0])))
        parts.extend((description[cursor:position], "[redacted]"))
        cursor = position + len(form)
        for variant, offset in list(positions.items()):
            if offset < cursor:
                next_offset = search.find(variant, cursor)
                if next_offset == -1:
                    del positions[variant]
                else:
                    positions[variant] = next_offset
    parts.append(description[cursor:])
    return "".join(parts)


def _validated_bot_token(token: str) -> str:
    if not isinstance(token, str):
        raise TypeError("Bot token must be a string.")
    token = token.strip()
    if not token:
        raise ValueError("A bot token is required.")
    if (not _wire_unicode(token) or any(char in "/\\?#" or char.isspace() or ord(char) < 0x20
                                        or 0x7F <= ord(char) <= 0x9F for char in token)):
        raise ValueError("Bot token must be a single path value, not a URL or text with control characters.")
    return token


def _validate_bot_platform(platform: Literal["bale", "telegram"]) -> None:
    if type(platform) is not str or platform not in ("bale", "telegram"):
        raise ValueError("Bot platform must be 'bale' or 'telegram'.")


def _webhook_platform(bot: object) -> Literal["bale", "telegram"]:
    # Native bots select a platform at construction. Read the stored value from
    # Bot's instance dictionary without invoking a subclass property/override.
    # Structural adapters and legacy subclasses that omit it remain Bale-only.
    if not issubclass(type(bot), Bot):
        return "bale"
    storage = Bot.__dict__["__dict__"].__get__(bot, Bot)
    for key, value in dict.items(storage):
        if type(key) is str and key == "_platform":
            _validate_bot_platform(value)
            return "telegram" if value == "telegram" else "bale"
    return "bale"


_TELEGRAM_COMMAND_MENU_MAX = 100


def _validate_command_menu_entry(name: str, description: str, *, telegram: bool) -> None:
    """Shared local entry validation for publication and exact menu comparison."""
    if telegram:
        if re.fullmatch(r"[a-z0-9_]{1,32}", name) is None:
            raise ValueError("Telegram command names must contain 1–32 lowercase ASCII letters, digits, or underscores.")
    elif (not 2 <= len(name) <= 32 or not name.isascii()
          or not all(char.isalnum() or char == "_" for char in name)):
        raise ValueError("Command names must contain 2–32 ASCII letters, digits, or underscores.")
    if not 1 <= len(description) <= 256 or not description.strip():
        raise ValueError("Command descriptions must contain 1–256 characters and not be blank.")
    if any(0xD800 <= ord(char) <= 0xDFFF for char in description):
        raise ValueError("Command descriptions must contain valid Unicode.")


def _telegram_language_options(bot: object, language_code: str | None) -> dict[str, str]:
    if language_code is None:
        return {}
    if _webhook_platform(bot) != "telegram":
        raise ValueError("language_code for bot profiles and command menus is available only for Telegram.")
    if type(language_code) is not str:
        raise TypeError("language_code must be a string or None.")
    if language_code and re.fullmatch(r"[a-z]{2}", language_code) is None:
        raise ValueError("language_code must be two lowercase ASCII letters or empty.")
    return {"language_code": language_code}


def _telegram_command_scope(bot: object, scope: dict[str, Any] | None) -> dict[str, Any]:
    if scope is None:
        return {}
    if _webhook_platform(bot) != "telegram":
        raise ValueError("Command menu scope is available only for Telegram.")
    if type(scope) is not dict:
        raise TypeError("Command scope must be a plain dictionary or None.")
    try:
        # A scope has at most three fields. Check safe key types before hashing
        # or looking up caller-provided keys; keep a bounded detached snapshot.
        items = tuple(islice(dict.items(scope), 4))
    except RuntimeError:
        items = ()
    if not 1 <= len(items) <= 3 or any(type(key) is not str for key, _ in items):
        raise ValueError("Command scope must contain only the documented fields.")
    snapshot = dict(items)
    kind = snapshot.get("type")
    if type(kind) is not str:
        raise ValueError("Command scope requires a documented type.")
    if kind in ("default", "all_private_chats", "all_group_chats", "all_chat_administrators"):
        fields = {"type"}
    elif kind in ("chat", "chat_administrators"):
        fields = {"type", "chat_id"}
    elif kind == "chat_member":
        fields = {"type", "chat_id", "user_id"}
    else:
        raise ValueError("Command scope requires a documented type.")
    if snapshot.keys() != fields:
        raise ValueError("Command scope must contain exactly the required fields.")
    if "chat_id" in fields:
        chat_id = snapshot["chat_id"]
        valid_id = type(chat_id) is int and chat_id != 0 and abs(chat_id) < 2**52
        valid_name = type(chat_id) is str and re.fullmatch(r"@[A-Za-z0-9_]{1,32}", chat_id) is not None
        if not (valid_id or valid_name):
            raise ValueError("Command scope chat_id must be a nonzero Telegram integer ID or @username.")
    if "user_id" in fields:
        user_id = snapshot["user_id"]
        if type(user_id) is not int or not 0 < user_id < 2**52:
            raise ValueError("Command scope user_id must be a positive Telegram integer ID.")
    return {"scope": snapshot}


def _telegram_menu_button_target(bot: object, chat_id: int | None) -> dict[str, int]:
    if _webhook_platform(bot) != "telegram":
        raise ValueError("Chat menu buttons are available only for Telegram.")
    if chat_id is None:
        return {}
    _check_exact_id(chat_id, "chat_id")
    if not 0 < chat_id < 2**52:
        raise ValueError("chat_id must be a positive bounded Telegram private chat ID.")
    return {"chat_id": chat_id}


def _telegram_invite_options(
    *, name: str | None, expire_date: int | None,
    member_limit: int | None, creates_join_request: bool | None,
) -> dict[str, Any]:
    params: dict[str, Any] = {}
    if name is not None:
        if type(name) is not str:
            raise TypeError("name must be a plain string or None.")
        _check_admin_text(name, "name", 32, empty=True, nonblank=False)
        params["name"] = name
    if expire_date is not None:
        _check_exact_id(expire_date, "expire_date")
        if not time() < expire_date < 2**63:
            raise ValueError("expire_date must be a future Unix timestamp in seconds.")
        params["expire_date"] = expire_date
    if member_limit is not None:
        _check_exact_id(member_limit, "member_limit")
        if not 1 <= member_limit <= 99999:
            raise ValueError("member_limit must be between 1 and 99999.")
        params["member_limit"] = member_limit
    if creates_join_request is not None:
        if type(creates_join_request) is not bool:
            raise TypeError("creates_join_request must be a boolean or None.")
        if creates_join_request and member_limit is not None:
            raise ValueError("A join-request invite link cannot have member_limit.")
        params["creates_join_request"] = creates_join_request
    return params


def _telegram_available_reactions(values: object) -> tuple[ReactionType, ...] | None:
    if type(values) is not list or len(values) > 128:
        return None
    snapshot = tuple(islice(values, 129))
    if len(snapshot) > 128:
        return None
    parsed: list[ReactionType] = []
    for value in snapshot:
        item = ReactionType._from_optional_dict(value)
        if item is None:
            return None
        parsed.append(item)
    return tuple(parsed)


def _telegram_live_location_options(
    bot: object, *, live_period: int | None, heading: int | None,
    proximity_alert_radius: int | None,
) -> dict[str, int]:
    """Validate explicit outgoing live-location fields without starting tracking."""
    values = {"live_period": live_period, "heading": heading,
              "proximity_alert_radius": proximity_alert_radius}
    options: dict[str, int] = {}
    if all(value is None for value in values.values()):
        return options
    if _webhook_platform(bot) != "telegram":
        raise ValueError("Live-location options are available only for Telegram.")
    for name, value in values.items():
        if value is not None:
            if type(value) is not int:
                raise TypeError(f"{name} must be an integer.")
            options[name] = value
    if live_period is None:
        raise ValueError("heading and proximity_alert_radius require an explicit live_period.")
    if not (60 <= live_period <= 86400 or live_period == 0x7FFFFFFF):
        raise ValueError("live_period must be 60 to 86400 seconds or 2147483647.")
    if heading is not None and not 1 <= heading <= 360:
        raise ValueError("heading must be between 1 and 360 degrees.")
    if proximity_alert_radius is not None and not 1 <= proximity_alert_radius <= 100000:
        raise ValueError("proximity_alert_radius must be between 1 and 100000 meters.")
    return options


def _telegram_allowed_updates(
    bot: object, value: list[str] | tuple[str, ...] | None,
) -> tuple[str, ...] | None:
    """Snapshot an explicit Telegram update subscription without any I/O."""
    if value is None:
        return None
    if _webhook_platform(bot) != "telegram":
        raise ValueError("allowed_updates is available only for Telegram.")
    if type(value) not in (list, tuple):
        raise TypeError("allowed_updates must be a plain list or tuple of event names, or None.")
    if len(value) > 64:
        raise ValueError("allowed_updates supports at most 64 event names.")
    # Bound the snapshot even if a native mutable list grows after len().
    snapshot = tuple(islice(value, 65))
    if len(snapshot) > 64:
        raise ValueError("allowed_updates supports at most 64 event names.")
    seen: set[str] = set()
    for name in snapshot:
        if type(name) is not str:
            raise TypeError("allowed_updates event names must be plain strings.")
        if re.fullmatch(r"[a-z][a-z0-9_]{0,63}", name) is None:
            raise ValueError("allowed_updates event names must be nonempty lowercase ASCII identifiers.")
        if name in seen:
            raise ValueError("allowed_updates event names must be distinct.")
        seen.add(name)
    return snapshot


class Bot:
    def __init__(
        self, token: str, *, http_client: httpx.AsyncClient | None = None,
        platform: Literal["bale", "telegram"] = "bale",
    ):
        _validate_bot_platform(platform)
        token = _validated_bot_token(token)

        if (issubclass(type(http_client), httpx.Client)
                or (isinstance(http_client, type) and issubclass(http_client, httpx.Client))
                or (isinstance(http_client, type) and issubclass(http_client, httpx.AsyncClient))):
            # A synchronous HTTPX client can perform the real POST before
            # awaiting its non-awaitable result fails. Reject known mistakes
            # at setup, while retaining structural asynchronous adapters.
            raise TypeError("http_client must be an httpx.AsyncClient instance, not a synchronous client or class.")

        self._token_path = quote(token, safe=":")
        self._platform = platform
        self._api_origin = _TELEGRAM_API_BASE_URL if platform == "telegram" else API_BASE_URL
        self._api_url = f"{self._api_origin}/bot{self._token_path}"
        self._token = token
        self._polling_lock = Lock()
        self._bale_command_menu_lock = Lock() if platform == "bale" else None
        self._owns_http_client = http_client is None
        self._http = http_client if http_client is not None else httpx.AsyncClient(
            timeout=10.0,
        )

    @property
    def platform(self) -> Literal["bale", "telegram"]:
        """Return the selected platform without a request or credential exposure."""
        # Legacy adapters that omit the native constructor were Bale-only.
        return "telegram" if getattr(self, "_platform", "bale") == "telegram" else "bale"

    @contextmanager
    def _polling_lease(self) -> Iterator[None]:
        # Non-blocking, even when sync run_polling is started in another thread.
        if not self._polling_lock.acquire(blocking=False):
            raise RuntimeError("Polling is already running for this Bot instance.")
        try:
            yield
        finally:
            self._polling_lock.release()

    @contextmanager
    def _bale_command_menu_lease(self) -> Iterator[None]:
        # An overlapping Bale set/delete can mix menu updates on the provider.
        # Only coordinate typed writes on this initialized Bot; never queue.
        lock = getattr(self, "_bale_command_menu_lock", None)
        if lock is None:
            # Telegram and structural subclasses that skip __init__ keep the
            # previous behavior at their existing call seam.
            yield
            return
        if not lock.acquire(blocking=False):
            raise RuntimeError("A Bale command menu change is already in progress for this Bot instance.")
        try:
            yield
        finally:
            lock.release()

    @classmethod
    def from_env(
        cls, variable: str = _DEFAULT_TOKEN_ENV, *,
        http_client: httpx.AsyncClient | None = None,
        platform: Literal["bale", "telegram"] = "bale",
    ) -> Self:
        """Read the selected platform's token; Telegram support is experimental."""
        _validate_bot_platform(platform)
        default_variable = _TELEGRAM_TOKEN_ENV if platform == "telegram" else _BALE_TOKEN_ENV
        opposite_variable = _BALE_TOKEN_ENV if platform == "telegram" else _TELEGRAM_TOKEN_ENV
        if variable is _DEFAULT_TOKEN_ENV:
            variable = default_variable
        if not isinstance(variable, str) or not variable.strip() or "=" in variable or "\0" in variable:
            raise ValueError("A valid environment variable name is required. Pass its name, not the token.")
        if str.upper(variable) == opposite_variable:
            raise ValueError("The token environment variable belongs to the other bot platform.")
        try:
            token = os.environ.get(variable)
        except UnicodeError:
            # An unencodable name may hold a mistakenly pasted token.
            pass
        else:
            if token is not None and not isinstance(token, str):
                raise TypeError("The bot token environment variable must contain text.")
            if token is not None and token.strip():
                if platform == "telegram":
                    return cls(token, http_client=http_client, platform="telegram")
                # Existing Bale subclasses may not accept a platform keyword.
                return cls(token, http_client=http_client)
            if variable == default_variable:
                raise ValueError(f"Set the '{default_variable}' environment variable to the bot token.")
            raise ValueError(
                "Set the selected environment variable to the bot token. "
                "Pass its name, not the token, to from_env()."
            )
        # Raise outside the except block: no key-bearing encoding error in the context.
        raise ValueError("A valid environment variable name is required.")

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_value: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        try:
            await self.aclose()
        except Exception:
            if exc_value is None:
                raise
            # A cleanup failure must not replace the error from the body.
            # Do not keep the transport's possibly private diagnostics.
            _add_cleanup_note(exc_value, "Could not close the Bot HTTP client.")

    async def aclose(self) -> None:
        if self._owns_http_client:
            await self._http.aclose()

    async def call(self, method: str, **params: Any) -> Any:
        return await self._request(method, params)

    async def _request(
        self, method: str, params: dict[str, Any],
        *, files: dict[str, tuple[str, BinaryIO]] | None = None, hide_error_description: bool = False,
        block_redirects: bool = False,
    ) -> Any:
        if not isinstance(method, str):
            raise TypeError("Bale API method name must be a string.")
        if not method.isascii() or not method.isalnum():
            raise ValueError("Invalid Bale API method name.")

        markup = params.get("reply_markup")
        if isinstance(markup, (ReplyKeyboardMarkup, ReplyKeyboardRemove)):
            if method.lower() in {"editmessagetext", "editmessagecaption", "editmessagereplymarkup"}:
                raise ValueError("Reply keyboards must be sent with a new message, not an edit.")
            params["reply_markup"] = markup.to_dict()
        elif isinstance(markup, InlineKeyboard):
            params["reply_markup"] = markup.to_dict()

        if block_redirects:
            _validate_private_payload(params)

        decoding_failed = False
        http_status_rejected = False
        try:
            options: dict[str, Any] = {}
            if block_redirects or self._platform == "telegram":
                options["follow_redirects"] = False
            poll_timeout = params.get("timeout")
            if method.lower() == "getupdates" and isinstance(poll_timeout, int):
                options["timeout"] = httpx.Timeout(10.0, read=max(10, poll_timeout + 5))
            if files is None:
                options["json"] = params
            else:
                options["data"] = {
                    key: value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
                    for key, value in params.items() if value is not None
                }
                options["files"] = files
                defaults = getattr(self._http, "headers", None)
                if isinstance(defaults, httpx.Headers) and "content-type" in defaults:
                    # A client-wide Content-Type can override HTTPX's generated
                    # multipart type. Let HTTPX encode using this request's boundary.
                    options["headers"] = {
                        "Content-Type": f"multipart/form-data; boundary={token_hex(16)}",
                    }
            response = await self._http.post(f"{self._api_url}/{method}", **options)
        except httpx.HTTPStatusError as error:
            # An injected client's response hook may raise before the body is read.
            # Classify its status below without retaining the token-bearing exception.
            response = error.response
            http_status_rejected = True
        except httpx.DecodingError:
            response = None
            decoding_failed = True
        except httpx.RequestError:
            response = None
        if decoding_failed:
            # No exception context: HTTPX may retain the request and private body.
            raise ResponseError(f"{method} returned invalid response encoding.")
        if response is None:
            # Do not keep the transport exception, whose request may carry a token and payload.
            raise NetworkError(f"Network error while calling {method}.")

        if not (response.is_success or response.is_error):
            raise ResponseError(f"{method} returned an unexpected HTTP status ({response.status_code}).")

        invalid_json = False
        invalid_success_constant = False
        try:
            if method.lower() == "getupdates" and not response.is_error:
                payload = response.json(object_pairs_hook=_unique_json_object,
                                        parse_constant=_reject_update_json_constant)
            # Polling uses the existing raw startup contract. The typed
            # getWebhookInfo decoder also deliberately maps malformed
            # optional diagnostics to unknown instead of failing the URL.
            elif (block_redirects and hide_error_description and type(method) is str
                    and method.lower() not in ("getupdates", "getwebhookinfo")
                    and _native_httpx_buffered_json_response(response)):
                def note_non_json_constant(token: str) -> float:
                    # Keep the Python decoder's value for the established
                    # failure-envelope classifications; prohibit only an
                    # otherwise accepted success (RFC 8259 section 6).
                    nonlocal invalid_success_constant
                    invalid_success_constant = True
                    return float(token)

                payload = response.json(object_pairs_hook=_unique_json_object,
                                        parse_constant=note_non_json_constant)
            elif block_redirects or method.lower() in {"getupdates", "getwebhookinfo", "getme"}:
                payload = response.json(object_pairs_hook=_unique_json_object)
            else:
                payload = response.json()
        except (ValueError, RecursionError, httpx.ResponseNotRead):
            payload = None
            invalid_json = True
        if invalid_json and not response.is_error:
            # A decoder exception may keep the full private body under .doc.
            raise ResponseError(f"{method} returned invalid JSON (HTTP {response.status_code}).")

        if not isinstance(payload, dict):
            if response.is_error:
                raise APIError(
                    response.status_code, None, f"{method} failed (HTTP {response.status_code}).",
                    http_retry_after_seconds=(
                        _reported_http_retry_after_seconds(response) if block_redirects else None
                    ),
                )
            raise ResponseError(f"{method} returned an unexpected response.")

        if response.is_error or payload.get("ok") is False:
            error_code = payload.get("error_code")
            description = payload.get("description")
            parameters = payload.get("parameters")
            retry_after = parameters.get("retry_after") if isinstance(parameters, dict) else None
            migration = None
            # A Telegram ResponseParameters hint is only retained from an
            # explicit failed native typed envelope (duplicate JSON fields
            # have already been rejected). Never infer it from error text,
            # HTTP headers, raw calls, or a Bale-specific response.
            if (block_redirects and payload.get("ok") is False
                    and isinstance(parameters, dict) and "migrate_to_chat_id" in parameters
                    and _native_telegram_migration_error_path(self)):
                migration = parameters["migrate_to_chat_id"]
            error_type = APIError
            if (
                files is None
                and method.casefold() in {
                    "getfile", "sendphoto", "sendvideo", "senddocument",
                    "sendaudio", "sendvoice", "sendanimation", "sendsticker",
                }
                and response.status_code in {200, 400, 404, 410}
                and isinstance(description, str)
                and description.casefold().strip().removeprefix("bad request:").strip().rstrip(".")
                in {"file not found", "file is unavailable", "file is temporarily unavailable"}
            ):
                error_type = FileUnavailableError
            # Free-form errors can echo private links, data, file references, or content.
            if hide_error_description or method.lower() in {"setwebhook", "getwebhookinfo", "deletewebhook",
                                  "createchatinvitelink", "revokechatinvitelink", "exportchatinvitelink",
                                  "getwalletbalance", "inquiretransaction", "sendinvoice", "createinvoicelink",
                                  "answerprecheckoutquery"}:
                description = "Bale file is unavailable." if error_type is FileUnavailableError else None
            raise error_type(
                response.status_code,
                error_code if type(error_code) is int else None,
                _redact_token_echo(description, self._token, self._token_path)
                if isinstance(description, str) else f"{method} failed.",
                retry_after=retry_after, migrate_to_chat_id=migration,
                http_retry_after_seconds=(
                    _reported_http_retry_after_seconds(response) if block_redirects else None
                ),
            )

        if payload.get("ok") is not True or "result" not in payload:
            raise ResponseError(f"{method} returned an incomplete response.")

        result = payload["result"]
        if http_status_rejected:
            # A caller's HTTP client can explicitly reject even a buffered
            # success envelope. Keep all earlier error classifications and
            # do not turn that rejection into a confirmed operation.
            # No retry: a remote mutation may already have taken effect.
            raise ResponseError("The HTTP client rejected the API response; the operation outcome is uncertain.")
        if invalid_success_constant:
            # Never accept a malformed success as a confirmed typed operation.
            # Do not retry or retain the response body or decoder diagnostics.
            raise ResponseError("The API success contained a non-JSON numeric literal; the operation outcome is uncertain.")
        return result

    async def _administrative_change(self, method: str, **params: Any) -> Any:
        """Keep administrative inputs in the intended request, without redirects or server echoes."""
        return await self._private_request(method, params)

    async def _private_request(
        self, method: str, params: dict[str, Any], *, files: dict[str, tuple[str, BinaryIO]] | None = None,
    ) -> Any:
        """Use one request without redirecting potentially private input or exposing server echoes."""
        for field in ("chat_id", "from_chat_id"):
            if field in params:
                _check_native_telegram_chat_target(self, params[field], field)
        return await self._request(method, params, files=files, hide_error_description=True, block_redirects=True)

    async def get_me(self) -> dict[str, Any]:
        result = await self.call("getMe")
        if not isinstance(result, dict):
            raise ResponseError("getMe did not return an object.")
        return result

    async def get_me_user(self) -> User:
        """Return the bot profile with typed fields; get_me() still returns the raw object."""
        profile = await self._private_request("getMe", {})
        if not isinstance(profile, dict):
            raise ResponseError("getMe did not return an object.")
        identity = profile.get("id")
        if type(identity) is not int or identity <= 0:
            raise ResponseError("getMe did not return a valid positive integer user ID.")
        if type(profile.get("is_bot")) is not bool or type(profile.get("first_name")) is not str:
            raise ResponseError("getMe did not return a boolean is_bot and a string first_name.")
        telegram = _webhook_platform(self) == "telegram"
        if telegram and (profile["is_bot"] is not True or identity >= 2**52):
            raise ResponseError("getMe did not return a valid Telegram bot identity.")
        if not _wire_unicode(profile["first_name"]):
            raise ResponseError("getMe returned an invalid typed profile field.")
        fields = (
            (str, ("last_name", "username", "language_code")),
            (bool, ("has_main_web_app", "has_topics_enabled", "allows_users_to_create_topics", "can_join_groups")),
        )
        for expected, names in fields:
            for name in names:
                value = profile.get(name)
                if value is not None and (type(value) is not expected
                                          or (isinstance(value, str) and not _wire_unicode(value))):
                    raise ResponseError("getMe returned an invalid typed profile field.")
        user = User.from_dict(profile)
        if not telegram:
            return user
        privacy = profile.get("can_read_all_group_messages")
        inline = profile.get("supports_inline_queries")
        return replace(
            user,
            can_read_all_group_messages=privacy if type(privacy) is bool else None,
            supports_inline_queries=inline if type(inline) is bool else None,
        )

    async def get_updates(
        self, *, offset: int | None = None, limit: int | None = None, timeout: int | None = None,
        allowed_updates: list[str] | tuple[str, ...] | None = None,
    ) -> list[Update]:
        """Request one batch. A supplied offset may acknowledge or discard queued updates.

        Telegram allowed_updates changes the server-side subscription. None
        leaves it unchanged; an empty sequence selects provider-default types,
        not an empty queue. Older queued updates may still arrive. A native
        response may contain at most limit updates (100 when omitted).
        """
        params: dict[str, Any] = {}
        for key, value in (("offset", offset), ("limit", limit), ("timeout", timeout)):
            if value is not None:
                if type(value) is not int:
                    raise TypeError(f"{key} must be an integer.")
                params[key] = value
        if limit is not None and not 1 <= limit <= _MAX_UPDATE_BATCH:
            raise ValueError(f"limit must be between 1 and {_MAX_UPDATE_BATCH}.")
        if timeout is not None and timeout < 0:
            raise ValueError("timeout must be non-negative.")

        subscription = _telegram_allowed_updates(self, allowed_updates)
        if subscription is not None:
            params["allowed_updates"] = list(subscription)
        native = _native_private_path(self)
        result = await self._private_request("getUpdates", params)
        if native:
            _check_update_batch_size(result, _MAX_UPDATE_BATCH if limit is None else limit)
        return [Update.from_dict(self, item) for item in _validated_update_batch(result)]

    async def set_webhook(
        self, url: str, *, secret_token: str | None = None,
        allowed_updates: list[str] | tuple[str, ...] | None = None,
    ) -> bool:
        """Set the webhook URL; an empty string unsets it.

        Telegram additionally supports a secret header token. The caller must
        authenticate inbound requests before dispatch; registration does not
        store the secret locally or verify incoming headers. An explicit
        allowed_updates subscription has the same server-side semantics as
        get_updates, and requires a nonempty endpoint.
        """
        if not isinstance(url, str):
            raise TypeError("Webhook URL must be a string.")
        platform = _webhook_platform(self)
        if url != "" and not _is_webhook_endpoint(url, platform=platform):
            if platform == "telegram":
                raise ValueError("Webhook URL must use HTTPS on port 443, 80, 88 or 8443, without credentials or fragments.")
            raise ValueError("Webhook URL must use HTTPS on port 443 or 88, without credentials or fragments.")
        params: dict[str, Any] = {"url": url}
        subscription = _telegram_allowed_updates(self, allowed_updates)
        if subscription is not None:
            if url == "":
                raise ValueError("Webhook allowed_updates requires a nonempty endpoint.")
            params["allowed_updates"] = list(subscription)
        if secret_token is not None:
            if platform != "telegram":
                raise ValueError("Webhook secret_token is available only for Telegram.")
            if url == "":
                raise ValueError("Webhook secret_token requires a nonempty endpoint.")
            _validate_telegram_webhook_secret(secret_token)
            params["secret_token"] = secret_token
        result = await self._private_request("setWebhook", params)
        if not isinstance(result, bool):
            raise ResponseError("setWebhook did not return a boolean result.")
        return result

    async def get_webhook_info(self) -> WebhookInfo:
        """Read webhook status and available Telegram queue/error times once.

        Unknown diagnostics are None; neither the reported count nor times
        prove delivery, permissions, endpoint health or future behavior.
        """
        platform = _webhook_platform(self)
        return _webhook_info(await self._private_request("getWebhookInfo", {}),
                             platform=platform, include_diagnostics=True)

    async def delete_webhook(self) -> bool:
        """Remove the webhook explicitly; do not start polling."""
        result = await self._private_request("deleteWebhook", {})
        if not isinstance(result, bool):
            raise ResponseError("deleteWebhook did not return a boolean result.")
        return result

    async def set_my_settings(
        self, *,
        can_join_groups: bool | None = None,
        has_topics_enabled: bool | None = None,
        allows_users_to_create_topics: bool | None = None,
    ) -> bool:
        settings = {
            "can_join_groups": can_join_groups,
            "has_topics_enabled": has_topics_enabled,
            "allows_users_to_create_topics": allows_users_to_create_topics,
        }
        for field, value in settings.items():
            if value is not None and type(value) is not bool:
                raise TypeError(f"{field} must be a boolean or None.")
        result = await self._administrative_change(
            "setMySettings", **{key: value for key, value in settings.items() if value is not None},
        )
        if not isinstance(result, bool):
            raise ResponseError("setMySettings did not return a boolean result.")
        return result

    async def set_my_name(self, name: str, *, language_code: str | None = None) -> bool:
        options = _telegram_language_options(self, language_code)
        _validate_profile_value(name, "name", telegram=_webhook_platform(self) == "telegram")
        result = await self._administrative_change("setMyName", name=name, **options)
        if not isinstance(result, bool):
            raise ResponseError("setMyName did not return a boolean result.")
        return result

    async def get_my_name(self, *, language_code: str | None = None) -> str:
        options = _telegram_language_options(self, language_code)
        result = await self.call("getMyName", **options)
        name = result.get("name") if isinstance(result, dict) else None
        if not isinstance(name, str):
            raise ResponseError("getMyName did not return a name.")
        return name

    async def set_my_profile_photo(self, photo: Path) -> bool:
        if not isinstance(photo, Path):
            raise TypeError("photo must be a pathlib.Path.")
        with _open_upload_file(photo, "photo") as stream:
            result = await self._private_request(
                "setMyProfilePhoto",
                {"photo": {"type": "static", "photo": "attach://avatar"}},
                files={"avatar": (photo.name, stream)},
            )
        if not isinstance(result, bool):
            raise ResponseError("setMyProfilePhoto did not return a boolean result.")
        return result

    async def remove_my_profile_photo(self) -> bool:
        result = await self.call("removeMyProfilePhoto")
        if not isinstance(result, bool):
            raise ResponseError("removeMyProfilePhoto did not return a boolean result.")
        return result

    async def set_my_description(self, description: str, *, language_code: str | None = None) -> bool:
        options = _telegram_language_options(self, language_code)
        _validate_profile_value(description, "description", telegram=False)
        result = await self._administrative_change("setMyDescription", description=description, **options)
        if not isinstance(result, bool):
            raise ResponseError("setMyDescription did not return a boolean result.")
        return result

    async def get_my_description(self, *, language_code: str | None = None) -> str:
        options = _telegram_language_options(self, language_code)
        result = await self.call("getMyDescription", **options)
        description = result.get("description") if isinstance(result, dict) else None
        if not isinstance(description, str):
            raise ResponseError("getMyDescription did not return a description.")
        return description

    async def set_my_short_description(self, short_description: str, *, language_code: str | None = None) -> bool:
        options = _telegram_language_options(self, language_code)
        _validate_profile_value(short_description, "short_description", telegram=_webhook_platform(self) == "telegram")
        result = await self._administrative_change("setMyShortDescription", short_description=short_description, **options)
        if not isinstance(result, bool):
            raise ResponseError("setMyShortDescription did not return a boolean result.")
        return result

    async def get_my_short_description(self, *, language_code: str | None = None) -> str:
        options = _telegram_language_options(self, language_code)
        result = await self.call("getMyShortDescription", **options)
        description = result.get("short_description") if isinstance(result, dict) else None
        if not isinstance(description, str):
            raise ResponseError("getMyShortDescription did not return a short description.")
        return description

    async def get_my_profile_snapshot(self, *, language_code: str | None = None) -> BotProfileSnapshot:
        """Read the three public profile fields once, in order, without changing them.

        The reads are sequential, not an atomic or freshness-guaranteed
        snapshot. A failure stops before the next field; no automatic retry
        or profile update is performed. Localized reads are Telegram-only.
        """
        options = _telegram_language_options(self, language_code)
        platform = _webhook_platform(self)

        def checked(value: object, field: Literal["name", "description", "short_description"]) -> str:
            if type(value) is not str:
                raise ResponseError(f"Bot profile snapshot returned an invalid {field}.")
            try:
                _validate_profile_value(value, field, telegram=platform == "telegram")
            except (TypeError, ValueError):
                raise ResponseError(f"Bot profile snapshot returned an invalid {field}.") from None
            return value

        name = checked(await self.get_my_name(**options), "name")
        description = checked(await self.get_my_description(**options), "description")
        short_description = checked(await self.get_my_short_description(**options), "short_description")
        return BotProfileSnapshot(name=name, description=description,
                                  short_description=short_description, platform=platform)

    async def set_my_commands(
        self, commands: Sequence[BotCommand | Mapping[str, str]], *,
        language_code: str | None = None, scope: dict[str, Any] | None = None,
    ) -> bool:
        """Replace the selected menu; an explicit empty sequence sends [].

        A concurrent typed Bale set/delete on this Bot raises RuntimeError.
        The guard does not coordinate raw calls or another Bot instance.
        """
        options: dict[str, Any] = {**_telegram_language_options(self, language_code),
                                    **_telegram_command_scope(self, scope)}
        telegram = _webhook_platform(self) == "telegram"
        if not isinstance(commands, Sequence) or isinstance(commands, (str, bytes, bytearray, memoryview)):
            raise TypeError("commands must be a sequence of BotCommand or command mappings.")
        payload: list[dict[str, str]] = []
        for item in commands:
            if telegram and len(payload) == _TELEGRAM_COMMAND_MENU_MAX:
                raise ValueError("Telegram command menus accept at most 100 commands.")
            if isinstance(item, BotCommand):
                name, description = item.command, item.description
            elif isinstance(item, Mapping):
                if set(item) != {"command", "description"}:
                    raise ValueError("Each command mapping must contain exactly command and description.")
                name, description = item["command"], item["description"]
            else:
                raise TypeError("Each command must be a BotCommand or a mapping.")
            if not isinstance(name, str) or not isinstance(description, str):
                raise TypeError("Command names and descriptions must be strings.")
            _validate_command_menu_entry(name, description, telegram=telegram)
            payload.append({"command": name, "description": description})
        with self._bale_command_menu_lease():
            result = await self.call("setMyCommands", commands=payload, **options)
            if not isinstance(result, bool):
                raise ResponseError("setMyCommands did not return a boolean result.")
            return result

    async def delete_my_commands(
        self, *, language_code: str | None = None, scope: dict[str, Any] | None = None,
    ) -> bool:
        options: dict[str, Any] = {**_telegram_language_options(self, language_code),
                                    **_telegram_command_scope(self, scope)}
        with self._bale_command_menu_lease():
            result = await self.call("deleteMyCommands", **options)
            if not isinstance(result, bool):
                raise ResponseError("deleteMyCommands did not return a boolean result.")
            return result

    async def get_my_commands(
        self, *, language_code: str | None = None, scope: dict[str, Any] | None = None,
    ) -> list[BotCommand]:
        options: dict[str, Any] = {**_telegram_language_options(self, language_code),
                                    **_telegram_command_scope(self, scope)}
        result = await self.call("getMyCommands", **options)
        if not isinstance(result, list):
            raise ResponseError("getMyCommands did not return a list of commands.")
        telegram = _webhook_platform(self) == "telegram"
        if telegram and len(result) > _TELEGRAM_COMMAND_MENU_MAX:
            raise ResponseError("getMyCommands returned too many commands.")
        commands = []
        for item in result:
            if not isinstance(item, dict):
                raise ResponseError("getMyCommands returned an invalid command.")
            name, description = item.get("command"), item.get("description")
            if not isinstance(name, str) or not isinstance(description, str):
                raise ResponseError("getMyCommands returned an invalid command.")
            if telegram and (re.fullmatch(r"[a-z0-9_]{1,32}", name) is None
                             or not 1 <= len(description) <= 256
                             or item.get("is_ephemeral", False) is not False):
                raise ResponseError("getMyCommands returned an unsupported Telegram command.")
            commands.append(BotCommand(name, description))
        return commands

    async def get_chat_menu_button(self, chat_id: int | None = None) -> ChatMenuButton:
        """Read Telegram's private-chat menu button, or the bot default if omitted.

        A reported default variant does not reveal which inherited button
        is actually visible. No follow-up lookup, URL visit or mutation.
        """
        params = _telegram_menu_button_target(self, chat_id)
        result = await self._private_request("getChatMenuButton", params)
        menu = ChatMenuButton._from_optional_dict(result)
        if menu is None:
            raise ResponseError("getChatMenuButton returned an invalid or unsupported menu button.")
        return menu

    async def set_chat_menu_button(
        self, menu_button: ChatMenuButton | None, *, chat_id: int | None = None,
    ) -> bool:
        """Explicitly change Telegram's private-chat menu or the bot default.

        Pass a typed button to send its exact variant. Explicit None omits
        the menu_button field and requests the provider's documented default;
        ChatMenuButton.default() instead sends the explicit default variant.
        Omit chat_id to change the bot-wide default. No lookup or retry.
        """
        params: dict[str, Any] = _telegram_menu_button_target(self, chat_id)
        if menu_button is not None:
            if type(menu_button) is not ChatMenuButton:
                raise TypeError("menu_button must be a ChatMenuButton or explicit None.")
            params["menu_button"] = menu_button.to_dict()
        result = await self._private_request("setChatMenuButton", params)
        if type(result) is not bool:
            raise ResponseError("setChatMenuButton did not return a boolean result.")
        return result

    async def create_forum_topic(self, chat_id: int | str, name: str) -> ForumTopic:
        """Create a topic; Telegram also accepts a supergroup username and up to 128 characters."""
        _check_native_telegram_chat_target(self, chat_id)
        telegram = _webhook_platform(self) == "telegram"
        if not telegram:
            _check_topic_chat(chat_id)
        _check_admin_text(name, "name", 128 if telegram else 64, empty=False, nonblank=True)
        result = await self._administrative_change("createForumTopic", chat_id=chat_id, name=name)
        if not isinstance(result, dict):
            raise ResponseError("createForumTopic did not return a topic.")
        thread_id = result.get("message_thread_id")
        topic_name = result.get("name")
        if type(thread_id) is not int or not isinstance(topic_name, str):
            raise ResponseError("createForumTopic returned invalid topic information.")
        return ForumTopic(message_thread_id=thread_id, name=topic_name)

    async def edit_forum_topic(
        self, chat_id: int | str, message_thread_id: int, name: str,
    ) -> bool:
        """Rename a topic; Telegram accepts a supergroup username and up to 128 characters."""
        _check_native_telegram_chat_target(self, chat_id)
        telegram = _webhook_platform(self) == "telegram"
        if telegram:
            _check_native_positive_id(message_thread_id, "message_thread_id")
        else:
            _check_topic_chat(chat_id)
            _check_exact_id(message_thread_id, "message_thread_id")
        _check_admin_text(name, "name", 128 if telegram else 64, empty=True, nonblank=True)
        result = await self._administrative_change(
            "editForumTopic", chat_id=chat_id, message_thread_id=message_thread_id, name=name,
        )
        if not isinstance(result, bool):
            raise ResponseError("editForumTopic did not return a boolean result.")
        return result

    async def delete_forum_topic(self, chat_id: int | str, message_thread_id: int) -> bool:
        """Explicitly delete a topic; Telegram also accepts a supergroup username."""
        _check_native_telegram_chat_target(self, chat_id)
        if _webhook_platform(self) == "telegram":
            _check_native_positive_id(message_thread_id, "message_thread_id")
        else:
            _check_topic_chat(chat_id)
            _check_exact_id(message_thread_id, "message_thread_id")
        result = await self._administrative_change(
            "deleteForumTopic", chat_id=chat_id, message_thread_id=message_thread_id,
        )
        if not isinstance(result, bool):
            raise ResponseError("deleteForumTopic did not return a boolean result.")
        return result

    async def send_invoice(
        self, chat_id: int | str, *, title: str, description: str, payload: str,
        provider_token: str, prices: Sequence[LabeledPrice], photo_url: str | None = None,
        reply_to_message_id: int | None = None, message_thread_id: int | None = None,
    ) -> Message:
        """Send a Bale wallet invoice once. This is not evidence of payment."""
        if _webhook_platform(self) == "telegram":
            raise ValueError("Typed send_invoice supports Bale wallet invoices only.")
        _check_native_telegram_chat_target(self, chat_id)
        self._validate_chat_id(chat_id)
        params = _invoice_fields(title, description, payload, provider_token, prices)
        if photo_url is not None:
            params["photo_url"] = _text(photo_url, "photo_url")
        for key, value in (("reply_to_message_id", reply_to_message_id), ("message_thread_id", message_thread_id)):
            if value is not None:
                if type(value) is not int:
                    raise TypeError(f"{key} must be an integer.")
                params[key] = value
        result = await self._private_request("sendInvoice", {"chat_id": chat_id, **params})
        message = Message._from_optional_dict(self, result)
        if message is None:
            raise ResponseError("sendInvoice did not return a valid message.")
        if not _matches_typed_destination(self, chat_id, message.chat.id):
            raise ResponseError("sendInvoice did not return a message from the requested destination.")
        _check_sent_topic("sendInvoice", message.raw, message_thread_id)
        return message

    async def create_invoice_link(
        self, *, title: str, description: str, payload: str,
        provider_token: str, prices: Sequence[LabeledPrice],
    ) -> str:
        """Create a Bale wallet invoice identifier once; its format is opaque."""
        if _webhook_platform(self) == "telegram":
            raise ValueError("Typed create_invoice_link supports Bale wallet invoices only.")
        fields = _invoice_fields(title, description, payload, provider_token, prices)
        result = await self._private_request("createInvoiceLink", fields)
        try:
            return _text(result, "invoice identifier")
        except (TypeError, ValueError):
            pass
        raise ResponseError("createInvoiceLink did not return a valid invoice identifier.")

    async def answer_pre_checkout_query(
        self, pre_checkout_query_id: str, *, ok: bool, error_message: str | None = None,
    ) -> bool:
        """Send the caller's explicit decision once. No implicit approval or retries."""
        _text(pre_checkout_query_id, "pre_checkout_query_id")
        if type(ok) is not bool:
            raise TypeError("ok must be an explicit boolean.")
        params: dict[str, Any] = {"pre_checkout_query_id": pre_checkout_query_id, "ok": ok}
        if not ok:
            if error_message is None:
                raise ValueError("A user-facing error_message is required when rejecting.")
            params["error_message"] = _text(error_message, "error_message")
        elif error_message is not None:
            raise ValueError("Supply error_message only when rejecting.")
        result = await self._private_request("answerPreCheckoutQuery", params)
        if not isinstance(result, bool):
            raise ResponseError("answerPreCheckoutQuery did not return a boolean result.")
        return result

    async def inquire_transaction(self, transaction_id: str) -> Transaction:
        """Read one Bale transaction for reconciliation; never approve a payment or fulfill an order."""
        if _webhook_platform(self) == "telegram":
            raise ValueError("inquire_transaction is available only for Bale.")
        _text(transaction_id, "transaction_id")
        result = await self._private_request("inquireTransaction", {"transaction_id": transaction_id})
        transaction = Transaction._from_optional_dict(result)
        if transaction is None or transaction.id != transaction_id:
            raise ResponseError("inquireTransaction did not return the requested transaction.")
        return transaction

    async def get_user_profile_photos(
        self, user_id: int, *, offset: int | None = None, limit: int | None = None,
    ) -> UserProfilePhotos:
        """Read one Telegram profile-photo metadata page without downloading a file.

        The reported total and groups of up to four photo sizes preserve the
        response's order, including empty groups with no available sizes.
        Neither the user's identity nor the current profile
        photo is independently verified; the page can be shorter than limit.
        """
        if _webhook_platform(self) != "telegram":
            raise ValueError("get_user_profile_photos is available only for Telegram.")
        _check_exact_id(user_id, "user_id")
        if not 0 < user_id < 2**52:
            raise ValueError("user_id must be a positive Telegram user identifier.")
        params: dict[str, Any] = {"user_id": user_id}
        if offset is not None:
            _check_exact_id(offset, "offset")
            if not 0 <= offset < 2**63:
                raise ValueError("offset must be a non-negative signed 64-bit integer.")
            params["offset"] = offset
        if limit is not None:
            _check_exact_id(limit, "limit")
            if not 1 <= limit <= 100:
                raise ValueError("limit must be between 1 and 100.")
            params["limit"] = limit
        raw = await self._private_request("getUserProfilePhotos", params)
        if type(raw) is not dict:
            raise ResponseError("getUserProfilePhotos did not return a valid photo page.")
        total, photos = raw.get("total_count"), raw.get("photos")
        if (type(total) is not int or total < 0 or type(photos) is not list
                or len(photos) > min(total, 100 if limit is None else limit)):
            raise ResponseError("getUserProfilePhotos did not return a valid photo page.")
        groups = []
        for variants in photos:
            if type(variants) is not list or len(variants) > 4:
                raise ResponseError("getUserProfilePhotos returned an invalid photo group.")
            parsed = []
            for variant in variants:
                if type(variant) is not dict:
                    raise ResponseError("getUserProfilePhotos returned an invalid photo size.")
                file_id, unique = variant.get("file_id"), variant.get("file_unique_id")
                width, height = variant.get("width"), variant.get("height")
                size = variant.get("file_size")
                if (
                    type(file_id) is not str or not file_id.strip()
                    or not _wire_unicode(file_id) or _is_http_file_url(file_id)
                    or file_id.lstrip().casefold().startswith("attach://")
                    or type(unique) is not str or not unique.strip() or not _wire_unicode(unique)
                    or type(width) is not int or width <= 0 or type(height) is not int or height <= 0
                    or ("file_size" in variant and (type(size) is not int or size < 0))
                ):
                    raise ResponseError("getUserProfilePhotos returned an invalid photo size.")
                parsed.append(PhotoSize(file_id, unique, width, height, size))
            groups.append(tuple(parsed))
        return UserProfilePhotos(total, tuple(groups))

    async def get_wallet_balance(self, provider_token: str) -> WalletBalance:
        """Read one reported balance of the bot's new commercial Bale wallet.

        Supply the separate wallet payment token. This does not change any
        balance, perform a settlement, or configure daily cashout. The
        reported amount is in rials (IRR). It does not verify the account
        identity, availability, or whether the reported balance is current.
        An absent/null IBAN is unknown; no account identity is inferred.
        """
        if _webhook_platform(self) != "bale":
            raise ValueError("get_wallet_balance is available only for Bale.")
        if type(provider_token) is not str:
            raise TypeError("provider_token must be a string.")
        _text(provider_token, "provider_token")
        if provider_token != provider_token.strip() or provider_token == getattr(self, "_token", None):
            raise ValueError("Provide a separate wallet payment token without surrounding whitespace.")

        result = await self._private_request("getWalletBalance", {"provider_token": provider_token})
        if type(result) is not dict:
            raise ResponseError("getWalletBalance did not return a valid wallet balance.")
        amount, currency = result.get("balance"), result.get("currency")
        enabled, iban = result.get("daily_cashout_enabled"), result.get("iban")
        if (type(amount) is not int or type(currency) is not str or currency != "IRR"
                or type(enabled) is not bool
                or (iban is not None and (type(iban) is not str or not _wire_unicode(iban)))):
            raise ResponseError("getWalletBalance did not return a valid wallet balance.")
        return WalletBalance(amount, "IRR", enabled, iban)

    async def get_wallet_transactions(
        self, provider_token: str, *, page_number: int | None = None, page_size: int | None = None,
        from_date: int | None = None, to_date: int | None = None,
    ) -> list[WalletTransaction]:
        """Read one Bale wallet ledger page without changing any balance or transaction.

        Use the separate wallet payment token. Omitted pagination uses the
        service defaults (page 1, 50 records). Pass both date bounds in Unix
        milliseconds or neither. The response is not a complete history;
        no further page or financial action is requested automatically.
        """
        if _webhook_platform(self) != "bale":
            raise ValueError("get_wallet_transactions is available only for Bale.")
        if type(provider_token) is not str:
            raise TypeError("provider_token must be a string.")
        _text(provider_token, "provider_token")
        if provider_token != provider_token.strip() or provider_token == getattr(self, "_token", None):
            raise ValueError("Provide a separate wallet payment token without surrounding whitespace.")

        params: dict[str, Any] = {"provider_token": provider_token}
        for name, value in (("page_number", page_number), ("page_size", page_size)):
            if value is not None:
                _check_exact_id(value, name)
                if not 1 <= value <= 100:
                    raise ValueError(f"{name} must be between 1 and 100.")
                params[name] = value
        if (from_date is None) != (to_date is None):
            raise ValueError("Supply both from_date and to_date in Unix milliseconds, or neither.")
        if from_date is not None and to_date is not None:
            _check_exact_id(from_date, "from_date")
            _check_exact_id(to_date, "to_date")
            if not 0 <= from_date <= to_date < 2**63:
                raise ValueError("Use nonnegative, ordered Unix millisecond date bounds.")
            params.update(from_date=from_date, to_date=to_date)

        result = await self._private_request("getWalletTransactions", params)
        rows = result.get("records") if type(result) is dict else None
        limit = 50 if page_size is None else page_size
        if type(rows) is not list or len(rows) > limit:
            raise ResponseError("getWalletTransactions did not return a valid record page.")
        parsed = []
        for row in rows:
            record = WalletTransaction._from_optional_dict(row)
            if record is None:
                raise ResponseError("getWalletTransactions returned a malformed wallet record.")
            parsed.append(record)
        return parsed

    async def get_chat(self, chat_id: int | str) -> ChatFullInfo:
        _check_native_telegram_chat_target(self, chat_id)
        self._validate_chat_id(chat_id)
        result = await self._private_request("getChat", {"chat_id": chat_id})
        if (
            not isinstance(result, dict)
            or type(result.get("id")) is not int
            or not isinstance(result.get("type"), str)
        ):
            raise ResponseError("getChat did not return a valid chat.")
        telegram = _webhook_platform(self) == "telegram"
        if telegram and (
            result["id"] == 0 or abs(result["id"]) >= 2**52
            or type(result["type"]) is not str
            or result["type"] not in ("private", "group", "supergroup", "channel")
        ):
            raise ResponseError("getChat did not return a valid Telegram chat.")
        wrong_chat = (
            not _matches_media_destination(chat_id, result["id"]) if telegram
            else type(chat_id) is int and result["id"] != chat_id
        )
        if wrong_chat:
            raise ResponseError("getChat did not return the requested chat.")
        photo = result.get("photo")
        if isinstance(photo, dict):
            fields = ("small_file_id", "small_file_unique_id", "big_file_id", "big_file_unique_id")
            if not all(field in photo for field in fields):
                raise ResponseError("getChat returned incomplete chat photo metadata.")
            for field in fields:
                value = photo[field]
                if not isinstance(value, str) or not value.strip() or not _wire_unicode(value):
                    raise ResponseError("getChat returned invalid chat photo identifiers.")
                if field in {"small_file_id", "big_file_id"} and (
                    _is_http_file_url(value) or str.lstrip(value).casefold().startswith("attach://")
                ):
                    raise ResponseError("getChat returned invalid chat photo identifiers.")
        chat = ChatFullInfo.from_dict(result)
        if telegram:
            linked_id = result.get("linked_chat_id")
            # Telegram supplies a bounded integer, unlike Bale's string. Keep
            # the public model type and original raw response unchanged.
            linked_text = str(linked_id) if (
                type(linked_id) is int and linked_id != 0 and abs(linked_id) < 2**52
            ) else None
            forum, direct = result.get("is_forum"), result.get("is_direct_messages")
            chat = replace(
                chat, linked_chat_id=linked_text,
                available_reactions=_telegram_available_reactions(result.get("available_reactions")),
                is_forum=forum if type(forum) is bool else None,
                is_direct_messages=direct if type(direct) is bool else None,
            )
        return chat

    async def get_chat_default_permissions(
        self, chat_id: int | str,
    ) -> TelegramChatDefaultPermissions | None:
        """Read one Telegram getChat snapshot of explicitly reported group defaults.

        Absent or malformed permission metadata and non-group chats return
        None. Individual missing flags stay unknown. The method neither
        changes permissions nor establishes what a particular member can do.
        """
        if _webhook_platform(self) != "telegram":
            raise ValueError("Typed chat default permissions are available only for Telegram.")
        chat = await self.get_chat(chat_id)
        if (type(chat) is not ChatFullInfo or type(chat.type) is not str
                or chat.type not in ("group", "supergroup") or type(chat.raw) is not dict):
            return None
        return TelegramChatDefaultPermissions._from_optional_dict(chat.raw.get("permissions"))

    async def download_chat_photo(
        self, chat_id: int | str, destination: Path | str, *, size: Literal["small", "big"] = "big",
        max_size: int | None = None,
    ) -> Path | None:
        """Fetch the current reported chat photo and save without overwriting.

        None means the response did not report a photo. An absent photo is
        not proof that none exists. A changed photo can make its ID unusable
        before downloading; this does not retry or fall back to another size.
        """
        if type(size) is not str or size not in ("small", "big"):
            raise ValueError("Chat photo size must be 'small' or 'big'.")
        _check_native_telegram_chat_target(self, chat_id)
        if type(chat_id) is int:
            if chat_id == 0 or not -(2**63) <= chat_id < 2**63:
                raise ValueError("A nonzero numeric chat ID is required.")
        elif type(chat_id) is str:
            if not re.fullmatch(r"(?:-?[0-9]{1,64}|@[A-Za-z0-9_]{1,32})", chat_id):
                raise ValueError("A numeric chat ID or @username is required.")
            if not chat_id.startswith("@"):
                numeric = chat_id.removeprefix("-").lstrip("0")
                bound = "9223372036854775808" if chat_id.startswith("-") else "9223372036854775807"
                if not numeric or (len(numeric), numeric) > (len(bound), bound):
                    raise ValueError("A nonzero signed 64-bit chat ID is required.")
        else:
            raise TypeError("chat_id must be an integer or string.")

        _check_download_destination_parameters(destination, max_size)
        target = _checked_download_target(destination)
        chat = await self.get_chat(chat_id)
        if (type(chat) is not ChatFullInfo or type(chat.id) is not int
                or chat.id == 0 or not -(2**63) <= chat.id < 2**63):
            raise ResponseError("getChat did not return the requested chat.")
        raw = chat.raw
        if (type(raw) is not dict or any(type(key) is not str for key in raw)
                or type(raw.get("id")) is not int or raw["id"] != chat.id):
            raise ResponseError("getChat did not return the requested chat.")
        if type(chat_id) is str and chat_id.startswith("@"):
            reported = raw.get("username")
            if (type(reported) is not str or type(chat.username) is not str or not reported.isascii()
                    or reported != chat.username or reported.lower() != chat_id[1:].lower()):
                raise ResponseError("getChat did not return the requested chat username.")
        elif not _matches_typed_destination(self, chat_id, chat.id):
            raise ResponseError("getChat did not return the requested chat.")

        photo, reported_photo = chat.photo, raw.get("photo")
        if photo is None and reported_photo is None:
            return None
        if (type(photo) is not ChatPhoto or type(reported_photo) is not dict
                or any(type(key) is not str for key in reported_photo)):
            raise ResponseError("getChat returned malformed chat photo metadata.")
        pair = (
            (("small_file_id", photo.small_file_id), ("small_file_unique_id", photo.small_file_unique_id))
            if size == "small" else
            (("big_file_id", photo.big_file_id), ("big_file_unique_id", photo.big_file_unique_id))
        )
        for field, value in pair:
            recorded = reported_photo.get(field)
            if (type(value) is not str or type(recorded) is not str
                    or value != recorded or not value.strip() or not _wire_unicode(value)):
                raise ResponseError("getChat returned inconsistent chat photo identifiers.")
        file_id, unique_id = pair[0][1], pair[1][1]
        try:
            _check_download_file_id(file_id)
        except (ValueError, TypeError):
            pass
        else:
            return await self._download_file(file_id, target, max_size=max_size, expected_unique_id=unique_id)
        raise ResponseError("getChat did not return a usable downloadable chat photo ID.")

    async def create_chat_invite_link(
        self, chat_id: int | str, *, name: str | None = None,
        expire_date: int | None = None, member_limit: int | None = None,
        creates_join_request: bool | None = None,
    ) -> Any:
        """Create an additional invite link; optional settings are Telegram-only."""
        _check_native_telegram_chat_target(self, chat_id)
        self._validate_chat_id(chat_id)
        params: dict[str, Any] = {"chat_id": chat_id}
        if any(value is not None for value in (name, expire_date, member_limit, creates_join_request)):
            if _webhook_platform(self) != "telegram":
                raise ValueError("Additional invite link options are available only for Telegram.")
            params.update(_telegram_invite_options(
                name=name, expire_date=expire_date, member_limit=member_limit,
                creates_join_request=creates_join_request,
            ))
        return await self._private_request("createChatInviteLink", params)

    async def edit_chat_invite_link(
        self, chat_id: int | str, invite_link: str, *, name: str | None = None,
        expire_date: int | None = None, member_limit: int | None = None,
        creates_join_request: bool | None = None,
    ) -> Any:
        """Explicitly edit a bot-created non-primary Telegram invite link."""
        if _webhook_platform(self) != "telegram":
            raise ValueError("Typed edit_chat_invite_link is available only for Telegram.")
        if type(chat_id) not in (int, str):
            raise TypeError("chat_id must be an integer or string.")
        _check_native_telegram_chat_target(self, chat_id)
        self._validate_chat_id(chat_id)
        numeric_text = chat_id[1:] if type(chat_id) is str and chat_id[:1] in ("-", "+") else chat_id
        if chat_id == 0 or (
            type(numeric_text) is str and numeric_text and all(char == "0" for char in numeric_text)
        ):
            raise ValueError("chat_id must not be zero.")
        if type(invite_link) is not str:
            raise TypeError("invite_link must be a plain string.")
        _check_admin_text(invite_link, "invite_link", 4096, empty=False, nonblank=True)
        options = _telegram_invite_options(
            name=name, expire_date=expire_date, member_limit=member_limit,
            creates_join_request=creates_join_request,
        )
        if not options:
            raise ValueError("Select at least one invite link setting explicitly.")
        return await self._private_request("editChatInviteLink", {
            "chat_id": chat_id, "invite_link": invite_link, **options,
        })

    async def revoke_chat_invite_link(self, chat_id: int | str, invite_link: str) -> Any:
        """Invalidate the supplied link and return Bale's raw replacement result."""
        _check_native_telegram_chat_target(self, chat_id)
        self._validate_chat_id(chat_id)
        if not isinstance(invite_link, str):
            raise TypeError("invite_link must be a string.")
        if not invite_link.strip():
            raise ValueError("invite_link must not be empty.")
        _check_wire_unicode(invite_link, "invite_link")
        return await self._private_request("revokeChatInviteLink", {"chat_id": chat_id, "invite_link": invite_link})

    async def export_chat_invite_link(self, chat_id: int | str) -> Any:
        """Generate a new invite link, invalidating the previous one if present."""
        _check_native_telegram_chat_target(self, chat_id)
        self._validate_chat_id(chat_id)
        return await self._private_request("exportChatInviteLink", {"chat_id": chat_id})

    @staticmethod
    def _validate_chat_id(chat_id: int | str) -> None:
        if type(chat_id) is not int and not isinstance(chat_id, str):
            raise TypeError("chat_id must be an integer or string.")
        if isinstance(chat_id, str):
            if not chat_id.strip():
                raise ValueError("chat_id must not be empty.")
            _check_wire_unicode(chat_id, "chat_id")

    async def approve_chat_join_request(self, chat_id: int | str, user_id: int) -> bool:
        """Explicitly approve one Telegram join request; requires server-side admin rights."""
        return await self._telegram_join_request_action("approveChatJoinRequest", chat_id, user_id)

    async def decline_chat_join_request(self, chat_id: int | str, user_id: int) -> bool:
        """Explicitly decline one Telegram join request; no automatic rule or contact."""
        return await self._telegram_join_request_action("declineChatJoinRequest", chat_id, user_id)

    async def _telegram_join_request_action(self, method: str, chat_id: int | str, user_id: int) -> bool:
        if _webhook_platform(self) != "telegram":
            raise ValueError("Typed join request actions are available only for Telegram.")
        _check_telegram_member_target(chat_id, user_id)
        result = await self._private_request(method, {"chat_id": chat_id, "user_id": user_id})
        if type(result) is not bool:
            raise ResponseError(f"{method} did not return a boolean result.")
        return result

    async def get_chat_member(self, chat_id: int | str, user_id: int) -> ChatMember:
        _check_native_telegram_chat_target(self, chat_id)
        self._validate_chat_id(chat_id)
        if type(user_id) is not int:
            raise TypeError("user_id must be an integer.")
        telegram = _webhook_platform(self) == "telegram"
        if telegram and not 0 < user_id < 2**52:
            raise ValueError("user_id must be a positive Telegram identifier.")
        result = await self._private_request("getChatMember", {"chat_id": chat_id, "user_id": user_id})
        member = (self._parse_chat_member(result, "getChatMember", telegram=True)
                  if telegram else self._parse_chat_member(result, "getChatMember"))
        if member.user.id != user_id:
            raise ResponseError("getChatMember did not return the requested user.")
        return member

    async def ban_chat_member(
        self, chat_id: int | str, user_id: int, *,
        until_date: int | None = None, revoke_messages: bool | None = None,
    ) -> bool:
        """Explicitly ban one member; this changes membership and may delete messages.

        Telegram-only options: None omits the expiry (service default, which may
        be indefinite). Finite expiry requires a read-only getChat check of the
        supergroup/channel type and destination ID, then a renewed local clock
        check. Server time and transit may differ. Telegram always revokes
        messages in supergroups/channels, even if revoke_messages=False.
        Verify the destination, user and admin rights independently.
        """
        if _webhook_platform(self) != "telegram":
            if until_date is not None or revoke_messages is not None:
                raise TypeError("until_date and revoke_messages for ban_chat_member are available only on Telegram.")
            return await self._member_admin_action("banChatMember", chat_id, user_id)
        _check_telegram_member_target(chat_id, user_id)
        if until_date is None and revoke_messages is None:
            return await self._member_admin_action("banChatMember", chat_id, user_id)
        params: dict[str, Any] = {"chat_id": chat_id, "user_id": user_id}
        if revoke_messages is not None:
            if type(revoke_messages) is not bool:
                raise TypeError("revoke_messages must be a boolean.")
            params["revoke_messages"] = revoke_messages
        if until_date is not None:
            _check_telegram_finite_until_date(until_date)
            # Basic groups can ignore until_date, potentially creating an
            # unintended indefinite ban. Resolve and verify before mutation.
            target = await self.get_chat(chat_id)
            if (type(target) is not ChatFullInfo or type(target.id) is not int
                    or target.id == 0 or abs(target.id) >= 2**52
                    or type(target.type) is not str or target.type not in ("supergroup", "channel")
                    or not _matches_media_destination(chat_id, target.id)
                    or type(target.raw) is not dict or any(type(key) is not str for key in target.raw)
                    or type(target.raw.get("id")) is not int or target.raw["id"] != target.id
                    or type(target.raw.get("type")) is not str or target.raw["type"] != target.type
                    or "is_direct_messages" in target.raw):
                raise ValueError("A finite Telegram ban requires a verified supergroup or channel.")
            # Pin the resolved numeric destination, including username lookups.
            # Do not let time consumed by the read silently become indefinite.
            _check_telegram_finite_until_date(until_date)
            params["chat_id"] = target.id
            params["until_date"] = until_date
        result = await self.call("banChatMember", **params)
        if type(result) is not bool:
            raise ResponseError("banChatMember did not return a boolean result.")
        return result

    async def unban_chat_member(
        self, chat_id: int | str, user_id: int, *, only_if_banned: bool = True,
    ) -> bool:
        """Lift a ban without removing a current member unless the caller explicitly opts out."""
        return await self._member_admin_action("unbanChatMember", chat_id, user_id, only_if_banned=only_if_banned)

    async def restrict_chat_member(
        self, chat_id: int | str, user_id: int, permissions: dict[str, bool], *,
        until_date: int | None = None, use_independent_chat_permissions: bool = True,
    ) -> bool:
        """Explicitly replace one Telegram supergroup member's permission set.

        Supply all 16 documented member permission flags; this is not a
        partial patch. All True lifts restrictions, subject to server policy.
        None omits expiration (indefinite); finite Unix times must fall safely
        within the provider's 30-second/366-day limits relative to local time.
        The server clock and transmission time may differ. If independent
        permissions is False, Telegram may imply additional permissions.
        The caller must independently verify the target and admin rights.
        """
        if _webhook_platform(self) != "telegram":
            raise ValueError("Typed restrict_chat_member is available only for Telegram.")
        _check_telegram_member_target(chat_id, user_id)
        snapshot = _snapshot_telegram_chat_permissions(permissions)
        if type(use_independent_chat_permissions) is not bool:
            raise TypeError("use_independent_chat_permissions must be a boolean.")
        params: dict[str, Any] = {
            "chat_id": chat_id, "user_id": user_id, "permissions": snapshot,
            "use_independent_chat_permissions": use_independent_chat_permissions,
        }
        if until_date is not None:
            _check_telegram_finite_until_date(until_date)
            params["until_date"] = until_date
        result = await self._private_request("restrictChatMember", params)
        if type(result) is not bool:
            raise ResponseError("restrictChatMember did not return a boolean result.")
        return result

    async def promote_chat_member(
        self, chat_id: int | str, user_id: int, *, can_change_info: bool | None = None,
        can_post_messages: bool | None = None, can_edit_messages: bool | None = None,
        can_delete_messages: bool | None = None, can_manage_video_chats: bool | None = None,
        can_invite_users: bool | None = None, can_restrict_members: bool | None = None,
        is_anonymous: bool | None = None, can_manage_chat: bool | None = None,
        can_promote_members: bool | None = None, can_post_stories: bool | None = None,
        can_edit_stories: bool | None = None, can_delete_stories: bool | None = None,
        can_pin_messages: bool | None = None, can_manage_topics: bool | None = None,
        can_manage_direct_messages: bool | None = None, can_manage_tags: bool | None = None,
        can_send_welcome_messages: bool | None = None,
    ) -> bool:
        """Submit explicit rights only; the server may imply additional privileges.

        Additional Telegram rights are opt-in. Telegram callers must explicitly
        select can_restrict_members, because omission defaults to true for
        promoted channel admins. No destination type or server result is guessed.
        """
        flags = {
            "can_change_info": can_change_info, "can_post_messages": can_post_messages,
            "can_edit_messages": can_edit_messages, "can_delete_messages": can_delete_messages,
            "can_manage_video_chats": can_manage_video_chats, "can_invite_users": can_invite_users,
            "can_restrict_members": can_restrict_members,
        }
        telegram_flags = {
            "is_anonymous": is_anonymous, "can_manage_chat": can_manage_chat,
            "can_promote_members": can_promote_members, "can_post_stories": can_post_stories,
            "can_edit_stories": can_edit_stories, "can_delete_stories": can_delete_stories,
            "can_pin_messages": can_pin_messages, "can_manage_topics": can_manage_topics,
            "can_manage_direct_messages": can_manage_direct_messages, "can_manage_tags": can_manage_tags,
            "can_send_welcome_messages": can_send_welcome_messages,
        }
        if _webhook_platform(self) == "telegram":
            if can_restrict_members is None:
                raise ValueError("Telegram promotion requires an explicit can_restrict_members boolean.")
            flags.update(telegram_flags)
        elif any(value is not None for value in telegram_flags.values()):
            raise ValueError("Additional admin rights are available only for Telegram.")
        explicit = {key: value for key, value in flags.items() if value is not None}
        if not explicit:
            raise ValueError("Select at least one admin permission explicitly.")
        return await self._member_admin_action("promoteChatMember", chat_id, user_id, **explicit)

    async def _member_admin_action(self, method: str, chat_id: int | str, user_id: int, **flags: bool) -> bool:
        _check_native_telegram_chat_target(self, chat_id)
        self._validate_chat_id(chat_id)
        if type(user_id) is not int:
            raise TypeError("user_id must be an integer.")
        if _webhook_platform(self) == "telegram" and not 0 < user_id < 2**52:
            raise ValueError("user_id must be a positive Telegram identifier.")
        if any(type(value) is not bool for value in flags.values()):
            raise TypeError("Member administration flags must be booleans.")
        result = await self.call(method, chat_id=chat_id, user_id=user_id, **flags)
        if not isinstance(result, bool):
            raise ResponseError(f"{method} did not return a boolean result.")
        return result

    async def get_chat_members_count(self, chat_id: int | str) -> int:
        _check_native_telegram_chat_target(self, chat_id)
        self._validate_chat_id(chat_id)
        method = "getChatMemberCount" if _webhook_platform(self) == "telegram" else "getChatMembersCount"
        result = await self._private_request(method, {"chat_id": chat_id})
        if type(result) is not int or result < 0:
            raise ResponseError(f"{method} did not return a valid member count.")
        return result

    async def get_chat_administrators(
        self, chat_id: int | str, *, return_bots: bool | None = None,
    ) -> list[ChatMember]:
        """Read reported chat administrators; this is not an authorization check.

        An exact stock Bot using the native HTTPX POST path rejects plain
        response rows with non-admin or unknown roles. Preserve existing
        subclass and custom adapter paths.

        Telegram only: return_bots=True additionally requests bot
        administrators; False requests the provider's documented exclusion
        of other bots, and None omits the option. The returned list is a
        reported snapshot, not proof of completeness or current permission.
        """
        # Eligibility must exist before the request as well as afterward.
        # A one-shot custom adapter can restore stock methods while awaiting.
        native = (type(chat_id) is int or type(chat_id) is str) and _native_administrator_list_path(self)
        _check_native_telegram_chat_target(self, chat_id)
        self._validate_chat_id(chat_id)
        params: dict[str, Any] = {"chat_id": chat_id}
        if return_bots is not None:
            params.update(_administrator_return_bots_options(self, return_bots))
        result = await self._private_request("getChatAdministrators", params)
        if not isinstance(result, list):
            raise ResponseError("getChatAdministrators did not return a list of members.")
        if _webhook_platform(self) == "telegram":
            members = [self._parse_chat_member(item, "getChatAdministrators", telegram=True) for item in result]
        else:
            members = [self._parse_chat_member(item, "getChatAdministrators") for item in result]
        # Preserve all original member parsing, including error precedence.
        # The extra role contract only applies to demonstrably stock receipts.
        if native and _native_administrator_list_path(self):
            _check_reported_administrator_roles(result)
        return members

    @staticmethod
    def _parse_chat_member(result: object, method: str, *, telegram: bool = False) -> ChatMember:
        if not isinstance(result, dict) or not isinstance(result.get("status"), str):
            raise ResponseError(f"{method} did not return a member status.")
        user = result.get("user")
        if not isinstance(user, dict) or type(user.get("id")) is not int:
            raise ResponseError(f"{method} did not return a valid member user.")
        if telegram and not 0 < user["id"] < 2**52:
            raise ResponseError(f"{method} did not return a valid Telegram member user ID.")
        return ChatMember.from_dict(result, telegram=True) if telegram else ChatMember.from_dict(result)

    async def get_file(self, file_id: str) -> File:
        _check_download_file_id(file_id)
        result = await self._private_request("getFile", {"file_id": file_id})
        return _file_metadata(result, "getFile")

    @asynccontextmanager
    async def _stream_whole_file(
        self, url: str, translated_error_notes: list[str],
    ) -> AsyncIterator[httpx.Response]:
        original_error: BaseException | None = None
        try:
            async with self._open_whole_file(url) as response:
                try:
                    yield response
                except BaseException as error:
                    original_error = error
                    raise
        except Exception as error:
            if original_error is None or error is original_error:
                raise
            # A failed response close must not replace the error from processing
            # the download. Never attach the close exception (it may hold the URL).
            note = "Could not close the file download response."
            _add_cleanup_note(original_error, note)
            # Download translates HTTPX errors to fresh, URL-free errors.
            translated_error_notes.append(note)
        if original_error is not None:
            raise original_error

    @asynccontextmanager
    async def _open_whole_file(self, url: str) -> AsyncIterator[httpx.Response]:
        headers = {"Accept-Encoding": "identity"}
        defaults = getattr(self._http, "headers", None)
        if isinstance(defaults, httpx.Headers) and (
            "range" in defaults or "if-range" in defaults
        ):
            # HTTPX merges per-request headers into client defaults; omitting
            # Range here would still request a partial response. Remove it only
            # from this built request, without modifying the shared client.
            request = self._http.build_request("GET", url, headers=headers)
            request.headers.pop("Range", None)
            request.headers.pop("If-Range", None)
            response = await self._http.send(request, stream=True, follow_redirects=False)
            try:
                yield response
            finally:
                await response.aclose()
            return
        async with self._http.stream(
            "GET", url, headers=headers, follow_redirects=False,
        ) as response:
            yield response

    async def download_file(
        self, file_id: str, destination: Path | str, *, max_size: int | None = None,
    ) -> Path:
        """Request the whole file, check transfer framing where possible, and save without overwriting."""
        return await self._download_file(file_id, destination, max_size=max_size)

    async def _download_file(
        self, file_id: str, destination: Path | str, *, max_size: int | None,
        expected_unique_id: str | None = None,
    ) -> Path:
        _check_download_parameters(file_id, destination, max_size)
        target = _checked_download_target(destination)

        file = await self._private_request("getFile", {"file_id": file_id})
        if expected_unique_id is not None:
            reported = file.get("file_unique_id") if isinstance(file, dict) else None
            if type(reported) is not str or reported != expected_unique_id:
                raise ResponseError("getFile did not return the requested chat photo.")
        file_path = file.get("file_path") if isinstance(file, dict) else None
        if not isinstance(file_path, str) or not file_path.strip():
            raise ResponseError("getFile did not return a file path.")
        parts = _remote_file_parts(file_path)
        if parts is None:
            raise ResponseError("getFile returned an invalid file path.")
        encoded_path = "/".join(quote(part, safe="") for part in parts)
        url = f"{self._api_origin}/file/bot{self._token_path}/{encoded_path}"

        temporary = None
        network_failed = False
        decoding_failed = False
        rejected_status = None
        retry_after = None
        http_retry_after_seconds = None
        original_error: BaseException | None = None
        translated_error_notes: list[str] = []
        try:
            # Prefer comparing the declared length with unencoded file bytes.
            # Servers may still return an encoded representation; keep the
            # existing decoding and wire-length checks for those responses.
            async with self._stream_whole_file(url, translated_error_notes) as response:
                _check_file_download_status(
                    response.status_code, retry_after=_file_download_retry_after(response),
                    http_retry_after_seconds=_reported_http_retry_after_seconds(response),
                )
                if "Content-Range" in response.headers:
                    raise ResponseError("A complete file download must not include Content-Range.")
                length = response.headers.get("Content-Length")
                if length is not None and "Transfer-Encoding" in response.headers:
                    # A sender must not combine these framing fields. Even a
                    # matching byte count cannot resolve the ambiguous response.
                    raise ResponseError("File download returned both Transfer-Encoding and Content-Length.")
                encoding = response.headers.get("Content-Encoding", "identity").lower().strip()
                expected = None
                if length is not None:
                    # An intermediary may combine duplicate field lines. Only
                    # identical numeric lengths describe an unambiguous body.
                    declared = _normalized_download_length(length)
                    if encoding == "identity" or not response.is_stream_consumed:
                        expected = declared
                # HTTPX counts raw bytes before decompression. A custom client may
                # supply already-decoded content with no recoverable raw count.
                encoded = encoding != "identity"
                target.parent.mkdir(parents=True, exist_ok=True)
                stream = NamedTemporaryFile(dir=target.parent, suffix=".part", delete=False)
                temporary = Path(stream.name)
                try:
                    received_size = 0
                    async for chunk in _file_download_chunks(response, encoding):
                        received_size += len(chunk)
                        if max_size is not None and received_size > max_size:
                            raise FileTooLargeError(max_size, received_size)
                        if expected is not None:
                            observed = str(response.num_bytes_downloaded if encoded else received_size)
                            if (len(observed), observed) > (len(expected), expected):
                                raise ResponseError("File download did not match Content-Length.")
                        stream.write(chunk)
                    if expected is not None:
                        observed = str(response.num_bytes_downloaded if encoded else received_size)
                        if expected != observed:
                            raise ResponseError("File download did not match Content-Length.")
                except BaseException as error:
                    try:
                        stream.close()
                    except OSError:
                        # A failed flush/close must not obscure the reason the
                        # download stopped, or disclose the temporary filename.
                        note = "Could not close the temporary download file."
                        _add_cleanup_note(error, note)
                        translated_error_notes.append(note)
                    raise
                else:
                    # If the body succeeded, a close/flush failure is itself
                    # the primary error: never publish a possibly partial file.
                    stream.close()
            if os.name == "nt":
                temporary.rename(target)
            else:
                os.link(temporary, target)
        except httpx.HTTPStatusError as error:
            # A custom response hook can raise before the stream context is entered.
            rejected_status = error.response.status_code
            retry_after = _file_download_retry_after(error.response)
            http_retry_after_seconds = _reported_http_retry_after_seconds(error.response)
        except httpx.DecodingError:
            decoding_failed = True
        except httpx.RequestError:
            network_failed = True
        except BaseException as error:
            # Include cancellation without capturing an exception in the caller.
            original_error = error
            raise
        finally:
            if temporary is not None:
                try:
                    temporary.unlink(missing_ok=True)
                except OSError:
                    if original_error is not None:
                        _add_cleanup_note(original_error, "Could not remove the temporary download file.")
                    elif rejected_status is not None or network_failed or decoding_failed:
                        translated_error_notes.append("Could not remove the temporary download file.")
                    else:
                        raise
        try:
            if rejected_status is not None:
                # Do not chain the HTTPX exception; its URL includes the bot token.
                _check_file_download_status(rejected_status, retry_after=retry_after,
                                            http_retry_after_seconds=http_retry_after_seconds)
                raise ResponseError("The HTTP client rejected the file download response.")
            if decoding_failed:
                raise ResponseError("File download returned invalid response encoding.")
            if network_failed:
                raise NetworkError("Network error while downloading a Bale file.")
        except BatoonError as error:
            for note in translated_error_notes:
                _add_cleanup_note(error, note)
            raise
        return target

    async def delete_message(self, chat_id: int | str, message_id: int) -> bool:
        return await self._message_action("deleteMessage", chat_id, message_id)

    async def delete_messages(self, chat_id: int | str, message_ids: Sequence[int]) -> bool:
        """Request deletion of 1–100 explicit IDs in one Telegram chat.

        The caller must select the intended messages and have the necessary
        provider permissions. Telegram may skip missing messages and a true
        result is not a per-message deletion receipt. Caller order (including
        repeated IDs) is kept. No fallback, replay or alternate target is used.
        """
        if _webhook_platform(self) != "telegram":
            raise ValueError("Batch message deletion is available only on Telegram.")
        _check_native_telegram_chat_target(self, chat_id)
        _check_chat_target(chat_id)
        ids = _snapshot_telegram_message_ids(message_ids, strictly_increasing=False)
        result = await self._private_request("deleteMessages", {"chat_id": chat_id, "message_ids": ids})
        if type(result) is not bool:
            raise ResponseError("deleteMessages did not return a boolean result.")
        return result

    async def pin_chat_message(self, chat_id: int | str, message_id: int) -> bool:
        return await self._message_action("pinChatMessage", chat_id, message_id)

    async def unpin_chat_message(self, chat_id: int | str, message_id: int) -> bool:
        return await self._message_action("unpinChatMessage", chat_id, message_id)

    async def unpin_latest_chat_message(self, chat_id: int | str) -> bool:
        """Remove one pin: Bale selects the newest pinned message by its original send time."""
        _check_native_telegram_chat_target(self, chat_id)
        self._validate_chat_id(chat_id)
        result = await self._private_request("unpinChatMessage", {"chat_id": chat_id})
        if not isinstance(result, bool):
            raise ResponseError("unpinChatMessage did not return a boolean result.")
        return result

    def _check_typed_message_id(self, message_id: int) -> None:
        if _webhook_platform(self) == "telegram":
            _check_native_positive_id(message_id, "message_id")
        else:
            _check_exact_id(message_id, "message_id")

    async def _message_action(self, method: str, chat_id: int | str, message_id: int) -> bool:
        _check_native_telegram_chat_target(self, chat_id)
        _check_chat_target(chat_id)
        self._check_typed_message_id(message_id)
        result = await self._private_request(method, {"chat_id": chat_id, "message_id": message_id})
        if not isinstance(result, bool):
            raise ResponseError(f"{method} did not return a boolean result.")
        return result

    async def set_chat_title(self, chat_id: int | str, title: str) -> Any:
        """Change the title of a group or channel, not a private chat."""
        if not isinstance(title, str):
            raise TypeError("title must be a string.")
        return await self._chat_admin_action("setChatTitle", chat_id, title=title)

    async def set_chat_description(self, chat_id: int | str, description: str) -> Any:
        """Change the description of a group or channel."""
        if not isinstance(description, str):
            raise TypeError("description must be a string.")
        return await self._chat_admin_action("setChatDescription", chat_id, description=description)

    async def unpin_all_chat_messages(self, chat_id: int | str) -> bool:
        """Remove all pins in a chat without deleting any messages."""
        _check_native_telegram_chat_target(self, chat_id)
        self._validate_chat_id(chat_id)
        result = await self._private_request("unpinAllChatMessages", {"chat_id": chat_id})
        if not isinstance(result, bool):
            raise ResponseError("unpinAllChatMessages did not return a boolean result.")
        return result

    async def delete_chat_photo(self, chat_id: int | str) -> Any:
        """Remove the current photo of a group or channel, not a private chat."""
        return await self._chat_admin_action("deleteChatPhoto", chat_id)

    async def _chat_admin_action(self, method: str, chat_id: int | str, **params: str) -> Any:
        _check_native_telegram_chat_target(self, chat_id)
        _check_chat_target(chat_id)
        for field, value in params.items():
            _check_wire_unicode(value, field)
        # Keep the existing raw call extension seam and result.
        return await self.call(method, chat_id=chat_id, **params)

    async def forward_message(
        self, chat_id: int | str, from_chat_id: int | str, message_id: int, *,
        message_thread_id: int | None = None,
        disable_notification: bool | None = None, protect_content: bool | None = None,
    ) -> Message:
        """Forward a message; an explicit destination topic and flags are Telegram-only."""
        _check_native_telegram_chat_target(self, chat_id)
        _check_chat_target(chat_id)
        _check_native_telegram_chat_target(self, from_chat_id, "from_chat_id")
        _check_chat_target(from_chat_id, "from_chat_id")
        self._check_typed_message_id(message_id)
        result = await self._private_request(
            "forwardMessage", {"chat_id": chat_id, "from_chat_id": from_chat_id, "message_id": message_id,
                               **_single_transfer_options(self, message_thread_id, disable_notification, protect_content)},
        )
        forwarded = Message._from_optional_dict(self, result)
        if forwarded is None:
            raise ResponseError("forwardMessage did not return a message.")
        if not _matches_typed_destination(self, chat_id, forwarded.chat.id):
            raise ResponseError("forwardMessage did not return a message from the requested destination.")
        if not _ordinary_telegram_context(self, forwarded.raw):
            raise ResponseError("forwardMessage returned a message outside the ordinary chat context.")
        _check_sent_topic("forwardMessage", forwarded.raw, message_thread_id)
        return forwarded

    async def copy_message(
        self, chat_id: int | str, from_chat_id: int | str, message_id: int, *,
        message_thread_id: int | None = None,
        disable_notification: bool | None = None, protect_content: bool | None = None,
    ) -> int:
        """Copy a message and report its ID; destination topic and flags are Telegram-only."""
        _check_native_telegram_chat_target(self, chat_id)
        _check_chat_target(chat_id)
        _check_native_telegram_chat_target(self, from_chat_id, "from_chat_id")
        _check_chat_target(from_chat_id, "from_chat_id")
        self._check_typed_message_id(message_id)
        result = await self._private_request(
            "copyMessage", {"chat_id": chat_id, "from_chat_id": from_chat_id, "message_id": message_id,
                            **_single_transfer_options(self, message_thread_id, disable_notification, protect_content)},
        )
        copied_id = result.get("message_id") if isinstance(result, dict) else None
        if type(copied_id) is not int:
            raise ResponseError("copyMessage did not return a message ID.")
        return copied_id

    async def forward_messages(
        self, chat_id: int | str, from_chat_id: int | str, message_ids: Sequence[int], *,
        message_thread_id: int | None = None, disable_notification: bool | None = None,
        protect_content: bool | None = None,
    ) -> list[int]:
        """Forward 1–100 strictly increasing IDs in one Telegram request.

        Only reported new message IDs are returned; Telegram may skip items,
        report a scheduled ID of 0, or return an empty list. No fallback sends,
        replay or positional mapping to input IDs is attempted.
        """
        return await self._telegram_message_batch(
            "forwardMessages", chat_id, from_chat_id, message_ids, message_thread_id,
            disable_notification=disable_notification, protect_content=protect_content,
        )

    async def copy_messages(
        self, chat_id: int | str, from_chat_id: int | str, message_ids: Sequence[int], *,
        message_thread_id: int | None = None, disable_notification: bool | None = None,
        protect_content: bool | None = None, remove_caption: bool | None = None,
    ) -> list[int]:
        """Copy 1–100 strictly increasing IDs in one Telegram request.

        An optional remove_caption applies to the batch. Only reported new
        IDs are returned, possibly fewer than requested or none; a scheduled
        placeholder of 0 is not a usable message ID. The batch is never replayed.
        """
        return await self._telegram_message_batch(
            "copyMessages", chat_id, from_chat_id, message_ids, message_thread_id,
            disable_notification=disable_notification, protect_content=protect_content, remove_caption=remove_caption,
        )

    async def _telegram_message_batch(
        self, method: Literal["forwardMessages", "copyMessages"],
        chat_id: int | str, from_chat_id: int | str, message_ids: Sequence[int],
        message_thread_id: int | None, **options: bool | None,
    ) -> list[int]:
        if _webhook_platform(self) != "telegram":
            raise ValueError("Batch message transfers are available only on Telegram.")
        _check_native_telegram_chat_target(self, chat_id)
        _check_native_telegram_chat_target(self, from_chat_id, "from_chat_id")
        ids = _snapshot_telegram_message_ids(message_ids, strictly_increasing=True)
        result = await self._private_request(
            method, {
                "chat_id": chat_id, "from_chat_id": from_chat_id, "message_ids": ids,
                **_transfer_topic_params(self, message_thread_id), **_transfer_boolean_options(self, **options),
            },
        )
        if not isinstance(result, list) or len(result) > len(ids):
            raise ResponseError(f"{method} did not return a valid batch of message IDs.")
        reported: list[int] = []
        for row in result:
            message_id = row.get("message_id") if isinstance(row, dict) else None
            if type(message_id) is not int or not 0 <= message_id < 2**63:
                raise ResponseError(f"{method} did not return a valid batch of message IDs.")
            reported.append(message_id)
        return reported

    async def leave_chat(self, chat_id: int | str) -> bool:
        """Explicitly remove this bot from a group or channel."""
        _check_native_telegram_chat_target(self, chat_id)
        self._validate_chat_id(chat_id)
        result = await self._private_request("leaveChat", {"chat_id": chat_id})
        if not isinstance(result, bool):
            raise ResponseError("leaveChat did not return a boolean result.")
        return result

    async def send_chat_action(
        self, chat_id: int | str, action: ChatAction, *, message_thread_id: int | None = None,
    ) -> bool:
        """Send one provider-supported status indicator; topics are Telegram-only."""
        _check_native_telegram_chat_target(self, chat_id)
        self._validate_chat_id(chat_id)
        if not isinstance(action, str):
            raise TypeError("action must be a string.")
        telegram = getattr(self, "_platform", "bale") == "telegram"
        if action not in (_CHAT_ACTIONS if telegram else _BALE_CHAT_ACTIONS):
            if telegram:
                raise ValueError("action must be a documented Telegram ChatAction.")
            raise ValueError("action must be a documented Bale ChatAction.")
        params: dict[str, Any] = {"chat_id": chat_id, "action": action}
        if message_thread_id is not None:
            if not telegram:
                raise ValueError("Bale chat actions cannot target a topic.")
            _check_native_positive_id(message_thread_id, "message_thread_id")
            params["message_thread_id"] = message_thread_id
        result = await self._private_request("sendChatAction", params)
        if not isinstance(result, bool):
            raise ResponseError("sendChatAction did not return a boolean result.")
        return result

    async def send_message_draft(
        self, chat_id: int, draft_id: int, text: str, *, message_thread_id: int | None = None,
        can_stop: bool | None = None, keep_on_stop: bool | None = None,
    ) -> bool:
        """Show one temporary plain-text preview in a Telegram private chat.

        Reuse a caller-owned nonzero draft ID for animated updates. This is
        not a sent message; explicitly send the final response separately.
        Stop requests are reported to the caller, not acted on by the SDK.
        """
        if _webhook_platform(self) != "telegram":
            raise ValueError("Typed send_message_draft is available only for Telegram.")
        _check_exact_id(chat_id, "chat_id")
        if not 0 < chat_id < 2**52:
            raise ValueError("A draft requires a positive bounded private chat ID.")
        _check_exact_id(draft_id, "draft_id")
        if draft_id == 0 or not -(2**63) <= draft_id < 2**63:
            raise ValueError("draft_id must be nonzero and fit a signed 64-bit integer.")
        if type(text) is not str:
            raise TypeError("Draft text must be a plain string.")
        _check_admin_text(text, "draft text", 4096, empty=True, nonblank=False)
        params: dict[str, Any] = {"chat_id": chat_id, "draft_id": draft_id, "text": text}
        if message_thread_id is not None:
            _check_native_positive_id(message_thread_id, "message_thread_id")
            # The upstream forum-topic parser uses a signed 32-bit value.
            # Do not let an oversized ID truncate into another destination.
            if message_thread_id >= 2**31:
                raise ValueError("Draft topic ID must fit a positive signed 32-bit integer.")
            params["message_thread_id"] = message_thread_id
        params.update(_draft_stop_options(can_stop, keep_on_stop))
        result = await self._private_request("sendMessageDraft", params)
        if type(result) is not bool:
            raise ResponseError("sendMessageDraft did not return a boolean result.")
        return result

    async def send_message(
        self, chat_id: int | str, text: str, **params: Any,
    ) -> dict[str, Any]:
        result = await self.call("sendMessage", chat_id=chat_id, text=text, **params)
        if not isinstance(result, dict):
            raise ResponseError("sendMessage did not return a message object.")
        return result

    async def send_text(self, chat_id: int | str, text: str, **params: Any) -> Message:
        """Send text once and return the sent Message instead of the raw dictionary.

        Optional reply_to_message_id and message_thread_id must be integers or None.
        For an integer or ASCII numeric-string destination, the returned message must belong to that chat.
        """
        _check_native_telegram_chat_target(self, chat_id)
        self._validate_chat_id(chat_id)
        if not isinstance(text, str):
            raise TypeError("text must be a string.")
        if not text.strip():
            raise ValueError("text must not be empty or whitespace only.")
        _check_wire_unicode(text, "text")
        _check_reply_ids(params)
        if _webhook_platform(self) == "telegram":
            _check_bound_telegram_context_params(self, params)
            # **params is owned by this call. No legacy keys means the reply
            # translator would only copy it without changing the wire shape.
            if "reply_to_message_id" in params or "allow_sending_without_reply" in params:
                params = _telegram_reply_parameters(params)
            params = _telegram_link_preview_options(params)
        if _native_telegram_private_path(self, send_message=True):
            result = await self._private_request("sendMessage", {"chat_id": chat_id, "text": text, **params})
        else:
            # Preserve the explicit raw transport seam of legacy/custom Bots.
            result = await self.send_message(chat_id, text, **params)
        sent = Message._from_optional_dict(self, result)
        if sent is None:
            raise ResponseError("sendMessage did not return a message.")
        if not _matches_typed_destination(self, chat_id, sent.chat.id):
            raise ResponseError("sendMessage did not return a message from the requested destination.")
        if not _ordinary_telegram_context(self, sent.raw):
            raise ResponseError("sendMessage returned a message outside the ordinary chat context.")
        _check_sent_topic("sendMessage", sent.raw, params.get("message_thread_id"))
        return sent

    async def set_message_reaction(
        self, chat_id: int | str, message_id: int, emoji: str | None, *,
        is_big: bool = False,
    ) -> bool:
        """Explicitly set one built-in Telegram reaction, or clear with None."""
        if _webhook_platform(self) != "telegram":
            raise ValueError("Typed set_message_reaction is available only for Telegram.")
        if type(chat_id) not in (int, str):
            raise TypeError("chat_id must be an integer or string.")
        _check_native_telegram_chat_target(self, chat_id)
        self._validate_chat_id(chat_id)
        numeric_text = chat_id[1:] if type(chat_id) is str and chat_id[:1] in ("-", "+") else chat_id
        if chat_id == 0 or (
            type(numeric_text) is str and numeric_text and all(char == "0" for char in numeric_text)
        ):
            raise ValueError("chat_id must not be zero.")
        self._check_typed_message_id(message_id)
        if type(is_big) is not bool:
            raise TypeError("is_big must be a boolean.")
        reactions: list[dict[str, str]] = []
        if emoji is None:
            if is_big:
                raise ValueError("A reaction animation requires an emoji.")
        else:
            if type(emoji) is not str:
                raise TypeError("emoji must be a plain string or None.")
            if emoji not in _TELEGRAM_REACTION_EMOJI:
                raise ValueError("emoji must be a supported built-in Telegram reaction.")
            reactions.append({"type": "emoji", "emoji": emoji})
        result = await self._private_request("setMessageReaction", {
            "chat_id": chat_id, "message_id": message_id, "reaction": reactions, "is_big": is_big,
        })
        if type(result) is not bool:
            raise ResponseError("setMessageReaction did not return a boolean result.")
        return result

    async def send_dice(
        self, chat_id: int | str, emoji: str = "🎲", *,
        message_thread_id: int | None = None, reply_to_message_id: int | None = None,
    ) -> Message:
        """Send one Telegram dice animation and return the provider-reported result.

        The library does not choose the result or guarantee fairness, delivery,
        or any game outcome. This helper has no wagering or payment behavior.
        """
        if _webhook_platform(self) != "telegram":
            raise ValueError("Typed send_dice is available only for Telegram.")
        if type(chat_id) not in (int, str):
            raise TypeError("chat_id must be an integer or string.")
        _check_native_telegram_chat_target(self, chat_id)
        self._validate_chat_id(chat_id)
        numeric_text = chat_id[1:] if type(chat_id) is str and chat_id[:1] in ("-", "+") else chat_id
        if chat_id == 0 or (
            type(numeric_text) is str and numeric_text and all(char == "0" for char in numeric_text)
        ):
            raise ValueError("chat_id must not be zero.")
        if type(emoji) is not str:
            raise TypeError("Dice emoji must be a plain string.")
        if emoji not in _TELEGRAM_DICE_MAX:
            raise ValueError("Unsupported Telegram dice emoji.")
        params: dict[str, Any] = {
            "chat_id": chat_id, "emoji": emoji,
            **_transfer_topic_params(self, message_thread_id, operation="sending a dice animation"),
        }
        if reply_to_message_id is not None:
            params["reply_to_message_id"] = reply_to_message_id
            params = _telegram_reply_parameters(params)
        result = await self._private_request("sendDice", params)
        sent = Message._from_optional_dict(self, result)
        if sent is None or not _matches_typed_destination(self, chat_id, sent.chat.id):
            raise ResponseError("sendDice did not return a message from the requested destination.")
        if not _ordinary_telegram_context(self, sent.raw):
            raise ResponseError("sendDice returned a message outside the ordinary Telegram context.")
        _check_sent_topic("sendDice", sent.raw, message_thread_id)
        dice = Message._telegram_dice_record(sent)
        if dice is None or dice.emoji != emoji:
            raise ResponseError("sendDice did not return the requested valid dice result.")
        return sent

    async def answer_inline_query(
        self, inline_query_id: str, results: Sequence[InlineArticle], *,
        cache_time: int = 0, is_personal: bool = True,
    ) -> bool:
        """Return explicit plain article choices to a Telegram inline query once."""
        if _webhook_platform(self) != "telegram":
            raise ValueError("Typed answer_inline_query is available only for Telegram.")
        identifier = _inline_plain_text(inline_query_id, "Inline query ID", 256, max_bytes=256)
        if type(cache_time) is not int:
            raise TypeError("cache_time must be an integer.")
        if not 0 <= cache_time < 2**31:
            raise ValueError("cache_time must be between 0 and 2147483647 seconds.")
        if type(is_personal) is not bool:
            raise TypeError("is_personal must be a boolean.")
        if not isinstance(results, Sequence) or isinstance(results, (str, bytes, bytearray, memoryview)):
            raise TypeError("results must be a sequence of InlineArticle.")
        snapshot = tuple(islice(results, 51))
        if len(snapshot) > 50:
            raise ValueError("Telegram inline queries accept at most 50 results.")
        wire: list[dict[str, Any]] = []
        seen: set[str] = set()
        for article in snapshot:
            if type(article) is not InlineArticle:
                raise TypeError("Each inline result must be an InlineArticle.")
            item = InlineArticle._snapshot(article)
            result_id = item["id"]
            if result_id in seen:
                raise ValueError("Inline result IDs must be unique within the answer.")
            seen.add(result_id)
            wire.append(item)
        result = await self._private_request("answerInlineQuery", {
            "inline_query_id": identifier, "results": wire,
            "cache_time": cache_time, "is_personal": is_personal,
        })
        if type(result) is not bool:
            raise ResponseError("answerInlineQuery did not return a boolean result.")
        return result

    async def send_poll(
        self, chat_id: int | str, question: str, options: Sequence[str], *,
        is_anonymous: bool | None = None, allows_multiple_answers: bool | None = None,
        message_thread_id: int | None = None,
    ) -> Message:
        """Send a regular Telegram text poll; no quiz or advanced poll modes."""
        if _webhook_platform(self) != "telegram":
            raise ValueError("Typed send_poll is available only for Telegram.")
        if type(chat_id) not in (int, str):
            raise TypeError("chat_id must be an integer or string.")
        _check_native_telegram_chat_target(self, chat_id)
        self._validate_chat_id(chat_id)
        numeric_text = chat_id[1:] if type(chat_id) is str and chat_id[:1] in ("-", "+") else chat_id
        if chat_id == 0 or (
            type(numeric_text) is str and numeric_text and all(char == "0" for char in numeric_text)
        ):
            raise ValueError("chat_id must not be zero.")
        if type(question) is not str:
            raise TypeError("Poll question must be a plain string.")
        _check_admin_text(question, "question", 300, empty=False, nonblank=True)
        if not isinstance(options, Sequence) or isinstance(options, (str, bytes, bytearray, memoryview)):
            raise TypeError("Poll options must be a sequence of strings.")
        snapshot = tuple(islice(options, 13))
        if not 1 <= len(snapshot) <= 12:
            raise ValueError("A Telegram poll must contain 1–12 options.")
        for option in snapshot:
            if type(option) is not str:
                raise TypeError("Each poll option must be a plain string.")
            _check_admin_text(option, "poll option", 100, empty=False, nonblank=True)

        params: dict[str, Any] = {
            "chat_id": chat_id, "question": question, "type": "regular",
            "options": [{"text": option} for option in snapshot],
        }
        for name, value in (("is_anonymous", is_anonymous),
                            ("allows_multiple_answers", allows_multiple_answers)):
            if value is not None:
                if type(value) is not bool:
                    raise TypeError(f"{name} must be a boolean or None.")
                params[name] = value
        if message_thread_id is not None:
            _check_native_positive_id(message_thread_id, "message_thread_id")
            params["message_thread_id"] = message_thread_id

        result = await self._private_request("sendPoll", params)
        sent = Message._from_optional_dict(self, result)
        if sent is None or not _matches_typed_destination(self, chat_id, sent.chat.id):
            raise ResponseError("sendPoll did not return a message from the requested destination.")
        if not _ordinary_telegram_context(self, sent.raw):
            raise ResponseError("sendPoll returned a message outside the ordinary Telegram context.")
        _check_sent_topic("sendPoll", sent.raw, message_thread_id)
        poll = sent.poll
        raw_poll = sent.raw.get("poll")
        if (
            poll is None or poll.type != "regular" or not isinstance(raw_poll, dict)
            or poll.is_anonymous is not (True if is_anonymous is None else is_anonymous)
            or raw_poll.get("allows_multiple_answers") is not (
                False if allows_multiple_answers is None else allows_multiple_answers
            )
        ):
            raise ResponseError("sendPoll did not return the requested regular poll settings.")
        if poll.question != question or tuple(option.text for option in poll.options) != snapshot:
            raise ResponseError("sendPoll did not return the requested question and ordered options.")
        return sent

    async def stop_poll(self, chat_id: int | str, message_id: int) -> Poll:
        """Explicitly close a Telegram bot-sent poll in an ordinary chat once."""
        if _webhook_platform(self) != "telegram":
            raise ValueError("Typed stop_poll is available only for Telegram.")
        if type(chat_id) not in (int, str):
            raise TypeError("chat_id must be an integer or string.")
        _check_native_telegram_chat_target(self, chat_id)
        self._validate_chat_id(chat_id)
        numeric_text = chat_id[1:] if type(chat_id) is str and chat_id[:1] in ("-", "+") else chat_id
        if chat_id == 0 or (
            type(numeric_text) is str and numeric_text and all(char == "0" for char in numeric_text)
        ):
            raise ValueError("chat_id must not be zero.")
        self._check_typed_message_id(message_id)
        result = await self._private_request("stopPoll", {"chat_id": chat_id, "message_id": message_id})
        poll = Poll._from_optional_dict(result)
        if poll is None or poll.is_closed is not True:
            raise ResponseError("stopPoll did not return a valid closed poll.")
        return poll

    async def ask_review(self, user_id: int, delay_seconds: int) -> bool:
        """Ask Bale to show its review form to a user after the requested delay."""
        if _webhook_platform(self) == "telegram":
            raise ValueError("ask_review is available only for Bale.")
        _check_exact_id(user_id, "user_id")
        if user_id <= 0:
            raise ValueError("user_id must be positive.")
        _check_exact_id(delay_seconds, "delay_seconds")
        if delay_seconds < 0:
            raise ValueError("delay_seconds must not be negative.")
        result = await self._private_request("askReview", {"user_id": user_id, "delay_seconds": delay_seconds})
        if not isinstance(result, bool):
            raise ResponseError("askReview did not return a boolean result.")
        return result

    async def send_contact(
        self, chat_id: int | str, phone_number: str | int, first_name: str, *,
        last_name: str | None = None, reply_to_message_id: int | None = None,
        reply_markup: _ReplyMarkup | None = None, message_thread_id: int | None = None,
    ) -> Message:
        """Send a contact card; destination topics are Telegram-only.

        Use a string to preserve leading zeros and a '+' prefix.
        """
        if not isinstance(phone_number, (str, int)) or isinstance(phone_number, bool):
            raise TypeError("phone_number must be a string or an integer.")
        if isinstance(phone_number, str) and not phone_number.strip():
            raise ValueError("phone_number must not be blank.")
        if isinstance(phone_number, str):
            _check_wire_unicode(phone_number, "phone_number")
        telegram_integer = (
            isinstance(phone_number, int) and getattr(self, "_platform", "bale") == "telegram"
        )
        if telegram_integer:
            # Native conversion bypasses custom integer-subclass coercion hooks.
            assert isinstance(phone_number, int)
            phone_number = int.__int__(phone_number)
        if isinstance(phone_number, int) and phone_number <= 0:
            raise ValueError("An integer phone_number must be positive.")
        if not isinstance(first_name, str):
            raise TypeError("first_name must be a string.")
        if not first_name.strip():
            raise ValueError("first_name must not be blank.")
        _check_wire_unicode(first_name, "first_name")
        if last_name is not None and not isinstance(last_name, str):
            raise TypeError("last_name must be a string or None.")
        if last_name is not None:
            _check_wire_unicode(last_name, "last_name")

        if telegram_integer:
            # Telegram requires a string, while Bale still accepts a JSON integer.
            try:
                phone_number = str(phone_number)
            except ValueError:
                raise ValueError("Integer phone_number cannot be represented as decimal text.") from None
        params: dict[str, Any] = {
            "chat_id": chat_id, "phone_number": phone_number, "first_name": first_name,
            **_transfer_topic_params(self, message_thread_id, operation="sending a contact"),
        }
        if last_name is not None:
            params["last_name"] = last_name
        return await self._send_contact_or_location(
            "sendContact", params, reply_to_message_id, reply_markup,
        )

    async def send_location(
        self, chat_id: int | str, latitude: float, longitude: float, *,
        horizontal_accuracy: float | None = None, reply_to_message_id: int | None = None,
        reply_markup: _ReplyMarkup | None = None,
        live_period: int | None = None, heading: int | None = None,
        proximity_alert_radius: int | None = None, message_thread_id: int | None = None,
    ) -> Message:
        """Send a map point; Telegram also permits live fields and destination topics.

        This sends only the supplied coordinates once, without tracking,
        automatic updates, or extending/stopping a live location.
        """
        _check_location_value("latitude", latitude, -90, 90)
        _check_location_value("longitude", longitude, -180, 180)
        params: dict[str, Any] = {"chat_id": chat_id, "latitude": latitude, "longitude": longitude,
                                  **_transfer_topic_params(self, message_thread_id, operation="sending a location")}
        params.update(_telegram_live_location_options(
            self, live_period=live_period, heading=heading, proximity_alert_radius=proximity_alert_radius,
        ))
        if horizontal_accuracy is not None:
            _check_location_value("horizontal_accuracy", horizontal_accuracy, 0, 1500)
            params["horizontal_accuracy"] = horizontal_accuracy
        return await self._send_contact_or_location(
            "sendLocation", params, reply_to_message_id, reply_markup,
        )

    async def _send_contact_or_location(
        self, method: str, params: dict[str, Any], reply_to_message_id: int | None,
        reply_markup: _ReplyMarkup | None,
    ) -> Message:
        chat_id = params["chat_id"]
        _check_native_telegram_chat_target(self, chat_id)
        self._validate_chat_id(chat_id)
        _check_reply_ids({"reply_to_message_id": reply_to_message_id})
        if reply_to_message_id is not None:
            params["reply_to_message_id"] = reply_to_message_id
        if reply_markup is not None:
            params["reply_markup"] = reply_markup
        if getattr(self, "_platform", "bale") == "telegram":
            params = _telegram_reply_parameters(params)
        result = await self._private_request(method, params)
        message = Message._from_optional_dict(self, result)
        if message is None:
            raise ResponseError(f"{method} did not return a message.")
        if not _matches_typed_destination(self, chat_id, message.chat.id):
            raise ResponseError(f"{method} did not return a message from the requested destination.")
        if not _ordinary_telegram_context(self, message.raw):
            raise ResponseError(f"{method} returned a message outside the ordinary chat context.")
        _check_sent_topic(method, message.raw, params.get("message_thread_id"))
        return message

    async def send_photo(self, chat_id: int | str, photo: Path | str, **params: Any) -> Message:
        return await self._send_media("sendPhoto", "photo", chat_id, photo, params)

    async def send_video(self, chat_id: int | str, video: Path | str, **params: Any) -> Message:
        return await self._send_media("sendVideo", "video", chat_id, video, params)

    async def send_media_group(
        self, chat_id: int | str, media: Sequence[AlbumPhoto | AlbumVideo | AlbumDocument | AlbumAudio], *,
        reply_to_message_id: int | None = None, message_thread_id: int | None = None,
    ) -> list[Message]:
        """Send an album once.

        Bale supports photos/videos. Telegram supports groups of 2–10
        items: photos/videos, documents only, or audio only. Destination
        topics are Telegram-only. A malformed receipt does not mean nothing
        was sent; never automatically replay the operation.
        """
        _check_native_telegram_chat_target(self, chat_id)
        self._validate_chat_id(chat_id)
        _check_reply_ids({"reply_to_message_id": reply_to_message_id})
        telegram = _webhook_platform(self) == "telegram"
        topic_params = _transfer_topic_params(self, message_thread_id, operation="sending a media group")
        items = _snapshot_media_group(self, media)
        reply_options: dict[str, Any] = {}
        if reply_to_message_id is not None:
            reply_options["reply_to_message_id"] = reply_to_message_id
            if telegram:
                reply_options = _telegram_reply_parameters(reply_options)
        with _prepare_album(items) as (entries, files):
            params: dict[str, Any] = {"chat_id": chat_id, "media": entries, **topic_params, **reply_options}
            result = await self._private_request("sendMediaGroup", params, files=files or None)
        if not isinstance(result, list) or len(result) != len(entries):
            raise ResponseError("sendMediaGroup returned an unexpected message list.")
        messages = []
        response_chat_id: int | None = None
        message_ids: set[int] = set()
        for data in result:
            message = Message._from_optional_dict(self, data)
            if message is None:
                raise ResponseError("sendMediaGroup returned an invalid message.")
            # Even for a username, every receipt must describe the same chat.
            wrong_chat = (not _matches_typed_destination(self, chat_id, message.chat.id)
                          if response_chat_id is None else message.chat.id != response_chat_id)
            if wrong_chat:
                raise ResponseError("sendMediaGroup did not return messages from the requested destination.")
            response_chat_id = message.chat.id
            if telegram and not _ordinary_telegram_context(self, message.raw):
                raise ResponseError("sendMediaGroup returned a message outside the ordinary chat context.")
            _check_sent_topic("sendMediaGroup", message.raw, message_thread_id)
            if message.message_id in message_ids:
                raise ResponseError("sendMediaGroup returned duplicate message IDs.")
            message_ids.add(message.message_id)
            messages.append(message)
        return messages

    async def send_document(
        self, chat_id: int | str, document: Path | str, **params: Any,
    ) -> Message:
        return await self._send_media("sendDocument", "document", chat_id, document, params)

    async def send_audio(
        self, chat_id: int | str, audio: Path | str, *, caption: str | None = None,
        reply_to_message_id: int | None = None, reply_markup: _ReplyMarkup | None = None,
        message_thread_id: int | None = None,
    ) -> Message:
        """Send an MP3 or M4A file that Bale shows in the audio player."""
        return await self._send_documented_media(
            "sendAudio", "audio", chat_id, audio, caption=caption,
            reply_to_message_id=reply_to_message_id, reply_markup=reply_markup,
            message_thread_id=message_thread_id,
        )

    async def send_voice(
        self, chat_id: int | str, voice: Path | str, *, caption: str | None = None,
        reply_to_message_id: int | None = None, reply_markup: _ReplyMarkup | None = None,
        message_thread_id: int | None = None,
    ) -> Message:
        """Send a file as a voice message."""
        return await self._send_documented_media(
            "sendVoice", "voice", chat_id, voice, caption=caption,
            reply_to_message_id=reply_to_message_id, reply_markup=reply_markup,
            message_thread_id=message_thread_id,
        )

    async def send_animation(
        self, chat_id: int | str, animation: Path | str, *,
        reply_to_message_id: int | None = None, reply_markup: _ReplyMarkup | None = None,
        message_thread_id: int | None = None,
    ) -> Message:
        """Send a GIF or a silent H.264/MPEG-4 AVC animation."""
        return await self._send_documented_media(
            "sendAnimation", "animation", chat_id, animation,
            reply_to_message_id=reply_to_message_id, reply_markup=reply_markup,
            message_thread_id=message_thread_id,
        )

    async def send_sticker(
        self, chat_id: int | str, sticker: Path | str, *,
        message_thread_id: int | None = None, reply_to_message_id: int | None = None,
        reply_markup: _ReplyMarkup | None = None,
    ) -> Message:
        """Send a sticker; topics, replies and markup are Telegram-only."""
        params: dict[str, Any] = _transfer_topic_params(
            self, message_thread_id, operation="sending a sticker",
        )
        for name, value in (("reply_to_message_id", reply_to_message_id), ("reply_markup", reply_markup)):
            if value is not None:
                if _webhook_platform(self) != "telegram":
                    raise TypeError(f"{name} for sending a sticker is available only on Telegram.")
                params[name] = value
        if reply_markup is not None and not isinstance(
            reply_markup, (InlineKeyboard, ReplyKeyboardMarkup, ReplyKeyboardRemove, dict),
        ):
            raise TypeError("reply_markup must be a supported keyboard or dictionary.")
        return await self._send_media("sendSticker", "sticker", chat_id, sticker, params)

    async def get_sticker_set(self, name: str) -> TelegramStickerSet:
        """Read reported Telegram sticker-pack metadata by an explicit name.

        Returns detached typed stickers, in provider order, and an optional
        thumbnail. No file is downloaded; this does not verify ownership,
        current permissions, identity, or whether a reported ID is reusable.
        """
        if _webhook_platform(self) != "telegram":
            raise ValueError("get_sticker_set is available only for Telegram.")
        # The lookup API takes a name, not the narrower new-pack grammar.
        _check_admin_text(name, "name", 256, empty=False, nonblank=True)
        raw = await self._private_request("getStickerSet", {"name": name})
        if type(raw) is not dict:
            raise ResponseError("getStickerSet did not return a valid sticker set.")
        reported_name, title, sticker_type = raw.get("name"), raw.get("title"), raw.get("sticker_type")
        stickers = raw.get("stickers")
        if (not all(type(value) is str and value.strip() and _wire_unicode(value)
                    for value in (reported_name, title, sticker_type))
                or type(stickers) is not list):
            raise ResponseError("getStickerSet did not return a valid sticker set.")
        assert isinstance(reported_name, str) and isinstance(title, str) and isinstance(sticker_type, str)
        parsed = []
        for item in stickers:
            data = _media_item(item, ints=("width", "height"), strings=("type",))
            if data is None or not data["type"].strip() or not _wire_unicode(data["type"]):
                raise ResponseError("getStickerSet returned an invalid sticker.")
            parsed.append(Sticker.from_dict(data))
        thumb = _media_item(raw.get("thumbnail"), ints=("width", "height"))
        thumbnail = PhotoSize.from_dict(thumb) if thumb is not None else None
        return TelegramStickerSet(reported_name, title, sticker_type, tuple(parsed), thumbnail)

    async def upload_sticker_file(self, user_id: int, sticker: Path) -> Any:
        """Upload a local sticker for a pack; return the provider's raw result."""
        self._check_sticker_owner(user_id)
        if not isinstance(sticker, Path):
            raise TypeError("sticker must be a pathlib.Path.")
        suffix = sticker.suffix.casefold()
        if suffix not in {".webp", ".png", ".tgs", ".webm"}:
            raise ValueError("sticker must have a .webp, .png, .tgs, or .webm extension.")
        params: dict[str, Any] = {"user_id": user_id}
        if getattr(self, "_platform", "bale") == "telegram":
            # Use Telegram's declared format from the already required suffix.
            # The server still validates actual image/animation/video content.
            params["sticker_format"] = {
                ".webp": "static", ".png": "static", ".tgs": "animated", ".webm": "video",
            }[suffix]
        with _open_upload_file(sticker, "sticker") as stream:
            return await self._private_request(
                "uploadStickerFile", params,
                files={"sticker": (sticker.name, stream)},
            )

    async def upload_sticker_file_info(self, user_id: int, sticker: Path) -> File:
        """Explicitly upload once and validate the reported File receipt.

        Uses the existing platform-specific upload (including Telegram format
        selection), without another metadata request. A malformed receipt
        does not mean the upload failed; never automatically replay it.
        The reported IDs do not guarantee that the file can be reused.
        Absent or malformed optional fields, including sizes outside the
        provider's reported 52-bit range, remain unknown (None).
        upload_sticker_file remains available for the unvalidated raw result.
        """
        result = await self.upload_sticker_file(user_id, sticker)
        return _file_metadata(result, "uploadStickerFile", exact=True)

    async def create_new_sticker_set(
        self, user_id: int, name: str, title: str, stickers: Sequence[Mapping[str, Any]],
    ) -> bool:
        """Create a pack from 1–50 raw caller-provided provider InputSticker objects."""
        self._check_sticker_owner(user_id)
        self._check_sticker_set_name(name)
        _check_admin_text(title, "title", 64, empty=False, nonblank=True)
        if not isinstance(stickers, Sequence) or isinstance(stickers, (str, bytes, bytearray, memoryview)):
            raise TypeError("stickers must be a sequence of raw InputSticker objects.")
        count = len(stickers)
        if not 1 <= count <= 50:
            raise ValueError("stickers must contain 1–50 raw InputSticker objects.")
        if getattr(self, "_platform", "bale") == "telegram":
            # A caller provides the name including the correct bot username.
            # Check only its local shape, never guess identity or perform getMe.
            prefix, marker, username = name.lower().rpartition("_by_")
            if "__" in name or not prefix or not marker or not username:
                raise ValueError("Telegram sticker set name must end with _by_<bot_username> without consecutive underscores.")
            items = tuple(islice(stickers, 51))
            if len(items) != count:
                raise ValueError("Telegram sticker sequence size changed or does not match the sequence.")
            return await self._sticker_pack_action(
                "createNewStickerSet", user_id=user_id, name=name, title=title,
                stickers=[self._telegram_input_sticker(sticker) for sticker in items],
            )
        return await self._sticker_pack_action(
            "createNewStickerSet", user_id=user_id, name=name, title=title,
            sticker=[self._raw_input_sticker(sticker) for sticker in stickers],
        )

    async def add_sticker_to_set(
        self, user_id: int, name: str, sticker: Mapping[str, Any],
    ) -> bool:
        """Add one raw caller-provided provider InputSticker object to a pack."""
        self._check_sticker_owner(user_id)
        self._check_sticker_set_name(name)
        value = (self._telegram_input_sticker(sticker) if getattr(self, "_platform", "bale") == "telegram"
                 else self._raw_input_sticker(sticker))
        return await self._sticker_pack_action(
            "addStickerToSet", user_id=user_id, name=name, sticker=value,
        )

    @staticmethod
    def _check_sticker_owner(user_id: int) -> None:
        _check_exact_id(user_id, "user_id")
        if user_id <= 0:
            raise ValueError("user_id must be positive.")

    @staticmethod
    def _check_sticker_set_name(name: str) -> None:
        if not isinstance(name, str):
            raise TypeError("name must be a string.")
        if not (
            name and len(name) <= 64 and name.isascii() and name[0].isalpha()
            and all(char.isalnum() or char == "_" for char in name)
        ):
            raise ValueError("name must be 1–64 ASCII letters, digits or underscores, starting with a letter.")

    def _telegram_input_sticker(self, sticker: Mapping[str, Any]) -> dict[str, Any]:
        value = self._raw_input_sticker(sticker)
        reference, sticker_format, emoji_list = value.get("sticker"), value.get("format"), value.get("emoji_list")
        if type(sticker_format) is not str or sticker_format not in ("static", "animated", "video"):
            raise ValueError("Telegram InputSticker requires format: static, animated, or video.")
        _check_file_reference(reference, "InputSticker sticker")
        if sticker_format != "static" and isinstance(reference, str) and _is_http_file_url(reference):
            raise ValueError("Telegram animated and video InputSticker require a file ID, not a URL.")
        if (type(emoji_list) is not list or not 1 <= len(emoji_list) <= 20
                or any(type(emoji) is not str or not emoji.strip() for emoji in emoji_list)):
            raise ValueError("Telegram InputSticker requires an emoji_list of 1–20 nonblank strings.")
        return value

    @staticmethod
    def _raw_input_sticker(sticker: Mapping[str, Any]) -> dict[str, Any]:
        if not isinstance(sticker, Mapping) or any(not isinstance(key, str) for key in sticker):
            raise TypeError("sticker must be a raw InputSticker object with string keys.")
        if not sticker:
            raise ValueError("The raw InputSticker object must not be empty.")
        value = dict(sticker)
        pending: list[object] = [value]
        visited: set[int] = set()
        while pending:
            node = pending.pop()
            if id(node) in visited:
                continue
            if isinstance(node, dict):
                if any(not isinstance(key, str) for key in node):
                    raise TypeError("InputSticker objects must contain only string keys.")
                visited.add(id(node))
                pending.extend(node.values())
            elif isinstance(node, (list, tuple)):
                visited.add(id(node))
                pending.extend(node)
        try:
            encoded = json.dumps(value, ensure_ascii=False, allow_nan=False).encode("utf-8")
        except (TypeError, ValueError, RecursionError):
            pass
        else:
            # Keep all documented-as-raw fields intact, with no references to caller containers.
            return json.loads(encoded)
        raise ValueError("InputSticker must contain valid JSON data.")

    async def _sticker_pack_action(self, method: str, **params: Any) -> bool:
        result = await self._private_request(method, params)
        if not isinstance(result, bool):
            raise ResponseError(f"{method} did not return a boolean result.")
        return result

    async def _send_documented_media(
        self, method: str, field: str, chat_id: int | str, media: Path | str, *,
        reply_to_message_id: int | None, reply_markup: _ReplyMarkup | None,
        message_thread_id: int | None, caption: str | None = None,
    ) -> Message:
        if caption is not None:
            limit = 1024 if _webhook_platform(self) == "telegram" else 4096
            _check_admin_text(caption, "caption", limit, empty=True, nonblank=False)
        params = {
            "caption": caption, "reply_to_message_id": reply_to_message_id,
            "reply_markup": reply_markup, "message_thread_id": message_thread_id,
        }
        return await self._send_media(
            method, field, chat_id, media,
            {key: value for key, value in params.items() if value is not None},
        )

    async def _send_media(
        self, method: str, field: str, chat_id: int | str,
        media: Path | str, params: dict[str, Any],
    ) -> Message:
        _check_native_telegram_chat_target(self, chat_id)
        self._validate_chat_id(chat_id)
        _check_reply_ids(params)
        if _webhook_platform(self) == "telegram":
            _check_bound_telegram_context_params(self, params)
            if method in ("sendPhoto", "sendVideo", "sendDocument", "sendAudio",
                          "sendVoice", "sendAnimation", "sendSticker"):
                params = _telegram_reply_parameters(params)
        caption = params.get("caption")
        if caption is not None:
            if not isinstance(caption, str):
                raise TypeError("caption must be a string or None.")
            _check_wire_unicode(caption, "caption")
        params["chat_id"] = chat_id
        if isinstance(media, Path):
            with _open_upload_file(media, field) as stream:
                result = await self._private_request(method, params, files={field: (media.name, stream)})
        elif isinstance(media, str):
            _check_file_reference(media, field)
            result = await self._private_request(method, {**params, field: media})
        else:
            raise TypeError("Media must be a pathlib.Path or a string.")
        message = Message._from_optional_dict(self, result)
        if message is None:
            raise ResponseError(f"{method} did not return a message.")
        if not _matches_typed_destination(self, chat_id, message.chat.id):
            raise ResponseError(f"{method} did not return a message from the requested destination.")
        if not _ordinary_telegram_context(self, message.raw):
            raise ResponseError(f"{method} returned a message outside the ordinary chat context.")
        _check_sent_topic(method, message.raw, params.get("message_thread_id"))
        return message


# Capture genuine transport implementations before application code can
# replace them. Polling only adds native HTTP options to these methods.
_NATIVE_BOT_CALL = Bot.call
_NATIVE_BOT_REQUEST = Bot._request
_NATIVE_BOT_GET_ME = Bot.get_me
_NATIVE_BOT_SEND_MESSAGE = Bot.send_message
_NATIVE_BOT_PRIVATE_REQUEST = Bot._private_request
_NATIVE_BOT_STORAGE = Bot.__dict__["__dict__"]
_NATIVE_BOT_PLATFORM = Bot.__dict__["platform"]
_NATIVE_PRIVATE_METHODS: tuple[tuple[str, object], ...] = (
    ("call", _NATIVE_BOT_CALL), ("_request", _NATIVE_BOT_REQUEST),
    ("_private_request", _NATIVE_BOT_PRIVATE_REQUEST),
)
_NATIVE_PRIVATE_SEND_METHODS = _NATIVE_PRIVATE_METHODS + (("send_message", _NATIVE_BOT_SEND_MESSAGE),)


# Separate from the Telegram migration hint guard: that established path
# must retain its prior eligibility and behavior.
_NATIVE_ADMIN_LIST = Bot.get_chat_administrators
_NATIVE_ADMIN_PARSER = Bot.__dict__["_parse_chat_member"]
_NATIVE_ADMIN_VALIDATE_CHAT = Bot.__dict__["_validate_chat_id"]
_NATIVE_ADMIN_MEMBER_MODEL = ChatMember.__dict__["from_dict"]
_NATIVE_ADMIN_HTTP_CLIENT = httpx.AsyncClient
_NATIVE_ADMIN_HTTP_METHODS = tuple(
    (name, getattr_static(_NATIVE_ADMIN_HTTP_CLIENT, name)) for name in ("post", "request", "send")
)
_NATIVE_ADMIN_HTTP_STORAGE = getattr_static(_NATIVE_ADMIN_HTTP_CLIENT, "__dict__", None)
_NATIVE_ADMIN_METHODS = _NATIVE_PRIVATE_METHODS + (
    ("get_chat_administrators", _NATIVE_ADMIN_LIST),
    ("_parse_chat_member", _NATIVE_ADMIN_PARSER),
    ("_validate_chat_id", _NATIVE_ADMIN_VALIDATE_CHAT),
)


def _native_administrator_list_path(bot: Bot) -> bool:
    """Recognize only an exact stock Bot/native HTTP POST entry point."""
    if type(bot) is not Bot:
        return False
    missing = object()
    platform: object = missing
    client: object = missing
    try:
        if (getattr_static(Bot, "__getattribute__", missing) is not object.__getattribute__
                or getattr_static(Bot, "__getattr__", missing) is not missing
                or getattr_static(Bot, "__dict__", missing) is not _NATIVE_BOT_STORAGE
                or getattr_static(Bot, "platform", missing) is not _NATIVE_BOT_PLATFORM
                or getattr_static(Bot, "_platform", missing) is not missing
                or getattr_static(Bot, "_http", missing) is not missing
                or getattr_static(ChatMember, "from_dict", missing) is not _NATIVE_ADMIN_MEMBER_MODEL):
            return False
        if any(getattr_static(Bot, name, missing) is not original
               for name, original in _NATIVE_ADMIN_METHODS):
            return False
        storage = _NATIVE_BOT_STORAGE.__get__(bot, Bot)
        if type(storage) is not dict:
            return False
        shadowed = {name for name, _ in _NATIVE_ADMIN_METHODS} | {"platform"}
        for key, value in dict.items(storage):
            if type(key) is not str or key in shadowed:
                return False
            if key == "_platform":
                platform = value
            elif key == "_http":
                client = value
        if type(platform) is not str or platform not in ("bale", "telegram"):
            return False
        if type(client) is not _NATIVE_ADMIN_HTTP_CLIENT:
            return False
        # Static lookup only; a custom client or post override retains its
        # existing adapter behavior instead of gaining a new role constraint.
        if (type(_NATIVE_ADMIN_HTTP_STORAGE) is not GetSetDescriptorType
                or getattr_static(_NATIVE_ADMIN_HTTP_CLIENT, "__dict__", missing) is not _NATIVE_ADMIN_HTTP_STORAGE
                or getattr_static(_NATIVE_ADMIN_HTTP_CLIENT, "__getattribute__", missing) is not object.__getattribute__
                or getattr_static(_NATIVE_ADMIN_HTTP_CLIENT, "__getattr__", missing) is not missing
                or any(getattr_static(_NATIVE_ADMIN_HTTP_CLIENT, name, missing) is not original
                       for name, original in _NATIVE_ADMIN_HTTP_METHODS)):
            return False
        client_storage = _NATIVE_ADMIN_HTTP_STORAGE.__get__(client, _NATIVE_ADMIN_HTTP_CLIENT)
        http_methods = {name for name, _ in _NATIVE_ADMIN_HTTP_METHODS}
        if type(client_storage) is not dict or any(type(key) is not str or key in http_methods for key in client_storage):
            return False
    except (AttributeError, KeyError, RuntimeError, TypeError):
        return False
    return True


def _check_reported_administrator_roles(result: object) -> None:
    # Called only after the original complete list parser succeeds. Avoid
    # another traversal of an application list/dict subclass or evaluation
    # of custom keys/status strings; these are not native JSON receipts.
    if type(result) is not list:
        return
    statuses = []
    for row in result:
        if type(row) is not dict or any(type(key) is not str for key in row):
            return
        status = dict.get(row, "status")
        if type(status) is not str:
            return
        statuses.append(status)
    if any(status not in ("administrator", "creator") for status in statuses):
        raise ResponseError("getChatAdministrators returned a non-administrator role.")


def _native_telegram_migration_error_path(bot: Bot) -> bool:
    """Check the optional error hint without resolving application descriptors."""
    cls = type(bot)
    # Eligibility is deliberately narrower than existing dispatch. An
    # optional diagnostic must never invoke custom lookup while replacing
    # the original provider error. Reject custom metaclasses before inspect.
    if type(cls) is not type:
        return False
    missing = object()
    platform: object = missing
    try:
        if (getattr_static(cls, "__getattribute__", missing) is not object.__getattribute__
                or getattr_static(cls, "__getattr__", missing) is not missing
                or getattr_static(cls, "__dict__", missing) is not _NATIVE_BOT_STORAGE
                or getattr_static(cls, "platform", missing) is not _NATIVE_BOT_PLATFORM
                or getattr_static(cls, "_platform", missing) is not missing):
            return False
        if any(getattr_static(cls, name, missing) is not original
               for name, original in _NATIVE_PRIVATE_METHODS):
            return False
        # Read the captured native instance storage, not an overridable
        # attribute; even an instance shadow with an identical function fails.
        storage = _NATIVE_BOT_STORAGE.__get__(bot, Bot)
        if type(storage) is not dict:
            return False
        for key, value in dict.items(storage):
            if type(key) is not str:
                return False
            if key == "_platform":
                platform = value
            elif key in ("call", "_request", "_private_request", "platform"):
                return False
    except (AttributeError, KeyError, RuntimeError, TypeError):
        # Concurrent attribute changes or unavailable static metadata must
        # not replace the provider's original APIError.
        return False
    return type(platform) is str and platform == "telegram"


def _native_telegram_private_path(bot: Bot, *, send_message: bool = False) -> bool:
    """Only opt into private request options on the unmodified native path."""
    return _webhook_platform(bot) == "telegram" and _native_private_path(bot, send_message=send_message)


def _native_private_path(bot: Bot, *, send_message: bool = False) -> bool:
    # Original identities are immutable; resolve the live bound methods on
    # every call so instance/class overrides still take the legacy seam.
    originals = _NATIVE_PRIVATE_SEND_METHODS if send_message else _NATIVE_PRIVATE_METHODS
    for name, original in originals:
        method = getattr(bot, name, None)
        if (type(method) is not MethodType or method.__self__ is not bot
                or method.__func__ is not original):
            return False
    return True
