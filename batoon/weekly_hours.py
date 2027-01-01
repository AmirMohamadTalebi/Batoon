"""Pure weekly opening windows on an explicit nominal weekday/clock ring."""

from bisect import bisect_right
from dataclasses import dataclass, field
from typing import NoReturn, Self

from .time_range import _clock, validate_time_range

_DAY_MINUTES = 1440
_WEEK_MINUTES = 7 * _DAY_MINUTES
_MAX_WINDOWS = 64


def _weekday(value: int) -> int:
    if type(value) is not int:
        raise TypeError("Weekly hours weekdays must be plain integers.")
    if not 0 <= value <= 6:
        raise ValueError("Weekly hours weekdays must be 0 (Monday) through 6 (Sunday).")
    return value


@dataclass(frozen=True, slots=True, init=False)
class WeeklyHoursStatus:
    """Nominal open/closed status and minutes to the next status change.

    A None change means this repeating week has no open/closed boundary.
    """

    is_open: bool
    minutes_until_change: int | None

    def __init__(self) -> None:
        raise TypeError("Use WeeklyHours.status to obtain an opening status.")

    @classmethod
    def _create(cls, is_open: bool, minutes_until_change: int | None) -> Self:
        result = object.__new__(cls)
        object.__setattr__(result, "is_open", is_open)
        object.__setattr__(result, "minutes_until_change", minutes_until_change)
        return result

    def __copy__(self) -> Self:
        return self

    def __deepcopy__(self, memo: object) -> Self:
        return self

    def __reduce_ex__(self, protocol: object) -> NoReturn:
        raise TypeError("Weekly opening statuses cannot be serialized.")

    def __setstate__(self, state: object) -> None:
        raise TypeError("Weekly opening statuses cannot be restored.")


@dataclass(frozen=True, slots=True, init=False)
class WeeklyHours:
    """Immutable developer-configured repeating nominal weekly opening windows.

    Weekdays use Monday=0 through Sunday=6. Each configured weekday maps to
    a tuple of (start, end) clock strings. Clock grammar matches
    validate_time_range: HH:MM with ASCII colon and Unicode decimal
    digits, without surrounding whitespace. Missing weekdays have no
    starting windows. The plain dictionary may contain 0–7 weekdays
    and at most 64 windows in total.

    Intervals are half-open, including the start and excluding the end.
    Equal times denote an empty interval, not a full day. An earlier end
    requires allow_overnight=True and ends on the following weekday.
    Overlapping and touching windows form one uninterrupted opening,
    including across the end of Sunday. There is no current time lookup,
    date, timezone, daylight-saving, booking, real availability or I/O.
    """

    _boundaries: tuple[tuple[int, bool], ...] = field(repr=False)
    _always_open: bool = field(repr=False)

    def __init__(
        self, windows: dict[int, tuple[tuple[str, str], ...]], *, allow_overnight: bool = False,
    ) -> None:
        if hasattr(self, "_boundaries"):
            raise TypeError("WeeklyHours cannot be initialized more than once.")
        if type(windows) is not dict:
            raise TypeError("Weekly hours require a plain dictionary.")
        if len(windows) > 7:
            raise ValueError("Weekly hours accept at most seven weekdays.")
        if type(allow_overnight) is not bool:
            raise TypeError("Weekly hours allow_overnight must be a boolean.")

        segments: list[tuple[int, int]] = []
        count = 0
        for raw_day, day_windows in windows.items():
            day = _weekday(raw_day)
            if type(day_windows) is not tuple:
                raise TypeError("Weekly hours daily windows must be plain tuples.")
            count += len(day_windows)
            if count > _MAX_WINDOWS:
                raise ValueError("Weekly hours accept at most 64 windows.")
            for pair in day_windows:
                if type(pair) is not tuple:
                    raise TypeError("Weekly hours windows must be plain tuples.")
                if len(pair) != 2:
                    raise ValueError("Weekly hours windows require a start and end.")
                start, end = pair
                if type(start) is not str or type(end) is not str:
                    raise TypeError("Weekly hours window clocks must be plain strings.")
                interval = validate_time_range(start, end, allow_overnight=allow_overnight)
                if interval.minutes is None:
                    raise ValueError("Weekly hours window clocks are invalid or require an overnight wrap.")
                if not interval.minutes:
                    continue
                minute = _clock(start)
                assert minute is not None
                first = day * _DAY_MINUTES + minute
                last = first + interval.minutes
                if last > _WEEK_MINUTES:
                    segments.append((first, _WEEK_MINUTES))
                    segments.append((0, last - _WEEK_MINUTES))
                else:
                    segments.append((first, last))

        merged: list[tuple[int, int]] = []
        for first, last in sorted(segments):
            if merged and first <= merged[-1][1]:
                previous_first, previous_last = merged[-1]
                merged[-1] = previous_first, max(previous_last, last)
            else:
                merged.append((first, last))

        always_open = merged == [(0, _WEEK_MINUTES)]
        boundaries: list[tuple[int, bool]] = []
        if merged and not always_open:
            wraps = merged[0][0] == 0 and merged[-1][1] == _WEEK_MINUTES
            for first, last in merged:
                if first or not wraps:
                    boundaries.append((first, True))
                if last != _WEEK_MINUTES or not wraps:
                    boundaries.append((last % _WEEK_MINUTES, False))
            boundaries.sort()
        object.__setattr__(self, "_boundaries", tuple(boundaries))
        object.__setattr__(self, "_always_open", always_open)

    def status(self, *, weekday: int, clock: str) -> WeeklyHoursStatus:
        """Report opening status from explicit weekday and nominal clock.

        The next change is strictly after the queried minute, with a wrap
        into the following nominal week if necessary. A constantly open
        or closed week has no change. Minutes are nominal clock units,
        not real elapsed time. No real-world availability is inferred.
        """
        day = _weekday(weekday)
        if type(clock) is not str:
            raise TypeError("Weekly hours status clock must be a plain string.")
        minute = _clock(clock)
        if minute is None:
            raise ValueError("Weekly hours status requires a valid HH:MM clock.")
        boundaries = self._boundaries
        if not boundaries:
            return WeeklyHoursStatus._create(self._always_open, None)
        position = day * _DAY_MINUTES + minute
        index = bisect_right(boundaries, (position, True))
        is_open = boundaries[index - 1][1]
        next_minute = boundaries[index][0] if index < len(boundaries) else boundaries[0][0] + _WEEK_MINUTES
        return WeeklyHoursStatus._create(is_open, next_minute - position)

    def open_windows(self, *, weekday: int) -> tuple[tuple[int, int], ...]:
        """Return merged nominal opening windows clipped to one weekday.

        Weekday is an explicit integer 0 (Monday) through 6 (Sunday).
        Each pair is half-open and measured in minutes from the start of
        that day. The exclusive end may be 1440 (the day boundary, not an
        accepted HH:MM input). Include overnight carry-in, and merge
        overlapping or touching windows. A closed day returns (), and an
        entirely open day returns ((0, 1440),).

        This displays the configured repeating weekly schedule only, not
        actual opening status, real elapsed time, timezone or availability.
        No clock lookup, booking, state change or I/O occurs.
        """
        day = _weekday(weekday)
        boundaries = self._boundaries
        if not boundaries:
            return ((0, _DAY_MINUTES),) if self._always_open else ()
        start = day * _DAY_MINUTES
        end = start + _DAY_MINUTES
        index = bisect_right(boundaries, (start, True))
        open_start: int | None = start if boundaries[index - 1][1] else None
        windows: list[tuple[int, int]] = []
        for position, is_open in boundaries[index:]:
            if position >= end:
                break
            if is_open:
                open_start = position
            elif open_start is not None:
                windows.append((open_start - start, position - start))
                open_start = None
        if open_start is not None:
            windows.append((open_start - start, _DAY_MINUTES))
        return tuple(windows)

    def __copy__(self) -> Self:
        return self

    def __deepcopy__(self, memo: object) -> Self:
        return self

    def __reduce_ex__(self, protocol: object) -> NoReturn:
        raise TypeError("Weekly hours cannot be serialized.")

    def __setstate__(self, state: object) -> None:
        raise TypeError("Weekly hours cannot be restored.")
