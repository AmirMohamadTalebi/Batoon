import json
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Lock
from types import TracebackType
from typing import Any, BinaryIO, Literal, Self
from urllib.parse import quote, urlsplit

import httpx

from .keyboard import InlineKeyboard, ReplyKeyboardMarkup, ReplyKeyboardRemove
from .models import BotCommand, ChatFullInfo, ChatMember, File, ForumTopic, Message, PreCheckoutQuery, Transaction, Update, WebhookInfo, _has_mixed_update_types
from .album import AlbumPhoto, AlbumVideo, _prepare_album
from .invoices import LabeledPrice, _invoice_fields, _text

API_BASE_URL = "https://tapi.bale.ai"
ChatAction = Literal[
    "typing", "upload_photo", "record_video", "upload_video",
    "record_voice", "upload_voice", "choose_sticker",
]


_ReplyMarkup = InlineKeyboard | ReplyKeyboardMarkup | ReplyKeyboardRemove | dict[str, Any]


def _check_location_value(name: str, value: float, minimum: float, maximum: float) -> None:
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        raise TypeError(f"{name} must be an int or float.")
    # A bounded comparison also rejects NaN and infinity.
    if not minimum <= value <= maximum:
        raise ValueError(f"{name} must be between {minimum:g} and {maximum:g}.")


class BatoonError(Exception):
    """Base error for Batoon clients."""


class NetworkError(BatoonError):
    """The request did not receive an HTTP response."""


class ResponseError(BatoonError):
    """Bale returned a response outside the expected API format."""


class APIError(BatoonError):
    """Bale rejected the request."""

    def __init__(
        self, status_code: int, error_code: int | None, description: str, *, retry_after: int | None = None,
    ):
        self.status_code = status_code
        self.error_code = error_code
        self.description = description
        self.retry_after: int | None = retry_after if type(retry_after) is int and retry_after > 0 else None
        super().__init__(description)


class FileUnavailableError(APIError):
    """Bale reported that a remote file is unavailable."""


class FileTooLargeError(BatoonError):
    """A download exceeded the configured byte limit."""

    def __init__(self, max_size: int, received_size: int) -> None:
        self.max_size = max_size
        self.received_size = received_size
        super().__init__(f"File download exceeded the {max_size}-byte limit.")


def _webhook_info(result: object) -> WebhookInfo:
    url = result.get("url") if isinstance(result, dict) else None
    if not isinstance(url, str) or (url and not url.strip()):
        raise ResponseError("getWebhookInfo did not return a valid webhook URL string.")
    return WebhookInfo(url=url)


def _validated_update_batch(result: object) -> list[dict[str, Any]]:
    """Validate the complete batch before callers route or acknowledge any update."""
    if not isinstance(result, list):
        raise ResponseError("getUpdates did not return an array of updates.")
    for item in result:
        if not isinstance(item, dict) or type(item.get("update_id")) is not int or item["update_id"] < 0:
            raise ResponseError("getUpdates returned an invalid update identifier.")
        if _has_mixed_update_types(item):
            raise ResponseError("getUpdates returned an update with multiple known event types.")
        for key in ("message", "edited_message"):
            body = item.get(key)
            if body is None:
                continue
            if (
                not isinstance(body, dict) or type(body.get("message_id")) is not int
                or not isinstance(body.get("chat"), dict) or type(body["chat"].get("id")) is not int
                or (body.get("text") is not None and not isinstance(body["text"], str))
            ):
                raise ResponseError(f"getUpdates returned an invalid {key}.")
        callback = item.get("callback_query")
        if callback is not None and (
            not isinstance(callback, dict) or not isinstance(callback.get("id"), str)
            or (callback.get("data") is not None and not isinstance(callback["data"], str))
        ):
            raise ResponseError("getUpdates returned an invalid callback query.")
        if item.get("pre_checkout_query") is not None:
            query = PreCheckoutQuery._from_optional_dict(item["pre_checkout_query"])
            if query is None or not query.id.strip():
                raise ResponseError("getUpdates returned an invalid pre-checkout query.")
    return result


class Bot:
    def __init__(self, token: str, *, http_client: httpx.AsyncClient | None = None):
        token = token.strip()
        if not token:
            raise ValueError("A bot token is required.")

        self._api_url = f"{API_BASE_URL}/bot{token}"
        self._token = token
        self._polling_lock = Lock()
        self._owns_http_client = http_client is None
        self._http = http_client if http_client is not None else httpx.AsyncClient(
            timeout=10.0,
        )

    @contextmanager
    def _polling_lease(self) -> Iterator[None]:
        # Non-blocking, even when sync run_polling is started in another thread.
        if not self._polling_lock.acquire(blocking=False):
            raise RuntimeError("Polling is already running for this Bot instance.")
        try:
            yield
        finally:
            self._polling_lock.release()

    @classmethod
    def from_env(
        cls, variable: str = "BALE_BOT_TOKEN", *,
        http_client: httpx.AsyncClient | None = None,
    ) -> Self:
        """Create a bot from a named environment variable, without exposing its value."""
        if not variable or "=" in variable or "\0" in variable:
            raise ValueError("A valid environment variable name is required.")
        token = os.environ.get(variable)
        if token is None or not token.strip():
            raise ValueError(f"Set the {variable!r} environment variable to the bot token.")
        return cls(token, http_client=http_client)

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_value: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        if self._owns_http_client:
            await self._http.aclose()

    async def call(self, method: str, **params: Any) -> Any:
        return await self._request(method, params)

    async def _request(
        self, method: str, params: dict[str, Any],
        *, files: dict[str, tuple[str, BinaryIO]] | None = None,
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

        try:
            options: dict[str, Any] = {}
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
            response = await self._http.post(f"{self._api_url}/{method}", **options)
        except httpx.RequestError:
            raise NetworkError(f"Network error while calling {method}.") from None

        if not (response.is_success or response.is_error):
            raise ResponseError(f"{method} returned an unexpected HTTP status ({response.status_code}).")

        try:
            payload = response.json()
        except ValueError:
            if not response.is_error:
                raise ResponseError(
                    f"{method} returned invalid JSON (HTTP {response.status_code})."
                ) from None
            payload = None

        if not isinstance(payload, dict):
            if response.is_error:
                raise APIError(
                    response.status_code, None, f"{method} failed (HTTP {response.status_code})."
                )
            raise ResponseError(f"{method} returned an unexpected response.")

        if response.is_error or payload.get("ok") is False:
            error_code = payload.get("error_code")
            description = payload.get("description")
            # These methods can echo private links or financial identifiers in free-form errors.
            if method.lower() in {"setwebhook", "getwebhookinfo", "deletewebhook",
                                  "createchatinvitelink", "revokechatinvitelink", "exportchatinvitelink",
                                  "inquiretransaction", "sendinvoice", "createinvoicelink", "answerprecheckoutquery"}:
                description = None
            parameters = payload.get("parameters")
            retry_after = parameters.get("retry_after") if isinstance(parameters, dict) else None
            error_type = APIError
            if (
                files is None
                and method.casefold() in {"getfile", "sendphoto", "sendvideo", "senddocument"}
                and response.status_code in {200, 400, 404, 410}
                and isinstance(description, str)
                and description.casefold().strip().removeprefix("bad request:").strip().rstrip(".")
                in {"file not found", "file is unavailable", "file is temporarily unavailable"}
            ):
                error_type = FileUnavailableError
            raise error_type(
                response.status_code,
                error_code if type(error_code) is int else None,
                description.replace(self._token, "[redacted]")
                if isinstance(description, str) else f"{method} failed.",
                retry_after=retry_after,
            )

        if payload.get("ok") is not True or "result" not in payload:
            raise ResponseError(f"{method} returned an incomplete response.")

        return payload["result"]

    async def get_me(self) -> dict[str, Any]:
        result = await self.call("getMe")
        if not isinstance(result, dict):
            raise ResponseError("getMe did not return an object.")
        return result

    async def get_updates(
        self, *, offset: int | None = None, limit: int | None = None, timeout: int | None = None,
    ) -> list[Update]:
        """Request one batch. A supplied offset may acknowledge or discard queued updates."""
        params: dict[str, int] = {}
        for key, value in (("offset", offset), ("limit", limit), ("timeout", timeout)):
            if value is not None:
                if type(value) is not int:
                    raise TypeError(f"{key} must be an integer.")
                params[key] = value
        if limit is not None and not 1 <= limit <= 100:
            raise ValueError("limit must be between 1 and 100.")
        if timeout is not None and timeout < 0:
            raise ValueError("timeout must be non-negative.")

        result = await self.call("getUpdates", **params)
        return [Update.from_dict(self, item) for item in _validated_update_batch(result)]

    async def set_webhook(self, url: str) -> bool:
        """Set the webhook URL; an empty string unsets it."""
        if not isinstance(url, str):
            raise TypeError("Webhook URL must be a string.")
        if url:
            try:
                parsed = urlsplit(url)
                valid = (
                    parsed.scheme == "https"
                    and bool(parsed.hostname)
                    and parsed.port in (None, 443, 88)
                    and not any(char.isspace() for char in url)
                )
            except ValueError:
                valid = False
            if not valid:
                raise ValueError("Webhook URL must use HTTPS on port 443 or 88.")
        result = await self.call("setWebhook", url=url)
        if not isinstance(result, bool):
            raise ResponseError("setWebhook did not return a boolean result.")
        return result

    async def get_webhook_info(self) -> WebhookInfo:
        """Return the webhook status without changing delivery mode."""
        return _webhook_info(await self.call("getWebhookInfo"))

    async def delete_webhook(self) -> bool:
        """Remove the webhook explicitly; do not start polling."""
        result = await self.call("deleteWebhook")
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
        result = await self.call(
            "setMySettings", **{key: value for key, value in settings.items() if value is not None},
        )
        if not isinstance(result, bool):
            raise ResponseError("setMySettings did not return a boolean result.")
        return result

    async def set_my_name(self, name: str) -> bool:
        result = await self.call("setMyName", name=name)
        if not isinstance(result, bool):
            raise ResponseError("setMyName did not return a boolean result.")
        return result

    async def get_my_name(self) -> str:
        result = await self.call("getMyName")
        name = result.get("name") if isinstance(result, dict) else None
        if not isinstance(name, str):
            raise ResponseError("getMyName did not return a name.")
        return name

    async def set_my_profile_photo(self, photo: Path) -> bool:
        with photo.open("rb") as stream:
            result = await self._request(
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

    async def set_my_description(self, description: str) -> bool:
        result = await self.call("setMyDescription", description=description)
        if not isinstance(result, bool):
            raise ResponseError("setMyDescription did not return a boolean result.")
        return result

    async def get_my_description(self) -> str:
        result = await self.call("getMyDescription")
        description = result.get("description") if isinstance(result, dict) else None
        if not isinstance(description, str):
            raise ResponseError("getMyDescription did not return a description.")
        return description

    async def set_my_short_description(self, short_description: str) -> bool:
        result = await self.call("setMyShortDescription", short_description=short_description)
        if not isinstance(result, bool):
            raise ResponseError("setMyShortDescription did not return a boolean result.")
        return result

    async def get_my_short_description(self) -> str:
        result = await self.call("getMyShortDescription")
        description = result.get("short_description") if isinstance(result, dict) else None
        if not isinstance(description, str):
            raise ResponseError("getMyShortDescription did not return a short description.")
        return description

    async def set_my_commands(self, commands: Sequence[BotCommand]) -> bool:
        payload = [{"command": item.command, "description": item.description} for item in commands]
        result = await self.call("setMyCommands", commands=payload)
        if not isinstance(result, bool):
            raise ResponseError("setMyCommands did not return a boolean result.")
        return result

    async def delete_my_commands(self) -> bool:
        result = await self.call("deleteMyCommands")
        if not isinstance(result, bool):
            raise ResponseError("deleteMyCommands did not return a boolean result.")
        return result

    async def get_my_commands(self) -> list[BotCommand]:
        result = await self.call("getMyCommands")
        if not isinstance(result, list):
            raise ResponseError("getMyCommands did not return a list of commands.")
        commands = []
        for item in result:
            if not isinstance(item, dict):
                raise ResponseError("getMyCommands returned an invalid command.")
            name, description = item.get("command"), item.get("description")
            if not isinstance(name, str) or not isinstance(description, str):
                raise ResponseError("getMyCommands returned an invalid command.")
            commands.append(BotCommand(name, description))
        return commands

    async def create_forum_topic(self, chat_id: int | str, name: str) -> ForumTopic:
        result = await self.call("createForumTopic", chat_id=chat_id, name=name)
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
        result = await self.call(
            "editForumTopic", chat_id=chat_id, message_thread_id=message_thread_id, name=name,
        )
        if not isinstance(result, bool):
            raise ResponseError("editForumTopic did not return a boolean result.")
        return result

    async def delete_forum_topic(self, chat_id: int | str, message_thread_id: int) -> bool:
        result = await self.call(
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
        """Send a payable invoice once. This is not evidence of payment."""
        if type(chat_id) is not int:
            _text(chat_id, "chat_id")
        params = _invoice_fields(title, description, payload, provider_token, prices)
        if photo_url is not None:
            params["photo_url"] = _text(photo_url, "photo_url")
        for key, value in (("reply_to_message_id", reply_to_message_id), ("message_thread_id", message_thread_id)):
            if value is not None:
                if type(value) is not int:
                    raise TypeError(f"{key} must be an integer.")
                params[key] = value
        result = await self.call("sendInvoice", chat_id=chat_id, **params)
        message = Message._from_optional_dict(self, result)
        if message is None:
            raise ResponseError("sendInvoice did not return a valid message.")
        return message

    async def create_invoice_link(
        self, *, title: str, description: str, payload: str,
        provider_token: str, prices: Sequence[LabeledPrice],
    ) -> str:
        """Create a payable invoice identifier once; its format is opaque."""
        fields = _invoice_fields(title, description, payload, provider_token, prices)
        result = await self.call("createInvoiceLink", **fields)
        if not isinstance(result, str) or not result.strip():
            raise ResponseError("createInvoiceLink did not return an invoice identifier.")
        return result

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
        result = await self.call("answerPreCheckoutQuery", **params)
        if not isinstance(result, bool):
            raise ResponseError("answerPreCheckoutQuery did not return a boolean result.")
        return result

    async def inquire_transaction(self, transaction_id: str) -> Transaction:
        """Read one transaction for reconciliation; never approve a payment or fulfill an order."""
        if not isinstance(transaction_id, str):
            raise TypeError("transaction_id must be a string.")
        if not transaction_id.strip():
            raise ValueError("transaction_id must not be empty.")
        result = await self.call("inquireTransaction", transaction_id=transaction_id)
        transaction = Transaction._from_optional_dict(result)
        if transaction is None or transaction.id != transaction_id:
            raise ResponseError("inquireTransaction did not return the requested transaction.")
        return transaction

    async def get_chat(self, chat_id: int | str) -> ChatFullInfo:
        self._validate_chat_id(chat_id)
        result = await self.call("getChat", chat_id=chat_id)
        if (
            not isinstance(result, dict)
            or type(result.get("id")) is not int
            or not isinstance(result.get("type"), str)
        ):
            raise ResponseError("getChat did not return a valid chat.")
        if type(chat_id) is int and result["id"] != chat_id:
            raise ResponseError("getChat did not return the requested chat.")
        try:
            return ChatFullInfo.from_dict(result)
        except KeyError:
            raise ResponseError("getChat returned incomplete chat photo metadata.") from None

    async def create_chat_invite_link(self, chat_id: int | str) -> Any:
        """Create an invite link; Bale does not specify the result's JSON shape."""
        self._validate_chat_id(chat_id)
        return await self.call("createChatInviteLink", chat_id=chat_id)

    async def revoke_chat_invite_link(self, chat_id: int | str, invite_link: str) -> Any:
        """Invalidate the supplied link and return Bale's raw replacement result."""
        self._validate_chat_id(chat_id)
        if not isinstance(invite_link, str):
            raise TypeError("invite_link must be a string.")
        if not invite_link.strip():
            raise ValueError("invite_link must not be empty.")
        return await self.call("revokeChatInviteLink", chat_id=chat_id, invite_link=invite_link)

    async def export_chat_invite_link(self, chat_id: int | str) -> Any:
        """Generate a new invite link, invalidating the previous one if present."""
        self._validate_chat_id(chat_id)
        return await self.call("exportChatInviteLink", chat_id=chat_id)

    @staticmethod
    def _validate_chat_id(chat_id: int | str) -> None:
        if type(chat_id) is not int and not isinstance(chat_id, str):
            raise TypeError("chat_id must be an integer or string.")
        if isinstance(chat_id, str) and not chat_id.strip():
            raise ValueError("chat_id must not be empty.")

    async def get_chat_member(self, chat_id: int | str, user_id: int) -> ChatMember:
        self._validate_chat_id(chat_id)
        if type(user_id) is not int:
            raise TypeError("user_id must be an integer.")
        result = await self.call("getChatMember", chat_id=chat_id, user_id=user_id)
        member = self._parse_chat_member(result, "getChatMember")
        if member.user.id != user_id:
            raise ResponseError("getChatMember did not return the requested user.")
        return member

    async def ban_chat_member(self, chat_id: int | str, user_id: int) -> bool:
        """Ban one member from a group or channel. This changes real membership."""
        return await self._member_admin_action("banChatMember", chat_id, user_id)

    async def unban_chat_member(
        self, chat_id: int | str, user_id: int, *, only_if_banned: bool = True,
    ) -> bool:
        """Lift a ban without removing a current member unless the caller explicitly opts out."""
        return await self._member_admin_action("unbanChatMember", chat_id, user_id, only_if_banned=only_if_banned)

    async def promote_chat_member(
        self, chat_id: int | str, user_id: int, *, can_change_info: bool | None = None,
        can_post_messages: bool | None = None, can_edit_messages: bool | None = None,
        can_delete_messages: bool | None = None, can_manage_video_chats: bool | None = None,
        can_invite_users: bool | None = None, can_restrict_members: bool | None = None,
    ) -> bool:
        """Submit only the supplied permissions. Specify at least one explicitly."""
        flags = {
            "can_change_info": can_change_info, "can_post_messages": can_post_messages,
            "can_edit_messages": can_edit_messages, "can_delete_messages": can_delete_messages,
            "can_manage_video_chats": can_manage_video_chats, "can_invite_users": can_invite_users,
            "can_restrict_members": can_restrict_members,
        }
        explicit = {key: value for key, value in flags.items() if value is not None}
        if not explicit:
            raise ValueError("Select at least one admin permission explicitly.")
        return await self._member_admin_action("promoteChatMember", chat_id, user_id, **explicit)

    async def _member_admin_action(self, method: str, chat_id: int | str, user_id: int, **flags: bool) -> bool:
        if type(chat_id) is not int and not isinstance(chat_id, str):
            raise TypeError("chat_id must be an integer or string.")
        if isinstance(chat_id, str) and not chat_id.strip():
            raise ValueError("chat_id must not be empty.")
        if type(user_id) is not int:
            raise TypeError("user_id must be an integer.")
        if any(type(value) is not bool for value in flags.values()):
            raise TypeError("Member administration flags must be booleans.")
        result = await self.call(method, chat_id=chat_id, user_id=user_id, **flags)
        if not isinstance(result, bool):
            raise ResponseError(f"{method} did not return a boolean result.")
        return result

    async def get_chat_members_count(self, chat_id: int | str) -> int:
        result = await self.call("getChatMembersCount", chat_id=chat_id)
        if type(result) is not int or result < 0:
            raise ResponseError("getChatMembersCount did not return a valid member count.")
        return result

    async def get_chat_administrators(self, chat_id: int | str) -> list[ChatMember]:
        result = await self.call("getChatAdministrators", chat_id=chat_id)
        if not isinstance(result, list):
            raise ResponseError("getChatAdministrators did not return a list of members.")
        return [self._parse_chat_member(item, "getChatAdministrators") for item in result]

    @staticmethod
    def _parse_chat_member(result: object, method: str) -> ChatMember:
        if not isinstance(result, dict) or not isinstance(result.get("status"), str):
            raise ResponseError(f"{method} did not return a member status.")
        user = result.get("user")
        if not isinstance(user, dict) or type(user.get("id")) is not int:
            raise ResponseError(f"{method} did not return a valid member user.")
        return ChatMember.from_dict(result)

    async def get_file(self, file_id: str) -> File:
        result = await self.call("getFile", file_id=file_id)
        if not isinstance(result, dict):
            raise ResponseError("getFile did not return file metadata.")
        returned_id = result.get("file_id")
        unique_id = result.get("file_unique_id")
        if not isinstance(returned_id, str) or not isinstance(unique_id, str):
            raise ResponseError("getFile did not return the required file identifiers.")
        size = result.get("file_size")
        path = result.get("file_path")
        return File(
            file_id=returned_id,
            file_unique_id=unique_id,
            file_size=size if type(size) is int and size >= 0 else None,
            file_path=path if isinstance(path, str) else None,
            raw=result,
        )

    async def download_file(
        self, file_id: str, destination: Path | str, *, max_size: int | None = None,
    ) -> Path:
        if max_size is not None and (type(max_size) is not int or max_size < 0):
            raise ValueError("max_size must be a non-negative integer.")
        target = Path(destination)
        if target.exists() or target.is_symlink():
            raise FileExistsError(target)

        file = await self.call("getFile", file_id=file_id)
        file_path = file.get("file_path") if isinstance(file, dict) else None
        if not isinstance(file_path, str):
            raise ResponseError("getFile did not return a file path.")
        parts = file_path.split("/")
        if (any(part in {"", ".", ".."} for part in parts) or "\\" in file_path
                or any(0xD800 <= ord(ch) <= 0xDFFF for ch in file_path)):
            raise ResponseError("getFile returned an invalid file path.")
        encoded_path = "/".join(quote(part, safe="") for part in parts)
        url = f"{API_BASE_URL}/file/bot{self._token}/{encoded_path}"

        target.parent.mkdir(parents=True, exist_ok=True)
        temporary = None
        try:
            async with self._http.stream("GET", url, follow_redirects=False) as response:
                if response.status_code in {404, 410}:
                    raise FileUnavailableError(response.status_code, None, "Bale file is unavailable.")
                if not response.is_success:
                    raise APIError(response.status_code, None, "Bale file download failed.")
                if response.status_code != 200:
                    raise ResponseError(
                        f"Expected a complete file download (HTTP 200), got HTTP {response.status_code}."
                    )
                with NamedTemporaryFile(dir=target.parent, suffix=".part", delete=False) as stream:
                    temporary = Path(stream.name)
                    received_size = 0
                    async for chunk in response.aiter_bytes():
                        received_size += len(chunk)
                        if max_size is not None and received_size > max_size:
                            raise FileTooLargeError(max_size, received_size)
                        stream.write(chunk)
                length = response.headers.get("Content-Length")
                encoding = response.headers.get("Content-Encoding", "identity").lower().strip()
                if length is not None and encoding == "identity":
                    # Compare decimal strings, also accepting valid leading zeroes.
                    expected = length.strip()
                    if not expected.isascii() or not expected.isdecimal() or (
                        expected.lstrip("0") or "0"
                    ) != str(received_size):
                        raise ResponseError("File download did not match Content-Length.")
            if os.name == "nt":
                temporary.rename(target)
            else:
                os.link(temporary, target)
        except httpx.RequestError:
            raise NetworkError("Network error while downloading a Bale file.") from None
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)
        return target

    async def delete_message(self, chat_id: int | str, message_id: int) -> bool:
        return await self._message_action("deleteMessage", chat_id, message_id)

    async def pin_chat_message(self, chat_id: int | str, message_id: int) -> bool:
        return await self._message_action("pinChatMessage", chat_id, message_id)

    async def unpin_chat_message(self, chat_id: int | str, message_id: int) -> bool:
        return await self._message_action("unpinChatMessage", chat_id, message_id)

    async def _message_action(self, method: str, chat_id: int | str, message_id: int) -> bool:
        result = await self.call(method, chat_id=chat_id, message_id=message_id)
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
        result = await self._chat_admin_action("unpinAllChatMessages", chat_id)
        if not isinstance(result, bool):
            raise ResponseError("unpinAllChatMessages did not return a boolean result.")
        return result

    async def delete_chat_photo(self, chat_id: int | str) -> Any:
        """Remove the current photo of a group or channel, not a private chat."""
        return await self._chat_admin_action("deleteChatPhoto", chat_id)

    async def _chat_admin_action(self, method: str, chat_id: int | str, **params: str) -> Any:
        if isinstance(chat_id, bool) or not isinstance(chat_id, (int, str)):
            raise TypeError("chat_id must be an integer or a string.")
        if isinstance(chat_id, str) and not chat_id.strip():
            raise ValueError("chat_id must not be blank.")
        return await self.call(method, chat_id=chat_id, **params)

    async def forward_message(
        self, chat_id: int | str, from_chat_id: int | str, message_id: int,
    ) -> Message:
        result = await self.call(
            "forwardMessage", chat_id=chat_id, from_chat_id=from_chat_id, message_id=message_id,
        )
        forwarded = Message._from_optional_dict(self, result)
        if forwarded is None:
            raise ResponseError("forwardMessage did not return a message.")
        return forwarded

    async def copy_message(
        self, chat_id: int | str, from_chat_id: int | str, message_id: int,
    ) -> int:
        result = await self.call(
            "copyMessage", chat_id=chat_id, from_chat_id=from_chat_id, message_id=message_id,
        )
        copied_id = result.get("message_id") if isinstance(result, dict) else None
        if type(copied_id) is not int:
            raise ResponseError("copyMessage did not return a message ID.")
        return copied_id

    async def leave_chat(self, chat_id: int | str) -> bool:
        """Explicitly remove this bot from a group or channel."""
        if isinstance(chat_id, bool) or not isinstance(chat_id, (int, str)):
            raise TypeError("chat_id must be an integer or a string.")
        if isinstance(chat_id, str) and not chat_id.strip():
            raise ValueError("chat_id must not be blank.")
        result = await self.call("leaveChat", chat_id=chat_id)
        if not isinstance(result, bool):
            raise ResponseError("leaveChat did not return a boolean result.")
        return result

    async def send_chat_action(self, chat_id: int | str, action: ChatAction) -> bool:
        result = await self.call("sendChatAction", chat_id=chat_id, action=action)
        if not isinstance(result, bool):
            raise ResponseError("sendChatAction did not return a boolean result.")
        return result

    async def send_message(
        self, chat_id: int | str, text: str, **params: Any,
    ) -> dict[str, Any]:
        result = await self.call("sendMessage", chat_id=chat_id, text=text, **params)
        if not isinstance(result, dict):
            raise ResponseError("sendMessage did not return a message object.")
        return result

    async def ask_review(self, user_id: int, delay_seconds: int) -> bool:
        """Ask Bale to show its review form to a user after the requested delay."""
        if not isinstance(user_id, int) or isinstance(user_id, bool):
            raise TypeError("user_id must be an integer.")
        if not isinstance(delay_seconds, int) or isinstance(delay_seconds, bool):
            raise TypeError("delay_seconds must be an integer.")
        if delay_seconds < 0:
            raise ValueError("delay_seconds must not be negative.")
        result = await self.call("askReview", user_id=user_id, delay_seconds=delay_seconds)
        if not isinstance(result, bool):
            raise ResponseError("askReview did not return a boolean result.")
        return result

    async def send_contact(
        self, chat_id: int | str, phone_number: str | int, first_name: str, *,
        last_name: str | None = None, reply_to_message_id: int | None = None,
        reply_markup: _ReplyMarkup | None = None,
    ) -> Message:
        """Send a contact card. Use a string to preserve leading zeros and a '+' prefix."""
        if not isinstance(phone_number, (str, int)) or isinstance(phone_number, bool):
            raise TypeError("phone_number must be a string or an integer.")
        if isinstance(phone_number, str) and not phone_number.strip():
            raise ValueError("phone_number must not be blank.")
        if isinstance(phone_number, int) and phone_number <= 0:
            raise ValueError("An integer phone_number must be positive.")
        if not isinstance(first_name, str):
            raise TypeError("first_name must be a string.")
        if not first_name.strip():
            raise ValueError("first_name must not be blank.")
        if last_name is not None and not isinstance(last_name, str):
            raise TypeError("last_name must be a string or None.")

        params: dict[str, Any] = {
            "chat_id": chat_id, "phone_number": phone_number, "first_name": first_name,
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
    ) -> Message:
        """Send a static map point; horizontal_accuracy is an optional radius in meters."""
        _check_location_value("latitude", latitude, -90, 90)
        _check_location_value("longitude", longitude, -180, 180)
        params: dict[str, Any] = {"chat_id": chat_id, "latitude": latitude, "longitude": longitude}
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
        if reply_to_message_id is not None:
            params["reply_to_message_id"] = reply_to_message_id
        if reply_markup is not None:
            params["reply_markup"] = reply_markup
        result = await self.call(method, **params)
        message = Message._from_optional_dict(self, result)
        if message is None:
            raise ResponseError(f"{method} did not return a message.")
        return message

    async def send_photo(self, chat_id: int | str, photo: Path | str, **params: Any) -> Message:
        return await self._send_media("sendPhoto", "photo", chat_id, photo, params)

    async def send_video(self, chat_id: int | str, video: Path | str, **params: Any) -> Message:
        return await self._send_media("sendVideo", "video", chat_id, video, params)

    async def send_media_group(
        self, chat_id: int | str, media: Sequence[AlbumPhoto | AlbumVideo], *,
        reply_to_message_id: int | None = None,
    ) -> list[Message]:
        """Send a photo/video album in one request; return its messages in API order."""
        with _prepare_album(media) as (entries, files):
            params: dict[str, Any] = {"chat_id": chat_id, "media": entries}
            if reply_to_message_id is not None:
                params["reply_to_message_id"] = reply_to_message_id
            result = await self._request("sendMediaGroup", params, files=files or None)
        if not isinstance(result, list) or len(result) != len(entries):
            raise ResponseError("sendMediaGroup returned an unexpected message list.")
        messages = []
        for data in result:
            message = Message._from_optional_dict(self, data)
            if message is None:
                raise ResponseError("sendMediaGroup returned an invalid message.")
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

    async def send_sticker(self, chat_id: int | str, sticker: Path | str) -> Message:
        """Send a static or animated sticker from a local file, file ID, or URL."""
        return await self._send_media("sendSticker", "sticker", chat_id, sticker, {})

    async def upload_sticker_file(self, user_id: int, sticker: Path) -> Any:
        """Upload a local sticker for a pack; return Bale's raw result."""
        self._check_sticker_owner(user_id)
        if not isinstance(sticker, Path):
            raise TypeError("sticker must be a pathlib.Path.")
        if sticker.suffix.casefold() not in {".webp", ".png", ".tgs", ".webm"}:
            raise ValueError("sticker must have a .webp, .png, .tgs, or .webm extension.")
        with sticker.open("rb") as stream:
            return await self._request(
                "uploadStickerFile", {"user_id": user_id},
                files={"sticker": (sticker.name, stream)},
            )

    async def create_new_sticker_set(
        self, user_id: int, name: str, title: str, stickers: Sequence[Mapping[str, Any]],
    ) -> bool:
        """Create a pack from 1–50 raw caller-provided Bale InputSticker objects."""
        self._check_sticker_owner(user_id)
        if not isinstance(name, str):
            raise TypeError("name must be a string.")
        if not (
            name and len(name) <= 64 and name.isascii() and name[0].isalpha()
            and all(char.isalnum() or char == "_" for char in name)
        ):
            raise ValueError("name must be 1–64 ASCII letters, digits or underscores, starting with a letter.")
        if not isinstance(title, str):
            raise TypeError("title must be a string.")
        if not 1 <= len(title) <= 64:
            raise ValueError("title must contain 1–64 characters.")
        if not isinstance(stickers, Sequence) or isinstance(stickers, (str, bytes, bytearray)):
            raise TypeError("stickers must be a sequence of raw InputSticker objects.")
        if not 1 <= len(stickers) <= 50:
            raise ValueError("stickers must contain 1–50 raw InputSticker objects.")
        return await self._sticker_pack_action(
            "createNewStickerSet", user_id=user_id, name=name, title=title,
            sticker=[self._raw_input_sticker(sticker) for sticker in stickers],
        )

    async def add_sticker_to_set(
        self, user_id: int, name: str, sticker: Mapping[str, Any],
    ) -> bool:
        """Add one raw caller-provided Bale InputSticker object to a pack."""
        self._check_sticker_owner(user_id)
        if not isinstance(name, str):
            raise TypeError("name must be a string.")
        if not name.strip():
            raise ValueError("name must not be blank.")
        return await self._sticker_pack_action(
            "addStickerToSet", user_id=user_id, name=name,
            sticker=self._raw_input_sticker(sticker),
        )

    @staticmethod
    def _check_sticker_owner(user_id: int) -> None:
        if not isinstance(user_id, int) or isinstance(user_id, bool):
            raise TypeError("user_id must be an integer.")

    @staticmethod
    def _raw_input_sticker(sticker: Mapping[str, Any]) -> dict[str, Any]:
        if not isinstance(sticker, Mapping) or any(not isinstance(key, str) for key in sticker):
            raise TypeError("sticker must be a raw InputSticker object with string keys.")
        if not sticker:
            raise ValueError("The raw InputSticker object must not be empty.")
        return dict(sticker)

    async def _sticker_pack_action(self, method: str, **params: Any) -> bool:
        result = await self.call(method, **params)
        if not isinstance(result, bool):
            raise ResponseError(f"{method} did not return a boolean result.")
        return result

    async def _send_documented_media(
        self, method: str, field: str, chat_id: int | str, media: Path | str, *,
        reply_to_message_id: int | None, reply_markup: _ReplyMarkup | None,
        message_thread_id: int | None, caption: str | None = None,
    ) -> Message:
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
        params["chat_id"] = chat_id
        if isinstance(media, Path):
            with media.open("rb") as stream:
                result = await self._request(method, params, files={field: (media.name, stream)})
        elif isinstance(media, str):
            result = await self.call(method, **params, **{field: media})
        else:
            raise TypeError("Media must be a pathlib.Path or a string.")
        message = Message._from_optional_dict(self, result)
        if message is None:
            raise ResponseError(f"{method} did not return a message.")
        return message
