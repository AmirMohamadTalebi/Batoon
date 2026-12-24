"""Local versioned multi-selection menus with explicit caller-owned progression."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal, NoReturn

from .callback_revision import CallbackRevision
from .client import Bot
from .inline_menu_binding import InlineMenuBinding
from .keyboard import InlineButton, InlineKeyboard, _check_button_text
from .models import CallbackQuery

_Reason = Literal["malformed", "stale", "out_of_range", "unknown_item", "selection_limit"]
_CallbackReason = _Reason | Literal["wrong_target", "wrong_actor"]
_MAX_ITEMS = 64
_MAX_LABEL_BYTES = 512 * 1024


def _item_id(value: object) -> int:
    if type(value) is not int:
        raise TypeError("Multi-select item IDs must be plain integers.")
    if not -(2**63) <= value < 2**63:
        raise ValueError("Multi-select item IDs must fit signed 64-bit integers.")
    return value


def _check_render_budget(options: tuple[tuple[int, str], ...], codec: CallbackRevision) -> None:
    total = 0
    for item_id, label in options:
        total += len(label.encode("utf-8")) + 4 + len(codec.encode(item_id).encode("utf-8"))
        if total > _MAX_LABEL_BYTES:
            raise ValueError("Multi-select rendered keyboard exceeds its total text limit.")


@dataclass(frozen=True, slots=True, init=False)
class InlineMultiSelectStep:
    """One local selection change or neutral rejection."""

    menu: InlineMultiSelect | None = field(repr=False)
    reason: _Reason | None

    def __init__(self) -> None:
        raise TypeError("Use InlineMultiSelect.toggle to obtain a result.")

    @classmethod
    def _create(cls, menu: InlineMultiSelect | None, reason: _Reason | None) -> InlineMultiSelectStep:
        result = object.__new__(cls)
        object.__setattr__(result, "menu", menu)
        object.__setattr__(result, "reason", reason)
        return result

    @property
    def ok(self) -> bool:
        return self.reason is None

    def __copy__(self) -> InlineMultiSelectStep:
        return self

    def __deepcopy__(self, memo: object) -> InlineMultiSelectStep:
        return self

    def __getstate__(self) -> NoReturn:
        raise TypeError("InlineMultiSelectStep cannot be serialized.")

    def __reduce__(self) -> NoReturn:
        raise TypeError("InlineMultiSelectStep cannot be serialized.")

    def __reduce_ex__(self, protocol: int) -> NoReturn:
        raise TypeError("InlineMultiSelectStep cannot be serialized.")

    def __setstate__(self, state: object) -> NoReturn:
        raise TypeError("InlineMultiSelectStep cannot be restored.")


@dataclass(frozen=True, slots=True, init=False)
class InlineMultiSelectCallbackStep:
    """One local selection change after explicit reported callback correlation."""

    menu: InlineMultiSelect | None = field(repr=False)
    reason: _CallbackReason | None

    def __init__(self) -> None:
        raise TypeError("Use InlineMultiSelect.toggle_callback to obtain a result.")

    @classmethod
    def _create(cls, menu: InlineMultiSelect | None, reason: _CallbackReason | None) -> InlineMultiSelectCallbackStep:
        result = object.__new__(cls)
        object.__setattr__(result, "menu", menu)
        object.__setattr__(result, "reason", reason)
        return result

    @property
    def ok(self) -> bool:
        return self.reason is None

    def __copy__(self) -> InlineMultiSelectCallbackStep:
        return self

    def __deepcopy__(self, memo: object) -> InlineMultiSelectCallbackStep:
        return self

    def __getstate__(self) -> NoReturn:
        raise TypeError("InlineMultiSelectCallbackStep cannot be serialized.")

    def __reduce__(self) -> NoReturn:
        raise TypeError("InlineMultiSelectCallbackStep cannot be serialized.")

    def __reduce_ex__(self, protocol: int) -> NoReturn:
        raise TypeError("InlineMultiSelectCallbackStep cannot be serialized.")

    def __setstate__(self, state: object) -> NoReturn:
        raise TypeError("InlineMultiSelectCallbackStep cannot be restored.")


@dataclass(frozen=True, slots=True, init=False, repr=False)
class InlineMultiSelect:
    """Immutable versioned choices; the caller decides persistence and final action.

    A selection below the minimum can still be edited but is not ready.
    A successful toggle produces a new menu at the explicit newer revision;
    old instances remain unchanged. No actor, freshness or replay proof is made.
    """

    _options: tuple[tuple[int, str], ...] = field(repr=False)
    _selected: tuple[int, ...] = field(repr=False)
    _minimum: int = field(repr=False)
    _maximum: int = field(repr=False)
    _columns: int = field(repr=False)
    _codec: CallbackRevision = field(repr=False)

    def __init__(
        self, items: dict[int, str], *, namespace: str, revision: int,
        selected: tuple[int, ...] = (), minimum: int = 0, maximum: int | None = None,
        columns: int = 2,
    ) -> None:
        if hasattr(self, "_options"):
            raise TypeError("InlineMultiSelect cannot be initialized more than once.")
        if type(items) is not dict:
            raise TypeError("Multi-select items must be a plain dictionary.")
        if not 1 <= len(items) <= _MAX_ITEMS:
            raise ValueError("Multi-select requires between 1 and 64 items.")
        if type(minimum) is not int or (maximum is not None and type(maximum) is not int):
            raise TypeError("Multi-select count bounds must be plain integers.")
        if type(columns) is not int:
            raise TypeError("Multi-select columns must be an integer.")
        if not 1 <= columns <= 4:
            raise ValueError("Multi-select columns must be between 1 and 4.")
        copied: dict[int, str] = {}
        total = 0
        for raw_id, label in items.items():
            if len(copied) >= _MAX_ITEMS:
                raise ValueError("Multi-select requires between 1 and 64 items.")
            item_id = _item_id(raw_id)
            if type(label) is not str:
                raise TypeError("Multi-select labels must be plain strings.")
            if not 1 <= len(label) <= 4094 or not label.strip():
                raise ValueError("Multi-select labels must contain bounded, nonblank text.")
            _check_button_text(label, "Multi-select label")
            total += len(label.encode("utf-8"))
            if total > _MAX_LABEL_BYTES:
                raise ValueError("Multi-select labels exceed the total text limit.")
            copied[item_id] = label
        if not copied:
            raise ValueError("Multi-select requires between 1 and 64 items.")
        upper = len(copied) if maximum is None else maximum
        if not 0 <= minimum <= upper <= len(copied):
            raise ValueError("Multi-select count bounds must be ordered within the item count.")
        if type(selected) is not tuple:
            raise TypeError("Selected multi-select IDs must be a plain tuple.")
        if len(selected) > upper:
            raise ValueError("Multi-select exceeds its selected item limit.")
        chosen: set[int] = set()
        for raw_id in selected:
            item_id = _item_id(raw_id)
            if item_id not in copied or item_id in chosen:
                raise ValueError("Selected multi-select IDs must be distinct configured items.")
            chosen.add(item_id)
        codec = CallbackRevision(namespace, revision=revision, minimum=min(copied), maximum=max(copied))
        options = tuple(copied.items())
        _check_render_budget(options, codec)
        object.__setattr__(self, "_options", options)
        object.__setattr__(self, "_selected", tuple(item_id for item_id in copied if item_id in chosen))
        object.__setattr__(self, "_minimum", minimum)
        object.__setattr__(self, "_maximum", upper)
        object.__setattr__(self, "_columns", columns)
        object.__setattr__(self, "_codec", codec)

    @property
    def labels(self) -> dict[int, str]:
        return dict(self._options)

    @property
    def selected(self) -> tuple[int, ...]:
        return self._selected

    @property
    def namespace(self) -> str:
        return self._codec.namespace

    @property
    def revision(self) -> int:
        return self._codec.revision

    @property
    def ready(self) -> bool:
        return self._minimum <= len(self._selected) <= self._maximum

    def __repr__(self) -> str:
        return f"InlineMultiSelect(items={len(self._options)}, selected={len(self._selected)})"

    def keyboard(self) -> InlineKeyboard:
        """Create a fresh local keyboard of visible selection markers."""
        chosen = set(self._selected)
        buttons = [
            InlineButton.callback(("✓ " if item_id in chosen else "○ ") + label, self._codec.encode(item_id))
            for item_id, label in self._options
        ]
        return InlineKeyboard.from_buttons(buttons, columns=self._columns)

    def _next_codec(self, next_revision: int) -> CallbackRevision:
        if type(next_revision) is not int:
            raise TypeError("Next multi-select revision must be an integer.")
        if next_revision <= self._codec.revision:
            raise ValueError("Next multi-select revision must be strictly higher.")
        next_codec = CallbackRevision(
            self._codec.namespace, revision=next_revision, minimum=self._codec.minimum, maximum=self._codec.maximum
        )
        _check_render_budget(self._options, next_codec)
        return next_codec

    def toggle(self, data: object, *, next_revision: int) -> InlineMultiSelectStep:
        """Apply one decoded item toggle to a new snapshot at a caller-chosen revision."""
        next_codec = InlineMultiSelect._next_codec(self, next_revision)
        decoded = self._codec.decode(data)
        if decoded.reason is not None:
            return InlineMultiSelectStep._create(None, decoded.reason)
        item_id = decoded.value
        assert item_id is not None
        return InlineMultiSelect._toggle_value(self, item_id, next_codec)

    def _toggle_value(self, item_id: int, next_codec: CallbackRevision) -> InlineMultiSelectStep:
        if not any(key == item_id for key, _ in self._options):
            return InlineMultiSelectStep._create(None, "unknown_item")
        selected = set(self._selected)
        if item_id in selected:
            selected.remove(item_id)
        else:
            if len(selected) >= self._maximum:
                return InlineMultiSelectStep._create(None, "selection_limit")
            selected.add(item_id)
        menu = object.__new__(InlineMultiSelect)
        object.__setattr__(menu, "_options", self._options)
        object.__setattr__(menu, "_selected", tuple(key for key, _ in self._options if key in selected))
        object.__setattr__(menu, "_minimum", self._minimum)
        object.__setattr__(menu, "_maximum", self._maximum)
        object.__setattr__(menu, "_columns", self._columns)
        object.__setattr__(menu, "_codec", next_codec)
        return InlineMultiSelectStep._create(menu, None)

    def toggle_callback(
        self, callback: CallbackQuery, *, bot: Bot, chat_id: int, message_id: int,
        user_id: int, next_revision: int, thread_id: int | None = None,
    ) -> InlineMultiSelectCallbackStep:
        """Correlate a callback with an explicit target and actor before a local toggle."""
        next_codec = InlineMultiSelect._next_codec(self, next_revision)
        decoded = InlineMenuBinding(
            bot, chat_id=chat_id, message_id=message_id, user_id=user_id,
            thread_id=thread_id, codec=self._codec,
        ).decode(callback)
        if decoded.reason is not None:
            return InlineMultiSelectCallbackStep._create(None, decoded.reason)
        item_id = decoded.value
        assert item_id is not None
        step = InlineMultiSelect._toggle_value(self, item_id, next_codec)
        return InlineMultiSelectCallbackStep._create(step.menu, step.reason)

    def __copy__(self) -> InlineMultiSelect:
        return self

    def __deepcopy__(self, memo: object) -> InlineMultiSelect:
        return self

    def __getstate__(self) -> NoReturn:
        raise TypeError("InlineMultiSelect cannot be serialized.")

    def __reduce__(self) -> NoReturn:
        raise TypeError("InlineMultiSelect cannot be serialized.")

    def __reduce_ex__(self, protocol: int) -> NoReturn:
        raise TypeError("InlineMultiSelect cannot be serialized.")

    def __setstate__(self, state: object) -> NoReturn:
        raise TypeError("InlineMultiSelect cannot be restored.")
