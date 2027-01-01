"""Pure cross-field validation for explicit Gregorian calendar date ranges."""

from dataclasses import dataclass, field
from datetime import date
from typing import Literal

from .forms import _inspect_text, _parse_iso_date

DateRangeReason = Literal["invalid_start", "invalid_end", "reversed", "out_of_range"]


@dataclass(frozen=True, slots=True, init=False)
class DateRangeResult:
    """A complete validated range or neutral rejection, with no partial values.

    Success exposes canonical ASCII Gregorian dates and elapsed calendar day
    difference. Rejection exposes only a reason. The repr never shows dates
    or duration. Only validate_date_range() applies the validation rules.
    """

    start: str | None = field(repr=False)
    end: str | None = field(repr=False)
    days: int | None = field(repr=False)
    reason: DateRangeReason | None

    def __init__(self) -> None:
        raise TypeError("Use validate_date_range() to obtain a date range result.")

    @property
    def ok(self) -> bool:
        """True for a complete accepted range, including same-day ranges."""
        return self.reason is None


def _result(
    reason: DateRangeReason | None, *, start: str | None = None,
    end: str | None = None, days: int | None = None,
) -> DateRangeResult:
    result = object.__new__(DateRangeResult)
    object.__setattr__(result, "start", start)
    object.__setattr__(result, "end", end)
    object.__setattr__(result, "days", days)
    object.__setattr__(result, "reason", reason)
    return result


def _date(value: object) -> date | None:
    reason, _ = _inspect_text(value)
    if reason is not None:
        return None
    assert type(value) is str
    return _parse_iso_date(value)


def validate_date_range(
    start: object, end: object, *, minimum_days: int = 0,
    maximum_days: int | None = None,
) -> DateRangeResult:
    """Validate two Gregorian dates and an explicit elapsed-day range.

    Both dates follow FormField.iso_date()'s strict YYYY-MM-DD grammar:
    Unicode decimal digits with ASCII hyphens, years 0001–9999, real
    proleptic Gregorian dates. Surrounding whitespace is not trimmed.
    Success returns canonical ASCII dates. days is end minus start in
    calendar days, not the number of dates counted inclusively; equal dates
    give zero. Bounds are inclusive nonnegative plain integers; None means
    no additional maximum.

    Validate programmer-supplied bounds first. Then return invalid_start
    or invalid_end for malformed raw dates (start has precedence), reversed
    when end precedes start, or out_of_range for an elapsed-day limit failure.
    Invalid results never expose partial dates or a duration. This helper
    does not convert other calendars, interpret times or timezones, infer
    permissions, mutate state or perform I/O.
    """
    if type(minimum_days) is not int or (maximum_days is not None and type(maximum_days) is not int):
        raise TypeError("Date range day bounds must be plain integers or None for the maximum.")
    if minimum_days < 0 or (maximum_days is not None and maximum_days < minimum_days):
        raise ValueError("Date range day bounds must be nonnegative and ordered.")

    first = _date(start)
    if first is None:
        return _result("invalid_start")
    last = _date(end)
    if last is None:
        return _result("invalid_end")
    days = (last - first).days
    if days < 0:
        return _result("reversed")
    if days < minimum_days or (maximum_days is not None and days > maximum_days):
        return _result("out_of_range")
    return _result(None, start=first.isoformat(), end=last.isoformat(), days=days)


def merge_date_ranges(
    ranges: list[DateRangeResult] | tuple[DateRangeResult, ...],
) -> tuple[DateRangeResult, ...]:
    """Merge explicit accepted Gregorian ranges as a half-open date union.

    Each interval includes its start date and excludes its end date.
    Accept up to 128 native successful DateRangeResult values from a plain
    list or tuple and validate each range's exact canonical date strings
    and elapsed days before returning anything. Equal-date ranges are empty
    and omitted. Overlapping and touching ranges are merged; genuinely
    disjoint windows remain separate. Return fresh successful native ranges
    in chronological order, with no duplicate days. No labels or original
    grouping are represented or preserved by the union.

    This compares caller-defined Gregorian dates (years 1–9999), not real
    calendar events, times, timezones or availability. No inclusive-end
    adjustment, booking, permission inference, storage or I/O occurs.
    """
    if type(ranges) not in (list, tuple):
        raise TypeError("Date range union requires a plain list or tuple.")
    if len(ranges) > 128:
        raise ValueError("Date range union accepts at most 128 ranges.")
    snapshot = tuple(ranges[:129])
    if len(snapshot) > 128:
        raise ValueError("Date range union accepts at most 128 ranges.")
    pairs: list[tuple[str, str]] = []
    for interval in snapshot:
        if type(interval) is not DateRangeResult:
            raise TypeError("Date range union requires native DateRangeResult objects.")
        try:
            start, end, days, reason = interval.start, interval.end, interval.days, interval.reason
        except AttributeError:
            raise ValueError("Date range union requires initialized accepted date ranges.") from None
        if reason is not None or type(start) is not str or type(end) is not str or type(days) is not int:
            raise ValueError("Date range union requires accepted date ranges with canonical dates and days.")
        # Repeat the same date checks without constructing a temporary result.
        first = _date(start)
        last = None if first is None else _date(end)
        if (first is None or last is None or last < first
                or first.isoformat() != start or last.isoformat() != end
                or (last - first).days != days):
            raise ValueError("Date range union requires accepted date ranges with canonical dates and days.")
        if days > 0:
            pairs.append((start, end))

    # Canonical ASCII YYYY-MM-DD strings sort in Gregorian date order.
    # Comparing endpoints directly avoids any out-of-range day adjustment.
    pairs.sort()
    merged: list[tuple[str, str]] = []
    for start, end in pairs:
        if merged and start <= merged[-1][1]:
            previous_start, previous_end = merged[-1]
            if end > previous_end:
                merged[-1] = previous_start, end
        else:
            merged.append((start, end))
    # Both endpoints of every merged interval were validated above. Keep
    # only canonical strings while merging, then calculate exact elapsed
    # days from those canonical dates and create fresh native results.
    results: list[DateRangeResult] = []
    for start, end in merged:
        first, last = date.fromisoformat(start), date.fromisoformat(end)
        results.append(_result(None, start=first.isoformat(), end=last.isoformat(),
                               days=(last - first).days))
    return tuple(results)


def intersect_date_ranges(
    first: list[DateRangeResult] | tuple[DateRangeResult, ...],
    second: list[DateRangeResult] | tuple[DateRangeResult, ...],
) -> tuple[DateRangeResult, ...]:
    """Intersect two explicit sets of accepted half-open Gregorian ranges.

    Each side accepts 0–128 native DateRangeResult objects in a plain list
    or tuple, with the same full canonical-date and elapsed-day checks as
    merge_date_ranges(). Validate and merge the first side, then the
    second, even if either side is empty. Overlapping or repeated ranges
    on one side never duplicate days in the intersection.

    Return fresh nonempty native ranges in chronological order, including
    start dates and excluding end dates. Merely touching intervals on
    opposite sides have no common days. At most 255 ranges can result.
    This compares caller-defined nominal Gregorian dates, not real
    calendar events, availability, times, timezones or bookings.
    No storage or I/O occurs.
    """
    left = merge_date_ranges(first)
    right = merge_date_ranges(second)
    overlaps: list[DateRangeResult] = []
    i = j = 0
    while i < len(left) and j < len(right):
        left_start, left_end = left[i].start, left[i].end
        right_start, right_end = right[j].start, right[j].end
        # merge_date_ranges gives only successful canonical nonempty ranges.
        assert left_start is not None and left_end is not None
        assert right_start is not None and right_end is not None
        start = max(left_start, right_start)
        end = min(left_end, right_end)
        if start < end:
            overlaps.append(validate_date_range(start, end))
        if left_end <= right_end:
            i += 1
        if right_end <= left_end:
            j += 1
    return tuple(overlaps)


def subtract_date_ranges(
    base: list[DateRangeResult] | tuple[DateRangeResult, ...],
    excluded: list[DateRangeResult] | tuple[DateRangeResult, ...],
) -> tuple[DateRangeResult, ...]:
    """Subtract explicit half-open Gregorian date ranges from a base union.

    Each side accepts 0–128 native successful DateRangeResult objects from
    a plain list or tuple. Validate and merge base first, then excluded,
    using merge_date_ranges(), even when either side is empty. Overlapping
    and repeated exclusions count only once; equal-date ranges are empty.

    Return fresh nonempty native ranges in chronological order, including
    starts and excluding ends, with at most 256 result ranges. Merely
    touching intervals do not remove any dates. Endpoints remain within
    the original canonical range bounds, with no day adjustment. For
    example [2027-01-01, 2027-01-10) minus [2027-01-03, 2027-01-05)
    leaves [2027-01-01, 2027-01-03) and [2027-01-05, 2027-01-10).

    This is local algebra on caller-defined nominal Gregorian dates,
    not a real calendar, availability, booking, time or timezone operation.
    No storage or I/O occurs.
    """
    retained = merge_date_ranges(base)
    removed = merge_date_ranges(excluded)
    result: list[DateRangeResult] = []
    index = 0  # First exclusion not yet exhausted across base intervals.
    for interval in retained:
        cursor, end = interval.start, interval.end
        assert cursor is not None and end is not None
        while index < len(removed):
            exclusion_start, exclusion_end = removed[index].start, removed[index].end
            assert exclusion_start is not None and exclusion_end is not None
            if exclusion_end <= cursor:
                index += 1
                continue
            if exclusion_start >= end:
                break
            if cursor < exclusion_start:
                result.append(validate_date_range(cursor, exclusion_start))
            cursor = exclusion_end
            if cursor >= end:
                # This exclusion may still cover a later base interval.
                break
            index += 1
        if cursor < end:
            result.append(validate_date_range(cursor, end))
    return tuple(result)
