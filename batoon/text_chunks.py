"""Pure, bounded splitting of plain text, independent of the Bot API."""

from collections import deque

_MAX_NONBLANK_PARTS = 64
_MAX_INPUT_CHARS = 65536
_MAX_INPUT_BYTES = 256 * 1024
_MAX_CHUNKS = 4096


def _unicode_budget_end(
    text: str, start: int, end: int, max_utf8_bytes: int | None, max_utf16_units: int | None,
) -> int:
    """Find the longest prefix of an already validated, bounded window."""
    chars = end - start
    if max_utf8_bytes is not None and chars * 4 > max_utf8_bytes:
        encoded = text[start:end].encode("utf-8")
        if len(encoded) > max_utf8_bytes:
            # The source was validated; only the last, possibly partial scalar
            # can be ignored. The decoded length locates an exact string cut.
            chars = len(encoded[:max_utf8_bytes].decode("utf-8", "ignore"))
            end = start + chars

    if max_utf16_units is not None and chars * 2 > max_utf16_units:
        encoded = text[start:end].encode("utf-16-le")
        cap = max_utf16_units * 2
        if len(encoded) > cap:
            # An incomplete surrogate pair at the cut cannot fit either.
            end = start + len(encoded[:cap].decode("utf-16-le", "ignore"))
    return end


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
    ascii_text = text.isascii()
    size: int | None = length if ascii_text else None
    if not ascii_text:
        try:
            size = len(text.encode("utf-8"))
        except UnicodeError:
            pass
    if size is None:
        raise ValueError("split_text() requires valid UTF-8 text.")
    if size > _MAX_INPUT_BYTES:
        raise ValueError("split_text() input exceeds its UTF-8 byte limit.")

    # Even a non-ASCII scalar needs at least one byte and one code unit.
    # Bound each encoded window before probing it. Each nonfinal chunk
    # consumes at least half its viable window, so repeated probes remain
    # linear in the input size even when most scalars are four bytes wide.
    # Four UTF-8 bytes per scalar on average is possible only when every
    # scalar is supplementary. Like ASCII, this text has fixed widths.
    all_supplementary = not ascii_text and size == length * 4
    width = max_chars
    if max_utf8_bytes is not None:
        width = min(width, max_utf8_bytes // (4 if all_supplementary else 1))
    if max_utf16_units is not None:
        width = min(width, max_utf16_units // (2 if all_supplementary else 1))
    if width == 0:
        raise ValueError("A code point cannot fit the supplied text chunk limits.")
    unicode_budgets = not ascii_text and not all_supplementary and (
        (max_utf8_bytes is not None and min(width, length) * 4 > max_utf8_bytes)
        or (max_utf16_units is not None and min(width, length) * 2 > max_utf16_units)
    )
    # For very narrow windows the original scalar scan avoids repeatedly
    # allocating and transcoding tiny slices (e.g. one emoji per chunk).
    tiny_windows = width <= 8
    chunks: list[str] = []
    start = 0
    while start < length:
        if len(chunks) >= _MAX_CHUNKS:
            raise ValueError("split_text() would exceed its chunk count limit.")
        end = min(start + width, length)
        if unicode_budgets:
            if tiny_windows:
                char_end = end
                end, used_bytes, used_units = start, 0, 0
                while end < char_end:
                    scalar = ord(text[end])
                    byte_width = 1 if scalar <= 0x7F else 2 if scalar <= 0x7FF else 3 if scalar <= 0xFFFF else 4
                    unit_width = 1 if scalar <= 0xFFFF else 2
                    if ((max_utf8_bytes is not None and used_bytes + byte_width > max_utf8_bytes)
                            or (max_utf16_units is not None and used_units + unit_width > max_utf16_units)):
                        break
                    used_bytes += byte_width
                    used_units += unit_width
                    end += 1
            else:
                end = _unicode_budget_end(text, start, end, max_utf8_bytes, max_utf16_units)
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


def _nonblank_partition(
    text: str, *, max_chars: int, max_utf8_bytes: int | None, max_utf16_units: int | None,
) -> tuple[str, ...] | None:
    """Find a bounded lossless sendable partition of already validated text.

    For each end, a sliding window gives the smallest feasible start under
    every Unicode budget. The most recent non-whitespace character gives
    the largest start that makes the part nonblank. Both bounds move only
    forward. A monotonic deque keeps the least number of prior parts in
    that interval, yielding a minimum-count partition in O(n) time and
    O(n) storage, capped at the existing 65,536-character input limit.
    """
    if not text.strip():
        return None

    def widths(char: str) -> tuple[int, int]:
        scalar = ord(char)
        return (1 if scalar <= 0x7F else 2 if scalar <= 0x7FF else 3 if scalar <= 0xFFFF else 4,
                1 if scalar <= 0xFFFF else 2)

    fixed_window: int | None = None
    if type(text) is str:
        if max_utf8_bytes is None and max_utf16_units is None:
            fixed_window = max_chars
        elif text.isascii():
            # For ASCII each code point uses one byte and one UTF-16 unit.
            fixed_window = max_chars
            if max_utf8_bytes is not None:
                fixed_window = min(fixed_window, max_utf8_bytes)
            if max_utf16_units is not None:
                fixed_window = min(fixed_window, max_utf16_units)

    length = len(text)
    unreachable = _MAX_NONBLANK_PARTS + 1
    counts = [unreachable] * (length + 1)
    previous = [-1] * (length + 1)
    counts[0] = 0
    eligible: deque[int] = deque()
    left = next_candidate = used_bytes = used_units = 0
    for end, char in enumerate(text, 1):
        if fixed_window is not None:
            # No width accounting is needed when the viable left boundary
            # depends only on the exact number of code points.
            left = end - fixed_window if end > fixed_window else 0
        else:
            byte_width, unit_width = widths(char)
            used_bytes += byte_width
            used_units += unit_width
            while (end - left > max_chars
                   or (max_utf8_bytes is not None and used_bytes > max_utf8_bytes)
                   or (max_utf16_units is not None and used_units > max_utf16_units)):
                byte_width, unit_width = widths(text[left])
                used_bytes -= byte_width
                used_units -= unit_width
                left += 1
        # Each possible start is added once when a new nonblank character
        # makes it eligible. Equal-cost ties use the later cut.
        if not char.isspace():
            while next_candidate < end:
                candidate = next_candidate
                next_candidate += 1
                if candidate < left or counts[candidate] >= _MAX_NONBLANK_PARTS:
                    continue
                while eligible and counts[eligible[-1]] >= counts[candidate]:
                    eligible.pop()
                eligible.append(candidate)
        while eligible and eligible[0] < left:
            eligible.popleft()
        if eligible:
            start = eligible[0]
            counts[end] = counts[start] + 1
            previous[end] = start
    if counts[length] > _MAX_NONBLANK_PARTS:
        return None
    parts: list[str] = []
    end = length
    while end:
        start = previous[end]
        parts.append(text[start:end])
        end = start
    return tuple(reversed(parts))
