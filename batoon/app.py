from collections.abc import Callable, Iterable
from types import TracebackType
from typing import Any, Literal, Self, overload

import httpx

from .client import Bot, ResponseError, _add_cleanup_note
from .filters import MessageFilter
from .models import (
    BotCommand, CallbackQuery, Chat, Message, Update, User,
    _raw_update_problem, _valid_callback_fields,
)
from .offset_store import SQLiteOffsetStore
from .route_manifest import CommandRoute, CommandRouteExplanation, RouteManifest, RouteSummary
from .router import (
    CallbackGroupHandler as CallbackGroupHandler, CallbackHandler as CallbackHandler,
    PreCheckoutHandler as PreCheckoutHandler,
    MessageHandler, MessageRoute, OffsetStore, PollingErrorHandler, Router, RouterIncludeConflict,
    _CallbackGroupHandlerT, _CallbackHandlerT, _MessageDecorator, _MessageHandlerT,
    _PreCheckoutHandlerT, _OmittedHandler, _CallbackDecorator, _PreCheckoutDecorator, _managed_polling, _rate_limit_options, _require_no_running_loop, run_polling,
)
from .sqlite_state import SQLiteStateStore
from .project_stores import ProjectStores
from .state import BoundState, MemoryStateStore, StateStore, _state_key
from .webhook_receipts import SQLiteWebhookReceiptStore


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
        cls, variable: str = "BALE_BOT_TOKEN", *,
        http_client: httpx.AsyncClient | None = None,
        router: Router | None = None, state_store: StateStore | None = None,
    ) -> Self:
        _validate_app_components(router, state_store)
        bot = Bot.from_env(variable, http_client=http_client)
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
            clicker = message.sender
            if not isinstance(clicker, User) or type(clicker.id) is not int:
                raise ValueError("Callback state requires an integer clicker ID.")
            return BoundState(self.state, (attached.chat.id, clicker.id))

        if not isinstance(message, Message):
            raise TypeError("state_for expects a Message or CallbackQuery.")
        if message._bot is not self.bot:
            raise ValueError("This Message belongs to a different Bot instance.")
        if not isinstance(message.raw, dict):
            raise ValueError("Conversation state requires valid Message data.")
        if message.raw.get("sender_chat") is not None:
            raise ValueError("Conversation state requires a user sender, not sender_chat.")
        chat = message.chat
        if not isinstance(chat, Chat) or type(chat.id) is not int:
            raise ValueError("Conversation state requires integer chat and user sender IDs.")
        if type(message.message_id) is not int:
            raise ValueError("Conversation state requires a valid Message ID.")
        sender = message.sender
        if not isinstance(sender, User) or type(sender.id) is not int:
            raise ValueError("Conversation state requires integer chat and user sender IDs.")
        return BoundState(self.state, (chat.id, sender.id))

    def state_for_ids(self, chat_id: int, user_id: int) -> BoundState:
        """Bind state for known chat/user IDs; no storage or permissions check occurs here."""
        return BoundState(self.state, _state_key(chat_id, user_id))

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
        description: str | None = None, replace_aliases: bool = False,
    ) -> Callable[[_MessageHandlerT], _MessageHandlerT]:
        if type(replace_aliases) is not bool:
            raise TypeError("replace_aliases must be a boolean.")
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

    async def publish_command_menu(self, *, clear_if_empty: bool = False) -> bool:
        """Replace the bot's menu explicitly; an empty preview normally sends nothing."""
        if type(clear_if_empty) is not bool:
            raise TypeError("clear_if_empty must be a boolean.")
        commands = self.command_menu()
        if commands:
            result = await self.bot.set_my_commands(commands)
        elif clear_if_empty:
            result = await self.bot.delete_my_commands()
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
    ) -> CommandRouteExplanation:
        """Explain configured command targeting and lane without evaluating predicates."""
        if isinstance(message, Message) and message._bot is not self.bot:
            raise ValueError("This Message belongs to a different Bot instance.")
        return self.router.explain_command_route(message, username=username, edited=edited)

    def message_route_for(
        self, message: Message, *, username: str | None = None, edited: bool = False,
    ) -> MessageRoute | None:
        """Preview this App's message routing with predicates, without invoking a handler."""
        if isinstance(message, Message) and message._bot is not self.bot:
            raise ValueError("This Message belongs to a different Bot instance.")
        return self.router.message_route_for(message, username=username, edited=edited)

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

    async def dispatch(self, update: Update | dict[str, Any], *, username: str | None = None) -> None:
        """Route one update without fetching identity; pass a bare username to match mentions."""
        await self.router.dispatch(self.bot, update, username=username)

    def run(
        self, *, offset_store: OffsetStore | None = None, timeout: int = 20,
        on_error: PollingErrorHandler | None = None, max_rate_limit_wait: int | None = None,
    ) -> None:
        """Run standalone polling and close any HTTP client owned by the bot."""
        _require_no_running_loop("App.run()", "await app.start()")
        run_polling(
            self.bot, self.router, offset_store=offset_store, timeout=timeout, on_error=on_error,
            **_rate_limit_options(max_rate_limit_wait),
        )

    async def start(
        self, *, offset_store: OffsetStore | None = None, timeout: int = 20,
        on_error: PollingErrorHandler | None = None, max_rate_limit_wait: int | None = None,
    ) -> None:
        """Run polling in an existing event loop, with the same lifecycle as run()."""
        await _managed_polling(
            self.bot, self.router, offset_store=offset_store, timeout=timeout, on_error=on_error,
            max_rate_limit_wait=max_rate_limit_wait,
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
