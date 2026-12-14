/**
 * Data Engineering Reconciliation & Quarantine Trust Ledger controller (web/static/js/page_audit.js).
 * - GET /api/v1/audit: waterfall, reason breakdown, compensation integrity, per-year table, unmatched territories.
 * - GET /api/v1/audit/quarantine: filterable, paginated quarantine inspector (DuckDB).
 * Shapes follow services/audit_service.py (get_audit_dashboard and search_quarantine).
 */

import { $, esc, apiGet, initGlobalShell, handleApiError } from "./state.js";
import { setChart, setEmpty, baseOption, onThemeChange, formatN, formatPct, T, cat, val, hbar } from "./charts.js";

const PAGE_SIZE = 10;
let dash = null;
let offset = 0;
let qController = null;

const pretty = (s) => String(s).replace(/_/g, " ");

async function loadDashboard() {
  try {
    dash = await apiGet("/audit");
  } catch (err) {
    handleApiError(err);
    return false;
  }
  render();
  return true;
}

function render() {
  if (!dash || !dash.has_run) {
    $("run-note").textContent = "No cleaning run has been saved yet.";
    setEmpty("c-fall", true, "No cleaning run yet", "Run the ingestion once to see every removed row.");
    setEmpty("c-why", true, "No cleaning run yet", "Run the ingestion once to see every removed row.");
    $("comp-kpi").innerHTML = "";
    $("years").innerHTML = '<tr><td colspan="7">No cleaning run yet.</td></tr>';
    $("um-n").textContent = "0";
    $("um-rows").innerHTML = '<tr><td>None.</td></tr>';
    return;
  }
  const latest = dash.latest;
  $("run-note").textContent = `Latest run ${latest.run_id} · ${latest.ran_at}` + (dash.reconciled ? " · every row is accounted for." : " · rows do not add up, check the pipeline.");
  drawWaterfall(latest);
  drawReasons();
  drawIntegrity(latest);
  drawYears();
  drawUnmatched();
}

/* ---------- 13 Waterfall ---------- */

function drawWaterfall(latest) {
  const raw = latest.raw_rows, rep = latest.replays_removed, qu = latest.quarantined_rows, kept = latest.kept_rows;
  const labels = ["Raw", "− Replays", "− Quarantined", "= Kept"];
  const base = [0, raw - rep, kept, 0];
  const vals = [raw, rep, qu, kept];
  const colours = [T.mut, T.bad, T.bad, T.good];
  const text = [formatN(raw), "−" + formatN(rep), "−" + formatN(qu), formatN(kept)];
  setChart("c-fall", {
    grid: { left: 8, right: 8, top: 30, bottom: 10, containLabel: true },
    tooltip: { ...baseOption().tooltip, trigger: "item", formatter: (p) => `${labels[p.dataIndex]}: ${text[p.dataIndex]} rows` },
    xAxis: cat(labels, { axisLabel: { color: T.ink, fontSize: 12 } }),
    yAxis: val({ axisLabel: { color: T.mut, formatter: (v) => (v >= 1000 ? Math.round(v / 1000) + "k" : v) } }),
    series: [
      { type: "bar", stack: "w", data: base, itemStyle: { color: "transparent" }, silent: true, tooltip: { show: false } },
      { type: "bar", stack: "w", barWidth: "56%", data: vals.map((v, i) => ({ value: v, itemStyle: { color: colours[i], borderRadius: 6 } })),
        label: { show: true, position: "top", fontWeight: 700, fontSize: 13, color: T.ink, formatter: (p) => text[p.dataIndex] } },
    ],
  });
}

function drawReasons() {
  const entries = Object.entries(dash.quarantine_reasons || {});
  if (!entries.length) {
    setEmpty("c-why", true, "No rows were quarantined", "Every raw row passed the identity checks.");
    return;
  }
  setChart("c-why", {
    grid: { left: 8, right: 60, top: 6, bottom: 10, containLabel: true },
    tooltip: { ...baseOption().tooltip, trigger: "item", formatter: (p) => `${esc(p.name)}: ${formatN(p.value)} rows` },
    xAxis: val({ axisLabel: { color: T.mut } }),
    yAxis: cat(entries.map(([k]) => pretty(k)), { inverse: true, axisLabel: { color: T.ink, fontSize: 12 } }),
    series: [hbar("Rows", entries.map(([, v]) => v), T.bad, { barMaxWidth: 24, label: { show: true, position: "right", fontWeight: 700, fontSize: 12, color: T.ink, formatter: (p) => formatN(p.value) } })],
  });
}

/* ---------- Compensation integrity, per-year table, unmatched ---------- */

function drawIntegrity(latest) {
  const review = Object.entries(dash.review_reasons || {}).slice(0, 2).map(([k, v]) => `${formatN(v)} ${pretty(k)}`).join(" · ");
  const cards = [
    ["Salaries recovered by FX conversion", formatN(latest.recovered_fx_salaries), "missing USD values rebuilt from local pay"],
    ["Salaries with a survey USD value", formatN(latest.measured_salaries - latest.recovered_fx_salaries), "re-checked against World Bank FX"],
    ["Flagged for review", formatN(latest.review_flagged_rows), review || "kept out of salary charts"],
    ["Rows with a usable salary", formatN(latest.measured_salaries), `${formatPct(latest.salary_coverage_pct)} of kept rows`],
    ["Clean rows kept", formatN(latest.kept_rows), `of ${formatN(latest.raw_rows)} raw rows`],
  ];
  $("comp-kpi").innerHTML = cards.map(([k, v, h]) => `<div class="kc"><span>${k}</span><b>${esc(v)}</b><i>${esc(h)}</i></div>`).join("");
}

function drawYears() {
  const rows = dash.per_year || [];
  $("years").innerHTML = rows.length
    ? rows.map((y) => `<tr><td data-l="Year">${y.survey_year}</td><td class="n" data-l="Raw">${formatN(y.raw_rows)}</td><td class="n" data-l="Replays">−${formatN(y.replays_removed)}</td><td class="n" data-l="Quarantined">−${formatN(y.quarantined_rows)}</td><td class="n" data-l="Kept">${formatN(y.kept_rows)}</td><td class="n" data-l="Coverage">${y.kept_rows ? formatPct((100 * y.measured_salaries) / y.kept_rows) : "—"}</td><td data-l="Reconciled">${y.reconciled ? "✓ adds up" : "✕ check"}</td></tr>`).join("")
    : '<tr><td colspan="7">No per-year data.</td></tr>';
}

function drawUnmatched() {
  const list = dash.unmatched_countries || [];
  $("um-n").textContent = list.length;
  $("um-rows").innerHTML = list.length ? list.map((t) => `<tr><td>${esc(t)}</td></tr>`).join("") : "<tr><td>None.</td></tr>";
}

/* ---------- Quarantine inspector ---------- */

function fillFilters() {
  const history = dash.history || [];
  $("q-run").innerHTML = history.map((r, i) => `<option value="${esc(r.run_id)}">${i === 0 ? "Latest · " : ""}${esc(r.ran_at)}</option>`).join("") || '<option value="">Latest run</option>';
  const reasons = Object.keys(dash.quarantine_reasons || {});
  $("q-reason").innerHTML = '<option value="">All reasons</option>' + reasons.map((r) => `<option value="${esc(r)}">${esc(pretty(r))}</option>`).join("");
  const years = (dash.per_year || []).map((y) => y.survey_year);
  $("q-year").innerHTML = '<option value="">All years</option>' + years.map((y) => `<option value="${y}">${y}</option>`).join("");
}

function compact(item) {
  const payload = item.raw_payload;
  if (payload && typeof payload === "object") {
    const text = Object.entries(payload).slice(0, 3).map(([k, v]) => `${k}: ${JSON.stringify(v)}`).join(", ");
    return text.length > 120 ? text.slice(0, 117) + "…" : text;
  }
  const raw = String(item.raw_payload_json ?? "");
  return raw.length > 120 ? raw.slice(0, 117) + "…" : raw;
}

async function loadQuarantine() {
  if (!dash || !dash.has_run) {
    $("q-rows").innerHTML = '<tr><td colspan="5">No quarantined rows yet.</td></tr>';
    $("q-page").textContent = "";
    $("q-prev").disabled = true;
    $("q-next").disabled = true;
    return;
  }
  if (qController) qController.abort();
  qController = new AbortController();
  let page;
  try {
    page = await apiGet("/audit/quarantine", { run_id: $("q-run").value, reason: $("q-reason").value, survey_year: $("q-year").value, limit: PAGE_SIZE, offset }, qController.signal);
  } catch (err) {
    if (err.name === "AbortError") return;
    if (err.status === 422 || err.status === 404) {
      $("q-rows").innerHTML = `<tr><td colspan="5">${esc(err.message)}</td></tr>`;
      return;
    }
    handleApiError(err);
    return;
  }
  const items = page.items || [];
  $("q-rows").innerHTML = items.length
    ? items.map((r) => `<tr><td data-l="Run"><span class="runid">${esc(r.run_id)}</span></td><td data-l="Year">${r.survey_year}</td><td data-l="Response">${esc(r.response_id ?? "—")}</td><td data-l="Reason">${esc(pretty(r.reason))}</td><td data-l="Raw value"><code>${esc(compact(r))}</code></td></tr>`).join("")
    : '<tr><td colspan="5">No quarantined rows match these filters.</td></tr>';
  const pages = Math.max(1, Math.ceil(page.total / PAGE_SIZE));
  $("q-page").textContent = `Page ${Math.floor(offset / PAGE_SIZE) + 1} of ${pages} · ${formatN(page.total)} rows`;
  $("q-prev").disabled = offset === 0;
  $("q-next").disabled = !page.has_more;
}

/* ---------- Start ---------- */

/** Start the Data Trust page. */
export async function initAuditPage() {
  const ok = initGlobalShell();
  if (!ok) return;
  ["q-run", "q-reason", "q-year"].forEach((id) =>
    $(id).addEventListener("change", () => {
      offset = 0;
      loadQuarantine();
    }),
  );
  $("q-prev").addEventListener("click", () => {
    offset = Math.max(0, offset - PAGE_SIZE);
    loadQuarantine();
  });
  $("q-next").addEventListener("click", () => {
    offset += PAGE_SIZE;
    loadQuarantine();
  });
  onThemeChange(render);
  if (await loadDashboard()) {
    if (dash && dash.has_run) fillFilters();
    await loadQuarantine();
  }
}

initAuditPage();
