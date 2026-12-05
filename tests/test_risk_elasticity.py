"""Yield-risk (DV01/duration/convexity) and demand-price elasticity tests."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
import unittest

from bond_engine.batch import evaluate_request
from bond_engine.errors import ElasticityInputError
from bond_engine.models import (
    BondInstrument,
    BusinessDayConvention,
    CompoundingConvention,
    DayCountConvention,
    DemandCurve,
    DemandCurveModel,
    DemandPoint,
    ElasticityBasis,
    Frequency,
    MarketData,
    ValuationRequest,
)


def _sample_zero_bond() -> BondInstrument:
    return BondInstrument(
        instrument_id="ZERO_RISK",
        face_value=Decimal("1000"),
        coupon_rate=Decimal("0"),
        frequency=Frequency.ZERO,
        issue_date=date(2026, 1, 1),
        dated_date=date(2026, 1, 1),
        maturity_date=date(2031, 1, 1),
        day_count=DayCountConvention.ACT_365_FIXED,
        business_day_convention=BusinessDayConvention.UNADJUSTED,
    )


class TestRiskAndElasticity(unittest.TestCase):
    def test_zero_coupon_analytical_duration_and_convexity(self) -> None:
        # 5-year zero coupon under continuous compounding:
        #Exact Macaulay Duration == Modified Duration == T (~5.0027 due to 2028 leap day: 1826/365)
        #Exact Convexity == T^2
        inst = _sample_zero_bond()
        req = ValuationRequest(
            request_id="RISK_ZERO",
            instrument=inst,
            market_data=MarketData(
                valuation_date=date(2026, 1, 1),
                settlement_date=date(2026, 1, 1),
                market_yield=Decimal("0.05"),
            ),
            yield_compounding=CompoundingConvention.CONTINUOUS,
        )
        res = evaluate_request(req)
        assert res.risk is not None
        t = Decimal(1826) / Decimal(365)
        self.assertGreater(res.risk.dv01, Decimal("0"))
        self.assertLess(res.risk.price_change_plus_1bp, Decimal("0"))
        self.assertTrue(abs(res.risk.macaulay_duration - t) < Decimal("1e-5"))
        self.assertTrue(abs(res.risk.modified_duration - t) < Decimal("1e-5"))
        self.assertTrue(abs(res.risk.convexity - (t * t)) < Decimal("1e-4"))

    def test_demand_elasticity_schedule_power_and_linear(self) -> None:
        inst = BondInstrument(
            instrument_id="ELAST_BOND",
            face_value=Decimal("1000"),
            coupon_rate=Decimal("0.05"),
            frequency=Frequency.SEMI_ANNUAL,
            issue_date=date(2026, 1, 15),
            dated_date=date(2026, 1, 15),
            maturity_date=date(2031, 1, 15),
            day_count=DayCountConvention.THIRTY_360_US,
            business_day_convention=BusinessDayConvention.UNADJUSTED,
        )
        # Clean price = 100.00 exact
        mkt = MarketData(
            valuation_date=date(2026, 1, 15),
            settlement_date=date(2026, 1, 15),
            market_yield=Decimal("0.05"),
        )

        # 1. Power law Q = 1000 * P^(-2.0) => elasticity == -2.0 exact
        res_pow = evaluate_request(
            ValuationRequest(
                request_id="E_POW",
                instrument=inst,
                market_data=mkt,
                compute_elasticity=True,
                demand_curve=DemandCurve(
                    model=DemandCurveModel.POWER_LAW,
                    basis=ElasticityBasis.CLEAN_PRICE,
                    scale_param=Decimal("100000"),
                    slope_param=Decimal("-2.0"),
                ),
            )
        )
        assert res_pow.demand_elasticity is not None
        self.assertEqual(res_pow.demand_elasticity.point_elasticity, Decimal("-2.0"))
        self.assertEqual(res_pow.demand_elasticity.classification, "ELASTIC")

        # 2. Linear Q = 300 - 1.5 * P at P = 100 => Q = 150, eps = -(1.5*100)/150 = -1.0 (UNIT_ELASTIC)
        res_lin = evaluate_request(
            ValuationRequest(
                request_id="E_LIN",
                instrument=inst,
                market_data=mkt,
                compute_elasticity=True,
                demand_curve=DemandCurve(
                    model=DemandCurveModel.LINEAR,
                    basis=ElasticityBasis.CLEAN_PRICE,
                    scale_param=Decimal("300"),
                    slope_param=Decimal("1.5"),
                ),
            )
        )
        assert res_lin.demand_elasticity is not None
        self.assertEqual(res_lin.demand_elasticity.quantity_demanded, Decimal("150"))
        self.assertEqual(res_lin.demand_elasticity.point_elasticity, Decimal("-1"))
        self.assertEqual(res_lin.demand_elasticity.classification, "UNIT_ELASTIC")

        # 3. Schedule log-linear between (90, 1200) and (110, 1000)
        res_sched = evaluate_request(
            ValuationRequest(
                request_id="E_SCHED",
                instrument=inst,
                market_data=mkt,
                compute_elasticity=True,
                demand_curve=DemandCurve(
                    model=DemandCurveModel.SCHEDULE_LOG_LINEAR,
                    basis=ElasticityBasis.CLEAN_PRICE,
                    points=(
                        DemandPoint(Decimal("90"), Decimal("1200")),
                        DemandPoint(Decimal("110"), Decimal("1000")),
                    ),
                ),
            )
        )
        assert res_sched.demand_elasticity is not None
        self.assertLess(res_sched.demand_elasticity.point_elasticity, Decimal("0"))
        self.assertEqual(res_sched.demand_elasticity.classification, "INELASTIC")

    def test_demand_elasticity_rejections(self) -> None:
        inst = _sample_zero_bond()
        mkt = MarketData(
            valuation_date=date(2026, 1, 1),
            settlement_date=date(2026, 1, 1),
            market_yield=Decimal("0.05"),
        )
        # Missing demand curve when compute_elasticity=True
        with self.assertRaises(ElasticityInputError):
            evaluate_request(
                ValuationRequest(request_id="E_MISS", instrument=inst, market_data=mkt, compute_elasticity=True)
            )
        # Upward-sloping (invalid) demand schedule
        with self.assertRaises(ElasticityInputError):
            evaluate_request(
                ValuationRequest(
                    request_id="E_UP",
                    instrument=inst,
                    market_data=mkt,
                    compute_elasticity=True,
                    demand_curve=DemandCurve(
                        model=DemandCurveModel.SCHEDULE_LINEAR,
                        points=(
                            DemandPoint(Decimal("70"), Decimal("100")),
                            DemandPoint(Decimal("90"), Decimal("200")),
                        ),
                    ),
                )
            )
        # Out-of-range without extrapolation
        with self.assertRaises(ElasticityInputError):
            evaluate_request(
                ValuationRequest(
                    request_id="E_OOR",
                    instrument=inst,
                    market_data=mkt,
                    compute_elasticity=True,
                    demand_curve=DemandCurve(
                        model=DemandCurveModel.SCHEDULE_LINEAR,
                        points=(
                            DemandPoint(Decimal("95"), Decimal("200")),
                            DemandPoint(Decimal("105"), Decimal("100")),
                        ),
                        allow_extrapolation=False,
                    ),
                )
            )


if __name__ == "__main__":
    unittest.main()
