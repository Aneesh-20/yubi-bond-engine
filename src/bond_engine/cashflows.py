"""Deterministic cash-flow generation for fixed-rate and zero-coupon bonds."""

from __future__ import annotations

from bond_engine.daycount import day_count_fraction
from bond_engine.models import (
    ZERO,
    BondInstrument,
    CashFlow,
    CouponPeriod,
    Frequency,
    decimal_ctx,
)


def build_cashflows(
    instrument: BondInstrument,
    schedule: tuple[CouponPeriod, ...],
) -> tuple[CashFlow, ...]:
    """Construct immutable high-precision cash flows from validated instrument and schedule."""
    n_periods = len(schedule)
    redemption = instrument.effective_redemption
    flows: list[CashFlow] = []

    with decimal_ctx():
        for period in schedule:
            dcf = day_count_fraction(period.accrual_start, period.accrual_end, instrument.day_count)
            if instrument.frequency == Frequency.ZERO:
                coupon = ZERO
            else:
                coupon = instrument.face_value * instrument.coupon_rate * dcf
            principal = redemption if period.period_index == n_periods else ZERO
            total = coupon + principal
            flows.append(
                CashFlow(
                    period_index=period.period_index,
                    accrual_start=period.accrual_start,
                    accrual_end=period.accrual_end,
                    payment_date=period.payment_date,
                    day_count_fraction=dcf,
                    coupon_amount=coupon,
                    principal_amount=principal,
                    total_amount=total,
                    is_stub=period.is_stub,
                )
            )
    return tuple(flows)
