"""Deterministic bond pricing, accrued interest, and bounded YTM root solver."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from bond_engine.calendar import shift_business_days
from bond_engine.cashflows import build_cashflows
from bond_engine.curve import validate_curve
from bond_engine.daycount import day_count_fraction
from bond_engine.errors import ConvergenceError, MarketDataError, PricingError
from bond_engine.models import (
    HUNDRED,
    ONE,
    PRICE_SCALE,
    ZERO,
    BondInstrument,
    CashFlow,
    CompoundingConvention,
    CouponPeriod,
    DayCountConvention,
    Frequency,
    PriceQuoteConvention,
    SolverConfig,
    ValuationRequest,
    decimal_ctx,
    quantize_decimal,
)
from bond_engine.schedule import generate_schedule


@dataclass(frozen=True, slots=True)
class PricingCoreOutput:
    """Internal high-precision and rounded pricing outputs passed to risk/elasticity/result builder."""

    settlement_date: date
    schedule: tuple[CouponPeriod, ...]
    cashflows: tuple[CashFlow, ...]
    future_cashflows: tuple[CashFlow, ...]
    dirty_raw: Decimal
    clean_raw: Decimal
    accrued_raw: Decimal
    dirty_price: Decimal
    clean_price: Decimal
    accrued_interest: Decimal
    ytm: Decimal | None
    ytm_iterations: int | None
    effective_compounding_freq: int
    effective_yield_day_count: DayCountConvention


def resolve_settlement_date(request: ValuationRequest) -> date:
    """Determine and validate settlement date from request market data and instrument convention."""
    inst = request.instrument
    mkt = request.market_data
    if mkt.settlement_date is not None:
        settle = mkt.settlement_date
    else:
        settle = shift_business_days(mkt.valuation_date, inst.settlement_days, inst.calendar)

    if settle < mkt.valuation_date:
        raise MarketDataError(
            f"settlement_date ({settle.isoformat()}) cannot precede valuation_date ({mkt.valuation_date.isoformat()}).",
            field="market_data.settlement_date",
        )
    return settle


def compute_accrued_interest(
    instrument: BondInstrument,
    schedule: tuple[CouponPeriod, ...],
    settlement_date: date,
) -> Decimal:
    """Compute non-negative accrued interest on `settlement_date` at high Decimal precision."""
    if instrument.frequency == Frequency.ZERO:
        return ZERO
    if not schedule or settlement_date <= schedule[0].accrual_start:
        return ZERO

    with decimal_ctx():
        for period in schedule:
            if period.accrual_start <= settlement_date < period.accrual_end:
                if settlement_date == period.accrual_start:
                    return ZERO
                dcf = day_count_fraction(period.accrual_start, settlement_date, instrument.day_count)
                return instrument.face_value * instrument.coupon_rate * dcf
    return ZERO


def resolve_yield_conventions(request: ValuationRequest) -> tuple[int, DayCountConvention]:
    """Resolve effective compounding frequency and day count used by YTM pricing/solving."""
    inst = request.instrument
    if request.yield_compounding_frequency is not None:
        freq = request.yield_compounding_frequency
    elif request.yield_compounding == CompoundingConvention.ANNUAL:
        freq = 1
    elif inst.frequency == Frequency.ZERO:
        freq = 2  # Standard street convention for zero-coupon YTM unless overridden
    else:
        freq = inst.frequency.value

    if request.yield_compounding == CompoundingConvention.PERIODIC and freq <= 0:
        raise MarketDataError("yield_compounding_frequency must be >= 1 for PERIODIC.", field="yield_compounding_frequency")

    dc = request.yield_day_count if request.yield_day_count is not None else inst.day_count
    return freq, dc


def _price_and_derivative_precomputed(
    timed_flows: tuple[tuple[Decimal, Decimal], ...],
    yield_rate: Decimal,
    compounding: CompoundingConvention,
    compounding_freq: int,
) -> tuple[Decimal, Decimal]:
    """Evaluate PV(y) and dP/dy from precomputed (t, amount) pairs inside an active decimal_ctx()."""
    if not timed_flows:
        return ZERO, ZERO

    pv = ZERO
    dp_dy = ZERO
    m = ONE if compounding == CompoundingConvention.ANNUAL else Decimal(compounding_freq)
    compounding_mode = (
        CompoundingConvention.PERIODIC
        if compounding == CompoundingConvention.ANNUAL
        else compounding
    )

    if compounding_mode == CompoundingConvention.PERIODIC:
        base = ONE + yield_rate / m
        if base <= ZERO:
            raise ConvergenceError(
                f"Yield {yield_rate} violates positive compounding base (1 + y/{compounding_freq} <= 0).",
                field="yield",
            )
        for t, amt in timed_flows:
            df = base ** (-m * t)
            pv += amt * df
            dp_dy += amt * (-t * df / base)
        return pv, dp_dy

    if compounding_mode == CompoundingConvention.CONTINUOUS:
        for t, amt in timed_flows:
            df = (-yield_rate * t).exp()
            pv += amt * df
            dp_dy += amt * (-t * df)
        return pv, dp_dy

    if compounding_mode == CompoundingConvention.SIMPLE:
        for t, amt in timed_flows:
            denom = ONE + yield_rate * t
            if denom <= ZERO:
                raise ConvergenceError(
                    f"Yield {yield_rate} violates simple discounting denominator (1 + y*t <= 0).",
                    field="yield",
                )
            df = ONE / denom
            pv += amt * df
            dp_dy += amt * (-t * df * df)
        return pv, dp_dy

    raise PricingError(f"Unsupported compounding convention: {compounding}.")


def price_and_derivative_from_yield(
    future_cashflows: tuple[CashFlow, ...],
    settlement_date: date,
    yield_rate: Decimal,
    compounding: CompoundingConvention,
    compounding_freq: int,
    yield_day_count: DayCountConvention,
) -> tuple[Decimal, Decimal]:
    """Evaluate dirty PV(y) and dP/dy analytically in 50-digit Decimal arithmetic."""
    if not future_cashflows:
        return ZERO, ZERO

    with decimal_ctx():
        timed = tuple(
            (day_count_fraction(settlement_date, cf.payment_date, yield_day_count), cf.total_amount)
            for cf in future_cashflows
        )
        return _price_and_derivative_precomputed(timed, yield_rate, compounding, compounding_freq)


def solve_ytm(
    future_cashflows: tuple[CashFlow, ...],
    settlement_date: date,
    target_dirty_price: Decimal,
    compounding: CompoundingConvention,
    compounding_freq: int,
    yield_day_count: DayCountConvention,
    initial_guess: Decimal,
    config: SolverConfig,
) -> tuple[Decimal, int]:
    """Bounded safeguarded Newton-Raphson + bisection YTM solver."""
    if not future_cashflows:
        raise ConvergenceError(
            "Cannot solve YTM: no future cash flows remain after settlement_date.",
            field="settlement_date",
        )
    if target_dirty_price <= ZERO:
        raise ConvergenceError(
            f"Target dirty price must be strictly positive to solve YTM; got {target_dirty_price}.",
            field="market_price",
        )

    with decimal_ctx():
        timed = tuple(
            (day_count_fraction(settlement_date, cf.payment_date, yield_day_count), cf.total_amount)
            for cf in future_cashflows
        )
        # Determine valid domain lower bound
        low = ZERO if not config.allow_negative_yields else config.min_yield
        if compounding == CompoundingConvention.PERIODIC:
            domain_min = -Decimal(compounding_freq) + Decimal("0.0001")
            if low < domain_min:
                low = domain_min
        elif compounding == CompoundingConvention.ANNUAL:
            domain_min = Decimal("-0.9999")
            if low < domain_min:
                low = domain_min
        elif compounding == CompoundingConvention.SIMPLE:
            max_t = max(t for t, _ in timed)
            if max_t > ZERO:
                domain_min = (-ONE / max_t) + Decimal("0.0001")
                if low < domain_min:
                    low = domain_min

        high = config.max_yield
        if low >= high:
            raise ConvergenceError(
                f"Invalid YTM bracket: low={low} >= high={high}.",
                field="solver_config",
            )

        p_low, _ = _price_and_derivative_precomputed(timed, low, compounding, compounding_freq)
        p_high, _ = _price_and_derivative_precomputed(timed, high, compounding, compounding_freq)

        f_low = p_low - target_dirty_price
        f_high = p_high - target_dirty_price

        if abs(f_low) <= config.price_tolerance:
            return low, 0
        if abs(f_high) <= config.price_tolerance:
            return high, 0

        if f_low * f_high > ZERO:
            raise ConvergenceError(
                (
                    f"Target dirty price {target_dirty_price} is outside solvable yield bracket "
                    f"[{low}, {high}] -> PV range [{p_high}, {p_low}]."
                ),
                field="yield_to_maturity",
                details={
                    "min_yield": str(low),
                    "max_yield": str(high),
                    "pv_at_min_yield": str(p_low),
                    "pv_at_max_yield": str(p_high),
                    "target_dirty_price": str(target_dirty_price),
                },
            )

        # Ensure invariant: f(a) >= 0 >= f(b)
        a, b = low, high
        if f_low < ZERO:
            a, b = high, low

        # Clamp initial guess inside (a, b)
        lo_ord, hi_ord = (a, b) if a < b else (b, a)
        y = initial_guess
        if y <= lo_ord or y >= hi_ord:
            y = (a + b) / Decimal("2")

        prev_abs_f: Decimal | None = None
        for it in range(1, config.max_iterations + 1):
            p_y, dp_dy = _price_and_derivative_precomputed(timed, y, compounding, compounding_freq)
            f_y = p_y - target_dirty_price

            if abs(f_y) <= config.price_tolerance or abs(b - a) <= config.yield_tolerance:
                return y, it

            if f_y > ZERO:
                a = y
            else:
                b = y

            # Try Newton-Raphson step with strict bracket + descent safeguard
            use_newton = False
            y_newton = y
            if dp_dy != ZERO:
                y_newton = y - (f_y / dp_dy)
                lo_ord, hi_ord = (a, b) if a < b else (b, a)
                if lo_ord < y_newton < hi_ord:
                    if prev_abs_f is None or abs(f_y) < prev_abs_f:
                        use_newton = True

            prev_abs_f = abs(f_y)
            y = y_newton if use_newton else (a + b) / Decimal("2")

        raise ConvergenceError(
            f"YTM solver failed to converge within {config.max_iterations} iterations; residual bracket [{a}, {b}].",
            field="yield_to_maturity",
        )


def price_bond_core(request: ValuationRequest) -> PricingCoreOutput:
    """Execute core deterministic bond pricing pipeline (schedule -> cashflows -> PV/YTM)."""
    inst = request.instrument
    mkt = request.market_data

    # Validate exactly one primary pricing anchor
    anchors_set = sum(
        1 for x in (mkt.curve, mkt.market_yield, mkt.market_price) if x is not None
    )
    if anchors_set == 0:
        raise MarketDataError(
            "MarketData must provide exactly one of: curve, market_yield, or market_price.",
            field="market_data",
        )
    if anchors_set > 1:
        raise MarketDataError(
            "MarketData must provide only one primary valuation input (curve, market_yield, or market_price).",
            field="market_data",
        )

    schedule = generate_schedule(inst)
    cashflows = build_cashflows(inst, schedule)
    settlement_date = resolve_settlement_date(request)

    final_pay_date = schedule[-1].payment_date
    if settlement_date > final_pay_date:
        raise MarketDataError(
            f"settlement_date ({settlement_date.isoformat()}) is after final payment date ({final_pay_date.isoformat()}).",
            field="market_data.settlement_date",
        )

    future_cfs = tuple(cf for cf in cashflows if cf.payment_date > settlement_date)
    accrued_raw = compute_accrued_interest(inst, schedule, settlement_date)
    eff_freq, eff_dc = resolve_yield_conventions(request)

    with decimal_ctx():
        ytm: Decimal | None = None
        ytm_iters: int | None = None

        if mkt.curve is not None:
            validated_curve = validate_curve(mkt.curve, mkt.valuation_date)
            if not future_cfs:
                dirty_raw = ZERO
            else:
                df_settle = validated_curve.discount_factor(settlement_date)
                if df_settle <= ZERO:
                    raise MarketDataError("Discount factor at settlement date must be positive.", field="market_data.curve")
                dirty_raw = ZERO
                for cf in future_cfs:
                    df_cf = validated_curve.discount_factor(cf.payment_date)
                    dirty_raw += cf.total_amount * (df_cf / df_settle)

            dirty_q = quantize_decimal(dirty_raw, PRICE_SCALE)
            accrued_q = quantize_decimal(accrued_raw, PRICE_SCALE)
            clean_q = dirty_q - accrued_q
            clean_raw = dirty_raw - accrued_raw

            if request.compute_ytm:
                ytm, ytm_iters = solve_ytm(
                    future_cfs,
                    settlement_date,
                    dirty_raw,
                    request.yield_compounding,
                    eff_freq,
                    eff_dc,
                    inst.coupon_rate,
                    request.solver_config,
                )

        elif mkt.market_yield is not None:
            y = mkt.market_yield
            if not request.solver_config.allow_negative_yields and y < ZERO:
                raise MarketDataError(
                    f"Negative market_yield {y} disallowed by solver_config.allow_negative_yields=false.",
                    field="market_data.market_yield",
                )
            if not future_cfs:
                dirty_raw = ZERO
            else:
                dirty_raw, _ = price_and_derivative_from_yield(
                    future_cfs,
                    settlement_date,
                    y,
                    request.yield_compounding,
                    eff_freq,
                    eff_dc,
                )
            dirty_q = quantize_decimal(dirty_raw, PRICE_SCALE)
            accrued_q = quantize_decimal(accrued_raw, PRICE_SCALE)
            clean_q = dirty_q - accrued_q
            clean_raw = dirty_raw - accrued_raw
            ytm = y
            ytm_iters = 0

        else:
            assert mkt.market_price is not None
            if mkt.market_price <= ZERO:
                raise MarketDataError(
                    f"market_price must be strictly positive; got {mkt.market_price}.",
                    field="market_data.market_price",
                )
            scaled_price = (
                mkt.market_price * inst.face_value / HUNDRED
                if mkt.price_is_per_100
                else mkt.market_price
            )
            accrued_q = quantize_decimal(accrued_raw, PRICE_SCALE)
            if mkt.price_quote_convention == PriceQuoteConvention.CLEAN:
                clean_raw = scaled_price
                dirty_raw = scaled_price + accrued_raw
                clean_q = quantize_decimal(clean_raw, PRICE_SCALE)
                dirty_q = clean_q + accrued_q
            else:
                dirty_raw = scaled_price
                clean_raw = scaled_price - accrued_raw
                dirty_q = quantize_decimal(dirty_raw, PRICE_SCALE)
                clean_q = dirty_q - accrued_q

            if request.compute_ytm:
                ytm, ytm_iters = solve_ytm(
                    future_cfs,
                    settlement_date,
                    dirty_raw,
                    request.yield_compounding,
                    eff_freq,
                    eff_dc,
                    inst.coupon_rate,
                    request.solver_config,
                )

    return PricingCoreOutput(
        settlement_date=settlement_date,
        schedule=schedule,
        cashflows=cashflows,
        future_cashflows=future_cfs,
        dirty_raw=dirty_raw,
        clean_raw=clean_raw,
        accrued_raw=accrued_raw,
        dirty_price=dirty_q,
        clean_price=clean_q,
        accrued_interest=accrued_q,
        ytm=ytm,
        ytm_iterations=ytm_iters,
        effective_compounding_freq=eff_freq,
        effective_yield_day_count=eff_dc,
    )
