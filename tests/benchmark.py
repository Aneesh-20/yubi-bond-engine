"""Reproducible throughput, burst-workload, latency percentile, and memory benchmark."""

from __future__ import annotations

import argparse
from datetime import date, timedelta
from decimal import Decimal
import json
import os
import platform
import random
import resource
import statistics
import time
import tracemalloc
from typing import Any

from bond_engine.batch import evaluate_raw_batch, evaluate_raw_request


def generate_synthetic_requests(count: int, seed: int) -> list[dict[str, Any]]:
    """Deterministically generate `count` diverse bond valuation requests from `seed`."""
    rng = random.Random(seed)
    day_counts = ["ACT_ACT_ISDA", "ACT_365_FIXED", "ACT_360", "30_360_US", "30E_360"]
    bdcs = ["UNADJUSTED", "FOLLOWING", "MODIFIED_FOLLOWING", "PRECEDING", "MODIFIED_PRECEDING"]
    freqs = ["ANNUAL", "SEMI_ANNUAL", "QUARTERLY", "ZERO"]
    calendars = ["WEEKEND_ONLY", "US_NYSE", "US_SIFMA", "TARGET2"]

    requests: list[dict[str, Any]] = []
    base_val = date(2026, 6, 15)

    for idx in range(count):
        freq = freqs[idx % len(freqs)]
        dc = day_counts[idx % len(day_counts)]
        bdc = bdcs[idx % len(bdcs)]
        cal = calendars[idx % len(calendars)]
        years = rng.choice([2, 3, 5, 7, 10, 15, 20, 30])
        issue_offset = rng.randint(30, 360)
        issue = base_val - timedelta(days=issue_offset)
        maturity = date(issue.year + years, issue.month, min(issue.day, 28))
        coupon = "0" if freq == "ZERO" else f"{Decimal(rng.randint(150, 850)) / Decimal(10000):.4f}"
        base_rate = Decimal(rng.randint(250, 700)) / Decimal(10000)

        mode = idx % 3
        if mode == 0:
            mkt: dict[str, Any] = {
                "valuation_date": base_val.isoformat(),
                "curve": {
                    "curve_id": f"CURVE_{idx % 8}",
                    "reference_date": base_val.isoformat(),
                    "curve_type": "ZERO_RATES",
                    "day_count": "ACT_365_FIXED",
                    "compounding": "CONTINUOUS",
                    "interpolation": "LOG_LINEAR_DF",
                    "points": [
                        {"tenor_years": "1.0", "value": str(base_rate)},
                        {"tenor_years": "5.0", "value": str(base_rate + Decimal("0.0040"))},
                        {"tenor_years": "10.0", "value": str(base_rate + Decimal("0.0075"))},
                        {"tenor_years": "30.0", "value": str(base_rate + Decimal("0.0100"))},
                    ],
                },
            }
        elif mode == 1:
            mkt = {
                "valuation_date": base_val.isoformat(),
                "market_yield": str(base_rate + Decimal("0.0025")),
            }
        else:
            mkt = {
                "valuation_date": base_val.isoformat(),
                "market_price": f"{Decimal(rng.randint(9200, 10500)) / Decimal(100):.2f}",
                "price_quote_convention": "CLEAN",
                "price_is_per_100": True,
            }

        req: dict[str, Any] = {
            "request_id": f"BENCH-{idx:05d}",
            "instrument": {
                "instrument_id": f"INST-{idx:05d}",
                "face_value": "1000",
                "coupon_rate": coupon,
                "frequency": freq,
                "issue_date": issue.isoformat(),
                "dated_date": issue.isoformat(),
                "maturity_date": maturity.isoformat(),
                "day_count": dc,
                "business_day_convention": bdc,
                "calendar_id": cal,
                "settlement_days": 2,
            },
            "market_data": mkt,
            "compute_ytm": True,
            "compute_risk": True,
            "include_cashflows": False,
        }
        if idx % 5 == 0:
            req["compute_elasticity"] = True
            req["demand_curve"] = {
                "model": "POWER_LAW",
                "basis": "CLEAN_PRICE",
                "price_is_per_100": True,
                "scale_param": "500000",
                "slope_param": "-1.25",
            }
        requests.append(req)
    return requests


def percentile(sorted_values: list[float], pct: float) -> float:
    if not sorted_values:
        return 0.0
    k = (len(sorted_values) - 1) * (pct / 100.0)
    f = int(k)
    c = min(f + 1, len(sorted_values) - 1)
    if f == c:
        return sorted_values[f]
    return sorted_values[f] * (c - k) + sorted_values[c] * (k - f)


def run_benchmark(seed: int, trials: int, batch_size: int, workers: int) -> dict[str, Any]:
    # Warmup
    warmup_reqs = generate_synthetic_requests(25, seed)
    evaluate_raw_batch(warmup_reqs, workers=1)

    # 1. Per-request latency across repeat trials
    latencies_ms: list[float] = []
    trial_throughputs_1w: list[float] = []
    trial_throughputs_mw: list[float] = []

    dataset = generate_synthetic_requests(batch_size, seed)

    tracemalloc.start()
    for t in range(trials):
        t_lat_start = time.perf_counter_ns()
        for idx, req in enumerate(dataset):
            s = time.perf_counter_ns()
            res = evaluate_raw_request(req, fallback_index=idx)
            e = time.perf_counter_ns()
            assert res.status == "OK", f"Benchmark item failed: {res.error}"
            if t == trials - 1:
                latencies_ms.append((e - s) / 1_000_000.0)
        t_lat_end = time.perf_counter_ns()
        elapsed_s = (t_lat_end - t_lat_start) / 1_000_000_000.0
        trial_throughputs_1w.append(batch_size / elapsed_s)

        mw_start = time.perf_counter_ns()
        mw_out = evaluate_raw_batch(dataset, workers=workers)
        mw_end = time.perf_counter_ns()
        assert mw_out["failed"] == 0
        trial_throughputs_mw.append(batch_size / ((mw_end - mw_start) / 1_000_000_000.0))

    _, peak_traced_bytes = tracemalloc.get_traced_memory()
    tracemalloc.stop()

    # 2. Dynamic / burst workload (irregular burst sizes: 20, 80, 200, 400, 100)
    burst_sizes = [20, 80, 200, 400, 100]
    burst_total = sum(burst_sizes)
    burst_pool = generate_synthetic_requests(burst_total, seed + 1)
    burst_1w_start = time.perf_counter_ns()
    offset = 0
    for bsz in burst_sizes:
        out = evaluate_raw_batch(burst_pool[offset : offset + bsz], workers=1)
        assert out["failed"] == 0
        offset += bsz
    burst_1w_s = (time.perf_counter_ns() - burst_1w_start) / 1_000_000_000.0

    burst_mw_start = time.perf_counter_ns()
    offset = 0
    for bsz in burst_sizes:
        out = evaluate_raw_batch(burst_pool[offset : offset + bsz], workers=workers)
        assert out["failed"] == 0
        offset += bsz
    burst_mw_s = (time.perf_counter_ns() - burst_mw_start) / 1_000_000_000.0

    latencies_ms.sort()
    rss_kb = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    # On macOS ru_maxrss is bytes; on Linux it is kilobytes
    rss_mb = rss_kb / (1024.0 * 1024.0) if platform.system() == "Darwin" else rss_kb / 1024.0

    report = {
        "environment": {
            "python_version": platform.python_version(),
            "platform": platform.platform(),
            "machine": platform.machine(),
            "cpu_count": os.cpu_count(),
            "seed": seed,
            "trials": trials,
            "batch_size": batch_size,
            "workers": workers,
        },
        "single_request_latency_ms": {
            "p50": round(percentile(latencies_ms, 50), 4),
            "p95": round(percentile(latencies_ms, 95), 4),
            "p99": round(percentile(latencies_ms, 99), 4),
            "mean": round(statistics.mean(latencies_ms), 4),
            "stdev": round(statistics.stdev(latencies_ms), 4),
        },
        "steady_batch_throughput_bonds_per_sec": {
            "workers_1_mean": round(statistics.mean(trial_throughputs_1w), 2),
            "workers_1_stdev": round(statistics.stdev(trial_throughputs_1w), 2) if trials > 1 else 0.0,
            "workers_n_mean": round(statistics.mean(trial_throughputs_mw), 2),
            "workers_n_stdev": round(statistics.stdev(trial_throughputs_mw), 2) if trials > 1 else 0.0,
            "speedup": round(statistics.mean(trial_throughputs_mw) / statistics.mean(trial_throughputs_1w), 2),
        },
        "dynamic_burst_workload": {
            "burst_sizes": burst_sizes,
            "total_bonds": burst_total,
            "workers_1_throughput_bonds_per_sec": round(burst_total / burst_1w_s, 2),
            "workers_n_throughput_bonds_per_sec": round(burst_total / burst_mw_s, 2),
        },
        "memory": {
            "tracemalloc_peak_mb": round(peak_traced_bytes / (1024.0 * 1024.0), 3),
            "process_max_rss_mb": round(rss_mb, 3),
        },
    }
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description="Benchmark Yubi Bond Pricing Engine.")
    parser.add_argument("--seed", type=int, default=20261205)
    parser.add_argument("--trials", type=int, default=5)
    parser.add_argument("--batch-size", type=int, default=400)
    parser.add_argument("--workers", type=int, default=min(4, os.cpu_count() or 2))
    args = parser.parse_args()

    report = run_benchmark(args.seed, args.trials, args.batch_size, args.workers)
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
