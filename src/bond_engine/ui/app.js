/**
 * Application state controller for the Yubi Fixed-Income Valuation UI.
 */

import { evaluatePayload, fetchHealth, fetchSamples, fetchYieldSweep } from "/assets/api.js";
import { renderCashflowChart, renderPvYieldChart, renderShockLadderChart } from "/assets/charts.js";
import { escapeHtml, fmtNum, renderBatchKpis, renderBatchTable, renderCashflowTable, renderSingleKpis } from "/assets/components.js";

const state = {
  samples: {},
  activeView: "valuation",
  inputMode: "form",
  lastPayload: null,
  lastResponse: null,
};

function setView(viewName) {
  state.activeView = viewName;
  document.querySelectorAll(".rail-link").forEach((btn) => {
    const active = btn.dataset.view === viewName;
    btn.classList.toggle("is-active", active);
    if (active) {
      btn.setAttribute("aria-current", "page");
    } else {
      btn.removeAttribute("aria-current");
    }
  });

  document.getElementById("kpiGrid").classList.toggle("hidden", viewName === "json");
  document.getElementById("viewValuation").classList.toggle("hidden", viewName !== "valuation");
  document.getElementById("viewSchedule").classList.toggle("hidden", viewName !== "schedule");
  document.getElementById("viewJson").classList.toggle("hidden", viewName !== "json");
}

function setInputMode(mode) {
  state.inputMode = mode;
  const isForm = mode === "form";
  document.getElementById("tabFormBtn").classList.toggle("is-active", isForm);
  document.getElementById("tabJsonBtn").classList.toggle("is-active", !isForm);
  document.getElementById("tabFormBtn").setAttribute("aria-selected", String(isForm));
  document.getElementById("tabJsonBtn").setAttribute("aria-selected", String(!isForm));
  document.getElementById("bondForm").classList.toggle("hidden", !isForm);
  document.getElementById("jsonPanel").classList.toggle("hidden", isForm);
}

function toggleQuoteLabel() {
  const mode = document.getElementById("f_quote_mode").value;
  const label = document.getElementById("f_quote_label");
  const input = document.getElementById("f_quote_val");
  if (mode === "YIELD") {
    label.innerHTML = 'Market Yield <span class="hint">(decimal)</span>';
    if (Number(input.value) > 5) input.value = "0.0445";
  } else if (mode === "CLEAN_PRICE") {
    label.innerHTML = 'Clean Price <span class="hint">(per 100)</span>';
    if (Number(input.value) < 5) input.value = "100.25";
  } else {
    label.innerHTML = 'Dirty Price <span class="hint">(per 100)</span>';
    if (Number(input.value) < 5) input.value = "101.50";
  }
}

function toggleElasticityFields() {
  const enabled = document.getElementById("f_use_elast").checked;
  document.getElementById("elastFields").classList.toggle("hidden", !enabled);

  const model = document.getElementById("f_elast_model").value;
  const aLbl = document.getElementById("f_elast_a_lbl");
  const bLbl = document.getElementById("f_elast_b_lbl");
  if (model === "POWER_LAW") {
    aLbl.textContent = "Scale A";
    bLbl.textContent = "Elasticity ε";
  } else {
    aLbl.textContent = "Intercept a";
    bLbl.textContent = "Slope b (≥ 0)";
  }
}

function buildRequestFromForm() {
  const quoteMode = document.getElementById("f_quote_mode").value;
  const quoteVal = document.getElementById("f_quote_val").value.trim();
  const valDate = document.getElementById("f_val_date").value;
  const marketData = { valuation_date: valDate };

  if (quoteMode === "YIELD") {
    marketData.market_yield = quoteVal;
  } else {
    marketData.market_price = quoteVal;
    marketData.price_quote_convention = quoteMode === "CLEAN_PRICE" ? "CLEAN" : "DIRTY";
    marketData.price_is_per_100 = true;
  }

  const instId = document.getElementById("f_inst_id").value.trim() || "BOND";
  const req = {
    request_id: `DESK-${instId}`,
    instrument: {
      instrument_id: instId,
      face_value: document.getElementById("f_face").value.trim(),
      coupon_rate: document.getElementById("f_coupon").value.trim(),
      frequency: document.getElementById("f_freq").value,
      issue_date: document.getElementById("f_issue").value,
      dated_date: document.getElementById("f_issue").value,
      maturity_date: document.getElementById("f_maturity").value,
      day_count: document.getElementById("f_dc").value,
      business_day_convention: document.getElementById("f_bdc").value,
      calendar_id: document.getElementById("f_cal").value,
      end_of_month: document.getElementById("f_eom").checked,
      stub_convention: document.getElementById("f_stub").value,
      settlement_days: parseInt(document.getElementById("f_settle_days").value || "1", 10),
      currency: document.getElementById("f_ccy").value.trim().toUpperCase(),
    },
    market_data: marketData,
    yield_compounding: document.getElementById("f_comp").value,
    bump_bps: document.getElementById("f_bump_bps").value.trim() || "1",
    compute_ytm: true,
    compute_risk: true,
    compute_elasticity: document.getElementById("f_use_elast").checked,
    include_cashflows: true,
  };

  if (req.compute_elasticity) {
    req.demand_curve = {
      model: document.getElementById("f_elast_model").value,
      basis: "CLEAN_PRICE",
      price_is_per_100: true,
      scale_param: document.getElementById("f_elast_a").value.trim(),
      slope_param: document.getElementById("f_elast_b").value.trim(),
    };
  }
  return req;
}

function populateFormIfSingle(req) {
  if (!req || req.requests || Array.isArray(req) || !req.instrument) return;
  const inst = req.instrument;
  const mkt = req.market_data || {};

  if (inst.instrument_id) document.getElementById("f_inst_id").value = inst.instrument_id;
  if (inst.currency) document.getElementById("f_ccy").value = inst.currency;
  if (inst.face_value !== undefined) document.getElementById("f_face").value = String(inst.face_value);
  if (inst.coupon_rate !== undefined) document.getElementById("f_coupon").value = String(inst.coupon_rate);
  if (inst.frequency) document.getElementById("f_freq").value = String(inst.frequency);
  if (inst.issue_date) document.getElementById("f_issue").value = inst.issue_date;
  if (inst.maturity_date) document.getElementById("f_maturity").value = inst.maturity_date;
  if (inst.day_count) document.getElementById("f_dc").value = inst.day_count;
  if (inst.business_day_convention) document.getElementById("f_bdc").value = inst.business_day_convention;
  if (inst.calendar_id) document.getElementById("f_cal").value = inst.calendar_id;
  if (inst.stub_convention) document.getElementById("f_stub").value = inst.stub_convention;
  if (inst.settlement_days !== undefined) document.getElementById("f_settle_days").value = String(inst.settlement_days);
  document.getElementById("f_eom").checked = Boolean(inst.end_of_month);

  if (mkt.valuation_date) document.getElementById("f_val_date").value = mkt.valuation_date;
  if (mkt.market_yield !== undefined && mkt.market_yield !== null) {
    document.getElementById("f_quote_mode").value = "YIELD";
    document.getElementById("f_quote_val").value = String(mkt.market_yield);
  } else if (mkt.market_price !== undefined && mkt.market_price !== null) {
    document.getElementById("f_quote_mode").value = mkt.price_quote_convention === "DIRTY" ? "DIRTY_PRICE" : "CLEAN_PRICE";
    document.getElementById("f_quote_val").value = String(mkt.market_price);
  }
  if (req.yield_compounding) document.getElementById("f_comp").value = req.yield_compounding;
  toggleQuoteLabel();
}

function setRunBadge(kind, label) {
  const badge = document.getElementById("runStateBadge");
  badge.className = `badge ${kind}`;
  badge.textContent = label;
}

function showLoading(isLoading) {
  const btn1 = document.getElementById("submitFormBtn");
  const btn2 = document.getElementById("submitJsonBtn");
  btn1.disabled = isLoading;
  btn2.disabled = isLoading;
  if (isLoading) {
    setRunBadge("badge-gold", "PRICING…");
  }
}

function showErrorState(code, message, field) {
  const banner = document.getElementById("errorBanner");
  banner.classList.remove("hidden");
  const fieldNote = field ? ` <span class="mono">(${escapeHtml(field)})</span>` : "";
  banner.innerHTML = `<strong>${escapeHtml(code)}</strong>${fieldNote}: ${escapeHtml(message)}`;

  document.getElementById("emptyState").classList.add("hidden");
  document.getElementById("chartsSection").classList.add("hidden");
  document.getElementById("kpiGrid").innerHTML = "";
  document.getElementById("tableWrap").innerHTML = "";
  document.getElementById("dashEyebrow").textContent = "VALIDATION FAILURE";
  document.getElementById("dashTitle").textContent = "Request Rejected Deterministically";
  document.getElementById("dashSub").textContent = "No partial state committed.";
  setRunBadge("badge-err", code || "ERROR");
}

async function runEvaluation(payload) {
  state.lastPayload = payload;
  showLoading(true);

  try {
    const { data } = await evaluatePayload(payload);
    state.lastResponse = data;
    document.getElementById("outputJson").textContent = JSON.stringify(data, null, 2);

    if (data && Array.isArray(data.results)) {
      renderBatchResult(data);
    } else if (data && data.status === "OK") {
      await renderSingleResult(payload, data);
    } else {
      const err = (data && data.error) || { code: "PRICING_ERROR", message: "Evaluation failed." };
      showErrorState(err.code, err.message, err.field);
    }
  } catch (err) {
    showErrorState("NETWORK_ERROR", err.message || "Unable to reach valuation endpoint.");
  } finally {
    showLoading(false);
  }
}

async function renderSingleResult(reqPayload, res) {
  document.getElementById("errorBanner").classList.add("hidden");
  document.getElementById("emptyState").classList.add("hidden");
  document.getElementById("chartsSection").classList.remove("hidden");

  document.getElementById("dashEyebrow").textContent = `INSTRUMENT VALUATION · ${res.request_id}`;
  document.getElementById("dashTitle").textContent = `${res.instrument_id} · ${res.currency}`;
  document.getElementById("dashSub").textContent = `Valuation ${res.valuation_date} · Settlement ${res.settlement_date}`;
  document.getElementById("headerValDate").textContent = res.valuation_date || "—";
  document.getElementById("headerSettleDate").textContent = res.settlement_date || "—";
  setRunBadge("badge-ok", "VERIFIED OK");

  renderSingleKpis(document.getElementById("kpiGrid"), res);

  const cfs = res.cashflows || [];
  document.getElementById("cfChartNote").textContent = `${cfs.length} periods`;
  renderCashflowChart(document.getElementById("cfChart"), cfs);

  document.getElementById("tableTitle").textContent = "Cash-Flow Schedule";
  document.getElementById("tableMeta").textContent = `${cfs.length} scheduled periods`;
  renderCashflowTable(document.getElementById("tableWrap"), cfs);

  const sweep = await fetchYieldSweep(reqPayload);
  const ytmNum = Number(res.yield_to_maturity);
  const dirty100Num = Number(res.dirty_price_per_100);
  if (sweep && sweep.points) {
    document.getElementById("pvChartNote").textContent = `Center YTM ${(Number(sweep.center_yield) * 100).toFixed(2)}%`;
    renderPvYieldChart(document.getElementById("pvChart"), sweep.points, ytmNum);
    renderShockLadderChart(document.getElementById("shockChart"), sweep.points, ytmNum, dirty100Num);
  } else {
    document.getElementById("pvChart").innerHTML = `<div class="panel-subtitle">Yield sweep unavailable.</div>`;
    document.getElementById("shockChart").innerHTML = `<div class="panel-subtitle">Shock ladder unavailable.</div>`;
  }
}

function renderBatchResult(batch) {
  document.getElementById("errorBanner").classList.add("hidden");
  document.getElementById("emptyState").classList.add("hidden");
  document.getElementById("chartsSection").classList.add("hidden");

  document.getElementById("dashEyebrow").textContent = "BATCH PORTFOLIO VALUATION";
  document.getElementById("dashTitle").textContent = `${batch.succeeded} of ${batch.total} Instruments Priced`;
  document.getElementById("dashSub").textContent =
    batch.failed > 0
      ? `${batch.failed} malformed/invalid requests isolated without affecting valid items.`
      : "All batch requests completed deterministically in input order.";

  setRunBadge(batch.failed > 0 ? "badge-gold" : "badge-ok", `${batch.succeeded}/${batch.total} OK`);
  renderBatchKpis(document.getElementById("kpiGrid"), batch);

  document.getElementById("tableTitle").textContent = "Batch Valuation Ledger";
  document.getElementById("tableMeta").textContent = `${batch.total} rows · input order preserved`;
  renderBatchTable(document.getElementById("tableWrap"), batch);

  // Switch to Schedule & Batch view automatically so user immediately sees the batch ledger
  setView("schedule");
}

async function checkEngineHealth() {
  const el = document.getElementById("engineStatus");
  const txt = document.getElementById("engineStatusText");
  try {
    const h = await fetchHealth();
    if (h && h.status === "ok") {
      el.classList.add("is-online");
      el.classList.remove("is-error");
      txt.textContent = "Ready · Local";
      return;
    }
  } catch (_) {}
  el.classList.add("is-error");
  el.classList.remove("is-online");
  txt.textContent = "Offline";
}

function bindEvents() {
  document.querySelectorAll(".rail-link").forEach((btn) => {
    btn.addEventListener("click", () => setView(btn.dataset.view));
  });

  document.querySelectorAll("[data-input-tab]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const target = btn.dataset.inputTab;
      if (target === "json" && state.inputMode === "form") {
        const req = buildRequestFromForm();
        document.getElementById("inputJson").value = JSON.stringify(req, null, 2);
      }
      setInputMode(target);
    });
  });

  document.querySelectorAll(".preset-link").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const sampleName = btn.dataset.sample;
      const sample = state.samples[sampleName];
      if (!sample) return;
      document.getElementById("inputJson").value = JSON.stringify(sample, null, 2);
      if (sample.requests || Array.isArray(sample)) {
        setInputMode("json");
      } else {
        populateFormIfSingle(sample);
        setInputMode("json");
        setView("valuation");
      }
      await runEvaluation(sample);
    });
  });

  document.getElementById("f_quote_mode").addEventListener("change", toggleQuoteLabel);
  document.getElementById("f_use_elast").addEventListener("change", toggleElasticityFields);
  document.getElementById("f_elast_model").addEventListener("change", toggleElasticityFields);

  document.getElementById("bondForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const req = buildRequestFromForm();
    document.getElementById("inputJson").value = JSON.stringify(req, null, 2);
    setView("valuation");
    await runEvaluation(req);
  });

  document.getElementById("syncJsonBtn").addEventListener("click", () => {
    const req = buildRequestFromForm();
    document.getElementById("inputJson").value = JSON.stringify(req, null, 2);
    setInputMode("json");
  });

  document.getElementById("submitJsonBtn").addEventListener("click", async () => {
    try {
      const payload = JSON.parse(document.getElementById("inputJson").value);
      if (!payload.requests && !Array.isArray(payload)) {
        setView("valuation");
      }
      await runEvaluation(payload);
    } catch (err) {
      showErrorState("JSON_SYNTAX_ERROR", err.message, "json");
    }
  });

  document.getElementById("formatJsonBtn").addEventListener("click", () => {
    try {
      const obj = JSON.parse(document.getElementById("inputJson").value);
      document.getElementById("inputJson").value = JSON.stringify(obj, null, 2);
    } catch (err) {
      showErrorState("JSON_SYNTAX_ERROR", err.message, "json");
    }
  });

  document.getElementById("copyOutputBtn").addEventListener("click", async () => {
    const text = document.getElementById("outputJson").textContent || "";
    try {
      await navigator.clipboard.writeText(text);
      const btn = document.getElementById("copyOutputBtn");
      btn.textContent = "Copied";
      setTimeout(() => { btn.textContent = "Copy JSON"; }, 1200);
    } catch (_) {}
  });

  document.addEventListener("keydown", async (e) => {
    if ((e.metaKey || e.ctrlKey) && e.key === "Enter") {
      e.preventDefault();
      if (state.inputMode === "form") {
        const req = buildRequestFromForm();
        document.getElementById("inputJson").value = JSON.stringify(req, null, 2);
        await runEvaluation(req);
      } else {
        document.getElementById("submitJsonBtn").click();
      }
    }
  });
}

async function init() {
  bindEvents();
  toggleQuoteLabel();
  toggleElasticityFields();
  await checkEngineHealth();
  try {
    state.samples = await fetchSamples();
  } catch (_) {}

  const initialReq = buildRequestFromForm();
  document.getElementById("inputJson").value = JSON.stringify(initialReq, null, 2);
  await runEvaluation(initialReq);
}

init();
