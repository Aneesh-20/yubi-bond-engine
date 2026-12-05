"""Property/fuzz-style invariant tests across randomized valid instruments and yields."""

from __future__ import annotations

import copy
from datetime import date, timedelta
from decimal import Decimal
import json
import random
import unittest

from bond_engine.batch import evaluate_raw_request, evaluate_request
from bond_engine.models import (
    BondInstrument,
    BusinessDayConvention,
    DayCountConvention,
    Frequency,
    MarketData,
    PriceQuoteConvention,
    StubConvention,
    ValuationRequest,
)
from bond_engine.validation import loads_decimal_json


def _assert_no_python_floats(obj: object, path: str = "root") -> None:
    if isinstance(obj, float):
        raise AssertionError(f"Binary float detected at {path}: {obj!r}")
    if isinstance(obj, dict):
        for k, v in obj.items():
            _assert_no_python_floats(v, f"{path}.{k}")
    elif isinstance(obj, (list, tuple)):
        for idx, item in enumerate(obj):
            _assert_no_python_floats(item, f"{path}[{idx}]")


class TestPropertyInvariants(unittest.TestCase):
    def test_randomized_pricing_invariants_and_monotonicity(self) -> None:
        rng = random.Random(987654321)
        dcs = list(DayCountConvention)
        bdcs = list(BusinessDayConvention)
        freqs = [Frequency.ZERO, Frequency.ANNUAL, Frequency.SEMI_ANNUAL, Frequency.QUARTERLY]
        stubs = list(StubConvention)

        for case_idx in range(80):
            freq = rng.choice(freqs)
            dc = rng.choice(dcs)
            bdc = rng.choice(bdcs)
            stub = rng.choice(stubs)
            face = Decimal(rng.choice(["100", "1000", "10000"]))
            coupon = Decimal("0") if freq == Frequency.ZERO else Decimal(rng.randint(50, 1200)) / Decimal(10000)

            issue = date(2024, 1, 1) + timedelta(days=rng.randint(0, 400))
            years = rng.randint(1, 20)
            extra_days = rng.choice([0, 30, 75])
            maturity = date(issue.year + years, issue.month, min(issue.day, 28)) + timedelta(days=extra_days)
            val_date = issue + timedelta(days=rng.randint(0, max(1, (maturity - issue).days - 60)))
            settle = val_date + timedelta(days=rng.randint(0, 3))
            if settle >= maturity:
                settle = val_date

            inst = BondInstrument(
                instrument_id=f"PROP_{case_idx}",
                face_value=face,
                coupon_rate=coupon,
                frequency=freq,
                issue_date=issue,
                dated_date=issue,
                maturity_date=maturity,
                day_count=dc,
                business_day_convention=bdc,
                end_of_month=rng.choice([False, True]),
                stub_convention=stub,
            )

            y_low = Decimal(rng.randint(50, 500)) / Decimal(10000)
            y_high = y_low + Decimal(rng.randint(10, 400)) / Decimal(10000)

            r_low = evaluate_request(
                ValuationRequest(
                    request_id=f"P_LO_{case_idx}",
                    instrument=inst,
                    market_data=MarketData(valuation_date=val_date, settlement_date=settle, market_yield=y_low),
                )
            )
            r_high = evaluate_request(
                ValuationRequest(
                    request_id=f"P_HI_{case_idx}",
                    instrument=inst,
                    market_data=MarketData(valuation_date=val_date, settlement_date=settle, market_yield=y_high),
                )
            )

            # Invariant 1: Clean = Dirty - Accrued exact to the last decimal digit
            self.assertEqual(r_low.clean_price, r_low.dirty_price - r_low.accrued_interest)
            self.assertEqual(r_low.clean_price_per_100, r_low.dirty_price_per_100 - r_low.accrued_interest_per_100)

            # Invariant 2: Non-negative accrued interest
            self.assertGreaterEqual(r_low.accrued_interest, Decimal("0"))

            # Invariant 3: Strict price-yield monotonicity (higher yield => lower dirty price)
            self.assertGreater(r_low.dirty_price, r_high.dirty_price)

            # Invariant 4: DV01 > 0, ModDur > 0, Convexity > 0
            assert r_low.risk is not None
            self.assertGreater(r_low.risk.dv01, Decimal("0"))
            self.assertGreater(r_low.risk.modified_duration, Decimal("0"))
            self.assertGreater(r_low.risk.convexity, Decimal("0"))

            # Invariant 5: Yield round-trip within tolerance
            rt = evaluate_request(
                ValuationRequest(
                    request_id=f"P_RT_{case_idx}",
                    instrument=inst,
                    market_data=MarketData(
                        valuation_date=val_date,
                        settlement_date=settle,
                        market_price=r_low.clean_price_per_100,
                        price_quote_convention=PriceQuoteConvention.CLEAN,
                        price_is_per_100=True,
                    ),
                )
            )
            self.assertTrue(
                abs(rt.yield_to_maturity - y_low) <= Decimal("1e-7"),
                f"Case {case_idx}: round trip yield diff {rt.yield_to_maturity} vs {y_low}",
            )

            # Invariant 6: Zero binary floats in serialized output
            serialized_dict = r_low.to_dict()
            _assert_no_python_floats(serialized_dict)
            parsed_back = loads_decimal_json(json.dumps(serialized_dict))
            _assert_no_python_floats(parsed_back)

    def test_raw_input_never_mutated(self) -> None:
        raw = {
            "request_id": "IMMUT_1",
            "instrument": {
                "instrument_id": "B1",
                "face_value": "1000",
                "coupon_rate": "0.05",
                "frequency": "SEMI_ANNUAL",
                "issue_date": "2026-01-15",
                "dated_date": "2026-01-15",
                "maturity_date": "2030-01-15",
                "day_count": "30_360_US",
                "holidays": ["2026-07-03"],
            },
            "market_data": {
                "valuation_date": "2026-06-01",
                "market_yield": "0.045",
            },
        }
        snapshot = copy.deepcopy(raw)
        res = evaluate_raw_request(raw)
        self.assertEqual(res.status, "OK")
        self.assertEqual(raw, snapshot)


if __name__ == "__main__":
    unittest.main()
