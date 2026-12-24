"""Pure, bounded splitting of plain text, independent of the Bot API."""

_MAX_INPUT_CHARS = 65536
_MAX_INPUT_BYTES = 256 * 1024
_MAX_CHUNKS = 4096


def split_text(text: str, *, max_chars: int) -> tuple[str, ...]:
    """Split plain text losslessly into bounded code-point chunks.

    A required cut prefers the latest LF (U+000A) in the latter half of its
    window, then the latest Unicode whitespace there, otherwise the full
    window length. The separator stays in the previous chunk. Each nonfinal
    chunk is at least ceil(max_chars / 2) code points; the final remainder is
    kept whole. Empty input returns (). Joining the result recreates the
    exact text, including all whitespace.

    Input must be a plain string of at most 65536 code points and 256 KiB
    UTF-8. max_chars must be a plain integer in 1..65536. At most 4096
    chunks are returned; invalid or oversized input raises before returning
    any chunks. This does not trim, normalize, understand markup, preserve
    grapheme clusters or CRLF pairs, validate a platform's message length,
    or send anything. Whitespace-only chunks are possible and may not be
    accepted by a text sending method.
    """
    if type(text) is not str:
        raise TypeError("split_text() requires a plain string.")
    if type(max_chars) is not int:
        raise TypeError("split_text() max_chars must be a plain integer.")
    if not 1 <= max_chars <= _MAX_INPUT_CHARS:
        raise ValueError("split_text() max_chars must be between 1 and 65536.")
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
    min_chunk = (max_chars + 1) // 2
    while start < length:
        if len(chunks) >= _MAX_CHUNKS:
            raise ValueError("split_text() would exceed its chunk count limit.")
        end = min(start + max_chars, length)
        if end < length:
            # Search only separators that leave at least half the window in
            # this chunk. Each iteration advances by at least that amount,
            # bounding total inspected characters linearly.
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
