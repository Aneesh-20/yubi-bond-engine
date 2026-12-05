"""Schedule generation tests: EOM, all stub conventions, boundaries, and incoherent term sheets."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
import unittest

from bond_engine.errors import ScheduleError
from bond_engine.models import (
    BondInstrument,
    BusinessDayConvention,
    DayCountConvention,
    Frequency,
    StubConvention,
)
from bond_engine.schedule import generate_schedule


def _make_inst(**overrides) -> BondInstrument:
    base = dict(
        instrument_id="TEST_BOND",
        face_value=Decimal("1000"),
        coupon_rate=Decimal("0.05"),
        frequency=Frequency.SEMI_ANNUAL,
        issue_date=date(2025, 1, 15),
        dated_date=date(2025, 1, 15),
        maturity_date=date(2027, 1, 15),
        day_count=DayCountConvention.THIRTY_360_US,
        business_day_convention=BusinessDayConvention.UNADJUSTED,
    )
    base.update(overrides)
    return BondInstrument(**base)


class TestScheduleGeneration(unittest.TestCase):
    def test_eom_schedule_across_leap_year(self) -> None:
        inst = _make_inst(
            issue_date=date(2023, 8, 31),
            dated_date=date(2023, 8, 31),
            maturity_date=date(2025, 2, 28),
            end_of_month=True,
        )
        sched = generate_schedule(inst)
        self.assertEqual(
            [(p.accrual_start, p.accrual_end) for p in sched],
            [
                (date(2023, 8, 31), date(2024, 2, 29)),
                (date(2024, 2, 29), date(2024, 8, 31)),
                (date(2024, 8, 31), date(2025, 2, 28)),
            ],
        )
        self.assertTrue(all(not p.is_stub for p in sched))

    def test_all_four_stub_conventions(self) -> None:
        # Dated 2025-11-15, Maturity 2027-01-15 (14 months, semi-annual => 2 regular + 2m stub)
        sf = generate_schedule(_make_inst(issue_date=date(2025, 11, 15), dated_date=date(2025, 11, 15), stub_convention=StubConvention.SHORT_FRONT))
        self.assertEqual(len(sf), 3)
        self.assertTrue(sf[0].is_stub)
        self.assertEqual((sf[0].accrual_start, sf[0].accrual_end), (date(2025, 11, 15), date(2026, 1, 15)))

        lf = generate_schedule(_make_inst(issue_date=date(2025, 11, 15), dated_date=date(2025, 11, 15), stub_convention=StubConvention.LONG_FRONT))
        self.assertEqual(len(lf), 2)
        self.assertTrue(lf[0].is_stub)
        self.assertEqual((lf[0].accrual_start, lf[0].accrual_end), (date(2025, 11, 15), date(2026, 7, 15)))

        sb = generate_schedule(_make_inst(issue_date=date(2025, 11, 15), dated_date=date(2025, 11, 15), stub_convention=StubConvention.SHORT_BACK))
        self.assertEqual(len(sb), 3)
        self.assertTrue(sb[-1].is_stub)
        self.assertEqual((sb[-1].accrual_start, sb[-1].accrual_end), (date(2026, 11, 15), date(2027, 1, 15)))

        lb = generate_schedule(_make_inst(issue_date=date(2025, 11, 15), dated_date=date(2025, 11, 15), stub_convention=StubConvention.LONG_BACK))
        self.assertEqual(len(lb), 2)
        self.assertTrue(lb[-1].is_stub)
        self.assertEqual((lb[-1].accrual_start, lb[-1].accrual_end), (date(2026, 5, 15), date(2027, 1, 15)))

    def test_explicit_double_stub_first_and_penultimate(self) -> None:
        inst = _make_inst(
            issue_date=date(2025, 11, 1),
            dated_date=date(2025, 11, 1),
            first_coupon_date=date(2026, 1, 15),
            penultimate_coupon_date=date(2027, 1, 15),
            maturity_date=date(2027, 3, 1),
        )
        sched = generate_schedule(inst)
        self.assertEqual(len(sched), 4)
        self.assertTrue(sched[0].is_stub)
        self.assertFalse(sched[1].is_stub)
        self.assertFalse(sched[2].is_stub)
        self.assertTrue(sched[3].is_stub)

    def test_reject_incoherent_term_sheets(self) -> None:
        # dated < issue
        with self.assertRaises(ScheduleError):
            generate_schedule(_make_inst(issue_date=date(2025, 2, 1), dated_date=date(2025, 1, 15)))
        # maturity <= dated
        with self.assertRaises(ScheduleError):
            generate_schedule(_make_inst(maturity_date=date(2025, 1, 15)))
        # zero-coupon with first_coupon_date
        with self.assertRaises(ScheduleError):
            generate_schedule(_make_inst(frequency=Frequency.ZERO, coupon_rate=Decimal("0"), first_coupon_date=date(2026, 1, 15)))
        # misaligned first & penultimate coupon dates
        with self.assertRaises(ScheduleError):
            generate_schedule(_make_inst(first_coupon_date=date(2025, 4, 1), penultimate_coupon_date=date(2026, 11, 15)))
        # conflicting SHORT_FRONT with long front stub first_coupon_date
        with self.assertRaises(ScheduleError):
            generate_schedule(
                _make_inst(
                    first_coupon_date=date(2025, 10, 15),
                    maturity_date=date(2027, 10, 15),
                    stub_convention=StubConvention.SHORT_FRONT,
                )
            )


if __name__ == "__main__":
    unittest.main()
