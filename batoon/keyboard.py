from dataclasses import dataclass
from typing import ClassVar, Literal, Self
from urllib.parse import urlsplit


ButtonStyle = Literal["primary", "success", "danger"]
_ButtonPayload = dict[str, str | dict[str, str]]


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
        if self.copy_value is not None and not 1 <= len(self.copy_value) <= 256:
            raise ValueError("Copy text must contain between 1 and 256 characters.")
        if self.web_app_url is not None:
            url = urlsplit(self.web_app_url)
            if url.scheme != "https" or not url.hostname:
                raise ValueError("A mini app requires an HTTPS URL.")

    @classmethod
    def callback(cls, text: str, data: str, *, style: ButtonStyle | None = None) -> Self:
        return cls(text, callback_data=data, style=style)

    @classmethod
    def link(cls, text: str, url: str, *, style: ButtonStyle | None = None) -> Self:
        return cls(text, url=url, style=style)

    @classmethod
    def copy_text(cls, text: str, value: str, *, style: ButtonStyle | None = None) -> Self:
        return cls(text, copy_value=value, style=style)

    @classmethod
    def web_app(cls, text: str, url: str, *, style: ButtonStyle | None = None) -> Self:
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
        if not 1 <= len(buttons) <= self.MAX_BUTTONS:
            raise ValueError(f"An inline row needs 1 to {self.MAX_BUTTONS} buttons.")
        object.__setattr__(self, "buttons", buttons)

    def to_list(self) -> list[_ButtonPayload]:
        return [button.to_dict() for button in self.buttons]


class InlineKeyboard:
    def __init__(self, *rows: InlineRow) -> None:
        self._rows = list(rows)

    def row(self, *buttons: InlineButton) -> Self:
        self._rows.append(InlineRow(*buttons))
        return self

    def to_dict(self) -> dict[str, list[list[_ButtonPayload]]]:
        return {"inline_keyboard": [row.to_list() for row in self._rows]}
