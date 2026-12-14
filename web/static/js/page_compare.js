/**
 * Head-to-Head Country Showdown view controller (web/static/js/page_compare.js).
 * - 2–4 country chips, then GET /api/v1/compare.
 * - KPI cards, career pay curve with IQR ribbons, role/stack share bars and remote sensitivity bounds.
 *
 * Reads GET /api/v1/compare?country=DEU&country=NLD ->
 *   { countries: [{country_iso, country_name, composite_score, salary: SalaryStats, happiness_score, remote_flexible_pct}],
 *     pay_curves: [{country_iso, bands: [{exp_band, label?, salary: SalaryStats}]}],
 *     role_shares: [{country_iso, shares: [{name, pct}]}],
 *     language_shares: [{country_iso, shares: [{name, pct}]}],
 *     remote_bounds: [{country_iso, ...SensitivityBound}] }
 */

import { $, esc, apiGet, toParams, getState, writeStateToUrl, initGlobalShell, handleApiError, setProvenance, setPressed, loadCatalog, countryPicker, EXP_LABELS } from "./state.js";
import { setChart, setEmpty, baseOption, onThemeChange, salaryOf, formatK, formatN, formatPct, formatIqr, toK, T, cat, val, leg, hbar, kAxis } from "./charts.js";

const DEFAULT_COUNTRIES = ["DEU", "NLD", "POL"];
let data = null;
let shareKind = "roles";
let controller = null;
let picker = null;

const byIso = (list) => Object.fromEntries((list || []).map((x) => [x.country_iso, x]));
const ordered = () => getState().country;

async function load() {
  if (controller) controller.abort();
  controller = new AbortController();
  try {
    data = await apiGet("/compare", toParams({ country: true }), controller.signal);
  } catch (err) {
    handleApiError(err);
    return;
  }
  setProvenance(data.provenance);
  render();
}

function render() {
  if (!data) return;
  drawCards();
  drawCurve();
  drawShare();
  drawRemote();
}

function nameOf(iso) {
  const c = byIso(data.countries)[iso];
  return (c && c.country_name) || (picker ? picker.nameOf(iso) : iso);
}

/* ---------- KPI cards ---------- */

function drawCards() {
  const countries = byIso(data.countries);
  $("cmp-cards").innerHTML = ordered().map((iso, i) => {
    const c = countries[iso];
    if (!c) return `<div class="ccard" style="--c:${T.pal[i % T.pal.length]}"><h3><span class="iso">${esc(iso)}</span>${esc(nameOf(iso))}</h3><p class="note">No data for this country with these filters.</p></div>`;
    const p = salaryOf(c.salary, "ppp");
    const u = salaryOf(c.salary, "nominal");
    return `<div class="ccard" style="--c:${T.pal[i % T.pal.length]}"><h3><span class="iso">${esc(iso)}</span>${esc(c.country_name)}</h3><dl>
      <dt>Match score</dt><dd>${c.composite_score != null ? Number(c.composite_score).toFixed(1) : "—"}<small>of 100</small></dd>
      <dt>Median PPP</dt><dd>${formatK(p.median)}<small>${formatIqr(p.p25, p.p75)}</small></dd>
      <dt>Median nominal</dt><dd>${formatK(u.median)}<small>${formatIqr(u.p25, u.p75)}</small></dd>
      <dt>Happiness</dt><dd>${c.happiness_score != null ? Number(c.happiness_score).toFixed(1) : "—"}<small>of 10</small></dd>
      <dt>Remote flexible</dt><dd>${formatPct(c.remote_flexible_pct)}</dd>
      <dt>Salary coverage</dt><dd>${formatPct(p.coverage)}<small>${formatN(u.n)} of ${formatN(u.total)}</small></dd></dl></div>`;
  }).join("");
}

/* ---------- 4 Career pay curve ---------- */

function drawCurve() {
  const curves = byIso(data.pay_curves);
  const isos = ordered().filter((iso) => curves[iso] && (curves[iso].bands || []).some((b) => salaryOf(b.salary, "ppp").median != null));
  if (!isos.length) {
    setEmpty("c-curve", true, "No pay curve for these countries", "Try a lower Min. answers or a wider year range.");
    return;
  }
  const bandKeys = curves[isos[0]].bands.map((b) => b.exp_band);
  const labels = curves[isos[0]].bands.map((b) => b.label || EXP_LABELS[b.exp_band] || b.exp_band);
  const series = isos.flatMap((iso) => {
    const i = ordered().indexOf(iso);
    const colour = T.pal[i % T.pal.length];
    const bands = Object.fromEntries(curves[iso].bands.map((b) => [b.exp_band, salaryOf(b.salary, "ppp")]));
    const pts = bandKeys.map((k) => bands[k] || {});
    const name = nameOf(iso);
    return [
      { type: "line", name: name + " IQR low", stack: "iqr" + i, data: pts.map((p) => toK(p.p25)), symbol: "none", lineStyle: { opacity: 0 }, silent: true, tooltip: { show: false } },
      { type: "line", name: name + " IQR", stack: "iqr" + i, data: pts.map((p) => (p.p25 != null && p.p75 != null ? toK(p.p75 - p.p25) : null)), symbol: "none", lineStyle: { opacity: 0 }, areaStyle: { color: colour, opacity: 0.13 }, silent: true, tooltip: { show: false } },
      { type: "line", name, symbolSize: 9, lineStyle: { width: 3 }, itemStyle: { color: colour }, emphasis: { focus: "series" }, z: 5, connectNulls: false,
        data: pts.map((p) => ({ value: toK(p.median), lo: p.p25, hi: p.p75, n: p.n })) },
    ];
  });
  setChart("c-curve", {
    grid: { left: 8, right: 48, top: 10, bottom: 40, containLabel: true },
    legend: leg({ data: isos.map(nameOf) }),
    tooltip: { ...baseOption().tooltip, trigger: "item", formatter: (p) => `${esc(p.seriesName)} · ${esc(labels[p.dataIndex])}: ${formatK(p.value * 1000)} PPP<br>${formatIqr(p.data.lo, p.data.hi)} · n=${formatN(p.data.n)}` },
    xAxis: cat(labels, { boundaryGap: false, axisLabel: { color: T.mut, fontSize: 11, interval: 0, width: 90, overflow: "break" } }),
    yAxis: val({ axisLabel: { color: T.mut, ...kAxis } }),
    series,
  });
}

/* ---------- 5 Role and stack shares ---------- */

function drawShare() {
  const list = byIso(shareKind === "roles" ? data.role_shares : data.language_shares);
  const isos = ordered().filter((iso) => list[iso]);
  if (!isos.length) {
    setEmpty("c-share", true, "No share data for these countries", "Try a lower Min. answers or a wider year range.");
    return;
  }
  const best = {};
  isos.forEach((iso) => (list[iso].shares || []).forEach((s) => (best[s.name] = Math.max(best[s.name] || 0, s.pct || 0))));
  const items = Object.keys(best).sort((a, b) => best[b] - best[a]).slice(0, 6);
  setChart("c-share", {
    grid: { left: 8, right: 16, top: 6, bottom: 40, containLabel: true },
    legend: leg(),
    tooltip: { ...baseOption().tooltip, trigger: "axis", axisPointer: { type: "shadow" }, valueFormatter: (v) => (v == null ? "—" : Number(v).toFixed(1) + "%") },
    xAxis: val({ min: 0, max: 100, axisLabel: { color: T.mut, formatter: "{value}%" } }),
    yAxis: cat(items, { inverse: true, axisLabel: { color: T.ink, fontSize: 12 } }),
    series: isos.map((iso) => {
      const shares = Object.fromEntries((list[iso].shares || []).map((s) => [s.name, s.pct]));
      return hbar(nameOf(iso), items.map((name) => (shares[name] != null ? +Number(shares[name]).toFixed(1) : 0)), T.pal[ordered().indexOf(iso) % T.pal.length], { barMaxWidth: 14 });
    }),
  });
}

/* ---------- 6 Remote sensitivity bounds ---------- */

function drawRemote() {
  const bounds = byIso(data.remote_bounds);
  const d = ordered().filter((iso) => bounds[iso]).map((iso) => {
    const b = bounds[iso];
    const answered = (b.total_count || 0) - (b.missing_count || 0);
    return { name: nameOf(iso), v: b.measured_rate_pct, lo: b.lower_bound_all_pct, hi: b.upper_bound_all_pct, answered, total: b.total_count };
  });
  if (!d.length) {
    setEmpty("c-remote", true, "No remote-work answers for these countries", "Remote work was not asked in 2020–2021; try a range that includes 2022 or later.");
    $("sens-rows").innerHTML = '<tr><td colspan="6">No data.</td></tr>';
    $("sens").textContent = "";
    return;
  }
  setChart("c-remote", {
    grid: { left: 8, right: 24, top: 6, bottom: 24, containLabel: true },
    tooltip: { ...baseOption().tooltip, trigger: "axis", axisPointer: { type: "shadow" }, formatter: (ps) => {
      const x = d[ps[0].dataIndex];
      return `<b>${esc(x.name)}</b>: ${formatPct(x.v, 1)} measured<br>Bounds ${formatPct(x.lo, 1)}–${formatPct(x.hi, 1)}<br>${formatN(x.answered)} answered of ${formatN(x.total)}`;
    } },
    xAxis: val({ min: 0, max: 100, axisLabel: { color: T.mut, formatter: "{value}%" } }),
    yAxis: cat(d.map((x) => x.name), { inverse: true, axisLabel: { color: T.ink, fontSize: 12 } }),
    series: [
      { type: "bar", data: d.map((x) => x.v), barWidth: "55%", itemStyle: { color: T.acc, borderRadius: [0, 6, 6, 0] },
        label: { show: true, position: "insideLeft", color: T.onacc, fontWeight: 700, fontSize: 12, formatter: (p) => `${formatPct(d[p.dataIndex].v, 1)} · ${formatN(d[p.dataIndex].answered)} answered` } },
      { type: "custom", silent: true, data: d.map((x, i) => [x.lo, x.hi, i]), encode: { x: [0, 1], y: 2 },
        renderItem: (params, api) => {
          const p1 = api.coord([api.value(0), api.value(2)]);
          const p2 = api.coord([api.value(1), api.value(2)]);
          return { type: "group", children: [
            { type: "line", shape: { x1: p1[0], y1: p1[1], x2: p2[0], y2: p2[1] }, style: { stroke: T.ink, lineWidth: 3 } },
            { type: "line", shape: { x1: p1[0], y1: p1[1] - 7, x2: p1[0], y2: p1[1] + 7 }, style: { stroke: T.ink, lineWidth: 2 } },
            { type: "line", shape: { x1: p2[0], y1: p2[1] - 7, x2: p2[0], y2: p2[1] + 7 }, style: { stroke: T.ink, lineWidth: 2 } },
          ] };
        } },
    ],
  });
  const flips = (x) => d.some((q) => q !== x && ((x.v > q.v && x.lo < q.hi) || (x.v < q.v && x.hi > q.lo)));
  $("sens-rows").innerHTML = d.map((x) => `<tr><td>${esc(x.name)}</td><td class="n"><b>${formatPct(x.v, 1)}</b></td><td class="n">${formatN(x.answered)} / ${formatN(x.total)}</td><td class="n">${formatPct(x.lo, 1)}</td><td class="n">${formatPct(x.hi, 1)}</td><td>${d.length < 2 ? "—" : flips(x) ? "Yes, ranges overlap" : "No, the order holds"}</td></tr>`).join("");
  const anyFlip = d.length > 1 && d.some(flips);
  $("sens").textContent = anyFlip
    ? "Overlap check: some ranges overlap, so missing answers could reverse the remote-work order between these countries."
    : "Overlap check: no ranges overlap, so missing answers cannot reverse the remote-work order.";
}

/* ---------- Start ---------- */

/** Start the Compare page. */
export async function initComparePage() {
  const ok = initGlobalShell(() => load());
  if (!ok) return;
  $("share-k").addEventListener("click", (e) => {
    const b = e.target.closest("button[data-k]");
    if (!b) return;
    shareKind = b.dataset.k;
    setPressed("share-k", "k", shareKind);
    if (data) drawShare();
  });
  onThemeChange(render);

  let countries = [];
  try {
    countries = (await loadCatalog()).countries;
  } catch (err) {
    handleApiError(err);
    return;
  }
  if (!getState().country.length) {
    const known = new Set(countries.map((c) => c.iso));
    const pick = DEFAULT_COUNTRIES.filter((iso) => known.has(iso));
    for (const c of countries) if (pick.length < 3 && !pick.includes(c.iso)) pick.push(c.iso);
    writeStateToUrl({ country: pick });
  }
  if (getState().country.length < 2) {
    $("cmp-msg").textContent = "There are not enough countries in the data to compare yet.";
    ["c-curve", "c-share", "c-remote"].forEach((id) => setEmpty(id, true, "Nothing to compare yet", "At least two countries are needed."));
    return;
  }
  picker = countryPicker("cmp-pick", countries, () => getState().country, (v) => writeStateToUrl({ country: v }), 2, 4, "cmp-msg", () => load());
  await load();
}

initComparePage();
