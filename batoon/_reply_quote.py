"""Private bounded selection for a plain native Telegram reply quote."""
from __future__ import annotations


def valid_quote_message_date(raw: dict[str, object]) -> bool:
    """Reject explicit inaccessible or malformed native dates; partial receipts
    with no reported date keep their existing local inspection semantics."""
    if "date" not in raw:
        return True
    value = raw["date"]
    return type(value) is int and 0 < value < 2**63


def _valid_entity_kind(value: object) -> bool:
    # Same nonblank, valid-Unicode requirement as native reported entities.
    # Unknown valid kinds remain inspectable as wire metadata.
    if type(value) is not str or not value.strip():
        return False
    try:
        value.encode("utf-8")
    except UnicodeError:
        return False
    return True


def plain_quote_position(
    source: object, entities: object, quote: object, start: object,
) -> int:
    """Check exact Python character selection and return UTF-16 wire offset.

    No formatting reconstruction or rich messages. Entity spans overlapping
    the requested plain-text range reject instead of dropping formatting.
    """
    if type(source) is not str or not 1 <= len(source) <= 4096:
        raise ValueError("The original message must report bounded plain text or caption.")
    if type(quote) is not str:
        raise TypeError("quote must be a string.")
    if not 1 <= len(quote) <= 1024 or not quote.strip():
        raise ValueError("quote must contain 1 to 1024 characters of non-whitespace text.")
    try:
        encoded = source.encode("utf-16-le")
        quoted = quote.encode("utf-16-le")
    except UnicodeError:
        raise ValueError("The source and quote must be valid Unicode text.") from None

    if start is None:
        selected = source.find(quote)
        if selected < 0:
            raise ValueError("The quote is not present verbatim in the reported message.")
        if source.find(quote, selected + 1) >= 0:
            raise ValueError("The quote appears more than once; specify its start index.")
    else:
        if type(start) is not int:
            raise TypeError("start must be a Python character index or None.")
        selected = start
        if not 0 <= selected <= len(source) - len(quote) or not source.startswith(quote, selected):
            raise ValueError("The quote does not match the specified start index.")

    offset = len(source[:selected].encode("utf-16-le")) // 2
    end = offset + len(quoted) // 2
    units = len(encoded) // 2

    def boundary(index: int) -> bool:
        return index == units or not 0xDC <= encoded[index * 2 + 1] <= 0xDF

    if type(entities) is not list or len(entities) > 256:
        raise ValueError("Unsupported or malformed source entity list.")
    for item in entities:
        if (type(item) is not dict or any(type(key) is not str for key in item)
                or not _valid_entity_kind(item.get("type"))):
            raise ValueError("Unsupported or malformed source entity.")
        entity_start, length = item.get("offset"), item.get("length")
        if (type(entity_start) is not int or type(length) is not int
                or not 0 <= entity_start < units or not 0 < length <= units - entity_start
                or not boundary(entity_start) or not boundary(entity_start + length)):
            raise ValueError("Unsupported or malformed source entity span.")
        if entity_start < end and entity_start + length > offset:
            raise ValueError("The selected quote intersects a formatted span; use explicit reply parameters.")
    return offset


def inspect_quote_record(
    record: object, original: dict[str, object],
) -> tuple[str, int, bool, bool | None] | None:
    """Inspect reported plain-text quote metadata, not server freshness."""
    if (type(record) is not dict or any(type(key) is not str for key in record)
            or "rich_texts" in record):
        return None
    text, position = record.get("text"), record.get("position")
    if (type(text) is not str or not 1 <= len(text) <= 1024
            or type(position) is not int or not 0 <= position <= 8192
            or ("is_manual" in record and record["is_manual"] is not True)):
        return None
    try:
        encoded = text.encode("utf-16-le")
    except UnicodeError:
        return None
    units = len(encoded) // 2

    # Formatting is not promoted into a typed record, but contradictory
    # spans must not become an apparently valid selection. Preserve raw.
    entities = record.get("entities", [])
    if type(entities) is not list or len(entities) > 256:
        return None
    for item in entities:
        if (type(item) is not dict or any(type(key) is not str for key in item)
                or not _valid_entity_kind(item.get("type"))):
            return None
        start, length = item.get("offset"), item.get("length")
        if (type(start) is not int or type(length) is not int
                or not 0 <= start < units or not 0 < length <= units - start):
            return None
        end = start + length
        if (0xDC <= encoded[start * 2 + 1] <= 0xDF
                or end < units and 0xDC <= encoded[end * 2 + 1] <= 0xDF):
            return None

    # The provider calls position approximate. An exact match is an optional
    # observation, never a precondition for trusting the wire-reported text.
    matches: bool | None = None
    if ("rich_message" not in original and "rich_texts" not in original
            and ("text" in original) != ("caption" in original)):
        source = original.get("text", original.get("caption"))
        if type(source) is str and len(source) <= 4096:
            try:
                source_utf16 = source.encode("utf-16-le")
            except UnicodeError:
                pass
            else:
                start_byte = position * 2
                matches = source_utf16[start_byte:start_byte + len(encoded)] == encoded
    return text, position, record.get("is_manual") is True, matches
