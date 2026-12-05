"""Unit and edge-case tests for date primitives, holiday calendars, and business-day conventions."""

from __future__ import annotations

from datetime import date
import os
import unittest

from bond_engine.calendar import (
    add_months,
    adjust_business_day,
    days_in_month,
    days_in_year,
    is_business_day,
    is_end_of_month,
    is_leap_year,
    resolve_calendar,
    shift_business_days,
)
from bond_engine.errors import CalendarError
from bond_engine.models import BusinessDayConvention


class TestCalendarPrimitives(unittest.TestCase):
    def test_century_and_leap_year_rules(self) -> None:
        self.assertFalse(is_leap_year(1900))
        self.assertEqual(days_in_year(1900), 365)
        self.assertEqual(days_in_month(1900, 2), 28)

        self.assertTrue(is_leap_year(2000))
        self.assertEqual(days_in_year(2000), 366)
        self.assertEqual(days_in_month(2000, 2), 29)

        self.assertTrue(is_leap_year(2024))
        self.assertFalse(is_leap_year(2100))
        self.assertTrue(is_leap_year(2400))

    def test_add_months_no_day_drift_and_eom(self) -> None:
        # Non-EOM 30th should snap back to 30th after Feb, avoiding day drift to 28th
        anchor = date(2026, 8, 30)
        self.assertEqual(add_months(anchor, -6, end_of_month=False), date(2026, 2, 28))
        self.assertEqual(add_months(anchor, -12, end_of_month=False), date(2025, 8, 30))

        # EOM preservation across leap and non-leap February
        eom_feb = date(2024, 2, 29)
        self.assertTrue(is_end_of_month(eom_feb))
        self.assertEqual(add_months(eom_feb, 6, end_of_month=True), date(2024, 8, 31))
        self.assertEqual(add_months(eom_feb, 12, end_of_month=True), date(2025, 2, 28))
        self.assertEqual(add_months(eom_feb, 48, end_of_month=True), date(2028, 2, 29))

    def test_all_business_day_conventions(self) -> None:
        cal = resolve_calendar("WEEKEND_ONLY")
        # 2026-01-31 is Saturday (month-end); Following goes to Feb 2 (Monday), Preceding goes to Jan 30 (Friday)
        sat_eom = date(2026, 1, 31)
        self.assertEqual(adjust_business_day(sat_eom, BusinessDayConvention.UNADJUSTED, cal), sat_eom)
        self.assertEqual(adjust_business_day(sat_eom, BusinessDayConvention.FOLLOWING, cal), date(2026, 2, 2))
        self.assertEqual(adjust_business_day(sat_eom, BusinessDayConvention.MODIFIED_FOLLOWING, cal), date(2026, 1, 30))
        self.assertEqual(adjust_business_day(sat_eom, BusinessDayConvention.PRECEDING, cal), date(2026, 1, 30))
        self.assertEqual(adjust_business_day(sat_eom, BusinessDayConvention.MODIFIED_PRECEDING, cal), date(2026, 1, 30))

        # 2026-08-01 is Saturday (month-start); Preceding goes to Jul 31, Modified Preceding wraps forward to Aug 3
        sat_bom = date(2026, 8, 1)
        self.assertEqual(adjust_business_day(sat_bom, BusinessDayConvention.PRECEDING, cal), date(2026, 7, 31))
        self.assertEqual(adjust_business_day(sat_bom, BusinessDayConvention.MODIFIED_PRECEDING, cal), date(2026, 8, 3))

    def test_rule_calendars_and_custom_holidays(self) -> None:
        us_nyse = resolve_calendar("US_NYSE")
        # Independence Day 2026-07-04 is Saturday -> observed Friday 2026-07-03
        self.assertFalse(is_business_day(date(2026, 7, 3), us_nyse))
        self.assertTrue(is_business_day(date(2026, 7, 6), us_nyse))

        target2 = resolve_calendar("TARGET2")
        # Good Friday 2026-04-03 and Easter Monday 2026-04-06
        self.assertFalse(is_business_day(date(2026, 4, 3), target2))
        self.assertFalse(is_business_day(date(2026, 4, 6), target2))
        self.assertTrue(is_business_day(date(2026, 4, 7), target2))

        custom = resolve_calendar("CUSTOM", extra_holidays=frozenset({date(2026, 6, 17)}))
        self.assertEqual(shift_business_days(date(2026, 6, 16), 1, custom), date(2026, 6, 18))

    def test_invalid_calendar_rejected(self) -> None:
        with self.assertRaises(CalendarError):
            resolve_calendar("UNKNOWN_CAL")
        with self.assertRaises(CalendarError):
            resolve_calendar("CUSTOM", weekend_days=frozenset({0, 1, 2, 3, 4, 5, 6}))

    def test_timezone_independence(self) -> None:
        cal = resolve_calendar("US_SIFMA")
        old_tz = os.environ.get("TZ")
        try:
            os.environ["TZ"] = "America/New_York"
            d1 = shift_business_days(date(2026, 7, 2), 2, cal)
            os.environ["TZ"] = "Asia/Kolkata"
            d2 = shift_business_days(date(2026, 7, 2), 2, cal)
            self.assertEqual(d1, d2)
        finally:
            if old_tz is None:
                os.environ.pop("TZ", None)
            else:
                os.environ["TZ"] = old_tz


if __name__ == "__main__":
    unittest.main()
