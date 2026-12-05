"""Market curve validation, arbitrage checks, compounding conversion, and interpolation."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from bond_engine.daycount import day_count_fraction
from bond_engine.errors import MarketDataError
from bond_engine.models import (
    ONE,
    ZERO,
    CompoundingConvention,
    CurveExtrapolation,
    CurveInterpolation,
    CurveType,
    YieldCurve,
    decimal_ctx,
)

_DF_ZERO_TENOR_TOL = Decimal("1e-12")


def _zero_rate_to_df(
    rate: Decimal,
    t: Decimal,
    compounding: CompoundingConvention,
    freq: int,
) -> Decimal:
    """Convert zero rate to discount factor at tenor t > 0 inside decimal_ctx()."""
    if t == ZERO:
        return ONE
    if compounding == CompoundingConvention.CONTINUOUS:
        return (-rate * t).exp()
    if compounding == CompoundingConvention.ANNUAL:
        base = ONE + rate
        if base <= ZERO:
            raise MarketDataError(
                f"Annual zero rate {rate} yields non-positive compounding base.",
                field="curve.points",
            )
        return base ** (-t)
    if compounding == CompoundingConvention.PERIODIC:
        if freq <= 0:
            raise MarketDataError("Curve compounding_frequency must be >= 1 for PERIODIC.", field="curve.compounding_frequency")
        m = Decimal(freq)
        base = ONE + rate / m
        if base <= ZERO:
            raise MarketDataError(
                f"Periodic zero rate {rate} yields non-positive compounding base.",
                field="curve.points",
            )
        return base ** (-m * t)
    if compounding == CompoundingConvention.SIMPLE:
        denom = ONE + rate * t
        if denom <= ZERO:
            raise MarketDataError(
                f"Simple zero rate {rate} at t={t} yields non-positive denominator.",
                field="curve.points",
            )
        return ONE / denom
    raise MarketDataError(f"Unsupported curve compounding: {compounding}.", field="curve.compounding")


@dataclass(frozen=True, slots=True)
class ValidatedCurve:
    """Pre-validated, monotonic, arbitrage-checked discount curve evaluator."""

    spec: YieldCurve
    tenors: tuple[Decimal, ...]
    discount_factors: tuple[Decimal, ...]
    continuous_zeros: tuple[Decimal, ...]

    def discount_factor_at_time(self, t: Decimal) -> Decimal:
        """Evaluate DF(t) for t >= 0 relative to curve.reference_date."""
        if t < ZERO:
            raise MarketDataError(f"Cannot discount negative curve tenor t={t}.", field="curve")
        if t == ZERO:
            return ONE

        with decimal_ctx():
            t_first = self.tenors[0]
            t_last = self.tenors[-1]

            if t < t_first:
                # Interpolate between (0, DF=1) and (t_first, DF_first)
                # Both LOG_LINEAR_DF and flat-zero-to-first give exp((t / t_first) * ln(DF_first)).
                ln_df1 = self.discount_factors[0].ln()
                return ((t / t_first) * ln_df1).exp()

            if t > t_last:
                extrap = self.spec.extrapolation
                if extrap == CurveExtrapolation.REJECT:
                    raise MarketDataError(
                        f"Tenor {t} exceeds curve maximum {t_last} and extrapolation is REJECT.",
                        field="curve.extrapolation",
                    )
                if extrap == CurveExtrapolation.FLAT_ZERO:
                    z_last = self.continuous_zeros[-1]
                    return (-z_last * t).exp()
                # FLAT_FORWARD
                if len(self.tenors) == 1:
                    f_last = self.continuous_zeros[-1]
                else:
                    dt = self.tenors[-1] - self.tenors[-2]
                    f_last = -(self.discount_factors[-1].ln() - self.discount_factors[-2].ln()) / dt
                return self.discount_factors[-1] * (-f_last * (t - t_last)).exp()

            # Locate segment [k, k+1]
            for idx, tk in enumerate(self.tenors):
                if t == tk:
                    return self.discount_factors[idx]
                if t < tk:
                    t0 = self.tenors[idx - 1]
                    t1 = tk
                    w = (t - t0) / (t1 - t0)
                    if self.spec.interpolation == CurveInterpolation.LOG_LINEAR_DF:
                        ln_df0 = self.discount_factors[idx - 1].ln()
                        ln_df1 = self.discount_factors[idx].ln()
                        return (ln_df0 + w * (ln_df1 - ln_df0)).exp()
                    # LINEAR_ZERO (continuous zero interpolation)
                    z0 = self.continuous_zeros[idx - 1]
                    z1 = self.continuous_zeros[idx]
                    z = z0 + w * (z1 - z0)
                    return (-z * t).exp()

        raise MarketDataError("Curve interpolation failed unexpectedly.", field="curve")

    def discount_factor(self, target_date: date) -> Decimal:
        """Evaluate DF(reference_date -> target_date)."""
        if target_date < self.spec.reference_date:
            raise MarketDataError(
                f"Target date {target_date.isoformat()} precedes curve reference_date {self.spec.reference_date.isoformat()}.",
                field="curve.reference_date",
            )
        t = day_count_fraction(self.spec.reference_date, target_date, self.spec.day_count)
        return self.discount_factor_at_time(t)


def validate_curve(curve: YieldCurve, valuation_date: date) -> ValidatedCurve:
    """Validate market curve against staleness, monotonicity, and arbitrage rules."""
    if curve.reference_date > valuation_date:
        raise MarketDataError(
            f"Curve reference_date ({curve.reference_date.isoformat()}) is in the future relative to valuation_date ({valuation_date.isoformat()}).",
            field="curve.reference_date",
        )
    if curve.max_age_days is not None:
        if curve.max_age_days < 0:
            raise MarketDataError("max_age_days cannot be negative.", field="curve.max_age_days")
        age = (valuation_date - curve.reference_date).days
        if age > curve.max_age_days:
            raise MarketDataError(
                f"Curve is stale: age {age} days exceeds max_age_days {curve.max_age_days}.",
                field="curve.reference_date",
            )
    if not curve.points:
        raise MarketDataError("Yield curve must contain at least one pillar point.", field="curve.points")

    tenors: list[Decimal] = []
    dfs: list[Decimal] = []
    zeros: list[Decimal] = []

    with decimal_ctx():
        prev_t: Decimal | None = None
        prev_df: Decimal | None = None

        for idx, pt in enumerate(curve.points):
            if (pt.pillar_date is None) == (pt.tenor_years is None):
                raise MarketDataError(
                    f"Curve point {idx} must specify exactly one of pillar_date or tenor_years.",
                    field=f"curve.points[{idx}]",
                )
            if pt.pillar_date is not None:
                if pt.pillar_date < curve.reference_date:
                    raise MarketDataError(
                        f"Curve pillar_date {pt.pillar_date.isoformat()} precedes reference_date {curve.reference_date.isoformat()}.",
                        field=f"curve.points[{idx}].pillar_date",
                    )
                t = day_count_fraction(curve.reference_date, pt.pillar_date, curve.day_count)
            else:
                assert pt.tenor_years is not None
                t = pt.tenor_years
                if t < ZERO:
                    raise MarketDataError(
                        f"Curve tenor_years {t} cannot be negative.",
                        field=f"curve.points[{idx}].tenor_years",
                    )

            if prev_t is not None and t <= prev_t:
                raise MarketDataError(
                    f"Curve pillars must be strictly increasing in time; got {t} after {prev_t}.",
                    field=f"curve.points[{idx}]",
                )
            prev_t = t

            if t == ZERO:
                if curve.curve_type == CurveType.DISCOUNT_FACTORS:
                    if abs(pt.value - ONE) > _DF_ZERO_TENOR_TOL:
                        raise MarketDataError(
                            f"Discount factor at t=0 must equal 1; got {pt.value}.",
                            field=f"curve.points[{idx}].value",
                        )
                elif pt.value < ZERO and not curve.allow_negative_rates:
                    raise MarketDataError(
                        f"Negative zero rate {pt.value} at t=0 disallowed.",
                        field=f"curve.points[{idx}].value",
                    )
                prev_df = ONE
                continue

            if curve.curve_type == CurveType.DISCOUNT_FACTORS:
                df = pt.value
                if df <= ZERO:
                    raise MarketDataError(
                        f"Discount factor must be strictly positive; got {df} at t={t}.",
                        field=f"curve.points[{idx}].value",
                    )
                if not curve.allow_negative_rates:
                    if df > ONE:
                        raise MarketDataError(
                            f"Arbitrage violation: DF={df} > 1 at t={t} implies negative rates.",
                            field=f"curve.points[{idx}].value",
                        )
                    if prev_df is not None and df > prev_df:
                        raise MarketDataError(
                            f"Arbitrage violation: DF={df} at t={t} exceeds prior DF={prev_df} (negative forward rate).",
                            field=f"curve.points[{idx}].value",
                        )
                z = -df.ln() / t
            else:
                rate = pt.value
                if not curve.allow_negative_rates and rate < ZERO:
                    raise MarketDataError(
                        f"Negative zero rate {rate} disallowed when allow_negative_rates=false.",
                        field=f"curve.points[{idx}].value",
                    )
                df = _zero_rate_to_df(rate, t, curve.compounding, curve.compounding_frequency)
                if not curve.allow_negative_rates and prev_df is not None and df > prev_df:
                    raise MarketDataError(
                        f"Arbitrage violation: implied DF={df} at t={t} exceeds prior DF={prev_df} (negative forward rate).",
                        field=f"curve.points[{idx}].value",
                    )
                z = -df.ln() / t

            prev_df = df
            tenors.append(t)
            dfs.append(df)
            zeros.append(z)

    if not tenors:
        raise MarketDataError(
            "Yield curve must include at least one pillar strictly after t=0.",
            field="curve.points",
        )

    return ValidatedCurve(
        spec=curve,
        tenors=tuple(tenors),
        discount_factors=tuple(dfs),
        continuous_zeros=tuple(zeros),
    )
