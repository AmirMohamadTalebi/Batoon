"""Pure cross-field validation for explicit nominal clock intervals."""

from dataclasses import dataclass, field
from typing import Literal

from .forms import _format_clock_time, _inspect_text, _parse_clock_time

TimeRangeReason = Literal["invalid_start", "invalid_end", "reversed", "out_of_range"]


@dataclass(frozen=True, slots=True, init=False)
class TimeRangeResult:
    """Complete validated clock interval or neutral rejection.

    Success provides ASCII clock times, nominal minutes and whether an
    explicit overnight wrap was used. Rejection exposes only a reason.
    The repr does not include clock times, minutes or overnight status.
    """

    start: str | None = field(repr=False)
    end: str | None = field(repr=False)
    minutes: int | None = field(repr=False)
    overnight: bool | None = field(repr=False)
    reason: TimeRangeReason | None

    def __init__(self) -> None:
        raise TypeError("Use validate_time_range() to obtain a time range result.")

    @property
    def ok(self) -> bool:
        """True for a complete accepted interval, including zero minutes."""
        return self.reason is None


def _result(
    reason: TimeRangeReason | None, *, start: str | None = None,
    end: str | None = None, minutes: int | None = None,
    overnight: bool | None = None,
) -> TimeRangeResult:
    result = object.__new__(TimeRangeResult)
    object.__setattr__(result, "start", start)
    object.__setattr__(result, "end", end)
    object.__setattr__(result, "minutes", minutes)
    object.__setattr__(result, "overnight", overnight)
    object.__setattr__(result, "reason", reason)
    return result


def _clock(value: object) -> int | None:
    reason, _ = _inspect_text(value)
    if reason is not None:
        return None
    assert type(value) is str
    return _parse_clock_time(value)


def validate_time_range(
    start: object, end: object, *, minimum_minutes: int = 0,
    maximum_minutes: int | None = None, allow_overnight: bool = False,
) -> TimeRangeResult:
    """Validate two 24-hour clock values and inclusive nominal minute bounds.

    Inputs follow FormField.clock_time() with trim=False: exact HH:MM,
    Unicode decimal digits, ASCII colon, hours 00–23, minutes 00–59.
    Success returns canonical ASCII times. An earlier end is rejected
    unless allow_overnight=True explicitly allows one wrap across 00:00.
    Equal times always give zero minutes, never a whole day.

    Nonnegative plain integer bounds are inclusive; a None maximum means
    no additional constraint. Configuration is validated before inputs.
    Rejection reports invalid_start, invalid_end, reversed or out_of_range
    in that order of precedence, with no partial clock values.
    Minutes are nominal clock differences, not actual elapsed time over
    a date, timezone or daylight-saving transition. No scheduling, state
    mutation, availability check or I/O is performed.
    """
    if type(minimum_minutes) is not int or (
        maximum_minutes is not None and type(maximum_minutes) is not int
    ):
        raise TypeError("Time range minute bounds must be plain integers or None for the maximum.")
    if minimum_minutes < 0 or (
        maximum_minutes is not None and maximum_minutes < minimum_minutes
    ):
        raise ValueError("Time range minute bounds must be nonnegative and ordered.")
    if type(allow_overnight) is not bool:
        raise TypeError("Time range allow_overnight must be a boolean.")

    first = _clock(start)
    if first is None:
        return _result("invalid_start")
    last = _clock(end)
    if last is None:
        return _result("invalid_end")
    overnight = last < first
    if overnight and not allow_overnight:
        return _result("reversed")
    minutes = last - first + (1440 if overnight else 0)
    if minutes < minimum_minutes or (
        maximum_minutes is not None and minutes > maximum_minutes
    ):
        return _result("out_of_range")
    return _result(
        None, start=_format_clock_time(first), end=_format_clock_time(last),
        minutes=minutes, overnight=overnight,
    )
