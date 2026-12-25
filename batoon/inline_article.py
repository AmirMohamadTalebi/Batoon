"""Small, explicit Telegram inline article text results."""
from dataclasses import dataclass, field
from typing import Any


def _plain_text(value: object, label: str, max_chars: int, *, max_bytes: int | None = None) -> str:
    if type(value) is not str:
        raise TypeError(f"{label} must be a plain string.")
    if not 1 <= len(value) <= max_chars or not value.strip():
        raise ValueError(f"{label} must be nonblank and within the supported size.")
    size = None
    try:
        size = len(value.encode("utf-8"))
    except UnicodeError:
        pass
    if size is None or (max_bytes is not None and size > max_bytes):
        raise ValueError(f"{label} must fit the supported UTF-8 size.")
    return value


@dataclass(frozen=True, slots=True)
class InlineArticle:
    """A plain text result selected and sent by the Telegram user, not by the SDK.

    The ID is 1–64 UTF-8 bytes. The SDK limits titles to 256 characters
    and plain message text to the provider's 4096-character maximum.
    No URL or media result is fetched or inserted by this model.
    """

    id: str = field(repr=False)
    title: str = field(repr=False)
    text: str = field(repr=False)

    def __post_init__(self) -> None:
        InlineArticle._snapshot(self)

    def _snapshot(self) -> dict[str, Any]:
        # Revalidate at send time too; a caller can explicitly corrupt frozen
        # instances through low-level Python operations.
        identifier = _plain_text(self.id, "Inline article ID", 64, max_bytes=64)
        title = _plain_text(self.title, "Inline article title", 256)
        text = _plain_text(self.text, "Inline article text", 4096)
        return {
            "type": "article", "id": identifier, "title": title,
            "input_message_content": {
                "message_text": text, "link_preview_options": {"is_disabled": True},
            },
        }
