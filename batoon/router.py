import asyncio
from copy import deepcopy
import functools
from collections.abc import Awaitable, Callable, Iterable, Iterator
from contextlib import AbstractContextManager
from dataclasses import dataclass, field
from enum import Enum
from functools import partial
from inspect import CO_ASYNC_GENERATOR, CO_GENERATOR, CO_ITERABLE_COROUTINE, CO_VARARGS, CO_VARKEYWORDS, getattr_static
from threading import Lock, RLock
from types import FunctionType, MethodType
from typing import Any, Literal, Protocol, TypedDict, TypeVar, cast, overload

from . import filters as _filters
from .client import (APIError, Bot, NetworkError, ResponseError, _add_cleanup_note,
                     _MAX_UPDATE_BATCH, _NATIVE_BOT_CALL, _NATIVE_BOT_GET_ME, _NATIVE_BOT_REQUEST,
                     _check_update_batch_size,
                     _validated_update_batch, _webhook_info, _webhook_platform, _telegram_allowed_updates)
from .filters import MessageFilter, _command_target_parts, _is_bare_username, _is_local_command_token
from .keyboard import InlineButton, InlineKeyboard, InlineRow, _check_callback_data
from .inline_keyboard_snapshot import _TextParser, _MAX_ROWS, _MAX_BUTTONS
from .models import (BotCommand, CallbackQuery, Chat, Message, PreCheckoutQuery, Update, _has_mixed_update_types,
                     _raw_event_problem, _raw_update_problem, _valid_typed_callback, _valid_typed_message, _valid_update_id,
                     _valid_wire_identifier)
from .offset_store import AdvancingOffsetStore, SQLiteOffsetStore, _check_next_offset, _check_sqlite_offset
from .project_stores import ProjectStores
from .route_manifest import CallbackLane, CallbackRouteExplanation, CommandRoute, CommandRouteExplanation, KeyboardRouteIssue, KeyboardRouteReport, MessageLane, RouteManifest, RouteSummary, _KeyboardIssueReason
from .sqlite_state import SQLiteStateStore
from .state import MemoryStateStore
from .webhook_receipts import SQLiteWebhookReceiptStore

MessageHandler = Callable[[Message], Awaitable[None]]
CallbackHandler = Callable[[CallbackQuery], Awaitable[None]]
CallbackGroupHandler = Callable[[CallbackQuery, str], Awaitable[None]]
PreCheckoutHandler = Callable[[PreCheckoutQuery], Awaitable[None]]
UnknownUpdateHandler = Callable[[Update], Awaitable[None]]
PollingErrorHandler = Callable[[int, Exception], Awaitable[None]]
_FilterRegistration = tuple[MessageFilter, MessageHandler]


class _NativeFilterLane:
    """Private ordered registry with one reusable immutable traversal snapshot.

    Composition (not list inheritance) prevents bypassing invalidation through
    list.append/listslice. Internal append/extend and read access are supported;
    public route registration remains the only supported configuration API.
    No iterator, predicate or adapter executes under this container's lock.
    """
    __slots__ = ("__items", "__snapshot", "__lock")

    def __init__(self) -> None:
        self.__items: list[_FilterRegistration] = []
        self.__snapshot: tuple[_FilterRegistration, ...] | None = ()
        self.__lock = Lock()

    def append(self, registration: _FilterRegistration) -> None:
        with self.__lock:
            self.__snapshot = None
            self.__items.append(registration)

    def extend(self, registrations: Iterable[_FilterRegistration]) -> None:
        # Adapter iterators are always outside the lock. The private exact
        # list subsequently extends from a plain immutable tuple only.
        captured = tuple(registrations)
        if captured:
            with self.__lock:
                self.__snapshot = None
                self.__items.extend(captured)

    def snapshot(self) -> tuple[_FilterRegistration, ...]:
        snapshot = self.__snapshot
        if snapshot is not None:
            return snapshot
        with self.__lock:
            snapshot = self.__snapshot
            if snapshot is None:
                snapshot = tuple(self.__items)
                self.__snapshot = snapshot
            return snapshot

    def __copy__(self) -> "_NativeFilterLane":
        result = _NativeFilterLane()
        result.extend(self.snapshot())
        return result

    def __deepcopy__(self, memo: dict[int, Any]) -> "_NativeFilterLane":
        result = _NativeFilterLane()
        memo[id(self)] = result
        # The snapshot's handlers may run arbitrary copy hooks. Copy them
        # after releasing the registry lock and memoize before traversal.
        result.extend(deepcopy(self.snapshot(), memo))
        return result

    def __getstate__(self) -> tuple[_FilterRegistration, ...]:
        # Pickle traverses only the detached registrations, never the lock.
        return self.snapshot()

    def __setstate__(self, state: object) -> None:
        if type(state) is not tuple:
            raise TypeError("Invalid native filter lane state.")
        if hasattr(self, "_NativeFilterLane__lock"):
            raise TypeError("Native filter lane is already initialized.")
        captured = cast(tuple[_FilterRegistration, ...], state)
        self.__items = list(captured)
        self.__snapshot = captured
        self.__lock = Lock()

    def __len__(self) -> int:
        return len(self.__items)

    def __iter__(self) -> Iterator[_FilterRegistration]:
        return iter(self.snapshot())

    @overload
    def __getitem__(self, index: int) -> _FilterRegistration: ...

    @overload
    def __getitem__(self, index: slice) -> tuple[_FilterRegistration, ...]: ...

    def __getitem__(self, index: int | slice) -> _FilterRegistration | tuple[_FilterRegistration, ...]:
        return self.snapshot()[index]


_FilterLane = _NativeFilterLane | list[_FilterRegistration] | tuple[_FilterRegistration, ...]
# Only explicit private tuple replacements use this writer lock fallback. The
# default native registry has its own container lock, not a global read lock.
_FILTER_LANE_WRITES = RLock()

_MessageHandlerT = TypeVar("_MessageHandlerT", bound=MessageHandler)
_CallbackGroupHandlerT = TypeVar("_CallbackGroupHandlerT", bound=CallbackGroupHandler)
_CallbackHandlerT = TypeVar("_CallbackHandlerT", bound=CallbackHandler)
_PreCheckoutHandlerT = TypeVar("_PreCheckoutHandlerT", bound=PreCheckoutHandler)
_UnknownUpdateHandlerT = TypeVar("_UnknownUpdateHandlerT", bound=UnknownUpdateHandler)
_MAX_RATE_LIMIT_WAIT = 60
_MAX_POLL_RETRIES = 3
_PARTIAL_PLACEHOLDER = getattr(functools, "Placeholder", None)
_MESSAGE_FILTER_FACTORIES = (
    MessageFilter, _filters.Regex, _filters.all_of, _filters.any_of, _filters.chat_id, _filters.chat_ids, _filters.message_ids,
    _filters.chat_threads, _filters.chat_type, _filters.emoji, _filters.entity, _filters.forwarded_from,
    _filters.caption_command, _filters.command_for, _filters.media_group_id, _filters.media_types,
    _filters.joined_member_ids, _filters.left_member_ids,
    _filters.regex, _filters.reply_to, _filters.reply_to_id, _filters.reply_to_current_sender, _filters.reply_quote,
    _filters.sender_chat_id, _filters.sender_chat_ids,
    _filters.sender_chat_type, _filters.sender_id,
    _filters.sender_ids, _filters.sender_is_bot, _filters.sender_language, _filters.sender_username, _filters.thread_id, _filters.text, _filters.caption,
    _filters.text_or_caption, _filters.persian_text, _filters.persian_caption, _filters.web_app_data,
    _filters.photo, _filters.video, _filters.animation, _filters.audio,
    _filters.voice, _filters.document, _filters.sticker,
)


class _OmittedHandler(Enum):
    VALUE = 0


class _MessageDecorator(Protocol):
    def __call__(self, handler: _MessageHandlerT, /) -> _MessageHandlerT: ...


class _CallbackDecorator(Protocol):
    def __call__(self, handler: _CallbackHandlerT, /) -> _CallbackHandlerT: ...


class _PreCheckoutDecorator(Protocol):
    def __call__(self, handler: _PreCheckoutHandlerT, /) -> _PreCheckoutHandlerT: ...


class _UnknownUpdateDecorator(Protocol):
    def __call__(self, handler: _UnknownUpdateHandlerT, /) -> _UnknownUpdateHandlerT: ...


class OffsetStore(Protocol):
    async def load(self) -> int | None: ...

    async def save(self, offset: int) -> None: ...


def _is_message_filter_factory(handler: object) -> bool:
    target = handler
    # A plain partial still calls the same factory; user-defined wrappers/subclasses may do other work.
    while type(target) is partial:
        target = target.func
    return any(target is factory for factory in _MESSAGE_FILTER_FACTORIES)


def _require_message_handler(handler: object, decorator: str) -> None:
    if _is_message_filter_factory(handler):
        raise TypeError(
            f"{decorator} received an uncalled filter factory. "
            "Call it first, for example filters.chat_type('private')."
        )
    if not callable(handler):
        raise TypeError(f"{decorator} expects a callable message handler.")
    _require_awaitable_signature(handler, f"{decorator} handler", ("message",))


def _native_handler_name(handler: object) -> str | None:
    # An arbitrary callable can expose descriptors or a hostile __getattribute__.
    # Only native methods and functions have predictable name access.
    if type(handler) is MethodType:
        handler = handler.__func__
    if type(handler) is not FunctionType:
        return None
    name = handler.__name__
    if type(name) is not str or len(name) > 128 or not name.isidentifier():
        return None
    return name


def _require_callback_handler(handler: object, decorator: str, *, grouped: bool = False) -> None:
    if _is_message_filter_factory(handler) or (isinstance(handler, MessageFilter) and not callable(handler)):
        raise TypeError(f"{decorator} does not accept message filters. Register an async callback handler instead.")
    if not callable(handler):
        raise TypeError(f"{decorator} expects an async handler.")
    _require_awaitable_signature(
        handler, f"{decorator} handler", ("callback", "value") if grouped else ("callback",),
    )


def _require_awaitable_signature(
    handler: object, label: str, arguments: tuple[str, ...], *, keywords: tuple[str, ...] = (),
) -> None:
    # Exact partials prepend positional arguments and merge keyword names.
    # Do not infer the binding of subclasses, unusual keys, or placeholders.
    positional = len(arguments)
    supplied_keywords = set(keywords)
    binding_known = True
    function: object = handler
    while type(function) is partial:
        bound_keywords = function.keywords
        if binding_known:
            has_placeholders = _PARTIAL_PLACEHOLDER is not None and any(
                value is _PARTIAL_PLACEHOLDER for value in function.args
            )
            binding_known = not has_placeholders and all(type(name) is str for name in bound_keywords)
            if binding_known:
                positional += len(function.args)
                supplied_keywords.update(bound_keywords)
        function = function.func
    if type(function) is MethodType:
        function = function.__func__
        positional += 1
    elif type(function) is not FunctionType and not issubclass(type(function), type):
        # A regular Python __call__ on a callable instance has a known binding.
        # Do not resolve descriptors, instance attributes, or user __signature__.
        call_method = getattr_static(type(function), "__call__", None)
        if type(call_method) is FunctionType:
            function = call_method
            positional += 1
    if type(function) is not FunctionType:
        return
    code = function.__code__
    if code.co_flags & CO_ASYNC_GENERATOR:
        raise TypeError(f"{label} must be awaitable, not an async generator. Use return instead of yield.")
    # Unlike a generator-based coroutine, a plain generator cannot be awaited.
    if code.co_flags & CO_GENERATOR and not (code.co_flags & CO_ITERABLE_COROUTINE):
        raise TypeError(f"{label} must be awaitable, not a generator. Use return instead of yield.")
    if not binding_known:
        return
    defaults = function.__defaults__
    required = code.co_argcount - (tuple.__len__(defaults) if defaults is not None else 0)
    keyword_defaults = function.__kwdefaults__
    positional_only = code.co_posonlyargcount
    positional_names = code.co_varnames[positional_only:code.co_argcount]
    bound_positionally = code.co_varnames[positional_only:min(positional, code.co_argcount)]
    keyword_only = code.co_varnames[code.co_argcount:code.co_argcount + code.co_kwonlyargcount]
    keyword_bound = supplied_keywords.intersection((*positional_names, *keyword_only))
    if (positional < min(required, positional_only)
            or (positional > code.co_argcount and not (code.co_flags & CO_VARARGS))
            or not supplied_keywords.isdisjoint(bound_positionally)
            or (len(keyword_bound) != len(supplied_keywords) and not (code.co_flags & CO_VARKEYWORDS))
            or any(name not in keyword_bound for name in code.co_varnames[positional:required])
            or any(name not in keyword_bound
                   and (keyword_defaults is None or not dict.__contains__(keyword_defaults, name))
                   for name in keyword_only)):
        expected = ", ".join((*arguments, *(f"{name}=..." for name in keywords)))
        raise TypeError(f"{label} must accept ({expected}) without other required arguments.")


@dataclass(frozen=True, slots=True)
class MessageRoute:
    """The selected message route, without a handler, predicate, or message payload."""

    kind: Literal["command", "filtered", "fallback"]
    command: CommandRoute | None = field(default=None, repr=False)
    filter_position: int | None = None


@dataclass(frozen=True, slots=True)
class MessageRouteExplanation:
    """One local routing preview, without message text, predicate or handler objects."""

    reason: Literal["command", "filtered", "fallback", "unhandled"]
    route: MessageRoute | None = field(repr=False)
    edited: bool = False
    handler_name: str | None = field(default=None, repr=False)


@dataclass(frozen=True, slots=True)
class RouterIncludeConflict:
    """One reason an include would fail; callback keys and groups are never exposed."""

    kind: Literal[
        "self", "source", "command", "callback", "callback_group",
        "on_pre_checkout_query", "on_message", "on_edited_message", "on_callback", "on_unknown_update",
    ]
    count: int = 1
    command_names: tuple[str, ...] | None = field(default=None, repr=False)


@dataclass(frozen=True, slots=True)
class RouterCompositionConflict:
    """One pair of conflicting input sections, with 1-based positions."""

    left_section: int
    right_section: int
    conflict: RouterIncludeConflict


def _include_error_message(conflict: RouterIncludeConflict) -> str:
    kind = conflict.kind
    if kind == "self":
        return "A Router cannot include itself."
    if kind == "source":
        return "A Router source can appear only once in a composition."
    if kind == "command":
        names = ", ".join(repr(name) for name in (conflict.command_names or ()))
        return f"Duplicate command or alias: {names}."
    if kind == "callback":
        return f"Duplicate callback data ({conflict.count} conflicting keys)."
    if kind == "callback_group":
        return f"Duplicate callback group ({conflict.count} conflicting namespaces)."
    if kind == "on_pre_checkout_query":
        return "Duplicate on_pre_checkout_query handler."
    if kind == "on_unknown_update":
        return "Duplicate on_unknown_update handler."
    return f"Duplicate {kind} fallback."


def _polling_writer(store: OffsetStore) -> Callable[[int], Awaitable[None]]:
    method = "save"
    if isinstance(store, AdvancingOffsetStore):
        cls = type(store)
        # Honor legacy save() hooks on either the class or this particular store
        # unless the caller also provided a custom advance(). Inspect without
        # invoking a descriptor for the method that will not be used.
        if not (issubclass(cls, SQLiteOffsetStore)
                and getattr_static(store, "save", None) is not SQLiteOffsetStore.save
                and getattr_static(store, "advance", None) is SQLiteOffsetStore.advance):
            method = "advance"
    persist = getattr(store, method, None)
    if not callable(persist):
        raise TypeError(f"Polling offset store must provide a callable {method}() method.")
    _require_awaitable_signature(persist, f"Polling offset store {method}()", ("next_offset",))
    return persist


_PollingStoreMethods = tuple[Callable[[], Awaitable[int | None]], Callable[[int], Awaitable[None]]]


class _PollingStoreOptions(TypedDict, total=False):
    store_methods: _PollingStoreMethods


def _polling_store_options(store: OffsetStore | None) -> _PollingStoreOptions:
    if store is None:
        return {}
    # Only the built-in components are identifiable by role. A structural
    # adapter or subclass may deliberately implement more than one protocol.
    component: object = store
    if type(component) in (ProjectStores, SQLiteStateStore, MemoryStateStore, SQLiteWebhookReceiptStore):
        raise TypeError("Polling offset_store expects stores.offsets, not the bundle, chat state, or receipts.")
    if component is SQLiteOffsetStore:
        raise TypeError("Polling offset_store expects a SQLiteOffsetStore instance, not the class.")
    load = getattr(store, "load", None)
    if not callable(load):
        raise TypeError("Polling offset store must provide a callable load() method.")
    _require_awaitable_signature(load, "Polling offset store load()", ())
    # Bind the selected writer once before entering the managed client. An
    # invalid writer must not fail only after an update has been handled.
    return {"store_methods": (load, _polling_writer(store))}


def _polling_username(identity: object) -> str | None:
    if not isinstance(identity, dict):
        raise ResponseError("Polling requires getMe to return a bot identity object.")
    missing = object()
    bot_id = dict.get(identity, "id", missing)
    if bot_id is not missing and (type(bot_id) is not int or bot_id <= 0):
        raise ResponseError("Polling requires a positive integer getMe.id when present.")
    bot_flag = dict.get(identity, "is_bot", missing)
    if bot_flag is not missing and bot_flag is not True:
        raise ResponseError("Polling requires getMe.is_bot to be true when present.")
    username = dict.get(identity, "username")
    if username is None:
        return None
    if not _is_bare_username(username):
        raise ResponseError("Polling requires getMe.username to be a bare username when present.")
    return username


def _require_message_shape(message: Message, *, operation: Literal["dispatch", "preview"]) -> None:
    if not isinstance(message.chat, Chat) or type(message.chat.id) is not int:
        raise ValueError(f"Cannot {operation} a message with an invalid chat identifier.")
    if not _valid_typed_message(message):
        raise ValueError(f"Cannot {operation} an invalid message.")


def _targeted_command_key(message: Message, username: str | None) -> str | None:
    parts = _command_target_parts(message)
    if parts is None:
        return None
    name, target = parts
    if target is not None and not (_is_bare_username(username) and target.casefold() == username.casefold()):
        return None
    return name.casefold()


def _command_registration_key(value: object, label: str) -> str:
    if type(value) is not str or not value:
        raise ValueError(f"{label} must be a nonempty string.")
    if not _is_local_command_token(value):
        raise ValueError(f"{label} must be valid Unicode with no whitespace or '@'.")
    return value.casefold()


class Router:
    """Ordered command, message and callback registration.

    Configure filters with on_message/on_edited_message and include_router.
    Native filtered lanes keep private registries with immutable traversal
    snapshots, not public lists. Configure through registration APIs.
    Router subclasses retain the legacy list-backed lane behavior.
    """

    def __init__(self) -> None:
        self._commands: dict[str, tuple[MessageHandler, MessageFilter | None]] = {}
        self._command_alias_of: dict[str, str] = {}
        self._command_exact_texts: dict[str, frozenset[str]] = {}
        self._command_descriptions: dict[str, str] = {}
        self._message: MessageHandler | None = None
        self._filtered_messages: _FilterLane = _NativeFilterLane() if type(self) is Router else []
        self._edited_message: MessageHandler | None = None
        self._filtered_edited_messages: _FilterLane = _NativeFilterLane() if type(self) is Router else []
        self._pre_checkout: PreCheckoutHandler | None = None
        self._unknown_update: UnknownUpdateHandler | None = None
        self._callback: CallbackHandler | None = None
        self._callbacks_by_data: dict[str, CallbackHandler] = {}
        self._callback_groups: dict[str, CallbackGroupHandler] = {}
        self._router_sources = {object()}

    def _append_filter_lane(self, registration: _FilterRegistration, *, edited: bool) -> None:
        lane = self._filtered_edited_messages if edited else self._filtered_messages
        if type(self) is Router and type(lane) is _NativeFilterLane:
            lane.append(registration)
            return
        if type(self) is Router and type(lane) is tuple:
            with _FILTER_LANE_WRITES:
                lane = self._filtered_edited_messages if edited else self._filtered_messages
                if type(lane) is tuple:
                    updated = lane + (registration,)
                    if edited:
                        self._filtered_edited_messages = updated
                    else:
                        self._filtered_messages = updated
                    return
        # A legacy list adapter may invoke other registrations or wait for
        # another thread. Never execute adapter-controlled append under lock.
        cast(list[_FilterRegistration], lane).append(registration)

    def _extend_filter_lane(self, entries: Iterable[_FilterRegistration], *, edited: bool) -> None:
        lane = self._filtered_edited_messages if edited else self._filtered_messages
        if type(self) is Router and type(lane) in (_NativeFilterLane, tuple):
            # Source iteration may replace a private target lane or register
            # other routers from another thread. Consume it outside all locks.
            snapshot = tuple(entries)
            lane = self._filtered_edited_messages if edited else self._filtered_messages
            if type(lane) is _NativeFilterLane:
                lane.extend(snapshot)
                return
            if type(lane) is tuple:
                with _FILTER_LANE_WRITES:
                    lane = self._filtered_edited_messages if edited else self._filtered_messages
                    if type(lane) is tuple:
                        updated = lane + snapshot
                        if edited:
                            self._filtered_edited_messages = updated
                        else:
                            self._filtered_messages = updated
                        return
                if type(lane) is _NativeFilterLane:
                    lane.extend(snapshot)
                    return
            # A private replacement with a legacy list keeps its identity.
            cast(list[_FilterRegistration], lane).extend(snapshot)
            return
        cast(list[_FilterRegistration], lane).extend(entries)

    @staticmethod
    def compose(*sections: "Router") -> "Router":
        """Return a fresh ordered router; conflicts never modify the input sections."""
        combined = Router()
        for section in sections:
            combined.include_router(section)
        return combined

    @staticmethod
    def check_composition(
        *sections: "Router", include_command_names: bool = False,
    ) -> tuple[RouterCompositionConflict, ...]:
        """Preview every pairwise conflict between up to 32 configured routers.

        Validate the complete input first, then report conflicts in increasing
        1-based section-pair order and the same order within a pair as
        include_conflicts(). Passing the very same Router in two positions
        reports a self conflict for that pair. Distinct routers sharing
        nested sources report the existing source conflict and any other
        collisions. An empty or conflict-free composition returns ().

        Only counts and section indices are reported by default; optionally
        include sorted conflicting command names exactly as include_conflicts()
        does. Callback data and group names are never exposed. The number of
        pairs is bounded (at most 496); command-name details, if requested,
        reflect the existing configured sets. No copying, mutation, handler
        or filter invocation, dispatch, authorization or I/O occurs. This
        previews the present configuration, not future modifications.
        """
        if type(include_command_names) is not bool:
            raise TypeError("include_command_names must be a boolean.")
        if len(sections) > 32:
            raise ValueError("Router composition check accepts at most 32 sections.")
        if any(not isinstance(section, Router) for section in sections):
            raise TypeError("Router composition check expects Router sections.")
        conflicts: list[RouterCompositionConflict] = []
        for left_index, left in enumerate(sections, 1):
            for right_index in range(left_index + 1, len(sections) + 1):
                right = sections[right_index - 1]
                conflicts.extend(
                    RouterCompositionConflict(left_index, right_index, conflict)
                    for conflict in Router._iter_include_conflicts(
                        left, right, include_command_names=include_command_names,
                    )
                )
        return tuple(conflicts)

    def include_conflicts(
        self, other: "Router", *, include_command_names: bool = False,
    ) -> tuple[RouterIncludeConflict, ...]:
        """Preview current composition conflicts without copying or invoking anything."""
        if not isinstance(other, Router):
            raise TypeError("include_conflicts expects a Router.")
        if type(include_command_names) is not bool:
            raise TypeError("include_command_names must be a boolean.")
        return tuple(self._iter_include_conflicts(other, include_command_names=include_command_names))

    def _iter_include_conflicts(
        self, other: "Router", *, include_command_names: bool,
    ) -> Iterator[RouterIncludeConflict]:
        if other is self:
            yield RouterIncludeConflict("self")
            return
        shared_sources = self._router_sources & other._router_sources
        if shared_sources:
            yield RouterIncludeConflict("source", len(shared_sources))

        command_keys = self._commands.keys() & other._commands.keys()
        if command_keys:
            names = tuple(sorted(command_keys)) if include_command_names else None
            yield RouterIncludeConflict("command", len(command_keys), command_names=names)
        callback_keys = self._callbacks_by_data.keys() & other._callbacks_by_data.keys()
        if callback_keys:
            yield RouterIncludeConflict("callback", len(callback_keys))
        groups = self._callback_groups.keys() & other._callback_groups.keys()
        if groups:
            yield RouterIncludeConflict("callback_group", len(groups))
        if self._pre_checkout is not None and other._pre_checkout is not None:
            yield RouterIncludeConflict("on_pre_checkout_query")
        if self._message is not None and other._message is not None:
            yield RouterIncludeConflict("on_message")
        if self._edited_message is not None and other._edited_message is not None:
            yield RouterIncludeConflict("on_edited_message")
        if self._callback is not None and other._callback is not None:
            yield RouterIncludeConflict("on_callback")
        if getattr(self, "_unknown_update", None) is not None and getattr(other, "_unknown_update", None) is not None:
            yield RouterIncludeConflict("on_unknown_update")

    def include_router(self, other: "Router") -> None:
        """Copy a configured Router's registrations, rejecting conflicts before changing this Router."""
        if not isinstance(other, Router):
            raise TypeError("include_router expects a Router.")
        conflict = next(self._iter_include_conflicts(other, include_command_names=True), None)
        if conflict is not None:
            raise ValueError(_include_error_message(conflict))

        self._commands.update(other._commands)
        self._command_alias_of.update(other._command_alias_of)
        self._command_exact_texts.update(other._command_exact_texts)
        self._command_descriptions.update(other._command_descriptions)
        self._callbacks_by_data.update(other._callbacks_by_data)
        self._callback_groups.update(other._callback_groups)
        self._extend_filter_lane(other._filtered_messages, edited=False)
        self._extend_filter_lane(other._filtered_edited_messages, edited=True)
        if other._message is not None:
            self._message = other._message
        if other._edited_message is not None:
            self._edited_message = other._edited_message
        if other._callback is not None:
            self._callback = other._callback
        if other._pre_checkout is not None:
            self._pre_checkout = other._pre_checkout
        if (unknown_handler := getattr(other, "_unknown_update", None)) is not None:
            self._unknown_update = unknown_handler
        self._router_sources.update(other._router_sources)

    def route_summary(self) -> RouteSummary:
        """Return route counts and composition size without building or exposing name lists."""
        return RouteSummary(
            included_routers=len(self._router_sources) - 1,
            command_keys=len(self._commands),
            command_aliases=len(self._command_alias_of),
            message_filters=len(self._filtered_messages),
            edited_message_filters=len(self._filtered_edited_messages),
            callback_keys=len(self._callbacks_by_data),
            callback_groups=len(self._callback_groups),
            message_fallback=self._message is not None,
            edited_message_fallback=self._edited_message is not None,
            callback_fallback=self._callback is not None,
            pre_checkout_handler=self._pre_checkout is not None,
            unknown_update_handler=getattr(self, "_unknown_update", None) is not None,
        )

    def describe_routes(self, *, include_callback_data: bool = False) -> RouteManifest:
        """Describe the configured routes without invoking handlers or filters."""
        if type(include_callback_data) is not bool:
            raise TypeError("include_callback_data must be a boolean.")
        return RouteManifest(
            commands=tuple(
                CommandRoute(name, self._command_alias_of.get(name), condition is not None, exact=name in self._command_exact_texts)
                for name, (_, condition) in self._commands.items()
            ),
            messages=MessageLane(
                tuple(range(1, len(self._filtered_messages) + 1)), self._message is not None,
            ),
            edited_messages=MessageLane(
                tuple(range(1, len(self._filtered_edited_messages) + 1)), self._edited_message is not None,
            ),
            pre_checkout_registered=self._pre_checkout is not None,
            unknown_update_registered=getattr(self, "_unknown_update", None) is not None,
            callbacks=CallbackLane(
                len(self._callbacks_by_data), self._callback is not None,
                tuple(self._callbacks_by_data) if include_callback_data else None,
                group_count=len(self._callback_groups),
            ),
        )

    def command_menu(self) -> list[BotCommand]:
        """Preview opt-in primary commands locally; never publish or evaluate route filters."""
        return [
            BotCommand(name, self._command_descriptions[name])
            for name in self._commands if name in self._command_descriptions
        ]

    def command_route_for(self, message: Message, *, username: str | None = None) -> CommandRoute | None:
        """Describe the command candidate by text alone, without checking authorization or running a handler."""
        if not isinstance(message, Message):
            raise TypeError("command_route_for expects a Message.")
        _require_message_shape(message, operation="preview")
        key = _targeted_command_key(message, username)
        if key is None:
            return None
        registration = self._commands.get(key)
        if registration is None or not self._exact_command_matches(key, message):
            return None
        return CommandRoute(key, self._command_alias_of.get(key), registration[1] is not None,
                            exact=key in self._command_exact_texts)

    def _exact_command_matches(self, key: str, message: Message) -> bool:
        literals = self._command_exact_texts.get(key)
        return literals is None or (type(message.text) is str and message.text in literals)

    def explain_command_route(
        self, message: Message, *, username: str | None = None, edited: bool = False,
        include_handler_name: bool = False,
    ) -> CommandRouteExplanation:
        """Explain command targeting and configured fallback without running predicates.

        The username is the caller's known bare bot username, not inferred from
        the message. An invalid or absent username is unknown for addressed
        commands; a different valid username is a mismatch. Neither prevents
        ordinary message filters from handling the text.

        With include_handler_name=True, expose only a native function or
        bound method name for a registered command candidate, not an eventual
        handler after filter evaluation. Custom routers retain the old default
        behavior, but native-only name inspection does not interpret overrides.
        """
        if type(include_handler_name) is not bool:
            raise TypeError("include_handler_name must be a boolean.")
        if include_handler_name and type(self) is not Router:
            raise TypeError("Command handler name inspection requires a native Router.")
        if not isinstance(message, Message):
            raise TypeError("explain_command_route expects a Message.")
        if type(edited) is not bool:
            raise TypeError("edited must be a boolean.")
        _require_message_shape(message, operation="preview")

        filters, fallback = ((self._filtered_edited_messages, self._edited_message) if edited else
                             (self._filtered_messages, self._message))
        count, has_fallback = len(filters), fallback is not None
        if edited:
            return CommandRouteExplanation("edited_message", message_filter_count=count,
                                           has_message_fallback=has_fallback)

        # Match dispatch's exact command parser and casefold comparison; do
        # not use the narrower stock is_command filter as a routing proxy.
        parts = _command_target_parts(message)
        reason: Literal[
            "not_command", "malformed_command", "target_unknown", "target_mismatch",
            "unregistered", "exact_mismatch", "registered",
        ]
        command = None
        handler_name = None
        if parts is None:
            reason = ("malformed_command" if isinstance(message.text, str) and message.text.startswith("/")
                      else "not_command")
        else:
            name, target = parts
            if target is not None and not _is_bare_username(username):
                reason = "target_unknown"
            elif target is not None and isinstance(username, str) and target.casefold() != username.casefold():
                reason = "target_mismatch"
            else:
                key = name.casefold()
                registration = self._commands.get(key)
                if registration is None:
                    reason = "unregistered"
                elif not self._exact_command_matches(key, message):
                    reason = "exact_mismatch"
                else:
                    reason = "registered"
                    command = CommandRoute(key, self._command_alias_of.get(key), registration[1] is not None,
                                           exact=key in self._command_exact_texts)
                    if include_handler_name:
                        handler_name = _native_handler_name(registration[0])
        return CommandRouteExplanation(reason, command, count, has_fallback, handler_name)

    def message_route_for(
        self, message: Message, *, username: str | None = None, edited: bool = False,
    ) -> MessageRoute | None:
        """Preview routing by evaluating configured predicates, but never invoke a handler."""
        if not isinstance(message, Message):
            raise TypeError("message_route_for expects a Message.")
        if type(edited) is not bool:
            raise TypeError("edited must be a boolean.")
        _require_message_shape(message, operation="preview")
        _, route = self._select_message_handler(message, username=username, edited=edited, describe=True)
        return route

    def explain_message_route(
        self, message: Message, *, username: str | None = None, edited: bool = False,
        include_handler_name: bool = False,
    ) -> MessageRouteExplanation:
        """Explain one selection using the same single predicate pass as dispatch.

        Predicates execute (including custom predicate side effects), but no
        handler executes. This is a preview, not authorization or a dispatch
        receipt. A native function/method name is exposed only when requested.
        """
        if type(include_handler_name) is not bool:
            raise TypeError("include_handler_name must be a boolean.")
        if (type(self) is not Router
                or getattr_static(type(self), "__getattribute__", None) is not object.__getattribute__
                or getattr_static(self, "_select_message_handler", None) is not _NATIVE_MESSAGE_SELECTOR
                or getattr_static(self, "dispatch", None) is not _NATIVE_ROUTER_DISPATCH):
            raise TypeError("Message route explanation requires a native Router and dispatch.")
        if not isinstance(message, Message):
            raise TypeError("explain_message_route expects a Message.")
        if type(edited) is not bool:
            raise TypeError("edited must be a boolean.")
        _require_message_shape(message, operation="preview")
        handler, route = _NATIVE_MESSAGE_SELECTOR(
            self, message, username=username, edited=edited, describe=True,
        )
        if route is None:
            return MessageRouteExplanation("unhandled", None, edited)
        return MessageRouteExplanation(
            route.kind, route, edited,
            _native_handler_name(handler) if include_handler_name else None,
        )

    def _select_message_handler(
        self, message: Message, *, username: str | None = None, edited: bool = False,
        describe: bool = False,
    ) -> tuple[MessageHandler | None, MessageRoute | None]:
        if not edited:
            key = _targeted_command_key(message, username)
            if key is not None:
                registration = self._commands.get(key)
                if registration is not None and self._exact_command_matches(key, message):
                    handler, condition = registration
                    exact = key in self._command_exact_texts
                    # A user predicate can mutate registrations; describe the candidate being tested.
                    alias = self._command_alias_of.get(key) if describe else None
                    if (condition is None or _filters._matches_sync(condition, message)) and handler is not None:
                        if not describe:
                            return handler, None
                        return handler, MessageRoute("command", command=CommandRoute(key, alias, condition is not None, exact=exact))

        # Snapshot the lane and fallback after command fallthrough, before
        # invoking its predicates. A predicate can synchronously register more
        # routes; those apply to subsequent traversals, not this event's scan.
        # Native lanes lazily reuse one exact tuple until the next mutation;
        # private legacy list lanes still receive their per-traversal copy.
        filters, fallback = ((self._filtered_edited_messages, self._edited_message) if edited else
                             (self._filtered_messages, self._message))
        snapshot = filters.snapshot() if type(filters) is _NativeFilterLane else tuple(filters)
        if not describe:
            for predicate, candidate in snapshot:
                if _filters._matches_sync(predicate, message):
                    return candidate, None
            return fallback, None
        for position, (predicate, candidate) in enumerate(snapshot, 1):
            if _filters._matches_sync(predicate, message):
                matched = MessageRoute("filtered", filter_position=position) if candidate is not None else None
                return candidate, matched
        return fallback, MessageRoute("fallback") if fallback is not None else None

    def command(
        self, name: str, *, aliases: str | Iterable[str] = (), filter: MessageFilter | None = None,
        description: str | None = None, replace_aliases: bool = False, exact: bool = False,
    ) -> Callable[[_MessageHandlerT], _MessageHandlerT]:
        """Register a command, optionally giving it a public-facing menu description.

        By default omitted aliases keep their current registrations. With
        replace_aliases=True, remove only omitted aliases whose current
        recorded owner is this normalized primary command name. Promoted
        primary commands and aliases reassigned to another primary are
        retained unless explicitly requested as a new key. This is logical
        name ownership, not handler or source-router identity; old aliases
        still mapped to the name are included even if its primary key was
        overwritten. Cleanup is local and nonrecursive. Explicit requested
        keys retain the existing registration/overwrite behavior.

        exact=True matches only the complete text "/" + an explicitly
        supplied command or alias spelling, case-sensitively. Arguments,
        whitespace and @username are not permitted. A mismatch falls
        through to ordinary message routes without evaluating this command's
        filter. Normalized name ownership is unchanged; omitted aliases
        retain their existing exact/default behavior unless replaced.
        """
        if type(exact) is not bool:
            raise TypeError("exact must be a boolean.")
        if type(replace_aliases) is not bool:
            raise TypeError("replace_aliases must be a boolean.")

        def register(handler: _MessageHandlerT) -> _MessageHandlerT:
            primary = _command_registration_key(name, "Command name")
            if filter is not None and not _filters._has_message_matcher(filter):
                raise TypeError(
                    "A command filter must provide matches(message). "
                    "Call filter factories first, for example filters.chat_type('private')."
                )
            if description is not None:
                if type(description) is not str:
                    raise TypeError("Command description must be a string or None.")
                if not description.strip():
                    raise ValueError("Command description must not be blank.")
                if any(0xD800 <= ord(char) <= 0xDFFF for char in description):
                    raise ValueError("Command description must contain valid Unicode.")
                if "/" in primary:
                    raise ValueError("A described command must be a bare command name.")
            _require_message_handler(handler, "command")
            alias_names = (aliases,) if isinstance(aliases, str) else aliases
            keys = [primary]
            literals: dict[str, set[str]] = {}
            if exact:
                literals[primary] = {"/" + name}
            for alias in alias_names:
                key = _command_registration_key(alias, "Each command alias")
                keys.append(key)
                if exact:
                    literals.setdefault(key, set()).add("/" + alias)

            # The public menu emits the normalized primary name. Do not
            # advertise a literal command that its own menu cannot trigger.
            if exact and description is not None and "/" + primary not in literals[primary]:
                raise ValueError("A described exact command must include its normalized primary spelling.")

            # Complete existing validation (including the entire alias
            # iterable) before removing any effective registration.
            if replace_aliases:
                requested = set(keys)
                stale = tuple(
                    key for key, owner in self._command_alias_of.items()
                    if owner == primary and key not in requested
                )
                for key in stale:
                    self._commands.pop(key, None)
                    self._command_exact_texts.pop(key, None)
                    self._command_alias_of.pop(key, None)
                    self._command_descriptions.pop(key, None)

            for key in keys:
                self._commands[key] = (handler, filter)
                if exact:
                    self._command_exact_texts[key] = frozenset(literals[key])
                else:
                    self._command_exact_texts.pop(key, None)
                self._command_descriptions.pop(key, None)
                if key == primary:
                    self._command_alias_of.pop(key, None)
                else:
                    self._command_alias_of[key] = primary
            if description is not None:
                self._command_descriptions[primary] = description
            return handler

        return register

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
            def register_default(default_handler: _MessageHandlerT) -> _MessageHandlerT:
                _require_message_handler(default_handler, "on_message")
                self._message = default_handler
                return default_handler

            return register_default
        if isinstance(handler, MessageFilter):
            def register(filtered_handler: _MessageHandlerT) -> _MessageHandlerT:
                _require_message_handler(filtered_handler, "on_message")
                self._append_filter_lane((handler, filtered_handler), edited=False)
                return filtered_handler

            return register
        _require_message_handler(handler, "on_message")
        self._message = handler
        return handler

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
            def register_default(default_handler: _MessageHandlerT) -> _MessageHandlerT:
                _require_message_handler(default_handler, "on_edited_message")
                self._edited_message = default_handler
                return default_handler

            return register_default
        if isinstance(handler, MessageFilter):
            def register(filtered_handler: _MessageHandlerT) -> _MessageHandlerT:
                _require_message_handler(filtered_handler, "on_edited_message")
                self._append_filter_lane((handler, filtered_handler), edited=True)
                return filtered_handler

            return register
        _require_message_handler(handler, "on_edited_message")
        self._edited_message = handler
        return handler

    @overload
    def on_pre_checkout_query(self) -> _PreCheckoutDecorator: ...

    @overload
    def on_pre_checkout_query(self, handler: _PreCheckoutHandlerT) -> _PreCheckoutHandlerT: ...

    def on_pre_checkout_query(
        self, handler: PreCheckoutHandler | Literal[_OmittedHandler.VALUE] = _OmittedHandler.VALUE,
    ) -> PreCheckoutHandler | _PreCheckoutDecorator:
        """Register the single pre-checkout handler. Registration does not answer payments."""
        def register(pre_checkout_handler: _PreCheckoutHandlerT) -> _PreCheckoutHandlerT:
            if not callable(pre_checkout_handler):
                raise TypeError("on_pre_checkout_query expects an async handler.")
            if self._pre_checkout is not None:
                raise ValueError("Duplicate on_pre_checkout_query handler.")
            if _is_message_filter_factory(pre_checkout_handler):
                raise TypeError("on_pre_checkout_query does not accept message filters. Register an async pre-checkout handler instead.")
            _require_awaitable_signature(pre_checkout_handler, "on_pre_checkout_query handler", ("query",))
            self._pre_checkout = pre_checkout_handler
            return pre_checkout_handler

        if handler is _OmittedHandler.VALUE:
            return register
        return register(handler)

    @overload
    def on_unknown_update(self) -> _UnknownUpdateDecorator: ...

    @overload
    def on_unknown_update(self, handler: _UnknownUpdateHandlerT) -> _UnknownUpdateHandlerT: ...

    def on_unknown_update(
        self, handler: UnknownUpdateHandler | Literal[_OmittedHandler.VALUE] = _OmittedHandler.VALUE,
    ) -> UnknownUpdateHandler | _UnknownUpdateDecorator:
        """Register one opt-in handler for accepted events with no supported lane.

        A plain decoded payload with a valid update ID and no non-null known
        event is unknown, even if it contains no extra fields. Opaque future
        fields are not evidence of a supported Bale feature, and the unknown
        Update has no bound Bot event model. For manually supplied built-in
        Updates, the raw dictionary must be plain and its update_id, when
        present, must equal the typed ID as an exact integer. The original raw
        fields are untrusted; registration neither authenticates the event nor
        automatically sends replies or logs the payload.
        """
        def register(unknown_handler: _UnknownUpdateHandlerT) -> _UnknownUpdateHandlerT:
            if getattr(self, "_unknown_update", None) is not None:
                raise ValueError("Duplicate on_unknown_update handler.")
            if _is_message_filter_factory(unknown_handler) or isinstance(unknown_handler, MessageFilter):
                raise TypeError("on_unknown_update does not accept message filters. Register an async Update handler instead.")
            if not callable(unknown_handler):
                raise TypeError("on_unknown_update expects an async handler.")
            _require_awaitable_signature(unknown_handler, "on_unknown_update handler", ("update",))
            self._unknown_update = unknown_handler
            return unknown_handler

        if handler is _OmittedHandler.VALUE:
            return register
        return register(handler)

    @overload
    def on_callback(self) -> _CallbackDecorator: ...

    @overload
    def on_callback(self, handler: _CallbackHandlerT) -> _CallbackHandlerT: ...

    def on_callback(
        self, handler: CallbackHandler | Literal[_OmittedHandler.VALUE] = _OmittedHandler.VALUE,
    ) -> CallbackHandler | _CallbackDecorator:
        def register(callback_handler: _CallbackHandlerT) -> _CallbackHandlerT:
            if isinstance(callback_handler, str) and not callable(callback_handler):
                raise TypeError("on_callback expects an async handler. Use callback('key') for an exact key.")
            _require_callback_handler(callback_handler, "on_callback")
            self._callback = callback_handler
            return callback_handler

        if handler is _OmittedHandler.VALUE:
            return register
        return register(handler)

    def callback(self, data: str) -> Callable[[_CallbackHandlerT], _CallbackHandlerT]:
        """Register an exact callback key; the legacy empty string is distinct from None."""
        if not isinstance(data, str):
            raise TypeError("Exact callback data must be a string.")
        key = str.__str__(data)  # Keep string enums usable without hashing a subclass as a route key.
        if key:
            _check_callback_data(key)

        def register(handler: _CallbackHandlerT) -> _CallbackHandlerT:
            _require_callback_handler(handler, "callback")
            self._callbacks_by_data[key] = handler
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
        # A valid group key leaves room for the delimiter and at least one byte of value.
        if len(namespace) > 62:
            raise ValueError("Callback group namespace must fit within 62 UTF-8 bytes.")
        try:
            _check_callback_data(f"{namespace}:x")
        except ValueError:
            raise ValueError("Callback group namespace must be valid UTF-8 text within 62 bytes.") from None

        def register(handler: _CallbackGroupHandlerT) -> _CallbackGroupHandlerT:
            _require_callback_handler(handler, "callback_group", grouped=True)
            self._callback_groups[namespace] = handler
            return handler

        return register

    def _callback_key_and_value(self, data: str | None) -> tuple[str | None, str | None]:
        if not isinstance(data, str):
            return None, None
        data = str.__str__(data)
        if data:
            try:
                _check_callback_data(data)
            except ValueError:
                return None, None
        if data in self._callbacks_by_data:
            return data, None
        if self._callback_groups:
            namespace, separator, value = data.partition(":")
            if separator and value and namespace in self._callback_groups:
                return namespace, value
        return None, None

    def callback_route_for(self, data: str | None) -> Literal["exact", "group", "fallback"] | None:
        """Return the matching route kind without exposing its key, executing it, or sending requests."""
        if data is not None and not isinstance(data, str):
            raise TypeError("callback_route_for expects callback data as a string or None.")
        key, value = self._callback_key_and_value(data)
        if key is not None:
            return "exact" if value is None else "group"
        return "fallback" if self._callback is not None else None

    def explain_callback_route(
        self, data: str | None, *, include_handler_name: bool = False,
    ) -> CallbackRouteExplanation:
        """Inspect native callback priority without executing or logging the handler.

        Opt in to a simple native function or bound method name when available.
        This does not validate an entire update, invoke any handler, verify
        authorization or interpret a custom Router's dispatch behavior.
        """
        if type(self) is not Router:
            raise TypeError("Callback explanations require a native Router.")
        if type(include_handler_name) is not bool:
            raise TypeError("include_handler_name must be a boolean.")
        if data is not None and not isinstance(data, str):
            raise TypeError("explain_callback_route expects callback data as a string or None.")
        fallback_handler = self._callback
        has_fallback = fallback_handler is not None
        fallback: Literal["fallback"] | None = "fallback" if has_fallback else None
        reason, key = _classify_callback_route(self, data)
        if reason == "exact" or reason == "group":
            handler_name = None
            if include_handler_name and key is not None:
                handler = self._callbacks_by_data.get(key) if reason == "exact" else self._callback_groups.get(key)
                handler_name = _native_handler_name(handler)
            return CallbackRouteExplanation._create(reason, reason, has_fallback, handler_name)
        fallback_name = _native_handler_name(fallback_handler) if include_handler_name else None
        return CallbackRouteExplanation._create(reason, fallback, has_fallback, fallback_name)

    def inspect_inline_keyboard(self, keyboard: InlineKeyboard) -> KeyboardRouteReport:
        """Check configured routes for a bounded keyboard without executing any."""
        if type(self) is not Router or type(keyboard) is not InlineKeyboard:
            raise TypeError("Keyboard route inspection requires a native Router and InlineKeyboard.")
        rows = getattr(keyboard, "_rows", None)
        if type(rows) is not list:
            raise TypeError("Invalid native inline keyboard rows.")
        if len(rows) > _MAX_ROWS:
            raise ValueError("Inline keyboard inspection exceeds its row limit.")
        snapshot = tuple(rows[:_MAX_ROWS+1])
        if len(snapshot) > _MAX_ROWS:
            raise ValueError("Inline keyboard inspection exceeds its row limit.")
        parser = _TextParser("Inline keyboard inspection")
        positions: list[tuple[int, int, str | None]] = []
        for row_number, row in enumerate(snapshot, 1):
            if type(row) is not InlineRow:
                raise TypeError("Inline keyboard inspection requires native rows.")
            buttons = getattr(row, "buttons", None)
            if type(buttons) is not tuple:
                raise TypeError("Invalid native inline row buttons.")
            if not 1 <= len(buttons) <= InlineRow.MAX_BUTTONS or len(positions) + len(buttons) > _MAX_BUTTONS:
                raise ValueError("Inline keyboard inspection exceeds its button limit.")
            for column, button in enumerate(buttons, 1):
                if type(button) is not InlineButton:
                    raise TypeError("Inline keyboard inspection requires native buttons.")
                try:
                    parser.text(button.text)
                    for value in (button.callback_data, button.url, button.copy_value, button.web_app_url, button.style):
                        if value is not None:
                            parser.text(value)
                    InlineButton.__post_init__(button)
                    data = button.callback_data
                except AttributeError:
                    pass
                else:
                    positions.append((row_number, column, data))
                    continue
                raise ValueError("Inline keyboard inspection requires initialized buttons.")
        exact = group = fallback = unhandled = noncallback = 0
        issues: list[KeyboardRouteIssue] = []
        for row_number, column, data in positions:
            if data is None:
                noncallback += 1
                continue
            explain = Router.explain_callback_route
            issue_route: Literal["fallback"] | None
            if explain is _NATIVE_CALLBACK_EXPLANATION and type(data) is str:
                has_fallback = self._callback is not None
                reason, _ = _classify_callback_route(self, data)
                if reason == "exact":
                    exact += 1
                    continue
                if reason == "group":
                    group += 1
                    continue
                issue_reason = reason
                issue_route = "fallback" if has_fallback else None
            else:
                # Preserve the previous behavior for a custom class-level
                # explainer, including the order in which its report is read.
                explanation = explain(self, data)
                if explanation.route == "exact":
                    exact += 1
                    continue
                if explanation.route == "group":
                    group += 1
                    continue
                issue_reason = cast(_KeyboardIssueReason, explanation.reason)
                issue_route = "fallback" if explanation.route == "fallback" else None
            if issue_route == "fallback":
                fallback += 1
            else:
                unhandled += 1
            issues.append(KeyboardRouteIssue._create(row_number, column, issue_reason, issue_route))
        return KeyboardRouteReport._create(exact, group, fallback, unhandled, noncallback, tuple(issues))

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
            if not isinstance(update.raw, dict):
                raise ValueError("Cannot dispatch an invalid update body.")
            if _has_mixed_update_types(update):
                raise ValueError("Update contains multiple known event types.")
            messages = (update.message, update.edited_message)
            callback = update.callback_query
            if any(event is not None and not isinstance(event, Message) for event in messages):
                raise ValueError("Cannot dispatch an invalid message.")
            if callback is not None and not isinstance(callback, CallbackQuery):
                raise ValueError("Cannot dispatch an invalid callback query.")
            if ((type(update) is Update and update._telegram_channel_bot is not None
                    and update._telegram_channel_bot is not bot) or any(
                        event is not None and event._bot is not bot
                        for event in (update.message, update.callback_query, update.edited_message)
                    )):
                raise ValueError("This Update belongs to a different Bot instance.")
            for event in messages:
                if event is not None:
                    _require_message_shape(event, operation="dispatch")
            if callback is not None and not _valid_typed_callback(callback):
                raise ValueError("Cannot dispatch an invalid callback query.")
            # Keep raw-only omitted optional edits a no-op, but reject malformed
            # raw bodies when a concrete typed lane would reach a handler.
            if any(event is not None for event in (*messages, callback)):
                problem = _raw_event_problem(update.raw)
                if problem:
                    raise ValueError(f"Cannot dispatch {problem}.")
            # A native typed callback must not select a handler that conflicts
            # with either explicitly supplied raw source. Missing fields are
            # still supported for manually constructed events and adapters.
            if (type(self) is Router and type(bot) is Bot and type(update) is Update
                    and type(update.raw) is dict and type(callback) is CallbackQuery
                    and type(callback.raw) is dict and type(callback.id) is str
                    and (callback.data is None or type(callback.data) is str)):
                for reported in (callback.raw, update.raw.get("callback_query")):
                    if type(reported) is not dict:
                        continue
                    if "id" in reported:
                        reported_id = reported["id"]
                        if type(reported_id) is not str or reported_id != callback.id:
                            raise ValueError("Cannot dispatch a callback query with inconsistent reported fields.")
                    if "data" in reported:
                        reported_data = reported["data"]
                        if ((reported_data is not None and type(reported_data) is not str)
                                or reported_data != callback.data):
                            raise ValueError("Cannot dispatch a callback query with inconsistent reported fields.")
        if update.raw.get("pre_checkout_query") is not None:
            query = update.pre_checkout_query
            if (query is None or not _valid_wire_identifier(query.id)
                    or type(query.update_id) is not int or query.update_id < 0):
                raise ValueError("Malformed pre-checkout event.")
            if query.bot is not bot:
                raise ValueError("Pre-checkout event has no owner or belongs to a different Bot instance.")
            if self._pre_checkout is not None:
                await self._pre_checkout(query)
            return
        message = update.message
        if message is not None:
            handler, _ = self._select_message_handler(message, username=username)
            if handler is not None:
                await handler(message)
        elif update.callback_query is not None:
            callback = update.callback_query
            key, value = self._callback_key_and_value(callback.data)
            if key is not None:
                if value is None:
                    await self._callbacks_by_data[key](callback)
                else:
                    await self._callback_groups[key](callback, value)
            elif self._callback is not None:
                await self._callback(callback)
        elif update.edited_message is not None:
            edited = update.edited_message
            edited_handler, _ = self._select_message_handler(edited, edited=True)
            if edited_handler is not None:
                await edited_handler(edited)
        elif (type(update) is Update and type(update.raw) is dict
              and (unknown_handler := getattr(self, "_unknown_update", None)) is not None
              and update.kind == "unknown"):
            # Preserve the old no-op for a manually constructed Update with an
            # inconsistent supplied raw ID. Known typed lanes retain their
            # established validation and do not fall through to this branch.
            raw_id = update.raw.get("update_id", update.update_id)
            if type(raw_id) is int and raw_id == update.update_id:
                await unknown_handler(update)


# Capture native callables for the opt-in diagnosis; a class- or instance-level
# replacement must not be interpreted as the built-in dispatch algorithm.
_NATIVE_MESSAGE_SELECTOR = Router._select_message_handler
_NATIVE_ROUTER_DISPATCH = Router.dispatch
_NATIVE_CALLBACK_EXPLANATION = Router.explain_callback_route


def _classify_callback_route(
    router: Router, data: str | None,
) -> tuple[_KeyboardIssueReason | Literal["exact", "group"], str | None]:
    """Classify without invoking handlers or allocating a public report."""
    if data is None:
        return "missing_data", None
    data = str.__str__(data)
    key, value = Router._callback_key_and_value(router, data)
    if key is not None:
        return ("exact" if value is None else "group"), key
    if data:
        # A lookup miss still distinguishes invalid data from a valid
        # callback with no dedicated registration.
        try:
            _check_callback_data(data)
        except ValueError:
            return "invalid_data", None
    return "unregistered", None


def _validate_polling_timeout(timeout: int) -> None:
    if type(timeout) is not int:
        raise TypeError("Polling timeout must be an integer.")
    if timeout <= 0:
        raise ValueError("Polling timeout must be positive.")


class _RateLimitOptions(TypedDict, total=False):
    max_rate_limit_wait: int


def _rate_limit_options(value: int | None) -> _RateLimitOptions:
    if value is None:
        return {}
    if type(value) is not int:
        raise TypeError("max_rate_limit_wait must be an integer or None.")
    if not 1 <= value <= _MAX_RATE_LIMIT_WAIT:
        raise ValueError(f"max_rate_limit_wait must be between 1 and {_MAX_RATE_LIMIT_WAIT} seconds.")
    return {"max_rate_limit_wait": value}


class _AllowedUpdatesOptions(TypedDict, total=False):
    allowed_updates: tuple[str, ...]


def _allowed_updates_options(
    bot: object, value: list[str] | tuple[str, ...] | None,
) -> _AllowedUpdatesOptions:
    subscription = _telegram_allowed_updates(bot, value)
    return {} if subscription is None else {"allowed_updates": subscription}


def _polling_retry_delay(
    error: NetworkError | APIError, failures: int, max_rate_limit_wait: int | None,
) -> int | None:
    if failures >= _MAX_POLL_RETRIES:
        return None
    if isinstance(error, NetworkError):
        return 1 << failures
    if error.status_code == 429 or (error.status_code == 200 and error.error_code == 429):
        hint = error.retry_after
        if max_rate_limit_wait is not None and type(hint) is int and 1 <= hint <= max_rate_limit_wait:
            return hint
        return None
    return (1 << failures) if 500 <= error.status_code < 600 else None


PollingRetryReason = Literal[
    "retry_limit_reached", "network_backoff", "server_backoff", "rate_limit_wait",
    "rate_limit_disabled", "rate_limit_hint_missing", "rate_limit_hint_exceeds_limit",
    "non_retryable_api_error",
]


@dataclass(frozen=True, slots=True, init=False)
class PollingRetryDecision:
    """Safe metadata describing one stock getUpdates retry decision."""

    reason: PollingRetryReason
    delay_seconds: int | None

    def __init__(self) -> None:
        raise TypeError("Use explain_polling_retry() to obtain a polling retry decision.")

    @classmethod
    def _create(cls, reason: PollingRetryReason, delay: int | None = None) -> "PollingRetryDecision":
        value = object.__new__(cls)
        object.__setattr__(value, "reason", reason)
        object.__setattr__(value, "delay_seconds", delay)
        return value

    @property
    def will_retry(self) -> bool:
        return self.delay_seconds is not None


def _preview_api_metadata(error: APIError) -> tuple[int, int | None]:
    try:
        status, code = error.status_code, error.error_code
    except AttributeError:
        pass
    else:
        if type(status) is int and (code is None or type(code) is int):
            return status, code
    raise TypeError("Polling retry API metadata must contain an integer status and an integer or absent error code.")


def explain_polling_retry(
    error: NetworkError | APIError, *, failures: int, max_rate_limit_wait: int | None = None,
) -> PollingRetryDecision:
    """Explain one stock receive-loop retry decision without running polling.

    failures counts prior consecutive getUpdates retries already scheduled,
    not total attempts. The stock cap is three; network and 5xx backoff
    delays are 1, 2 and 4 seconds. Rate-limit waiting is disabled unless an
    explicit 1–60 second maximum allows the positive integer retry hint.
    Only HTTP 429 or HTTP 200 with API error code 429 is a rate limit.

    Validate programmer arguments and API metadata types before the
    decision. Missing/invalid rate-limit hints do not authorize a retry.
    This is a local snapshot, not an instruction to sleep, retry a send,
    rerun a handler, or infer server state. No error description or raw
    response is read or retained by this diagnostic.
    """
    if not isinstance(error, (NetworkError, APIError)):
        raise TypeError("Polling retry explanation requires a NetworkError or APIError.")
    if type(failures) is not int:
        raise TypeError("Polling retry failures must be an integer.")
    if failures < 0:
        raise ValueError("Polling retry failures must be nonnegative.")
    _rate_limit_options(max_rate_limit_wait)

    # Preserve the runtime classifier's NetworkError precedence, even for
    # a caller-defined error inheriting both error types.
    if isinstance(error, NetworkError):
        delay = _polling_retry_delay(error, failures, max_rate_limit_wait)
        if delay is None:
            return PollingRetryDecision._create("retry_limit_reached")
        return PollingRetryDecision._create("network_backoff", delay)

    status, code = _preview_api_metadata(error)
    if failures >= _MAX_POLL_RETRIES:
        return PollingRetryDecision._create("retry_limit_reached")

    rate_limited = status == 429 or (status == 200 and code == 429)
    hint: int | None = None
    if rate_limited and max_rate_limit_wait is not None:
        supplied_hint = getattr(error, "retry_after", None)
        if type(supplied_hint) is int and supplied_hint > 0:
            hint = supplied_hint

    # Use the unchanged private classifier for the actual delay. An exact,
    # neutral metadata-only error keeps the public preview coherent without
    # retaining the original error or evaluating its attributes repeatedly.
    snapshot = APIError(status, code, "", retry_after=hint)
    delay = _polling_retry_delay(snapshot, failures, max_rate_limit_wait)
    if rate_limited:
        if max_rate_limit_wait is None:
            return PollingRetryDecision._create("rate_limit_disabled")
        if hint is None:
            return PollingRetryDecision._create("rate_limit_hint_missing")
        if delay is None:
            return PollingRetryDecision._create("rate_limit_hint_exceeds_limit")
        return PollingRetryDecision._create("rate_limit_wait", delay)
    if delay is not None:
        return PollingRetryDecision._create("server_backoff", delay)
    return PollingRetryDecision._create("non_retryable_api_error")


def _polling_lease_for(bot: object) -> Callable[[], AbstractContextManager[None]]:
    # Preserve structural adapters and mocks rather than requiring exact Bot
    # identity. A class exposes the unbound method, so reject it explicitly.
    lease: object = None if isinstance(bot, type) else getattr(bot, "_polling_lease", None)
    if not callable(lease):
        raise TypeError("Polling requires a Bot instance. Pass Bot.from_env(), not a class or token.")
    return cast(Callable[[], AbstractContextManager[None]], lease)


def _validate_polling_router(router: Router) -> None:
    # A bad router should fail before requesting webhook status or receiving
    # updates. Keep custom dispatch adapters compatible with direct polling.
    dispatch = None if isinstance(router, type) and issubclass(router, Router) else getattr(router, "dispatch", None)
    if not callable(dispatch):
        raise TypeError("Polling requires a Router instance with dispatch(). Use Router(), not Router.")
    _require_awaitable_signature(dispatch, "Polling Router dispatch()", ("bot", "update"), keywords=("username",))


def _validate_polling_error_handler(on_error: PollingErrorHandler | None) -> None:
    if on_error is None:
        return
    if not callable(on_error):
        raise TypeError("Polling on_error must be callable. Pass the handler itself, not its result.")
    if _is_message_filter_factory(on_error):
        raise TypeError("Polling on_error does not accept message filter factories. Pass an async error reporter.")
    _require_awaitable_signature(on_error, "Polling on_error handler", ("update_id", "error"))


async def start_polling(
    bot: Bot, router: Router, *, offset_store: OffsetStore | None = None,
    timeout: int = 20, on_error: PollingErrorHandler | None = None, max_rate_limit_wait: int | None = None,
    allowed_updates: list[str] | tuple[str, ...] | None = None,
) -> None:
    """Poll without managing the caller's HTTP client."""
    _validate_polling_timeout(timeout)
    rate_limit = _rate_limit_options(max_rate_limit_wait)
    _validate_polling_router(router)
    _validate_polling_error_handler(on_error)
    store_options = _polling_store_options(offset_store)
    subscription_options = _allowed_updates_options(bot, allowed_updates)
    with _polling_lease_for(bot)():
        await _poll_loop(
            bot, router, offset_store=offset_store, timeout=timeout, on_error=on_error,
            **rate_limit, **store_options, **subscription_options,
        )


async def _managed_polling(
    bot: Bot, router: Router, *, offset_store: OffsetStore | None = None,
    timeout: int = 20, on_error: PollingErrorHandler | None = None, max_rate_limit_wait: int | None = None,
    allowed_updates: list[str] | tuple[str, ...] | None = None,
) -> None:
    # A rejected start must not enter/exit the active caller's bot context.
    _validate_polling_timeout(timeout)
    rate_limit = _rate_limit_options(max_rate_limit_wait)
    _validate_polling_router(router)
    _validate_polling_error_handler(on_error)
    store_options = _polling_store_options(offset_store)
    subscription_options = _allowed_updates_options(bot, allowed_updates)
    with _polling_lease_for(bot)():
        async with bot:
            await _poll_loop(
                bot, router, offset_store=offset_store, timeout=timeout, on_error=on_error,
                **rate_limit, **store_options, **subscription_options,
            )


def _uses_native_bot_method(bot: Bot, name: str, original: object) -> bool:
    # Do not bypass an adapter, mock or overridden Bot method. Only the
    # library's own bound transport is known to accept request-level options.
    if not issubclass(type(bot), Bot):
        return False
    method = getattr(bot, name, None)
    return (type(method) is MethodType and method.__self__ is bot
            and method.__func__ is original)


async def _polling_request(bot: Bot, method: str, **params: Any) -> Any:
    native = (_uses_native_bot_method(bot, "call", _NATIVE_BOT_CALL)
              and _uses_native_bot_method(bot, "_request", _NATIVE_BOT_REQUEST))
    if method == "getMe" and not _uses_native_bot_method(bot, "get_me", _NATIVE_BOT_GET_ME):
        return await bot.get_me()
    if native:
        # A redirect is an unexpected polling response, not permission to
        # replay the request elsewhere (possibly acknowledging another queue).
        # Leave getMe's legacy shape and getUpdates batch validation to the
        # existing polling code, rather than requiring stricter typed models.
        result = await bot._request(method, params, block_redirects=True)
        if method == "getUpdates":
            # Polling does not set an explicit limit on the wire.
            _check_update_batch_size(result, _MAX_UPDATE_BATCH)
        return result
    if method == "getMe":
        return await bot.get_me()
    return await bot.call(method, **params)


async def _poll_loop(
    bot: Bot, router: Router, *, offset_store: OffsetStore | None = None,
    timeout: int = 20, on_error: PollingErrorHandler | None = None, max_rate_limit_wait: int | None = None,
    store_methods: _PollingStoreMethods | None = None,
    allowed_updates: tuple[str, ...] | None = None,
) -> None:
    methods = store_methods if store_methods is not None else _polling_store_options(offset_store).get("store_methods")
    load, persist = methods if methods is not None else (None, None)
    # Only Batoon's own bound SQLite methods have this known cursor limit.
    # Custom storage adapters (including overriding subclasses) retain their
    # established persistence contract.
    sqlite_writer = type(persist) is MethodType and (
        persist.__func__ is SQLiteOffsetStore.advance or persist.__func__ is SQLiteOffsetStore.save
    )
    platform = _webhook_platform(bot)
    if _webhook_info(await _polling_request(bot, "getWebhookInfo"), platform=platform).is_active:
        raise RuntimeError("Disable the active webhook before starting polling.")

    username = _polling_username(await _polling_request(bot, "getMe"))
    offset = await load() if load is not None else None
    if offset is not None:
        # A custom load() can still be paired with the built-in SQLite writer.
        # Do not let an unrepresentable resume cursor acknowledge queued updates.
        offset = (_check_sqlite_offset if sqlite_writer else _check_next_offset)(offset)
    failures = 0

    while True:
        params: dict[str, Any] = {"timeout": timeout}
        if offset is not None:
            params["offset"] = offset
        if allowed_updates is not None:
            params["allowed_updates"] = list(allowed_updates)
        try:
            updates = await _polling_request(bot, "getUpdates", **params)
        except (NetworkError, APIError) as error:
            delay = _polling_retry_delay(error, failures, max_rate_limit_wait)
            if delay is None:
                raise
            await asyncio.sleep(delay)
            failures += 1
            continue

        failures = 0
        batch = sorted(_validated_update_batch(updates), key=lambda item: item["update_id"])
        if sqlite_writer and batch:
            highest = batch[-1]["update_id"]
            if offset is None or highest >= offset:
                # Reject an impossible checkpoint before any handler in the
                # batch may perform a side effect that a restart would repeat.
                _check_sqlite_offset(highest + 1)
        for update in batch:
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
                        if report_error is not error:
                            # A reporting failure must not replace an existing
                            # handler cause, implicit context, or deliberate
                            # suppression of that context. Preserve the existing
                            # reporter chaining for an otherwise unchained error.
                            if (error.__cause__ is None and error.__context__ is None
                                    and not error.__suppress_context__):
                                raise error from report_error
                            _add_cleanup_note(error, "The polling on_error handler also failed.")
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
    timeout: int = 20, on_error: PollingErrorHandler | None = None, max_rate_limit_wait: int | None = None,
    allowed_updates: list[str] | tuple[str, ...] | None = None,
) -> None:
    _require_no_running_loop("run_polling()", "await start_polling(...) with a caller-managed Bot")
    subscription_options = _allowed_updates_options(bot, allowed_updates)
    asyncio.run(_managed_polling(
        bot, router, offset_store=offset_store, timeout=timeout, on_error=on_error,
        max_rate_limit_wait=max_rate_limit_wait, **subscription_options,
    ))
