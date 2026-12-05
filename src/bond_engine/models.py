"""Typed immutable domain models, conventions, and decimal precision helpers."""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import date
from decimal import Context, Decimal, InvalidOperation, ROUND_HALF_UP, localcontext
from enum import Enum
from typing import Any, Iterator

from bond_engine.errors import ValidationError

INTERNAL_PRECISION = 50
DEFAULT_ROUNDING = ROUND_HALF_UP

PRICE_SCALE = Decimal("0.00000001")      # 8 decimal places for money/prices/accrued/DV01
RATE_SCALE = Decimal("0.0000000001")     # 10 decimal places for yields/DF/DCF/duration/convexity/elasticity
QUANTITY_SCALE = Decimal("0.000001")     # 6 decimal places for demand quantity

ZERO = Decimal("0")
ONE = Decimal("1")
HUNDRED = Decimal("100")
BASIS_POINT = Decimal("0.0001")


@contextmanager
def decimal_ctx(prec: int = INTERNAL_PRECISION) -> Iterator[Context]:
    """Run arithmetic inside an isolated high-precision decimal context."""
    with localcontext() as ctx:
        ctx.prec = prec
        ctx.rounding = DEFAULT_ROUNDING
        yield ctx


def to_decimal(value: Any, field_name: str) -> Decimal:
    """Convert int/str/Decimal to finite Decimal, explicitly rejecting binary floats and NaN/Inf."""
    if isinstance(value, bool):
        raise ValidationError(f"Boolean is not a valid decimal for '{field_name}'.", field=field_name)
    if isinstance(value, float):
        raise ValidationError(
            f"Binary float is prohibited for '{field_name}'; supply a string or Decimal.",
            field=field_name,
        )
    if isinstance(value, Decimal):
        dec = value
    elif isinstance(value, (int, str)):
        if isinstance(value, str) and not value.strip():
            raise ValidationError(f"Empty string is not a valid decimal for '{field_name}'.", field=field_name)
        try:
            dec = Decimal(value)
        except InvalidOperation as exc:
            raise ValidationError(
                f"Invalid decimal literal '{value}' for '{field_name}'.", field=field_name
            ) from exc
    else:
        raise ValidationError(
            f"Unsupported type '{type(value).__name__}' for '{field_name}'.", field=field_name
        )

    if not dec.is_finite():
        raise ValidationError(f"Non-finite decimal '{value}' is not allowed for '{field_name}'.", field=field_name)
    return dec


def normalize_zero(value: Decimal) -> Decimal:
    """Normalize signed negative zero (-0.000...) to positive zero while preserving scale."""
    return -value if value == ZERO and value.is_signed() else value


def quantize_decimal(value: Decimal, scale: Decimal, rounding: str = DEFAULT_ROUNDING) -> Decimal:
    """Round a Decimal explicitly to the target domain scale and normalize signed zero."""
    q = value.quantize(scale, rounding=rounding)
    return normalize_zero(q)


def format_price(value: Decimal) -> str:
    return format(quantize_decimal(value, PRICE_SCALE), "f")


def format_rate(value: Decimal) -> str:
    return format(quantize_decimal(value, RATE_SCALE), "f")


def format_quantity(value: Decimal) -> str:
    return format(quantize_decimal(value, QUANTITY_SCALE), "f")


class DayCountConvention(str, Enum):
    ACT_ACT_ISDA = "ACT_ACT_ISDA"
    ACT_365_FIXED = "ACT_365_FIXED"
    ACT_360 = "ACT_360"
    THIRTY_360_US = "30_360_US"
    THIRTY_E_360 = "30E_360"


class BusinessDayConvention(str, Enum):
    UNADJUSTED = "UNADJUSTED"
    FOLLOWING = "FOLLOWING"
    MODIFIED_FOLLOWING = "MODIFIED_FOLLOWING"
    PRECEDING = "PRECEDING"
    MODIFIED_PRECEDING = "MODIFIED_PRECEDING"


class Frequency(int, Enum):
    ZERO = 0
    ANNUAL = 1
    SEMI_ANNUAL = 2
    QUARTERLY = 4
    MONTHLY = 12


class StubConvention(str, Enum):
    AUTO = "AUTO"
    SHORT_FRONT = "SHORT_FRONT"
    LONG_FRONT = "LONG_FRONT"
    SHORT_BACK = "SHORT_BACK"
    LONG_BACK = "LONG_BACK"


class CompoundingConvention(str, Enum):
    PERIODIC = "PERIODIC"
    ANNUAL = "ANNUAL"
    CONTINUOUS = "CONTINUOUS"
    SIMPLE = "SIMPLE"


class PriceQuoteConvention(str, Enum):
    CLEAN = "CLEAN"
    DIRTY = "DIRTY"


class CurveType(str, Enum):
    DISCOUNT_FACTORS = "DISCOUNT_FACTORS"
    ZERO_RATES = "ZERO_RATES"


class CurveInterpolation(str, Enum):
    LOG_LINEAR_DF = "LOG_LINEAR_DF"
    LINEAR_ZERO = "LINEAR_ZERO"


class CurveExtrapolation(str, Enum):
    FLAT_FORWARD = "FLAT_FORWARD"
    FLAT_ZERO = "FLAT_ZERO"
    REJECT = "REJECT"


class DemandCurveModel(str, Enum):
    SCHEDULE_LOG_LINEAR = "SCHEDULE_LOG_LINEAR"
    SCHEDULE_LINEAR = "SCHEDULE_LINEAR"
    POWER_LAW = "POWER_LAW"
    LINEAR = "LINEAR"


class ElasticityBasis(str, Enum):
    CLEAN_PRICE = "CLEAN_PRICE"
    DIRTY_PRICE = "DIRTY_PRICE"


@dataclass(frozen=True, slots=True)
class CalendarSpec:
    """Extensible holiday calendar definition."""

    calendar_id: str = "WEEKEND_ONLY"
    weekend_days: frozenset[int] = field(default_factory=lambda: frozenset({5, 6}))  # Sat=5, Sun=6
    holidays: frozenset[date] = field(default_factory=frozenset)


@dataclass(frozen=True, slots=True)
class BondInstrument:
    """Immutable fixed-rate or zero-coupon bond term sheet."""

    instrument_id: str
    face_value: Decimal
    coupon_rate: Decimal
    frequency: Frequency
    issue_date: date
    dated_date: date
    maturity_date: date
    day_count: DayCountConvention
    business_day_convention: BusinessDayConvention = BusinessDayConvention.MODIFIED_FOLLOWING
    calendar: CalendarSpec = field(default_factory=CalendarSpec)
    end_of_month: bool = False
    stub_convention: StubConvention = StubConvention.AUTO
    first_coupon_date: date | None = None
    penultimate_coupon_date: date | None = None
    adjust_accrual_dates: bool = False
    settlement_days: int = 2
    redemption_value: Decimal | None = None
    currency: str = "USD"

    @property
    def effective_redemption(self) -> Decimal:
        return self.face_value if self.redemption_value is None else self.redemption_value


@dataclass(frozen=True, slots=True)
class CouponPeriod:
    """Single accrual and payment period in a bond schedule."""

    period_index: int
    accrual_start: date
    accrual_end: date
    unadjusted_payment_date: date
    payment_date: date
    is_stub: bool


@dataclass(frozen=True, slots=True)
class CashFlow:
    """Deterministic cash flow record."""

    period_index: int
    accrual_start: date
    accrual_end: date
    payment_date: date
    day_count_fraction: Decimal
    coupon_amount: Decimal
    principal_amount: Decimal
    total_amount: Decimal
    is_stub: bool

    def to_dict(self) -> dict[str, Any]:
        return {
            "period_index": self.period_index,
            "accrual_start": self.accrual_start.isoformat(),
            "accrual_end": self.accrual_end.isoformat(),
            "payment_date": self.payment_date.isoformat(),
            "day_count_fraction": format_rate(self.day_count_fraction),
            "coupon_amount": format_price(self.coupon_amount),
            "principal_amount": format_price(self.principal_amount),
            "total_amount": format_price(self.total_amount),
            "is_stub": self.is_stub,
        }


@dataclass(frozen=True, slots=True)
class CurvePoint:
    """Single curve pillar specified by date or tenor in years."""

    pillar_date: date | None
    tenor_years: Decimal | None
    value: Decimal


@dataclass(frozen=True, slots=True)
class YieldCurve:
    """Discount or zero-rate curve with explicit interpolation and compounding assumptions."""

    curve_id: str
    reference_date: date
    curve_type: CurveType
    points: tuple[CurvePoint, ...]
    day_count: DayCountConvention = DayCountConvention.ACT_365_FIXED
    compounding: CompoundingConvention = CompoundingConvention.CONTINUOUS
    compounding_frequency: int = 1
    interpolation: CurveInterpolation = CurveInterpolation.LOG_LINEAR_DF
    extrapolation: CurveExtrapolation = CurveExtrapolation.FLAT_FORWARD
    allow_negative_rates: bool = False
    max_age_days: int | None = None


@dataclass(frozen=True, slots=True)
class DemandPoint:
    """Observed (price, quantity_demanded) point on an investor demand schedule."""

    price: Decimal
    quantity: Decimal


@dataclass(frozen=True, slots=True)
class DemandCurve:
    """Explicit demand-price specification for elasticity computation."""

    model: DemandCurveModel
    basis: ElasticityBasis = ElasticityBasis.CLEAN_PRICE
    points: tuple[DemandPoint, ...] = ()
    scale_param: Decimal | None = None      # A in Q = A * P^epsilon, or intercept 'a' in Q = a - b * P
    slope_param: Decimal | None = None      # epsilon in POWER_LAW, or slope 'b' >= 0 in LINEAR
    allow_extrapolation: bool = False


@dataclass(frozen=True, slots=True)
class MarketData:
    """Market snapshot for bond valuation."""

    valuation_date: date
    settlement_date: date | None = None
    curve: YieldCurve | None = None
    market_yield: Decimal | None = None
    market_price: Decimal | None = None
    price_quote_convention: PriceQuoteConvention = PriceQuoteConvention.CLEAN
    price_is_per_100: bool = True


@dataclass(frozen=True, slots=True)
class SolverConfig:
    """Bounded YTM solver configuration."""

    min_yield: Decimal = Decimal("-0.50")
    max_yield: Decimal = Decimal("10.0")
    price_tolerance: Decimal = Decimal("1e-12")
    yield_tolerance: Decimal = Decimal("1e-12")
    max_iterations: int = 100
    allow_negative_yields: bool = True


@dataclass(frozen=True, slots=True)
class ValuationRequest:
    """Complete request to value a single bond instrument."""

    request_id: str
    instrument: BondInstrument
    market_data: MarketData
    yield_compounding: CompoundingConvention = CompoundingConvention.PERIODIC
    yield_compounding_frequency: int | None = None
    yield_day_count: DayCountConvention | None = None
    compute_ytm: bool = True
    compute_risk: bool = True
    compute_elasticity: bool = False
    include_cashflows: bool = True
    demand_curve: DemandCurve | None = None
    solver_config: SolverConfig = field(default_factory=SolverConfig)
    bump_bps: Decimal = Decimal("1")


@dataclass(frozen=True, slots=True)
class RiskMetrics:
    """Yield sensitivity and convexity metrics (explicitly distinct from demand elasticity)."""

    dv01: Decimal
    dv01_per_100: Decimal
    price_change_plus_1bp: Decimal
    macaulay_duration: Decimal | None
    modified_duration: Decimal
    convexity: Decimal
    bump_bps: Decimal

    def to_dict(self) -> dict[str, Any]:
        return {
            "dv01": format_price(self.dv01),
            "dv01_per_100": format_price(self.dv01_per_100),
            "price_change_plus_1bp": format_price(self.price_change_plus_1bp),
            "macaulay_duration": None if self.macaulay_duration is None else format_rate(self.macaulay_duration),
            "modified_duration": format_rate(self.modified_duration),
            "convexity": format_rate(self.convexity),
            "bump_bps": format_rate(self.bump_bps),
        }


@dataclass(frozen=True, slots=True)
class DemandElasticityResult:
    """Explicit price elasticity of demand computed from a supplied demand curve."""

    model: DemandCurveModel
    basis: ElasticityBasis
    reference_price: Decimal
    quantity_demanded: Decimal
    point_elasticity: Decimal
    classification: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "model": self.model.value,
            "basis": self.basis.value,
            "reference_price": format_price(self.reference_price),
            "quantity_demanded": format_quantity(self.quantity_demanded),
            "point_elasticity": format_rate(self.point_elasticity),
            "classification": self.classification,
        }


@dataclass(frozen=True, slots=True)
class ValuationResult:
    """Deterministic output for a single valuation request."""

    request_id: str
    status: str
    instrument_id: str | None = None
    currency: str | None = None
    valuation_date: date | None = None
    settlement_date: date | None = None
    dirty_price: Decimal | None = None
    clean_price: Decimal | None = None
    accrued_interest: Decimal | None = None
    dirty_price_per_100: Decimal | None = None
    clean_price_per_100: Decimal | None = None
    accrued_interest_per_100: Decimal | None = None
    yield_to_maturity: Decimal | None = None
    ytm_iterations: int | None = None
    risk: RiskMetrics | None = None
    demand_elasticity: DemandElasticityResult | None = None
    cashflows: tuple[CashFlow, ...] | None = None
    error: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        if self.status != "OK":
            return {
                "request_id": self.request_id,
                "status": "ERROR",
                "error": self.error,
            }

        payload: dict[str, Any] = {
            "request_id": self.request_id,
            "status": "OK",
            "instrument_id": self.instrument_id,
            "currency": self.currency,
            "valuation_date": self.valuation_date.isoformat() if self.valuation_date else None,
            "settlement_date": self.settlement_date.isoformat() if self.settlement_date else None,
            "dirty_price": format_price(self.dirty_price) if self.dirty_price is not None else None,
            "clean_price": format_price(self.clean_price) if self.clean_price is not None else None,
            "accrued_interest": format_price(self.accrued_interest) if self.accrued_interest is not None else None,
            "dirty_price_per_100": format_price(self.dirty_price_per_100) if self.dirty_price_per_100 is not None else None,
            "clean_price_per_100": format_price(self.clean_price_per_100) if self.clean_price_per_100 is not None else None,
            "accrued_interest_per_100": format_price(self.accrued_interest_per_100) if self.accrued_interest_per_100 is not None else None,
            "yield_to_maturity": format_rate(self.yield_to_maturity) if self.yield_to_maturity is not None else None,
            "ytm_iterations": self.ytm_iterations,
            "risk": self.risk.to_dict() if self.risk is not None else None,
            "demand_elasticity": self.demand_elasticity.to_dict() if self.demand_elasticity is not None else None,
        }
        if self.cashflows is not None:
            payload["cashflows"] = [cf.to_dict() for cf in self.cashflows]
        return payload
