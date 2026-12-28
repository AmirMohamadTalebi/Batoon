"""Local comparison of caller-supplied and intended command menus."""
from dataclasses import dataclass

from .client import _TELEGRAM_COMMAND_MENU_MAX, _validate_command_menu_entry
from .models import BotCommand

_MAX_COMMANDS = 256


def _snapshot(menu: list[BotCommand], *, telegram: bool = False) -> dict[str, str]:
    maximum = _TELEGRAM_COMMAND_MENU_MAX if telegram else _MAX_COMMANDS
    if type(menu) is not list:
        raise TypeError("Command menu snapshots must be plain lists.")
    if len(menu) > maximum:
        raise ValueError("Command menu snapshot exceeds its local entry limit.")
    entries = tuple(menu[:maximum + 1])
    if len(entries) > maximum:
        raise ValueError("Command menu snapshot exceeds its local entry limit.")
    result: dict[str, str] = {}
    for item in entries:
        if type(item) is not BotCommand:
            raise TypeError("Command menu snapshots require native BotCommand objects.")
        try:
            name, description = item.command, item.description
        except AttributeError:
            raise ValueError("Command menu snapshot has an uninitialized command.") from None
        if type(name) is not str or type(description) is not str:
            raise TypeError("Command names and descriptions must be plain strings.")
        _validate_command_menu_entry(name, description, telegram=telegram)
        if name in result:
            raise ValueError("Command menu snapshot contains duplicate command names.")
        result[name] = description
    return result


@dataclass(frozen=True, slots=True, init=False)
class CommandMenuDiff:
    """Immutable names-only comparison; no descriptions or remote state guarantee.

    Added and changed names follow the intended menu order; removed names
    follow the supplied current order. Order changes refer only to relative
    order of shared names, independently of additions and removals.
    """

    added: tuple[str, ...]
    removed: tuple[str, ...]
    changed: tuple[str, ...]
    current_order: tuple[str, ...]
    desired_order: tuple[str, ...]

    def __init__(self) -> None:
        raise TypeError("Use App.command_menu_diff() to obtain a comparison.")

    def __setstate__(self, state: object) -> None:
        raise TypeError("CommandMenuDiff cannot restore serialized state.")

    @classmethod
    def _create(cls, current: dict[str, str], desired: dict[str, str]) -> "CommandMenuDiff":
        result = object.__new__(cls)
        object.__setattr__(result, "added", tuple(name for name in desired if name not in current))
        object.__setattr__(result, "removed", tuple(name for name in current if name not in desired))
        object.__setattr__(result, "changed", tuple(
            name for name, description in desired.items()
            if name in current and current[name] != description
        ))
        object.__setattr__(result, "current_order", tuple(current))
        object.__setattr__(result, "desired_order", tuple(desired))
        return result

    @property
    def order_changed(self) -> bool:
        shared = set(self.current_order).intersection(self.desired_order)
        return (tuple(name for name in self.current_order if name in shared)
                != tuple(name for name in self.desired_order if name in shared))

    @property
    def has_changes(self) -> bool:
        return bool(self.added or self.removed or self.changed or self.order_changed)
