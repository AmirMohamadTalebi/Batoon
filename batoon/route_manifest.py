"""Read-only descriptions of configured routes, without executable objects."""
from dataclasses import dataclass, field
from typing import Any, Literal


@dataclass(frozen=True, slots=True)
class CommandRoute:
    """One effective command key, optionally declared as an alias."""
    name: str
    alias_of: str | None
    has_filter: bool


@dataclass(frozen=True, slots=True)
class CommandRouteExplanation:
    """Configured command priority and message lane, without evaluating predicates.

    A registered command is a candidate, not an authorization decision. A
    conditional command may fall through to ordinary filters and fallback.
    Lane counts describe configuration even when an unconditional command
    takes priority. No raw message text, arguments, or target are retained.
    """

    reason: Literal[
        "not_command", "malformed_command", "target_unknown", "target_mismatch",
        "unregistered", "registered", "edited_message",
    ]
    command: CommandRoute | None = field(default=None, repr=False)
    message_filter_count: int = 0
    has_message_fallback: bool = False


@dataclass(frozen=True, slots=True, init=False)
class CallbackRouteExplanation:
    """Native configured callback route diagnosis without data, keys or handlers."""

    reason: Literal["missing_data", "invalid_data", "unregistered", "exact", "group"]
    route: Literal["exact", "group", "fallback"] | None
    has_fallback: bool

    def __init__(self) -> None:
        raise TypeError("Use explain_callback_route to obtain a callback explanation.")

    @classmethod
    def _create(
        cls, reason: Literal["missing_data", "invalid_data", "unregistered", "exact", "group"],
        route: Literal["exact", "group", "fallback"] | None, has_fallback: bool,
    ) -> "CallbackRouteExplanation":
        result = object.__new__(cls)
        object.__setattr__(result, "reason", reason)
        object.__setattr__(result, "route", route)
        object.__setattr__(result, "has_fallback", has_fallback)
        return result

    def __copy__(self) -> "CallbackRouteExplanation":
        return self

    def __deepcopy__(self, memo: object) -> "CallbackRouteExplanation":
        return self

    def __setstate__(self, state: object) -> None:
        raise TypeError("Callback explanations cannot be restored.")

    def __reduce_ex__(self, protocol: int) -> object:
        raise TypeError("Callback explanations cannot be serialized.")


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
                {"name": route.name, "alias_of": route.alias_of, "has_filter": route.has_filter}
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
