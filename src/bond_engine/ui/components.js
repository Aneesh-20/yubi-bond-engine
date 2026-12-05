/**
 * Reusable DOM rendering components for metrics, tables, and state banners.
 */

export function escapeHtml(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}

export function fmtNum(value, decimals = 4) {
  if (value === null || value === undefined || value === "") {
    return "—";
  }
  const num = Number(value);
  return Number.isFinite(num) ? num.toFixed(decimals) : escapeHtml(value);
}

export function renderSingleKpis(container, res) {
  const risk = res.risk || {};
  const elast = res.demand_elasticity;
  const ytmPct = res.yield_to_maturity !== null && res.yield_to_maturity !== undefined
    ? `${(Number(res.yield_to_maturity) * 100).toFixed(4)}%`
    : "—";

  const cards = [
    {
      label: "Clean Price (per 100)",
      value: fmtNum(res.clean_price_per_100, 6),
      sub: `${escapeHtml(res.currency)} ${fmtNum(res.clean_price, 4)}`,
      highlight: true,
    },
    {
      label: "Dirty Price (per 100)",
      value: fmtNum(res.dirty_price_per_100, 6),
      sub: `${escapeHtml(res.currency)} ${fmtNum(res.dirty_price, 4)}`,
    },
    {
      label: "Accrued Interest",
      value: fmtNum(res.accrued_interest_per_100, 6),
      sub: `Abs: ${escapeHtml(res.currency)} ${fmtNum(res.accrued_interest, 4)}`,
    },
    {
      label: "Yield to Maturity",
      value: ytmPct,
      sub: `Solved in ${res.ytm_iterations ?? 0} iterations`,
      highlight: true,
    },
    {
      label: "DV01 / PV01 (per 100)",
      value: fmtNum(risk.dv01_per_100, 6),
      sub: `Abs DV01: ${fmtNum(risk.dv01, 4)} · +1bp Δ: ${fmtNum(risk.price_change_plus_1bp, 4)}`,
    },
    {
      label: "Modified Duration",
      value: fmtNum(risk.modified_duration, 4),
      sub: `Macaulay: ${fmtNum(risk.macaulay_duration, 4)} yrs`,
    },
    {
      label: "Convexity",
      value: fmtNum(risk.convexity, 4),
      sub: `Central bump: ${fmtNum(risk.bump_bps, 2)} bp`,
    },
    {
      label: "Demand Elasticity",
      value: elast ? fmtNum(elast.point_elasticity, 4) : "—",
      sub: elast
        ? `${escapeHtml(elast.classification)} · Q=${Number(elast.quantity_demanded).toLocaleString(undefined, { maximumFractionDigits: 2 })}`
        : "Supply demand_curve to enable",
    },
  ];

  container.innerHTML = cards
    .map(
      (card) => `
      <div class="kpi-card${card.highlight ? " is-highlight" : ""}">
        <div class="kpi-label">${card.label}</div>
        <div class="kpi-value">${card.value}</div>
        <div class="kpi-sub">${card.sub}</div>
      </div>`
    )
    .join("");
}

export function renderBatchKpis(container, batch) {
  const cards = [
    { label: "Total Requests", value: String(batch.total), sub: "Input order preserved", highlight: true },
    { label: "Succeeded", value: String(batch.succeeded), sub: "Deterministic decimal output" },
    { label: "Failed (Isolated)", value: String(batch.failed), sub: "Containment verified" },
    { label: "Engine Mode", value: "Stateless", sub: "Worker-count invariant", highlight: true },
  ];

  container.innerHTML = cards
    .map(
      (card) => `
      <div class="kpi-card${card.highlight ? " is-highlight" : ""}">
        <div class="kpi-label">${card.label}</div>
        <div class="kpi-value">${escapeHtml(card.value)}</div>
        <div class="kpi-sub">${escapeHtml(card.sub)}</div>
      </div>`
    )
    .join("");
}

export function renderCashflowTable(container, cashflows) {
  if (!cashflows || !cashflows.length) {
    container.innerHTML = `<div class="state-banner empty-state">No cash flows to display.</div>`;
    return;
  }

  const rows = cashflows
    .map(
      (cf) => `
      <tr>
        <td class="mono">${cf.period_index}${cf.is_stub ? ' <span class="badge badge-gold">Stub</span>' : ""}</td>
        <td class="mono">${escapeHtml(cf.accrual_start)} → ${escapeHtml(cf.accrual_end)}</td>
        <td class="mono">${escapeHtml(cf.payment_date)}</td>
        <td class="mono">${fmtNum(cf.day_count_fraction, 6)}</td>
        <td class="mono">${fmtNum(cf.coupon_amount, 4)}</td>
        <td class="mono">${fmtNum(cf.principal_amount, 2)}</td>
        <td class="mono"><strong>${fmtNum(cf.total_amount, 4)}</strong></td>
      </tr>`
    )
    .join("");

  container.innerHTML = `
    <table>
      <thead>
        <tr>
          <th>Period</th>
          <th>Accrual Interval</th>
          <th>Payment Date</th>
          <th>Day-Count Factor</th>
          <th>Coupon</th>
          <th>Principal</th>
          <th>Total Cash Flow</th>
        </tr>
      </thead>
      <tbody>${rows}</tbody>
    </table>`;
}

export function renderBatchTable(container, batch) {
  const rows = (batch.results || [])
    .map((item) => {
      if (item.status === "OK") {
        const r = item.risk || {};
        const ytm = item.yield_to_maturity ? `${(Number(item.yield_to_maturity) * 100).toFixed(4)}%` : "—";
        const elast = item.demand_elasticity ? fmtNum(item.demand_elasticity.point_elasticity, 3) : "—";
        return `
          <tr>
            <td class="mono"><strong>${escapeHtml(item.request_id)}</strong></td>
            <td><span class="badge badge-ok">OK</span></td>
            <td>${escapeHtml(item.currency)}</td>
            <td class="mono">${fmtNum(item.clean_price_per_100, 4)}</td>
            <td class="mono">${fmtNum(item.dirty_price_per_100, 4)}</td>
            <td class="mono">${fmtNum(item.accrued_interest_per_100, 4)}</td>
            <td class="mono">${ytm}</td>
            <td class="mono">${fmtNum(r.dv01_per_100, 5)}</td>
            <td class="mono">${fmtNum(r.modified_duration, 3)}</td>
            <td class="mono">${elast}</td>
          </tr>`;
      }
      const err = item.error || {};
      return `
        <tr>
          <td class="mono"><strong>${escapeHtml(item.request_id)}</strong></td>
          <td><span class="badge badge-err">${escapeHtml(err.code || "ERROR")}</span></td>
          <td colspan="8" style="text-align:left; color:#e6bcbc; white-space:normal;">${escapeHtml(err.message || "Request failed")}</td>
        </tr>`;
    })
    .join("");

  container.innerHTML = `
    <table>
      <thead>
        <tr>
          <th>Request ID</th>
          <th>Status</th>
          <th>CCY</th>
          <th>Clean / 100</th>
          <th>Dirty / 100</th>
          <th>Accrued</th>
          <th>YTM</th>
          <th>DV01 / 100</th>
          <th>Mod Dur</th>
          <th>Elasticity</th>
        </tr>
      </thead>
      <tbody>${rows}</tbody>
    </table>`;
}
