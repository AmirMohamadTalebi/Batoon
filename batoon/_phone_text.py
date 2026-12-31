"""Strict lexical phone-number spelling; no real-number or identity inference."""

import unicodedata

_MAX_PHONE_TEXT_CHARS = 128
_MAX_PHONE_DIGITS = 32


def _normalize_phone_number(text: object) -> str | None:
    """Return canonical ASCII digits and an explicitly supplied leading plus."""
    if type(text) is not str or not 1 <= len(text) <= _MAX_PHONE_TEXT_CHARS:
        return None
    text = text.strip(" ")
    positive = text.startswith("+")
    digits: list[str] = []
    pending_separator = False
    for char in (text[1:] if positive else text):
        digit = unicodedata.decimal(char, -1)
        if digit >= 0:
            digits.append(str(digit))
            if len(digits) > _MAX_PHONE_DIGITS:
                return None
            pending_separator = False
        elif char in " -" and digits and not pending_separator:
            pending_separator = True
        else:
            return None
    if not digits or pending_separator:
        return None
    return ("+" if positive else "") + "".join(digits)
