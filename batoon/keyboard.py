from collections.abc import Sequence
from dataclasses import dataclass, field
from itertools import islice
from typing import TYPE_CHECKING, ClassVar, Literal, Self, TypeVar
from urllib.parse import urlsplit

from .locale import LocaleCatalog

if TYPE_CHECKING:
    from .callback_revision import CallbackRevision


ButtonStyle = Literal["primary", "success", "danger"]
_ButtonPayload = dict[str, str | dict[str, str]]
_CALLBACK_DATA_MAX_BYTES = 64


def _check_web_app_url(value: str) -> None:
    if not isinstance(value, str):
        raise TypeError("A mini app URL must be a string.")
    try:
        # URL parsing alone accepts some invalid Unicode in path/query fields.
        # Reject it here rather than failing later during request serialization.
        str.encode(value, "utf-8")
        url = urlsplit(value)
        valid = (
            url.scheme == "https" and bool(url.hostname)
            and not any(char.isspace() or ord(char) < 32 or ord(char) == 127 for char in value)
        )
        # Reading port also rejects malformed or out-of-range port values.
        _ = url.port
    except ValueError:
        valid = False
    if not valid:
        raise ValueError("A mini app requires a valid HTTPS URL.")


def _check_callback_data(data: str) -> None:
    if not isinstance(data, str):
        raise TypeError("Inline callback data must be a string.")
    if not 1 <= str.__len__(data) <= _CALLBACK_DATA_MAX_BYTES:
        raise ValueError("Inline callback data must contain 1 to 64 UTF-8 bytes.")
    if type(data) is str and data.isascii():
        return  # Its validated character count is also its UTF-8 byte count.
    try:
        byte_size = len(str.encode(data, "utf-8"))
    except UnicodeEncodeError:
        byte_size = None
    if byte_size is None:
        raise ValueError("Inline callback data must contain valid UTF-8 text.")
    if byte_size > _CALLBACK_DATA_MAX_BYTES:
        raise ValueError("Inline callback data must contain 1 to 64 UTF-8 bytes.")


def _check_callback_namespace(namespace: str) -> None:
    if type(namespace) is not str:
        raise TypeError("Callback namespace must be a string.")
    if len(namespace) > _CALLBACK_DATA_MAX_BYTES - 2:
        raise ValueError("Callback namespace must fit within 62 UTF-8 bytes.")
    if not namespace.strip() or ":" in namespace:
        raise ValueError("Callback namespace must be nonblank and cannot contain ':'.")
    try:
        _check_callback_data(f"{namespace}:x")
    except ValueError:
        raise ValueError("Callback namespace must be valid UTF-8 text within 62 bytes.") from None


def callback_value(data: object, *, namespace: str) -> str | None:
    """Extract the unchanged value of a valid grouped callback, without trusting or dispatching it."""
    _check_callback_namespace(namespace)
    if not isinstance(data, str):
        return None
    try:
        _check_callback_data(data)
    except ValueError:
        return None
    prefix, separator, value = str.partition(data, ":")
    if separator and prefix == namespace and value:
        return value
    return None


def callback_int(data: object, *, namespace: str, minimum: int, maximum: int) -> int | None:
    """Parse a grouped callback's canonical decimal value within inclusive bounds.

    Match the spelling produced by callback_group(..., value=int) and pagination.
    Invalid incoming data returns None. This does not authorize the click or
    establish that the referenced page/item is still available.
    """
    if type(minimum) is not int or type(maximum) is not int:
        raise TypeError("Callback integer bounds must be integers.")
    if minimum > maximum:
        raise ValueError("Callback integer minimum must not exceed maximum.")
    value = callback_value(data, namespace=namespace)
    if value is None:
        return None
    negative = value.startswith("-")
    digits = value[1:] if negative else value
    if not digits.isascii() or not digits.isdecimal():
        return None
    if digits.startswith("0") and (negative or len(digits) > 1):
        return None
    # callback_value has bounded the complete UTF-8 data to 64 bytes.
    number = int(value)
    return number if minimum <= number <= maximum else None


def _check_button_text(value: object, label: str) -> None:
    if not isinstance(value, str):
        raise TypeError(f"{label} must be a string.")
    if type(value) is str and value.isascii():
        return
    try:
        str.encode(value, "utf-8")
    except UnicodeEncodeError:
        pass
    else:
        return
    raise ValueError(f"{label} must be valid UTF-8 text.")


def _check_copy_text(value: str) -> None:
    if not isinstance(value, str):
        raise TypeError("Copy text must be a string.")
    if not 1 <= str.__len__(value) <= 256:
        raise ValueError("Copy text must contain between 1 and 256 characters.")
    if type(value) is str and value.isascii():
        return
    try:
        str.encode(value, "utf-8")
    except UnicodeEncodeError:
        pass
    else:
        return
    raise ValueError("Copy text must contain valid Unicode.")


@dataclass(frozen=True, slots=True)
class InlineButton:
    """An inline button. Its label and action payload are omitted from repr()."""

    text: str = field(repr=False)
    callback_data: str | None = field(default=None, repr=False)
    url: str | None = field(default=None, repr=False)
    copy_value: str | None = field(default=None, repr=False)
    web_app_url: str | None = field(default=None, repr=False)
    is_disabled: bool = False
    style: ButtonStyle | None = None

    def __post_init__(self) -> None:
        _check_button_text(self.text, "Inline button text")
        if type(self.is_disabled) is not bool:
            raise TypeError("Inline button is_disabled must be a boolean.")
        actions = (
            self.callback_data is not None, self.url is not None, self.copy_value is not None,
            self.web_app_url is not None, self.is_disabled,
        )
        if sum(actions) != 1:
            raise ValueError("An inline button needs exactly one action.")
        if self.style is not None and self.style not in ("primary", "success", "danger"):
            raise ValueError("Button style must be primary, success, or danger.")
        if self.callback_data is not None:
            _check_callback_data(self.callback_data)
        if self.url is not None:
            _check_button_text(self.url, "Inline link URL")
            if not str.strip(self.url):
                raise ValueError("Inline link URL cannot be blank.")
        if self.copy_value is not None:
            _check_copy_text(self.copy_value)
        if self.web_app_url is not None:
            _check_web_app_url(self.web_app_url)

    @classmethod
    def callback(cls, text: str, data: str, *, style: ButtonStyle | None = None) -> Self:
        if data is None:
            raise TypeError("Inline callback data must be a string.")
        return cls(text, callback_data=data, style=style)

    @classmethod
    def callback_group(
        cls, text: str, namespace: str, value: str | int, *, style: ButtonStyle | None = None,
    ) -> Self:
        """Build a button with literal namespace:value data; no route is registered."""
        _check_callback_namespace(namespace)
        if type(value) is int:
            # Even a 64-digit decimal cannot require this many bits. Avoid converting giant IDs.
            if value.bit_length() > _CALLBACK_DATA_MAX_BYTES * 4:
                raise ValueError("Inline callback data must contain 1 to 64 UTF-8 bytes.")
            suffix = str(value)
        elif isinstance(value, str):
            if str.__len__(value) > _CALLBACK_DATA_MAX_BYTES:
                raise ValueError("Inline callback data must contain 1 to 64 UTF-8 bytes.")
            suffix = str.__str__(value)
        else:
            raise TypeError("Grouped callback value must be a string or integer.")
        if not suffix:
            raise ValueError("Grouped callback value cannot be empty.")
        if len(namespace) + 1 + len(suffix) > _CALLBACK_DATA_MAX_BYTES:
            raise ValueError("Inline callback data must contain 1 to 64 UTF-8 bytes.")
        return cls.callback(text, f"{namespace}:{suffix}", style=style)

    @classmethod
    def link(cls, text: str, url: str, *, style: ButtonStyle | None = None) -> Self:
        if url is None:
            raise TypeError("Inline link URL must be a string.")
        return cls(text, url=url, style=style)

    @classmethod
    def copy_text(cls, text: str, value: str, *, style: ButtonStyle | None = None) -> Self:
        if value is None:
            raise TypeError("Copy text must be a string.")
        return cls(text, copy_value=value, style=style)

    @classmethod
    def web_app(cls, text: str, url: str, *, style: ButtonStyle | None = None) -> Self:
        if url is None:
            raise TypeError("A mini app URL must be a string.")
        return cls(text, web_app_url=url, style=style)

    @classmethod
    def disabled(cls, text: str) -> Self:
        return cls(text, is_disabled=True)

    def to_dict(self) -> _ButtonPayload:
        payload: _ButtonPayload = {"text": self.text}
        if self.callback_data is not None:
            payload["callback_data"] = self.callback_data
        elif self.url is not None:
            payload["url"] = self.url
        elif self.copy_value is not None:
            payload["copy_text"] = {"text": self.copy_value}
        elif self.web_app_url is not None:
            payload["web_app"] = {"url": self.web_app_url}
        else:
            payload["disabled"] = {}
        if self.style is not None:
            payload["style"] = self.style
        return payload


@dataclass(frozen=True, slots=True)
class InlineRow:
    MAX_BUTTONS: ClassVar[int] = 4
    buttons: tuple[InlineButton, ...]

    def __init__(self, *buttons: InlineButton) -> None:
        if any(not isinstance(button, InlineButton) for button in buttons):
            raise TypeError("An inline row accepts only InlineButton objects.")
        if not 1 <= len(buttons) <= self.MAX_BUTTONS:
            raise ValueError(f"An inline row needs 1 to {self.MAX_BUTTONS} buttons.")
        object.__setattr__(self, "buttons", buttons)

    def to_list(self) -> list[_ButtonPayload]:
        return [button.to_dict() for button in self.buttons]


def _snapshot_pagination_items(items: Sequence[InlineButton], *, label: str) -> tuple[InlineButton, ...]:
    if type(items) is not list and type(items) is not tuple:
        raise TypeError(f"{label} items must be a plain list or tuple.")
    if len(items) > 256:
        raise ValueError(f"{label} accepts at most 256 items.")
    flat = tuple(items[:257])
    if len(flat) > 256:
        raise ValueError(f"{label} accepts at most 256 items.")
    return flat


def _validate_pagination_namespace(items: tuple[InlineButton, ...], *, namespace: str, label: str) -> None:
    prefix = namespace + ":"
    for button in items:
        if type(button) is not InlineButton:
            raise TypeError(f"{label} requires native InlineButton items.")
        try:
            data = button.callback_data
        except AttributeError:
            raise ValueError(f"{label} requires initialized buttons.") from None
        if data is not None:
            _check_callback_data(data)
            if str.__str__(data).startswith(prefix):
                raise ValueError("An item callback cannot use the navigation namespace.")


_LayoutButton = TypeVar("_LayoutButton")
_MAX_LAYOUT_ROWS = 64
_MAX_LAYOUT_BUTTONS = 256


def _relayout_rows(
    flat: list[_LayoutButton], rows: tuple[tuple[int, ...], ...], *, max_columns: int,
) -> tuple[tuple[_LayoutButton, ...], ...]:
    """Require a complete, bounded permutation of position indices."""
    if len(rows) > _MAX_LAYOUT_ROWS:
        raise ValueError("Keyboard relayout requires at most 64 rows.")
    selected: set[int] = set()
    result: list[tuple[_LayoutButton, ...]] = []
    for row in rows:
        if type(row) is not tuple:
            raise TypeError("Keyboard relayout rows must be plain tuples of indices.")
        if not 1 <= len(row) <= max_columns:
            raise ValueError("Keyboard relayout row exceeds its button count limits.")
        buttons: list[_LayoutButton] = []
        for index in row:
            if type(index) is not int:
                raise TypeError("Keyboard relayout indices must be plain integers.")
            if not 0 <= index < len(flat) or index in selected:
                raise ValueError("Keyboard relayout requires each original position exactly once.")
            selected.add(index)
            buttons.append(flat[index])
        result.append(tuple(buttons))
    if len(selected) != len(flat):
        raise ValueError("Keyboard relayout requires each original position exactly once.")
    return tuple(result)


class InlineKeyboard:
    def __init__(self, *rows: InlineRow) -> None:
        if any(not isinstance(row, InlineRow) for row in rows):
            raise TypeError("An inline keyboard accepts only InlineRow objects.")
        self._rows = list(rows)

    @classmethod
    def from_dict(cls, payload: object) -> Self:
        """Restore a fresh keyboard from its supported typed to_dict() shape.

        Accept only plain dictionaries/lists with the supported button actions
        and optional style. At most 64 rows, 4 buttons per row, 256 buttons,
        and 512 KiB total UTF-8 text (4096 code points/16 KiB per text field).
        An empty inline keyboard is valid. Invalid or unknown fields fail
        rather than silently falling back to raw wire data. This does not
        accept every possible Bale wire variant, validate service capacity,
        authorize actions, register routes or send anything.
        """
        from .inline_keyboard_snapshot import _parse_inline_rows

        return cls(*_parse_inline_rows(payload))

    @classmethod
    def from_buttons(cls, buttons: Sequence[InlineButton], *, columns: int = 2) -> Self:
        """Group a nonempty flat sequence into rows, preserving input order."""
        if type(columns) is not int:
            raise TypeError("Inline keyboard columns must be an integer.")
        if not 1 <= columns <= InlineRow.MAX_BUTTONS:
            raise ValueError(f"Columns must be between 1 and {InlineRow.MAX_BUTTONS}.")
        if not isinstance(buttons, Sequence) or isinstance(buttons, (str, bytes, bytearray)):
            raise TypeError("Inline keyboard buttons must be a sequence of InlineButton objects.")
        flat = tuple(buttons)
        if not flat:
            raise ValueError("An inline keyboard needs at least one button.")
        return cls(*(InlineRow(*flat[index:index + columns]) for index in range(0, len(flat), columns)))

    @classmethod
    def from_callback_choices(
        cls, choices: dict[str, str], *, namespace: str, columns: int = 2,
    ) -> Self:
        """Lay out ordered callback values and labels, without registering a route.

        Each plain string key is the stable grouped callback value; a label
        can change without changing the wire identifier. Use a plain dictionary
        of 1–256 values and the same columns as from_buttons().
        """
        if type(choices) is not dict:
            raise TypeError("Callback choices must be a plain dictionary.")
        if not 1 <= len(choices) <= 256:
            raise ValueError("Callback choices must contain between 1 and 256 items.")
        _check_callback_namespace(namespace)
        if type(columns) is not int:
            raise TypeError("Inline keyboard columns must be an integer.")
        if not 1 <= columns <= InlineRow.MAX_BUTTONS:
            raise ValueError(f"Columns must be between 1 and {InlineRow.MAX_BUTTONS}.")
        buttons: list[InlineButton] = []
        for value, label in choices.items():
            if type(value) is not str or type(label) is not str:
                raise TypeError("Callback choice values and labels must be plain strings.")
            buttons.append(InlineButton.callback_group(label, namespace, value))
        return cls.from_buttons(buttons, columns=columns)

    @classmethod
    def from_catalog_choices(
        cls, catalog: LocaleCatalog, choices: dict[str, str], *, namespace: str,
        language_code: object = None, columns: int = 2,
    ) -> Self:
        """Lay out stable callback values with labels from an explicit catalog.

        Each dictionary key is a literal grouped callback value and its value
        is a configured catalog text key. Preserve insertion order and the
        native from_callback_choices() count, column and callback-data limits.
        Resolve each label with the existing exact/primary/default fallback;
        require nonblank configured text. Duplicate displayed labels are safe
        to distinguish by their callback data. No route, send or authorization
        occurs, and no language or callback ID is inferred.
        """
        if type(catalog) is not LocaleCatalog:
            raise TypeError("Inline catalog choices require a native LocaleCatalog.")
        if type(choices) is not dict:
            raise TypeError("Callback choices must be a plain dictionary.")
        if not 1 <= len(choices) <= 256:
            raise ValueError("Callback choices must contain between 1 and 256 items.")
        _check_callback_namespace(namespace)
        if type(columns) is not int:
            raise TypeError("Inline keyboard columns must be an integer.")
        if not 1 <= columns <= InlineRow.MAX_BUTTONS:
            raise ValueError(f"Columns must be between 1 and {InlineRow.MAX_BUTTONS}.")

        entries = tuple(islice(choices.items(), 257))
        if not 1 <= len(entries) <= 256:
            raise ValueError("Callback choices must contain between 1 and 256 items.")
        labels: dict[str, str] = {}
        for value, key in entries:
            if type(value) is not str or type(key) is not str:
                raise TypeError("Callback choice values and catalog keys must be plain strings.")
            label = catalog.text(key, language_code=language_code)
            if not label.strip():
                raise ValueError("Inline catalog labels must not be blank.")
            labels[value] = label
        return cls.from_callback_choices(labels, namespace=namespace, columns=columns)

    @classmethod
    def paginate(
        cls, items: Sequence[InlineButton], *, namespace: str, page: int = 1,
        page_size: int = 8, columns: int = 2,
        previous_text: str = "‹", next_text: str = "›",
        strict_namespace: bool = False,
    ) -> Self:
        """Build one 1-based page with optionally customized navigation labels, without I/O.

        With strict_namespace=True a plain list/tuple of up to 256 native items
        is snapshotted and the exact namespace followed by ':' is reserved
        across every page. This is not routing, freshness or authorization.
        The default preserves legacy behavior.
        """
        if type(strict_namespace) is not bool:
            raise TypeError("strict_namespace must be a boolean.")
        if type(namespace) is not str:
            raise TypeError("Pagination namespace must be a string.")
        if not namespace.strip() or ":" in namespace:
            raise ValueError("Pagination namespace must be nonblank and cannot contain ':'.")
        if any(type(value) is not int for value in (page, page_size, columns)):
            raise TypeError("Page, page_size, and columns must be integers.")
        if page < 1 or page_size < 1:
            raise ValueError("Page and page_size must be positive.")
        if not 1 <= columns <= InlineRow.MAX_BUTTONS:
            raise ValueError(f"Columns must be between 1 and {InlineRow.MAX_BUTTONS}.")
        if not isinstance(items, Sequence) or isinstance(items, (str, bytes, bytearray)):
            raise TypeError("Pagination items must be a sequence of InlineButton objects.")
        if strict_namespace:
            flat = _snapshot_pagination_items(items, label="Strict pagination")
            _validate_pagination_namespace(flat, namespace=namespace, label="Strict pagination")
            items = flat

        pages = max(1, (len(items) + page_size - 1) // page_size)
        if page > pages:
            raise ValueError("Page is outside the available range.")
        # Validate navigation configuration even when this page has no arrows.
        for label, value in (("previous_text", previous_text), ("next_text", next_text)):
            _check_button_text(value, label)
            if not str.strip(value):
                raise ValueError(f"{label} must not be blank.")
        # Validate the longest possible page callback, even when this page has no arrows.
        _check_callback_data(f"{namespace}:{pages}")
        start = (page - 1) * page_size
        visible = tuple(items[start:start + page_size])
        rows = [InlineRow(*visible[index:index + columns]) for index in range(0, len(visible), columns)]
        navigation = []
        if page > 1:
            navigation.append(InlineButton.callback(previous_text, f"{namespace}:{page - 1}"))
        if page < pages:
            navigation.append(InlineButton.callback(next_text, f"{namespace}:{page + 1}"))
        if navigation:
            rows.append(InlineRow(*navigation))
        return cls(*rows)

    @classmethod
    def paginate_revisioned(
        cls, items: list[InlineButton] | tuple[InlineButton, ...], *,
        codec: "CallbackRevision", page: int = 1, page_size: int = 8, columns: int = 2,
        previous_text: str = "‹", next_text: str = "›",
    ) -> Self:
        """Build one local page with revisioned previous/next callbacks.

        The caller supplies a codec spanning exactly pages 1..N. Changing
        the revision distinguishes older navigation payloads on decode; this
        does not authorize actions or edit messages or manage current state.
        """
        from .callback_revision import CallbackRevision

        if type(codec) is not CallbackRevision:
            raise TypeError("Revisioned pagination requires a native CallbackRevision.")
        if any(type(value) is not int for value in (page, page_size, columns)):
            raise TypeError("Page, page_size, and columns must be integers.")
        if page < 1 or not 1 <= page_size <= 256:
            raise ValueError("Page must be positive and page_size must be between 1 and 256.")
        if not 1 <= columns <= InlineRow.MAX_BUTTONS:
            raise ValueError(f"Columns must be between 1 and {InlineRow.MAX_BUTTONS}.")
        flat = _snapshot_pagination_items(items, label="Revisioned pagination")
        pages = max(1, (len(flat) + page_size - 1) // page_size)
        if page > pages:
            raise ValueError("Page is outside the available range.")
        try:
            current = CallbackRevision(
                codec.namespace, revision=codec.revision, minimum=codec.minimum, maximum=codec.maximum
            )
        except AttributeError:
            raise ValueError("Revisioned pagination requires an initialized codec.") from None
        if current.minimum != 1 or current.maximum != pages:
            raise ValueError("Revisioned pagination codec bounds must match the available pages.")
        for label in (previous_text, next_text):
            if type(label) is not str:
                raise TypeError("Revisioned pagination labels must be plain strings.")
            if not 1 <= len(label) <= 4096 or not label.strip():
                raise ValueError("Revisioned pagination labels must contain bounded, nonblank text.")
            _check_button_text(label, "Revisioned pagination label")
        _validate_pagination_namespace(flat, namespace=current.namespace, label="Revisioned pagination")
        start = (page - 1) * page_size
        visible = flat[start:start + page_size]
        rows = [InlineRow(*visible[index:index + columns]) for index in range(0, len(visible), columns)]
        navigation = []
        if page > 1:
            navigation.append(InlineButton.callback(previous_text, current.encode(page - 1)))
        if page < pages:
            navigation.append(InlineButton.callback(next_text, current.encode(page + 1)))
        if navigation:
            rows.append(InlineRow(*navigation))
        return cls(*rows)

    @classmethod
    def compose(cls, *sections: "InlineKeyboard") -> Self:
        """Combine separately built inline menus in order without changing them."""
        if any(not isinstance(section, InlineKeyboard) for section in sections):
            raise TypeError("Inline keyboard sections must be InlineKeyboard objects.")
        return cls(*(row for section in sections for row in section._rows))

    def copy(self) -> Self:
        """Make an independent row layout for adding per-conversation buttons."""
        return type(self)(*self._rows)

    def relayout(self, *rows: tuple[int, ...]) -> Self:
        """Reorder existing native buttons by their flattened zero-based positions.

        The plan must include every original position exactly once. For
        example, relayout((0, 2), (1,)) moves the third button beside the first.
        The original keyboard, its labels and actions remain unchanged; only
        the new keyboard's row layout changes. Duplicate button labels or
        callback values are not ambiguous because indices refer to positions.

        This local helper accepts up to 64 original and output rows, 4
        buttons per row and 256 total buttons. An empty source requires
        an empty plan. It neither edits a message nor registers routes.
        """
        if len(self._rows) > _MAX_LAYOUT_ROWS:
            raise ValueError("Keyboard relayout requires at most 64 source rows.")
        flat: list[InlineButton] = []
        for row in self._rows:
            if type(row) is not InlineRow:
                raise TypeError("Keyboard relayout requires native inline rows.")
            if not 1 <= len(row.buttons) <= InlineRow.MAX_BUTTONS:
                raise ValueError("Keyboard relayout source row exceeds its button count limits.")
            for button in row.buttons:
                if type(button) is not InlineButton:
                    raise TypeError("Keyboard relayout requires native inline buttons.")
                flat.append(button)
            if len(flat) > _MAX_LAYOUT_BUTTONS:
                raise ValueError("Keyboard relayout accepts at most 256 source buttons.")
        plan = _relayout_rows(flat, rows, max_columns=InlineRow.MAX_BUTTONS)
        return type(self)(*(InlineRow(*row) for row in plan))

    def disable_callbacks(self, *data: str) -> Self:
        """Return a new layout with every selected literal callback disabled.

        Labels are retained, and the native disabled action replaces callback
        data and style. This does not edit a remote message or prevent old
        callback deliveries; the caller must explicitly edit and validate.
        """
        if len(data) > 256:
            raise ValueError("An inline keyboard accepts at most 256 callback selectors.")
        for value in data:
            if type(value) is not str:
                raise TypeError("Inline callback selectors must be plain strings.")
            _check_callback_data(value)
        if not data:
            return self.copy()
        selected = set(data)
        return type(self)(*(
            InlineRow(*(
                InlineButton.disabled(button.text)
                if button.callback_data is not None
                and str.__str__(button.callback_data) in selected
                else button
                for button in row.buttons
            ))
            for row in self._rows
        ))

    def rename_callbacks(self, labels: dict[str, str]) -> Self:
        """Return a new layout with selected literal callbacks relabeled.

        Keep the original callback data and style. This does not edit a
        remote message, authorize clicks, or invalidate earlier deliveries.
        """
        if type(labels) is not dict:
            raise TypeError("Inline callback labels must be a plain dictionary.")
        if len(labels) > 256:
            raise ValueError("An inline keyboard accepts at most 256 callback labels.")
        selected: dict[str, str] = {}
        total_bytes = 0
        for data, label in labels.items():
            if type(data) is not str or type(label) is not str:
                raise TypeError("Inline callback keys and labels must be plain strings.")
            _check_callback_data(data)
            if len(label) > 4096:
                raise ValueError("An inline callback label exceeds the text limit.")
            _check_button_text(label, "Inline callback label")
            total_bytes += len(data.encode("utf-8")) + len(label.encode("utf-8"))
            if total_bytes > 512 * 1024:
                raise ValueError("Inline callback labels exceed the total text limit.")
            selected[data] = label
        if not selected:
            return self.copy()

        def rename(button: InlineButton) -> InlineButton:
            callback = button.callback_data
            if callback is None:
                return button
            key = str.__str__(callback)
            if key not in selected:
                return button
            return InlineButton.callback(selected[key], callback, style=button.style)

        return type(self)(*(
            InlineRow(*(rename(button) for button in row.buttons))
            for row in self._rows
        ))

    def remove_callbacks(self, *data: str) -> Self:
        """Return a new layout without selected literal callback buttons.

        Drop rows that become empty. This does not edit a remote message
        or prevent delivery of an earlier callback.
        """
        if len(data) > 256:
            raise ValueError("An inline keyboard accepts at most 256 callback selectors.")
        for value in data:
            if type(value) is not str:
                raise TypeError("Inline callback selectors must be plain strings.")
            _check_callback_data(value)
        if not data:
            return self.copy()
        selected = set(data)
        rows = []
        for row in self._rows:
            buttons = tuple(
                button for button in row.buttons
                if button.callback_data is None
                or str.__str__(button.callback_data) not in selected
            )
            if buttons:
                rows.append(InlineRow(*buttons))
        return type(self)(*rows)

    def replace_callbacks(self, replacements: dict[str, InlineButton]) -> Self:
        """Return a new layout replacing selected literal callback buttons.

        Each replacement is a detached, validated native button. Matching
        uses the original layout only; replacements are not applied recursively.
        This does not edit a remote message or invalidate old callbacks.
        """
        if type(replacements) is not dict:
            raise TypeError("Inline callback replacements must be a plain dictionary.")
        if len(replacements) > 256:
            raise ValueError("An inline keyboard accepts at most 256 callback replacements.")
        selected: dict[str, InlineButton] = {}
        total_bytes = 0
        for data, button in replacements.items():
            if len(selected) >= 256:
                raise ValueError("An inline keyboard accepts at most 256 callback replacements.")
            if type(data) is not str:
                raise TypeError("Inline callback selectors must be plain strings.")
            _check_callback_data(data)
            if type(button) is not InlineButton:
                raise TypeError("Inline callback replacements must be native InlineButton objects.")
            try:
                text, callback, url, copy_value, web_app, disabled, style = (
                    button.text, button.callback_data, button.url, button.copy_value,
                    button.web_app_url, button.is_disabled, button.style,
                )
            except AttributeError:
                initialized = False
            else:
                initialized = True
            if not initialized:
                raise ValueError("Inline callback replacement is not initialized.")
            if type(text) is not str or type(disabled) is not bool:
                raise TypeError("Inline callback replacement has invalid field types.")
            total_bytes += len(data.encode("utf-8"))
            for value in (text, callback, url, copy_value, web_app, style):
                if value is None:
                    continue
                if type(value) is not str:
                    raise TypeError("Inline callback replacement text must be plain strings.")
                if len(value) > 4096:
                    raise ValueError("Inline callback replacement exceeds its text limit.")
                _check_button_text(value, "Inline callback replacement text")
                total_bytes += len(value.encode("utf-8"))
                if total_bytes > 512 * 1024:
                    raise ValueError("Inline callback replacements exceed the total text limit.")
            selected[data] = InlineButton(text, callback_data=callback, url=url,
                                          copy_value=copy_value, web_app_url=web_app,
                                          is_disabled=disabled, style=style)
        if not selected:
            return self.copy()

        def replace(button: InlineButton) -> InlineButton:
            callback = button.callback_data
            return button if callback is None else selected.get(str.__str__(callback), button)

        return type(self)(*(
            InlineRow(*(replace(button) for button in row.buttons))
            for row in self._rows
        ))

    def row(self, *buttons: InlineButton) -> Self:
        self._rows.append(InlineRow(*buttons))
        return self

    def to_dict(self) -> dict[str, list[list[_ButtonPayload]]]:
        return {"inline_keyboard": [row.to_list() for row in self._rows]}


_ReplyButtonPayload = dict[str, str | bool | dict[str, str]]


def _check_reply_button_text(text: str) -> None:
    _check_button_text(text, "Reply keyboard button text")
    if not str.strip(text):
        raise ValueError("Reply keyboard button text cannot be empty.")


@dataclass(frozen=True, slots=True)
class KeyboardButton:
    """A Bale reply button. Its label and web app URL are omitted from repr()."""

    text: str = field(repr=False)
    request_contact: bool = False
    request_location: bool = False
    web_app_url: str | None = field(default=None, repr=False)
    style: ButtonStyle | None = None

    def __post_init__(self) -> None:
        _check_reply_button_text(self.text)
        if not isinstance(self.request_contact, bool) or not isinstance(self.request_location, bool):
            raise TypeError("Reply keyboard request flags must be boolean.")
        if self.request_contact + self.request_location + (self.web_app_url is not None) > 1:
            raise ValueError("A reply keyboard button accepts at most one special action.")
        if self.style is not None and self.style not in ("primary", "success", "danger"):
            raise ValueError("Button style must be primary, success, or danger.")
        if self.web_app_url is not None:
            _check_web_app_url(self.web_app_url)

    @classmethod
    def contact(cls, text: str, *, style: ButtonStyle | None = None) -> Self:
        return cls(text, request_contact=True, style=style)

    @classmethod
    def location(cls, text: str, *, style: ButtonStyle | None = None) -> Self:
        return cls(text, request_location=True, style=style)

    @classmethod
    def web_app(cls, text: str, url: str, *, style: ButtonStyle | None = None) -> Self:
        if url is None:
            raise TypeError("A mini app URL must be a string.")
        return cls(text, web_app_url=url, style=style)

    def to_dict(self) -> _ReplyButtonPayload:
        payload: _ReplyButtonPayload = {"text": self.text}
        if self.request_contact:
            payload["request_contact"] = True
        if self.request_location:
            payload["request_location"] = True
        if self.web_app_url is not None:
            payload["web_app"] = {"url": self.web_app_url}
        if self.style is not None:
            payload["style"] = self.style
        return payload


_ReplyButton = str | KeyboardButton


class ReplyKeyboardMarkup:
    """Build a custom keyboard displayed instead of the conversation keyboard."""

    def __init__(self, *rows: Sequence[_ReplyButton]) -> None:
        self._rows: list[tuple[_ReplyButton, ...]] = []
        for row in rows:
            if isinstance(row, (str, bytes, bytearray)) or not isinstance(row, Sequence):
                raise TypeError("A reply keyboard row must be a sequence of buttons.")
            self.row(*row)

    @classmethod
    def from_dict(cls, payload: object) -> Self:
        """Restore the supported typed reply keyboard to_dict() shape.

        Plain text and typed buttons stay distinct. Accept only the known
        contact/location/web-app actions and optional styles; validate 1..64
        rows, 1..64 buttons per row, 256 total buttons, 4096 code points/16 KiB
        per text value and 512 KiB total UTF-8 text. This is a local typed
        restoration limit, not a promise of service capacity or authorization.
        """
        from .reply_keyboard_snapshot import _parse_reply_rows

        return cls(*_parse_reply_rows(payload))

    @classmethod
    def from_buttons(cls, buttons: Sequence[_ReplyButton], *, columns: int = 2) -> Self:
        """Group a nonempty flat sequence into rows, preserving input order."""
        if type(columns) is not int:
            raise TypeError("Reply keyboard columns must be an integer.")
        if columns <= 0:
            raise ValueError("Reply keyboard columns must be positive.")
        if not isinstance(buttons, Sequence) or isinstance(buttons, (str, bytes, bytearray)):
            raise TypeError("Reply keyboard buttons must be a sequence of buttons.")
        flat = tuple(buttons)
        if not flat:
            raise ValueError("A reply keyboard needs at least one button.")
        return cls(*(flat[index:index + columns] for index in range(0, len(flat), columns)))

    @classmethod
    def compose(cls, *sections: "ReplyKeyboardMarkup") -> Self:
        """Combine separately built reply menus in order without changing them."""
        if any(not isinstance(section, ReplyKeyboardMarkup) for section in sections):
            raise TypeError("Reply keyboard sections must be ReplyKeyboardMarkup objects.")
        return cls(*(row for section in sections for row in section._rows))

    def copy(self) -> Self:
        """Make an independent row layout for adding per-conversation buttons."""
        return type(self)(*self._rows)

    def relayout(self, *rows: tuple[int, ...]) -> Self:
        """Reorder every existing native button by flattened zero-based position.

        Plain text and typed request buttons retain exactly their original
        types, labels and actions. Each position must appear once, even
        if labels are repeated. Both layouts are independent builders.

        This local helper accepts up to 64 original and output rows, 64
        buttons per row and 256 total buttons. An empty builder can be
        relaid with an empty plan; it still needs a row before serialization.
        It does not send, request user information or edit a message.
        """
        if len(self._rows) > _MAX_LAYOUT_ROWS:
            raise ValueError("Keyboard relayout requires at most 64 source rows.")
        flat: list[_ReplyButton] = []
        for row in self._rows:
            if not 1 <= len(row) <= 64:
                raise ValueError("Keyboard relayout source row exceeds its button count limits.")
            for button in row:
                if type(button) is not str and type(button) is not KeyboardButton:
                    raise TypeError("Keyboard relayout requires native reply buttons or strings.")
                flat.append(button)
            if len(flat) > _MAX_LAYOUT_BUTTONS:
                raise ValueError("Keyboard relayout accepts at most 256 source buttons.")
        plan = _relayout_rows(flat, rows, max_columns=64)
        return type(self)(*plan)

    def row(self, *buttons: _ReplyButton) -> Self:
        if not buttons:
            raise ValueError("A reply keyboard row needs at least one button.")
        for button in buttons:
            if not isinstance(button, KeyboardButton):
                _check_reply_button_text(button)
        self._rows.append(buttons)
        return self

    def to_dict(self) -> dict[str, list[list[str | _ReplyButtonPayload]]]:
        if not self._rows:
            raise ValueError("A reply keyboard needs at least one row.")
        return {
            "keyboard": [
                [button.to_dict() if isinstance(button, KeyboardButton) else button for button in row]
                for row in self._rows
            ],
        }


@dataclass(frozen=True, slots=True)
class ReplyKeyboardRemove:
    """Request that the client restore the normal conversation keyboard."""

    def to_dict(self) -> dict[str, Literal[True]]:
        return {"remove_keyboard": True}
