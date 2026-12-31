"""Strict reconstruction of the supported typed inline keyboard wire shape."""
from typing import cast

from .keyboard import ButtonStyle, InlineButton, InlineRow

_MAX_ROWS = 64
_MAX_BUTTONS = 256
_MAX_STRING_CHARS = 4096
_MAX_STRING_BYTES = 16 * 1024
_MAX_TOTAL_BYTES = 512 * 1024
_ACTIONS = frozenset({"callback_data", "url", "copy_text", "web_app", "disabled"})
_BUTTON_FIELDS = _ACTIONS | {"text", "style"}
_STYLES = frozenset({"primary", "success", "danger"})


def _record(
    raw: object, *, allowed: frozenset[str], maximum: int, label: str = "Inline keyboard snapshot",
) -> dict[str, object]:
    if type(raw) is not dict:
        raise TypeError(f"{label} objects must be plain dictionaries.")
    if len(raw) > maximum:
        raise ValueError(f"{label} contains unsupported fields.")
    result: dict[str, object] = {}
    # Inspect the stored keys before looking up values: a custom colliding
    # key is invalid and must not be used by a raw dictionary lookup.
    for key, value in raw.items():
        if type(key) is not str:
            raise TypeError(f"{label} keys must be plain strings.")
        if len(key) > 32 or key not in allowed or len(result) >= maximum:
            raise ValueError(f"{label} contains unsupported fields.")
        result[key] = value
    return result


def _single(raw: object, key: str, *, label: str = "Inline keyboard snapshot") -> object:
    record = _record(raw, allowed=frozenset({key}), maximum=1, label=label)
    if key not in record:
        raise ValueError(f"{label} is missing a required field.")
    return record[key]


class _TextParser:
    def __init__(self, label: str = "Inline keyboard snapshot") -> None:
        self.total_bytes = 0
        self.label = label

    def text(self, value: object) -> str:
        if type(value) is not str:
            raise TypeError(f"{self.label} text fields must be plain strings.")
        chars = len(value)
        if chars > _MAX_STRING_CHARS:
            raise ValueError(f"{self.label} text exceeds its size limit.")
        size: int | None = chars if value.isascii() else None
        if size is None:
            try:
                size = len(value.encode("utf-8"))
            except UnicodeError:
                pass
        if size is None or size > _MAX_STRING_BYTES:
            raise ValueError(f"{self.label} text requires bounded, valid UTF-8.")
        self.total_bytes += size
        if self.total_bytes > _MAX_TOTAL_BYTES:
            raise ValueError(f"{self.label} exceeds its total UTF-8 text limit.")
        return value

    def style(self, record: dict[str, object]) -> ButtonStyle | None:
        if "style" not in record:
            return None
        candidate = self.text(record["style"])
        if candidate not in _STYLES:
            raise ValueError(f"{self.label} contains an unsupported button style.")
        return cast(ButtonStyle, candidate)


class _Parser(_TextParser):
    def button(self, raw: object) -> InlineButton:
        record = _record(raw, allowed=_BUTTON_FIELDS, maximum=3)
        actions = record.keys() & _ACTIONS
        if "text" not in record or len(actions) != 1:
            raise ValueError("Inline keyboard snapshot requires text and exactly one supported action per button.")
        text = self.text(record["text"])
        style = self.style(record)
        action = next(iter(actions))
        value = record[action]
        if action == "callback_data":
            return InlineButton.callback(text, self.text(value), style=style)
        if action == "url":
            return InlineButton.link(text, self.text(value), style=style)
        if action == "copy_text":
            return InlineButton.copy_text(text, self.text(_single(value, "text")), style=style)
        if action == "web_app":
            return InlineButton.web_app(text, self.text(_single(value, "url")), style=style)
        _record(value, allowed=frozenset(), maximum=0)
        return InlineButton(text, is_disabled=True, style=style)


def _parse_inline_rows(payload: object) -> tuple[InlineRow, ...]:
    rows = _single(payload, "inline_keyboard")
    if type(rows) is not list:
        raise TypeError("Inline keyboard snapshot rows must be a plain list.")
    if len(rows) > _MAX_ROWS:
        raise ValueError("Inline keyboard snapshot exceeds its row count limit.")
    parser = _Parser()
    count = 0
    parsed: list[InlineRow] = []
    for row in rows:
        if len(parsed) >= _MAX_ROWS:
            raise ValueError("Inline keyboard snapshot exceeds its row count limit.")
        if type(row) is not list:
            raise TypeError("Inline keyboard snapshot row must be a plain list.")
        if not 1 <= len(row) <= InlineRow.MAX_BUTTONS:
            raise ValueError("Inline keyboard snapshot rows require between 1 and 4 buttons.")
        # Bounded copies prevent unbounded work if the caller's list grows.
        buttons = tuple(row[:InlineRow.MAX_BUTTONS + 1])
        if not 1 <= len(buttons) <= InlineRow.MAX_BUTTONS:
            raise ValueError("Inline keyboard snapshot rows require between 1 and 4 buttons.")
        count += len(buttons)
        if count > _MAX_BUTTONS:
            raise ValueError("Inline keyboard snapshot exceeds its button count limit.")
        parsed.append(InlineRow(*(parser.button(button) for button in buttons)))
    return tuple(parsed)
