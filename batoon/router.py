import asyncio
from collections.abc import Awaitable, Callable, Iterable
from typing import Any, Protocol, TypeVar, overload

from .client import APIError, Bot, NetworkError, _validated_update_batch, _webhook_info
from .filters import MessageFilter
from .models import (CallbackQuery, Chat, Message, PreCheckoutQuery, Update, _has_mixed_update_types,
                     _raw_update_problem, _valid_callback_fields, _valid_update_id)
from .offset_store import AdvancingOffsetStore, SQLiteOffsetStore, _check_next_offset
from .route_manifest import CallbackLane, CommandRoute, MessageLane, RouteManifest

MessageHandler = Callable[[Message], Awaitable[None]]
CallbackHandler = Callable[[CallbackQuery], Awaitable[None]]
CallbackGroupHandler = Callable[[CallbackQuery, str], Awaitable[None]]
PreCheckoutHandler = Callable[[PreCheckoutQuery], Awaitable[None]]
PollingErrorHandler = Callable[[int, Exception], Awaitable[None]]

_MessageHandlerT = TypeVar("_MessageHandlerT", bound=MessageHandler)
_CallbackGroupHandlerT = TypeVar("_CallbackGroupHandlerT", bound=CallbackGroupHandler)
_CallbackHandlerT = TypeVar("_CallbackHandlerT", bound=CallbackHandler)
_PreCheckoutHandlerT = TypeVar("_PreCheckoutHandlerT", bound=PreCheckoutHandler)


class _MessageDecorator(Protocol):
    def __call__(self, handler: _MessageHandlerT, /) -> _MessageHandlerT: ...


class OffsetStore(Protocol):
    async def load(self) -> int | None: ...

    async def save(self, offset: int) -> None: ...


def _polling_writer(store: OffsetStore) -> Callable[[int], Awaitable[None]]:
    if isinstance(store, AdvancingOffsetStore):
        cls = type(store)
        # Existing SQLite subclasses may use save() for their own persistence or hooks.
        # Resolve inherited overrides as well; only a custom advance() supersedes them.
        if not (issubclass(cls, SQLiteOffsetStore) and cls.save is not SQLiteOffsetStore.save
                and cls.advance is SQLiteOffsetStore.advance):
            return store.advance
    return store.save


class Router:
    def __init__(self) -> None:
        self._commands: dict[str, tuple[MessageHandler, MessageFilter | None]] = {}
        self._command_alias_of: dict[str, str] = {}
        self._message: MessageHandler | None = None
        self._filtered_messages: list[tuple[MessageFilter, MessageHandler]] = []
        self._edited_message: MessageHandler | None = None
        self._filtered_edited_messages: list[tuple[MessageFilter, MessageHandler]] = []
        self._pre_checkout: PreCheckoutHandler | None = None
        self._callback: CallbackHandler | None = None
        self._callbacks_by_data: dict[str, CallbackHandler] = {}
        self._callback_groups: dict[str, CallbackGroupHandler] = {}
        self._router_sources = {object()}

    def include_router(self, other: "Router") -> None:
        """Copy a configured Router's registrations, rejecting conflicts before changing this Router."""
        if not isinstance(other, Router):
            raise TypeError("include_router expects a Router.")
        if other is self:
            raise ValueError("A Router cannot include itself.")
        if not self._router_sources.isdisjoint(other._router_sources):
            raise ValueError("A Router source can appear only once in a composition.")

        collisions = self._commands.keys() & other._commands.keys()
        if collisions:
            keys = ", ".join(repr(key) for key in sorted(collisions))
            raise ValueError(f"Duplicate command or alias: {keys}.")
        collisions = self._callbacks_by_data.keys() & other._callbacks_by_data.keys()
        if collisions:
            raise ValueError(f"Duplicate callback data ({len(collisions)} conflicting keys).")
        collisions = self._callback_groups.keys() & other._callback_groups.keys()
        if collisions:
            raise ValueError(f"Duplicate callback group ({len(collisions)} conflicting namespaces).")
        if self._pre_checkout is not None and other._pre_checkout is not None:
            raise ValueError("Duplicate on_pre_checkout_query handler.")
        for name, current, incoming in (
            ("on_message", self._message, other._message),
            ("on_edited_message", self._edited_message, other._edited_message),
            ("on_callback", self._callback, other._callback),
        ):
            if current is not None and incoming is not None:
                raise ValueError(f"Duplicate {name} fallback.")

        self._commands.update(other._commands)
        self._command_alias_of.update(other._command_alias_of)
        self._callbacks_by_data.update(other._callbacks_by_data)
        self._callback_groups.update(other._callback_groups)
        self._filtered_messages.extend(other._filtered_messages)
        self._filtered_edited_messages.extend(other._filtered_edited_messages)
        if other._message is not None:
            self._message = other._message
        if other._edited_message is not None:
            self._edited_message = other._edited_message
        if other._callback is not None:
            self._callback = other._callback
        if other._pre_checkout is not None:
            self._pre_checkout = other._pre_checkout
        self._router_sources.update(other._router_sources)

    def describe_routes(self, *, include_callback_data: bool = False) -> RouteManifest:
        """Describe the configured routes without invoking handlers or filters."""
        if type(include_callback_data) is not bool:
            raise TypeError("include_callback_data must be a boolean.")
        return RouteManifest(
            commands=tuple(
                CommandRoute(name, self._command_alias_of.get(name), condition is not None)
                for name, (_, condition) in self._commands.items()
            ),
            messages=MessageLane(
                tuple(range(1, len(self._filtered_messages) + 1)), self._message is not None,
            ),
            edited_messages=MessageLane(
                tuple(range(1, len(self._filtered_edited_messages) + 1)), self._edited_message is not None,
            ),
            pre_checkout_registered=self._pre_checkout is not None,
            callbacks=CallbackLane(
                len(self._callbacks_by_data), self._callback is not None,
                tuple(self._callbacks_by_data) if include_callback_data else None,
                group_count=len(self._callback_groups),
            ),
        )

    def command(
        self, name: str, *, aliases: str | Iterable[str] = (), filter: MessageFilter | None = None,
    ) -> Callable[[_MessageHandlerT], _MessageHandlerT]:
        def register(handler: _MessageHandlerT) -> _MessageHandlerT:
            if type(name) is not str or not name:
                raise ValueError("Command name must be a nonempty string.")
            if filter is not None and not callable(getattr(filter, "matches", None)):
                raise TypeError(
                    "A command filter must provide matches(message). "
                    "Call filter factories first, for example filters.chat_type('private')."
                )
            primary = name.casefold()
            alias_names = (aliases,) if isinstance(aliases, str) else aliases
            keys = [primary]
            for alias in alias_names:
                if type(alias) is not str or not alias:
                    raise ValueError("Each command alias must be a nonempty string.")
                keys.append(alias.casefold())

            for key in keys:
                self._commands[key] = (handler, filter)
                if key == primary:
                    self._command_alias_of.pop(key, None)
                else:
                    self._command_alias_of[key] = primary
            return handler

        return register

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
            def register(filtered_handler: _MessageHandlerT) -> _MessageHandlerT:
                self._filtered_messages.append((handler, filtered_handler))
                return filtered_handler

            return register
        self._message = handler
        return handler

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
            def register(filtered_handler: _MessageHandlerT) -> _MessageHandlerT:
                self._filtered_edited_messages.append((handler, filtered_handler))
                return filtered_handler

            return register
        self._edited_message = handler
        return handler

    def on_pre_checkout_query(self, handler: _PreCheckoutHandlerT) -> _PreCheckoutHandlerT:
        """Register the single pre-checkout handler. Registration does not answer payments."""
        if not callable(handler):
            raise TypeError("on_pre_checkout_query expects an async handler.")
        if self._pre_checkout is not None:
            raise ValueError("Duplicate on_pre_checkout_query handler.")
        self._pre_checkout = handler
        return handler

    def on_callback(self, handler: _CallbackHandlerT) -> _CallbackHandlerT:
        self._callback = handler
        return handler

    def callback(self, data: str) -> Callable[[_CallbackHandlerT], _CallbackHandlerT]:
        def register(handler: _CallbackHandlerT) -> _CallbackHandlerT:
            self._callbacks_by_data[data] = handler
            return handler

        return register

    def callback_group(
        self, namespace: str,
    ) -> Callable[[_CallbackGroupHandlerT], _CallbackGroupHandlerT]:
        """Register a handler for literal namespace:value data, after exact routes."""
        if type(namespace) is not str:
            raise TypeError("Callback group namespace must be a string.")
        if not namespace.strip() or ":" in namespace:
            raise ValueError("Callback group namespace must be nonblank and cannot contain ':'.")

        def register(handler: _CallbackGroupHandlerT) -> _CallbackGroupHandlerT:
            self._callback_groups[namespace] = handler
            return handler

        return register

    async def dispatch(
        self, bot: Bot, update: Update | dict[str, Any], *, username: str | None = None,
    ) -> None:
        if isinstance(update, dict):
            problem = _raw_update_problem(update)
            if problem:
                raise ValueError(f"Cannot dispatch {problem}.")
            update = Update.from_dict(bot, update)
        else:
            if not isinstance(update, Update) or not _valid_update_id(update.update_id):
                raise ValueError("Cannot dispatch an invalid update identifier.")
            if _has_mixed_update_types(update):
                raise ValueError("Update contains multiple known event types.")
            if any(
                event is not None and event._bot is not bot
                for event in (update.message, update.callback_query, update.edited_message)
            ):
                raise ValueError("This Update belongs to a different Bot instance.")
            for event in (update.message, update.edited_message):
                if event is not None and (not isinstance(event.chat, Chat) or type(event.chat.id) is not int):
                    raise ValueError("Cannot dispatch a message with an invalid chat identifier.")
            callback = update.callback_query
            if callback is not None and not _valid_callback_fields(callback.id, callback.data):
                raise ValueError("Cannot dispatch an invalid callback query.")
        if update.raw.get("pre_checkout_query") is not None:
            query = update.pre_checkout_query
            if query is None or not query.id.strip() or type(query.update_id) is not int or query.update_id < 0:
                raise ValueError("Malformed pre-checkout event.")
            if query.bot is not bot:
                raise ValueError("Pre-checkout event has no owner or belongs to a different Bot instance.")
            if self._pre_checkout is not None:
                await self._pre_checkout(query)
            return
        message = update.message
        if message is not None:
            handler = None
            command_parts = message._command_parts()
            if command_parts is not None:
                command, mention, target = command_parts[0].partition("@")
                if not mention or (target and username and target.casefold() == username.casefold()):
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
            data = callback.data
            if data is not None:
                exact_handler = self._callbacks_by_data.get(data)
                if exact_handler is not None:
                    await exact_handler(callback)
                    return
                if self._callback_groups and isinstance(data, str):
                    namespace, separator, value = str.partition(data, ":")
                    if separator and value:
                        group_handler = self._callback_groups.get(namespace)
                        if group_handler is not None:
                            await group_handler(callback, value)
                            return
            if self._callback is not None:
                await self._callback(callback)
        elif update.edited_message is not None:
            edited = update.edited_message
            edited_handler = next(
                (handler for condition, handler in self._filtered_edited_messages if condition.matches(edited)),
                self._edited_message,
            )
            if edited_handler is not None:
                await edited_handler(edited)


def _validate_polling_timeout(timeout: int) -> None:
    if type(timeout) is not int:
        raise TypeError("Polling timeout must be an integer.")
    if timeout <= 0:
        raise ValueError("Polling timeout must be positive.")


async def start_polling(
    bot: Bot, router: Router, *, offset_store: OffsetStore | None = None,
    timeout: int = 20, on_error: PollingErrorHandler | None = None,
) -> None:
    """Poll without managing the caller's HTTP client."""
    _validate_polling_timeout(timeout)
    with bot._polling_lease():
        await _poll_loop(bot, router, offset_store=offset_store, timeout=timeout, on_error=on_error)


async def _managed_polling(
    bot: Bot, router: Router, *, offset_store: OffsetStore | None = None,
    timeout: int = 20, on_error: PollingErrorHandler | None = None,
) -> None:
    # A rejected start must not enter/exit the active caller's bot context.
    _validate_polling_timeout(timeout)
    with bot._polling_lease():
        async with bot:
            await _poll_loop(bot, router, offset_store=offset_store, timeout=timeout, on_error=on_error)


async def _poll_loop(
    bot: Bot, router: Router, *, offset_store: OffsetStore | None = None,
    timeout: int = 20, on_error: PollingErrorHandler | None = None,
) -> None:
    if _webhook_info(await bot.call("getWebhookInfo")).is_active:
        raise RuntimeError("Disable the active webhook before starting polling.")

    username = (await bot.get_me()).get("username")
    offset = await offset_store.load() if offset_store is not None else None
    if offset is not None:
        offset = _check_next_offset(offset)
    # A coincidentally named advance() in a legacy store is not an opt-in.
    persist = _polling_writer(offset_store) if offset_store is not None else None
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
        for update in sorted(_validated_update_batch(updates), key=lambda item: item["update_id"]):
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
            if persist is not None:
                await persist(offset)


def _require_no_running_loop(entrypoint: str, alternative: str) -> None:
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return
    raise RuntimeError(f"{entrypoint} cannot run inside an active event loop; use {alternative} instead.")


def run_polling(
    bot: Bot, router: Router, *, offset_store: OffsetStore | None = None,
    timeout: int = 20, on_error: PollingErrorHandler | None = None,
) -> None:
    _require_no_running_loop("run_polling()", "await start_polling(...) with a caller-managed Bot")
    asyncio.run(_managed_polling(bot, router, offset_store=offset_store, timeout=timeout, on_error=on_error))
