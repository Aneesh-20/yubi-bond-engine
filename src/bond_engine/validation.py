"""Strict JSON ingestion and schema validation without binary floating-point conversion."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
import json
from typing import Any, TypeVar

from bond_engine.calendar import resolve_calendar
from bond_engine.errors import ValidationError
from bond_engine.models import (
    ZERO,
    BondInstrument,
    BusinessDayConvention,
    CompoundingConvention,
    CurveExtrapolation,
    CurveInterpolation,
    CurvePoint,
    CurveType,
    DayCountConvention,
    DemandCurve,
    DemandCurveModel,
    DemandPoint,
    ElasticityBasis,
    Frequency,
    MarketData,
    PriceQuoteConvention,
    SolverConfig,
    StubConvention,
    ValuationRequest,
    YieldCurve,
    to_decimal,
)

_E = TypeVar("_E")


def _reject_json_constant(val: str) -> Any:
    raise ValidationError(f"Non-finite JSON numeric constant '{val}' is prohibited.", field="json")


def loads_decimal_json(raw_json: str) -> Any:
    """Parse JSON converting all decimal numbers directly to Decimal (never Python float)."""
    try:
        return json.loads(
            raw_json,
            parse_float=Decimal,
            parse_constant=_reject_json_constant,
        )
    except ValidationError:
        raise
    except json.JSONDecodeError as exc:
        raise ValidationError(f"Malformed JSON input: {exc.msg}.", field="json") from exc


def _require_mapping(obj: Any, field_name: str) -> dict[str, Any]:
    if not isinstance(obj, dict):
        raise ValidationError(f"Expected object for '{field_name}'.", field=field_name)
    return obj


def _require_str(data: dict[str, Any], key: str, field_prefix: str) -> str:
    val = data.get(key)
    if not isinstance(val, str) or not val.strip():
        raise ValidationError(f"Missing or empty string for '{field_prefix}.{key}'.", field=f"{field_prefix}.{key}")
    return val.strip()


def _parse_date(val: Any, field_name: str) -> date:
    if isinstance(val, date):
        return val
    if not isinstance(val, str):
        raise ValidationError(f"Expected ISO YYYY-MM-DD date string for '{field_name}'.", field=field_name)
    try:
        return date.fromisoformat(val.strip())
    except ValueError as exc:
        raise ValidationError(f"Invalid ISO date '{val}' for '{field_name}'.", field=field_name) from exc


def _parse_optional_date(data: dict[str, Any], key: str, field_prefix: str) -> date | None:
    val = data.get(key)
    if val is None:
        return None
    return _parse_date(val, f"{field_prefix}.{key}")


def _parse_bool(val: Any, field_name: str) -> bool:
    if not isinstance(val, bool):
        raise ValidationError(f"Expected boolean for '{field_name}'.", field=field_name)
    return val


def _parse_int(val: Any, field_name: str) -> int:
    if isinstance(val, bool) or not isinstance(val, int):
        raise ValidationError(f"Expected integer for '{field_name}'.", field=field_name)
    return val


def _parse_enum(val: Any, enum_cls: Any, field_name: str) -> Any:
    if isinstance(val, enum_cls):
        return val
    if isinstance(val, str):
        norm = val.strip().upper()
        for member in enum_cls:
            if str(member.value).upper() == norm or member.name.upper() == norm:
                return member
    elif isinstance(val, int) and not isinstance(val, bool):
        for member in enum_cls:
            if member.value == val:
                return member
    allowed = [f"{m.name}({m.value})" for m in enum_cls]
    raise ValidationError(
        f"Invalid value '{val}' for '{field_name}'. Allowed: {allowed}.",
        field=field_name,
    )


def _parse_frequency(val: Any, field_name: str) -> Frequency:
    if isinstance(val, Frequency):
        return val
    if isinstance(val, int) and not isinstance(val, bool):
        for m in Frequency:
            if m.value == val:
                return m
    if isinstance(val, str):
        norm = val.strip().upper()
        aliases = {
            "ZERO": Frequency.ZERO,
            "ZERO_COUPON": Frequency.ZERO,
            "ANNUAL": Frequency.ANNUAL,
            "SEMI_ANNUAL": Frequency.SEMI_ANNUAL,
            "SEMIANNUAL": Frequency.SEMI_ANNUAL,
            "QUARTERLY": Frequency.QUARTERLY,
            "MONTHLY": Frequency.MONTHLY,
        }
        if norm in aliases:
            return aliases[norm]
    raise ValidationError(
        f"Invalid frequency '{val}' for '{field_name}'. Allowed: ZERO/0, ANNUAL/1, SEMI_ANNUAL/2, QUARTERLY/4, MONTHLY/12.",
        field=field_name,
    )


def parse_instrument(raw: Any, prefix: str = "instrument") -> BondInstrument:
    data = _require_mapping(raw, prefix)
    inst_id = _require_str(data, "instrument_id", prefix)

    if "face_value" not in data:
        raise ValidationError(f"Missing required '{prefix}.face_value'.", field=f"{prefix}.face_value")
    face_value = to_decimal(data["face_value"], f"{prefix}.face_value")
    if face_value <= ZERO:
        raise ValidationError(f"face_value must be > 0; got {face_value}.", field=f"{prefix}.face_value")

    if "coupon_rate" not in data:
        raise ValidationError(f"Missing required '{prefix}.coupon_rate'.", field=f"{prefix}.coupon_rate")
    coupon_rate = to_decimal(data["coupon_rate"], f"{prefix}.coupon_rate")
    if coupon_rate < ZERO or coupon_rate > Decimal("5"):
        raise ValidationError(
            f"coupon_rate must lie in [0, 5.0] (0% to 500%); got {coupon_rate}.",
            field=f"{prefix}.coupon_rate",
        )

    if "frequency" not in data:
        raise ValidationError(f"Missing required '{prefix}.frequency'.", field=f"{prefix}.frequency")
    frequency = _parse_frequency(data["frequency"], f"{prefix}.frequency")
    if frequency == Frequency.ZERO and coupon_rate != ZERO:
        raise ValidationError(
            f"Zero-coupon bond must have coupon_rate = 0; got {coupon_rate}.",
            field=f"{prefix}.coupon_rate",
        )

    issue_date = _parse_date(data.get("issue_date"), f"{prefix}.issue_date")
    dated_date = _parse_optional_date(data, "dated_date", prefix)
    if dated_date is None:
        dated_date = _parse_optional_date(data, "effective_date", prefix) or issue_date
    maturity_date = _parse_date(data.get("maturity_date"), f"{prefix}.maturity_date")

    if "day_count" not in data:
        raise ValidationError(f"Missing required '{prefix}.day_count'.", field=f"{prefix}.day_count")
    day_count = _parse_enum(data["day_count"], DayCountConvention, f"{prefix}.day_count")

    bdc = _parse_enum(
        data.get("business_day_convention", BusinessDayConvention.MODIFIED_FOLLOWING.value),
        BusinessDayConvention,
        f"{prefix}.business_day_convention",
    )

    calendar_id = data.get("calendar_id", "WEEKEND_ONLY")
    if not isinstance(calendar_id, str):
        raise ValidationError(f"Expected string for '{prefix}.calendar_id'.", field=f"{prefix}.calendar_id")

    raw_holidays = data.get("holidays", [])
    if not isinstance(raw_holidays, list):
        raise ValidationError(f"Expected list for '{prefix}.holidays'.", field=f"{prefix}.holidays")
    holidays = frozenset(_parse_date(h, f"{prefix}.holidays[{i}]") for i, h in enumerate(raw_holidays))

    raw_weekends = data.get("weekend_days")
    weekend_days: frozenset[int] | None = None
    if raw_weekends is not None:
        if not isinstance(raw_weekends, list):
            raise ValidationError(f"Expected list of integers 0..6 for '{prefix}.weekend_days'.", field=f"{prefix}.weekend_days")
        weekend_days = frozenset(_parse_int(w, f"{prefix}.weekend_days[{i}]") for i, w in enumerate(raw_weekends))

    calendar = resolve_calendar(calendar_id, extra_holidays=holidays, weekend_days=weekend_days)

    end_of_month = _parse_bool(data.get("end_of_month", False), f"{prefix}.end_of_month")
    stub_convention = _parse_enum(
        data.get("stub_convention", StubConvention.AUTO.value),
        StubConvention,
        f"{prefix}.stub_convention",
    )
    first_coupon_date = _parse_optional_date(data, "first_coupon_date", prefix)
    penultimate_coupon_date = _parse_optional_date(data, "penultimate_coupon_date", prefix)
    adjust_accrual_dates = _parse_bool(data.get("adjust_accrual_dates", False), f"{prefix}.adjust_accrual_dates")
    settlement_days = _parse_int(data.get("settlement_days", 2), f"{prefix}.settlement_days")
    if settlement_days < 0 or settlement_days > 30:
        raise ValidationError(
            f"settlement_days must lie in [0, 30]; got {settlement_days}.",
            field=f"{prefix}.settlement_days",
        )

    redemption_value: Decimal | None = None
    if data.get("redemption_value") is not None:
        redemption_value = to_decimal(data["redemption_value"], f"{prefix}.redemption_value")
        if redemption_value <= ZERO:
            raise ValidationError(
                f"redemption_value must be > 0; got {redemption_value}.",
                field=f"{prefix}.redemption_value",
            )

    currency = str(data.get("currency", "USD")).strip().upper()
    if not currency:
        raise ValidationError(f"Empty currency in '{prefix}.currency'.", field=f"{prefix}.currency")

    return BondInstrument(
        instrument_id=inst_id,
        face_value=face_value,
        coupon_rate=coupon_rate,
        frequency=frequency,
        issue_date=issue_date,
        dated_date=dated_date,
        maturity_date=maturity_date,
        day_count=day_count,
        business_day_convention=bdc,
        calendar=calendar,
        end_of_month=end_of_month,
        stub_convention=stub_convention,
        first_coupon_date=first_coupon_date,
        penultimate_coupon_date=penultimate_coupon_date,
        adjust_accrual_dates=adjust_accrual_dates,
        settlement_days=settlement_days,
        redemption_value=redemption_value,
        currency=currency,
    )


def parse_curve(raw: Any, prefix: str = "market_data.curve") -> YieldCurve:
    data = _require_mapping(raw, prefix)
    curve_id = str(data.get("curve_id", "DEFAULT_CURVE")).strip() or "DEFAULT_CURVE"
    reference_date = _parse_date(data.get("reference_date"), f"{prefix}.reference_date")
    curve_type = _parse_enum(data.get("curve_type"), CurveType, f"{prefix}.curve_type")

    raw_points = data.get("points")
    if not isinstance(raw_points, list):
        raise ValidationError(f"Expected list for '{prefix}.points'.", field=f"{prefix}.points")

    points: list[CurvePoint] = []
    for idx, pt in enumerate(raw_points):
        p_map = _require_mapping(pt, f"{prefix}.points[{idx}]")
        p_date = _parse_optional_date(p_map, "pillar_date", f"{prefix}.points[{idx}]")
        p_tenor = (
            to_decimal(p_map["tenor_years"], f"{prefix}.points[{idx}].tenor_years")
            if p_map.get("tenor_years") is not None
            else None
        )
        if "value" not in p_map:
            raise ValidationError(f"Missing '{prefix}.points[{idx}].value'.", field=f"{prefix}.points[{idx}].value")
        val = to_decimal(p_map["value"], f"{prefix}.points[{idx}].value")
        points.append(CurvePoint(pillar_date=p_date, tenor_years=p_tenor, value=val))

    day_count = _parse_enum(
        data.get("day_count", DayCountConvention.ACT_365_FIXED.value),
        DayCountConvention,
        f"{prefix}.day_count",
    )
    compounding = _parse_enum(
        data.get("compounding", CompoundingConvention.CONTINUOUS.value),
        CompoundingConvention,
        f"{prefix}.compounding",
    )
    comp_freq = _parse_int(data.get("compounding_frequency", 1), f"{prefix}.compounding_frequency")
    interpolation = _parse_enum(
        data.get("interpolation", CurveInterpolation.LOG_LINEAR_DF.value),
        CurveInterpolation,
        f"{prefix}.interpolation",
    )
    extrapolation = _parse_enum(
        data.get("extrapolation", CurveExtrapolation.FLAT_FORWARD.value),
        CurveExtrapolation,
        f"{prefix}.extrapolation",
    )
    allow_negative_rates = _parse_bool(data.get("allow_negative_rates", False), f"{prefix}.allow_negative_rates")
    max_age_days = (
        _parse_int(data["max_age_days"], f"{prefix}.max_age_days")
        if data.get("max_age_days") is not None
        else None
    )

    return YieldCurve(
        curve_id=curve_id,
        reference_date=reference_date,
        curve_type=curve_type,
        points=tuple(points),
        day_count=day_count,
        compounding=compounding,
        compounding_frequency=comp_freq,
        interpolation=interpolation,
        extrapolation=extrapolation,
        allow_negative_rates=allow_negative_rates,
        max_age_days=max_age_days,
    )


def parse_demand_curve(raw: Any, prefix: str = "demand_curve") -> tuple[DemandCurve, bool]:
    data = _require_mapping(raw, prefix)
    model = _parse_enum(data.get("model"), DemandCurveModel, f"{prefix}.model")
    basis = _parse_enum(
        data.get("basis", ElasticityBasis.CLEAN_PRICE.value),
        ElasticityBasis,
        f"{prefix}.basis",
    )
    raw_points = data.get("points", [])
    if not isinstance(raw_points, list):
        raise ValidationError(f"Expected list for '{prefix}.points'.", field=f"{prefix}.points")
    points = tuple(
        DemandPoint(
            price=to_decimal(_require_mapping(p, f"{prefix}.points[{i}]").get("price"), f"{prefix}.points[{i}].price"),
            quantity=to_decimal(_require_mapping(p, f"{prefix}.points[{i}]").get("quantity"), f"{prefix}.points[{i}].quantity"),
        )
        for i, p in enumerate(raw_points)
    )
    scale_param = (
        to_decimal(data["scale_param"], f"{prefix}.scale_param")
        if data.get("scale_param") is not None
        else None
    )
    slope_param = (
        to_decimal(data["slope_param"], f"{prefix}.slope_param")
        if data.get("slope_param") is not None
        else None
    )
    allow_extrap = _parse_bool(data.get("allow_extrapolation", False), f"{prefix}.allow_extrapolation")
    price_is_per_100 = _parse_bool(data.get("price_is_per_100", True), f"{prefix}.price_is_per_100")

    return (
        DemandCurve(
            model=model,
            basis=basis,
            points=points,
            scale_param=scale_param,
            slope_param=slope_param,
            allow_extrapolation=allow_extrap,
        ),
        price_is_per_100,
    )


def parse_valuation_request(raw: Any) -> tuple[ValuationRequest, bool]:
    """Validate and deserialize a single valuation request payload."""
    data = _require_mapping(raw, "request")
    request_id = _require_str(data, "request_id", "request")
    instrument = parse_instrument(data.get("instrument"), "instrument")

    mkt_raw = _require_mapping(data.get("market_data"), "market_data")
    valuation_date = _parse_date(mkt_raw.get("valuation_date"), "market_data.valuation_date")
    settlement_date = _parse_optional_date(mkt_raw, "settlement_date", "market_data")
    curve = parse_curve(mkt_raw["curve"]) if mkt_raw.get("curve") is not None else None
    market_yield = (
        to_decimal(mkt_raw["market_yield"], "market_data.market_yield")
        if mkt_raw.get("market_yield") is not None
        else None
    )
    market_price = (
        to_decimal(mkt_raw["market_price"], "market_data.market_price")
        if mkt_raw.get("market_price") is not None
        else None
    )
    price_quote_conv = _parse_enum(
        mkt_raw.get("price_quote_convention", PriceQuoteConvention.CLEAN.value),
        PriceQuoteConvention,
        "market_data.price_quote_convention",
    )
    price_is_per_100 = _parse_bool(mkt_raw.get("price_is_per_100", True), "market_data.price_is_per_100")

    market_data = MarketData(
        valuation_date=valuation_date,
        settlement_date=settlement_date,
        curve=curve,
        market_yield=market_yield,
        market_price=market_price,
        price_quote_convention=price_quote_conv,
        price_is_per_100=price_is_per_100,
    )

    yield_compounding = _parse_enum(
        data.get("yield_compounding", CompoundingConvention.PERIODIC.value),
        CompoundingConvention,
        "yield_compounding",
    )
    yield_compounding_frequency = (
        _parse_int(data["yield_compounding_frequency"], "yield_compounding_frequency")
        if data.get("yield_compounding_frequency") is not None
        else None
    )
    yield_day_count = (
        _parse_enum(data["yield_day_count"], DayCountConvention, "yield_day_count")
        if data.get("yield_day_count") is not None
        else None
    )
    compute_ytm = _parse_bool(data.get("compute_ytm", True), "compute_ytm")
    compute_risk = _parse_bool(data.get("compute_risk", True), "compute_risk")
    compute_elasticity = _parse_bool(data.get("compute_elasticity", False), "compute_elasticity")
    include_cashflows = _parse_bool(data.get("include_cashflows", True), "include_cashflows")

    demand_curve: DemandCurve | None = None
    demand_per_100 = True
    if data.get("demand_curve") is not None:
        demand_curve, demand_per_100 = parse_demand_curve(data["demand_curve"])

    solver_raw = data.get("solver_config", {})
    if not isinstance(solver_raw, dict):
        raise ValidationError("Expected object for 'solver_config'.", field="solver_config")
    solver_config = SolverConfig(
        min_yield=to_decimal(solver_raw.get("min_yield", "-0.50"), "solver_config.min_yield"),
        max_yield=to_decimal(solver_raw.get("max_yield", "10.0"), "solver_config.max_yield"),
        price_tolerance=to_decimal(solver_raw.get("price_tolerance", "1e-12"), "solver_config.price_tolerance"),
        yield_tolerance=to_decimal(solver_raw.get("yield_tolerance", "1e-12"), "solver_config.yield_tolerance"),
        max_iterations=_parse_int(solver_raw.get("max_iterations", 100), "solver_config.max_iterations"),
        allow_negative_yields=_parse_bool(
            solver_raw.get("allow_negative_yields", True),
            "solver_config.allow_negative_yields",
        ),
    )
    if solver_config.price_tolerance <= ZERO:
        raise ValidationError("solver_config.price_tolerance must be > 0.", field="solver_config.price_tolerance")
    if solver_config.yield_tolerance <= ZERO:
        raise ValidationError("solver_config.yield_tolerance must be > 0.", field="solver_config.yield_tolerance")
    if solver_config.max_iterations < 1 or solver_config.max_iterations > 10000:
        raise ValidationError("solver_config.max_iterations must lie in [1, 10000].", field="solver_config.max_iterations")

    bump_bps = to_decimal(data.get("bump_bps", "1"), "bump_bps")
    if bump_bps <= ZERO:
        raise ValidationError("bump_bps must be > 0.", field="bump_bps")

    return (
        ValuationRequest(
            request_id=request_id,
            instrument=instrument,
            market_data=market_data,
            yield_compounding=yield_compounding,
            yield_compounding_frequency=yield_compounding_frequency,
            yield_day_count=yield_day_count,
            compute_ytm=compute_ytm,
            compute_risk=compute_risk,
            compute_elasticity=compute_elasticity,
            include_cashflows=include_cashflows,
            demand_curve=demand_curve,
            solver_config=solver_config,
            bump_bps=bump_bps,
        ),
        demand_per_100,
    )
