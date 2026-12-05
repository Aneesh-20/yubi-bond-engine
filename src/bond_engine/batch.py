"""Order-preserving, error-isolated, deterministic single and multi-worker batch engine."""

from __future__ import annotations

from concurrent.futures import ProcessPoolExecutor
from typing import Any, Sequence

from bond_engine.errors import BondEngineError
from bond_engine.models import (
    HUNDRED,
    PRICE_SCALE,
    ValuationRequest,
    ValuationResult,
    decimal_ctx,
    quantize_decimal,
)
from bond_engine.pricing import price_bond_core
from bond_engine.risk import compute_demand_elasticity, compute_risk_metrics
from bond_engine.validation import parse_valuation_request


def evaluate_request(
    request: ValuationRequest,
    demand_price_is_per_100: bool = True,
) -> ValuationResult:
    """Evaluate a single typed ValuationRequest deterministically without mutating inputs."""
    core = price_bond_core(request)
    risk = compute_risk_metrics(request, core) if request.compute_risk else None
    elasticity = (
        compute_demand_elasticity(
            request.demand_curve,
            core,
            request.instrument.face_value,
            demand_price_is_per_100=demand_price_is_per_100,
        )
        if (request.compute_elasticity or request.demand_curve is not None)
        else None
    )

    with decimal_ctx():
        scale_100 = HUNDRED / request.instrument.face_value
        dirty_100 = quantize_decimal(core.dirty_raw * scale_100, PRICE_SCALE)
        accrued_100 = quantize_decimal(core.accrued_raw * scale_100, PRICE_SCALE)
        clean_100 = dirty_100 - accrued_100

    return ValuationResult(
        request_id=request.request_id,
        status="OK",
        instrument_id=request.instrument.instrument_id,
        currency=request.instrument.currency,
        valuation_date=request.market_data.valuation_date,
        settlement_date=core.settlement_date,
        dirty_price=core.dirty_price,
        clean_price=core.clean_price,
        accrued_interest=core.accrued_interest,
        dirty_price_per_100=dirty_100,
        clean_price_per_100=clean_100,
        accrued_interest_per_100=accrued_100,
        yield_to_maturity=core.ytm,
        ytm_iterations=core.ytm_iterations,
        risk=risk,
        demand_elasticity=elasticity,
        cashflows=core.cashflows if request.include_cashflows else None,
    )


def _extract_request_id(raw_item: Any, fallback_index: int) -> str:
    if isinstance(raw_item, dict):
        rid = raw_item.get("request_id")
        if isinstance(rid, str) and rid.strip():
            return rid.strip()
    return f"request_{fallback_index}"


def evaluate_raw_request(raw_item: Any, fallback_index: int = 0) -> ValuationResult:
    """Parse, validate, and evaluate a raw JSON-decoded dict with full error isolation."""
    req_id = _extract_request_id(raw_item, fallback_index)
    try:
        req, demand_per_100 = parse_valuation_request(raw_item)
        return evaluate_request(req, demand_price_is_per_100=demand_per_100)
    except BondEngineError as exc:
        return ValuationResult(
            request_id=req_id,
            status="ERROR",
            error=exc.to_dict(),
        )


def _worker_eval_raw(args: tuple[int, Any]) -> ValuationResult:
    idx, raw_item = args
    return evaluate_raw_request(raw_item, fallback_index=idx)


def _worker_eval_typed(args: tuple[ValuationRequest, bool]) -> ValuationResult:
    req, demand_per_100 = args
    try:
        return evaluate_request(req, demand_price_is_per_100=demand_per_100)
    except BondEngineError as exc:
        return ValuationResult(
            request_id=req.request_id,
            status="ERROR",
            error=exc.to_dict(),
        )


def evaluate_batch(
    requests: Sequence[ValuationRequest],
    workers: int = 1,
    demand_price_is_per_100: bool = True,
) -> tuple[ValuationResult, ...]:
    """Evaluate a sequence of ValuationRequest objects deterministically with order preservation."""
    if workers < 1:
        raise ValueError(f"workers must be >= 1; got {workers}.")
    if not requests:
        return ()

    if workers == 1 or len(requests) == 1:
        return tuple(_worker_eval_typed((req, demand_price_is_per_100)) for req in requests)

    chunksize = max(1, len(requests) // (workers * 4))
    with ProcessPoolExecutor(max_workers=workers) as pool:
        results = list(
            pool.map(
                _worker_eval_typed,
                ((req, demand_price_is_per_100) for req in requests),
                chunksize=chunksize,
            )
        )
    return tuple(results)


def evaluate_raw_batch(raw_items: Sequence[Any], workers: int = 1) -> dict[str, Any]:
    """Evaluate a raw batch of JSON request dicts, preserving order and isolating errors."""
    if workers < 1:
        raise ValueError(f"workers must be >= 1; got {workers}.")

    if not raw_items:
        results: list[ValuationResult] = []
    elif workers == 1 or len(raw_items) == 1:
        results = [evaluate_raw_request(item, fallback_index=i) for i, item in enumerate(raw_items)]
    else:
        chunksize = max(1, len(raw_items) // (workers * 4))
        with ProcessPoolExecutor(max_workers=workers) as pool:
            results = list(
                pool.map(
                    _worker_eval_raw,
                    enumerate(raw_items),
                    chunksize=chunksize,
                )
            )

    succeeded = sum(1 for r in results if r.status == "OK")
    failed = len(results) - succeeded
    return {
        "total": len(results),
        "succeeded": succeeded,
        "failed": failed,
        "results": [r.to_dict() for r in results],
    }
