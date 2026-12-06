"""Adversarial, extreme, and out-of-sample stress tests."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
import unittest

from bond_engine.batch import evaluate_raw_request, evaluate_request
from bond_engine.calendar import adjust_business_day, resolve_calendar
from bond_engine.errors import (
    ConvergenceError,
    MarketDataError,
    ScheduleError,
    ValidationError,
)
from bond_engine.models import (
    BondInstrument,
    BusinessDayConvention,
    CurveExtrapolation,
    CurvePoint,
    CurveType,
    DayCountConvention,
    Frequency,
    MarketData,
    PriceQuoteConvention,
    SolverConfig,
    ValuationRequest,
    YieldCurve,
)


class TestAdversarialCases(unittest.TestCase):
    def test_negative_yield_supported_and_configurable(self) -> None:
        inst = BondInstrument(
            instrument_id="NEG_YIELD_BOND",
            face_value=Decimal("1000"),
            coupon_rate=Decimal("0.01"),
            frequency=Frequency.ANNUAL,
            issue_date=date(2026, 1, 15),
            dated_date=date(2026, 1, 15),
            maturity_date=date(2029, 1, 15),
            day_count=DayCountConvention.ACT_365_FIXED,
            business_day_convention=BusinessDayConvention.UNADJUSTED,
        )
        # Price above sum of all coupons + face (1030) => negative YTM
        req = ValuationRequest(
            request_id="NEG_Y",
            instrument=inst,
            market_data=MarketData(
                valuation_date=date(2026, 1, 15),
                settlement_date=date(2026, 1, 15),
                market_price=Decimal("108.50"),
                price_quote_convention=PriceQuoteConvention.CLEAN,
                price_is_per_100=True,
            ),
            solver_config=SolverConfig(allow_negative_yields=True),
        )
        res = evaluate_request(req)
        self.assertLess(res.yield_to_maturity, Decimal("0"))

        # Disallowing negative yields rejects same input cleanly with ConvergenceError
        req_no_neg = ValuationRequest(
            request_id="NO_NEG_Y",
            instrument=inst,
            market_data=req.market_data,
            solver_config=SolverConfig(allow_negative_yields=False),
        )
        with self.assertRaises(ConvergenceError):
            evaluate_request(req_no_neg)

    def test_extreme_100_year_monthly_and_high_coupon(self) -> None:
        inst = BondInstrument(
            instrument_id="CENTURY_BOND",
            face_value=Decimal("1000000"),
            coupon_rate=Decimal("4.50"),  # 450% extreme valid coupon
            frequency=Frequency.MONTHLY,
            issue_date=date(2026, 1, 15),
            dated_date=date(2026, 1, 15),
            maturity_date=date(2126, 1, 15),  # 1200 monthly periods
            day_count=DayCountConvention.THIRTY_E_360,
            business_day_convention=BusinessDayConvention.MODIFIED_FOLLOWING,
        )
        res = evaluate_request(
            ValuationRequest(
                request_id="CENT_1",
                instrument=inst,
                market_data=MarketData(
                    valuation_date=date(2026, 2, 1),
                    settlement_date=date(2026, 2, 2),
                    market_yield=Decimal("3.75"),
                ),
                include_cashflows=True,
            )
        )
        self.assertEqual(len(res.cashflows or ()), 1200)
        self.assertGreater(res.dirty_price, Decimal("0"))

    def test_non_convergent_yield_bounds_and_max_iterations(self) -> None:
        inst = BondInstrument(
            instrument_id="NON_CONV",
            face_value=Decimal("1000"),
            coupon_rate=Decimal("0.05"),
            frequency=Frequency.ANNUAL,
            issue_date=date(2026, 1, 15),
            dated_date=date(2026, 1, 15),
            maturity_date=date(2031, 1, 15),
            day_count=DayCountConvention.ACT_365_FIXED,
        )
        # Absurdly high price exceeding min_yield=-0.50 PV bracket
        with self.assertRaises(ConvergenceError):
            evaluate_request(
                ValuationRequest(
                    request_id="NC_HIGH",
                    instrument=inst,
                    market_data=MarketData(
                        valuation_date=date(2026, 1, 15),
                        settlement_date=date(2026, 1, 15),
                        market_price=Decimal("50000"),
                    ),
                )
            )
        # Too-tight max_iterations=1 fails deterministically
        with self.assertRaises(ConvergenceError):
            evaluate_request(
                ValuationRequest(
                    request_id="NC_ITER",
                    instrument=inst,
                    market_data=MarketData(
                        valuation_date=date(2026, 1, 15),
                        settlement_date=date(2026, 1, 15),
                        market_price=Decimal("92.5"),
                    ),
                    solver_config=SolverConfig(max_iterations=1),
                )
            )

    def test_market_data_arbitrage_staleness_and_extrapolation_rejections(self) -> None:
        inst = BondInstrument(
            instrument_id="MKT_VAL",
            face_value=Decimal("1000"),
            coupon_rate=Decimal("0.05"),
            frequency=Frequency.ANNUAL,
            issue_date=date(2026, 1, 15),
            dated_date=date(2026, 1, 15),
            maturity_date=date(2031, 1, 15),
            day_count=DayCountConvention.ACT_365_FIXED,
        )
        # Stale curve
        stale_curve = YieldCurve(
            curve_id="STALE",
            reference_date=date(2026, 1, 1),
            curve_type=CurveType.ZERO_RATES,
            points=(CurvePoint(None, Decimal("1"), Decimal("0.05")),),
            max_age_days=5,
        )
        with self.assertRaises(MarketDataError):
            evaluate_request(
                ValuationRequest(
                    request_id="STALE_REQ",
                    instrument=inst,
                    market_data=MarketData(valuation_date=date(2026, 1, 15), curve=stale_curve),
                )
            )

        # Extrapolation REJECT when bond extends past curve max tenor
        short_curve = YieldCurve(
            curve_id="SHORT",
            reference_date=date(2026, 1, 15),
            curve_type=CurveType.ZERO_RATES,
            points=(CurvePoint(None, Decimal("2"), Decimal("0.05")),),
            extrapolation=CurveExtrapolation.REJECT,
        )
        with self.assertRaises(MarketDataError):
            evaluate_request(
                ValuationRequest(
                    request_id="EXTRAP_REQ",
                    instrument=inst,
                    market_data=MarketData(valuation_date=date(2026, 1, 15), curve=short_curve),
                )
            )

        # Ambiguous market_yield + market_price together
        with self.assertRaises(MarketDataError):
            evaluate_request(
                ValuationRequest(
                    request_id="AMBIG",
                    instrument=inst,
                    market_data=MarketData(
                        valuation_date=date(2026, 1, 15),
                        market_yield=Decimal("0.05"),
                        market_price=Decimal("100"),
                    ),
                )
            )

    def test_calendar_stress_long_holiday_block_across_year_end(self) -> None:
        # 10 consecutive holidays Dec 29 .. Jan 7 around New Year
        holidays = frozenset(date(2025, 12, 29) + timedelta(days=i) for i in range(10))
        cal = resolve_calendar("CUSTOM", extra_holidays=holidays)
        # Dec 31 Modified Following should wrap back to Dec 26 (Friday before Dec 27-28 weekend + Dec 29-Jan 7 block)
        adj = adjust_business_day(date(2025, 12, 31), BusinessDayConvention.MODIFIED_FOLLOWING, cal)
        self.assertEqual(adj, date(2025, 12, 26))

    def test_python_float_and_nan_json_rejected(self) -> None:
        # Passing Python float directly in raw dict must produce deterministic VALIDATION_ERROR
        res_float = evaluate_raw_request(
            {
                "request_id": "FLOAT_TRAP",
                "instrument": {
                    "instrument_id": "X",
                    "face_value": 1000.0,  # raw Python float!
                    "coupon_rate": "0.05",
                    "frequency": "ANNUAL",
                    "issue_date": "2026-01-15",
                    "maturity_date": "2028-01-15",
                    "day_count": "ACT_365_FIXED",
                },
                "market_data": {"valuation_date": "2026-01-15", "market_yield": "0.05"},
            }
        )
        self.assertEqual(res_float.status, "ERROR")
        self.assertEqual(res_float.error["code"], "VALIDATION_ERROR")

        # NaN in JSON string
        from bond_engine.validation import loads_decimal_json

        with self.assertRaises(ValidationError):
            loads_decimal_json('{"x": NaN}')

        # Conflicting zero-coupon nonzero rate
        res_zc = evaluate_raw_request(
            {
                "request_id": "ZC_NONZERO",
                "instrument": {
                    "instrument_id": "X",
                    "face_value": "1000",
                    "coupon_rate": "0.05",
                    "frequency": "ZERO",
                    "issue_date": "2026-01-15",
                    "maturity_date": "2028-01-15",
                    "day_count": "ACT_365_FIXED",
                },
                "market_data": {"valuation_date": "2026-01-15", "market_yield": "0.05"},
            }
        )
        self.assertEqual(res_zc.status, "ERROR")
        self.assertEqual(res_zc.error["code"], "VALIDATION_ERROR")

        # Invalid solver tolerances / max_iterations / bump_bps rejected at validation boundary
        for bad_solver in (
            {"max_iterations": 0},
            {"price_tolerance": "0"},
            {"yield_tolerance": "-1e-8"},
        ):
            res_bad_s = evaluate_raw_request(
                {
                    "request_id": "BAD_SOLVER",
                    "instrument": {
                        "instrument_id": "X",
                        "face_value": "1000",
                        "coupon_rate": "0.05",
                        "frequency": "ANNUAL",
                        "issue_date": "2026-01-15",
                        "maturity_date": "2028-01-15",
                        "day_count": "ACT_365_FIXED",
                    },
                    "market_data": {"valuation_date": "2026-01-15", "market_yield": "0.05"},
                    "solver_config": bad_solver,
                }
            )
            self.assertEqual(res_bad_s.status, "ERROR")
            self.assertEqual(res_bad_s.error["code"], "VALIDATION_ERROR")

    def test_near_singularity_negative_yield_risk_and_simple_compounding(self) -> None:
        from bond_engine.models import CompoundingConvention

        inst = BondInstrument(
            instrument_id="NEAR_FLOOR",
            face_value=Decimal("1000"),
            coupon_rate=Decimal("0"),
            frequency=Frequency.ZERO,
            issue_date=date(2026, 1, 15),
            dated_date=date(2026, 1, 15),
            maturity_date=date(2027, 1, 15),
            day_count=DayCountConvention.ACT_365_FIXED,
            business_day_convention=BusinessDayConvention.UNADJUSTED,
        )
        # Annual yield -0.99995 is within 0.5 bps of -1.0 singularity; central bump shrinks safely
        res_floor = evaluate_request(
            ValuationRequest(
                request_id="FLOOR_RISK",
                instrument=inst,
                market_data=MarketData(
                    valuation_date=date(2026, 1, 15),
                    settlement_date=date(2026, 1, 15),
                    market_yield=Decimal("-0.99995"),
                ),
                yield_compounding=CompoundingConvention.ANNUAL,
            )
        )
        assert res_floor.risk is not None
        self.assertGreater(res_floor.risk.dv01, Decimal("0"))
        self.assertGreater(res_floor.risk.convexity, Decimal("0"))

        # SIMPLE compounding pricing + YTM round-trip + Macaulay duration
        res_simple = evaluate_request(
            ValuationRequest(
                request_id="SIMPLE_RT",
                instrument=inst,
                market_data=MarketData(
                    valuation_date=date(2026, 1, 15),
                    settlement_date=date(2026, 1, 15),
                    market_yield=Decimal("0.0625"),
                ),
                yield_compounding=CompoundingConvention.SIMPLE,
            )
        )
        assert res_simple.risk is not None
        self.assertEqual(res_simple.risk.macaulay_duration, Decimal("1.0000000000"))
        solved = evaluate_request(
            ValuationRequest(
                request_id="SIMPLE_SOLVE",
                instrument=inst,
                market_data=MarketData(
                    valuation_date=date(2026, 1, 15),
                    settlement_date=date(2026, 1, 15),
                    market_price=res_simple.clean_price_per_100,
                ),
                yield_compounding=CompoundingConvention.SIMPLE,
            )
        )
        self.assertTrue(abs(solved.yield_to_maturity - Decimal("0.0625")) <= Decimal("1e-9"))


if __name__ == "__main__":
    unittest.main()
