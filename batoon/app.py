from collections.abc import Callable
from typing import Any, Self, overload

import httpx

from .client import Bot
from .filters import MessageFilter
from .models import Update
from .route_manifest import RouteManifest
from .router import (
    CallbackHandler, MessageHandler, OffsetStore, PollingErrorHandler, PreCheckoutHandler, Router,
    run_polling, start_polling,
)


class App:
    """Combine a Bot and a Router, while keeping both available for advanced use."""

    def __init__(self, bot: Bot, *, router: Router | None = None) -> None:
        self.bot = bot
        self.router = router if router is not None else Router()

    @classmethod
    def from_env(
        cls, variable: str = "BALE_BOT_TOKEN", *,
        http_client: httpx.AsyncClient | None = None,
        router: Router | None = None,
    ) -> Self:
        return cls(Bot.from_env(variable, http_client=http_client), router=router)

    def include_router(self, router: Router) -> None:
        """Copy a configured section into this App's Router."""
        self.router.include_router(router)

    def describe_routes(self, *, include_callback_data: bool = False) -> RouteManifest:
        """Return a read-only snapshot of this App's configured routes."""
        return self.router.describe_routes(include_callback_data=include_callback_data)

    def command(
        self, name: str, *, aliases: tuple[str, ...] = (), filter: MessageFilter | None = None,
    ) -> Callable[[MessageHandler], MessageHandler]:
        return self.router.command(name, aliases=aliases, filter=filter)

    @overload
    def on_message(self, handler: MessageHandler) -> MessageHandler: ...

    @overload
    def on_message(
        self, handler: MessageFilter,
    ) -> Callable[[MessageHandler], MessageHandler]: ...

    def on_message(
        self, handler: MessageHandler | MessageFilter,
    ) -> MessageHandler | Callable[[MessageHandler], MessageHandler]:
        if isinstance(handler, MessageFilter):
            return self.router.on_message(handler)
        return self.router.on_message(handler)

    @overload
    def on_edited_message(self, handler: MessageHandler) -> MessageHandler: ...

    @overload
    def on_edited_message(
        self, handler: MessageFilter,
    ) -> Callable[[MessageHandler], MessageHandler]: ...

    def on_edited_message(
        self, handler: MessageHandler | MessageFilter,
    ) -> MessageHandler | Callable[[MessageHandler], MessageHandler]:
        """Register a handler for edited messages only."""
        if isinstance(handler, MessageFilter):
            return self.router.on_edited_message(handler)
        return self.router.on_edited_message(handler)

    def callback(self, data: str) -> Callable[[CallbackHandler], CallbackHandler]:
        return self.router.callback(data)

    def on_pre_checkout_query(self, handler: PreCheckoutHandler) -> PreCheckoutHandler:
        """Register a pre-checkout handler, without implicitly making a financial decision."""
        return self.router.on_pre_checkout_query(handler)

    def on_callback(self, handler: CallbackHandler) -> CallbackHandler:
        return self.router.on_callback(handler)

    async def dispatch(self, update: Update | dict[str, Any], *, username: str | None = None) -> None:
        """Route one update; the caller manages the bot lifecycle."""
        await self.router.dispatch(self.bot, update, username=username)

    def run(
        self, *, offset_store: OffsetStore | None = None, timeout: int = 20,
        on_error: PollingErrorHandler | None = None,
    ) -> None:
        """Run standalone polling and close any HTTP client owned by the bot."""
        run_polling(self.bot, self.router, offset_store=offset_store, timeout=timeout, on_error=on_error)

    async def start(
        self, *, offset_store: OffsetStore | None = None, timeout: int = 20,
        on_error: PollingErrorHandler | None = None,
    ) -> None:
        """Run polling in an existing event loop, with the same lifecycle as run()."""
        async with self.bot:
            await start_polling(
                self.bot, self.router, offset_store=offset_store, timeout=timeout, on_error=on_error,
            )

    async def aclose(self) -> None:
        """Close the HTTP client owned by the bot, if any."""
        await self.bot.aclose()
