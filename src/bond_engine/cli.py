"""Command-line interface for deterministic single and batch bond valuation."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from typing import Any, Sequence

from bond_engine.batch import evaluate_raw_batch, evaluate_raw_request
from bond_engine.errors import BondEngineError
from bond_engine.validation import loads_decimal_json


def _render_human_summary(output: dict[str, Any]) -> str:
    lines: list[str] = []
    if "results" in output:
        lines.append(
            f"Batch Summary: total={output['total']} succeeded={output['succeeded']} failed={output['failed']}"
        )
        lines.append("-" * 96)
        lines.append(
            f"{'Request ID':<24} {'Status':<7} {'Dirty/100':>13} {'Clean/100':>13} {'Accrued':>11} {'YTM':>12} {'DV01/100':>10}"
        )
        lines.append("-" * 96)
        for item in output["results"]:
            rid = item.get("request_id", "unknown")[:24]
            status = item.get("status", "ERROR")
            if status == "OK":
                dirty = item.get("dirty_price_per_100") or "-"
                clean = item.get("clean_price_per_100") or "-"
                accr = item.get("accrued_interest_per_100") or "-"
                ytm = item.get("yield_to_maturity") or "-"
                dv01 = (item.get("risk") or {}).get("dv01_per_100", "-")
                lines.append(
                    f"{rid:<24} {status:<7} {dirty:>13} {clean:>13} {accr:>11} {ytm:>12} {dv01:>10}"
                )
            else:
                err = item.get("error") or {}
                lines.append(f"{rid:<24} {'ERROR':<7} {err.get('code', 'ERROR')}: {err.get('message', '')}")
    else:
        status = output.get("status", "ERROR")
        rid = output.get("request_id", "unknown")
        if status == "OK":
            lines.append(f"Request {rid} [{output.get('instrument_id')}] -> OK")
            lines.append(
                f"  Valuation={output.get('valuation_date')} Settlement={output.get('settlement_date')} "
                f"Dirty={output.get('dirty_price')} Clean={output.get('clean_price')} Accrued={output.get('accrued_interest')}"
            )
            lines.append(
                f"  Per 100: Dirty={output.get('dirty_price_per_100')} Clean={output.get('clean_price_per_100')} "
                f"YTM={output.get('yield_to_maturity')}"
            )
            if output.get("risk"):
                r = output["risk"]
                lines.append(
                    f"  Risk: DV01={r['dv01']} ModDur={r['modified_duration']} "
                    f"MacDur={r['macaulay_duration']} Convexity={r['convexity']}"
                )
            if output.get("demand_elasticity"):
                de = output["demand_elasticity"]
                lines.append(
                    f"  Demand Elasticity ({de['model']}, {de['basis']}): "
                    f"RefPrice={de['reference_price']} Qty={de['quantity_demanded']} "
                    f"Elasticity={de['point_elasticity']} ({de['classification']})"
                )
        else:
            err = output.get("error") or {}
            lines.append(f"Request {rid} -> ERROR [{err.get('code')}]: {err.get('message')}")
    return "\n".join(lines)


def run_cli(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="bond-engine",
        description="Deterministic, high-precision decimal bond pricing engine CLI.",
    )
    parser.add_argument(
        "--input",
        "-i",
        required=True,
        help="Path to input JSON file (single request object, list of requests, or {\"requests\": [...]}), or '-' for stdin.",
    )
    parser.add_argument(
        "--output",
        "-o",
        default="-",
        help="Path to write deterministic JSON output (default: stdout '-').",
    )
    parser.add_argument(
        "--workers",
        "-w",
        type=int,
        default=1,
        help="Number of worker processes for batch pricing (default: 1).",
    )
    parser.add_argument(
        "--summary",
        action="store_true",
        help="Print a concise human-readable evaluation summary to stderr (or stdout when --output writes to a file).",
    )
    parser.add_argument(
        "--pretty",
        action="store_true",
        help="Pretty-print JSON output with 2-space indentation.",
    )
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Exit with code 1 if any item inside a batch returns ERROR.",
    )

    args = parser.parse_args(argv)
    if args.workers < 1:
        sys.stderr.write("Error: --workers must be >= 1.\n")
        return 2

    if args.input == "-":
        raw_text = sys.stdin.read()
    else:
        in_path = Path(args.input)
        if not in_path.is_file():
            sys.stderr.write(f"Error: input file not found: {in_path}\n")
            return 2
        raw_text = in_path.read_text(encoding="utf-8")

    try:
        payload = loads_decimal_json(raw_text)
    except BondEngineError as exc:
        err_payload = {
            "request_id": "input",
            "status": "ERROR",
            "error": exc.to_dict(),
        }
        serialized = json.dumps(err_payload, indent=2 if args.pretty else None)
        if args.output == "-":
            sys.stdout.write(serialized + "\n")
        else:
            Path(args.output).write_text(serialized + "\n", encoding="utf-8")
        return 1

    if isinstance(payload, dict) and "requests" in payload:
        reqs = payload["requests"]
        if not isinstance(reqs, list):
            err_payload = {
                "request_id": "batch",
                "status": "ERROR",
                "error": {"code": "VALIDATION_ERROR", "message": "Field 'requests' must be a list.", "field": "requests"},
            }
            output_obj: dict[str, Any] = err_payload
            exit_code = 1
        else:
            output_obj = evaluate_raw_batch(reqs, workers=args.workers)
            exit_code = 1 if (args.strict and output_obj["failed"] > 0) else 0
    elif isinstance(payload, list):
        output_obj = evaluate_raw_batch(payload, workers=args.workers)
        exit_code = 1 if (args.strict and output_obj["failed"] > 0) else 0
    elif isinstance(payload, dict):
        res = evaluate_raw_request(payload)
        output_obj = res.to_dict()
        exit_code = 0 if res.status == "OK" else 1
    else:
        output_obj = {
            "request_id": "input",
            "status": "ERROR",
            "error": {"code": "VALIDATION_ERROR", "message": "Top-level JSON must be an object or array."},
        }
        exit_code = 1

    serialized = json.dumps(output_obj, indent=2 if args.pretty else None)
    if args.output == "-":
        sys.stdout.write(serialized + "\n")
    else:
        out_path = Path(args.output)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(serialized + "\n", encoding="utf-8")

    if args.summary:
        summary_stream = sys.stdout if args.output != "-" else sys.stderr
        summary_stream.write(_render_human_summary(output_obj) + "\n")

    return exit_code


def main() -> None:
    raise SystemExit(run_cli())


if __name__ == "__main__":
    main()
