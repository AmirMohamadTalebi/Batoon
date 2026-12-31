from collections.abc import Callable, Iterable
import math
from inspect import getattr_static
from types import TracebackType
from typing import Any, Literal, Self, overload

import httpx

from .client import Bot, ResponseError, _add_cleanup_note, _BALE_TOKEN_ENV, _DEFAULT_TOKEN_ENV, _validate_bot_platform, _webhook_platform
from .client import _telegram_command_scope, _telegram_language_options
from .filters import MessageFilter, _is_bare_username
from .keyboard import InlineKeyboard
from .command_menu_diff import CommandMenuDiff, _snapshot as _command_menu_snapshot
from .models import (
    BotCommand, CallbackQuery, Chat, Message, Update, User,
    _context_message_coordinates, _is_telegram_bot, _raw_update_problem, _valid_callback_fields,
)
from .offset_store import SQLiteOffsetStore
from .route_manifest import CallbackRouteExplanation, CommandRoute, CommandRouteExplanation, KeyboardRouteReport, RouteManifest, RouteSummary
from .router import (
    CallbackGroupHandler as CallbackGroupHandler, CallbackHandler as CallbackHandler,
    PreCheckoutHandler as PreCheckoutHandler, UnknownUpdateHandler,
    MessageHandler, MessageRoute, MessageRouteExplanation, OffsetStore, PollingErrorHandler, Router, RouterIncludeConflict,
    _CallbackGroupHandlerT, _CallbackHandlerT, _MessageDecorator, _MessageHandlerT,
    _validate_polling_timeout, _validate_polling_router, _validate_polling_error_handler,
    _polling_store_options, _polling_lease_for,
    _PreCheckoutHandlerT, _UnknownUpdateHandlerT, _OmittedHandler, _CallbackDecorator, _PreCheckoutDecorator, _UnknownUpdateDecorator, _managed_polling, _rate_limit_options, _allowed_updates_options, _require_no_running_loop, run_polling,
)
from .sqlite_state import SQLiteStateStore
from .project_stores import ProjectStores
from .state import BoundState, MemoryStateStore, StateStore, _state_key
from .update_payload import inspect_update_payload
from .webhook_receipts import SQLiteWebhookReceiptStore, WebhookClaim, WebhookDispatchOutcome


_NATIVE_CALLBACK_MESSAGE = CallbackQuery.message
_NATIVE_POLLING_DISPATCH = Router.dispatch
_NATIVE_POLLING_LEASE = Bot._polling_lease
_NATIVE_OFFSET_METHODS = (
    ("load", SQLiteOffsetStore.load), ("save", SQLiteOffsetStore.save),
    ("advance", SQLiteOffsetStore.advance),
)


def _snapshot_webhook_payload(payload: object) -> dict[str, Any]:
    """Bound and detach an ordinary JSON tree before an awaited receipt claim."""
    if type(payload) is not dict:
        raise TypeError("Webhook receipt dispatch requires a plain JSON object.")
    remaining_nodes = 16_384
    remaining_bytes = 1024 * 1024

    def charge(size: int) -> None:
        nonlocal remaining_bytes
        if size > remaining_bytes:
            raise ValueError("Webhook receipt payload exceeds the scalar size limit.")
        remaining_bytes -= size

    def copy(value: object, depth: int) -> Any:
        nonlocal remaining_nodes
        if depth > 32 or remaining_nodes <= 0:
            raise ValueError("Webhook receipt payload exceeds the nesting or node limit.")
        remaining_nodes -= 1
        if type(value) is str:
            # At least one byte per code point, so reject before allocating a
            # potentially enormous UTF-8 conversion. Never retain decoder errors.
            if len(value) > remaining_bytes:
                raise ValueError("Webhook receipt payload exceeds the scalar size limit.")
            size = None
            try:
                size = len(value.encode("utf-8"))
            except UnicodeError:
                pass
            if size is None:
                raise ValueError("Webhook receipt payload strings must be valid UTF-8.")
            charge(size)
            return value
        if type(value) is int:
            bits = value.bit_length()
            if bits > 16_384:
                raise ValueError("Webhook receipt payload integer exceeds the size limit.")
            charge(max(1, (bits + 7) // 8))
            return value
        if type(value) is float:
            if not math.isfinite(value):
                raise ValueError("Webhook receipt payload numbers must be finite.")
            charge(8)
            return value
        if value is None or type(value) is bool:
            charge(1)
            return value
        if type(value) is list:
            return [copy(item, depth + 1) for item in value]
        if type(value) is dict:
            result: dict[str, Any] = {}
            for key, item in value.items():
                if type(key) is not str:
                    raise TypeError("Webhook receipt payload keys must be plain strings.")
                copy(key, depth + 1)
                result[key] = copy(item, depth + 1)
            return result
        raise TypeError("Webhook receipt payload requires plain JSON values.")

    result = copy(payload, 1)
    assert type(result) is dict
    return result


def _validate_app_components(router: object, state_store: object) -> None:
    # Router is nominal, unlike the structural StateStore protocol.
    # Check before constructing a Bot, so a bad router cannot load its token.
    if router is not None and not isinstance(router, Router):
        raise TypeError("App router must be a Router instance. Use Router(), not Router or its name.")
    if state_store is SQLiteStateStore or state_store is MemoryStateStore or type(state_store) in (str, bytes):
        raise TypeError("App state_store must be a store instance, not a class or name. Configure the store first.")
    if type(state_store) is ProjectStores:
        raise TypeError("App state_store expects stores.state, not the ProjectStores bundle.")
    if state_store is SQLiteOffsetStore or type(state_store) is SQLiteOffsetStore:
        raise TypeError("App state_store expects stores.state; pass stores.offsets as offset_store when polling.")
    if state_store is SQLiteWebhookReceiptStore or type(state_store) is SQLiteWebhookReceiptStore:
        raise TypeError("App state_store expects stores.state; stores.receipts is for webhook receipts.")


class App:
    """Combine a Bot and a Router, while keeping both available for advanced use."""

    def __init__(
        self, bot: Bot, *, router: Router | None = None, state_store: StateStore | None = None,
    ) -> None:
        if (isinstance(bot, (str, bytes, Router)) or bot is None
                or (isinstance(bot, type) and issubclass(bot, (Bot, Router)))):
            raise TypeError("App expects a Bot instance, not a class, token, variable name or Router. Use App.from_env() or App(bot).")
        _validate_app_components(router, state_store)
        self.bot = bot
        self.router = router if router is not None else Router()
        self.state: StateStore = state_store if state_store is not None else MemoryStateStore()

    @classmethod
    def from_env(
        cls, variable: str = _DEFAULT_TOKEN_ENV, *,
        http_client: httpx.AsyncClient | None = None,
        router: Router | None = None, state_store: StateStore | None = None,
        platform: Literal["bale", "telegram"] = "bale",
    ) -> Self:
        """Create an App using the selected platform (Telegram is experimental)."""
        _validate_app_components(router, state_store)
        _validate_bot_platform(platform)
        if platform == "telegram":
            bot = Bot.from_env(variable, http_client=http_client, platform="telegram")
        else:
            bot = Bot.from_env(_BALE_TOKEN_ENV if variable is _DEFAULT_TOKEN_ENV else variable, http_client=http_client)
        if state_store is None:
            return cls(bot, router=router)
        return cls(bot, router=router, state_store=state_store)

    def state_for(self, message: Message | CallbackQuery) -> BoundState:
        """Bind chat/user state (shared across topics) without accessing the store or checking permissions."""
        if isinstance(message, CallbackQuery):
            if message._bot is not self.bot:
                raise ValueError("This CallbackQuery belongs to a different Bot instance.")
            if not isinstance(message.raw, dict) or not _valid_callback_fields(message.id, message.data):
                raise ValueError("Callback state requires valid CallbackQuery data.")
            attached = message.message
            if not isinstance(attached, Message):
                raise ValueError("Callback state requires a valid attached Message.")
            if attached._bot is not self.bot:
                raise ValueError("The attached Message belongs to a different Bot instance.")
            if (not isinstance(attached.chat, Chat) or type(attached.chat.id) is not int
                    or type(attached.message_id) is not int):
                raise ValueError("Callback state requires a valid attached Message.")
            if _is_telegram_bot(self.bot) and _context_message_coordinates(attached) is None:
                raise ValueError("Callback state requires valid Telegram message coordinates.")
            clicker = message.sender
            if not isinstance(clicker, User) or type(clicker.id) is not int:
                raise ValueError("Callback state requires an integer clicker ID.")
            return BoundState(self.state, (attached.chat.id, clicker.id))

        if not isinstance(message, Message):
            raise TypeError("state_for expects a Message or CallbackQuery.")
        if message._bot is not self.bot:
            raise ValueError("This Message belongs to a different Bot instance.")
        Message._require_ordinary_context(message)
        telegram = _is_telegram_bot(self.bot)
        if telegram and _context_message_coordinates(message) is None:
            raise ValueError("Conversation state requires valid Telegram message coordinates.")
        if not isinstance(message.raw, dict):
            raise ValueError("Conversation state requires valid Message data.")
        if message.raw.get("sender_chat") is not None:
            raise ValueError("Conversation state requires a user sender, not sender_chat.")
        chat = message.chat
        if not isinstance(chat, Chat) or type(chat.id) is not int:
            raise ValueError("Conversation state requires integer chat and user sender IDs.")
        if type(message.message_id) is not int:
            raise ValueError("Conversation state requires a valid Message ID.")
        # Native Bale messages may omit raw IDs, but explicit contradictory
        # coordinates must not select another conversation's state. Keep the
        # legacy binding contract for structural and subclass adapters.
        if (not telegram and type(self) is App and type(self.bot) is Bot
                and type(message) is Message and type(chat) is Chat and type(message.raw) is dict):
            raw = message.raw
            reported_chat = raw.get("chat", {})
            if not issubclass(type(reported_chat), dict):
                raise ValueError("Conversation state requires consistent reported message identifiers.")
            if type(reported_chat) is dict:
                reported_chat_id = reported_chat.get("id", chat.id)
                reported_message_id = raw.get("message_id", message.message_id)
                if (type(reported_chat_id) is not int or reported_chat_id != chat.id
                        or type(reported_message_id) is not int or reported_message_id != message.message_id):
                    raise ValueError("Conversation state requires consistent reported message identifiers.")
        sender = message.sender
        if not isinstance(sender, User) or type(sender.id) is not int:
            raise ValueError("Conversation state requires integer chat and user sender IDs.")
        return BoundState(self.state, (chat.id, sender.id))

    def state_for_ids(self, chat_id: int, user_id: int) -> BoundState:
        """Bind state for known chat/user IDs; no storage or permissions check occurs here."""
        return BoundState(self.state, _state_key(chat_id, user_id))

    def state_for_update(self, update: Update) -> BoundState:
        """Bind existing chat/user state from one consistent native update."""
        if type(update) is not Update:
            raise TypeError("state_for_update expects a native Update.")
        events = tuple(
            event for event in (update.message, update.edited_message, update.callback_query)
            if event is not None
        )
        if len(events) != 1:
            raise ValueError("Update does not provide a usable conversation event.")
        event = events[0]
        if type(event) not in (Message, CallbackQuery):
            raise ValueError("Update does not provide a native conversation event.")
        if event._bot is not self.bot:
            raise ValueError("This Update belongs to a different Bot instance.")
        if type(event) is CallbackQuery and getattr_static(event, "message", None) is not _NATIVE_CALLBACK_MESSAGE:
            raise ValueError("Callback state requires the native attached Message accessor.")
        context = Update.context(update)
        if (
            context is None or context.kind not in ("message", "edited_message", "callback_query")
            or context.sender_chat_id is not None or type(context.chat_id) is not int
            or type(context.sender_id) is not int
        ):
            raise ValueError("Update does not provide usable conversation identifiers.")
        bound = App.state_for(self, event)
        if bound._key != (context.chat_id, context.sender_id):
            raise ValueError("Update conversation identifiers disagree.")
        return bound

    def include_router(self, router: Router) -> None:
        """Copy a configured section into this App's Router."""
        self.router.include_router(router)

    def include_conflicts(
        self, router: Router, *, include_command_names: bool = False,
    ) -> tuple[RouterIncludeConflict, ...]:
        """Preview conflicts with this App's Router, without including the section."""
        return self.router.include_conflicts(router, include_command_names=include_command_names)

    def describe_routes(self, *, include_callback_data: bool = False) -> RouteManifest:
        """Return a read-only snapshot of this App's configured routes."""
        return self.router.describe_routes(include_callback_data=include_callback_data)

    def route_summary(self) -> RouteSummary:
        """Return counts only, without invoking or exposing registered handlers."""
        return self.router.route_summary()

    def command(
        self, name: str, *, aliases: str | Iterable[str] = (), filter: MessageFilter | None = None,
        description: str | None = None, replace_aliases: bool = False, exact: bool = False,
    ) -> Callable[[_MessageHandlerT], _MessageHandlerT]:
        if type(exact) is not bool:
            raise TypeError("exact must be a boolean.")
        if type(replace_aliases) is not bool:
            raise TypeError("replace_aliases must be a boolean.")
        # Opt-in only: preserve legacy custom overrides when exact=False.
        if exact:
            if replace_aliases:
                if description is None:
                    return self.router.command(name, aliases=aliases, filter=filter, replace_aliases=True, exact=True)
                return self.router.command(name, aliases=aliases, filter=filter, description=description,
                                           replace_aliases=True, exact=True)
            if description is None:
                return self.router.command(name, aliases=aliases, filter=filter, exact=True)
            return self.router.command(name, aliases=aliases, filter=filter, description=description, exact=True)
        # Omit the new option when it is off, preserving old custom Router
        # overrides as well as the existing description omission.
        if replace_aliases:
            if description is None:
                return self.router.command(name, aliases=aliases, filter=filter, replace_aliases=True)
            return self.router.command(name, aliases=aliases, filter=filter, description=description,
                                       replace_aliases=True)
        if description is None:
            return self.router.command(name, aliases=aliases, filter=filter)
        return self.router.command(name, aliases=aliases, filter=filter, description=description)

    def command_menu(self) -> list[BotCommand]:
        """Return the Router's local preview; the caller decides whether to publish it."""
        return self.router.command_menu()

    def command_menu_diff(self, current: list[BotCommand]) -> CommandMenuDiff:
        """Compare a caller-supplied snapshot with the local intended menu.

        Apply the selected platform's command entry rules. Each plain list
        is capped at 100 entries on Telegram, or 256 local entries on Bale.
        No fetching, publishing or freshness/authorization check occurs. An empty intended menu reports
        removals but does not change the existing explicit clear policy.
        """
        if type(self) is not App or type(self.router) is not Router:
            raise TypeError("Command menu comparison requires a native App and Router.")
        telegram = _webhook_platform(self.bot) == "telegram"
        snapshot = _command_menu_snapshot(current, telegram=telegram)
        desired = _command_menu_snapshot(Router.command_menu(self.router), telegram=telegram)
        return CommandMenuDiff._create(snapshot, desired)

    async def fetch_command_menu_diff(
        self, *, language_code: str | None = None, scope: dict[str, Any] | None = None,
    ) -> CommandMenuDiff:
        """Read one current command menu and compare it to the local intended menu.

        Freeze the validated intended menu and options before the request.
        The comparison is not a freshness or authorization guarantee and
        does not publish, clear, retry or change either menu. Telegram-only
        scope/language select which remote menu is read, not route behavior.
        """
        if type(self) is not App or type(self.router) is not Router:
            raise TypeError("Command menu comparison requires a native App and Router.")
        bot = self.bot
        telegram = _webhook_platform(bot) == "telegram"
        options = {**_telegram_language_options(bot, language_code),
                   **_telegram_command_scope(bot, scope)}
        desired = _command_menu_snapshot(Router.command_menu(self.router), telegram=telegram)
        current = await bot.get_my_commands(**options)
        try:
            snapshot = _command_menu_snapshot(current, telegram=telegram)
        except (TypeError, ValueError):
            raise ResponseError("getMyCommands returned an unusable command menu comparison.") from None
        return CommandMenuDiff._create(snapshot, desired)

    async def publish_command_menu(
        self, *, clear_if_empty: bool = False,
        language_code: str | None = None, scope: dict[str, Any] | None = None,
    ) -> bool:
        """Replace the selected menu explicitly; an empty preview normally sends nothing.

        Optional language and scope use the native Telegram command-menu
        options. They select where these already registered descriptions
        are published, not handler permissions, routing or translation.
        With clear_if_empty=True an empty preview deletes only that menu.
        """
        if type(clear_if_empty) is not bool:
            raise TypeError("clear_if_empty must be a boolean.")
        options: dict[str, Any] = {}
        if language_code is not None or scope is not None:
            options = {**_telegram_language_options(self.bot, language_code),
                       **_telegram_command_scope(self.bot, scope)}
        commands = self.command_menu()
        if commands:
            result = await self.bot.set_my_commands(commands, **options)
        elif clear_if_empty:
            result = await self.bot.delete_my_commands(**options)
        else:
            return False
        if type(result) is not bool:
            raise ResponseError("Command menu publication did not return a boolean result.")
        return result

    def command_route_for(self, message: Message, *, username: str | None = None) -> CommandRoute | None:
        """Inspect the Router's candidate command without checking its filter or calling the bot."""
        return self.router.command_route_for(message, username=username)

    def explain_command_route(
        self, message: Message, *, username: str | None = None, edited: bool = False,
        include_handler_name: bool = False,
    ) -> CommandRouteExplanation:
        """Explain configured targeting, optionally naming the command candidate without evaluating predicates."""
        if isinstance(message, Message) and message._bot is not self.bot:
            raise ValueError("This Message belongs to a different Bot instance.")
        if include_handler_name is False:
            return self.router.explain_command_route(message, username=username, edited=edited)
        return Router.explain_command_route(self.router, message, username=username, edited=edited,
                                            include_handler_name=include_handler_name)

    def message_route_for(
        self, message: Message, *, username: str | None = None, edited: bool = False,
    ) -> MessageRoute | None:
        """Preview this App's message routing with predicates, without invoking a handler."""
        if isinstance(message, Message) and message._bot is not self.bot:
            raise ValueError("This Message belongs to a different Bot instance.")
        return self.router.message_route_for(message, username=username, edited=edited)

    def explain_message_route(
        self, message: Message, *, username: str | None = None, edited: bool = False,
        include_handler_name: bool = False,
    ) -> MessageRouteExplanation:
        """Preview one native message route, optionally naming its selected handler."""
        if (getattr_static(type(self), "__getattribute__", None) is not object.__getattribute__
                or getattr_static(self, "dispatch", None) is not _NATIVE_APP_DISPATCH):
            raise TypeError("Message route explanation requires native App dispatch.")
        # Read the native instance fields without invoking adapter descriptors.
        router = getattr_static(self, "router", None)
        if type(router) is not Router:
            raise TypeError("Message route explanation requires a native Router.")
        if isinstance(message, Message) and message._bot is not getattr_static(self, "bot", None):
            raise ValueError("This Message belongs to a different Bot instance.")
        return Router.explain_message_route(
            router, message, username=username, edited=edited,
            include_handler_name=include_handler_name,
        )

    @overload
    def on_message(self) -> _MessageDecorator: ...

    @overload
    def on_message(
        self, handler: MessageFilter,
    ) -> _MessageDecorator: ...

    @overload
    def on_message(self, handler: _MessageHandlerT) -> _MessageHandlerT: ...

    def on_message(
        self, handler: MessageHandler | MessageFilter | Literal[_OmittedHandler.VALUE] = _OmittedHandler.VALUE,
    ) -> MessageHandler | _MessageDecorator:
        if handler is _OmittedHandler.VALUE:
            return self.router.on_message()
        if isinstance(handler, MessageFilter):
            return self.router.on_message(handler)
        return self.router.on_message(handler)

    @overload
    def on_edited_message(self) -> _MessageDecorator: ...

    @overload
    def on_edited_message(
        self, handler: MessageFilter,
    ) -> _MessageDecorator: ...

    @overload
    def on_edited_message(self, handler: _MessageHandlerT) -> _MessageHandlerT: ...

    def on_edited_message(
        self, handler: MessageHandler | MessageFilter | Literal[_OmittedHandler.VALUE] = _OmittedHandler.VALUE,
    ) -> MessageHandler | _MessageDecorator:
        """Register a handler for edited messages only."""
        if handler is _OmittedHandler.VALUE:
            return self.router.on_edited_message()
        if isinstance(handler, MessageFilter):
            return self.router.on_edited_message(handler)
        return self.router.on_edited_message(handler)

    def callback(self, data: str) -> Callable[[_CallbackHandlerT], _CallbackHandlerT]:
        return self.router.callback(data)

    def callback_route_for(self, data: str | None) -> Literal["exact", "group", "fallback"] | None:
        """Inspect the matching callback route kind without executing it or making requests."""
        return self.router.callback_route_for(data)

    def explain_callback_route(
        self, data: str | None, *, include_handler_name: bool = False,
    ) -> CallbackRouteExplanation:
        """Explain configured callback priority, optionally identifying a native handler."""
        if include_handler_name is False:
            return self.router.explain_callback_route(data)
        return Router.explain_callback_route(self.router, data, include_handler_name=include_handler_name)

    def inspect_inline_keyboard(self, keyboard: InlineKeyboard) -> KeyboardRouteReport:
        """Check configured callback routes without sending the keyboard."""
        return Router.inspect_inline_keyboard(self.router, keyboard)

    def callback_group(
        self, namespace: str,
    ) -> Callable[[_CallbackGroupHandlerT], _CallbackGroupHandlerT]:
        """Register a handler for literal namespace:value data, after exact routes."""
        return self.router.callback_group(namespace)

    @overload
    def on_pre_checkout_query(self) -> _PreCheckoutDecorator: ...

    @overload
    def on_pre_checkout_query(self, handler: _PreCheckoutHandlerT) -> _PreCheckoutHandlerT: ...

    def on_pre_checkout_query(
        self, handler: PreCheckoutHandler | Literal[_OmittedHandler.VALUE] = _OmittedHandler.VALUE,
    ) -> PreCheckoutHandler | _PreCheckoutDecorator:
        """Register a pre-checkout handler, without implicitly making a financial decision."""
        if handler is _OmittedHandler.VALUE:
            return self.router.on_pre_checkout_query()
        return self.router.on_pre_checkout_query(handler)

    @overload
    def on_unknown_update(self) -> _UnknownUpdateDecorator: ...

    @overload
    def on_unknown_update(self, handler: _UnknownUpdateHandlerT) -> _UnknownUpdateHandlerT: ...

    def on_unknown_update(
        self, handler: UnknownUpdateHandler | Literal[_OmittedHandler.VALUE] = _OmittedHandler.VALUE,
    ) -> UnknownUpdateHandler | _UnknownUpdateDecorator:
        """Opt into accepted unknown events; neither authenticate nor reply automatically."""
        if handler is _OmittedHandler.VALUE:
            return self.router.on_unknown_update()
        return self.router.on_unknown_update(handler)

    @overload
    def on_callback(self) -> _CallbackDecorator: ...

    @overload
    def on_callback(self, handler: _CallbackHandlerT) -> _CallbackHandlerT: ...

    def on_callback(
        self, handler: CallbackHandler | Literal[_OmittedHandler.VALUE] = _OmittedHandler.VALUE,
    ) -> CallbackHandler | _CallbackDecorator:
        if handler is _OmittedHandler.VALUE:
            return self.router.on_callback()
        return self.router.on_callback(handler)

    def validate_update_payload(self, payload: dict[str, Any]) -> int:
        """Return the validated update ID; no dispatch, receipt, HTTP or authentication."""
        problem = _raw_update_problem(payload)
        if problem is not None:
            raise ValueError(f"Cannot parse {problem}.")
        update_id = payload["update_id"]
        # The shared structural validation above requires an exact nonnegative int.
        assert type(update_id) is int
        return update_id

    def parse_update(self, payload: dict[str, Any]) -> Update:
        """Validate and bind one decoded webhook payload without dispatch or authentication."""
        self.validate_update_payload(payload)
        return Update.from_dict(self.bot, payload)

    def parse_update_batch(self, payloads: list[dict[str, Any]]) -> tuple[Update, ...]:
        """Preflight a caller-owned decoded batch, then bind it in supplied order.

        No dispatch, acknowledgement, receipt, authentication or network
        occurs. Payload dictionaries are retained as in parse_update(); do
        not mutate them concurrently. The item cap is not a byte limit.
        """
        if type(payloads) is not list:
            raise TypeError("Update batch must be a plain list.")
        if len(payloads) > 100:
            raise ValueError("Update batch accepts at most 100 payloads.")
        snapshot = tuple(payloads[:101])
        if len(snapshot) > 100:
            raise ValueError("Update batch accepts at most 100 payloads.")
        seen: set[int] = set()
        for payload in snapshot:
            info = inspect_update_payload(payload)
            if info.update_id in seen:
                raise ValueError("Update batch contains a duplicate update identifier.")
            seen.add(info.update_id)
        return tuple(Update.from_dict(self.bot, payload) for payload in snapshot)

    async def dispatch(self, update: Update | dict[str, Any], *, username: str | None = None) -> None:
        """Route one update without fetching identity; pass a bare username to match mentions."""
        await self.router.dispatch(self.bot, update, username=username)

    async def dispatch_with_receipt(
        self, payload: dict[str, Any], *, receipts: SQLiteWebhookReceiptStore,
        username: str | None = None,
    ) -> WebhookDispatchOutcome:
        """Opt into local receipt orchestration for a caller-authenticated webhook.

        The caller must authenticate the webhook, choose a dedicated stable
        ledger for the bot/project, and not mutate it during this call.
        An ordinary decoded payload is detached before any await (do not
        mutate it concurrently during that snapshot). This opt-in accepts
        plain JSON values with valid UTF-8 strings and finite floats, at most
        16,384 nodes including keys, depth 32 with root at depth one, 1 MiB
        aggregate scalar bytes, and integers up to 16,384 bits. These are local
        snapshot limits, not limits on a network request or Bale's API.

        An explicitly invalid routing username is rejected before receipt claim.
        None leaves the username unknown.

        Only a new claim reaches dispatch. Existing processing, completed
        and uncertain receipts return their status without routing and without
        checking whether the duplicate body matches. 'dispatched' means
        local dispatch and receipt completion returned, even if no handler
        matched; it does not verify external effects. Handler error is
        re-raised after a best-effort attempt to mark uncertainty, unless that
        attempt is canceled. Cancellation propagates; a database worker may
        still commit. An ambiguous claim,
        completion or failed uncertainty write requires caller reconciliation,
        never automatic retry or rollback assumptions. This method neither
        authenticates nor acknowledges an HTTP request, changes polling,
        reclaims receipts, or guarantees exactly-once effects.
        """
        if type(receipts) is not SQLiteWebhookReceiptStore:
            raise TypeError("Webhook receipt dispatch requires a SQLiteWebhookReceiptStore.")
        if username is not None:
            if type(username) is not str:
                raise TypeError("Webhook routing username must be a plain string or None.")
            if not _is_bare_username(username):
                raise ValueError("Webhook routing username must be a valid bare username.")
        snapshot = _snapshot_webhook_payload(payload)
        update = self.parse_update(snapshot)
        update_id = update.update_id
        claim = await receipts.claim(update_id)
        if type(claim) is not WebhookClaim:
            raise RuntimeError("Unexpected webhook receipt claim result.")
        outcome = claim.outcome
        if type(outcome) is not str or outcome not in ("claimed", "processing", "completed", "uncertain"):
            raise RuntimeError("Unexpected webhook receipt claim outcome.")
        if outcome != "claimed":
            if claim.handle is not None:
                raise RuntimeError("Unexpected webhook receipt claim handle.")
            return outcome
        if claim.handle is None:
            raise RuntimeError("Webhook receipt claim did not provide a handle.")
        # Local consistency only: the native store's final transition still
        # checks ledger ownership. Never dispatch against a different ID.
        handle = receipts._validate_handle(claim.handle, update_id=update_id)
        try:
            await self.dispatch(update, username=username)
        except Exception as error:
            try:
                await receipts.mark_uncertain(handle)
            except Exception:
                _add_cleanup_note(error, "Could not mark the webhook receipt uncertain.")
            raise
        # A completion failure can be ambiguous: do not automatically
        # overwrite the receipt with uncertainty or return local success.
        await receipts.complete(handle)
        return "dispatched"

    def validate_polling_configuration(
        self, *, offset_store: SQLiteOffsetStore | None = None, timeout: int = 20,
        on_error: PollingErrorHandler | None = None, max_rate_limit_wait: int | None = None,
        allowed_updates: list[str] | tuple[str, ...] | None = None,
    ) -> None:
        """Check local native polling settings without starting or acquiring a lease."""
        if type(self) is not App:
            raise TypeError("Polling configuration check requires a native App.")
        bot = getattr_static(self, "bot", None)
        router = getattr_static(self, "router", None)
        if (
            type(bot) is not Bot or type(router) is not Router
            or getattr_static(bot, "_polling_lease", None) is not _NATIVE_POLLING_LEASE
            or getattr_static(router, "dispatch", None) is not _NATIVE_POLLING_DISPATCH
        ):
            raise TypeError("Polling configuration check requires native Bot and Router methods.")
        _validate_polling_timeout(timeout)
        _rate_limit_options(max_rate_limit_wait)
        _allowed_updates_options(bot, allowed_updates)
        _validate_polling_router(router)
        _validate_polling_error_handler(on_error)
        if offset_store is not None:
            if type(offset_store) is not SQLiteOffsetStore or any(
                getattr_static(offset_store, name, None) is not method
                for name, method in _NATIVE_OFFSET_METHODS
            ):
                raise TypeError("Polling configuration check requires a native SQLiteOffsetStore or None.")
        _polling_store_options(offset_store)
        _polling_lease_for(bot)

    def run(
        self, *, offset_store: OffsetStore | None = None, timeout: int = 20,
        on_error: PollingErrorHandler | None = None, max_rate_limit_wait: int | None = None,
        allowed_updates: list[str] | tuple[str, ...] | None = None,
    ) -> None:
        """Run standalone polling and close any HTTP client owned by the bot."""
        _require_no_running_loop("App.run()", "await app.start()")
        run_polling(
            self.bot, self.router, offset_store=offset_store, timeout=timeout, on_error=on_error,
            **_rate_limit_options(max_rate_limit_wait), **_allowed_updates_options(self.bot, allowed_updates),
        )

    async def start(
        self, *, offset_store: OffsetStore | None = None, timeout: int = 20,
        on_error: PollingErrorHandler | None = None, max_rate_limit_wait: int | None = None,
        allowed_updates: list[str] | tuple[str, ...] | None = None,
    ) -> None:
        """Run polling in an existing event loop, with the same lifecycle as run()."""
        await _managed_polling(
            self.bot, self.router, offset_store=offset_store, timeout=timeout, on_error=on_error,
            max_rate_limit_wait=max_rate_limit_wait, **_allowed_updates_options(self.bot, allowed_updates),
        )

    async def __aenter__(self) -> Self:
        """Enter without starting polling or making any requests."""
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
            # Keep the error from the body, like the underlying Bot context.
            _add_cleanup_note(exc_value, "Could not close the Bot HTTP client.")

    async def aclose(self) -> None:
        """Close the HTTP client owned by the bot, if any."""
        await self.bot.aclose()


# Reject overridden dispatch in the new opt-in explanation only.
_NATIVE_APP_DISPATCH = App.dispatch
