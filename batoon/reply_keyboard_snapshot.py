"""Strict reconstruction of the supported typed reply keyboard wire shape."""
from .inline_keyboard_snapshot import _MAX_BUTTONS, _MAX_ROWS, _record, _single, _TextParser
from .keyboard import KeyboardButton, _ReplyButton, _check_reply_button_text


_LABEL = "Reply keyboard snapshot"
_MAX_ROW_BUTTONS = 64
_ACTIONS = frozenset({"request_contact", "request_location", "web_app"})
_BUTTON_FIELDS = _ACTIONS | {"text", "style"}


class _Parser(_TextParser):
    def __init__(self) -> None:
        super().__init__(_LABEL)

    def button(self, raw: object) -> _ReplyButton:
        if type(raw) is str:
            text = self.text(raw)
            _check_reply_button_text(text)
            return text
        record = _record(raw, allowed=_BUTTON_FIELDS, maximum=3, label=_LABEL)
        actions = record.keys() & _ACTIONS
        if "text" not in record or len(actions) > 1:
            raise ValueError("Reply keyboard snapshot requires text and at most one supported action per button.")
        text = self.text(record["text"])
        style = self.style(record)
        if not actions:
            return KeyboardButton(text, style=style)
        action = next(iter(actions))
        value = record[action]
        if action == "web_app":
            return KeyboardButton.web_app(text, self.text(_single(value, "url", label=_LABEL)), style=style)
        # Native typed to_dict() only emits active request flags, never False.
        if value is not True:
            raise ValueError("Reply keyboard snapshot request flags must be True.")
        if action == "request_contact":
            return KeyboardButton.contact(text, style=style)
        return KeyboardButton.location(text, style=style)


def _parse_reply_rows(payload: object) -> tuple[tuple[_ReplyButton, ...], ...]:
    rows = _single(payload, "keyboard", label=_LABEL)
    if type(rows) is not list:
        raise TypeError("Reply keyboard snapshot rows must be a plain list.")
    if not 1 <= len(rows) <= _MAX_ROWS:
        raise ValueError("Reply keyboard snapshot requires 1 to 64 rows.")
    parser = _Parser()
    count = 0
    parsed: list[tuple[_ReplyButton, ...]] = []
    for row in rows:
        if len(parsed) >= _MAX_ROWS:
            raise ValueError("Reply keyboard snapshot exceeds its row count limit.")
        if type(row) is not list:
            raise TypeError("Reply keyboard snapshot row must be a plain list.")
        if not 1 <= len(row) <= _MAX_ROW_BUTTONS:
            raise ValueError("Reply keyboard snapshot rows require 1 to 64 buttons.")
        buttons = tuple(row[:_MAX_ROW_BUTTONS + 1])
        if not 1 <= len(buttons) <= _MAX_ROW_BUTTONS:
            raise ValueError("Reply keyboard snapshot rows require 1 to 64 buttons.")
        count += len(buttons)
        if count > _MAX_BUTTONS:
            raise ValueError("Reply keyboard snapshot exceeds its button count limit.")
        parsed.append(tuple(parser.button(button) for button in buttons))
    if not parsed:
        raise ValueError("Reply keyboard snapshot requires 1 to 64 rows.")
    return tuple(parsed)
