"""Typed Telegram chat menu buttons; preparing one performs no network I/O."""
from dataclasses import dataclass, field
from typing import Literal, Self

from .keyboard import _check_web_app_url


@dataclass(frozen=True, slots=True)
class ChatMenuButton:
    """A Telegram menu button configuration, separate from inline keyboards.

    The default variant means no specific menu button was reported/requested,
    not a claim that a particular inherited button is visible. A Web App's
    text and URL remain available explicitly, but are omitted from repr.
    The URL is never opened or checked for availability by this model.
    """

    type: Literal["commands", "web_app", "default"]
    text: str | None = field(default=None, kw_only=True, repr=False)
    web_app_url: str | None = field(default=None, kw_only=True, repr=False)

    def __post_init__(self) -> None:
        if type(self.type) is not str or self.type not in ("commands", "web_app", "default"):
            raise ValueError("Unknown Telegram chat menu button type.")
        if self.type != "web_app":
            if self.text is not None or self.web_app_url is not None:
                raise ValueError("Only a Web App menu button carries text or a URL.")
            return
        if type(self.text) is not str or type(self.web_app_url) is not str:
            raise TypeError("A Web App menu button requires plain string text and URL.")
        try:
            self.text.encode("utf-8")
        except UnicodeError:
            valid_text = False
        else:
            valid_text = True
        if not valid_text:
            raise ValueError("Web App menu button text must be valid UTF-8.")
        _check_web_app_url(self.web_app_url)

    @classmethod
    def commands(cls) -> Self:
        """Open the bot's command list."""
        return cls("commands")

    @classmethod
    def default(cls) -> Self:
        """Request the provider's default menu behavior."""
        return cls("default")

    @classmethod
    def web_app(cls, text: str, url: str) -> Self:
        """Prepare a menu button for an explicit HTTPS Mini App URL."""
        return cls("web_app", text=text, web_app_url=url)

    def to_dict(self) -> dict[str, str | dict[str, str]]:
        """A new dictionary containing only the documented provider fields."""
        self.__post_init__()
        if self.type == "web_app":
            # A valid Web App configuration necessarily has both strings.
            assert self.text is not None and self.web_app_url is not None
            return {"type": "web_app", "text": self.text, "web_app": {"url": self.web_app_url}}
        return {"type": self.type}

    @classmethod
    def _from_optional_dict(cls, data: object) -> Self | None:
        if type(data) is not dict or any(type(key) is not str for key in data):
            return None
        kind = data.get("type")
        if type(kind) is not str:
            return None
        if kind in ("commands", "default"):
            # Reject fields that contradict a known variant, rather than
            # silently turn a reported Web App into a command menu.
            if "text" in data or "web_app" in data:
                return None
            return cls.commands() if kind == "commands" else cls.default()
        if kind != "web_app":
            return None
        text, app = data.get("text"), data.get("web_app")
        if type(text) is not str or type(app) is not dict or any(type(key) is not str for key in app):
            return None
        url = app.get("url")
        if type(url) is not str:
            return None
        try:
            return cls.web_app(text, url)
        except (TypeError, ValueError):
            return None
