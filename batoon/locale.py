"""Explicit, immutable text selection from a developer-owned locale catalog."""
from collections.abc import Mapping
from dataclasses import dataclass, field
import re
from types import MappingProxyType
from typing import Literal, Self, NoReturn

from .state import _JSONValue

_MAX_LOCALES = 32
_MAX_KEYS = 128
_MAX_KEY_BYTES = 128
_MAX_TEXT_BYTES = 16 * 1024
_MAX_TOTAL_BYTES = 512 * 1024

# Exactly the ASCII C0 controls and DEL; non-ASCII code points keep their
# previous validation and whitespace behavior.
_KEY_CONTROL = re.compile(r"[\x00-\x1f\x7f]")

# Deliberately only a small ASCII language[-Script][-REGION] subset.
# This is syntax normalization, not validation of the full BCP 47 registry.
_TAG = re.compile(r"[A-Za-z]{2,3}(?:-[A-Za-z]{4})?(?:-(?:[A-Za-z]{2}|[0-9]{3}))?")
_RENDER_NAME = re.compile(r"[A-Za-z_][A-Za-z_0-9]{0,63}")
_RENDER_TOKEN = re.compile(r"\{\{|\}\}|\{([A-Za-z_][A-Za-z_0-9]{0,63})\}|[{}]")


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
    if not key.strip() or _KEY_CONTROL.search(key) is not None:
        raise ValueError("Locale catalog keys must be nonblank text without ASCII control characters.")
    return size


_LocaleSource = Literal["exact", "primary", "default"]


def _resolve_locale_messages(
    translations: Mapping[str, Mapping[str, str]],
    default_messages: Mapping[str, str],
    key: str,
    tag: str | None,
) -> tuple[_LocaleSource, Mapping[str, str]]:
    if tag is not None:
        messages = translations.get(tag)
        if messages is not None and key in messages:
            return "exact", messages
        primary = tag.split("-", 1)[0]
        if primary != tag:
            messages = translations.get(primary)
            if messages is not None and key in messages:
                return "primary", messages
    return "default", default_messages


@dataclass(frozen=True, slots=True, init=False)
class LocaleCoverage:
    """Counts of configured keys resolved by each local fallback source."""

    exact: int
    primary: int
    default: int
    total: int

    def __init__(self) -> None:
        raise TypeError("Use LocaleCatalog.coverage to obtain a report.")

    @classmethod
    def _create(cls, exact: int, primary: int, default: int) -> Self:
        result = object.__new__(cls)
        object.__setattr__(result, "exact", exact)
        object.__setattr__(result, "primary", primary)
        object.__setattr__(result, "default", default)
        object.__setattr__(result, "total", exact + primary + default)
        return result

    def __copy__(self) -> Self:
        return self

    def __deepcopy__(self, memo: object) -> Self:
        return self

    def __reduce_ex__(self, protocol: object) -> NoReturn:
        raise TypeError("Locale coverage reports cannot be serialized.")

    def __setstate__(self, state: object) -> None:
        raise TypeError("Locale coverage reports cannot be restored.")


@dataclass(frozen=True, slots=True, init=False)
class LocaleTemplateIssue:
    """One configured locale's structural template problem, without text or values.

    A malformed template reports no partial names. A placeholder mismatch
    reports distinct missing names in caller order and unexpected names in
    first-occurrence order. The explicit normalized locale tag identifies the
    configured source, not a user's language.
    """

    locale: str
    reason: Literal["malformed", "placeholder_mismatch"]
    missing_names: tuple[str, ...] = field(repr=False)
    unexpected_names: tuple[str, ...] = field(repr=False)

    def __init__(self) -> None:
        raise TypeError("Use LocaleCatalog.inspect_template to obtain an issue.")

    @classmethod
    def _create(
        cls, locale: str, reason: Literal["malformed", "placeholder_mismatch"], *,
        missing_names: tuple[str, ...] = (), unexpected_names: tuple[str, ...] = (),
    ) -> Self:
        result = object.__new__(cls)
        object.__setattr__(result, "locale", locale)
        object.__setattr__(result, "reason", reason)
        object.__setattr__(result, "missing_names", missing_names)
        object.__setattr__(result, "unexpected_names", unexpected_names)
        return result

    def __copy__(self) -> Self:
        return self

    def __deepcopy__(self, memo: object) -> Self:
        return self

    def __reduce_ex__(self, protocol: object) -> NoReturn:
        raise TypeError("Locale template issues cannot be serialized.")

    def __setstate__(self, state: object) -> None:
        raise TypeError("Locale template issues cannot be restored.")


def _template_names(template: str) -> dict[str, None] | None:
    names: dict[str, None] = {}
    for match in _RENDER_TOKEN.finditer(template):
        if (name := match[1]) is not None:
            names[name] = None
        elif len(match[0]) != 2:
            return None
    return names


class _LocaleAuditValue:
    __slots__ = ()

    def __copy__(self) -> Self:
        return self

    def __deepcopy__(self, memo: object) -> Self:
        return self

    def __reduce_ex__(self, protocol: object) -> NoReturn:
        raise TypeError("Locale audit reports cannot be serialized.")



@dataclass(frozen=True, slots=True, init=False)
class LocaleAuditMissingKeys(_LocaleAuditValue):
    """Keys not explicitly translated for one configured locale."""

    locale: str
    keys: tuple[str, ...] = field(repr=False)

    def __init__(self) -> None:
        raise TypeError("Use LocaleCatalog.audit to obtain a report.")

    def __setstate__(self, state: object) -> None:
        raise TypeError("Locale audit reports cannot be restored.")

    @classmethod
    def _create(cls, locale: str, keys: tuple[str, ...]) -> Self:
        result = object.__new__(cls)
        object.__setattr__(result, "locale", locale)
        object.__setattr__(result, "keys", keys)
        return result


@dataclass(frozen=True, slots=True, init=False)
class LocaleAuditTemplateIssue(_LocaleAuditValue):
    """A malformed explicit template or mismatch against its default."""

    locale: str
    key: str = field(repr=False)
    reason: Literal["malformed", "placeholder_mismatch"]
    missing_names: tuple[str, ...] = field(repr=False)
    unexpected_names: tuple[str, ...] = field(repr=False)

    def __init__(self) -> None:
        raise TypeError("Use LocaleCatalog.audit to obtain a report.")

    def __setstate__(self, state: object) -> None:
        raise TypeError("Locale audit reports cannot be restored.")

    @classmethod
    def _create(
        cls, locale: str, key: str, reason: Literal["malformed", "placeholder_mismatch"], *,
        missing_names: tuple[str, ...] = (), unexpected_names: tuple[str, ...] = (),
    ) -> Self:
        result = object.__new__(cls)
        object.__setattr__(result, "locale", locale)
        object.__setattr__(result, "key", key)
        object.__setattr__(result, "reason", reason)
        object.__setattr__(result, "missing_names", missing_names)
        object.__setattr__(result, "unexpected_names", unexpected_names)
        return result


@dataclass(frozen=True, slots=True, init=False)
class LocaleAudit(_LocaleAuditValue):
    """Immutable catalog-wide exact translation coverage and template diagnostics."""

    missing_keys: tuple[LocaleAuditMissingKeys, ...]
    template_issues: tuple[LocaleAuditTemplateIssue, ...]

    def __init__(self) -> None:
        raise TypeError("Use LocaleCatalog.audit to obtain a report.")

    def __setstate__(self, state: object) -> None:
        raise TypeError("Locale audit reports cannot be restored.")

    @classmethod
    def _create(
        cls, missing_keys: tuple[LocaleAuditMissingKeys, ...],
        template_issues: tuple[LocaleAuditTemplateIssue, ...],
    ) -> Self:
        result = object.__new__(cls)
        object.__setattr__(result, "missing_keys", missing_keys)
        object.__setattr__(result, "template_issues", template_issues)
        return result


@dataclass(frozen=True, slots=True, init=False)
class LocaleCatalog:
    """Explicit local text selection with per-key exact, primary, then default fallback.

    Only ASCII language[-Script][-REGION] tags are supported: 2–3 letters,
    optional 4-letter script, optional 2-letter or 3-digit region. Tags are
    matched case-insensitively with hyphens; whitespace, underscores and other
    variants are not normalized. This is not a full BCP 47 implementation.

    Keys are exact and case-sensitive. The default locale must provide every
    configured key, and a supplied empty string is a valid text, not absence.
    The text() method returns text unchanged; render() substitutes explicit
    values. Neither translates, enforces send limits, nor infers a user's identity, permission, or language from anything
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

    def to_dict(self) -> dict[str, _JSONValue]:
        """Export a fresh version-1 developer translation configuration.

        Preserve canonical stored locale tags, every explicit literal text,
        and the configured locale/key order in ordered lists. Missing entries
        stay missing; an explicit empty string stays present. The snapshot
        contains the translation texts themselves, not rendered values,
        caller language hints, user data or an audit result. No I/O occurs.
        """
        locales: list[_JSONValue] = []
        for tag, messages in self._translations.items():
            entries: list[_JSONValue] = []
            for key, text in messages.items():
                pair: list[_JSONValue] = [key, text]
                entries.append(pair)
            locales.append({"tag": tag, "entries": entries})
        return {"schema_version": 1, "default": self.default, "locales": locales}

    @classmethod
    def from_dict(cls, payload: object) -> Self:
        """Restore the closed version-1 ordered translation configuration.

        Validate the plain dictionary/list shape and reject duplicate
        normalized locale tags or exact keys before collapsing any pairs.
        Reuse the native constructor's existing limits, text validation and
        default completeness rules. No template is rendered, repaired or
        audited implicitly: malformed configured templates remain literal
        texts for the existing audit/render behavior. No storage or I/O.
        """
        if type(payload) is not dict:
            raise TypeError("Locale catalog snapshot must be a plain dictionary.")
        if len(payload) != 3:
            raise ValueError("Locale catalog snapshot requires exactly its supported fields.")
        record: dict[str, object] = {}
        for key, value in payload.items():
            if type(key) is not str:
                raise TypeError("Locale catalog snapshot keys must be plain strings.")
            if key not in ("schema_version", "default", "locales"):
                raise ValueError("Locale catalog snapshot requires exactly its supported fields.")
            record[key] = value
        if record.keys() != {"schema_version", "default", "locales"}:
            raise ValueError("Locale catalog snapshot requires exactly its supported fields.")
        version = record["schema_version"]
        if type(version) is not int:
            raise TypeError("Locale catalog snapshot version must be a plain integer.")
        if version != 1:
            raise ValueError("Unsupported locale catalog snapshot version.")
        default = _configured_tag(record["default"])
        raw_locales = record["locales"]
        if type(raw_locales) is not list:
            raise TypeError("Locale catalog snapshot locales must be a plain list.")
        if not 1 <= len(raw_locales) <= _MAX_LOCALES:
            raise ValueError("Locale catalog requires between 1 and 32 locales.")
        locales = tuple(raw_locales[:_MAX_LOCALES + 1])
        if not 1 <= len(locales) <= _MAX_LOCALES:
            raise ValueError("Locale catalog requires between 1 and 32 locales.")
        translations: dict[str, dict[str, str]] = {}
        for raw_locale in locales:
            if type(raw_locale) is not dict:
                raise TypeError("Locale catalog snapshot locale must be a plain dictionary.")
            if len(raw_locale) != 2:
                raise ValueError("Locale catalog snapshot locale requires exactly its supported fields.")
            locale: dict[str, object] = {}
            for field_name, value in raw_locale.items():
                if type(field_name) is not str:
                    raise TypeError("Locale catalog snapshot keys must be plain strings.")
                if field_name not in ("tag", "entries"):
                    raise ValueError("Locale catalog snapshot locale requires exactly its supported fields.")
                locale[field_name] = value
            if locale.keys() != {"tag", "entries"}:
                raise ValueError("Locale catalog snapshot locale requires exactly its supported fields.")
            tag = _configured_tag(locale["tag"])
            if tag in translations:
                raise ValueError("Locale catalog contains duplicate normalized locale tags.")
            raw_entries = locale["entries"]
            if type(raw_entries) is not list:
                raise TypeError("Locale catalog snapshot entries must be a plain list.")
            if len(raw_entries) > _MAX_KEYS:
                raise ValueError("Locale catalog locale exceeds its key count limit.")
            entries = tuple(raw_entries[:_MAX_KEYS + 1])
            if len(entries) > _MAX_KEYS:
                raise ValueError("Locale catalog locale exceeds its key count limit.")
            messages: dict[str, str] = {}
            for row in entries:
                if type(row) is not list:
                    raise TypeError("Locale catalog snapshot entries must be plain lists.")
                if len(row) != 2:
                    raise ValueError("Locale catalog snapshot entry requires exactly two values.")
                pair = tuple(row[:3])
                if len(pair) != 2:
                    raise ValueError("Locale catalog snapshot entry requires exactly two values.")
                key, text = pair
                if type(key) is not str or type(text) is not str:
                    raise TypeError("Locale catalog snapshot entries require plain strings.")
                _key_size(key)
                if key in messages:
                    raise ValueError("Locale catalog snapshot contains duplicate exact keys.")
                messages[key] = text
            translations[tag] = messages
        return cls(translations, default=default)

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
        _, messages = _resolve_locale_messages(
            self._translations, default_messages, key, _normalized_tag(language_code)
        )
        return messages[key]

    def render(
        self, key: str, values: dict[str, str], *, language_code: object = None,
    ) -> str:
        """Render simple {name} placeholders with literal caller-supplied text.

        Double braces represent literal braces. Attribute access, indexing,
        conversions, formatting directives and recursive evaluation are not
        supported. Use up to 128 plain string entries; the result is capped at
        16 KiB of UTF-8. Missing names and malformed syntax fail explicitly.
        """
        template = self.text(key, language_code=language_code)
        if type(values) is not dict:
            raise TypeError("Locale catalog render values must be a plain dictionary.")
        if len(values) > _MAX_KEYS:
            raise ValueError("Locale catalog render values exceed their count limit.")
        replacements: dict[str, tuple[str, int]] = {}
        for name, value in values.items():
            if type(name) is not str:
                raise TypeError("Locale catalog render names must be strings.")
            if _RENDER_NAME.fullmatch(name) is None:
                raise ValueError("Locale catalog render requires simple ASCII names.")
            replacements[name] = (value, _utf8_size(value, limit=_MAX_TEXT_BYTES, label="render value"))

        parts: list[str] = []
        previous = size = 0
        for match in _RENDER_TOKEN.finditer(template):
            literal = template[previous:match.start()]
            size += len(literal.encode("utf-8"))
            parts.append(literal)
            if (name := match[1]) is not None:
                replacement = replacements.get(name)
                if replacement is None:
                    raise KeyError("Locale catalog render value is missing.")
                value, value_size = replacement
                size += value_size
                parts.append(value)
            elif len(token := match[0]) == 2:
                size += 1
                parts.append(token[0])
            else:
                raise ValueError("Locale catalog template has invalid placeholder syntax.")
            if size > _MAX_TEXT_BYTES:
                raise ValueError("Locale catalog rendered text exceeds its UTF-8 byte limit.")
            previous = match.end()
        tail = template[previous:]
        if size + len(tail.encode("utf-8")) > _MAX_TEXT_BYTES:
            raise ValueError("Locale catalog rendered text exceeds its UTF-8 byte limit.")
        parts.append(tail)
        return "".join(parts)

    def inspect_template(
        self, key: str, *, names: tuple[str, ...],
    ) -> tuple[LocaleTemplateIssue, ...]:
        """Check a selected key's configured translations against explicit names.

        Use zero to 128 distinct simple ASCII placeholder names, matching
        render()'s grammar. Double braces are literal, and repeated valid
        placeholders count once. An empty tuple means no placeholders are
        expected. Inspect each locale that explicitly contains the key, in
        configuration order; an omitted entry needs no separate issue because
        its configured fallback source is already included. Malformed syntax
        takes precedence over name mismatches and exposes no partial names.

        An empty result means the configured templates structurally match the
        requested set. It does not guarantee rendered size, translation
        accuracy, provider delivery, or suitability for any markup mode.
        No render values, text, or inferred language are used or returned.
        """
        _key_size(key)
        if key not in self._translations[self.default]:
            raise KeyError("Locale catalog key is not configured.")
        if type(names) is not tuple:
            raise TypeError("Locale template names must be a plain tuple.")
        if len(names) > _MAX_KEYS:
            raise ValueError("Locale template names exceed their count limit.")
        expected: set[str] = set()
        for name in names:
            if type(name) is not str:
                raise TypeError("Locale template names must be strings.")
            if _RENDER_NAME.fullmatch(name) is None:
                raise ValueError("Locale templates require simple ASCII names.")
            if name in expected:
                raise ValueError("Locale template names must be distinct.")
            expected.add(name)

        issues: list[LocaleTemplateIssue] = []
        for locale, messages in self._translations.items():
            if key not in messages:
                continue
            actual: dict[str, None] = {}
            for match in _RENDER_TOKEN.finditer(messages[key]):
                if (name := match[1]) is not None:
                    actual[name] = None
                elif len(match[0]) != 2:
                    issues.append(LocaleTemplateIssue._create(locale, "malformed"))
                    break
            else:
                missing = tuple(name for name in names if name not in actual)
                unexpected = tuple(name for name in actual if name not in expected)
                if missing or unexpected:
                    issues.append(LocaleTemplateIssue._create(
                        locale, "placeholder_mismatch",
                        missing_names=missing, unexpected_names=unexpected,
                    ))
        return tuple(issues)

    def audit(self) -> LocaleAudit:
        """Audit developer-owned templates against the configured default.

        List absent exact keys for each configured locale, not failures of
        fallback. Explicit empty strings are present. Check every explicitly
        configured template using render()'s literal brace grammar, comparing
        distinct placeholder names against the default's names for that key.
        Malformed templates report no partial names; a malformed default
        prevents mismatch comparisons for that key, but other malformed
        explicit templates are still reported.

        Reports follow configured locale order, then default key order;
        missing/unexpected placeholder names follow first occurrence in their
        respective templates. No text, render values, or inferred user
        language are returned. This checks structure only, not translation
        accuracy, render-value count/size limits, markup, or delivery.
        """
        defaults = self._translations[self.default]
        expected = {key: _template_names(text) for key, text in defaults.items()}
        omissions: list[LocaleAuditMissingKeys] = []
        issues: list[LocaleAuditTemplateIssue] = []
        for locale, messages in self._translations.items():
            missing_keys = tuple(key for key in defaults if key not in messages)
            if missing_keys:
                omissions.append(LocaleAuditMissingKeys._create(locale, missing_keys))
            for key in defaults:
                if key not in messages:
                    continue
                baseline = expected[key]
                actual = baseline if locale == self.default else _template_names(messages[key])
                if actual is None:
                    issues.append(LocaleAuditTemplateIssue._create(locale, key, "malformed"))
                elif baseline is not None:
                    missing = tuple(name for name in baseline if name not in actual)
                    unexpected = tuple(name for name in actual if name not in baseline)
                    if missing or unexpected:
                        issues.append(LocaleAuditTemplateIssue._create(
                            locale, key, "placeholder_mismatch",
                            missing_names=missing, unexpected_names=unexpected,
                        ))
        return LocaleAudit._create(tuple(omissions), tuple(issues))

    def coverage(self, *, language_code: object = None) -> LocaleCoverage:
        """Count exact, primary, and default resolutions of all configured keys.

        Only the fallback source counts are retained, not text, keys, or the
        language hint. This does not assess translation quality.
        """
        tag = _normalized_tag(language_code)
        translations = self._translations
        total = len(translations[self.default])
        if tag is None:
            return LocaleCoverage._create(0, 0, total)

        # Every locale is an immutable subset of the default key set. Count
        # each fallback once rather than resolving every key independently.
        exact_messages = translations.get(tag)
        exact = len(exact_messages) if exact_messages is not None else 0
        if exact == total:
            return LocaleCoverage._create(total, 0, 0)

        separator = tag.find("-")
        if separator < 0:
            return LocaleCoverage._create(exact, 0, total - exact)
        primary_messages = translations.get(tag[:separator])
        if not primary_messages:
            return LocaleCoverage._create(exact, 0, total - exact)
        primary = len(primary_messages)
        if exact_messages:
            if primary == total:
                primary -= exact
            elif primary == 1:
                primary = 0 if next(iter(primary_messages)) in exact_messages else 1
            elif exact == 1:
                if next(iter(exact_messages)) in primary_messages:
                    primary -= 1
            else:
                primary -= len(primary_messages.keys() & exact_messages.keys())
        return LocaleCoverage._create(exact, primary, total - exact - primary)
