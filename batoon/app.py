from collections.abc import Callable, Iterable
from typing import Any, Self, overload

import httpx

from .client import Bot
from .filters import MessageFilter
from .models import CallbackQuery, Chat, Message, Update, User
from .route_manifest import RouteManifest
from .router import (
    CallbackGroupHandler as CallbackGroupHandler, CallbackHandler as CallbackHandler,
    PreCheckoutHandler as PreCheckoutHandler,
    MessageHandler, OffsetStore, PollingErrorHandler, Router,
    _CallbackGroupHandlerT, _CallbackHandlerT, _MessageDecorator, _MessageHandlerT,
    _PreCheckoutHandlerT, _managed_polling, _require_no_running_loop, run_polling,
)
from .state import BoundState, MemoryStateStore, StateStore


class App:
    """Combine a Bot and a Router, while keeping both available for advanced use."""

    def __init__(
        self, bot: Bot, *, router: Router | None = None, state_store: StateStore | None = None,
    ) -> None:
        self.bot = bot
        self.router = router if router is not None else Router()
        self.state: StateStore = state_store if state_store is not None else MemoryStateStore()

    @classmethod
    def from_env(
        cls, variable: str = "BALE_BOT_TOKEN", *,
        http_client: httpx.AsyncClient | None = None,
        router: Router | None = None, state_store: StateStore | None = None,
    ) -> Self:
        bot = Bot.from_env(variable, http_client=http_client)
        if state_store is None:
            return cls(bot, router=router)
        return cls(bot, router=router, state_store=state_store)

    def state_for(self, message: Message | CallbackQuery) -> BoundState:
        """Bind state to an owned message sender or callback clicker without store access."""
        if isinstance(message, CallbackQuery):
            if message._bot is not self.bot:
                raise ValueError("This CallbackQuery belongs to a different Bot instance.")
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
        if message.raw.get("sender_chat") is not None:
            raise ValueError("Conversation state requires a user sender, not sender_chat.")
        sender = message.sender
        if sender is None or type(message.chat.id) is not int or type(sender.id) is not int:
            raise ValueError("Conversation state requires integer chat and user sender IDs.")
        return BoundState(self.state, (message.chat.id, sender.id))

    def include_router(self, router: Router) -> None:
        """Copy a configured section into this App's Router."""
        self.router.include_router(router)

    def describe_routes(self, *, include_callback_data: bool = False) -> RouteManifest:
        """Return a read-only snapshot of this App's configured routes."""
        return self.router.describe_routes(include_callback_data=include_callback_data)

    def command(
        self, name: str, *, aliases: str | Iterable[str] = (), filter: MessageFilter | None = None,
    ) -> Callable[[_MessageHandlerT], _MessageHandlerT]:
        return self.router.command(name, aliases=aliases, filter=filter)

    @overload
    def on_message(self, handler: _MessageHandlerT) -> _MessageHandlerT: ...

    @overload
    def on_message(
        self, handler: MessageFilter,
    ) -> _MessageDecorator: ...

    def on_message(
        self, handler: MessageHandler | MessageFilter,
    ) -> MessageHandler | _MessageDecorator:
        if isinstance(handler, MessageFilter):
            return self.router.on_message(handler)
        return self.router.on_message(handler)

    @overload
    def on_edited_message(self, handler: _MessageHandlerT) -> _MessageHandlerT: ...

    @overload
    def on_edited_message(
        self, handler: MessageFilter,
    ) -> _MessageDecorator: ...

    def on_edited_message(
        self, handler: MessageHandler | MessageFilter,
    ) -> MessageHandler | _MessageDecorator:
        """Register a handler for edited messages only."""
        if isinstance(handler, MessageFilter):
            return self.router.on_edited_message(handler)
        return self.router.on_edited_message(handler)

    def callback(self, data: str) -> Callable[[_CallbackHandlerT], _CallbackHandlerT]:
        return self.router.callback(data)

    def callback_group(
        self, namespace: str,
    ) -> Callable[[_CallbackGroupHandlerT], _CallbackGroupHandlerT]:
        """Register a handler for literal namespace:value data, after exact routes."""
        return self.router.callback_group(namespace)

    def on_pre_checkout_query(self, handler: _PreCheckoutHandlerT) -> _PreCheckoutHandlerT:
        """Register a pre-checkout handler, without implicitly making a financial decision."""
        return self.router.on_pre_checkout_query(handler)

    def on_callback(self, handler: _CallbackHandlerT) -> _CallbackHandlerT:
        return self.router.on_callback(handler)

    async def dispatch(self, update: Update | dict[str, Any], *, username: str | None = None) -> None:
        """Route one update; the caller manages the bot lifecycle."""
        await self.router.dispatch(self.bot, update, username=username)

    def run(
        self, *, offset_store: OffsetStore | None = None, timeout: int = 20,
        on_error: PollingErrorHandler | None = None,
    ) -> None:
        """Run standalone polling and close any HTTP client owned by the bot."""
        _require_no_running_loop("App.run()", "await app.start()")
        run_polling(self.bot, self.router, offset_store=offset_store, timeout=timeout, on_error=on_error)

    async def start(
        self, *, offset_store: OffsetStore | None = None, timeout: int = 20,
        on_error: PollingErrorHandler | None = None,
    ) -> None:
        """Run polling in an existing event loop, with the same lifecycle as run()."""
        await _managed_polling(
            self.bot, self.router, offset_store=offset_store, timeout=timeout, on_error=on_error,
        )

    async def aclose(self) -> None:
        """Close the HTTP client owned by the bot, if any."""
        await self.bot.aclose()
