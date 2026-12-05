"""Optional, zero-dependency local HTTP UI and JSON API server (secondary to CLI/container)."""

from __future__ import annotations

import argparse
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import sys
from typing import Any

from bond_engine.batch import evaluate_raw_batch, evaluate_raw_request
from bond_engine.errors import BondEngineError
from bond_engine.validation import loads_decimal_json

_SAMPLES_DIR = Path(__file__).resolve().parent.parent.parent / "samples"

_HTML_PAGE = """<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>Yubi High-Precision Bond Pricing Engine</title>
  <style>
    :root { --bg:#0b1220; --card:#131c2e; --border:#25324d; --text:#e6edf7; --muted:#93a4c3; --accent:#3b82f6; --ok:#22c55e; --err:#ef4444; }
    body { margin:0; font-family: ui-sans-serif, system-ui, -apple-system, sans-serif; background:var(--bg); color:var(--text); }
    header { padding:18px 28px; border-bottom:1px solid var(--border); display:flex; justify-content:space-between; align-items:center; }
    header h1 { margin:0; font-size:18px; font-weight:600; }
    header span { font-size:12px; color:var(--muted); }
    main { max-width:1280px; margin:20px auto; padding:0 20px; display:grid; grid-template-columns:1fr 1fr; gap:20px; }
    .card { background:var(--card); border:1px solid var(--border); border-radius:10px; padding:16px; }
    .toolbar { display:flex; gap:8px; flex-wrap:wrap; margin-bottom:10px; }
    button { background:#1e293b; color:var(--text); border:1px solid var(--border); border-radius:6px; padding:7px 12px; cursor:pointer; font-size:13px; }
    button.primary { background:var(--accent); border-color:var(--accent); font-weight:600; }
    textarea { width:100%; height:440px; box-sizing:border-box; background:#090f1b; color:#dbeafe; border:1px solid var(--border); border-radius:8px; padding:12px; font-family:ui-monospace, SFMono-Regular, monospace; font-size:12px; resize:vertical; }
    pre { background:#090f1b; border:1px solid var(--border); border-radius:8px; padding:12px; overflow:auto; max-height:440px; font-size:12px; margin:0; }
    .metrics { display:grid; grid-template-columns:repeat(3, 1fr); gap:10px; margin-bottom:12px; }
    .metric { background:#0e1729; border:1px solid var(--border); border-radius:8px; padding:10px; }
    .metric .label { font-size:11px; color:var(--muted); text-transform:uppercase; }
    .metric .val { font-size:15px; font-weight:600; margin-top:4px; font-family:ui-monospace, monospace; }
    .status-ok { color:var(--ok); }
    .status-err { color:var(--err); }
    @media (max-width: 900px) { main { grid-template-columns:1fr; } }
  </style>
</head>
<body>
  <header>
    <h1>Yubi High-Precision Bond Pricing Engine</h1>
    <span>50-digit Decimal Arithmetic | Zero Binary Float | CLI-First Workbench</span>
  </header>
  <main>
    <section class="card">
      <div class="toolbar">
        <button onclick="loadSample('single_us_treasury.json')">Load Single UST</button>
        <button onclick="loadSample('batch_mixed_conventions.json')">Load Mixed Batch</button>
        <button onclick="loadSample('batch_with_malformed.json')">Load Malformed Isolation</button>
        <button class="primary" onclick="evaluatePayload()">Evaluate Request</button>
      </div>
      <textarea id="inputJson" spellcheck="false"></textarea>
    </section>
    <section class="card">
      <div id="summaryMetrics" class="metrics"></div>
      <pre id="outputJson">Click "Evaluate Request" to price the bond payload.</pre>
    </section>
  </main>
  <script>
    let samples = {};
    async function init() {
      const resp = await fetch('/api/samples');
      samples = await resp.json();
      loadSample('single_us_treasury.json');
    }
    function loadSample(name) {
      if (samples[name]) {
        document.getElementById('inputJson').value = JSON.stringify(samples[name], null, 2);
      }
    }
    function renderSummary(data) {
      const box = document.getElementById('summaryMetrics');
      if (data.results) {
        box.innerHTML = `
          <div class="metric"><div class="label">Total</div><div class="val">${data.total}</div></div>
          <div class="metric"><div class="label">Succeeded</div><div class="val status-ok">${data.succeeded}</div></div>
          <div class="metric"><div class="label">Failed (Isolated)</div><div class="val status-err">${data.failed}</div></div>`;
      } else if (data.status === 'OK') {
        box.innerHTML = `
          <div class="metric"><div class="label">Clean / Dirty (100)</div><div class="val">${data.clean_price_per_100} / ${data.dirty_price_per_100}</div></div>
          <div class="metric"><div class="label">YTM / DV01(100)</div><div class="val">${data.yield_to_maturity || '-'} / ${(data.risk && data.risk.dv01_per_100) || '-'}</div></div>
          <div class="metric"><div class="label">Demand Elasticity</div><div class="val">${data.demand_elasticity ? data.demand_elasticity.point_elasticity + ' (' + data.demand_elasticity.classification + ')' : 'N/A'}</div></div>`;
      } else {
        box.innerHTML = `<div class="metric"><div class="label">Status</div><div class="val status-err">${(data.error && data.error.code) || 'ERROR'}</div></div>`;
      }
    }
    async function evaluatePayload() {
      const raw = document.getElementById('inputJson').value;
      const resp = await fetch('/api/evaluate', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: raw
      });
      const data = await resp.json();
      renderSummary(data);
      document.getElementById('outputJson').textContent = JSON.stringify(data, null, 2);
    }
    init();
  </script>
</body>
</html>
"""


def dispatch_http_request(method: str, path: str, body: bytes = b"") -> tuple[int, str, bytes]:
    """Pure HTTP router for testing and serving without socket side effects."""
    if method == "GET":
        if path in ("/", "/index.html"):
            return HTTPStatus.OK, "text/html; charset=utf-8", _HTML_PAGE.encode("utf-8")
        if path == "/api/health":
            return HTTPStatus.OK, "application/json; charset=utf-8", json.dumps({"status": "ok"}, indent=2).encode("utf-8")
        if path == "/api/samples":
            samples_map: dict[str, Any] = {}
            if _SAMPLES_DIR.is_dir():
                for p in sorted(_SAMPLES_DIR.glob("*.json")):
                    samples_map[p.name] = loads_decimal_json(p.read_text(encoding="utf-8"))
            return HTTPStatus.OK, "application/json; charset=utf-8", json.dumps(samples_map, indent=2).encode("utf-8")
        return HTTPStatus.NOT_FOUND, "application/json; charset=utf-8", json.dumps({"error": "Not found"}).encode("utf-8")

    if method == "POST":
        if path != "/api/evaluate":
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
