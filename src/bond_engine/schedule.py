"""Coupon schedule generation with EOM preservation, stub handling, and term-sheet validation."""

from __future__ import annotations

from datetime import date

from bond_engine.calendar import add_months, adjust_business_day, is_end_of_month
from bond_engine.errors import ScheduleError
from bond_engine.models import (
    BondInstrument,
    CouponPeriod,
    Frequency,
    StubConvention,
)

_MAX_PERIODS = 12000  # 1000 years monthly safety cap


def _months_per_period(freq: Frequency) -> int:
    if freq == Frequency.ZERO:
        return 0
    return 12 // freq.value


def _generate_backward_dates(
    start: date,
    end: date,
    months: int,
    eom: bool,
    long_front: bool,
) -> list[tuple[date, bool]]:
    """Generate boundary dates stepping backward from `end` to `start`, returning [(date, is_stub_boundary)]."""
    use_eom = eom and is_end_of_month(end)
    boundaries: list[date] = [end]
    k = 1
    while True:
        if k > _MAX_PERIODS:
            raise ScheduleError("Schedule exceeds maximum supported period count.", field="maturity_date")
        candidate = add_months(end, -k * months, end_of_month=use_eom)
        if candidate <= start:
            break
        boundaries.append(candidate)
        k += 1

    boundaries.reverse()  # Now strictly increasing interior+end dates (> start)
    first_regular = boundaries[0]
    exact_fit = add_months(end, -k * months, end_of_month=use_eom) == start and first_regular != start

    # If the step exactly hits `start`, there is no stub!
    candidate_at_start = add_months(end, -k * months, end_of_month=use_eom)
    if candidate_at_start == start:
        return [(start, False), *[(b, False) for b in boundaries]]

    # Otherwise `start < boundaries[0]` is a front stub!
    if long_front and len(boundaries) >= 2:
        # Merge [start, boundaries[0]) and [boundaries[0], boundaries[1]) into [start, boundaries[1])
        merged = boundaries[1:]
        return [(start, False), (merged[0], True), *[(b, False) for b in merged[1:]]]

    return [(start, False), (boundaries[0], True), *[(b, False) for b in boundaries[1:]]]


def _generate_forward_dates(
    start: date,
    end: date,
    months: int,
    eom: bool,
    long_back: bool,
) -> list[tuple[date, bool]]:
    """Generate boundary dates stepping forward from `start` to `end`."""
    use_eom = eom and is_end_of_month(start)
    boundaries: list[date] = [start]
    k = 1
    while True:
        if k > _MAX_PERIODS:
            raise ScheduleError("Schedule exceeds maximum supported period count.", field="maturity_date")
        candidate = add_months(start, k * months, end_of_month=use_eom)
        if candidate >= end:
            break
        boundaries.append(candidate)
        k += 1

    candidate_at_end = add_months(start, k * months, end_of_month=use_eom)
    if candidate_at_end == end:
        return [*[(b, False) for b in boundaries], (end, False)]

    # Back stub: boundaries[-1] < end
    if long_back and len(boundaries) >= 2:
        # Merge [boundaries[-2], boundaries[-1]) and [boundaries[-1], end)
        trimmed = boundaries[:-1]
        return [*[(b, False) for b in trimmed], (end, True)]

    return [*[(b, False) for b in boundaries], (end, True)]


def _generate_regular_chain(
    start: date,
    end: date,
    months: int,
    eom: bool,
) -> list[date] | None:
    """Return exact regular dates from `start` to `end` inclusive, or None if not aligned."""
    if start == end:
        return [start]
    use_eom = eom and is_end_of_month(start)
    dates: list[date] = [start]
    k = 1
    while True:
        if k > _MAX_PERIODS:
            raise ScheduleError("Interior schedule exceeds maximum supported period count.", field="maturity_date")
        candidate = add_months(start, k * months, end_of_month=use_eom)
        dates.append(candidate)
        if candidate == end:
            return dates
        if candidate > end:
            return None
        k += 1


def generate_schedule(instrument: BondInstrument) -> tuple[CouponPeriod, ...]:
    """Generate validated coupon schedule for a fixed-rate or zero-coupon bond."""
    issue = instrument.issue_date
    dated = instrument.dated_date
    maturity = instrument.maturity_date
    first_cpn = instrument.first_coupon_date
    penult_cpn = instrument.penultimate_coupon_date

    if dated < issue:
        raise ScheduleError(
            f"dated_date ({dated.isoformat()}) cannot precede issue_date ({issue.isoformat()}).",
            field="dated_date",
        )
    if maturity <= dated:
        raise ScheduleError(
            f"maturity_date ({maturity.isoformat()}) must be strictly after dated_date ({dated.isoformat()}).",
            field="maturity_date",
        )

    if instrument.frequency == Frequency.ZERO:
        if first_cpn is not None or penult_cpn is not None:
            raise ScheduleError(
                "Zero-coupon bond cannot specify first_coupon_date or penultimate_coupon_date.",
                field="frequency",
            )
        adj_start = (
            adjust_business_day(dated, instrument.business_day_convention, instrument.calendar)
            if instrument.adjust_accrual_dates
            else dated
        )
        adj_maturity = adjust_business_day(maturity, instrument.business_day_convention, instrument.calendar)
        accrual_end = adj_maturity if instrument.adjust_accrual_dates else maturity
        if accrual_end <= adj_start:
            raise ScheduleError(
                "Business-day adjustment collapsed zero-coupon accrual period.",
                field="maturity_date",
            )
        return (
            CouponPeriod(
                period_index=1,
                accrual_start=adj_start,
                accrual_end=accrual_end,
                unadjusted_payment_date=maturity,
                payment_date=adj_maturity,
                is_stub=False,
            ),
        )

    months = _months_per_period(instrument.frequency)
    stub_conv = instrument.stub_convention
    eom = instrument.end_of_month

    if first_cpn is not None:
        if first_cpn <= dated or first_cpn > maturity:
            raise ScheduleError(
                f"first_coupon_date ({first_cpn.isoformat()}) must lie in (dated_date, maturity_date].",
                field="first_coupon_date",
            )
        # Validate stub length coherence if SHORT_FRONT / LONG_FRONT explicitly specified
        one_period_from_dated = add_months(dated, months, end_of_month=eom and is_end_of_month(dated))
        two_periods_from_dated = add_months(dated, 2 * months, end_of_month=eom and is_end_of_month(dated))
        if first_cpn > two_periods_from_dated:
            raise ScheduleError(
                f"first_coupon_date ({first_cpn.isoformat()}) creates a front stub exceeding two regular periods.",
                field="first_coupon_date",
            )
        if stub_conv == StubConvention.SHORT_FRONT and first_cpn >= one_period_from_dated:
            if first_cpn > one_period_from_dated:
                raise ScheduleError(
                    "SHORT_FRONT stub convention conflicts with first_coupon_date > 1 regular period after dated_date.",
                    field="stub_convention",
                )
        if stub_conv == StubConvention.LONG_FRONT and first_cpn <= one_period_from_dated:
            raise ScheduleError(
                "LONG_FRONT stub convention conflicts with first_coupon_date <= 1 regular period after dated_date.",
                field="stub_convention",
            )

    if penult_cpn is not None:
        if penult_cpn <= dated or penult_cpn >= maturity:
            raise ScheduleError(
                f"penultimate_coupon_date ({penult_cpn.isoformat()}) must lie strictly in (dated_date, maturity_date).",
                field="penultimate_coupon_date",
            )
        one_period_before_mat = add_months(maturity, -months, end_of_month=eom and is_end_of_month(maturity))
        two_periods_before_mat = add_months(maturity, -2 * months, end_of_month=eom and is_end_of_month(maturity))
        if penult_cpn < two_periods_before_mat:
            raise ScheduleError(
                f"penultimate_coupon_date ({penult_cpn.isoformat()}) creates a back stub exceeding two regular periods.",
                field="penultimate_coupon_date",
            )
        if stub_conv == StubConvention.SHORT_BACK and penult_cpn < one_period_before_mat:
            raise ScheduleError(
                "SHORT_BACK stub convention conflicts with penultimate_coupon_date > 1 regular period before maturity.",
                field="stub_convention",
            )
        if stub_conv == StubConvention.LONG_BACK and penult_cpn >= one_period_before_mat:
            raise ScheduleError(
                "LONG_BACK stub convention conflicts with penultimate_coupon_date <= 1 regular period before maturity.",
                field="stub_convention",
            )

    if first_cpn is not None and penult_cpn is not None and first_cpn > penult_cpn:
        raise ScheduleError(
            f"first_coupon_date ({first_cpn.isoformat()}) cannot be after penultimate_coupon_date ({penult_cpn.isoformat()}).",
            field="first_coupon_date",
        )

    # Construct boundary list: list[(date, is_stub)] where is_stub marks end of a stub period
    boundaries: list[tuple[date, bool]]
    if first_cpn is not None and penult_cpn is not None:
        interior = _generate_regular_chain(first_cpn, penult_cpn, months, eom)
        if interior is None:
            raise ScheduleError(
                "first_coupon_date and penultimate_coupon_date do not align on an integer number of coupon periods.",
                field="penultimate_coupon_date",
            )
        front_reg = add_months(first_cpn, -months, end_of_month=eom and is_end_of_month(first_cpn))
        back_reg = add_months(penult_cpn, months, end_of_month=eom and is_end_of_month(penult_cpn))
        front_is_stub = front_reg != dated
        back_is_stub = back_reg != maturity
        boundaries = [(dated, False), (interior[0], front_is_stub)]
        for d in interior[1:]:
            boundaries.append((d, False))
        boundaries.append((maturity, back_is_stub))

    elif first_cpn is not None:
        front_reg = add_months(first_cpn, -months, end_of_month=eom and is_end_of_month(first_cpn))
        front_is_stub = front_reg != dated
        if first_cpn == maturity:
            boundaries = [(dated, False), (maturity, front_is_stub)]
        else:
            chain = _generate_regular_chain(first_cpn, maturity, months, eom)
            if chain is not None:
                boundaries = [(dated, False), (chain[0], front_is_stub), *[(d, False) for d in chain[1:]]]
            elif stub_conv in (StubConvention.SHORT_BACK, StubConvention.LONG_BACK):
                tail = _generate_forward_dates(
                    first_cpn, maturity, months, eom, long_back=(stub_conv == StubConvention.LONG_BACK)
                )
                boundaries = [(dated, False), (tail[0][0], front_is_stub), *tail[1:]]
            else:
                raise ScheduleError(
                    "first_coupon_date does not align with maturity_date; supply penultimate_coupon_date or use a back stub convention.",
                    field="first_coupon_date",
                )

    elif penult_cpn is not None:
        back_reg = add_months(penult_cpn, months, end_of_month=eom and is_end_of_month(penult_cpn))
        back_is_stub = back_reg != maturity
        front = _generate_backward_dates(
            dated, penult_cpn, months, eom, long_front=(stub_conv == StubConvention.LONG_FRONT)
        )
        boundaries = [*front, (maturity, back_is_stub)]

    else:
        if stub_conv in (StubConvention.SHORT_BACK, StubConvention.LONG_BACK):
            boundaries = _generate_forward_dates(
                dated, maturity, months, eom, long_back=(stub_conv == StubConvention.LONG_BACK)
            )
        else:
            boundaries = _generate_backward_dates(
                dated, maturity, months, eom, long_front=(stub_conv == StubConvention.LONG_FRONT)
            )

    # Materialize CouponPeriod objects and verify strict ordering & monotonicity
    periods: list[CouponPeriod] = []
    prev_payment: date | None = None
    for idx in range(len(boundaries) - 1):
        unadj_start, _ = boundaries[idx]
        unadj_end, is_stub = boundaries[idx + 1]
        if unadj_end <= unadj_start:
            raise ScheduleError(
                f"Degenerate unadjusted coupon period [{unadj_start.isoformat()}, {unadj_end.isoformat()}].",
                field="schedule",
            )
        pay_date = adjust_business_day(unadj_end, instrument.business_day_convention, instrument.calendar)
        if instrument.adjust_accrual_dates:
            acc_start = adjust_business_day(unadj_start, instrument.business_day_convention, instrument.calendar)
            acc_end = pay_date
        else:
            acc_start = unadj_start
            acc_end = unadj_end

        if acc_end <= acc_start:
            raise ScheduleError(
                f"Business-day adjustment collapsed accrual period {idx + 1}: [{acc_start.isoformat()}, {acc_end.isoformat()}].",
                field="business_day_convention",
            )
        if prev_payment is not None and pay_date <= prev_payment:
            raise ScheduleError(
                f"Adjusted payment date {pay_date.isoformat()} does not strictly follow prior payment date {prev_payment.isoformat()}.",
                field="business_day_convention",
            )
        prev_payment = pay_date
        periods.append(
            CouponPeriod(
                period_index=idx + 1,
                accrual_start=acc_start,
                accrual_end=acc_end,
                unadjusted_payment_date=unadj_end,
                payment_date=pay_date,
                is_stub=is_stub,
            )
        )

    return tuple(periods)
