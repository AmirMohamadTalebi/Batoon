"""Pure plain-text previews with caller-selected Unicode budgets."""

from .text_chunks import _unicode_budget_end
from .text_metrics import _MAX_TEXT_CODEPOINTS, measure_text


def truncate_text(
    text: str, *, max_chars: int, max_utf8_bytes: int | None = None,
    max_utf16_units: int | None = None, suffix: str = "…",
) -> str:
    """Return a bounded plain-text preview, reserving space for a suffix.

    If the original fits every explicit limit, return it unchanged. Otherwise
    retain the longest prefix of complete Unicode code points that fits with
    the entire suffix. The suffix is never partially included. Use suffix=""
    for a plain prefix or zero-sized preview. If truncation is required and
    the suffix alone exceeds any supplied budget, raise ValueError.

    Text and suffix must be bounded plain valid UTF-8 strings, at most 65536
    code points and 256 KiB UTF-8 each. max_chars is required (0..65536);
    optional UTF-8 byte and UTF-16 unit limits are nonnegative exact ints or
    None (unconstrained). All constraints count the complete returned text,
    including the suffix. No whitespace stripping, markup interpretation,
    grapheme cluster preservation, platform limits or send is implied.
    """
    if type(text) is not str or type(suffix) is not str:
        raise TypeError("truncate_text() requires plain text and suffix strings.")
    if type(max_chars) is not int:
        raise TypeError("truncate_text() max_chars must be a plain integer.")
    if not 0 <= max_chars <= _MAX_TEXT_CODEPOINTS:
        raise ValueError("truncate_text() max_chars must be between 0 and 65536.")
    for limit in (max_utf8_bytes, max_utf16_units):
        if limit is not None:
            if type(limit) is not int:
                raise TypeError("truncate_text() optional limits must be plain integers or None.")
            if limit < 0:
                raise ValueError("truncate_text() optional limits must be nonnegative.")

    original = measure_text(text)
    ending = measure_text(suffix)  # Validate the explicit suffix even if unused.
    if original.fits(max_codepoints=max_chars, max_utf8_bytes=max_utf8_bytes,
                     max_utf16_units=max_utf16_units):
        return text
    if not ending.fits(max_codepoints=max_chars, max_utf8_bytes=max_utf8_bytes,
                       max_utf16_units=max_utf16_units):
        raise ValueError("truncate_text() suffix cannot fit the supplied limits.")

    end = min(len(text), max_chars - ending.codepoints)
    byte_limit = None if max_utf8_bytes is None else max_utf8_bytes - ending.utf8_bytes
    unit_limit = None if max_utf16_units is None else max_utf16_units - ending.utf16_units
    # Every code point needs at least one byte and one UTF-16 unit. The
    # source is already validated, so the existing bounded-window helper
    # can select the exact longest fitting prefix without splitting a scalar.
    if byte_limit is not None:
        end = min(end, byte_limit)
    if unit_limit is not None:
        end = min(end, unit_limit)
    if end:
        end = _unicode_budget_end(text, 0, end, byte_limit, unit_limit)
    return text[:end] + suffix
