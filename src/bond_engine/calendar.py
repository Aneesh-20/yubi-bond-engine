"""Pure Gregorian date primitives, extensible holiday calendars, and business-day adjustment."""

from __future__ import annotations

from datetime import date, timedelta
from functools import lru_cache

from bond_engine.errors import CalendarError
from bond_engine.models import BusinessDayConvention, CalendarSpec

_DAYS_IN_MONTH = (31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31)
_MAX_ADJUSTMENT_STEPS = 400


def is_leap_year(year: int) -> bool:
    """Return True if Gregorian year is a leap year."""
    return year % 4 == 0 and (year % 100 != 0 or year % 400 == 0)


def days_in_year(year: int) -> int:
    """Return number of days (365 or 366) in Gregorian year."""
    return 366 if is_leap_year(year) else 365


def days_in_month(year: int, month: int) -> int:
    """Return number of days in (year, month) for Gregorian calendar."""
    if month < 1 or month > 12:
        raise CalendarError(f"Invalid month {month}; expected 1..12.", field="month")
    if month == 2 and is_leap_year(year):
        return 29
    return _DAYS_IN_MONTH[month - 1]


def is_end_of_month(d: date) -> bool:
    """Return True if date d is the last calendar day of its month."""
    return d.day == days_in_month(d.year, d.month)


def add_months(d: date, months: int, end_of_month: bool = False) -> date:
    """Shift date by `months` without day-drift; snap to month-end if end_of_month and d is EOM."""
    total_months = (d.year * 12 + (d.month - 1)) + months
    target_year, zero_month = divmod(total_months, 12)
    target_month = zero_month + 1
    if target_year < 1 or target_year > 9999:
        raise CalendarError(
            f"Date arithmetic out of supported Gregorian range [0001..9999]: year={target_year}.",
            field="date",
        )
    max_day = days_in_month(target_year, target_month)
    if end_of_month and is_end_of_month(d):
        return date(target_year, target_month, max_day)
    return date(target_year, target_month, min(d.day, max_day))


def _easter_sunday(year: int) -> date:
    """Anonymous Gregorian Easter algorithm (valid for all Gregorian years)."""
    a = year % 19
    b = year // 100
    c = year % 100
    d = b // 4
    e = b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i = c // 4
    k = c % 4
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    month = (h + l - 7 * m + 114) // 31
    day = ((h + l - 7 * m + 114) % 31) + 1
    return date(year, month, day)


def _observed_weekend_holiday(d: date) -> date:
    """US Federal / NYSE observed rule: Sat -> Fri, Sun -> Mon."""
    if d.weekday() == 5:
        return d - timedelta(days=1)
    if d.weekday() == 6:
        return d + timedelta(days=1)
    return d


def _nth_weekday(year: int, month: int, weekday: int, n: int) -> date:
    """Return the n-th (1-based) occurrence of weekday (Mon=0..Sun=6) in year/month."""
    first = date(year, month, 1)
    offset = (weekday - first.weekday()) % 7
    return first + timedelta(days=offset + 7 * (n - 1))


def _last_weekday(year: int, month: int, weekday: int) -> date:
    """Return the last occurrence of weekday (Mon=0..Sun=6) in year/month."""
    last = date(year, month, days_in_month(year, month))
    offset = (last.weekday() - weekday) % 7
    return last - timedelta(days=offset)


@lru_cache(maxsize=512)
def _us_nyse_holidays_for_year(year: int) -> frozenset[date]:
    holidays = {
        _observed_weekend_holiday(date(year, 1, 1)),   # New Year's Day
        _nth_weekday(year, 1, 0, 3),                  # MLK Jr. Day
        _nth_weekday(year, 2, 0, 3),                  # Presidents' Day
        _easter_sunday(year) - timedelta(days=2),     # Good Friday
        _last_weekday(year, 5, 0),                    # Memorial Day
        _observed_weekend_holiday(date(year, 7, 4)),  # Independence Day
        _nth_weekday(year, 9, 0, 1),                  # Labor Day
        _nth_weekday(year, 11, 3, 4),                 # Thanksgiving
        _observed_weekend_holiday(date(year, 12, 25)),# Christmas
    }
    if year >= 2022:
        holidays.add(_observed_weekend_holiday(date(year, 6, 19)))  # Juneteenth
    return frozenset(holidays)


@lru_cache(maxsize=512)
def _target2_holidays_for_year(year: int) -> frozenset[date]:
    easter = _easter_sunday(year)
    return frozenset({
        date(year, 1, 1),                 # New Year's Day
        easter - timedelta(days=2),       # Good Friday
        easter + timedelta(days=1),       # Easter Monday
        date(year, 5, 1),                 # Labour Day
        date(year, 12, 25),               # Christmas Day
        date(year, 12, 26),               # Christmas Holiday
    })


@lru_cache(maxsize=512)
def _us_sifma_holidays_for_year(year: int) -> frozenset[date]:
    holidays = set(_us_nyse_holidays_for_year(year))
    holidays.add(_observed_weekend_holiday(_nth_weekday(year, 10, 0, 2)))  # Columbus Day
    holidays.add(_observed_weekend_holiday(date(year, 11, 11)))  # Veterans Day
    return frozenset(holidays)


_RULE_CALENDARS = {
    "NONE": (frozenset(), None),
    "WEEKEND_ONLY": (frozenset({5, 6}), None),
    "US_NYSE": (frozenset({5, 6}), _us_nyse_holidays_for_year),
    "US_SIFMA": (frozenset({5, 6}), _us_sifma_holidays_for_year),
    "TARGET2": (frozenset({5, 6}), _target2_holidays_for_year),
}


def resolve_calendar(
    calendar_id: str = "WEEKEND_ONLY",
    extra_holidays: frozenset[date] = frozenset(),
    weekend_days: frozenset[int] | None = None,
) -> CalendarSpec:
    """Resolve a named built-in or custom calendar spec with optional additional holidays."""
    key = calendar_id.strip().upper()
    if key in _RULE_CALENDARS:
        default_weekends, _ = _RULE_CALENDARS[key]
        wk = default_weekends if weekend_days is None else weekend_days
    elif key == "CUSTOM":
        wk = frozenset({5, 6}) if weekend_days is None else weekend_days
    else:
        raise CalendarError(
            f"Unknown calendar_id '{calendar_id}'. Supported: {sorted([*_RULE_CALENDARS.keys(), 'CUSTOM'])}.",
            field="calendar_id",
        )

    if len(wk) >= 7:
        raise CalendarError("Calendar cannot mark all 7 weekdays as non-business days.", field="weekend_days")
    for wd in wk:
        if wd < 0 or wd > 6:
            raise CalendarError(f"Invalid weekday {wd}; expected 0 (Mon) .. 6 (Sun).", field="weekend_days")

    return CalendarSpec(calendar_id=key, weekend_days=wk, holidays=extra_holidays)


def is_business_day(d: date, calendar: CalendarSpec) -> bool:
    """Return True if date d is not a weekend and not a holiday in `calendar`."""
    if d.weekday() in calendar.weekend_days:
        return False
    if d in calendar.holidays:
        return False
    rule_entry = _RULE_CALENDARS.get(calendar.calendar_id)
    if rule_entry is not None and rule_entry[1] is not None:
        if d in rule_entry[1](d.year):
            return False
    return True


def _step_to_business_day(d: date, step: int, calendar: CalendarSpec) -> date:
    cur = d
    for _ in range(_MAX_ADJUSTMENT_STEPS):
        if is_business_day(cur, calendar):
            return cur
        cur += timedelta(days=step)
    raise CalendarError(
        f"Could not find a business day within {_MAX_ADJUSTMENT_STEPS} days of {d.isoformat()}.",
        field="calendar",
    )


def adjust_business_day(d: date, convention: BusinessDayConvention, calendar: CalendarSpec) -> date:
    """Adjust date d according to business-day convention and holiday calendar."""
    if convention == BusinessDayConvention.UNADJUSTED:
        return d
    if is_business_day(d, calendar):
        return d
    if convention == BusinessDayConvention.FOLLOWING:
        return _step_to_business_day(d, 1, calendar)
    if convention == BusinessDayConvention.PRECEDING:
        return _step_to_business_day(d, -1, calendar)
    if convention == BusinessDayConvention.MODIFIED_FOLLOWING:
        adj = _step_to_business_day(d, 1, calendar)
        if adj.month != d.month:
            return _step_to_business_day(d, -1, calendar)
        return adj
    if convention == BusinessDayConvention.MODIFIED_PRECEDING:
        adj = _step_to_business_day(d, -1, calendar)
        if adj.month != d.month:
            return _step_to_business_day(d, 1, calendar)
        return adj
    raise CalendarError(f"Unsupported business-day convention: {convention}.", field="business_day_convention")


def shift_business_days(d: date, business_days: int, calendar: CalendarSpec) -> date:
    """Advance or rewind date d by N business days (0 adjusts only if non-business day? No, T+0 stays d if business day else following)."""
    if business_days < 0:
        step = -1
        remaining = -business_days
    elif business_days > 0:
        step = 1
        remaining = business_days
    else:
        return adjust_business_day(d, BusinessDayConvention.FOLLOWING, calendar)

    cur = d
    steps_taken = 0
    while remaining > 0:
        cur += timedelta(days=step)
        steps_taken += 1
        if steps_taken > _MAX_ADJUSTMENT_STEPS * (abs(business_days) + 1):
            raise CalendarError(
                f"Exceeded safety bound shifting {business_days} business days from {d.isoformat()}.",
                field="settlement_days",
            )
        if is_business_day(cur, calendar):
            remaining -= 1
    return cur
