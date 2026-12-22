"""Read-only descriptions of configured routes, without executable objects."""
from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True, slots=True)
class CommandRoute:
    """One effective command key, optionally declared as an alias."""
    name: str
    alias_of: str | None
    has_filter: bool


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
class RouteManifest:
    """A detached snapshot of supported routes in a configured Router."""
    commands: tuple[CommandRoute, ...]
    messages: MessageLane
    edited_messages: MessageLane
    callbacks: CallbackLane
    pre_checkout_registered: bool = False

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
        }
