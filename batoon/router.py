import asyncio
from collections.abc import Awaitable, Callable
from typing import Any, Protocol, overload

from .client import APIError, Bot, NetworkError
from .filters import MessageFilter
from .models import CallbackQuery, Message, Update

MessageHandler = Callable[[Message], Awaitable[None]]
CallbackHandler = Callable[[CallbackQuery], Awaitable[None]]
PollingErrorHandler = Callable[[int, Exception], Awaitable[None]]


class OffsetStore(Protocol):
    async def load(self) -> int | None: ...

    async def save(self, offset: int) -> None: ...


class Router:
    def __init__(self) -> None:
        self._commands: dict[str, tuple[MessageHandler, MessageFilter | None]] = {}
        self._message: MessageHandler | None = None
        self._filtered_messages: list[tuple[MessageFilter, MessageHandler]] = []
        self._edited_message: MessageHandler | None = None
        self._filtered_edited_messages: list[tuple[MessageFilter, MessageHandler]] = []
        self._callback: CallbackHandler | None = None
        self._callbacks_by_data: dict[str, CallbackHandler] = {}

    def command(
        self, name: str, *, aliases: tuple[str, ...] = (), filter: MessageFilter | None = None,
    ) -> Callable[[MessageHandler], MessageHandler]:
        def register(handler: MessageHandler) -> MessageHandler:
            for command_name in (name, *aliases):
                self._commands[command_name.casefold()] = (handler, filter)
            return handler

        return register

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
            def register(filtered_handler: MessageHandler) -> MessageHandler:
                self._filtered_messages.append((handler, filtered_handler))
                return filtered_handler

            return register
        self._message = handler
        return handler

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
            def register(filtered_handler: MessageHandler) -> MessageHandler:
                self._filtered_edited_messages.append((handler, filtered_handler))
                return filtered_handler

            return register
        self._edited_message = handler
        return handler

    def on_callback(self, handler: CallbackHandler) -> CallbackHandler:
        self._callback = handler
        return handler

    def callback(self, data: str) -> Callable[[CallbackHandler], CallbackHandler]:
        def register(handler: CallbackHandler) -> CallbackHandler:
            self._callbacks_by_data[data] = handler
            return handler

        return register

    async def dispatch(
        self, bot: Bot, update: Update | dict[str, Any], *, username: str | None = None,
    ) -> None:
        if isinstance(update, dict):
            update = Update.from_dict(bot, update)
        elif any(
            event is not None and event._bot is not bot
            for event in (update.message, update.callback_query, update.edited_message)
        ):
            raise ValueError("This Update belongs to a different Bot instance.")
        message = update.message
        if message is not None:
            handler = None
            command_parts = message._command_parts()
            if command_parts is not None:
                command, _, target = command_parts[0].partition("@")
                if not target or (username and target.casefold() == username.casefold()):
                    registration = self._commands.get(command.casefold())
                    if registration is not None:
                        command_handler, condition = registration
                        if condition is None or condition.matches(message):
                            handler = command_handler
            if handler is None:
                handler = next(
                    (handler for condition, handler in self._filtered_messages if condition.matches(message)),
                    self._message,
                )
            if handler is not None:
                await handler(message)
        elif update.callback_query is not None:
            callback = update.callback_query
            callback_handler = self._callback
            if callback.data is not None:
                callback_handler = self._callbacks_by_data.get(callback.data, callback_handler)
            if callback_handler is not None:
                await callback_handler(callback)
        elif update.edited_message is not None:
            edited = update.edited_message
            edited_handler = next(
                (handler for condition, handler in self._filtered_edited_messages if condition.matches(edited)),
                self._edited_message,
            )
            if edited_handler is not None:
                await edited_handler(edited)


async def start_polling(
    bot: Bot, router: Router, *, offset_store: OffsetStore | None = None,
    timeout: int = 20, on_error: PollingErrorHandler | None = None,
) -> None:
    if timeout <= 0:
        raise ValueError("Polling timeout must be positive.")
    if (await bot.call("getWebhookInfo")).get("url"):
        raise RuntimeError("Disable the active webhook before starting polling.")

    username = (await bot.get_me()).get("username")
    offset = await offset_store.load() if offset_store is not None else None
    failures = 0

    while True:
        params = {"timeout": timeout}
        if offset is not None:
            params["offset"] = offset
        try:
            updates = await bot.call("getUpdates", **params)
        except (NetworkError, APIError) as error:
            if isinstance(error, APIError) and not 500 <= error.status_code < 600:
                raise
            if failures >= 3:
                raise
            await asyncio.sleep(2**failures)
            failures += 1
            continue

        failures = 0
        for update in sorted(updates, key=lambda item: item["update_id"]):
            update_id = update["update_id"]
            if offset is not None and update_id < offset:
                continue
            try:
                await router.dispatch(bot, update, username=username)
            except Exception as error:
                if on_error is not None:
                    try:
                        await on_error(update_id, error)
                    except Exception as report_error:
                        raise error from report_error
                raise
            offset = update_id + 1
            if offset_store is not None:
                await offset_store.save(offset)


def run_polling(
    bot: Bot, router: Router, *, offset_store: OffsetStore | None = None,
    timeout: int = 20, on_error: PollingErrorHandler | None = None,
) -> None:
    async def run() -> None:
        async with bot:
            await start_polling(
                bot, router, offset_store=offset_store, timeout=timeout, on_error=on_error,
            )

    asyncio.run(run())
