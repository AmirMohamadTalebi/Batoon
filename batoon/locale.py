"""Explicit, immutable text selection from a developer-owned locale catalog."""
from collections.abc import Mapping
from dataclasses import dataclass, field
import re
from types import MappingProxyType

_MAX_LOCALES = 32
_MAX_KEYS = 128
_MAX_KEY_BYTES = 128
_MAX_TEXT_BYTES = 16 * 1024
_MAX_TOTAL_BYTES = 512 * 1024

# Deliberately only a small ASCII language[-Script][-REGION] subset.
# This is syntax normalization, not validation of the full BCP 47 registry.
_TAG = re.compile(r"[A-Za-z]{2,3}(?:-[A-Za-z]{4})?(?:-(?:[A-Za-z]{2}|[0-9]{3}))?")


def _normalized_tag(value: object) -> str | None:
    if type(value) is not str or not 2 <= len(value) <= 12 or _TAG.fullmatch(value) is None:
        return None
    return value.lower()


def _configured_tag(value: object) -> str:
    if type(value) is not str:
        raise TypeError("Locale catalog tags must be strings.")
    tag = _normalized_tag(value)
    if tag is None:
        raise ValueError("Locale catalog requires a valid ASCII language, script, or region tag.")
    return tag


def _utf8_size(value: object, *, limit: int, label: str) -> int:
    if type(value) is not str:
        raise TypeError(f"Locale catalog {label} must be a string.")
    if len(value) > limit:
        raise ValueError(f"Locale catalog {label} exceeds its UTF-8 byte limit.")
    size: int | None = None
    try:
        size = len(value.encode("utf-8"))
    except UnicodeError:
        pass
    if size is None:
        raise ValueError(f"Locale catalog {label} must contain valid UTF-8 text.")
    if size > limit:
        raise ValueError(f"Locale catalog {label} exceeds its UTF-8 byte limit.")
    return size


def _key_size(key: str) -> int:
    size = _utf8_size(key, limit=_MAX_KEY_BYTES, label="key")
    if not key.strip() or any(ord(char) < 32 or ord(char) == 127 for char in key):
        raise ValueError("Locale catalog keys must be nonblank text without ASCII control characters.")
    return size


@dataclass(frozen=True, slots=True, init=False)
class LocaleCatalog:
    """Explicit local text selection with per-key exact, primary, then default fallback.

    Only ASCII language[-Script][-REGION] tags are supported: 2–3 letters,
    optional 4-letter script, optional 2-letter or 3-digit region. Tags are
    matched case-insensitively with hyphens; whitespace, underscores and other
    variants are not normalized. This is not a full BCP 47 implementation.

    Keys are exact and case-sensitive. The default locale must provide every
    configured key, and a supplied empty string is a valid text, not absence.
    Text is returned unchanged; this does not translate, format, enforce send
    limits, or infer a user's identity, permission, or language from anything
    other than the caller's explicit optional hint.
    """

    default: str = field(repr=False)
    _translations: Mapping[str, Mapping[str, str]] = field(repr=False)

    def __init__(self, translations: dict[str, dict[str, str]], *, default: str) -> None:
        if hasattr(self, "default"):
            raise TypeError("LocaleCatalog cannot be initialized more than once.")
        default_tag = _configured_tag(default)
        if type(translations) is not dict:
            raise TypeError("Locale catalog translations must be a plain dictionary.")
        if not 1 <= len(translations) <= _MAX_LOCALES:
            raise ValueError("Locale catalog requires between 1 and 32 locales.")

        total = 0
        copied: dict[str, Mapping[str, str]] = {}
        for locale, messages in translations.items():
            tag = _configured_tag(locale)
            if tag in copied:
                raise ValueError("Locale catalog contains duplicate normalized locale tags.")
            if type(messages) is not dict:
                raise TypeError("Locale catalog locale entries must be plain dictionaries.")
            if len(messages) > _MAX_KEYS:
                raise ValueError("Locale catalog locale exceeds its key count limit.")
            total += len(tag)
            if total > _MAX_TOTAL_BYTES:
                raise ValueError("Locale catalog exceeds its total UTF-8 byte limit.")
            entries: dict[str, str] = {}
            for key, text in messages.items():
                total += _key_size(key)
                total += _utf8_size(text, limit=_MAX_TEXT_BYTES, label="text")
                if total > _MAX_TOTAL_BYTES:
                    raise ValueError("Locale catalog exceeds its total UTF-8 byte limit.")
                entries[key] = text
            copied[tag] = MappingProxyType(entries)

        default_messages = copied.get(default_tag)
        if not default_messages:
            raise ValueError("Locale catalog default must be configured and contain keys.")
        if any(key not in default_messages for messages in copied.values() for key in messages):
            raise ValueError("Locale catalog default must contain every configured key.")

        object.__setattr__(self, "default", default_tag)
        object.__setattr__(self, "_translations", MappingProxyType(copied))

    def text(self, key: str, *, language_code: object = None) -> str:
        """Return configured text unchanged; invalid or missing hints use the default.

        A valid hint first tries the exact tag for this key, then its primary
        language, never another region or an intermediate script. Unknown
        keys raise a neutral KeyError; invalid hints are not errors.
        """
        _key_size(key)
        default_messages = self._translations[self.default]
        if key not in default_messages:
            raise KeyError("Locale catalog key is not configured.")
        tag = _normalized_tag(language_code)
        if tag is not None:
            primary = tag.split("-", 1)[0]
            for candidate in (tag, primary):
                messages = self._translations.get(candidate)
                if messages is not None and key in messages:
                    return messages[key]
        return default_messages[key]
