/**
 * API client for the Yubi Bond Pricing Engine HTTP endpoints.
 */

export async function fetchHealth() {
  const resp = await fetch("/api/health");
  if (!resp.ok) {
    throw new Error(`Health check returned HTTP ${resp.status}`);
  }
  return resp.json();
}

export async function fetchSamples() {
  const resp = await fetch("/api/samples");
  if (!resp.ok) {
    throw new Error(`Samples endpoint returned HTTP ${resp.status}`);
  }
  return resp.json();
}

export async function evaluatePayload(payload) {
  const resp = await fetch("/api/evaluate", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  const data = await resp.json();
  return { ok: resp.ok, status: resp.status, data };
}

export async function fetchYieldSweep(requestPayload) {
  const resp = await fetch("/api/sweep", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(requestPayload),
  });
  if (!resp.ok) {
    return null;
  }
  return resp.json();
}
