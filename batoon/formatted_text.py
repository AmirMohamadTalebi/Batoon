"""Literal text composition and UTF-16 formatting spans without markup parsing."""

from dataclasses import dataclass, field
from typing import Literal, NoReturn, Self

from .text_chunks import _MAX_NONBLANK_PARTS, _nonblank_partition, split_text
from .text_preview import truncate_text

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

    @staticmethod
    def join(
        fragments: list["FormattedText"] | tuple["FormattedText", ...], *,
        separator: str = "\n", max_utf16_units: int = _MAX_UTF16_UNITS,
    ) -> "FormattedText":
        """Combine existing native formatted sections with a plain literal separator.

        Preserve each fragment's text and spans exactly; shift its offsets by
        preceding text and separators in UTF-16 units. Separators are never
        styled. Adjacent spans remain distinct even with an empty separator.
        Accept 1–256 native fragments and enforce the existing total UTF-16
        and styled-span limits. Return a fresh immutable result without
        parsing markup or sending anything.
        """
        if type(max_utf16_units) is not int:
            raise TypeError("Formatted text limit must be a plain integer.")
        if not 1 <= max_utf16_units <= _MAX_UTF16_UNITS:
            raise ValueError("Formatted text limit must be between 1 and 4096 UTF-16 units.")
        if type(fragments) not in (list, tuple):
            raise TypeError("Formatted text join requires a plain list or tuple.")
        if not 1 <= len(fragments) <= _MAX_PARTS:
            raise ValueError("Formatted text join requires between 1 and 256 fragments.")
        snapshot = tuple(fragments[:_MAX_PARTS + 1])
        if not 1 <= len(snapshot) <= _MAX_PARTS:
            raise ValueError("Formatted text join requires between 1 and 256 fragments.")
        separator_units = _part_units(separator, None)
        chunks: list[str] = []
        spans: list[tuple[_TextStyle, int, int]] = []
        offset = 0
        for index, fragment in enumerate(snapshot):
            if type(fragment) is not FormattedText:
                raise TypeError("Formatted text join requires native FormattedText fragments.")
            try:
                text, units, fragment_spans = fragment.text, fragment.utf16_units, fragment._spans
            except AttributeError:
                raise ValueError("Formatted text join requires initialized fragments.") from None
            size = _part_units(text, None)
            if type(units) is not int or units != size or not text.strip():
                raise ValueError("Formatted text join requires valid nonblank fragment text.")
            if index:
                offset += separator_units
            if offset + size > max_utf16_units:
                raise ValueError("Formatted text exceeds its UTF-16 unit limit.")
            if type(fragment_spans) is not tuple:
                raise TypeError("Formatted text join requires native fragment spans.")
            if len(spans) + len(fragment_spans) > _MAX_ENTITIES:
                raise ValueError("Formatted text exceeds its styled span limit.")
            # Native fragments hold scalar-aligned, non-overlapping spans.
            # Validate their immutable structure before copying offsets.
            # Strict _part_units has validated Unicode. When every scalar
            # occupies one UTF-16 unit, use a compact range of boundaries.
            # Supplementary text still needs its exact explicit set.
            boundaries: set[int] | range
            if fragment_spans and size != len(text):
                boundaries = {0}
                position = 0
                for char in text:
                    position += 2 if ord(char) > 0xFFFF else 1
                    boundaries.add(position)
            else:
                boundaries = range(size + 1)
            end = 0
            for span in fragment_spans:
                if type(span) is not tuple or len(span) != 3:
                    raise TypeError("Formatted text join requires native fragment spans.")
                style, start, length = span
                if (type(style) is not str or style not in _STYLES
                        or type(start) is not int or type(length) is not int
                        or start < end or length <= 0 or start + length > size
                        or start not in boundaries or start + length not in boundaries):
                    raise ValueError("Formatted text join requires valid non-overlapping fragment spans.")
                spans.append((style, offset + start, length))
                end = start + length
            chunks.append(text)
            offset += size
        result = object.__new__(FormattedText)
        object.__setattr__(result, "text", separator.join(chunks))
        object.__setattr__(result, "utf16_units", offset)
        object.__setattr__(result, "_spans", tuple(spans))
        return result

    def split(
        self, *, max_utf16_units: int = 1024, max_chars: int | None = None,
        max_utf8_bytes: int | None = None,
    ) -> tuple["FormattedText", ...]:
        """Split an existing native literal text into smaller formatted sections.

        Return 1..64 fresh, nonblank native fragments under every supplied
        budget. The UTF-16 budget defaults to 1024 units and accepts
        1..4096; optional positive plain-integer code-point and UTF-8 budgets
        have the same meaning as split_text() (None means no extra limit).

        Preserve the preferred ordinary split_text() partition if it has no
        blank sections and fits the fragment count. Otherwise, use the same
        bounded lossless nonblank partition as native plain-text batches.
        Reject if no such partition exists, without clipping or trimming.
        Concatenating the literal texts exactly reproduces the original text.

        Slice each original style at scalar-aligned cuts and rebase offsets
        in UTF-16 units; distinct spans remain distinct. Rejoining fragments
        may retain additional span boundaries where a style was split and
        therefore can exceed the normal join span limit.
        This is local preparation only: no markup interpretation, grapheme
        preservation, platform acceptance guarantee or sending.
        """
        if type(max_utf16_units) is not int:
            raise TypeError("Formatted text limit must be a plain integer.")
        if not 1 <= max_utf16_units <= _MAX_UTF16_UNITS:
            raise ValueError("Formatted text limit must be between 1 and 4096 UTF-16 units.")
        # The existing composition path validates native text and scalar-aligned
        # spans and yields a fresh immutable source snapshot.
        source = FormattedText.join([self], separator="")
        chars = _MAX_UTF16_UNITS if max_chars is None else max_chars
        parts = split_text(source.text, max_chars=chars, max_utf8_bytes=max_utf8_bytes,
                           max_utf16_units=max_utf16_units)
        if len(parts) > _MAX_NONBLANK_PARTS or any(not part.strip() for part in parts):
            balanced = _nonblank_partition(
                source.text, max_chars=chars, max_utf8_bytes=max_utf8_bytes,
                max_utf16_units=max_utf16_units,
            )
            if balanced is None:
                raise ValueError("Formatted text cannot fit into at most 64 nonblank fragments.")
            parts = balanced
        results: list[FormattedText] = []
        chunk_start = 0
        first_span = 0
        # Each original span is considered only while it overlaps a chunk.
        # Input is validated already and cuts are scalar-aligned.
        for part in parts:
            units = _part_units(part, None)
            chunk_end = chunk_start + units
            fragment_spans: list[tuple[_TextStyle, int, int]] = []
            index = first_span
            while index < len(source._spans):
                style, offset, length = source._spans[index]
                if offset >= chunk_end:
                    break
                span_end = offset + length
                begin = max(offset, chunk_start)
                end = min(span_end, chunk_end)
                if begin < end:
                    fragment_spans.append((style, begin - chunk_start, end - begin))
                if span_end > chunk_end:
                    break
                index += 1
            first_span = index
            result = object.__new__(FormattedText)
            object.__setattr__(result, "text", part)
            object.__setattr__(result, "utf16_units", units)
            object.__setattr__(result, "_spans", tuple(fragment_spans))
            results.append(result)
            chunk_start = chunk_end
        return tuple(results)

    def truncate(
        self, *, max_utf16_units: int, max_chars: int | None = None,
        max_utf8_bytes: int | None = None, suffix: str = "…",
    ) -> "FormattedText":
        """Return a shorter literal formatted preview under explicit budgets.

        Use the longest scalar-aligned prefix that fits with the entire
        literal suffix, according to truncate_text(). Preserve style spans
        wholly inside the retained prefix, clipping only spans that cross
        its end. The suffix is always unstyled. If the original fits,
        return a fresh unchanged native snapshot without appending a suffix
        (the explicit suffix is still validated).

        max_utf16_units is a plain integer in 1..4096. Optional code-point
        and UTF-8 byte limits have the same meaning as truncate_text()
        (None means no extra limit). The suffix is valid literal text of
        at most 4096 UTF-16 units, possibly empty. An empty/whitespace-only
        result is rejected because a native FormattedText must be nonblank;
        a nonblank suffix alone is allowed if no prefix can fit.
        Existing native style limits apply. No grapheme preservation,
        markup interpretation, provider limit inference or send occurs.
        """
        if type(max_utf16_units) is not int:
            raise TypeError("Formatted text limit must be a plain integer.")
        if not 1 <= max_utf16_units <= _MAX_UTF16_UNITS:
            raise ValueError("Formatted text limit must be between 1 and 4096 UTF-16 units.")
        source = FormattedText.join([self], separator="")
        suffix_units = _part_units(suffix, None)
        chars = _MAX_UTF16_UNITS if max_chars is None else max_chars
        preview = truncate_text(
            source.text, max_chars=chars, max_utf8_bytes=max_utf8_bytes,
            max_utf16_units=max_utf16_units, suffix=suffix,
        )
        if preview == source.text:
            return source
        if not preview.strip():
            raise ValueError("Formatted text preview must not be empty or whitespace only.")
        # truncate_text retains the exact complete suffix whenever a cut is
        # needed. Only the retained source prefix may carry old styles.
        prefix = preview[:-len(suffix)] if suffix else preview
        prefix_units = _part_units(prefix, None)
        spans: list[tuple[_TextStyle, int, int]] = []
        for style, offset, length in source._spans:
            if offset >= prefix_units:
                break
            spans.append((style, offset, min(length, prefix_units - offset)))
        result = object.__new__(FormattedText)
        object.__setattr__(result, "text", preview)
        object.__setattr__(result, "utf16_units", prefix_units + suffix_units)
        object.__setattr__(result, "_spans", tuple(spans))
        return result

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
