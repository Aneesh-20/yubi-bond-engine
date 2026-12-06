Submission Header: Problem 1 - High-Precision Bond Pricing Engine
Candidate Name: ANEESH THUMMALA NARENDARAN
Institution & Roll Identifier: VIT-AP | 23BCE9311
GitHub Repository Link: https://github.com/Aneesh-20/yubi-bond-engine
Target Commit Hash: 5a6c35362257ceb40fe2e8c801ce7baae408e1c8

## 1. Problem Definition
Institutional bond pricing demands exact calendar rules, day-count conventions, arbitrage-checked curves, bounded yield solving, and strict separation of yield sensitivity from demand elasticity. Binary `float64` introduces cent-level drift, negative-zero artifacts, and finite-difference cancellation in convexity. Our engine guarantees deterministic 50-digit decimal pricing, batch error isolation, and explicit rejection of incoherent term sheets or arbitrage-violating market data.

## 2. Solution Approach with usecase
Users submit single or batch JSON requests via CLI or optional local HTTP UI:
1. **Ingest & Validate**: `validation.py` parses JSON numbers straight to `Decimal` (`parse_float=Decimal`), rejecting `NaN`, `Infinity`, and binary `float`.
2. **Schedule & Cash Flows**: `calendar.py` and `schedule.py` generate anchor-stepped periods supporting EOM, all four stub modes, explicit first/penultimate coupon dates, and five business-day adjustments. `daycount.py` and `cashflows.py` build exact coupon/principal flows.
3. **Curve & Pricing**: `curve.py` enforces staleness, monotonicity, and discount-factor arbitrage checks. `pricing.py` discounts future flows from settlement (`DF(t)/DF(t_settle)`), computes non-negative accrued interest, enforces `clean = dirty - accrued`, and solves YTM via safeguarded Newton-Bisection.
4. **Risk & Elasticity**: `risk.py` computes DV01, Macaulay/Modified duration, and convexity via central bumps, and independently computes point demand elasticity when `demand_curve` is supplied.

**Trade-off**: Pure Python 3.14 stdlib (`_decimal` C `libmpdec`, zero external runtime deps) prioritizes build determinism and decimal exactness over raw float speed.

## 3. User Interface Design wherever applicable
The primary interface is a non-interactive JSON CLI (`--input`, `--output`, `--workers`, `--summary`, `--pretty`, `--strict`) emitting fixed-scale decimal strings and a tabular summary. A secondary zero-dependency HTTP UI (`bond_engine.server` on `http://127.0.0.1:8000`) provides a four-section term-sheet builder, KPI cards, Price–Yield/Shock/Cash-Flow SVG charts, Schedule & Batch tables, and JSON inspection.

## 4. System Architecture & Technical Approach
Domain models (`models.py`) are frozen `@dataclass(frozen=True, slots=True)` records. Arithmetic runs inside an isolated 50-digit `Decimal` context (`decimal_ctx`), rounding via `ROUND_HALF_UP` at domain boundaries (8 dp money/prices/DV01, 10 dp rates/yields/durations/elasticity, 6 dp quantities).
- **Schedule**: Anchor-relative `add_months(anchor, ±k*m, eom)` prevents date drift across short months.
- **Curves**: `LOG_LINEAR_DF` guarantees positive discount factors and piecewise-constant forwards; `LINEAR_ZERO` linearly interpolates continuous zeros.
- **YTM Solver**: Precomputes `(t_i, CF_i)` pairs, checks domain bracketing `[min_yield, max_yield]`, and blends analytical Newton steps with bisection fallback.
- **Batch Engine**: `ProcessPoolExecutor` with chunked `pool.map` preserves input order with zero shared mutable state.

## 5. Invariants, Concurrency & Edge Conditions
Guaranteed invariants:
- `clean_price == dirty_price - accrued_interest` exact to 0 ulp at output scale.
- `accrued_interest >= 0` (`0` on coupon boundaries and zero-coupon bonds).
- Strict price-yield monotonicity; `DV01 > 0`, `Convexity > 0`.
- Bit-for-bit identical replay across `workers=1, 2, 4`; zero binary floats verified by AST and property tests.
- Tested edge cases: century leap boundaries (`1900`, `2000`, `2100`), Feb 29 EOM, all stub styles, 100-year monthly bonds (1,200 flows), negative yields, unsolvable brackets, stale/arbitrage curves, 10-day holiday wraps, and poisoned batch items.

## 6. Empirical Benchmarks & Performance Metrics
Environment: CPython 3.14.6, macOS 15.5 arm64 (8 vCPU), `seed=20261205`, 5 trials × 400 mixed bonds (2Y–30Y original tenor, all 5 day-counts, curves/yields/price-to-YTM/elasticity) + 800-bond burst (`[20, 80, 200, 400, 100]`):
- **Single Latency**: `p50=6.00 ms`, `p95=61.77 ms`, `p99=138.17 ms`, `mean=16.01 ms`.
- **Steady Throughput**: `61.82 bonds/s` (`workers=1`, stdev `1.39`) -> `236.11 bonds/s` (`workers=4`, stdev `8.98`, **3.82× speedup**).
- **Burst Workload**: `70.59 bonds/s` (`workers=1`) -> `196.41 bonds/s` (`workers=4`).
- **Memory**: `2.72 MB` peak (`tracemalloc`), `31.27 MB` RSS.

## 7. Trade-Off Analysis & Scalability Limits
Using 50-digit `Decimal` instead of `float64` trades raw arithmetic throughput for decimal exactness and cancellation-free convexity bumps. Spawning `ProcessPoolExecutor` per batch avoids shared state but adds startup overhead on small batches.
**10× Bottleneck & Remediation**: At 10× scale (~2,500+ bonds/s), bottlenecks are per-bond `Decimal ** Decimal` loops on long schedules, JSON parsing, and per-call pool creation. Remediation: persistent worker pool, curve-grouped discount-factor caching, and moving hot DCF/Newton loops into a C/Rust `libmpdec` extension.

## 8. AI Assistance Audit Log (Mandatory)
- **AI Utility**: Antigravity AI assistant (Gemini) assisted with architecture, code, tests, and documentation.
- **Concrete Flaws Diagnosed & Fixed**:
  1. *Scale-stripping zero normalization*: `normalize_zero` returned `Decimal("0")` whenever `value == 0`, stripping `"0.00000000"` scale on zero principal flows; fixed to negate only signed `-0`.
  2. *Shadowed import bug*: Adding precomputed times in `risk.py` left a stale local `from bond_engine.daycount import day_count_fraction` in an `else` branch, causing `NameError`; removed the shadowed import.
  3. *Benchmark price-bound mismatch*: Synthetic generator paired a ~1-month residual bond (`BENCH-00278`) with price `108.9` (implied yield `< -50%`), triggering `CONVERGENCE_ERROR`; adjusted generator minimum maturity.
