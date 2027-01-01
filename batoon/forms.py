"""Small opt-in validators for ordinary message text, independent of routing/state."""
from dataclasses import dataclass, field
from datetime import date
from typing import Generic, Literal, TypeVar, cast

from ._persian_letters import _fold_persian_letters
from ._phone_text import _MAX_PHONE_DIGITS, _MAX_PHONE_TEXT_CHARS, _normalize_phone_number

_ValueT = TypeVar("_ValueT", int, str)
_Kind = Literal["integer", "text", "choice", "iso_date", "fixed_decimal", "phone_number", "clock_time", "email_address", "duration_minutes"]
FormReason = Literal[
    "missing", "not_text", "invalid_unicode", "input_too_large", "invalid_integer",
    "out_of_range", "too_short", "too_long", "not_a_choice", "invalid_date", "invalid_decimal",
    "invalid_phone_number", "invalid_time", "invalid_email_address", "invalid_duration",
]
_REASONS = (
    "missing", "not_text", "invalid_unicode", "input_too_large", "invalid_integer",
    "out_of_range", "too_short", "too_long", "not_a_choice", "invalid_date", "invalid_decimal",
    "invalid_phone_number", "invalid_time", "invalid_email_address", "invalid_duration",
)
_MAX_INPUT_CHARS = 4096
_MAX_INPUT_BYTES = 16 * 1024
_MAX_INTEGER_DIGITS = 64
_MAX_INTEGER = 10**_MAX_INTEGER_DIGITS - 1
_MAX_DECIMAL_SCALE = 6
_MAX_CLOCK_MINUTE = 24 * 60 - 1
_MAX_DURATION_MINUTES = 9999 * 60 + 59
_MAX_EMAIL_LENGTH = 254
_EMAIL_ATEXT = frozenset("!#$%&'*+-/=?^_`{|}~")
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
    if not (year.isdecimal() and month.isdecimal() and day.isdecimal()):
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


def _parse_clock_time(text: str) -> int | None:
    """Parse exact two-digit hours and minutes with an ASCII colon."""
    if len(text) != 5 or text[2] != ":":
        return None
    hour, minute = text[:2], text[3:]
    if not hour.isdecimal() or not minute.isdecimal():
        return None
    hours, minutes = int(hour), int(minute)
    if hours >= 24 or minutes >= 60:
        return None
    return hours * 60 + minutes


def _parse_duration_minutes(text: str) -> int | None:
    """Parse explicit decimal minutes or 1–4 hour digits and two minute digits."""
    if not 1 <= len(text) <= 7:
        return None
    hours, separator, minutes = text.partition(":")
    if not separator:
        return int(hours) if len(hours) <= 6 and hours.isdecimal() else None
    if (not 1 <= len(hours) <= 4 or not hours.isdecimal()
            or len(minutes) != 2 or not minutes.isdecimal()):
        return None
    minute = int(minutes)
    if minute > 59:
        return None
    return int(hours) * 60 + minute


def _format_clock_time(minutes: int) -> str:
    hour, minute = divmod(minutes, 60)
    return f"{hour:02d}:{minute:02d}"


def _clock_bound(value: object, default: int) -> int:
    if value is None:
        return default
    if type(value) is not str:
        raise TypeError("Form clock time bounds must be plain strings or None.")
    parsed = _parse_clock_time(value)
    if parsed is None:
        raise ValueError("Form clock time bounds must be valid 24-hour HH:MM values.")
    return parsed


def _normalize_email_address(text: str) -> str | None:
    """Bounded common ASCII dot-atom mailbox; no DNS or delivery check."""
    if not 3 <= len(text) <= _MAX_EMAIL_LENGTH or not text.isascii():
        return None
    local, separator, domain = text.partition("@")
    if (not separator or not 1 <= len(local) <= 64 or not domain
            or any(not atom or not all(c.isalnum() or c in _EMAIL_ATEXT for c in atom)
                   for atom in local.split("."))):
        return None
    labels = domain.split(".")
    if len(labels) < 2 or not any(c.isalpha() for c in labels[-1]):
        return None
    for label in labels:
        if (not 1 <= len(label) <= 63 or not label[0].isalnum() or not label[-1].isalnum()
                or not all(c.isalnum() or c == "-" for c in label)):
            return None
    return local + "@" + domain.lower()


def _parse_fixed_decimal(text: str, scale: int) -> int | None:
    """Parse bounded human decimal text into signed scaled integer units."""
    # At most 64 digits after padding, plus an optional sign and dot.
    # Bound before any substring work, including developer-supplied bounds.
    if len(text) > _MAX_INTEGER_DIGITS + 2:
        return None
    negative = text.startswith("-")
    unsigned = text[1:] if text.startswith(("+", "-")) else text
    whole, separator, fraction = unsigned.partition(".")
    if (not 1 <= len(whole) <= _MAX_INTEGER_DIGITS - scale or not whole.isdecimal()
            or (separator and not (1 <= len(fraction) <= scale and fraction.isdecimal()))):
        return None
    # int() accepts Unicode decimal digits; conversion is capped to 64
    # digits even after padding the fractional part. No rounding or float.
    units = int(whole + fraction.ljust(scale, "0"))
    return -units if negative else units


def _format_fixed_decimal(units: int, scale: int) -> str:
    whole, fraction = divmod(abs(units), 10**scale)
    sign = "-" if units < 0 else ""
    return f"{sign}{whole}.{fraction:0{scale}d}"


def _decimal_bound(value: object, scale: int) -> int:
    if type(value) is not str:
        raise TypeError("Form fixed decimal bounds must be plain strings.")
    result = _parse_fixed_decimal(value, scale)
    if result is None:
        raise ValueError("Form fixed decimal bounds must be valid decimals within the configured scale and digit limit.")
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
    _scale: int = field(repr=False)

    def __init__(self) -> None:
        raise TypeError(
            "Use FormField.integer(), FormField.text(), FormField.choice(), "
            "FormField.iso_date(), FormField.clock_time(), FormField.fixed_decimal(), "
            "FormField.phone_number(), FormField.email_address(), or FormField.duration_minutes()."
        )

    @staticmethod
    def _create(
        kind: _Kind, *, minimum: int, maximum: int, trim: bool, choices: tuple[str, ...] = (),
        persian_letters: bool = False, scale: int = 0,
    ) -> "FormField[int] | FormField[str]":
        value = object.__new__(FormField)
        object.__setattr__(value, "_kind", kind)
        object.__setattr__(value, "_minimum", minimum)
        object.__setattr__(value, "_maximum", maximum)
        object.__setattr__(value, "_trim", trim)
        object.__setattr__(value, "_choices", choices)
        object.__setattr__(value, "_persian_letters", persian_letters)
        object.__setattr__(value, "_scale", scale)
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
    def phone_number(*, min_digits: int = 1, max_digits: int = _MAX_PHONE_DIGITS) -> "FormField[str]":
        """Validate phone-number spelling and return canonical ASCII text.

        Count digits only (1–32), preserving leading zeros and an explicit
        leading ASCII plus. Unicode decimal digits, single ASCII spaces or
        hyphens between digits, and outer ASCII spaces are accepted. Raw
        text is capped at 128 code points. No country, assignment, ownership,
        dialability, validity of real phone numbers, or contactability is
        inferred. This is local lexical validation only.
        """
        if type(min_digits) is not int or type(max_digits) is not int:
            raise TypeError("Form phone digit bounds must be integers.")
        if not 1 <= min_digits <= max_digits <= _MAX_PHONE_DIGITS:
            raise ValueError("Form phone digit bounds must be ordered within 1 to 32.")
        return cast("FormField[str]", FormField._create(
            "phone_number", minimum=min_digits, maximum=max_digits, trim=False,
        ))

    @staticmethod
    def email_address(*, trim: bool = False) -> "FormField[str]":
        """Validate common ASCII mailbox spelling and lowercase only the domain.

        Accept a dot-atom local part (1–64 characters, no empty atoms),
        an ASCII @, and a dotted DNS-style domain of labels (1–63
        alphanumeric/hyphen characters, alphanumeric ends). At least two
        domain labels are required; the last must contain an ASCII letter.
        The address is capped at 254 ASCII characters. Preserve local-part
        case; lowercase the domain. Optional trim strips surrounding whitespace.

        This intentionally does not implement every valid RFC mailbox form,
        Unicode/EAI, IDNA conversion, or display names. ASCII punycode
        spellings can pass lexical checks without validating their encoding.
        No DNS, SMTP, existence, ownership or deliverability check occurs.
        """
        _check_trim(trim)
        return cast("FormField[str]", FormField._create(
            "email_address", minimum=0, maximum=0, trim=trim,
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

    @staticmethod
    def clock_time(
        *, minimum: str | None = None, maximum: str | None = None, trim: bool = False,
    ) -> "FormField[str]":
        """Validate a local 24-hour clock value and return canonical ASCII HH:MM.

        Input and optional inclusive bounds require exactly two Unicode
        decimal digits, ASCII colon, and two Unicode decimal digits. Persian
        and mixed scripts are accepted; valid times range from 00:00 to
        23:59. Bounds are ordered within one day, never wrapping midnight.
        trim=True strips surrounding whitespace only from submitted text.
        Neither seconds, AM/PM, offsets, date, timezone, daylight saving,
        scheduling decisions nor elapsed duration are inferred.
        """
        _check_trim(trim)
        lower = _clock_bound(minimum, 0)
        upper = _clock_bound(maximum, _MAX_CLOCK_MINUTE)
        if lower > upper:
            raise ValueError("Form clock time bounds must be ordered within one day.")
        return cast("FormField[str]", FormField._create(
            "clock_time", minimum=lower, maximum=upper, trim=trim,
        ))

    @staticmethod
    def duration_minutes(*, minimum: int, maximum: int, trim: bool = False) -> "FormField[int]":
        """Validate a nominal nonnegative duration and return integer minutes.

        Accept either 1–6 Unicode decimal digits (literal minutes), or
        1–4 Unicode decimal hour digits, an ASCII colon, and exactly two
        Unicode decimal minute digits from 00 to 59. For example, "۲۵:۳۰"
        and "1530" both yield 1530 minutes. Leading zeroes and mixed decimal
        scripts are accepted. Signs, fractions, seconds, suffixes and
        alternate separators are not accepted. trim=True explicitly strips
        surrounding whitespace only from submitted text.

        Both bounds are inclusive plain integers in minutes, ordered within
        0..599999 (9999 hours and 59 minutes). A syntactically valid duration
        outside the bounds returns out_of_range; unsupported syntax returns
        invalid_duration. This is nominal elapsed duration only, not a clock
        time, timer, scheduling decision or actual elapsed-time measurement.
        """
        _check_trim(trim)
        if type(minimum) is not int or type(maximum) is not int:
            raise TypeError("Form duration minute bounds must be plain integers.")
        if not 0 <= minimum <= maximum <= _MAX_DURATION_MINUTES:
            raise ValueError("Form duration minute bounds must be ordered in 0 to 599999.")
        return cast("FormField[int]", FormField._create(
            "duration_minutes", minimum=minimum, maximum=maximum, trim=trim,
        ))

    @staticmethod
    def fixed_decimal(
        *, scale: int, minimum: str, maximum: str, trim: bool = False,
    ) -> "FormField[str]":
        """Validate decimal quantities and return canonical ASCII text at a fixed scale.

        Scale is 1–6 fractional digits. An optional ASCII sign precedes one
        or more Unicode decimal digits; optionally an ASCII dot followed by
        1–scale Unicode decimal digits. The integer part is required. Extra
        precision, other separators and exponent notation are rejected, not
        rounded. Pad shorter fractions with zeros. The supplied whole digits
        (including leading zeros) plus scale must not exceed 64 digits.

        Both inclusive bounds are explicit strings using the same grammar,
        without trimming. trim=True strips surrounding whitespace only from
        submitted text. Successful output always contains exactly scale
        ASCII fractional digits; zero has no minus sign. This is local input
        validation, not a financial or unit-conversion rule.
        """
        _check_trim(trim)
        if type(scale) is not int:
            raise TypeError("Form fixed decimal scale must be an integer.")
        if not 1 <= scale <= _MAX_DECIMAL_SCALE:
            raise ValueError("Form fixed decimal scale must be between 1 and 6.")
        lower = _decimal_bound(minimum, scale)
        upper = _decimal_bound(maximum, scale)
        if lower > upper:
            raise ValueError("Form fixed decimal bounds must be ordered.")
        return cast("FormField[str]", FormField._create(
            "fixed_decimal", minimum=lower, maximum=upper, trim=trim, scale=scale,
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
        if self._kind == "clock_time":
            minutes = _parse_clock_time(text)
            if minutes is None:
                return FormResult(value=None, reason="invalid_time")
            if not self._minimum <= minutes <= self._maximum:
                return FormResult(value=None, reason="out_of_range")
            return FormResult(value=cast(_ValueT, _format_clock_time(minutes)), reason=None)
        if self._kind == "duration_minutes":
            duration = _parse_duration_minutes(text)
            if duration is None:
                return FormResult(value=None, reason="invalid_duration")
            if not self._minimum <= duration <= self._maximum:
                return FormResult(value=None, reason="out_of_range")
            return FormResult(value=cast(_ValueT, duration), reason=None)
        if self._kind == "fixed_decimal":
            units = _parse_fixed_decimal(text, self._scale)
            if units is None:
                return FormResult(value=None, reason="invalid_decimal")
            if not self._minimum <= units <= self._maximum:
                return FormResult(value=None, reason="out_of_range")
            return FormResult(value=cast(_ValueT, _format_fixed_decimal(units, self._scale)), reason=None)
        if self._kind == "phone_number":
            if len(value) > _MAX_PHONE_TEXT_CHARS:
                return FormResult(value=None, reason="input_too_large")
            normalized_phone = _normalize_phone_number(value)
            if normalized_phone is None:
                return FormResult(value=None, reason="invalid_phone_number")
            count = len(normalized_phone) - int(normalized_phone.startswith("+"))
            if not self._minimum <= count <= self._maximum:
                return FormResult(value=None, reason="out_of_range")
            # The factory pairs this branch with FormField[str]; an erased
            # local expresses the runtime variant to the constrained generic.
            phone_value: object = normalized_phone
            return FormResult(value=cast(_ValueT, phone_value), reason=None)
        if self._kind == "email_address":
            address = _normalize_email_address(text)
            if address is None:
                return FormResult(value=None, reason="invalid_email_address")
            return FormResult(value=cast(_ValueT, address), reason=None)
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
