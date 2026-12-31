"""Read-only Telegram-reported text link-preview metadata."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Self


def _reported_url(value: object) -> str | None:
    if type(value) is not str:
        return None
    try:
        value.encode("utf-8")
    except UnicodeError:
        return None
    # Keep even the explicit empty string: it does not identify a URL.
    return value


@dataclass(frozen=True, slots=True, kw_only=True)
class TelegramLinkPreviewOptions:
    """Detached reported options, not proof of an actual displayed preview.

    Missing or malformed individual fields are unknown (None). Explicit False
    and an empty URL remain distinct from absence. No effective defaults,
    preview size or display position are inferred. URLs are not opened,
    resolved, validated as destinations or included in the repr.
    """

    is_disabled: bool | None = None
    url: str | None = field(default=None, repr=False)
    prefer_small_media: bool | None = None
    prefer_large_media: bool | None = None
    show_above_text: bool | None = None

    @classmethod
    def _from_optional_dict(cls, value: object) -> Self | None:
        if type(value) is not dict:
            return None
        flags: dict[str, bool] = {}
        url = None
        try:
            for key, item in dict.items(value):
                if type(key) is not str:
                    return None
                if key == "url":
                    url = _reported_url(item)
                elif key in ("is_disabled", "prefer_small_media", "prefer_large_media", "show_above_text"):
                    if type(item) is bool:
                        flags[key] = item
        except RuntimeError:
            return None
        return cls(url=url, **flags)
