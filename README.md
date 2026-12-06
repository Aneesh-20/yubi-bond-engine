# Yubi High-Precision Bond Pricing Engine

A deterministic, zero-binary-float fixed-income valuation, yield-solver, risk, and demand-elasticity engine built for **Problem 1** of the Yubi Engineering Campus Challenge.

## Architectural Execution Flow

```
JSON / Typed Request
  │
  ▼  validation.py (json.loads parse_float=Decimal, NaN/Inf/float rejection)
BondInstrument + MarketData + DemandCurve + SolverConfig
  │
  ▼  calendar.py + schedule.py (pure Gregorian dates, EOM, stubs, BDC)
Validated CouponPeriod Schedule
  │
  ▼  daycount.py + cashflows.py (50-digit Decimal DCF & cash-flow amounts)
CashFlow Tuple
  │
  ├──▶ curve.py (staleness, monotonicity, arbitrage DF checks, log-linear/zero interp)
  │
  ▼  pricing.py (settlement discounting, accrued >= 0, clean = dirty - accrued, safeguarded Newton-Bisection YTM)
PricingCoreOutput
  │
  ├──▶ risk.py (central-bump DV01/duration/convexity + explicit demand-price elasticity)
  │
  ▼  batch.py (stateless order-preserving workers=1..N, per-item error isolation)
Canonical Deterministic JSON / CLI Summary / Optional Local UI
```

## Prerequisites

- Python `3.14` (uses C-accelerated `decimal.Decimal` (`_decimal` / `libmpdec`) from the Python standard library; zero third-party runtime dependencies).
- `make` (and optionally `uv 0.11+` or Docker).

## One-Command End-to-End Evaluation

Run from a clean repository checkout (executes in ~20 seconds, well under the 3-minute limit):

```bash
make run
```

This runs the CLI on all three sample payloads (`src/bond_engine/samples/single_us_treasury.json`, `src/bond_engine/samples/batch_mixed_conventions.json`, and `src/bond_engine/samples/batch_with_malformed.json` with `--workers 2 --summary --pretty`) and executes the full automated test suite (`python3 -m unittest discover -s tests -v`).

Alternative container invocation:

```bash
make docker-run
```

Optional secondary local HTTP UI (CLI/container remains primary):

```bash
make ui
# Open http://127.0.0.1:8000
```

## Input Schema

The CLI accepts a single request JSON object, a JSON array of requests, or `{"requests": [...]}`:

- `request_id` (`string`, required): caller identifier echoed in output.
- `instrument`:
  - `instrument_id`, `currency` (default `"USD"`), `face_value` (`> 0`), `redemption_value` (optional, default `face_value`).
  - `coupon_rate` (`[0, 5.0]`), `frequency`: `ZERO` (`0`), `ANNUAL` (`1`), `SEMI_ANNUAL` (`2`), `QUARTERLY` (`4`), `MONTHLY` (`12`).
  - `issue_date`, `dated_date` (or `effective_date`, defaults to `issue_date`), `maturity_date` (`ISO YYYY-MM-DD`).
  - `day_count`: `ACT_ACT_ISDA`, `ACT_365_FIXED`, `ACT_360`, `30_360_US`, `30E_360`.
  - `business_day_convention`: `UNADJUSTED`, `FOLLOWING`, `MODIFIED_FOLLOWING`, `PRECEDING`, `MODIFIED_PRECEDING`.
  - `calendar_id`: `NONE`, `WEEKEND_ONLY`, `US_NYSE`, `US_SIFMA`, `TARGET2`, `CUSTOM`; plus optional `holidays: [YYYY-MM-DD]` and `weekend_days: [0..6]`.
  - `end_of_month` (`bool`), `stub_convention`: `AUTO`, `SHORT_FRONT`, `LONG_FRONT`, `SHORT_BACK`, `LONG_BACK`, optional `first_coupon_date`, `penultimate_coupon_date`, `adjust_accrual_dates` (`bool`), `settlement_days` (`0..30`).
- `market_data`:
  - `valuation_date` (required), optional `settlement_date` (otherwise shifted from `valuation_date` by `settlement_days`).
  - Exactly one primary valuation input:
    1. `curve`: `reference_date`, `curve_type` (`DISCOUNT_FACTORS` | `ZERO_RATES`), `points` (`pillar_date` or `tenor_years` + `value`), `day_count`, `compounding` (`CONTINUOUS` | `ANNUAL` | `PERIODIC` | `SIMPLE`), `interpolation` (`LOG_LINEAR_DF` | `LINEAR_ZERO`), `extrapolation` (`FLAT_FORWARD` | `FLAT_ZERO` | `REJECT`), `allow_negative_rates`, `max_age_days`.
    2. `market_yield`: scalar decimal yield.
    3. `market_price`: scalar decimal price with `price_quote_convention` (`CLEAN` | `DIRTY`) and `price_is_per_100` (`bool`).
- Risk & Elasticity flags:
  - `yield_compounding` (`PERIODIC` | `ANNUAL` | `CONTINUOUS` | `SIMPLE`), optional `yield_compounding_frequency`, optional `yield_day_count`.
  - `compute_ytm` (`true`), `compute_risk` (`true`), `bump_bps` (`"1"`), `include_cashflows` (`true`).
  - `compute_elasticity` (`false`): when `true`, requires `demand_curve` (`model`: `SCHEDULE_LOG_LINEAR` | `SCHEDULE_LINEAR` | `POWER_LAW` | `LINEAR`, `basis`: `CLEAN_PRICE` | `DIRTY_PRICE`, `price_is_per_100`, `points` or `scale_param`/`slope_param`, `allow_extrapolation`).

## Sample Input & Output

Sample input (`src/bond_engine/samples/single_us_treasury.json`) prices a 5Y 4.50% semi-annual `ACT_ACT_ISDA` US Treasury against a continuous zero curve with a log-linear demand schedule:

```bash
PYTHONPATH=src python3 -m bond_engine.cli --input src/bond_engine/samples/single_us_treasury.json --summary --pretty
```

Measured output excerpt:
- `settlement_date`: `"2026-06-16"` (`T+1` on `US_SIFMA`)
- `dirty_price`: `"1015.51256271"`, `clean_price`: `"1000.59475449"`, `accrued_interest`: `"14.91780822"`
- `yield_to_maturity`: `"0.0447344645"` (converged in 4 iterations)
- `risk`: `dv01="0.24917238"`, `modified_duration="2.4536611833"`, `macaulay_duration="2.5085427929"`, `convexity="7.4786958906"`
- `demand_elasticity`: `point_elasticity="-8.9342916096"` (`"ELASTIC"`), `quantity_demanded="100020.543914"`

## Financial Conventions & Formulas

- **Day-Count Fractions**:
  - `ACT_ACT_ISDA`: $\sum_y \frac{\text{days in year } y}{\text{days\_in\_year}(y)}$ (`366` if leap else `365`).
  - `ACT_365_FIXED`: $\Delta \text{days} / 365$; `ACT_360`: $\Delta \text{days} / 360$.
  - `30_360_US`: ISDA 2006 §4.16(f) including February EOM rules (`d1, d2 -> 30` when Feb EOM).
  - `30E_360`: ISDA 2006 §4.16(g) (`d1 == 31 -> 30`, `d2 == 31 -> 30`).
- **Schedule & Cash Flows**: Anchor-relative month stepping eliminates day drift (`2026-08-30` -> `2026-02-28` -> `2025-08-30`); `end_of_month=true` preserves month-end dates across Feb 28/29. Coupon amount is $\text{Face} \times r \times \text{DCF}(\text{accrual\_start}, \text{accrual\_end})$.
- **Pricing & YTM**: Settlement discounting uses $DF_{\text{settle}}(t) = DF(t) / DF(t_{\text{settle}})$ for `payment_date > settlement_date`. Accrued interest is non-negative within `[accrual_start, accrual_end)` and `0` on coupon boundaries. Clean price obeys `clean_price == dirty_price - accrued_interest` exactly at output precision. YTM uses safeguarded Newton-Raphson + bisection over `[min_yield, max_yield]`.
- **Risk & Elasticity**: Yield risk uses central differences ($h = \text{bump\_bps} \times 10^{-4}$): $\text{DV01} = -\frac{P(y+h)-P(y-h)}{2h}\cdot 10^{-4} > 0$, $D_{\text{mod}} = -\frac{1}{P}\frac{\partial P}{\partial y}$, $C = \frac{P(y+h)-2P(y)+P(y-h)}{h^2 P}$. Demand elasticity $\varepsilon_d = \frac{P}{Q}\frac{dQ}{dP}$ is computed strictly from explicit `demand_curve` inputs and never conflated with yield sensitivity.

## Deterministic Behavior & Rounding Policy

- All financial arithmetic runs inside an isolated `50`-digit `decimal.Decimal` (`libmpdec`) context; Python `float` and `math` are banned (enforced at ingestion and via AST tests).
- Outputs use explicit `ROUND_HALF_UP` quantization: `8` decimal places for money/prices/accrued/DV01, `10` decimal places for rates/yields/DCF/duration/convexity/elasticity, `6` decimal places for demand quantities, serialized as canonical decimal strings with `-0` normalized to `+0`.
- Pure Gregorian `datetime.date` math ensures zero host locale/timezone dependence. Batch execution (`workers=1` or `workers=N`) is stateless and bit-for-bit identical.

## Error Contract

Every invalid request returns `{"request_id": "...", "status": "ERROR", "error": {"code": "...", "message": "...", "field": "..."}}` with stable codes: `VALIDATION_ERROR`, `SCHEDULE_ERROR`, `CALENDAR_ERROR`, `MARKET_DATA_ERROR`, `CONVERGENCE_ERROR`, `ELASTICITY_INPUT_ERROR`, `PRICING_ERROR`.

## Test, Benchmark & Compliance Commands

```bash
make test         # Run all 37 unit, golden, property/fuzz, adversarial, concurrency & CLI tests
make bench        # Run seeded benchmark (seed=20261205, 5 trials x 400 bonds + 800-bond burst, 4 workers)
make compliance   # Verify required deliverables, SUBMISSION.md <= 800 words, zero placeholders, tests & make run
```

Measured benchmark results (CPython 3.14.6, macOS 15.5 arm64, 8 vCPU, `workers=4`, `seed=20261205`):
- Single-request latency: `p50 = 6.00 ms`, `p95 = 61.77 ms`, `p99 = 138.17 ms`, `mean = 16.01 ms`.
- Steady batch throughput (400 bonds × 5 trials): `61.82 bonds/s` (1 worker, stdev `1.39`) vs `236.11 bonds/s` (4 workers, stdev `8.98`, **`3.82x` speedup**).
- Dynamic burst workload (`[20, 80, 200, 400, 100]` = 800 bonds): `70.59 bonds/s` (1 worker) vs `196.41 bonds/s` (4 workers).
- Peak memory: `2.72 MB` (`tracemalloc`), `31.27 MB` RSS.

## Limitations & Scope

- Supports fixed-rate coupon bonds and zero-coupon bonds; floating-rate notes, callable/putable options, and sinking funds are out of scope.
- Consumes pre-built discount/zero curves rather than bootstrapping curves from par swap/deposit quotes.
- Multi-worker batches spawn a fresh `ProcessPoolExecutor` per batch invocation; very small batches (`< 25` requests) incur process-spawn overhead relative to `workers=1`.

## Repository Tree

```text
.
├── Dockerfile
├── Makefile
├── README.md
├── SUBMISSION.md
├── pyproject.toml
├── uv.lock
├── src/
│   └── bond_engine/
│       ├── __init__.py
│       ├── batch.py
│       ├── calendar.py
│       ├── cashflows.py
│       ├── cli.py
│       ├── curve.py
│       ├── daycount.py
│       ├── errors.py
│       ├── models.py
│       ├── pricing.py
│       ├── risk.py
│       ├── schedule.py
│       ├── server.py
│       ├── validation.py
│       ├── samples/
│       │   ├── batch_mixed_conventions.json
│       │   ├── batch_with_malformed.json
│       │   └── single_us_treasury.json
│       └── ui/
│           ├── api.js
│           ├── app.js
│           ├── charts.js
│           ├── components.js
│           ├── index.html
│           └── styles.css
└── tests/
    ├── benchmark.py
    ├── verify_compliance.py
    ├── test_adversarial.py
    ├── test_batch_concurrency.py
    ├── test_calendar.py
    ├── test_cli_integration.py
    ├── test_daycount.py
    ├── test_invariants_property.py
    ├── test_pricing_golden.py
    ├── test_risk_elasticity.py
    └── test_schedule.py
```
