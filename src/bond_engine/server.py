"""Optional, zero-dependency local HTTP UI and JSON API server (secondary to CLI/container)."""

from __future__ import annotations

import argparse
from decimal import Decimal
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
from typing import Any

from bond_engine.batch import evaluate_raw_batch, evaluate_raw_request
from bond_engine.errors import BondEngineError
from bond_engine.models import HUNDRED, ONE, ZERO, decimal_ctx, format_price, format_rate, quantize_decimal
from bond_engine.pricing import price_and_derivative_from_yield, price_bond_core
from bond_engine.validation import loads_decimal_json, parse_valuation_request

_SAMPLES_DIR = Path(__file__).resolve().parent.parent.parent / "samples"
_UI_DIR = Path(__file__).resolve().parent / "ui"

_ASSET_TYPES = {
    "styles.css": "text/css; charset=utf-8",
    "api.js": "application/javascript; charset=utf-8",
    "charts.js": "application/javascript; charset=utf-8",
    "components.js": "application/javascript; charset=utf-8",
    "app.js": "application/javascript; charset=utf-8",
}


def _compute_yield_sweep(raw_payload: dict[str, Any]) -> dict[str, Any]:
    """Compute exact 50-digit Decimal price-yield sweep (±300 bps around solved YTM)."""
    req, _ = parse_valuation_request(raw_payload)
    core = price_bond_core(req)
    center_y = core.ytm if core.ytm is not None else req.instrument.coupon_rate
    points: list[dict[str, str]] = []
    with decimal_ctx():
        scale_100 = HUNDRED / req.instrument.face_value
        for bps_offset in range(-300, 325, 25):
            y = center_y + (Decimal(bps_offset) * Decimal("0.0001"))
            if req.yield_compounding.value in ("PERIODIC", "ANNUAL"):
                if ONE + y / Decimal(core.effective_compounding_freq) <= ZERO:
                    continue
            try:
                pv, _ = price_and_derivative_from_yield(
                    core.future_cashflows,
                    core.settlement_date,
                    y,
                    req.yield_compounding,
                    core.effective_compounding_freq,
                    core.effective_yield_day_count,
                )
                points.append(
                    {
                        "yield": format_rate(y),
                        "dirty_per_100": format_price(quantize_decimal(pv * scale_100, Decimal("0.00000001"))),
                    }
                )
            except BondEngineError:
                continue
    return {"center_yield": format_rate(center_y), "points": points}


def dispatch_http_request(method: str, path: str, body: bytes = b"") -> tuple[int, str, bytes]:
    """Pure HTTP router for testing and serving without socket side effects."""
    clean_path = path.split("?", 1)[0]

    if method == "GET":
        if clean_path in ("/", "/index.html"):
            html_path = _UI_DIR / "index.html"
            if not html_path.is_file():
                return HTTPStatus.NOT_FOUND, "application/json; charset=utf-8", json.dumps({"error": "UI index missing"}).encode("utf-8")
            return HTTPStatus.OK, "text/html; charset=utf-8", html_path.read_bytes()

        if clean_path.startswith("/assets/"):
            asset_name = clean_path.removeprefix("/assets/")
            ctype = _ASSET_TYPES.get(asset_name)
            if ctype is not None:
                asset_path = _UI_DIR / asset_name
                if asset_path.is_file():
                    return HTTPStatus.OK, ctype, asset_path.read_bytes()
            return HTTPStatus.NOT_FOUND, "application/json; charset=utf-8", json.dumps({"error": "Asset not found"}).encode("utf-8")

        if clean_path == "/api/health":
            return HTTPStatus.OK, "application/json; charset=utf-8", json.dumps({"status": "ok"}, indent=2).encode("utf-8")

        if clean_path == "/api/samples":
            samples_map: dict[str, Any] = {}
            if _SAMPLES_DIR.is_dir():
                for p in sorted(_SAMPLES_DIR.glob("*.json")):
                    samples_map[p.name] = loads_decimal_json(p.read_text(encoding="utf-8"))
            return HTTPStatus.OK, "application/json; charset=utf-8", json.dumps(samples_map, indent=2).encode("utf-8")

        return HTTPStatus.NOT_FOUND, "application/json; charset=utf-8", json.dumps({"error": "Not found"}).encode("utf-8")

    if method == "POST":
        if clean_path not in ("/api/evaluate", "/api/sweep"):
            return HTTPStatus.NOT_FOUND, "application/json; charset=utf-8", json.dumps({"error": "Not found"}).encode("utf-8")
        try:
            payload = loads_decimal_json(body.decode("utf-8"))
        except (UnicodeDecodeError, BondEngineError) as exc:
            err = exc.to_dict() if isinstance(exc, BondEngineError) else {"code": "VALIDATION_ERROR", "message": str(exc)}
            return (
                HTTPStatus.BAD_REQUEST,
                "application/json; charset=utf-8",
                json.dumps({"request_id": "input", "status": "ERROR", "error": err}, indent=2).encode("utf-8"),
            )

        if clean_path == "/api/sweep":
            if not isinstance(payload, dict):
                return HTTPStatus.BAD_REQUEST, "application/json; charset=utf-8", json.dumps({"error": "Expected request object"}).encode("utf-8")
            try:
                sweep = _compute_yield_sweep(payload)
                return HTTPStatus.OK, "application/json; charset=utf-8", json.dumps(sweep).encode("utf-8")
            except BondEngineError as exc:
                return HTTPStatus.UNPROCESSABLE_ENTITY, "application/json; charset=utf-8", json.dumps({"error": exc.to_dict()}).encode("utf-8")

        if isinstance(payload, dict) and isinstance(payload.get("requests"), list):
            out = evaluate_raw_batch(payload["requests"], workers=1)
            return HTTPStatus.OK, "application/json; charset=utf-8", json.dumps(out, indent=2).encode("utf-8")
        if isinstance(payload, list):
            out = evaluate_raw_batch(payload, workers=1)
            return HTTPStatus.OK, "application/json; charset=utf-8", json.dumps(out, indent=2).encode("utf-8")
        if isinstance(payload, dict):
            res = evaluate_raw_request(payload).to_dict()
            code = HTTPStatus.OK if res.get("status") == "OK" else HTTPStatus.UNPROCESSABLE_ENTITY
            return code, "application/json; charset=utf-8", json.dumps(res, indent=2).encode("utf-8")
        return (
            HTTPStatus.BAD_REQUEST,
            "application/json; charset=utf-8",
            json.dumps({"request_id": "input", "status": "ERROR", "error": {"code": "VALIDATION_ERROR", "message": "Expected JSON object or array"}}, indent=2).encode("utf-8"),
        )

    return HTTPStatus.METHOD_NOT_ALLOWED, "application/json; charset=utf-8", json.dumps({"error": "Method not allowed"}).encode("utf-8")


class BondEngineHandler(BaseHTTPRequestHandler):
    """HTTP handler serving the optional local UI and JSON valuation endpoints."""

    def log_message(self, format: str, *args: Any) -> None:
        return

    def _send_raw(self, status: int, content_type: str, body: bytes) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        status, ctype, body = dispatch_http_request("GET", self.path)
        self._send_raw(status, ctype, body)

    def do_POST(self) -> None:
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            self._send_raw(
                HTTPStatus.BAD_REQUEST,
                "application/json; charset=utf-8",
                json.dumps({"status": "ERROR", "error": {"code": "VALIDATION_ERROR", "message": "Invalid Content-Length"}}).encode("utf-8"),
            )
            return
        raw_bytes = self.rfile.read(length)
        status, ctype, body = dispatch_http_request("POST", self.path, raw_bytes)
        self._send_raw(status, ctype, body)


def serve(host: str = "127.0.0.1", port: int = 8000) -> None:
    server = ThreadingHTTPServer((host, port), BondEngineHandler)
    print(f"Yubi Bond Engine UI listening on http://{host}:{port}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


def main() -> None:
    parser = argparse.ArgumentParser(description="Start optional local HTTP UI for Yubi Bond Engine.")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()
    serve(host=args.host, port=args.port)


if __name__ == "__main__":
    main()
