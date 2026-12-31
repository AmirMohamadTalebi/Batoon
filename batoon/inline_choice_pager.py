"""Bounded immutable callback-choice pages with explicit revisioned navigation."""
from dataclasses import dataclass, field
from itertools import islice
from typing import NoReturn, Self, cast

from .callback_revision import CallbackRevision, CallbackRevisionResult
from .inline_keyboard_snapshot import _MAX_BUTTONS, _MAX_STRING_CHARS, _MAX_TOTAL_BYTES
from .keyboard import (
    InlineButton, InlineKeyboard, InlineRow, _check_button_text,
    _check_callback_namespace, callback_value,
)

_Choice = tuple[str, str]
_Pairs = list[_Choice] | tuple[_Choice, ...]
_Choices = dict[str, str] | _Pairs
_Button = tuple[str, str]
_Rows = tuple[tuple[_Button, ...], ...]


def _label(value: object) -> str:
    if type(value) is not str:
        raise TypeError("Inline choice pager labels must be plain strings.")
    if not 1 <= len(value) <= _MAX_STRING_CHARS or not value.strip():
        raise ValueError("Inline choice pager labels must contain bounded, nonblank text.")
    _check_button_text(value, "Inline choice pager label")
    return value


def _keyboard(rows: _Rows) -> InlineKeyboard:
    return InlineKeyboard(*(InlineRow(*(InlineButton.callback(text, data) for text, data in row))
                            for row in rows))


@dataclass(frozen=True, slots=True, init=False)
class InlineChoicePage:
    """Immutable 1-based page metadata; keyboard() returns a fresh native layout."""

    number: int
    page_count: int
    item_keys: tuple[str, ...] = field(repr=False)
    _rows: _Rows = field(repr=False)

    def __init__(self) -> None:
        raise TypeError("Use InlineChoicePager.page() to obtain a page.")

    @classmethod
    def _create(
        cls, number: int, page_count: int, item_keys: tuple[str, ...], rows: _Rows,
    ) -> Self:
        # Enforce the existing typed snapshot budgets, including navigation
        # buttons/row and actual rendered callback bytes, before exposing pages.
        InlineKeyboard.from_dict(_keyboard(rows).to_dict())
        page = object.__new__(cls)
        object.__setattr__(page, "number", number)
        object.__setattr__(page, "page_count", page_count)
        object.__setattr__(page, "item_keys", item_keys)
        object.__setattr__(page, "_rows", rows)
        return page

    def keyboard(self) -> InlineKeyboard:
        """Create fresh buttons/rows, never sharing caller-mutable layout objects."""
        return _keyboard(self._rows)

    def __copy__(self) -> Self:
        return self

    def __deepcopy__(self, memo: object) -> Self:
        return self

    def __reduce_ex__(self, protocol: object) -> NoReturn:
        raise TypeError("Inline choice pages cannot be serialized.")

    def __setstate__(self, state: object) -> NoReturn:
        raise TypeError("Inline choice pages cannot be restored.")


@dataclass(frozen=True, slots=True, init=False)
class InlineChoicePager:
    """Capture an ordered developer-owned choice list and build local pages.

    Use 1–256 key/label pairs in a plain dictionary or a plain list/tuple of
    two-string tuples. Duplicate keys in explicit pairs are rejected; a Python
    dictionary has already collapsed duplicate keys before this call. Equal
    labels with distinct keys are permitted. Item callbacks use stable
    item_namespace:key data on every page. Navigation uses a distinct
    navigation_namespace:revision:page codec, with explicit caller-chosen
    revision and 1-based pages. Revision applies to navigation only.

    All pages are prevalidated under native InlineKeyboard snapshot limits and
    all item labels/callback data together fit 512 KiB UTF-8. There is no
    current-page state, automatic send/edit, persistence, actor/target check
    or authorization. A page or decoded selection is not proof of a real tap,
    current existence or remote service acceptance.
    """

    _pages: tuple[InlineChoicePage, ...] = field(repr=False)
    _keys: frozenset[str] = field(repr=False)
    _item_namespace: str = field(repr=False)
    _codec: CallbackRevision = field(repr=False)

    def __init__(
        self, choices: _Choices, *, item_namespace: str,
        navigation_namespace: str, revision: int,
        page_size: int = 8, columns: int = 2,
        previous_text: str = "‹", next_text: str = "›",
    ) -> None:
        if hasattr(self, "_pages"):
            raise TypeError("InlineChoicePager cannot be initialized more than once.")
        _check_callback_namespace(item_namespace)
        _check_callback_namespace(navigation_namespace)
        if item_namespace == navigation_namespace:
            raise ValueError("Inline choice item and navigation namespaces must be distinct.")
        if type(page_size) is not int or type(columns) is not int:
            raise TypeError("Inline choice page_size and columns must be integers.")
        if not 1 <= page_size <= _MAX_BUTTONS or not 1 <= columns <= InlineRow.MAX_BUTTONS:
            raise ValueError("Inline choice page_size or columns is outside the supported range.")
        previous, following = _label(previous_text), _label(next_text)
        if type(choices) not in (dict, list, tuple):
            raise TypeError("Inline choices must be a plain dictionary, list or tuple.")
        if not 1 <= len(choices) <= _MAX_BUTTONS:
            raise ValueError("Inline choice pager requires between 1 and 256 items.")
        if type(choices) is dict:
            entries = tuple(islice(choices.items(), _MAX_BUTTONS + 1))
        else:
            entries = tuple(cast(_Pairs, choices)[:_MAX_BUTTONS + 1])
        if not 1 <= len(entries) <= _MAX_BUTTONS:
            raise ValueError("Inline choice pager requires between 1 and 256 items.")
        count = (len(entries) + page_size - 1) // page_size
        codec = CallbackRevision(navigation_namespace, revision=revision, minimum=1, maximum=count)
        keys: set[str] = set()
        copied: list[tuple[str, str, str]] = []
        total = 0
        for pair in entries:
            if type(pair) is not tuple or len(pair) != 2:
                raise TypeError("Inline choice pairs must be two-string tuples.")
            key, raw_label = pair
            if type(key) is not str:
                raise TypeError("Inline choice keys must be plain strings.")
            if not 1 <= len(key) <= 64 or not key.strip():
                raise ValueError("Inline choice keys must contain bounded, nonblank text.")
            if key in keys:
                raise ValueError("Inline choice keys must be distinct.")
            label = _label(raw_label)
            button = InlineButton.callback_group(label, item_namespace, key)
            data = button.callback_data
            assert data is not None
            total += len(label.encode("utf-8")) + len(data.encode("utf-8"))
            if total > _MAX_TOTAL_BYTES:
                raise ValueError("Inline choice labels and data exceed the total UTF-8 limit.")
            keys.add(key)
            copied.append((key, label, data))

        pages: list[InlineChoicePage] = []
        for number in range(1, count + 1):
            start = (number - 1) * page_size
            visible = copied[start:start + page_size]
            buttons = tuple((label, data) for _, label, data in visible)
            rows = tuple(buttons[index:index + columns] for index in range(0, len(buttons), columns))
            navigation: list[_Button] = []
            if number > 1:
                navigation.append((previous, codec.encode(number - 1)))
            if number < count:
                navigation.append((following, codec.encode(number + 1)))
            if navigation:
                rows = (*rows, tuple(navigation))
            pages.append(InlineChoicePage._create(number, count, tuple(key for key, _, _ in visible), rows))
        object.__setattr__(self, "_pages", tuple(pages))
        object.__setattr__(self, "_keys", frozenset(keys))
        object.__setattr__(self, "_item_namespace", item_namespace)
        object.__setattr__(self, "_codec", codec)

    @property
    def page_count(self) -> int:
        return len(self._pages)

    @property
    def item_count(self) -> int:
        return len(self._keys)

    @property
    def revision(self) -> int:
        return self._codec.revision

    def __repr__(self) -> str:
        return f"InlineChoicePager(items={self.item_count}, pages={self.page_count})"

    def page(self, number: int = 1) -> InlineChoicePage:
        """Retrieve an immutable page; out-of-range numbers raise ValueError."""
        if type(number) is not int:
            raise TypeError("Inline choice page number must be an integer.")
        if not 1 <= number <= self.page_count:
            raise ValueError("Inline choice page is outside the available range.")
        return self._pages[number - 1]

    def decode_navigation(self, data: object) -> CallbackRevisionResult:
        """Check navigation namespace, revision and page bounds, not actor/target."""
        return self._codec.decode(data)

    def decode_item(self, data: object) -> str | None:
        """Return an exact key in the configured list, otherwise None.

        Item data is not revisioned. Membership is for the whole snapshot,
        not proof the user saw this page or is authorized to select the item.
        """
        value = callback_value(data, namespace=self._item_namespace)
        return value if value is not None and value in self._keys else None

    def __copy__(self) -> Self:
        return self

    def __deepcopy__(self, memo: object) -> Self:
        return self

    def __reduce_ex__(self, protocol: object) -> NoReturn:
        raise TypeError("Inline choice pagers cannot be serialized.")

    def __setstate__(self, state: object) -> NoReturn:
        raise TypeError("Inline choice pagers cannot be restored.")
