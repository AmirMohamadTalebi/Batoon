"""Literal text composition and UTF-16 formatting spans without markup parsing."""

from dataclasses import dataclass, field
from typing import Literal, NoReturn, Self

_TextStyle = Literal["bold", "italic", "underline", "strikethrough", "code"]
_STYLES = ("bold", "italic", "underline", "strikethrough", "code")
_MAX_UTF16_UNITS = 4096
_MAX_PARTS = 256
_MAX_ENTITIES = 100


def _part_units(text: object, style: object) -> int:
    if type(text) is not str:
        raise TypeError("Formatted text parts require plain strings.")
    if style is not None and (type(style) is not str or style not in _STYLES):
        raise ValueError("Unsupported formatted text style.")
    count = len(text)
    if count > _MAX_UTF16_UNITS:
        raise ValueError("Formatted text part exceeds its UTF-16 unit limit.")
    # 4096 code points fit measure_text's separate input and UTF-8
    # byte bounds by construction. Strict UTF-16 encoding rejects the
    # same non-scalar strings, without allocating unused UTF-8 metrics.
    size: int | None = None
    if text.isascii():
        size = count
    else:
        try:
            size = len(text.encode("utf-16-le")) // 2
        except UnicodeError:
            pass
        if size is None:
            raise ValueError("measure_text() requires valid UTF-8 text.")
    if size > _MAX_UTF16_UNITS:
        raise ValueError("Formatted text part exceeds its UTF-16 unit limit.")
    if style is not None and size == 0:
        raise ValueError("Styled text parts must not be empty.")
    return size


@dataclass(frozen=True, slots=True, init=False)
class TextPart:
    """One literal string with an optional single supported simple style.

    No Markdown/HTML parsing, escaping, nesting, URLs or mention generation.
    Empty plain parts are allowed; styled parts must be nonempty. This is a
    local typed data object, not a provider capability or delivery guarantee.
    """

    text: str = field(repr=False)
    style: _TextStyle | None

    def __init__(self, text: str, *, style: _TextStyle | None = None) -> None:
        if hasattr(self, "text"):
            raise TypeError("TextPart cannot be initialized more than once.")
        _part_units(text, style)
        object.__setattr__(self, "text", text)
        object.__setattr__(self, "style", style)

    @classmethod
    def plain(cls, text: str) -> Self:
        return cls(text)

    @classmethod
    def bold(cls, text: str) -> Self:
        return cls(text, style="bold")

    @classmethod
    def italic(cls, text: str) -> Self:
        return cls(text, style="italic")

    @classmethod
    def underline(cls, text: str) -> Self:
        return cls(text, style="underline")

    @classmethod
    def strikethrough(cls, text: str) -> Self:
        return cls(text, style="strikethrough")

    @classmethod
    def code(cls, text: str) -> Self:
        return cls(text, style="code")

    def __copy__(self) -> Self:
        return self

    def __deepcopy__(self, memo: object) -> Self:
        return self

    def __reduce_ex__(self, protocol: object) -> NoReturn:
        raise TypeError("TextPart cannot be serialized.")

    def __setstate__(self, state: object) -> NoReturn:
        raise TypeError("TextPart cannot be restored.")


@dataclass(frozen=True, slots=True, init=False)
class FormattedText:
    """Concatenate literal parts and build independent UTF-16 formatting spans.

    Plain str arguments and TextPart.plain() contribute text only. Styled
    parts contribute one span, with offsets measured on the complete joined
    text (supplementary characters count twice). Adjacent styled parts remain
    distinct, non-overlapping spans. No text is escaped, normalized, stripped
    or interpreted as HTML/Markdown. The result must contain nonblank text.

    The local conservative limit is 4096 UTF-16 units (or a smaller caller
    limit), 256 parts and 100 styled spans. These are SDK limits, not a
    promise of a provider's acceptance or a count of visible graphemes.
    For a Telegram text send, explicitly pass text and entities to a normal
    send helper without a parse_mode. Nothing is sent by this class.
    """

    text: str = field(repr=False)
    utf16_units: int
    _spans: tuple[tuple[_TextStyle, int, int], ...] = field(repr=False)

    def __init__(self, *parts: str | TextPart, max_utf16_units: int = _MAX_UTF16_UNITS) -> None:
        if hasattr(self, "text"):
            raise TypeError("FormattedText cannot be initialized more than once.")
        if type(max_utf16_units) is not int:
            raise TypeError("Formatted text limit must be a plain integer.")
        if not 1 <= max_utf16_units <= _MAX_UTF16_UNITS:
            raise ValueError("Formatted text limit must be between 1 and 4096 UTF-16 units.")
        if not 1 <= len(parts) <= _MAX_PARTS:
            raise ValueError("Formatted text requires between 1 and 256 parts.")
        chunks: list[str] = []
        spans: list[tuple[_TextStyle, int, int]] = []
        offset = 0
        for part in parts:
            if type(part) is str:
                text, style = part, None
            elif type(part) is TextPart:
                try:
                    text, style = part.text, part.style
                except AttributeError:
                    raise ValueError("Formatted text requires initialized text parts.") from None
            else:
                raise TypeError("Formatted text parts must be plain strings or native TextPart objects.")
            size = _part_units(text, style)
            if offset + size > max_utf16_units:
                raise ValueError("Formatted text exceeds its UTF-16 unit limit.")
            if style is not None:
                if len(spans) >= _MAX_ENTITIES:
                    raise ValueError("Formatted text exceeds its styled span limit.")
                spans.append((style, offset, size))
            chunks.append(text)
            offset += size
        text = "".join(chunks)
        if not text.strip():
            raise ValueError("Formatted text must not be empty or whitespace only.")
        object.__setattr__(self, "text", text)
        object.__setattr__(self, "utf16_units", offset)
        object.__setattr__(self, "_spans", tuple(spans))

    @property
    def entities(self) -> list[dict[str, str | int]]:
        """Fresh native-shaped formatting spans; every call is detached."""
        return [{"type": style, "offset": offset, "length": length}
                for style, offset, length in self._spans]

    def __copy__(self) -> Self:
        return self

    def __deepcopy__(self, memo: object) -> Self:
        return self

    def __reduce_ex__(self, protocol: object) -> NoReturn:
        raise TypeError("FormattedText cannot be serialized.")

    def __setstate__(self, state: object) -> NoReturn:
        raise TypeError("FormattedText cannot be restored.")
