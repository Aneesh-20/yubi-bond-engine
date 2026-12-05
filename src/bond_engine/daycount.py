"""Exact decimal day-count fraction implementations."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from bond_engine.calendar import days_in_month, days_in_year
from bond_engine.errors import ValidationError
from bond_engine.models import ZERO, DayCountConvention, decimal_ctx

_D360 = Decimal("360")
_D365 = Decimal("365")


def day_count_fraction(start: date, end: date, convention: DayCountConvention) -> Decimal:
    """Compute exact high-precision Decimal day-count fraction for [start, end)."""
    if end < start:
        raise ValidationError(
            f"Day-count end date {end.isoformat()} precedes start date {start.isoformat()}.",
            field="day_count",
        )
    if end == start:
        return ZERO

    with decimal_ctx():
        if convention == DayCountConvention.ACT_365_FIXED:
            return Decimal((end - start).days) / _D365

        if convention == DayCountConvention.ACT_360:
            return Decimal((end - start).days) / _D360

        if convention == DayCountConvention.ACT_ACT_ISDA:
            if start.year == end.year:
                return Decimal((end - start).days) / Decimal(days_in_year(start.year))
            first_year_end = date(start.year + 1, 1, 1)
            last_year_start = date(end.year, 1, 1)
            frac_start = Decimal((first_year_end - start).days) / Decimal(days_in_year(start.year))
            full_years = Decimal(end.year - start.year - 1)
            frac_end = Decimal((end - last_year_start).days) / Decimal(days_in_year(end.year))
            return frac_start + full_years + frac_end

        if convention == DayCountConvention.THIRTY_360_US:
            d1, m1, y1 = start.day, start.month, start.year
            d2, m2, y2 = end.day, end.month, end.year
            feb_eom_1 = m1 == 2 and d1 == days_in_month(y1, 2)
            feb_eom_2 = m2 == 2 and d2 == days_in_month(y2, 2)
            if feb_eom_1 and feb_eom_2:
                d2 = 30
            if feb_eom_1:
                d1 = 30
            if d2 == 31 and d1 >= 30:
                d2 = 30
            if d1 == 31:
                d1 = 30
            num = 360 * (y2 - y1) + 30 * (m2 - m1) + (d2 - d1)
            return Decimal(num) / _D360

        if convention == DayCountConvention.THIRTY_E_360:
            d1 = 30 if start.day == 31 else start.day
            d2 = 30 if end.day == 31 else end.day
            num = 360 * (end.year - start.year) + 30 * (end.month - start.month) + (d2 - d1)
            return Decimal(num) / _D360

    raise ValidationError(f"Unsupported day-count convention: {convention}.", field="day_count")
