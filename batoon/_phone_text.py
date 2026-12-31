"""Strict lexical phone-number spelling; no real-number or identity inference."""

import re
import unicodedata

_MAX_PHONE_TEXT_CHARS = 128
_MAX_PHONE_DIGITS = 32
_ASCII_DIGITS = "0123456789"
_SEPARATED_DIGITS = re.compile(r"\d+(?:[ -]\d+)*")


def _normalize_phone_number(text: object) -> str | None:
    """Return canonical ASCII digits and an explicitly supplied leading plus."""
    if type(text) is not str or not 1 <= len(text) <= _MAX_PHONE_TEXT_CHARS:
        return None
    text = text.strip(" ")
    positive = text.startswith("+")
    body = text[1:] if positive else text
    if not body:
        return None
    # Fast path for uninterrupted Unicode decimals. For a separated
    # spelling, require exactly the original runs of decimal digits with
    # single ASCII space/hyphen separators before removing those separators.
    if not body.isdecimal():
        if not body[0].isdecimal() or _SEPARATED_DIGITS.fullmatch(body) is None:
            return None
        body = body.replace(" ", "").replace("-", "")
    if len(body) > _MAX_PHONE_DIGITS:
        return None
    if body.isascii():
        canonical = body
    elif len(body) == 1:
        canonical = _ASCII_DIGITS[unicodedata.decimal(body)]
    else:
        canonical = "".join([_ASCII_DIGITS[unicodedata.decimal(char)] for char in body])
    return ("+" if positive else "") + canonical
