"""Price-yield risk sensitivities (DV01/duration/convexity) and demand-price elasticity."""

from __future__ import annotations

from decimal import Decimal

from bond_engine.daycount import day_count_fraction
from bond_engine.errors import ElasticityInputError, PricingError
from bond_engine.models import (
    BASIS_POINT,
    HUNDRED,
    ONE,
    ZERO,
    CompoundingConvention,
    DemandCurve,
    DemandCurveModel,
    DemandElasticityResult,
    ElasticityBasis,
    RiskMetrics,
    ValuationRequest,
    decimal_ctx,
)
from bond_engine.pricing import PricingCoreOutput, _price_and_derivative_precomputed


def compute_risk_metrics(request: ValuationRequest, core: PricingCoreOutput) -> RiskMetrics:
    """Compute DV01, modified/Macaulay duration, and convexity using stable central bumps."""
    if core.ytm is None:
        raise PricingError(
            "Cannot compute yield risk metrics without a solved or supplied YTM.",
            field="compute_ytm",
        )
    if not core.future_cashflows or core.dirty_raw <= ZERO:
        raise PricingError(
            "Cannot compute yield risk metrics when no positive future value remains.",
            field="settlement_date",
        )
    if request.bump_bps <= ZERO:
        raise PricingError(f"bump_bps must be positive; got {request.bump_bps}.", field="bump_bps")

    with decimal_ctx():
        y = core.ytm
        h = request.bump_bps * BASIS_POINT
        freq = core.effective_compounding_freq
        comp = request.yield_compounding
        dc = core.effective_yield_day_count
        timed = tuple(
            (day_count_fraction(core.settlement_date, cf.payment_date, dc), cf.total_amount)
            for cf in core.future_cashflows
        )

        # Guard central bump step `h` against crossing compounding singularity floor
        domain_floor: Decimal | None = None
        if comp == CompoundingConvention.ANNUAL:
            domain_floor = -ONE
        elif comp == CompoundingConvention.PERIODIC:
            domain_floor = -Decimal(freq)
        elif comp == CompoundingConvention.SIMPLE:
            max_t = max((t for t, _ in timed), default=ZERO)
            if max_t > ZERO:
                domain_floor = -ONE / max_t

        if domain_floor is not None and (y - h) <= domain_floor:
            margin = y - domain_floor
            if margin <= ZERO:
                raise PricingError(f"Yield {y} is at/below compounding singularity floor {domain_floor}.", field="yield")
            h = margin / Decimal("2")

        p_0, _ = _price_and_derivative_precomputed(timed, y, comp, freq)
        p_up, _ = _price_and_derivative_precomputed(timed, y + h, comp, freq)
        p_dn, _ = _price_and_derivative_precomputed(timed, y - h, comp, freq)

        two = Decimal("2")
        dp_dy = (p_up - p_dn) / (two * h)
        dv01 = -dp_dy * BASIS_POINT
        dv01_per_100 = dv01 * HUNDRED / request.instrument.face_value
        price_change_plus_1bp = (p_up - p_0) * (BASIS_POINT / h)
        modified_duration = -dp_dy / p_0

        if comp == CompoundingConvention.CONTINUOUS:
            macaulay_duration: Decimal | None = modified_duration
        elif comp == CompoundingConvention.ANNUAL:
            macaulay_duration = modified_duration * (ONE + y)
        elif comp == CompoundingConvention.PERIODIC:
            macaulay_duration = modified_duration * (ONE + y / Decimal(freq))
        else:
            # SIMPLE compounding: Macaulay duration = weighted PV time / PV
            weighted = ZERO
            for t, amt in timed:
                pv_i = amt / (ONE + y * t)
                weighted += t * pv_i
            macaulay_duration = weighted / p_0

        convexity = (p_up - two * p_0 + p_dn) / (h * h * p_0)

    return RiskMetrics(
        dv01=dv01,
        dv01_per_100=dv01_per_100,
        price_change_plus_1bp=price_change_plus_1bp,
        macaulay_duration=macaulay_duration,
        modified_duration=modified_duration,
        convexity=convexity,
        bump_bps=request.bump_bps,
    )


def _classify_elasticity(elasticity: Decimal) -> str:
    abs_e = abs(elasticity)
    if abs_e > ONE:
        return "ELASTIC"
    if abs_e == ONE:
        return "UNIT_ELASTIC"
    return "INELASTIC"


def compute_demand_elasticity(
    demand_curve: DemandCurve | None,
    core: PricingCoreOutput,
    face_value: Decimal,
    demand_price_is_per_100: bool = True,
) -> DemandElasticityResult:
    """Compute explicit price elasticity of demand from a supplied DemandCurve."""
    if demand_curve is None:
        raise ElasticityInputError(
            "Demand elasticity calculation requires an explicit demand_curve input.",
            field="demand_curve",
        )

    with decimal_ctx():
        raw_ref = (
            core.clean_raw
            if demand_curve.basis == ElasticityBasis.CLEAN_PRICE
            else core.dirty_raw
        )
        ref_price = (raw_ref * HUNDRED / face_value) if demand_price_is_per_100 else raw_ref
        if ref_price <= ZERO:
            raise ElasticityInputError(
                f"Reference price ({ref_price}) must be positive to evaluate demand elasticity.",
                field="demand_curve.basis",
            )

        model = demand_curve.model

        if model in (DemandCurveModel.SCHEDULE_LOG_LINEAR, DemandCurveModel.SCHEDULE_LINEAR):
            pts = demand_curve.points
            if len(pts) < 2:
                raise ElasticityInputError(
                    "Schedule demand curve requires at least 2 (price, quantity) points.",
                    field="demand_curve.points",
                )
            for idx, pt in enumerate(pts):
                if pt.price <= ZERO:
                    raise ElasticityInputError(
                        f"Demand point {idx} price must be positive; got {pt.price}.",
                        field=f"demand_curve.points[{idx}].price",
                    )
                if pt.quantity <= ZERO:
                    raise ElasticityInputError(
                        f"Demand point {idx} quantity must be positive; got {pt.quantity}.",
                        field=f"demand_curve.points[{idx}].quantity",
                    )
                if idx > 0:
                    if pt.price <= pts[idx - 1].price:
                        raise ElasticityInputError(
                            "Demand curve prices must be strictly increasing.",
                            field=f"demand_curve.points[{idx}].price",
                        )
                    if pt.quantity > pts[idx - 1].quantity:
                        raise ElasticityInputError(
                            "Demand curve violates law of demand: quantity must be non-increasing as price rises.",
                            field=f"demand_curve.points[{idx}].quantity",
                        )

            if ref_price < pts[0].price or ref_price > pts[-1].price:
                if not demand_curve.allow_extrapolation:
                    raise ElasticityInputError(
                        (
                            f"Reference price {ref_price} is outside demand schedule range "
                            f"[{pts[0].price}, {pts[-1].price}] and allow_extrapolation is false."
                        ),
                        field="demand_curve.points",
                    )
                seg_idx = 0 if ref_price < pts[0].price else len(pts) - 2
            else:
                seg_idx = len(pts) - 2
                for idx in range(len(pts) - 1):
                    if pts[idx].price <= ref_price <= pts[idx + 1].price:
                        seg_idx = idx
                        break

            p0, q0 = pts[seg_idx].price, pts[seg_idx].quantity
            p1, q1 = pts[seg_idx + 1].price, pts[seg_idx + 1].quantity

            if model == DemandCurveModel.SCHEDULE_LOG_LINEAR:
                elasticity = (q1.ln() - q0.ln()) / (p1.ln() - p0.ln())
                ln_q = q0.ln() + elasticity * (ref_price.ln() - p0.ln())
                quantity = ln_q.exp()
            else:
                dq_dp = (q1 - q0) / (p1 - p0)
                quantity = q0 + dq_dp * (ref_price - p0)
                if quantity <= ZERO:
                    raise ElasticityInputError(
                        f"Interpolated/extrapolated demand quantity is non-positive ({quantity}) at price {ref_price}.",
                        field="demand_curve.points",
                    )
                elasticity = (ref_price / quantity) * dq_dp

        elif model == DemandCurveModel.POWER_LAW:
            a = demand_curve.scale_param
            eps = demand_curve.slope_param
            if a is None or a <= ZERO:
                raise ElasticityInputError(
                    "POWER_LAW demand curve requires scale_param (A) > 0.",
                    field="demand_curve.scale_param",
                )
            if eps is None or eps > ZERO:
                raise ElasticityInputError(
                    "POWER_LAW demand curve requires slope_param (elasticity) <= 0.",
                    field="demand_curve.slope_param",
                )
            quantity = a * (ref_price ** eps)
            elasticity = eps

        elif model == DemandCurveModel.LINEAR:
            a = demand_curve.scale_param
            b = demand_curve.slope_param
            if a is None or a <= ZERO:
                raise ElasticityInputError(
                    "LINEAR demand curve requires scale_param (intercept a) > 0.",
                    field="demand_curve.scale_param",
                )
            if b is None or b < ZERO:
                raise ElasticityInputError(
                    "LINEAR demand curve requires slope_param (b) >= 0.",
                    field="demand_curve.slope_param",
                )
            quantity = a - b * ref_price
            if quantity <= ZERO:
                raise ElasticityInputError(
                    f"LINEAR demand quantity is non-positive ({quantity}) at price {ref_price} (exceeds choke price).",
                    field="demand_curve",
                )
            elasticity = -(b * ref_price) / quantity

        else:
            raise ElasticityInputError(f"Unsupported demand curve model: {model}.", field="demand_curve.model")

    return DemandElasticityResult(
        model=model,
        basis=demand_curve.basis,
        reference_price=ref_price,
        quantity_demanded=quantity,
        point_elasticity=elasticity,
        classification=_classify_elasticity(elasticity),
    )
