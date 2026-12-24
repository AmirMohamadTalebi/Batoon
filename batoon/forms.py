"""Small opt-in validators for ordinary message text, independent of routing/state."""
from dataclasses import dataclass, field
from datetime import date
from typing import Generic, Literal, TypeVar, cast

from ._persian_letters import _fold_persian_letters

_ValueT = TypeVar("_ValueT", int, str)
_Kind = Literal["integer", "text", "choice", "iso_date"]
FormReason = Literal[
    "missing", "not_text", "invalid_unicode", "input_too_large", "invalid_integer",
    "out_of_range", "too_short", "too_long", "not_a_choice", "invalid_date",
]
_REASONS = (
    "missing", "not_text", "invalid_unicode", "input_too_large", "invalid_integer",
    "out_of_range", "too_short", "too_long", "not_a_choice", "invalid_date",
)
_MAX_INPUT_CHARS = 4096
_MAX_INPUT_BYTES = 16 * 1024
_MAX_INTEGER_DIGITS = 64
_MAX_INTEGER = 10**_MAX_INTEGER_DIGITS - 1
_MAX_CHOICES = 128
_MAX_CHOICE_BYTES = 512 * 1024


@dataclass(frozen=True, slots=True, init=False)
class FormResult(Generic[_ValueT]):
    """A result container; its repr never shows the value.

    Only FormField.parse() applies a configured rule. Direct construction
    checks type/reason consistency, not a field rule or authorization.
    """

    value: _ValueT | None = field(repr=False)
    reason: FormReason | None

    def __init__(self, value: _ValueT | None, reason: FormReason | None) -> None:
        if hasattr(self, "value"):
            raise TypeError("FormResult cannot be initialized more than once.")
        if reason is None:
            if type(value) not in (int, str):
                raise ValueError("A successful form result requires a text or integer value.")
        elif type(reason) is not str or reason not in _REASONS or value is not None:
            raise ValueError("A rejected form result requires a known reason and no value.")
        object.__setattr__(self, "value", value)
        object.__setattr__(self, "reason", reason)

    @property
    def ok(self) -> bool:
        """True even for a legitimately accepted empty string or zero."""
        return self.reason is None


def _inspect_text(value: object) -> tuple[FormReason | None, int]:
    if value is None:
        return "missing", 0
    if type(value) is not str:
        return "not_text", 0
    # Bound before encoding or trimming, not just the normalized result.
    if len(value) > _MAX_INPUT_CHARS:
        return "input_too_large", 0
    try:
        size = len(value.encode("utf-8"))
    except UnicodeError:
        return "invalid_unicode", 0
    if size > _MAX_INPUT_BYTES:
        return "input_too_large", 0
    return None, size


def _check_trim(trim: bool) -> None:
    if type(trim) is not bool:
        raise TypeError("Form field trim must be a boolean.")


def _parse_iso_date(text: str) -> date | None:
    """Parse only 4-2-2 Unicode decimal digits with ASCII hyphens."""
    if len(text) != 10 or text[4] != "-" or text[7] != "-":
        return None
    year, month, day = text[:4], text[5:7], text[8:]
    if not all(part.isdecimal() for part in (year, month, day)):
        return None
    try:
        # date validates the proleptic Gregorian calendar, including leap
        # days. int() accepts Unicode decimal digits without normalization
        # or unbounded conversion (each group is at most four digits).
        return date(int(year), int(month), int(day))
    except ValueError:
        return None


def _date_bound(value: object, default: date) -> date:
    if value is None:
        return default
    if type(value) is not str:
        raise TypeError("Form date bounds must be plain strings or None.")
    result = _parse_iso_date(value)
    if result is None:
        raise ValueError("Form date bounds must be valid Gregorian YYYY-MM-DD dates.")
    return result


@dataclass(frozen=True, slots=True, init=False)
class FormField(Generic[_ValueT]):
    """A reusable, immutable validation rule; create through its factory methods.

    Pass ordinary message text explicitly (e.g. field.parse(message.text)).
    This does not route commands/callbacks, answer messages, mutate state,
    infer identity/permissions, or perform I/O. Invalid user input returns a
    result, while invalid developer configuration raises a neutral exception.
    Raw input is limited to 4096 Unicode code points and 16 KiB UTF-8 before
    any optional whitespace trimming.
    """

    _kind: _Kind
    _minimum: int = field(repr=False)
    _maximum: int = field(repr=False)
    _trim: bool = field(repr=False)
    _choices: tuple[str, ...] = field(repr=False)
    _persian_letters: bool = field(repr=False)

    def __init__(self) -> None:
        raise TypeError("Use FormField.integer(), FormField.text(), FormField.choice(), or FormField.iso_date().")

    @staticmethod
    def _create(
        kind: _Kind, *, minimum: int, maximum: int, trim: bool, choices: tuple[str, ...] = (),
        persian_letters: bool = False,
    ) -> "FormField[int] | FormField[str]":
        value = object.__new__(FormField)
        object.__setattr__(value, "_kind", kind)
        object.__setattr__(value, "_minimum", minimum)
        object.__setattr__(value, "_maximum", maximum)
        object.__setattr__(value, "_trim", trim)
        object.__setattr__(value, "_choices", choices)
        object.__setattr__(value, "_persian_letters", persian_letters)
        return cast("FormField[int] | FormField[str]", value)

    @staticmethod
    def integer(*, minimum: int, maximum: int, trim: bool = False) -> "FormField[int]":
        """Inclusive signed integer bounds; optional ASCII +/- and Unicode decimal digits.

        Human-entered integers may mix decimal digit scripts, include leading
        zeroes, or have negative zero. Up to 64 digits are accepted. No implicit
        trimming, NFKC, separator removal, or callback-format normalization.
        """
        _check_trim(trim)
        if type(minimum) is not int or type(maximum) is not int:
            raise TypeError("Form integer bounds must be integers.")
        if not -_MAX_INTEGER <= minimum <= maximum <= _MAX_INTEGER:
            raise ValueError("Form integer bounds must be ordered and fit 64 decimal digits.")
        return cast("FormField[int]", FormField._create(
            "integer", minimum=minimum, maximum=maximum, trim=trim,
        ))

    @staticmethod
    def text(*, min_length: int = 1, max_length: int = 4096, trim: bool = False) -> "FormField[str]":
        """Validate inclusive Unicode code-point length and preserve text unless trim is requested."""
        _check_trim(trim)
        if type(min_length) is not int or type(max_length) is not int:
            raise TypeError("Form text length bounds must be integers.")
        if not 0 <= min_length <= max_length <= _MAX_INPUT_CHARS:
            raise ValueError("Form text length bounds must be ordered within 0 to 4096.")
        return cast("FormField[str]", FormField._create(
            "text", minimum=min_length, maximum=max_length, trim=trim,
        ))

    @staticmethod
    def choice(
        choices: list[str] | tuple[str, ...], *, trim: bool = False, persian_letters: bool = False,
    ) -> "FormField[str]":
        """Choose from detached configured strings; exact matching by default.

        With persian_letters=True, only Arabic yeh (U+064A) and kaf (U+0643)
        are equivalent to Persian yeh (U+06CC) and kaf (U+06A9). Choices that
        collide under those equivalences are rejected at configuration time.
        A successful match returns the original configured string unchanged,
        not the transformed input. No other normalization, case folding,
        fuzzy matching or identity check is applied.

        A provided empty string is a legitimate choice. When trim=True the
        configured choices must already be stripped, so none is unreachable.
        """
        _check_trim(trim)
        if type(persian_letters) is not bool:
            raise TypeError("Form choice persian_letters must be a boolean.")
        if type(choices) is not list and type(choices) is not tuple:
            raise TypeError("Form choices must be a plain list or tuple of text.")
        if not 1 <= len(choices) <= _MAX_CHOICES:
            raise ValueError("Form choices must contain between 1 and 128 entries.")
        total = 0
        seen: set[str] = set()
        detached: list[str] = []
        for choice in choices:
            if len(detached) >= _MAX_CHOICES:
                raise ValueError("Form choices exceed their entry limit.")
            reason, size = _inspect_text(choice)
            if reason in ("missing", "not_text"):
                raise TypeError("Form choices must be plain strings.")
            if reason is not None:
                raise ValueError("Form choices must contain bounded, valid UTF-8 text.")
            if trim and choice != choice.strip():
                raise ValueError("Form choices must be stripped when trim is enabled.")
            if choice in seen:
                raise ValueError("Form choices must be unique.")
            total += size
            if total > _MAX_CHOICE_BYTES:
                raise ValueError("Form choices exceed their total UTF-8 byte limit.")
            seen.add(choice)
            detached.append(choice)
        if not detached:
            raise ValueError("Form choices must contain at least one entry.")
        # Validate all original strings and aggregate budgets before folding.
        if persian_letters and len({_fold_persian_letters(choice) for choice in detached}) != len(detached):
            raise ValueError("Form choices must remain unique with Persian letter equivalence.")
        return cast("FormField[str]", FormField._create(
            "choice", minimum=0, maximum=0, trim=trim, choices=tuple(detached),
            persian_letters=persian_letters,
        ))

    @staticmethod
    def iso_date(
        *, minimum: str | None = None, maximum: str | None = None, trim: bool = False,
    ) -> "FormField[str]":
        """Validate a proleptic Gregorian date and return canonical ASCII YYYY-MM-DD.

        Input and optional inclusive bounds use exactly four, two and two
        Unicode decimal digits separated by ASCII hyphens, accepting Persian
        or mixed decimal scripts. Gregorian years 0001–9999 and real calendar
        dates (including leap days) are required. None means no additional
        bound. trim=True strips surrounding whitespace only from submitted
        text, never from configured bounds. No time, timezone, Jalali calendar
        conversion or interpretation of other date formats occurs.
        """
        _check_trim(trim)
        lower = _date_bound(minimum, date.min).toordinal()
        upper = _date_bound(maximum, date.max).toordinal()
        if lower > upper:
            raise ValueError("Form date bounds must be ordered.")
        return cast("FormField[str]", FormField._create(
            "iso_date", minimum=lower, maximum=upper, trim=trim,
        ))

    def parse(self, value: object) -> FormResult[_ValueT]:
        """Validate one raw value and return a detached result without any side effect."""
        reason, _ = _inspect_text(value)
        if reason is not None:
            return FormResult(value=None, reason=reason)
        assert type(value) is str
        text = value.strip() if self._trim else value
        if self._kind == "integer":
            digits = text[1:] if text.startswith(("+", "-")) else text
            if not 1 <= len(digits) <= _MAX_INTEGER_DIGITS or not digits.isdecimal():
                return FormResult(value=None, reason="invalid_integer")
            number = int(text)
            if not self._minimum <= number <= self._maximum:
                return FormResult(value=None, reason="out_of_range")
            return FormResult(value=cast(_ValueT, number), reason=None)
        if self._kind == "iso_date":
            parsed = _parse_iso_date(text)
            if parsed is None:
                return FormResult(value=None, reason="invalid_date")
            if not self._minimum <= parsed.toordinal() <= self._maximum:
                return FormResult(value=None, reason="out_of_range")
            return FormResult(value=cast(_ValueT, parsed.isoformat()), reason=None)
        if self._kind == "text":
            if len(text) < self._minimum:
                return FormResult(value=None, reason="too_short")
            if len(text) > self._maximum:
                return FormResult(value=None, reason="too_long")
        elif self._persian_letters:
            normalized = _fold_persian_letters(text)
            for choice in self._choices:
                if _fold_persian_letters(choice) == normalized:
                    return FormResult(value=cast(_ValueT, choice), reason=None)
            return FormResult(value=None, reason="not_a_choice")
        elif text not in self._choices:
            return FormResult(value=None, reason="not_a_choice")
        return FormResult(value=cast(_ValueT, text), reason=None)
