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

_HTML_PAGE = """<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>Yubi Fixed-Income Desk — High-Precision Bond Pricing Engine</title>
  <style>
    :root {
      --bg: #070d19;
      --surface: #0f172a;
      --surface-2: #162238;
      --border: #243452;
      --text: #eef4ff;
      --muted: #8ea3c7;
      --accent: #4f8cff;
      --accent-2: #7c5cff;
      --ok: #22c55e;
      --warn: #f59e0b;
      --err: #ef4444;
    }
    * { box-sizing: border-box; }
    body {
      margin: 0;
      font-family: Inter, ui-sans-serif, system-ui, -apple-system, Segoe UI, Roboto, sans-serif;
      background: radial-gradient(circle at top right, #132142 0%, var(--bg) 52%);
      color: var(--text);
      min-height: 100vh;
    }
    header {
      position: sticky;
      top: 0;
      z-index: 10;
      backdrop-filter: blur(10px);
      background: rgba(7, 13, 25, 0.86);
      border-bottom: 1px solid var(--border);
      padding: 14px 28px;
      display: flex;
      justify-content: space-between;
      align-items: center;
      gap: 16px;
      flex-wrap: wrap;
    }
    .brand { display: flex; align-items: center; gap: 12px; }
    .logo {
      width: 36px; height: 36px; border-radius: 10px;
      background: linear-gradient(135deg, var(--accent), var(--accent-2));
      display: grid; place-items: center; font-weight: 800; font-size: 16px; color: #fff;
      box-shadow: 0 6px 20px rgba(79, 140, 255, 0.35);
    }
    .brand h1 { margin: 0; font-size: 17px; font-weight: 700; letter-spacing: -0.01em; }
    .brand p { margin: 2px 0 0; font-size: 12px; color: var(--muted); }
    .nav-actions { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
    .pill {
      font-size: 11px; padding: 5px 10px; border-radius: 999px;
      background: rgba(79, 140, 255, 0.14); border: 1px solid rgba(79, 140, 255, 0.35);
      color: #bdd4ff; font-weight: 600;
    }
    .shell {
      max-width: 1420px;
      margin: 22px auto;
      padding: 0 22px 36px;
      display: grid;
      grid-template-columns: 430px 1fr;
      gap: 20px;
      align-items: start;
    }
    .card {
      background: rgba(15, 23, 42, 0.92);
      border: 1px solid var(--border);
      border-radius: 14px;
      padding: 18px;
      box-shadow: 0 12px 34px rgba(0, 0, 0, 0.32);
    }
    .card-header {
      display: flex; justify-content: space-between; align-items: center;
      margin-bottom: 14px; gap: 10px; flex-wrap: wrap;
    }
    .card-title { font-size: 14px; font-weight: 700; letter-spacing: 0.01em; }
    .tabs {
      display: inline-flex; background: #0a1120; border: 1px solid var(--border);
      border-radius: 9px; padding: 3px; gap: 3px;
    }
    .tab-btn {
      background: transparent; border: none; color: var(--muted);
      padding: 6px 12px; border-radius: 6px; font-size: 12px; font-weight: 600; cursor: pointer;
    }
    .tab-btn.active { background: var(--surface-2); color: var(--text); }
    .preset-row { display: flex; gap: 6px; flex-wrap: wrap; margin-bottom: 14px; }
    button {
      background: var(--surface-2); color: var(--text);
      border: 1px solid var(--border); border-radius: 8px;
      padding: 8px 12px; font-size: 12px; font-weight: 600; cursor: pointer;
      transition: border-color 0.15s, transform 0.1s, background 0.15s;
    }
    button:hover { border-color: var(--accent); }
    button.primary {
      background: linear-gradient(135deg, var(--accent), var(--accent-2));
      border-color: transparent; color: #fff; width: 100%; padding: 11px; font-size: 13px;
      margin-top: 10px; box-shadow: 0 6px 20px rgba(79, 140, 255, 0.28);
    }
    .form-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; }
    .field { display: flex; flex-direction: column; gap: 4px; }
    .field.full { grid-column: 1 / -1; }
    .field label { font-size: 11px; color: var(--muted); font-weight: 600; }
    .field input, .field select {
      background: #09101e; color: var(--text); border: 1px solid var(--border);
      border-radius: 7px; padding: 8px 10px; font-size: 12px; outline: none;
    }
    .field input:focus, .field select:focus { border-color: var(--accent); }
    .section-sep {
      margin: 14px 0 10px; padding-top: 12px; border-top: 1px solid var(--border);
      font-size: 11px; text-transform: uppercase; letter-spacing: 0.08em; color: var(--muted); font-weight: 700;
    }
    .check-row { display: flex; align-items: center; gap: 8px; font-size: 12px; color: var(--text); margin-top: 4px; }
    textarea {
      width: 100%; height: 470px; background: #080e1a; color: #dbeafe;
      border: 1px solid var(--border); border-radius: 9px; padding: 12px;
      font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 12px; resize: vertical;
    }
    .kpi-grid { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 12px; margin-bottom: 16px; }
    .kpi {
      background: linear-gradient(180deg, rgba(22, 34, 56, 0.85), rgba(11, 18, 33, 0.95));
      border: 1px solid var(--border); border-radius: 12px; padding: 13px 14px;
    }
    .kpi .k-label { font-size: 11px; color: var(--muted); text-transform: uppercase; letter-spacing: 0.04em; }
    .kpi .k-val { font-size: 19px; font-weight: 700; margin-top: 5px; font-family: ui-monospace, monospace; }
    .kpi .k-sub { font-size: 11px; color: var(--muted); margin-top: 4px; }
    .charts-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 14px; margin-bottom: 16px; }
    .chart-box {
      background: #0a1120; border: 1px solid var(--border); border-radius: 12px; padding: 14px;
    }
    .chart-title { font-size: 12px; font-weight: 700; color: #c7d7f4; margin-bottom: 8px; display:flex; justify-content:space-between; }
    .table-wrap {
      overflow: auto; max-height: 360px; border: 1px solid var(--border); border-radius: 10px; background: #09101e;
    }
    table { width: 100%; border-collapse: collapse; font-size: 12px; }
    th, td { padding: 9px 11px; text-align: right; border-bottom: 1px solid #19263e; white-space: nowrap; }
    th:first-child, td:first-child, th:nth-child(2), td:nth-child(2) { text-align: left; }
    th { position: sticky; top: 0; background: #111c33; color: var(--muted); font-size: 11px; text-transform: uppercase; }
    .badge {
      display: inline-block; padding: 2px 8px; border-radius: 999px; font-size: 11px; font-weight: 700;
    }
    .badge.ok { background: rgba(34, 197, 94, 0.16); color: #4ade80; border: 1px solid rgba(34, 197, 94, 0.4); }
    .badge.err { background: rgba(239, 68, 68, 0.16); color: #f87171; border: 1px solid rgba(239, 68, 68, 0.4); }
    .badge.info { background: rgba(79, 140, 255, 0.16); color: #93c5fd; border: 1px solid rgba(79, 140, 255, 0.4); }
    .err-banner {
      background: rgba(239, 68, 68, 0.12); border: 1px solid rgba(239, 68, 68, 0.45);
      color: #fecaca; padding: 14px; border-radius: 10px; margin-bottom: 14px; font-size: 13px;
    }
    pre {
      background: #080e1a; border: 1px solid var(--border); border-radius: 10px;
      padding: 14px; overflow: auto; max-height: 480px; font-size: 12px; margin: 0;
    }
    .hidden { display: none !important; }
    @media (max-width: 1060px) {
      .shell { grid-template-columns: 1fr; }
      .kpi-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
      .charts-grid { grid-template-columns: 1fr; }
    }
  </style>
</head>
<body>
  <header>
    <div class="brand">
      <div class="logo">Y</div>
      <div>
        <h1>Yubi Fixed-Income Valuation Desk</h1>
        <p>Problem 1 · Deterministic High-Precision Bond Pricing, Risk &amp; Demand Elasticity Engine</p>
      </div>
    </div>
    <div class="nav-actions">
      <span class="pill">50-Digit Decimal (libmpdec)</span>
      <span class="pill">Zero Binary Float</span>
      <span class="pill">Batch Isolated</span>
    </div>
  </header>

  <div class="shell">
    <!-- Left Column: Interactive Pricer Controls & JSON Editor -->
    <aside class="card">
      <div class="card-header">
        <span class="card-title">Valuation Workbench</span>
        <div class="tabs">
          <button id="tabFormBtn" class="tab-btn active" onclick="switchInputTab('form')">Term Sheet</button>
          <button id="tabJsonBtn" class="tab-btn" onclick="switchInputTab('json')">JSON Payload</button>
        </div>
      </div>

      <div class="preset-row">
        <button onclick="loadSample('single_us_treasury.json')">UST 5Y Curve + Elasticity</button>
        <button onclick="loadSample('batch_mixed_conventions.json')">5-Bond Mixed Batch</button>
        <button onclick="loadSample('batch_with_malformed.json')">Malformed Isolation</button>
      </div>

      <div id="formPanel">
        <div class="form-grid">
          <div class="field">
            <label>Instrument ID</label>
            <input id="f_inst_id" value="US912828ZT04" />
          </div>
          <div class="field">
            <label>Currency / Face Value</label>
            <div style="display:flex; gap:6px;">
              <input id="f_ccy" value="USD" style="width:62px;" />
              <input id="f_face" value="1000.00" />
            </div>
          </div>
          <div class="field">
            <label>Coupon Rate (decimal, 0.045 = 4.5%)</label>
            <input id="f_coupon" value="0.0450" />
          </div>
          <div class="field">
            <label>Frequency</label>
            <select id="f_freq">
              <option value="SEMI_ANNUAL" selected>SEMI_ANNUAL</option>
              <option value="ANNUAL">ANNUAL</option>
              <option value="QUARTERLY">QUARTERLY</option>
              <option value="MONTHLY">MONTHLY</option>
              <option value="ZERO">ZERO</option>
            </select>
          </div>
          <div class="field">
            <label>Day Count</label>
            <select id="f_dc">
              <option value="ACT_ACT_ISDA" selected>ACT_ACT_ISDA</option>
              <option value="ACT_365_FIXED">ACT_365_FIXED</option>
              <option value="ACT_360">ACT_360</option>
              <option value="30_360_US">30_360_US</option>
              <option value="30E_360">30E_360</option>
            </select>
          </div>
          <div class="field">
            <label>Business Day Convention</label>
            <select id="f_bdc">
              <option value="MODIFIED_FOLLOWING" selected>MODIFIED_FOLLOWING</option>
              <option value="FOLLOWING">FOLLOWING</option>
              <option value="PRECEDING">PRECEDING</option>
              <option value="MODIFIED_PRECEDING">MODIFIED_PRECEDING</option>
              <option value="UNADJUSTED">UNADJUSTED</option>
            </select>
          </div>
          <div class="field">
            <label>Issue Date</label>
            <input id="f_issue" type="date" value="2024-02-15" />
          </div>
          <div class="field">
            <label>Maturity Date</label>
            <input id="f_maturity" type="date" value="2029-02-15" />
          </div>
          <div class="field">
            <label>Calendar</label>
            <select id="f_cal">
              <option value="US_SIFMA" selected>US_SIFMA</option>
              <option value="US_NYSE">US_NYSE</option>
              <option value="TARGET2">TARGET2</option>
              <option value="WEEKEND_ONLY">WEEKEND_ONLY</option>
              <option value="NONE">NONE</option>
            </select>
          </div>
          <div class="field">
            <label>Stub / Settlement Days</label>
            <div style="display:flex; gap:6px;">
              <select id="f_stub" style="flex:1;">
                <option value="AUTO" selected>AUTO</option>
                <option value="SHORT_FRONT">SHORT_FRONT</option>
                <option value="LONG_FRONT">LONG_FRONT</option>
                <option value="SHORT_BACK">SHORT_BACK</option>
                <option value="LONG_BACK">LONG_BACK</option>
              </select>
              <input id="f_settle_days" value="1" style="width:46px;" title="Settlement days" />
            </div>
          </div>
        </div>

        <div class="check-row">
          <input id="f_eom" type="checkbox" />
          <label for="f_eom">End-of-Month (EOM) Schedule Rule</label>
        </div>

        <div class="section-sep">Market Data &amp; Valuation Input</div>
        <div class="form-grid">
          <div class="field">
            <label>Valuation Date</label>
            <input id="f_val_date" type="date" value="2026-06-15" />
          </div>
          <div class="field">
            <label>Quote Mode</label>
            <select id="f_quote_mode" onchange="toggleQuoteMode()">
              <option value="YIELD">Market Yield</option>
              <option value="CLEAN_PRICE">Clean Price (per 100)</option>
              <option value="DIRTY_PRICE">Dirty Price (per 100)</option>
            </select>
          </div>
          <div class="field">
            <label id="f_quote_label">Market Yield (decimal)</label>
            <input id="f_quote_val" value="0.0445" />
          </div>
          <div class="field">
            <label>Yield Compounding</label>
            <select id="f_comp">
              <option value="PERIODIC" selected>PERIODIC</option>
              <option value="ANNUAL">ANNUAL</option>
              <option value="CONTINUOUS">CONTINUOUS</option>
              <option value="SIMPLE">SIMPLE</option>
            </select>
          </div>
        </div>

        <div class="section-sep">Demand Price Elasticity (Optional)</div>
        <div class="check-row">
          <input id="f_use_elast" type="checkbox" checked />
          <label for="f_use_elast">Compute Demand Elasticity</label>
        </div>
        <div class="form-grid" style="margin-top:8px;">
          <div class="field">
            <label>Demand Model</label>
            <select id="f_elast_model">
              <option value="POWER_LAW" selected>POWER_LAW (Q = A·P^ε)</option>
              <option value="LINEAR">LINEAR (Q = a - b·P)</option>
            </select>
          </div>
          <div class="field">
            <label>Scale (A or a) / Slope (ε or b)</label>
            <div style="display:flex; gap:6px;">
              <input id="f_elast_a" value="1000000" />
              <input id="f_elast_b" value="-1.45" />
            </div>
          </div>
        </div>

        <button class="primary" onclick="evaluateFromForm()">Calculate Valuation, Risk &amp; Elasticity</button>
      </div>

      <div id="jsonPanel" class="hidden">
        <textarea id="inputJson" spellcheck="false"></textarea>
        <button class="primary" onclick="evaluateFromJson()">Run JSON Payload</button>
      </div>
    </aside>

    <!-- Right Column: Analytics Dashboard -->
    <main class="card">
      <div class="card-header">
        <div>
          <span class="card-title" id="dashTitle">Valuation Output</span>
          <span id="dashSub" style="font-size:12px; color:var(--muted); margin-left:10px;"></span>
        </div>
        <div class="tabs">
          <button id="viewDashBtn" class="tab-btn active" onclick="switchViewTab('dash')">Analytics View</button>
          <button id="viewRawBtn" class="tab-btn" onclick="switchViewTab('raw')">Canonical JSON</button>
        </div>
      </div>

      <div id="errorBanner" class="err-banner hidden"></div>

      <div id="dashPanel">
        <div id="kpiGrid" class="kpi-grid"></div>

        <div id="chartsGrid" class="charts-grid">
          <div class="chart-box">
            <div class="chart-title">
              <span>Price vs. Yield Curve (±300 bps)</span>
              <span style="color:var(--muted); font-weight:500;">Convexity Profile</span>
            </div>
            <div id="pvChart"></div>
          </div>
          <div class="chart-box">
            <div class="chart-title">
              <span>Projected Cash-Flow Schedule</span>
              <span style="color:var(--muted); font-weight:500;">Coupon &amp; Principal</span>
            </div>
            <div id="cfChart"></div>
          </div>
        </div>

        <div id="tableTitle" class="section-sep" style="margin-top:4px;">Cash-Flow Schedule</div>
        <div id="tableWrap" class="table-wrap"></div>
      </div>

      <div id="rawPanel" class="hidden">
        <pre id="outputJson"></pre>
      </div>
    </main>
  </div>

  <script>
    let samples = {};
    let lastOutput = null;

    function switchInputTab(tab) {
      document.getElementById('tabFormBtn').classList.toggle('active', tab === 'form');
      document.getElementById('tabJsonBtn').classList.toggle('active', tab === 'json');
      document.getElementById('formPanel').classList.toggle('hidden', tab !== 'form');
      document.getElementById('jsonPanel').classList.toggle('hidden', tab !== 'json');
      if (tab === 'json' && !document.getElementById('inputJson').value.trim()) {
        document.getElementById('inputJson').value = JSON.stringify(buildRequestFromForm(), null, 2);
      }
    }

    function switchViewTab(tab) {
      document.getElementById('viewDashBtn').classList.toggle('active', tab === 'dash');
      document.getElementById('viewRawBtn').classList.toggle('active', tab === 'raw');
      document.getElementById('dashPanel').classList.toggle('hidden', tab !== 'dash');
      document.getElementById('rawPanel').classList.toggle('hidden', tab !== 'raw');
    }

    function toggleQuoteMode() {
      const m = document.getElementById('f_quote_mode').value;
      const lbl = document.getElementById('f_quote_label');
      const inp = document.getElementById('f_quote_val');
      if (m === 'YIELD') {
        lbl.textContent = 'Market Yield (decimal)';
        if (Number(inp.value) > 5) inp.value = '0.0445';
      } else {
        lbl.textContent = m === 'CLEAN_PRICE' ? 'Clean Price (per 100)' : 'Dirty Price (per 100)';
        if (Number(inp.value) < 5) inp.value = '100.25';
      }
    }

    function buildRequestFromForm() {
      const mode = document.getElementById('f_quote_mode').value;
      const qVal = document.getElementById('f_quote_val').value.trim();
      const marketData = { valuation_date: document.getElementById('f_val_date').value };
      if (mode === 'YIELD') {
        marketData.market_yield = qVal;
      } else {
        marketData.market_price = qVal;
        marketData.price_quote_convention = mode === 'CLEAN_PRICE' ? 'CLEAN' : 'DIRTY';
        marketData.price_is_per_100 = true;
      }

      const req = {
        request_id: 'DESK-' + document.getElementById('f_inst_id').value.trim(),
        instrument: {
          instrument_id: document.getElementById('f_inst_id').value.trim(),
          face_value: document.getElementById('f_face').value.trim(),
          coupon_rate: document.getElementById('f_coupon').value.trim(),
          frequency: document.getElementById('f_freq').value,
          issue_date: document.getElementById('f_issue').value,
          dated_date: document.getElementById('f_issue').value,
          maturity_date: document.getElementById('f_maturity').value,
          day_count: document.getElementById('f_dc').value,
          business_day_convention: document.getElementById('f_bdc').value,
          calendar_id: document.getElementById('f_cal').value,
          end_of_month: document.getElementById('f_eom').checked,
          stub_convention: document.getElementById('f_stub').value,
          settlement_days: parseInt(document.getElementById('f_settle_days').value || '1', 10),
          currency: document.getElementById('f_ccy').value.trim().toUpperCase()
        },
        market_data: marketData,
        yield_compounding: document.getElementById('f_comp').value,
        compute_ytm: true,
        compute_risk: true,
        compute_elasticity: document.getElementById('f_use_elast').checked,
        include_cashflows: true
      };

      if (req.compute_elasticity) {
        req.demand_curve = {
          model: document.getElementById('f_elast_model').value,
          basis: 'CLEAN_PRICE',
          price_is_per_100: true,
          scale_param: document.getElementById('f_elast_a').value.trim(),
          slope_param: document.getElementById('f_elast_b').value.trim()
        };
      }
      return req;
    }

    async function loadSample(name) {
      if (!samples[name]) return;
      const payload = samples[name];
      document.getElementById('inputJson').value = JSON.stringify(payload, null, 2);
      if (name === 'single_us_treasury.json') {
        switchInputTab('json');
      } else {
        switchInputTab('json');
      }
      await submitPayload(payload);
    }

    async function evaluateFromForm() {
      const payload = buildRequestFromForm();
      document.getElementById('inputJson').value = JSON.stringify(payload, null, 2);
      await submitPayload(payload);
    }

    async function evaluateFromJson() {
      try {
        const payload = JSON.parse(document.getElementById('inputJson').value);
        await submitPayload(payload);
      } catch (e) {
        showError('JSON_SYNTAX_ERROR', e.message);
      }
    }

    async function submitPayload(payload) {
      const resp = await fetch('/api/evaluate', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload)
      });
      const data = await resp.json();
      lastOutput = data;
      document.getElementById('outputJson').textContent = JSON.stringify(data, null, 2);

      if (data.results) {
        renderBatch(data);
      } else if (data.status === 'OK') {
        await renderSingle(payload, data);
      } else {
        const err = data.error || { code: 'ERROR', message: 'Valuation failed' };
        showError(err.code, err.message);
      }
    }

    function showError(code, msg) {
      const banner = document.getElementById('errorBanner');
      banner.classList.remove('hidden');
      banner.innerHTML = `<strong>${code}</strong>: ${msg}`;
      document.getElementById('dashTitle').textContent = 'Validation / Pricing Error';
      document.getElementById('dashSub').textContent = '';
      document.getElementById('kpiGrid').innerHTML = '';
      document.getElementById('chartsGrid').classList.add('hidden');
      document.getElementById('tableWrap').innerHTML = '';
    }

    function fmtNum(s, dec = 4) {
      if (s === null || s === undefined) return '—';
      const n = Number(s);
      return Number.isFinite(n) ? n.toFixed(dec) : String(s);
    }

    async function renderSingle(reqPayload, res) {
      document.getElementById('errorBanner').classList.add('hidden');
      document.getElementById('chartsGrid').classList.remove('hidden');
      document.getElementById('dashTitle').textContent = `${res.instrument_id} (${res.currency})`;
      document.getElementById('dashSub').textContent = `Val ${res.valuation_date} · Settle ${res.settlement_date}`;

      const r = res.risk || {};
      const de = res.demand_elasticity;
      const ytmPct = res.yield_to_maturity ? (Number(res.yield_to_maturity) * 100).toFixed(4) + '%' : '—';

      document.getElementById('kpiGrid').innerHTML = `
        <div class="kpi">
          <div class="k-label">Clean Price / 100</div>
          <div class="k-val">${fmtNum(res.clean_price_per_100, 6)}</div>
          <div class="k-sub">Abs: ${res.currency} ${fmtNum(res.clean_price, 4)}</div>
        </div>
        <div class="kpi">
          <div class="k-label">Dirty Price / 100</div>
          <div class="k-val">${fmtNum(res.dirty_price_per_100, 6)}</div>
          <div class="k-sub">Accrued: ${fmtNum(res.accrued_interest_per_100, 6)}</div>
        </div>
        <div class="kpi">
          <div class="k-label">Yield to Maturity</div>
          <div class="k-val" style="color:#7dd3fc;">${ytmPct}</div>
          <div class="k-sub">Solver iters: ${res.ytm_iterations ?? 0}</div>
        </div>
        <div class="kpi">
          <div class="k-label">DV01 (per 100)</div>
          <div class="k-val">${fmtNum(r.dv01_per_100, 6)}</div>
          <div class="k-sub">ModDur ${fmtNum(r.modified_duration, 3)} · Conv ${fmtNum(r.convexity, 2)}</div>
        </div>
        <div class="kpi">
          <div class="k-label">Macaulay Duration</div>
          <div class="k-val">${fmtNum(r.macaulay_duration, 4)} yrs</div>
          <div class="k-sub">+1bp ΔP: ${fmtNum(r.price_change_plus_1bp, 4)}</div>
        </div>
        <div class="kpi">
          <div class="k-label">Modified Duration</div>
          <div class="k-val">${fmtNum(r.modified_duration, 4)}</div>
          <div class="k-sub">Convexity: ${fmtNum(r.convexity, 4)}</div>
        </div>
        <div class="kpi">
          <div class="k-label">Demand Elasticity</div>
          <div class="k-val">${de ? fmtNum(de.point_elasticity, 4) : 'Not Requested'}</div>
          <div class="k-sub">${de ? de.classification + ' · ' + de.model : 'Enable demand_curve'}</div>
        </div>
        <div class="kpi">
          <div class="k-label">Quantity Demanded</div>
          <div class="k-val">${de ? Number(de.quantity_demanded).toLocaleString(undefined, {maximumFractionDigits:2}) : '—'}</div>
          <div class="k-sub">${de ? 'Basis: ' + de.basis : 'No demand schedule'}</div>
        </div>
      `;

      renderCashflowChart(res.cashflows || []);
      renderCashflowTable(res.cashflows || []);

      // Fetch exact yield sweep curve from engine
      if (reqPayload && !reqPayload.requests && !Array.isArray(reqPayload)) {
        try {
          const swResp = await fetch('/api/sweep', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(reqPayload)
          });
          if (swResp.ok) {
            const sw = await swResp.json();
            renderPvYieldSvg(sw.points || [], Number(res.yield_to_maturity));
          }
        } catch (_) {}
      }
    }

    function renderPvYieldSvg(points, currentYtm) {
      const box = document.getElementById('pvChart');
      if (!points.length) { box.innerHTML = '<div style="color:var(--muted);font-size:12px;">No sweep points</div>'; return; }
      const W = 440, H = 190, padL = 48, padR = 16, padT = 14, padB = 28;
      const xs = points.map(p => Number(p.yield) * 100);
      const ys = points.map(p => Number(p.dirty_per_100));
      const minX = Math.min(...xs), maxX = Math.max(...xs);
      const minY = Math.min(...ys) * 0.995, maxY = Math.max(...ys) * 1.005;
      const sx = x => padL + ((x - minX) / (maxX - minX || 1)) * (W - padL - padR);
      const sy = y => (H - padB) - ((y - minY) / (maxY - minY || 1)) * (H - padT - padB);

      const pathD = points.map((p, i) => `${i === 0 ? 'M' : 'L'}${sx(Number(p.yield)*100).toFixed(1)},${sy(Number(p.dirty_per_100)).toFixed(1)}`).join(' ');
      const curX = sx(currentYtm * 100);
      const curPt = points.reduce((best, p) => Math.abs(Number(p.yield) - currentYtm) < Math.abs(Number(best.yield) - currentYtm) ? p : best, points[0]);
      const curY = sy(Number(curPt.dirty_per_100));

      box.innerHTML = `
        <svg viewBox="0 0 ${W} ${H}" style="width:100%;height:auto;display:block;">
          <line x1="${padL}" y1="${H-padB}" x2="${W-padR}" y2="${H-padB}" stroke="#263859"/>
          <line x1="${padL}" y1="${padT}" x2="${padL}" y2="${H-padB}" stroke="#263859"/>
          <path d="${pathD}" fill="none" stroke="#4f8cff" stroke-width="2.5"/>
          <circle cx="${curX.toFixed(1)}" cy="${curY.toFixed(1)}" r="4.5" fill="#22c55e" stroke="#fff" stroke-width="1.5"/>
          <text x="${padL}" y="${H-8}" fill="#8ea3c7" font-size="10">${minX.toFixed(2)}%</text>
          <text x="${W-padR}" y="${H-8}" text-anchor="end" fill="#8ea3c7" font-size="10">${maxX.toFixed(2)}%</text>
          <text x="${padL-6}" y="${padT+8}" text-anchor="end" fill="#8ea3c7" font-size="10">${maxY.toFixed(1)}</text>
          <text x="${padL-6}" y="${H-padB}" text-anchor="end" fill="#8ea3c7" font-size="10">${minY.toFixed(1)}</text>
        </svg>`;
    }

    function renderCashflowChart(cfs) {
      const box = document.getElementById('cfChart');
      if (!cfs.length) { box.innerHTML = '<div style="color:var(--muted);font-size:12px;">No cash flows</div>'; return; }
      const W = 440, H = 190, padL = 44, padR = 12, padT = 14, padB = 28;
      const shown = cfs.slice(0, 40);
      const maxTot = Math.max(...shown.map(c => Number(c.total_amount)));
      const bw = Math.max(3, ((W - padL - padR) / shown.length) - 3);

      const bars = shown.map((c, i) => {
        const x = padL + i * ((W - padL - padR) / shown.length) + 1.5;
        const cpnH = (Number(c.coupon_amount) / (maxTot || 1)) * (H - padT - padB);
        const priH = (Number(c.principal_amount) / (maxTot || 1)) * (H - padT - padB);
        const yPri = H - padB - priH;
        const yCpn = yPri - cpnH;
        return `
          <rect x="${x.toFixed(1)}" y="${yPri.toFixed(1)}" width="${bw.toFixed(1)}" height="${priH.toFixed(1)}" fill="#4f8cff" rx="2"/>
          <rect x="${x.toFixed(1)}" y="${yCpn.toFixed(1)}" width="${bw.toFixed(1)}" height="${cpnH.toFixed(1)}" fill="#22c55e" rx="2"/>`;
      }).join('');

      box.innerHTML = `
        <svg viewBox="0 0 ${W} ${H}" style="width:100%;height:auto;display:block;">
          <line x1="${padL}" y1="${H-padB}" x2="${W-padR}" y2="${H-padB}" stroke="#263859"/>
          ${bars}
          <text x="${padL}" y="${H-8}" fill="#8ea3c7" font-size="10">${shown[0].payment_date}</text>
          <text x="${W-padR}" y="${H-8}" text-anchor="end" fill="#8ea3c7" font-size="10">${shown[shown.length-1].payment_date}</text>
          <text x="${padL-6}" y="${padT+8}" text-anchor="end" fill="#8ea3c7" font-size="10">${maxTot.toFixed(0)}</text>
        </svg>`;
    }

    function renderCashflowTable(cfs) {
      document.getElementById('tableTitle').textContent = `Cash-Flow Schedule (${cfs.length} periods)`;
      if (!cfs.length) { document.getElementById('tableWrap').innerHTML = ''; return; }
      const rows = cfs.map(c => `
        <tr>
          <td>${c.period_index} ${c.is_stub ? '<span class="badge info">STUB</span>' : ''}</td>
          <td>${c.accrual_start} → ${c.accrual_end}</td>
          <td>${c.payment_date}</td>
          <td>${fmtNum(c.day_count_fraction, 6)}</td>
          <td>${fmtNum(c.coupon_amount, 4)}</td>
          <td>${fmtNum(c.principal_amount, 2)}</td>
          <td><strong>${fmtNum(c.total_amount, 4)}</strong></td>
        </tr>`).join('');
      document.getElementById('tableWrap').innerHTML = `
        <table>
          <thead>
            <tr><th>#</th><th>Accrual Period</th><th>Payment Date</th><th>DCF</th><th>Coupon</th><th>Principal</th><th>Total</th></tr>
          </thead>
          <tbody>${rows}</tbody>
        </table>`;
    }

    function renderBatch(batch) {
      document.getElementById('errorBanner').classList.add('hidden');
      document.getElementById('chartsGrid').classList.add('hidden');
      document.getElementById('dashTitle').textContent = 'Batch Portfolio Valuation';
      document.getElementById('dashSub').textContent = `Order-Preserved · Error-Isolated`;

      document.getElementById('kpiGrid').innerHTML = `
        <div class="kpi"><div class="k-label">Total Requests</div><div class="k-val">${batch.total}</div></div>
        <div class="kpi"><div class="k-label">Succeeded</div><div class="k-val" style="color:#4ade80;">${batch.succeeded}</div></div>
        <div class="kpi"><div class="k-label">Failed (Isolated)</div><div class="k-val" style="color:#f87171;">${batch.failed}</div></div>
        <div class="kpi"><div class="k-label">Determinism</div><div class="k-val">100%</div><div class="k-sub">Worker-invariant</div></div>`;

      document.getElementById('tableTitle').textContent = `Batch Results (${batch.total} instruments)`;
      const rows = (batch.results || []).map(item => {
        if (item.status === 'OK') {
          const r = item.risk || {};
          return `
            <tr>
              <td><strong>${item.request_id}</strong></td>
              <td><span class="badge ok">OK</span></td>
              <td>${item.currency}</td>
              <td>${fmtNum(item.clean_price_per_100, 4)}</td>
              <td>${fmtNum(item.dirty_price_per_100, 4)}</td>
              <td>${fmtNum(item.accrued_interest_per_100, 4)}</td>
              <td>${item.yield_to_maturity ? (Number(item.yield_to_maturity)*100).toFixed(4) + '%' : '—'}</td>
              <td>${fmtNum(r.dv01_per_100, 5)}</td>
              <td>${item.demand_elasticity ? fmtNum(item.demand_elasticity.point_elasticity, 3) : '—'}</td>
            </tr>`;
        }
        const err = item.error || {};
        return `
          <tr>
            <td><strong>${item.request_id}</strong></td>
            <td><span class="badge err">${err.code || 'ERROR'}</span></td>
            <td colspan="7" style="text-align:left; color:#fca5a5;">${err.message || ''}</td>
          </tr>`;
      }).join('');

      document.getElementById('tableWrap').innerHTML = `
        <table>
          <thead>
            <tr><th>Request ID</th><th>Status</th><th>CCY</th><th>Clean/100</th><th>Dirty/100</th><th>Accrued</th><th>YTM</th><th>DV01/100</th><th>Elasticity</th></tr>
          </thead>
          <tbody>${rows}</tbody>
        </table>`;
    }

    async function init() {
      try {
        const resp = await fetch('/api/samples');
        samples = await resp.json();
      } catch (_) {}
      await evaluateFromForm();
    }
    init();
  </script>
</body>
</html>
"""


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
        if path not in ("/api/evaluate", "/api/sweep"):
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

        if path == "/api/sweep":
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
