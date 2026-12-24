"""Pure, bounded splitting of plain text, independent of the Bot API."""

_MAX_INPUT_CHARS = 65536
_MAX_INPUT_BYTES = 256 * 1024
_MAX_CHUNKS = 4096


def split_text(
    text: str, *, max_chars: int, max_utf8_bytes: int | None = None,
    max_utf16_units: int | None = None,
) -> tuple[str, ...]:
    """Split plain text losslessly under explicit Unicode unit budgets.

    Every chunk is bounded by max_chars code points and any additionally
    supplied UTF-8 byte or UTF-16 code-unit limit. A required cut finds the
    maximal window that fits all limits, then prefers the latest LF (U+000A)
    in its latter half, then the latest Unicode whitespace there, otherwise
    the full viable window. The separator stays in the previous chunk. Each
    nonfinal chunk contains at least half the viable window's code points
    rounded up; the final remainder is kept whole when it fits. Empty input returns (). Joining
    the result recreates the exact text, including all whitespace.

    Input must be a plain string of at most 65536 code points and 256 KiB
    UTF-8. max_chars must be a plain integer in 1..65536; optional byte and
    unit limits must be positive plain integers or None (unconstrained).
    No default service limits are inferred. If a single code point cannot
    fit every supplied limit, the entire split raises without returning any
    chunks. At most 4096 chunks are returned; invalid or oversized input
    raises before returning any chunks. This does not trim, normalize,
    understand markup, preserve grapheme clusters or CRLF pairs, validate a
    platform's message length,
    or send anything. Whitespace-only chunks are possible and may not be
    accepted by a text sending method.
    """
    if type(text) is not str:
        raise TypeError("split_text() requires a plain string.")
    if type(max_chars) is not int:
        raise TypeError("split_text() max_chars must be a plain integer.")
    if not 1 <= max_chars <= _MAX_INPUT_CHARS:
        raise ValueError("split_text() max_chars must be between 1 and 65536.")
    for limit in (max_utf8_bytes, max_utf16_units):
        if limit is not None:
            if type(limit) is not int:
                raise TypeError("split_text() optional limits must be plain integers or None.")
            if limit <= 0:
                raise ValueError("split_text() optional limits must be positive.")
    length = len(text)
    if length > _MAX_INPUT_CHARS:
        raise ValueError("split_text() input exceeds its code-point limit.")
    size: int | None = None
    try:
        size = len(text.encode("utf-8"))
    except UnicodeError:
        pass
    if size is None:
        raise ValueError("split_text() requires valid UTF-8 text.")
    if size > _MAX_INPUT_BYTES:
        raise ValueError("split_text() input exceeds its UTF-8 byte limit.")

    chunks: list[str] = []
    start = 0
    while start < length:
        if len(chunks) >= _MAX_CHUNKS:
            raise ValueError("split_text() would exceed its chunk count limit.")
        end = min(start + max_chars, length)
        if max_utf8_bytes is not None or max_utf16_units is not None:
            # Unicode was validated once above. Scan bounded scalar widths,
            # without repeatedly encoding substrings or the remaining text.
            char_end = end
            end, used_bytes, used_units = start, 0, 0
            while end < char_end:
                scalar = ord(text[end])
                if scalar <= 0x7F:
                    byte_width = 1
                elif scalar <= 0x7FF:
                    byte_width = 2
                elif scalar <= 0xFFFF:
                    byte_width = 3
                else:
                    byte_width = 4
                unit_width = 1 if scalar <= 0xFFFF else 2
                if ((max_utf8_bytes is not None and used_bytes + byte_width > max_utf8_bytes)
                        or (max_utf16_units is not None and used_units + unit_width > max_utf16_units)):
                    break
                used_bytes += byte_width
                used_units += unit_width
                end += 1
            if end == start:
                raise ValueError("A code point cannot fit the supplied text chunk limits.")
        if end < length:
            # Search only separators that leave at least half the actual
            # viable window in this chunk. Each iteration advances by at
            # least that amount, bounding total inspected characters linearly.
            min_chunk = (end - start + 1) // 2
            first = start + min_chunk - 1
            separator = text.rfind("\n", first, end)
            if separator < 0:
                for index in range(end - 1, first - 1, -1):
                    if text[index].isspace():
                        separator = index
                        break
            if separator >= 0:
                end = separator + 1
        chunks.append(text[start:end])
        start = end
    return tuple(chunks)
