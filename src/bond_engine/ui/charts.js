/**
 * Restrained institutional SVG charts for price-yield convexity, shock ladder, and cash flows.
 */

const GOLD = "#9a7432";
const GOLD_DEEP = "#7d5c22";
const SLATE = "#2e4d7b";
const GRID = "rgba(20, 24, 32, 0.08)";
const AXIS = "rgba(20, 24, 32, 0.22)";
const LABEL = "#5c6475";

export function renderPvYieldChart(container, points, currentYtm) {
  if (!points || !points.length) {
    container.innerHTML = `<div class="panel-subtitle">Yield sweep unavailable for this valuation state.</div>`;
    return;
  }

  const W = 460;
  const H = 196;
  const padL = 52;
  const padR = 16;
  const padT = 16;
  const padB = 30;

  const xs = points.map((p) => Number(p.yield) * 100);
  const ys = points.map((p) => Number(p.dirty_per_100));
  const minX = Math.min(...xs);
  const maxX = Math.max(...xs);
  const minY = Math.min(...ys);
  const maxY = Math.max(...ys);
  const spanY = maxY - minY || 1;
  const loY = minY - spanY * 0.08;
  const hiY = maxY + spanY * 0.08;

  const sx = (x) => padL + ((x - minX) / (maxX - minX || 1)) * (W - padL - padR);
  const sy = (y) => (H - padB) - ((y - loY) / (hiY - loY || 1)) * (H - padT - padB);

  const pathD = points
    .map((p, i) => `${i === 0 ? "M" : "L"}${sx(Number(p.yield) * 100).toFixed(2)},${sy(Number(p.dirty_per_100)).toFixed(2)}`)
    .join(" ");

  const curPct = currentYtm * 100;
  const curPt = points.reduce(
    (best, p) => (Math.abs(Number(p.yield) - currentYtm) < Math.abs(Number(best.yield) - currentYtm) ? p : best),
    points[0]
  );
  const curX = sx(curPct);
  const curY = sy(Number(curPt.dirty_per_100));

  const gridLines = [0.25, 0.5, 0.75].map((frac) => {
    const gy = padT + frac * (H - padT - padB);
    return `<line x1="${padL}" y1="${gy.toFixed(1)}" x2="${W - padR}" y2="${gy.toFixed(1)}" stroke="${GRID}" />`;
  }).join("");

  container.innerHTML = `
    <svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Price versus yield curve" style="width:100%;height:auto;display:block;">
      ${gridLines}
      <line x1="${padL}" y1="${H - padB}" x2="${W - padR}" y2="${H - padB}" stroke="${AXIS}" />
      <line x1="${padL}" y1="${padT}" x2="${padL}" y2="${H - padB}" stroke="${AXIS}" />
      <line x1="${curX.toFixed(1)}" y1="${padT}" x2="${curX.toFixed(1)}" y2="${H - padB}" stroke="${GOLD}" stroke-dasharray="3 3" opacity="0.55" />
      <path d="${pathD}" fill="none" stroke="${SLATE}" stroke-width="2.2" stroke-linecap="round" />
      <circle cx="${curX.toFixed(1)}" cy="${curY.toFixed(1)}" r="4.5" fill="${GOLD}" stroke="#ffffff" stroke-width="1.5" />
      <text x="${padL}" y="${H - 9}" fill="${LABEL}" font-size="10" font-family="ui-monospace, monospace">${minX.toFixed(2)}%</text>
      <text x="${curX.toFixed(1)}" y="${H - 9}" text-anchor="middle" fill="${GOLD_DEEP}" font-size="10" font-weight="600" font-family="ui-monospace, monospace">${curPct.toFixed(2)}%</text>
      <text x="${W - padR}" y="${H - 9}" text-anchor="end" fill="${LABEL}" font-size="10" font-family="ui-monospace, monospace">${maxX.toFixed(2)}%</text>
      <text x="${padL - 7}" y="${padT + 8}" text-anchor="end" fill="${LABEL}" font-size="10" font-family="ui-monospace, monospace">${hiY.toFixed(1)}</text>
      <text x="${padL - 7}" y="${H - padB}" text-anchor="end" fill="${LABEL}" font-size="10" font-family="ui-monospace, monospace">${loY.toFixed(1)}</text>
    </svg>`;
}

export function renderShockLadderChart(container, points, currentYtm, baseDirtyPer100) {
  if (!points || !points.length || !Number.isFinite(baseDirtyPer100)) {
    container.innerHTML = `<div class="panel-subtitle">Shock sensitivity ladder unavailable.</div>`;
    return;
  }

  const targetBps = [-200, -100, -50, 50, 100, 200];
  const rows = targetBps.map((bps) => {
    const targetY = currentYtm + bps * 0.0001;
    const match = points.reduce(
      (best, p) => (Math.abs(Number(p.yield) - targetY) < Math.abs(Number(best.yield) - targetY) ? p : best),
      points[0]
    );
    const delta = Number(match.dirty_per_100) - baseDirtyPer100;
    return { label: `${bps > 0 ? "+" : ""}${bps}bp`, delta };
  });

  const W = 460;
  const H = 196;
  const padL = 48;
  const padR = 16;
  const padT = 16;
  const padB = 30;
  const midY = padT + (H - padT - padB) / 2;
  const maxAbs = Math.max(...rows.map((r) => Math.abs(r.delta)), 0.01);
  const slotW = (W - padL - padR) / rows.length;
  const barW = Math.min(34, slotW * 0.56);

  const bars = rows.map((r, idx) => {
    const cx = padL + idx * slotW + slotW / 2;
    const h = (Math.abs(r.delta) / maxAbs) * ((H - padT - padB) / 2 - 10);
    const y = r.delta >= 0 ? midY - h : midY;
    const color = r.delta >= 0 ? GOLD : SLATE;
    const valY = r.delta >= 0 ? y - 4 : y + h + 10;
    return `
      <rect x="${(cx - barW / 2).toFixed(1)}" y="${y.toFixed(1)}" width="${barW.toFixed(1)}" height="${Math.max(2, h).toFixed(1)}" fill="${color}" rx="2" opacity="0.9" />
      <text x="${cx.toFixed(1)}" y="${valY.toFixed(1)}" text-anchor="middle" fill="${LABEL}" font-size="9.5" font-family="ui-monospace, monospace">${r.delta >= 0 ? "+" : ""}${r.delta.toFixed(2)}</text>
      <text x="${cx.toFixed(1)}" y="${H - 9}" text-anchor="middle" fill="${LABEL}" font-size="10" font-family="ui-monospace, monospace">${r.label}</text>`;
  }).join("");

  container.innerHTML = `
    <svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Yield shock ladder" style="width:100%;height:auto;display:block;">
      <line x1="${padL}" y1="${midY.toFixed(1)}" x2="${W - padR}" y2="${midY.toFixed(1)}" stroke="${AXIS}" />
      ${bars}
      <text x="${padL - 6}" y="${midY + 3}" text-anchor="end" fill="${LABEL}" font-size="10" font-family="ui-monospace, monospace">0.00</text>
    </svg>`;
}

export function renderCashflowChart(container, cashflows) {
  if (!cashflows || !cashflows.length) {
    container.innerHTML = `<div class="panel-subtitle">No remaining cash flows scheduled.</div>`;
    return;
  }

  const W = 920;
  const H = 190;
  const padL = 58;
  const padR = 16;
  const padT = 16;
  const padB = 30;
  const shown = cashflows.slice(0, 60);
  const maxTot = Math.max(...shown.map((c) => Number(c.total_amount)), 1);
  const slot = (W - padL - padR) / shown.length;
  const bw = Math.max(4, Math.min(26, slot * 0.66));

  const bars = shown.map((c, idx) => {
    const x = padL + idx * slot + (slot - bw) / 2;
    const priH = (Number(c.principal_amount) / maxTot) * (H - padT - padB);
    const cpnH = (Number(c.coupon_amount) / maxTot) * (H - padT - padB);
    const yPri = H - padB - priH;
    const yCpn = yPri - cpnH;
    return `
      <rect x="${x.toFixed(1)}" y="${yPri.toFixed(1)}" width="${bw.toFixed(1)}" height="${priH.toFixed(1)}" fill="${SLATE}" rx="1.5">
        <title>${c.payment_date}: Principal ${c.principal_amount}</title>
      </rect>
      <rect x="${x.toFixed(1)}" y="${yCpn.toFixed(1)}" width="${bw.toFixed(1)}" height="${cpnH.toFixed(1)}" fill="${GOLD}" rx="1.5">
        <title>${c.payment_date}: Coupon ${c.coupon_amount}</title>
      </rect>`;
  }).join("");

  container.innerHTML = `
    <svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Projected cash flow schedule" style="width:100%;height:auto;display:block;">
      <line x1="${padL}" y1="${H - padB}" x2="${W - padR}" y2="${H - padB}" stroke="${AXIS}" />
      <line x1="${padL}" y1="${padT}" x2="${padL}" y2="${H - padB}" stroke="${AXIS}" />
      ${bars}
      <text x="${padL}" y="${H - 9}" fill="${LABEL}" font-size="10.5" font-family="ui-monospace, monospace">${shown[0].payment_date}</text>
      <text x="${W - padR}" y="${H - 9}" text-anchor="end" fill="${LABEL}" font-size="10.5" font-family="ui-monospace, monospace">${shown[shown.length - 1].payment_date}${cashflows.length > shown.length ? " (first 60)" : ""}</text>
      <text x="${padL - 8}" y="${padT + 8}" text-anchor="end" fill="${LABEL}" font-size="10.5" font-family="ui-monospace, monospace">${maxTot.toFixed(0)}</text>
      <rect x="${W - 180}" y="8" width="8" height="8" fill="${GOLD}" rx="1" />
      <text x="${W - 168}" y="16" fill="${LABEL}" font-size="10">Coupon</text>
      <rect x="${W - 110}" y="8" width="8" height="8" fill="${SLATE}" rx="1" />
      <text x="${W - 98}" y="16" fill="${LABEL}" font-size="10">Principal</text>
    </svg>`;
}
