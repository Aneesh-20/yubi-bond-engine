"""Independently derived golden pricing, accrued, settlement-boundary, and YTM round-trip tests."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
import unittest

from bond_engine.batch import evaluate_request
from bond_engine.errors import ConvergenceError, MarketDataError
from bond_engine.models import (
    BondInstrument,
    BusinessDayConvention,
    CompoundingConvention,
    CurvePoint,
    CurveType,
    DayCountConvention,
    Frequency,
    MarketData,
    PriceQuoteConvention,
    ValuationRequest,
    YieldCurve,
    decimal_ctx,
)


class TestPricingGolden(unittest.TestCase):
    def test_golden_par_coupon_bond_unadjusted(self) -> None:
        """
        Golden derivation:
        Face = 1000, Coupon = 6% semi-annual, 30/360 US, UNADJUSTED, 2 years (4 periods of 0.5).
        Settlement on dated_date 2026-01-15 -> accrued = 0, cashflows = [30, 30, 30, 1030].
        At y = 6% semi-annual: PV = sum_{k=1..3} 30 / 1.03^k + 1030 / 1.03^4 == 1000.00000000 exactly!
        """
        inst = BondInstrument(
            instrument_id="GOLDEN_PAR",
            face_value=Decimal("1000"),
            coupon_rate=Decimal("0.06"),
            frequency=Frequency.SEMI_ANNUAL,
            issue_date=date(2026, 1, 15),
            dated_date=date(2026, 1, 15),
            maturity_date=date(2028, 1, 15),
            day_count=DayCountConvention.THIRTY_360_US,
            business_day_convention=BusinessDayConvention.UNADJUSTED,
            settlement_days=0,
        )
        req = ValuationRequest(
            request_id="G1",
            instrument=inst,
            market_data=MarketData(
                valuation_date=date(2026, 1, 15),
                settlement_date=date(2026, 1, 15),
                market_yield=Decimal("0.06"),
            ),
        )
        res = evaluate_request(req)
        self.assertEqual(res.accrued_interest, Decimal("0.00000000"))
        self.assertEqual(res.dirty_price, Decimal("1000.00000000"))
        self.assertEqual(res.clean_price, Decimal("1000.00000000"))

    def test_golden_zero_coupon_exact_formula(self) -> None:
        """
        Golden derivation:
        Zero-coupon bond, Face = 1000, 2026-01-01 -> 2028-01-01 (730 days, ACT/365F => t = 2.0 exact).
        Semi-annual yield y = 0.08 => DF = (1 + 0.04)^(-4) = 1 / 1.04^4.
        Dirty = Clean = 1000 / 1.04^4 = 854.80419102...
        """
        inst = BondInstrument(
            instrument_id="GOLDEN_ZERO",
            face_value=Decimal("1000"),
            coupon_rate=Decimal("0"),
            frequency=Frequency.ZERO,
            issue_date=date(2026, 1, 1),
            dated_date=date(2026, 1, 1),
            maturity_date=date(2028, 1, 1),
            day_count=DayCountConvention.ACT_365_FIXED,
            business_day_convention=BusinessDayConvention.UNADJUSTED,
        )
        req = ValuationRequest(
            request_id="G2",
            instrument=inst,
            market_data=MarketData(
                valuation_date=date(2026, 1, 1),
                settlement_date=date(2026, 1, 1),
                market_yield=Decimal("0.08"),
            ),
            yield_compounding=CompoundingConvention.PERIODIC,
            yield_compounding_frequency=2,
        )
        res = evaluate_request(req)
        with decimal_ctx():
            expected = (Decimal("1000") / (Decimal("1.04") ** 4)).quantize(Decimal("0.00000001"))
        self.assertEqual(res.dirty_price, expected)
        self.assertEqual(res.clean_price, expected)
        self.assertEqual(res.accrued_interest, Decimal("0.00000000"))

    def test_golden_mid_period_accrued_and_clean_dirty_identity(self) -> None:
        """
        Golden derivation:
        Annual 8% coupon, 30/360 US, Face = 1000, 2026-01-15 -> 2027-01-15.
        Settlement on 2026-04-15: 3 months = 90/360 = 0.25 years elapsed, 270/360 = 0.75 remaining.
        Accrued = 1000 * 0.08 * 0.25 = 20.00000000.
        At annual yield y = 0.10: Dirty = 1080 / (1.10 ** 0.75).
        Clean = Dirty - 20.
        """
        inst = BondInstrument(
            instrument_id="GOLDEN_MID",
            face_value=Decimal("1000"),
            coupon_rate=Decimal("0.08"),
            frequency=Frequency.ANNUAL,
            issue_date=date(2026, 1, 15),
            dated_date=date(2026, 1, 15),
            maturity_date=date(2027, 1, 15),
            day_count=DayCountConvention.THIRTY_360_US,
            business_day_convention=BusinessDayConvention.UNADJUSTED,
        )
        req = ValuationRequest(
            request_id="G3",
            instrument=inst,
            market_data=MarketData(
                valuation_date=date(2026, 4, 15),
                settlement_date=date(2026, 4, 15),
                market_yield=Decimal("0.10"),
            ),
            yield_compounding=CompoundingConvention.ANNUAL,
        )
        res = evaluate_request(req)
        with decimal_ctx():
            expected_dirty = (Decimal("1080") / (Decimal("1.10") ** Decimal("0.75"))).quantize(Decimal("0.00000001"))
            expected_accrued = Decimal("20.00000000")
            expected_clean = expected_dirty - expected_accrued
        self.assertEqual(res.accrued_interest, expected_accrued)
        self.assertEqual(res.dirty_price, expected_dirty)
        self.assertEqual(res.clean_price, expected_clean)

    def test_curve_forward_discounting_settlement_after_valuation(self) -> None:
        """
        Verify settlement_date > valuation_date uses DF(t_cf) / DF(t_settle).
        With flat continuous zero rate r = 0.05, DF(t_cf)/DF(t_settle) == exp(-0.05 * (t_cf - t_settle)).
        """
        inst = BondInstrument(
            instrument_id="CURVE_FWD",
            face_value=Decimal("1000"),
            coupon_rate=Decimal("0"),
            frequency=Frequency.ZERO,
            issue_date=date(2026, 1, 1),
            dated_date=date(2026, 1, 1),
            maturity_date=date(2028, 1, 1),
            day_count=DayCountConvention.ACT_365_FIXED,
            business_day_convention=BusinessDayConvention.UNADJUSTED,
        )
        curve = YieldCurve(
            curve_id="FLAT_5PCT",
            reference_date=date(2026, 1, 1),
            curve_type=CurveType.ZERO_RATES,
            points=(
                CurvePoint(pillar_date=None, tenor_years=Decimal("1.0"), value=Decimal("0.05")),
                CurvePoint(pillar_date=None, tenor_years=Decimal("5.0"), value=Decimal("0.05")),
            ),
            compounding=CompoundingConvention.CONTINUOUS,
        )
        req = ValuationRequest(
            request_id="G4",
            instrument=inst,
            market_data=MarketData(
                valuation_date=date(2026, 1, 1),
                settlement_date=date(2026, 7, 2),  # 182 days = 182/365, remaining = 548/365
                curve=curve,
            ),
            yield_compounding=CompoundingConvention.CONTINUOUS,
        )
        res = evaluate_request(req)
        with decimal_ctx():
            rem_t = Decimal(548) / Decimal(365)
            expected_dirty = (Decimal("1000") * (-Decimal("0.05") * rem_t).exp()).quantize(Decimal("0.00000001"))
        self.assertEqual(res.dirty_price, expected_dirty)
        self.assertTrue(abs(res.yield_to_maturity - Decimal("0.05")) <= Decimal("1e-9"))

    def test_settlement_boundaries_coupon_date_and_maturity(self) -> None:
        inst = BondInstrument(
            instrument_id="BOUNDARY_BOND",
            face_value=Decimal("1000"),
            coupon_rate=Decimal("0.04"),
            frequency=Frequency.ANNUAL,
            issue_date=date(2026, 1, 15),
            dated_date=date(2026, 1, 15),
            maturity_date=date(2028, 1, 15),
            day_count=DayCountConvention.THIRTY_360_US,
            business_day_convention=BusinessDayConvention.UNADJUSTED,
        )
        # Settlement on first coupon date 2027-01-15: accrued must be exact 0, only 2028-01-15 cashflow discounted -> exact par 1000
        on_cpn = ValuationRequest(
            request_id="ON_CPN",
            instrument=inst,
            market_data=MarketData(
                valuation_date=date(2027, 1, 15),
                settlement_date=date(2027, 1, 15),
                market_yield=Decimal("0.04"),
            ),
        )
        res_cpn = evaluate_request(on_cpn)
        self.assertEqual(res_cpn.accrued_interest, Decimal("0.00000000"))
        self.assertEqual(res_cpn.dirty_price, Decimal("1000.00000000"))

        # Settlement on maturity date with compute_ytm=False, compute_risk=False -> 0 PV, 0 accrued
        on_mat = ValuationRequest(
            request_id="ON_MAT",
            instrument=inst,
            market_data=MarketData(
                valuation_date=date(2028, 1, 15),
                settlement_date=date(2028, 1, 15),
                market_yield=Decimal("0.04"),
            ),
            compute_ytm=False,
            compute_risk=False,
        )
        res_mat = evaluate_request(on_mat)
        self.assertEqual(res_mat.dirty_price, Decimal("0.00000000"))
        self.assertEqual(res_mat.accrued_interest, Decimal("0.00000000"))

        # Settlement on maturity with YTM requested raises ConvergenceError cleanly
        with self.assertRaises(ConvergenceError):
            evaluate_request(
                ValuationRequest(
                    request_id="ON_MAT_YTM",
                    instrument=inst,
                    market_data=MarketData(
                        valuation_date=date(2028, 1, 15),
                        settlement_date=date(2028, 1, 15),
                        market_price=Decimal("100"),
                    ),
                )
            )

        # Settlement after maturity raises MarketDataError
        with self.assertRaises(MarketDataError):
            evaluate_request(
                ValuationRequest(
                    request_id="AFTER_MAT",
                    instrument=inst,
                    market_data=MarketData(
                        valuation_date=date(2028, 1, 16),
                        settlement_date=date(2028, 1, 16),
                        market_yield=Decimal("0.04"),
                    ),
                )
            )

    def test_ytm_round_trip_all_compounding_modes(self) -> None:
        inst = BondInstrument(
            instrument_id="ROUND_TRIP",
            face_value=Decimal("1000"),
            coupon_rate=Decimal("0.055"),
            frequency=Frequency.SEMI_ANNUAL,
            issue_date=date(2025, 11, 1),
            dated_date=date(2025, 11, 1),
            maturity_date=date(2032, 3, 15),
            day_count=DayCountConvention.ACT_ACT_ISDA,
            business_day_convention=BusinessDayConvention.MODIFIED_FOLLOWING,
        )
        target_yield = Decimal("0.06875")
        for comp in (
            CompoundingConvention.PERIODIC,
            CompoundingConvention.ANNUAL,
            CompoundingConvention.CONTINUOUS,
        ):
            priced = evaluate_request(
                ValuationRequest(
                    request_id="RT_PRICE",
                    instrument=inst,
                    market_data=MarketData(
                        valuation_date=date(2026, 6, 15),
                        settlement_date=date(2026, 6, 17),
                        market_yield=target_yield,
                    ),
                    yield_compounding=comp,
                )
            )
            recovered = evaluate_request(
                ValuationRequest(
                    request_id="RT_SOLVE",
                    instrument=inst,
                    market_data=MarketData(
                        valuation_date=date(2026, 6, 15),
                        settlement_date=date(2026, 6, 17),
                        market_price=priced.clean_price_per_100,
                        price_quote_convention=PriceQuoteConvention.CLEAN,
                        price_is_per_100=True,
                    ),
                    yield_compounding=comp,
                )
            )
            self.assertTrue(
                abs(recovered.yield_to_maturity - target_yield) <= Decimal("1e-9"),
                f"Round trip failed for {comp}: got {recovered.yield_to_maturity}",
            )


if __name__ == "__main__":
    unittest.main()
