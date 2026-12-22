from collections.abc import Sequence
from dataclasses import dataclass
from typing import ClassVar, Literal, Self
from urllib.parse import urlsplit


ButtonStyle = Literal["primary", "success", "danger"]
_ButtonPayload = dict[str, str | dict[str, str]]


def _check_web_app_url(value: str) -> None:
    if not isinstance(value, str):
        raise TypeError("A mini app URL must be a string.")
    try:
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
    if not 1 <= str.__len__(data) <= 64:
        raise ValueError("Inline callback data must contain 1 to 64 UTF-8 bytes.")
    try:
        byte_size = len(str.encode(data, "utf-8"))
    except UnicodeEncodeError:
        byte_size = None
    if byte_size is None:
        raise ValueError("Inline callback data must contain valid UTF-8 text.")
    if byte_size > 64:
        raise ValueError("Inline callback data must contain 1 to 64 UTF-8 bytes.")


def _check_copy_text(value: str) -> None:
    if not isinstance(value, str):
        raise TypeError("Copy text must be a string.")
    if not 1 <= str.__len__(value) <= 256:
        raise ValueError("Copy text must contain between 1 and 256 characters.")
    try:
        str.encode(value, "utf-8")
    except UnicodeEncodeError:
        pass
    else:
        return
    raise ValueError("Copy text must contain valid Unicode.")


@dataclass(frozen=True, slots=True)
class InlineButton:
    text: str
    callback_data: str | None = None
    url: str | None = None
    copy_value: str | None = None
    web_app_url: str | None = None
    is_disabled: bool = False
    style: ButtonStyle | None = None

    def __post_init__(self) -> None:
        actions = (self.callback_data, self.url, self.copy_value, self.web_app_url)
        if sum(action is not None for action in actions) + self.is_disabled != 1:
            raise ValueError("An inline button needs exactly one action.")
        if self.style is not None and self.style not in ("primary", "success", "danger"):
            raise ValueError("Button style must be primary, success, or danger.")
        if self.callback_data is not None:
            _check_callback_data(self.callback_data)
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
    def link(cls, text: str, url: str, *, style: ButtonStyle | None = None) -> Self:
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


class InlineKeyboard:
    def __init__(self, *rows: InlineRow) -> None:
        if any(not isinstance(row, InlineRow) for row in rows):
            raise TypeError("An inline keyboard accepts only InlineRow objects.")
        self._rows = list(rows)

    def row(self, *buttons: InlineButton) -> Self:
        self._rows.append(InlineRow(*buttons))
        return self

    def to_dict(self) -> dict[str, list[list[_ButtonPayload]]]:
        return {"inline_keyboard": [row.to_list() for row in self._rows]}


_ReplyButtonPayload = dict[str, str | bool | dict[str, str]]


def _check_reply_button_text(text: str) -> None:
    if not isinstance(text, str):
        raise TypeError("Reply keyboard button text must be a string.")
    if not text.strip():
        raise ValueError("Reply keyboard button text cannot be empty.")


@dataclass(frozen=True, slots=True)
class KeyboardButton:
    """A text or special-action button in a Bale reply keyboard."""

    text: str
    request_contact: bool = False
    request_location: bool = False
    web_app_url: str | None = None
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
