"""Exact Decimal day-count fraction tests across leap years and century boundaries."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
import unittest

from bond_engine.daycount import day_count_fraction
from bond_engine.errors import ValidationError
from bond_engine.models import DayCountConvention, decimal_ctx


class TestDayCountConventions(unittest.TestCase):
    def test_act_act_isda_leap_and_century_transitions(self) -> None:
        # 2023-12-01 to 2024-03-01: 31 days in 2023 (365) + 60 days in 2024 (366, Jan=31, Feb=29)
        dcf = day_count_fraction(date(2023, 12, 1), date(2024, 3, 1), DayCountConvention.ACT_ACT_ISDA)
        with decimal_ctx():
            expected = Decimal(31) / Decimal(365) + Decimal(60) / Decimal(366)
            self.assertEqual(dcf, expected)

        # Century non-leap 1900 vs leap 2000
        # 1899-12-31 -> 1900-03-01: 1/365 + 59/365 = 60/365
        dcf_1900 = day_count_fraction(date(1899, 12, 31), date(1900, 3, 1), DayCountConvention.ACT_ACT_ISDA)
        with decimal_ctx():
            self.assertEqual(dcf_1900, Decimal(60) / Decimal(365))

        # 1999-12-31 -> 2000-03-01: 1/365 + 60/366
        dcf_2000 = day_count_fraction(date(1999, 12, 31), date(2000, 3, 1), DayCountConvention.ACT_ACT_ISDA)
        with decimal_ctx():
            self.assertEqual(dcf_2000, Decimal(1) / Decimal(365) + Decimal(60) / Decimal(366))

    def test_act_act_isda_additivity(self) -> None:
        a, b, c = date(2023, 8, 15), date(2024, 2, 29), date(2025, 1, 15)
        with decimal_ctx():
            ab = day_count_fraction(a, b, DayCountConvention.ACT_ACT_ISDA)
            bc = day_count_fraction(b, c, DayCountConvention.ACT_ACT_ISDA)
            ac = day_count_fraction(a, c, DayCountConvention.ACT_ACT_ISDA)
            self.assertTrue(abs((ab + bc) - ac) <= Decimal("1e-45"))

    def test_act_365_fixed_and_act_360(self) -> None:
        s, e = date(2024, 1, 1), date(2024, 7, 1)  # 182 days in leap year 2024
        with decimal_ctx():
            self.assertEqual(day_count_fraction(s, e, DayCountConvention.ACT_365_FIXED), Decimal(182) / Decimal(365))
            self.assertEqual(day_count_fraction(s, e, DayCountConvention.ACT_360), Decimal(182) / Decimal(360))

    def test_thirty_360_us_vs_thirty_e_360(self) -> None:
        # 2023-02-28 (Feb EOM) to 2023-03-31:
        # 30/360 US: d1 becomes 30 (Feb EOM), d2=31 with d1>=30 -> d2=30 => (30*(3-2) + (30-30))/360 = 30/360
        # 30E/360: d1 stays 28, d2=31 -> 30 => (30*(3-2) + (30-28))/360 = 32/360
        s, e = date(2023, 2, 28), date(2023, 3, 31)
        with decimal_ctx():
            self.assertEqual(day_count_fraction(s, e, DayCountConvention.THIRTY_360_US), Decimal(30) / Decimal(360))
            self.assertEqual(day_count_fraction(s, e, DayCountConvention.THIRTY_E_360), Decimal(32) / Decimal(360))

        # Both Feb EOM: 2024-02-29 to 2025-02-28
        # 30/360 US: both d1, d2 set to 30 => exact 1.0
        # 30E/360: d1=29, d2=28 => 359/360
        with decimal_ctx():
            self.assertEqual(
                day_count_fraction(date(2024, 2, 29), date(2025, 2, 28), DayCountConvention.THIRTY_360_US),
                Decimal(1),
            )
            self.assertEqual(
                day_count_fraction(date(2024, 2, 29), date(2025, 2, 28), DayCountConvention.THIRTY_E_360),
                Decimal(359) / Decimal(360),
            )

    def test_zero_and_reversed_dates(self) -> None:
        d = date(2026, 6, 15)
        for dc in DayCountConvention:
            self.assertEqual(day_count_fraction(d, d, dc), Decimal(0))
        with self.assertRaises(ValidationError):
            day_count_fraction(date(2026, 6, 16), d, DayCountConvention.ACT_365_FIXED)


if __name__ == "__main__":
    unittest.main()
