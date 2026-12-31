"""Local versioned multi-selection menus with explicit caller-owned progression."""
from __future__ import annotations

from dataclasses import dataclass, field
from itertools import islice
from typing import Literal, NoReturn, Self

from .callback_revision import CallbackRevision, CallbackRevisionResult
from .client import Bot
from .inline_menu_binding import InlineMenuBinding
from .keyboard import InlineButton, InlineKeyboard, InlineRow, _check_button_text
from .locale import LocaleCatalog
from .models import CallbackQuery
from .state import _JSONValue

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


def _catalog_labels(
    catalog: LocaleCatalog, items: dict[int, str], *, language_code: object,
) -> dict[int, str]:
    if type(catalog) is not LocaleCatalog:
        raise TypeError("Multi-select catalog items require a native LocaleCatalog.")
    if type(items) is not dict:
        raise TypeError("Multi-select items must be a plain dictionary.")
    if not 1 <= len(items) <= _MAX_ITEMS:
        raise ValueError("Multi-select requires between 1 and 64 items.")
    entries = tuple(islice(items.items(), _MAX_ITEMS + 1))
    if not 1 <= len(entries) <= _MAX_ITEMS:
        raise ValueError("Multi-select requires between 1 and 64 items.")
    keys: dict[int, str] = {}
    for raw_id, key in entries:
        item_id = _item_id(raw_id)
        if type(key) is not str:
            raise TypeError("Multi-select catalog keys must be plain strings.")
        keys[item_id] = key
    return {
        item_id: catalog.text(key, language_code=language_code)
        for item_id, key in keys.items()
    }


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

    def __reduce_ex__(self, protocol: object) -> NoReturn:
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

    def __reduce_ex__(self, protocol: object) -> NoReturn:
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

    @classmethod
    def from_catalog(
        cls, catalog: LocaleCatalog, items: dict[int, str], *,
        namespace: str, revision: int, language_code: object = None,
        selected: tuple[int, ...] = (), minimum: int = 0,
        maximum: int | None = None, columns: int = 2,
    ) -> Self:
        """Create a local selection menu from stable IDs and catalog text keys.

        Resolve each label by the catalog's exact, primary, then default
        fallback for the explicit language hint. Preserve item order and
        validate the resulting labels, callback data, selection and limits
        through the normal constructor. An unknown key raises KeyError;
        a blank or oversized resolved label is rejected, not replaced.
        Labels are captured now; no translation, sending or persistence occurs.
        """
        labels = _catalog_labels(catalog, items, language_code=language_code)
        return cls(
            labels, namespace=namespace, revision=revision, selected=selected,
            minimum=minimum, maximum=maximum, columns=columns,
        )

    @property
    def labels(self) -> dict[int, str]:
        return dict(self._options)

    def to_dict(self) -> dict[str, _JSONValue]:
        """Return the explicit versioned selection and configuration as JSON-compatible data."""
        items: list[_JSONValue] = []
        for item_id, label in self._options:
            pair: list[_JSONValue] = [item_id, label]
            items.append(pair)
        selected: list[_JSONValue] = list(self._selected)
        return {
            "schema_version": 1, "items": items, "selected": selected,
            "namespace": self._codec.namespace, "revision": self._codec.revision,
            "minimum": self._minimum, "maximum": self._maximum, "columns": self._columns,
        }

    @classmethod
    def from_dict(cls, payload: object) -> Self:
        """Restore the exact supported version-1 multi-selection snapshot."""
        allowed = {"schema_version", "items", "selected", "namespace", "revision", "minimum", "maximum", "columns"}
        if type(payload) is not dict:
            raise TypeError("Multi-select snapshot must be a plain dictionary.")
        if len(payload) != len(allowed):
            raise ValueError("Multi-select snapshot requires exactly its supported fields.")
        record: dict[str, object] = {}
        for key, value in payload.items():
            if type(key) is not str:
                raise TypeError("Multi-select snapshot keys must be plain strings.")
            if len(key) > 32 or key not in allowed or len(record) >= len(allowed):
                raise ValueError("Multi-select snapshot requires exactly its supported fields.")
            record[key] = value
        if record.keys() != allowed:
            raise ValueError("Multi-select snapshot requires exactly its supported fields.")
        version, revision, low, high, columns = (
            record["schema_version"], record["revision"], record["minimum"], record["maximum"], record["columns"]
        )
        namespace = record["namespace"]
        if (
            type(version) is not int or type(revision) is not int or type(low) is not int
            or type(high) is not int or type(columns) is not int or type(namespace) is not str
        ):
            raise TypeError("Multi-select snapshot configuration has invalid types.")
        if version != 1:
            raise ValueError("Unsupported multi-select snapshot version.")
        raw_items, raw_selected = record["items"], record["selected"]
        if type(raw_items) is not list or type(raw_selected) is not list:
            raise TypeError("Multi-select snapshot items and selected IDs must be plain lists.")
        if not 1 <= len(raw_items) <= 64 or len(raw_selected) > 64:
            raise ValueError("Multi-select snapshot exceeds its item or selection limit.")
        rows = tuple(raw_items[:65])
        selected = tuple(raw_selected[:65])
        if not 1 <= len(rows) <= 64 or len(selected) > 64:
            raise ValueError("Multi-select snapshot exceeds its item or selection limit.")
        items: dict[int, str] = {}
        for row in rows:
            if type(row) is not list:
                raise TypeError("Multi-select snapshot item pairs must be plain lists.")
            if len(row) != 2:
                raise ValueError("Multi-select snapshot item pairs need exactly two entries.")
            pair = tuple(row[:3])
            if len(pair) != 2:
                raise ValueError("Multi-select snapshot item pairs need exactly two entries.")
            item_id = _item_id(pair[0])
            label = pair[1]
            if type(label) is not str:
                raise TypeError("Multi-select labels must be plain strings.")
            if item_id in items:
                raise ValueError("Multi-select snapshot item IDs must be unique.")
            items[item_id] = label
        selected_ids = tuple(_item_id(item) for item in selected)
        return cls(items, namespace=namespace, revision=revision, selected=selected_ids,
                   minimum=low, maximum=high, columns=columns)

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

    def pages(
        self, *, navigation_namespace: str, page_size: int = 8,
        previous_text: str = "‹", next_text: str = "›",
    ) -> InlineMultiSelectPages:
        """Capture immutable pages of the current global selection snapshot.

        Preserve normal selection wire data, markers, item order and columns.
        Navigation uses a distinct namespace with this menu's exact revision.
        Toggle through the original menu and rebuild pages from the returned
        new snapshot; browsing itself never changes selected IDs or readiness.
        """
        return InlineMultiSelectPages._create(
            self, navigation_namespace=navigation_namespace, page_size=page_size,
            previous_text=previous_text, next_text=next_text,
        )

    def replace_selection(self, selected: tuple[int, ...], *, next_revision: int) -> Self:
        """Preset or clear selected IDs in a new menu at an explicit newer revision.

        Preserve the existing options, order, namespace, columns and effective
        count limits. The native selection checks reject duplicates, unknown
        IDs and selections over the maximum. An empty or below-minimum
        selection remains editable but may not be ready. Earlier callbacks
        are stale at the new revision. No remote edit or authorization occurs.
        """
        if type(next_revision) is not int:
            raise TypeError("Next multi-select revision must be an integer.")
        if next_revision <= self._codec.revision:
            raise ValueError("Next multi-select revision must be strictly higher.")
        return type(self)(
            dict(self._options), namespace=self._codec.namespace, revision=next_revision,
            selected=selected, minimum=self._minimum, maximum=self._maximum, columns=self._columns,
        )

    def replace_items(self, items: dict[int, str], *, next_revision: int) -> Self:
        """Replace labels and order while retaining all selected IDs and bounds.

        The new options cannot drop a selected item or violate the previous
        effective count limits. The next revision must be strictly greater
        so old callbacks decode as stale, not as choices in this menu.
        """
        if type(next_revision) is not int:
            raise TypeError("Next multi-select revision must be an integer.")
        if next_revision <= self._codec.revision:
            raise ValueError("Next multi-select revision must be strictly higher.")
        return type(self)(
            items, namespace=self._codec.namespace, revision=next_revision,
            selected=self._selected, minimum=self._minimum, maximum=self._maximum, columns=self._columns,
        )

    def replace_catalog_items(
        self, catalog: LocaleCatalog, items: dict[int, str], *,
        next_revision: int, language_code: object = None,
    ) -> Self:
        """Refresh or reorder localized labels at an explicit newer revision.

        Use the same catalog resolution as from_catalog(). Preserve the
        namespace, selected IDs, effective selection bounds and columns;
        selected order follows the supplied option order. Earlier callbacks
        become stale. The existing menu remains unchanged if a key, label,
        selection, count, revision or render budget is invalid.
        """
        if type(next_revision) is not int:
            raise TypeError("Next multi-select revision must be an integer.")
        if next_revision <= self._codec.revision:
            raise ValueError("Next multi-select revision must be strictly higher.")
        labels = _catalog_labels(catalog, items, language_code=language_code)
        return self.replace_items(labels, next_revision=next_revision)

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

    def __reduce_ex__(self, protocol: object) -> NoReturn:
        raise TypeError("InlineMultiSelect cannot be serialized.")

    def __setstate__(self, state: object) -> NoReturn:
        raise TypeError("InlineMultiSelect cannot be restored.")


@dataclass(frozen=True, slots=True, init=False)
class InlineMultiSelectPage:
    """Immutable one-based page metadata and a fresh native keyboard."""

    number: int
    page_count: int
    item_ids: tuple[int, ...] = field(repr=False)
    selected_ids: tuple[int, ...] = field(repr=False)
    _rows: tuple[tuple[tuple[str, str], ...], ...] = field(repr=False)

    def __init__(self) -> None:
        raise TypeError("Use InlineMultiSelectPages.page() to obtain a page.")

    @classmethod
    def _create(
        cls, number: int, page_count: int, item_ids: tuple[int, ...],
        selected_ids: tuple[int, ...], keyboard: InlineKeyboard,
    ) -> Self:
        # Validate every native page, including navigation row and bytes.
        validated = InlineKeyboard.from_dict(keyboard.to_dict())
        rows: list[tuple[tuple[str, str], ...]] = []
        for row in validated._rows:
            entries: list[tuple[str, str]] = []
            for button in row.buttons:
                data = button.callback_data
                assert data is not None
                entries.append((button.text, data))
            rows.append(tuple(entries))
        page = object.__new__(cls)
        object.__setattr__(page, "number", number)
        object.__setattr__(page, "page_count", page_count)
        object.__setattr__(page, "item_ids", item_ids)
        object.__setattr__(page, "selected_ids", selected_ids)
        object.__setattr__(page, "_rows", tuple(rows))
        return page

    def keyboard(self) -> InlineKeyboard:
        """Build a fresh local layout, never sharing mutable keyboard objects."""
        return InlineKeyboard(*(InlineRow(*(InlineButton.callback(text, data) for text, data in row))
                                for row in self._rows))

    def __copy__(self) -> Self:
        return self

    def __deepcopy__(self, memo: object) -> Self:
        return self

    def __reduce_ex__(self, protocol: object) -> NoReturn:
        raise TypeError("Multi-select pages cannot be serialized.")

    def __setstate__(self, state: object) -> NoReturn:
        raise TypeError("Multi-select pages cannot be restored.")


@dataclass(frozen=True, slots=True, init=False, repr=False)
class InlineMultiSelectPages:
    """Immutable local pages of a caller-owned multi-select snapshot.

    The page set has no current page and does not mutate selections. All
    selection callbacks remain those of the original menu, including its
    revision; the separate navigation codec uses the same revision. After
    toggling, build pages from the new menu to mark old navigation and
    selection data stale. Readiness and selection limits are always global.
    No implicit routing, actor/target check, authorization, acknowledgement,
    edit, state persistence or I/O occurs.
    """

    _pages: tuple[InlineMultiSelectPage, ...] = field(repr=False)
    _codec: CallbackRevision = field(repr=False)

    def __init__(self) -> None:
        raise TypeError("Use InlineMultiSelect.pages() to obtain a page set.")

    @classmethod
    def _create(
        cls, menu: InlineMultiSelect, *, navigation_namespace: str,
        page_size: int, previous_text: str, next_text: str,
    ) -> Self:
        if type(menu) is not InlineMultiSelect:
            raise TypeError("Multi-select pages require a native InlineMultiSelect.")
        if type(page_size) is not int:
            raise TypeError("Multi-select page_size must be an integer.")
        if not 1 <= page_size <= _MAX_ITEMS:
            raise ValueError("Multi-select page_size must be between 1 and 64.")
        if type(navigation_namespace) is not str:
            raise TypeError("Multi-select navigation namespace must be a plain string.")
        if navigation_namespace == menu.namespace:
            raise ValueError("Multi-select item and navigation namespaces must be distinct.")
        count = (len(menu._options) + page_size - 1) // page_size
        codec = CallbackRevision(navigation_namespace, revision=menu.revision, minimum=1, maximum=count)
        buttons = tuple(button for row in menu.keyboard()._rows for button in row.buttons)
        chosen = set(menu.selected)
        pages: list[InlineMultiSelectPage] = []
        for number in range(1, count + 1):
            keyboard = InlineKeyboard.paginate_revisioned(
                buttons, codec=codec, page=number, page_size=page_size,
                columns=menu._columns, previous_text=previous_text, next_text=next_text,
            )
            start = (number - 1) * page_size
            item_ids = tuple(item_id for item_id, _ in menu._options[start:start + page_size])
            selected = tuple(item_id for item_id in item_ids if item_id in chosen)
            pages.append(InlineMultiSelectPage._create(number, count, item_ids, selected, keyboard))
        result = object.__new__(cls)
        object.__setattr__(result, "_pages", tuple(pages))
        object.__setattr__(result, "_codec", codec)
        return result

    @property
    def page_count(self) -> int:
        return len(self._pages)

    @property
    def revision(self) -> int:
        return self._codec.revision

    def __repr__(self) -> str:
        return f"InlineMultiSelectPages(pages={self.page_count})"

    def page(self, number: int = 1) -> InlineMultiSelectPage:
        """Retrieve one immutable page; invalid page numbers are rejected."""
        if type(number) is not int:
            raise TypeError("Multi-select page number must be an integer.")
        if not 1 <= number <= self.page_count:
            raise ValueError("Multi-select page is outside the available range.")
        return self._pages[number - 1]

    def decode_navigation(self, data: object) -> CallbackRevisionResult:
        """Decode navigation revision/range only; not actor or target."""
        return self._codec.decode(data)

    def __copy__(self) -> Self:
        return self

    def __deepcopy__(self, memo: object) -> Self:
        return self

    def __reduce_ex__(self, protocol: object) -> NoReturn:
        raise TypeError("Multi-select page sets cannot be serialized.")

    def __setstate__(self, state: object) -> NoReturn:
        raise TypeError("Multi-select page sets cannot be restored.")
