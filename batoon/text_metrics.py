"""Measure plain text in explicit Unicode units without transport assumptions."""

from dataclasses import dataclass

_MAX_TEXT_CODEPOINTS = 65536
_MAX_TEXT_BYTES = 256 * 1024


@dataclass(frozen=True, slots=True, init=False)
class TextMetrics:
    """Detached counts from measure_text(), with no retained text.

    The counts describe code points, UTF-8 bytes and UTF-16 code units,
    without adding an encoding signature (a literal U+FEFF in the input is
    counted). A code point is not necessarily
    a user-perceived character: combining sequences and emoji may occupy
    several code points. Only measure_text() performs the measurement.
    """

    codepoints: int
    utf8_bytes: int
    utf16_units: int

    def __init__(self) -> None:
        raise TypeError("Use measure_text() to obtain text metrics.")

    def fits(
        self, *, max_codepoints: int | None = None,
        max_utf8_bytes: int | None = None, max_utf16_units: int | None = None,
    ) -> bool:
        """Check all caller-supplied inclusive limits, with no default platform limit.

        Supply at least one nonnegative plain integer. None means that a
        particular unit is not constrained. Zero is a valid budget. This is
        not validation of markup, authorization, a send operation or a
        platform's length policy.
        """
        if max_codepoints is None and max_utf8_bytes is None and max_utf16_units is None:
            raise ValueError("Text metrics require at least one explicit limit.")
        # Validate all supplied limits even when another limit already fails.
        for limit in (max_codepoints, max_utf8_bytes, max_utf16_units):
            if limit is not None:
                if type(limit) is not int:
                    raise TypeError("Text metric limits must be plain integers or None.")
                if limit < 0:
                    raise ValueError("Text metric limits must be nonnegative.")
        return (
            (max_codepoints is None or self.codepoints <= max_codepoints)
            and (max_utf8_bytes is None or self.utf8_bytes <= max_utf8_bytes)
            and (max_utf16_units is None or self.utf16_units <= max_utf16_units)
        )


def measure_text(text: str) -> TextMetrics:
    """Count bounded valid plain text in three explicit Unicode units.

    Accept up to 65536 code points and 256 KiB UTF-8; empty text counts as
    zero in every unit. Do not normalize text, strip whitespace, interpret
    markup, count grapheme clusters, assume a platform limit, or send data.
    UTF-16 units are counted without an encoding signature so, for example,
    a supplementary-plane emoji counts twice in that unit.
    """
    if type(text) is not str:
        raise TypeError("measure_text() requires a plain string.")
    count = len(text)
    if count > _MAX_TEXT_CODEPOINTS:
        raise ValueError("measure_text() input exceeds its code-point limit.")
    encoded: bytes | None = None
    if text.isascii():
        size = count
    else:
        try:
            encoded = text.encode("utf-8")
        except UnicodeError:
            pass
        if encoded is None:
            raise ValueError("measure_text() requires valid UTF-8 text.")
        size = len(encoded)
    if size > _MAX_TEXT_BYTES:
        raise ValueError("measure_text() input exceeds its UTF-8 byte limit.")

    if encoded is None:
        units = count
    elif size == 4 * count:
        units = 2 * count
    else:
        # Strict UTF-8 has already rejected lone surrogates. Each four-byte
        # leader adds one UTF-16 unit; none can occur in a continuation byte.
        units = (count + encoded.count(b"\xf0") + encoded.count(b"\xf1")
                 + encoded.count(b"\xf2") + encoded.count(b"\xf3") + encoded.count(b"\xf4"))
    # Keep only counts, not the encoded copy, while constructing the result.
    del encoded
    metrics = object.__new__(TextMetrics)
    object.__setattr__(metrics, "codepoints", count)
    object.__setattr__(metrics, "utf8_bytes", size)
    object.__setattr__(metrics, "utf16_units", units)
    return metrics
