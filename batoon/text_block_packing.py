"""Pack developer-owned whole text blocks under explicit plain-text budgets."""

from .text_metrics import _MAX_TEXT_BYTES, _MAX_TEXT_CODEPOINTS, measure_text

_MAX_BLOCKS = 4096


def pack_text_blocks(
    blocks: list[str] | tuple[str, ...], *, max_chars: int,
    separator: str = "\n\n", max_utf8_bytes: int | None = None,
    max_utf16_units: int | None = None, prefix: str = "", suffix: str = "",
) -> tuple[str, ...]:
    """Greedily pack complete consecutive blocks into bounded text chunks.

    Each chunk contains as many following whole blocks as fit every supplied
    budget, with the literal separator inserted between blocks in that
    chunk. This minimizes the number of consecutive chunks without
    splitting or reordering blocks. No extra leading or trailing separator
    is added. Optional literal prefix/suffix surround every chunk,
    counting against all supplied budgets; no extra delimiter is inserted.
    After removing those exact decorations from each chunk, joining the
    remaining chunks reproduces the conceptual joined input exactly. If
    chunks are sent separately, the separator between chunks is not part
    of either sent text.

    The input is a plain list or tuple of at most 4096 nonblank plain
    strings. Empty input returns (). The separator is a plain string,
    possibly empty. The conceptual joined input, including every
    separator, must fit 65536 code points and 256 KiB UTF-8; each block,
    separator, prefix and suffix must be individually valid text within
    these bounds. The total emitted text including repeated prefix/suffix
    must also stay within 65536 code points and 256 KiB UTF-8. Empty input
    emits nothing, even with decorations; all strings are still validated.
    max_chars must be a plain integer in 1..65536; optional byte and
    UTF-16 unit limits must be positive plain integers or None. Those
    budgets count exact code points, UTF-8 bytes and UTF-16 code units of
    each returned chunk, including separators within it.

    If any block cannot fit by itself, or any configuration/input is
    invalid, the entire call raises without yielding partial output.
    No trimming, markup interpretation, grapheme counting, platform limit
    assumption or send is performed.
    """
    if type(max_chars) is not int:
        raise TypeError("Text block max_chars must be a plain integer.")
    if not 1 <= max_chars <= _MAX_TEXT_CODEPOINTS:
        raise ValueError("Text block max_chars must be between 1 and 65536.")
    for limit in (max_utf8_bytes, max_utf16_units):
        if limit is not None:
            if type(limit) is not int:
                raise TypeError("Text block optional limits must be plain integers or None.")
            if limit <= 0:
                raise ValueError("Text block optional limits must be positive.")

    if type(blocks) is not list and type(blocks) is not tuple:
        raise TypeError("Text blocks must be a plain list or tuple.")
    if len(blocks) > _MAX_BLOCKS:
        raise ValueError("Text block packing accepts at most 4096 blocks.")
    snapshot = tuple(blocks[:_MAX_BLOCKS + 1])
    if len(snapshot) > _MAX_BLOCKS:
        raise ValueError("Text block packing accepts at most 4096 blocks.")
    delimiter = measure_text(separator)
    sep_chars, sep_bytes, sep_units = delimiter.codepoints, delimiter.utf8_bytes, delimiter.utf16_units

    fixed_chars = fixed_bytes = fixed_units = 0
    # Keep the usual empty-decoration route allocation-free here, while
    # still rejecting non-native types and invalid explicit decorations.
    if type(prefix) is not str or prefix:
        beginning = measure_text(prefix)
        fixed_chars, fixed_bytes, fixed_units = beginning.codepoints, beginning.utf8_bytes, beginning.utf16_units
    if type(suffix) is not str or suffix:
        ending = measure_text(suffix)
        fixed_chars += ending.codepoints
        fixed_bytes += ending.utf8_bytes
        fixed_units += ending.utf16_units

    chunks: list[str] = []
    current: list[str] = []
    total_chars = total_bytes = 0
    chars = size = units = 0
    emitted_chars = emitted_bytes = 0

    def fits(c: int, b: int, u: int) -> bool:
        return (c <= max_chars
                and (max_utf8_bytes is None or b <= max_utf8_bytes)
                and (max_utf16_units is None or u <= max_utf16_units))

    def finish() -> None:
        nonlocal emitted_chars, emitted_bytes
        if not fixed_chars:
            chunks.append(separator.join(current))
            return
        emitted_chars += chars
        emitted_bytes += size
        if emitted_chars > _MAX_TEXT_CODEPOINTS or emitted_bytes > _MAX_TEXT_BYTES:
            raise ValueError("Text block packing exceeds its total emitted text size limits.")
        chunks.append(prefix + separator.join(current) + suffix)

    for index, block in enumerate(snapshot):
        metrics = measure_text(block)
        if not block.strip():
            raise ValueError("Text blocks cannot be empty or whitespace only.")
        block_chars, block_bytes, block_units = metrics.codepoints, metrics.utf8_bytes, metrics.utf16_units
        total_chars += block_chars + (sep_chars if index else 0)
        total_bytes += block_bytes + (sep_bytes if index else 0)
        if total_chars > _MAX_TEXT_CODEPOINTS or total_bytes > _MAX_TEXT_BYTES:
            raise ValueError("Text block packing exceeds its total text size limits.")
        if not fits(fixed_chars + block_chars, fixed_bytes + block_bytes, fixed_units + block_units):
            raise ValueError("A complete text block cannot fit the supplied chunk limits.")

        if current:
            candidate = (chars + sep_chars + block_chars,
                         size + sep_bytes + block_bytes,
                         units + sep_units + block_units)
            if fits(*candidate):
                current.append(block)
                chars, size, units = candidate
                continue
            finish()
        current = [block]
        chars, size, units = (fixed_chars + block_chars, fixed_bytes + block_bytes,
                              fixed_units + block_units)

    if current:
        finish()
    return tuple(chunks)
