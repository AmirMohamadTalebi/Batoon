"""Read-only descriptions of configured routes, without executable objects."""
from dataclasses import dataclass, field
from typing import Any, Literal, Self, NoReturn


@dataclass(frozen=True, slots=True)
class CommandRoute:
    """One effective command key, optionally declared as an alias."""
    name: str
    alias_of: str | None
    has_filter: bool
    exact: bool = field(default=False, repr=False)


@dataclass(frozen=True, slots=True, repr=False)
class RouteCommandChange:
    """One shared registration whose described attributes changed."""

    before: CommandRoute
    after: CommandRoute

    def __repr__(self) -> str:
        return "RouteCommandChange()"


@dataclass(frozen=True, slots=True, init=False, repr=False)
class RouteCommandDiff:
    """Detached local command registration comparison, not a dispatch report.

    Added/changed records follow the new manifest; removed records follow
    the previous one. Order changes compare only shared keys. Repr shows
    counts, while explicitly accessing records exposes described names.
    """

    added: tuple[CommandRoute, ...]
    removed: tuple[CommandRoute, ...]
    changed: tuple[RouteCommandChange, ...]
    order_changed: bool

    def __init__(self) -> None:
        raise TypeError("Use RouteManifest.diff_commands() to obtain a comparison.")

    @classmethod
    def _create(
        cls, previous: dict[str, CommandRoute], current: dict[str, CommandRoute],
    ) -> Self:
        result = object.__new__(cls)
        object.__setattr__(result, "added", tuple(record for name, record in current.items() if name not in previous))
        object.__setattr__(result, "removed", tuple(record for name, record in previous.items() if name not in current))
        object.__setattr__(result, "changed", tuple(
            RouteCommandChange(previous[name], record) for name, record in current.items()
            if name in previous and previous[name] != record
        ))
        object.__setattr__(result, "order_changed",
                           tuple(name for name in previous if name in current)
                           != tuple(name for name in current if name in previous))
        return result

    @property
    def has_changes(self) -> bool:
        return bool(self.added or self.removed or self.changed or self.order_changed)

    def __repr__(self) -> str:
        return (f"RouteCommandDiff(added={len(self.added)}, removed={len(self.removed)}, "
                f"changed={len(self.changed)}, order_changed={self.order_changed})")

    def __setstate__(self, state: object) -> None:
        raise TypeError("RouteCommandDiff cannot restore serialized state.")


@dataclass(frozen=True, slots=True)
class CommandRouteExplanation:
    """Configured command priority and message lane, without evaluating predicates.

    A registered command is a candidate, not an authorization decision. A
    conditional command may fall through to ordinary filters and fallback.
    Lane counts describe configuration even when an unconditional command
    takes priority. No raw message text, arguments, or target are retained.
    An opt-in handler_name identifies only the registered command candidate,
    never a prediction of which handler wins a conditional dispatch.
    """

    reason: Literal[
        "not_command", "malformed_command", "target_unknown", "target_mismatch",
        "unregistered", "exact_mismatch", "registered", "edited_message",
    ]
    command: CommandRoute | None = field(default=None, repr=False)
    message_filter_count: int = 0
    has_message_fallback: bool = False
    handler_name: str | None = field(default=None, repr=False)


@dataclass(frozen=True, slots=True, init=False)
class CallbackRouteExplanation:
    """Native callback route diagnosis without payload, keys, or handler objects."""

    reason: Literal["missing_data", "invalid_data", "unregistered", "exact", "group"]
    route: Literal["exact", "group", "fallback"] | None
    has_fallback: bool
    handler_name: str | None = field(default=None, repr=False)

    def __init__(self) -> None:
        raise TypeError("Use explain_callback_route to obtain a callback explanation.")

    @classmethod
    def _create(
        cls, reason: Literal["missing_data", "invalid_data", "unregistered", "exact", "group"],
        route: Literal["exact", "group", "fallback"] | None, has_fallback: bool,
        handler_name: str | None = None,
    ) -> "CallbackRouteExplanation":
        result = object.__new__(cls)
        object.__setattr__(result, "reason", reason)
        object.__setattr__(result, "route", route)
        object.__setattr__(result, "has_fallback", has_fallback)
        object.__setattr__(result, "handler_name", handler_name)
        return result

    def __copy__(self) -> "CallbackRouteExplanation":
        return self

    def __deepcopy__(self, memo: object) -> "CallbackRouteExplanation":
        return self

    def __setstate__(self, state: object) -> None:
        raise TypeError("Callback explanations cannot be restored.")

    def __reduce_ex__(self, protocol: object) -> NoReturn:
        raise TypeError("Callback explanations cannot be serialized.")


_KeyboardIssueReason = Literal["missing_data", "invalid_data", "unregistered"]


@dataclass(frozen=True, slots=True, init=False)
class KeyboardRouteIssue:
    """One position without a dedicated callback route; no raw button data."""

    row: int
    column: int
    reason: _KeyboardIssueReason
    route: Literal["fallback"] | None

    def __init__(self) -> None:
        raise TypeError("Use Router.inspect_inline_keyboard to obtain route issues.")

    @classmethod
    def _create(
        cls, row: int, column: int, reason: _KeyboardIssueReason, route: Literal["fallback"] | None,
    ) -> Self:
        result = object.__new__(cls)
        object.__setattr__(result, "row", row)
        object.__setattr__(result, "column", column)
        object.__setattr__(result, "reason", reason)
        object.__setattr__(result, "route", route)
        return result

    def __copy__(self) -> Self:
        return self

    def __deepcopy__(self, memo: object) -> Self:
        return self

    def __reduce_ex__(self, protocol: object) -> NoReturn:
        raise TypeError("Keyboard route issues cannot be serialized.")

    def __setstate__(self, state: object) -> None:
        raise TypeError("Keyboard route issues cannot be restored.")


@dataclass(frozen=True, slots=True, init=False)
class KeyboardRouteReport:
    """Counts of configured routes for one bounded local keyboard snapshot."""

    exact: int
    group: int
    fallback: int
    unhandled: int
    noncallback: int
    issues: tuple[KeyboardRouteIssue, ...]

    def __init__(self) -> None:
        raise TypeError("Use Router.inspect_inline_keyboard to obtain a report.")

    @classmethod
    def _create(
        cls, exact: int, group: int, fallback: int, unhandled: int,
        noncallback: int, issues: tuple[KeyboardRouteIssue, ...],
    ) -> Self:
        result = object.__new__(cls)
        object.__setattr__(result, "exact", exact)
        object.__setattr__(result, "group", group)
        object.__setattr__(result, "fallback", fallback)
        object.__setattr__(result, "unhandled", unhandled)
        object.__setattr__(result, "noncallback", noncallback)
        object.__setattr__(result, "issues", issues)
        return result

    @property
    def total(self) -> int:
        return self.exact + self.group + self.fallback + self.unhandled + self.noncallback

    def __copy__(self) -> Self:
        return self

    def __deepcopy__(self, memo: object) -> Self:
        return self

    def __reduce_ex__(self, protocol: object) -> NoReturn:
        raise TypeError("Keyboard route reports cannot be serialized.")

    def __setstate__(self, state: object) -> None:
        raise TypeError("Keyboard route reports cannot be restored.")


@dataclass(frozen=True, slots=True)
class MessageLane:
    """An ordered list of opaque filter positions and an optional fallback."""
    filter_positions: tuple[int, ...]
    has_fallback: bool


@dataclass(frozen=True, slots=True)
class CallbackLane:
    """Exact callback metadata and optional group count; group names are not included."""
    count: int
    has_fallback: bool
    data: tuple[str, ...] | None = field(default=None, repr=False)
    group_count: int = 0


@dataclass(frozen=True, slots=True)
class RouteSummary:
    """Counts-only Router snapshot, suitable for diagnostics without disclosing route keys."""

    included_routers: int
    command_keys: int
    command_aliases: int
    message_filters: int
    edited_message_filters: int
    callback_keys: int
    callback_groups: int
    message_fallback: bool
    edited_message_fallback: bool
    callback_fallback: bool
    pre_checkout_handler: bool
    unknown_update_handler: bool = field(default=False, kw_only=True, repr=False)

    @property
    def route_count(self) -> int:
        """Count effective registration slots, not unique handlers or included routers."""
        return sum((
            self.command_keys, self.message_filters, self.edited_message_filters, self.callback_keys,
            self.callback_groups, self.message_fallback, self.edited_message_fallback,
            self.callback_fallback, self.pre_checkout_handler, self.unknown_update_handler,
        ))

    def to_dict(self) -> dict[str, int | bool]:
        """Return a new, JSON-serializable dictionary containing only counts and flags."""
        return {
            "included_routers": self.included_routers,
            "command_keys": self.command_keys,
            "command_aliases": self.command_aliases,
            "message_filters": self.message_filters,
            "edited_message_filters": self.edited_message_filters,
            "callback_keys": self.callback_keys,
            "callback_groups": self.callback_groups,
            "message_fallback": self.message_fallback,
            "edited_message_fallback": self.edited_message_fallback,
            "callback_fallback": self.callback_fallback,
            "pre_checkout_handler": self.pre_checkout_handler,
            "route_count": self.route_count,
            **({"unknown_update_handler": True} if self.unknown_update_handler else {}),
        }


@dataclass(frozen=True, slots=True)
class RouteManifest:
    """A detached snapshot of supported routes in a configured Router."""
    commands: tuple[CommandRoute, ...]
    messages: MessageLane
    edited_messages: MessageLane
    callbacks: CallbackLane
    pre_checkout_registered: bool = False
    unknown_update_registered: bool = field(default=False, kw_only=True, repr=False)

    def diff_commands(self, previous: "RouteManifest") -> RouteCommandDiff:
        """Compare only described local command registrations with a previous snapshot.

        Uses the normalized keys, alias ownership and filter/exact flags
        already exposed in the manifest. Handler identity, filter behavior,
        exact spelling variants, descriptions, callbacks and other lanes
        are deliberately not compared. No route is executed or changed.
        Each input is capped at 4096 keys, 4096 code points per name and
        256 KiB total UTF-8 name/alias text; these are comparison-only limits.
        """
        return RouteCommandDiff._create(_command_snapshot(previous), _command_snapshot(self))

    def to_dict(self) -> dict[str, Any]:
        """Build a fresh JSON-safe payload. Opted-in callback data is included."""
        callbacks: dict[str, Any] = {
            "count": self.callbacks.count,
            "has_fallback": self.callbacks.has_fallback,
        }
        if self.callbacks.group_count > 0:
            callbacks["group_count"] = self.callbacks.group_count
        if self.callbacks.data is not None:
            callbacks["data"] = list(self.callbacks.data)
        return {
            "schema_version": 1,
            "pre_checkout": {"has_handler": self.pre_checkout_registered},
            "commands": [
                {"name": route.name, "alias_of": route.alias_of, "has_filter": route.has_filter,
                 **({"exact": True} if route.exact else {})}
                for route in self.commands
            ],
            "messages": {
                "filter_positions": list(self.messages.filter_positions),
                "has_fallback": self.messages.has_fallback,
            },
            "edited_messages": {
                "filter_positions": list(self.edited_messages.filter_positions),
                "has_fallback": self.edited_messages.has_fallback,
            },
            "callbacks": callbacks,
            **({"unknown_update": {"has_handler": True}} if self.unknown_update_registered else {}),
        }


_MAX_DIFF_COMMANDS = 4096
_MAX_DIFF_NAME_CHARS = 4096
_MAX_DIFF_TEXT_BYTES = 256 * 1024


def _command_snapshot(manifest: RouteManifest) -> dict[str, CommandRoute]:
    # Accept only described native records. Do not inspect predicates,
    # handlers, or even the other manifest lanes.
    from .filters import _is_local_command_token

    if type(manifest) is not RouteManifest:
        raise TypeError("Route command comparison requires native RouteManifest objects.")
    try:
        records = manifest.commands
    except AttributeError:
        raise ValueError("Route command comparison requires initialized command records.") from None
    if type(records) is not tuple:
        raise TypeError("Route command comparison requires a plain command tuple.")
    if len(records) > _MAX_DIFF_COMMANDS:
        raise ValueError("Route command comparison exceeds its key count limit.")
    result: dict[str, CommandRoute] = {}
    size = 0
    for record in records:
        if type(record) is not CommandRoute:
            raise TypeError("Route command comparison requires native CommandRoute records.")
        try:
            name, alias, has_filter, exact = record.name, record.alias_of, record.has_filter, record.exact
        except AttributeError:
            raise ValueError("Route command comparison requires initialized command records.") from None
        if type(name) is not str or (alias is not None and type(alias) is not str):
            raise TypeError("Route command comparison requires plain command names.")
        if type(has_filter) is not bool or type(exact) is not bool:
            raise TypeError("Route command comparison requires boolean command flags.")
        for text in (name, alias):
            if text is None:
                continue
            if len(text) > _MAX_DIFF_NAME_CHARS or not _is_local_command_token(text) or text.casefold() != text:
                raise ValueError("Route command comparison requires bounded normalized native command keys.")
            size += len(text.encode("utf-8"))
            if size > _MAX_DIFF_TEXT_BYTES:
                raise ValueError("Route command comparison exceeds its UTF-8 text limit.")
        if name in result or name == alias:
            raise ValueError("Route command comparison requires distinct native command keys.")
        result[name] = CommandRoute(name, alias, has_filter, exact)
    return result
