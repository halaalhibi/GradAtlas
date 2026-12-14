/**
 * 2019–2026 Historical Market Trajectory view controller (web/static/js/page_trends.js).
 * - Up to 5 country chips and a metric toggle, then GET /api/v1/trends.
 * - Gap-aware lines (`connectNulls: false`) with a dashed global series, and a year-over-year table.
 *
 * Reads GET /api/v1/trends?country=USA&country=DEU ->
 *   { years: [2019, ..., 2026],
 *     series: [{country_iso, country_name, median_ppp_usd: [...], median_usd: [...],
 *               remote_flexible_pct: [...], stack_adoption_pct: [...],
 *               sample_sizes: {<metric>: [...]}}],
 *     global: {same fields, country_name "Global"},
 *     stack_label: "Python" }
 *   Every list has one value per year; null means "not asked" or "fewer than min_n answers";
 *   `sample_sizes` has the answer count behind each metric.
 */

import { $, esc, apiGet, toParams, getState, writeStateToUrl, initGlobalShell, handleApiError, setProvenance, setPressed, loadCatalog, countryPicker } from "./state.js";
import { setChart, setEmpty, baseOption, onThemeChange, formatK, formatN, toK, T, cat, val, leg, kAxis } from "./charts.js";

const DEFAULT_COUNTRIES = ["USA", "DEU", "GBR", "CAN", "NLD"];
const FIELD = { ppp: "median_ppp_usd", usd: "median_usd", remote: "remote_flexible_pct", adopt: "stack_adoption_pct" };
let metric = "ppp";
let data = null;
let controller = null;

const isPct = () => metric === "remote" || metric === "adopt";
const fmt = (v) => (v == null ? "—" : isPct() ? Number(v).toFixed(1) + "%" : formatK(v * 1000));

async function load() {
  if (controller) controller.abort();
  controller = new AbortController();
  try {
    data = await apiGet("/trends", toParams({ country: true, weights: false }), controller.signal);
  } catch (err) {
    handleApiError(err);
    return;
  }
  setProvenance(data.provenance);
  render();
}

function seriesList() {
  const order = getState().country;
  const byIso = Object.fromEntries((data.series || []).map((s) => [s.country_iso, s]));
  const list = order.map((iso) => byIso[iso]).filter(Boolean);
  if (data.global) list.push({ ...data.global, country_iso: "GLOBAL", country_name: data.global.country_name || "Global" });
  return list;
}

function valuesOf(s) {
  const raw = s[FIELD[metric]] || [];
  return raw.map((v) => (v == null ? null : isPct() ? +Number(v).toFixed(1) : toK(v)));
}

function render() {
  if (!data) return;
  const years = data.years || [];
  const list = seriesList();
  if (!years.length || !list.length) {
    setEmpty("c-trend", true, "No trend data for these countries", "Try other countries or fewer filters.");
    $("yoy-head").innerHTML = "";
    $("yoy-rows").innerHTML = '<tr><td>No data.</td></tr>';
    return;
  }
  const values = list.map(valuesOf);
  const counts = list.map((s) => (s.sample_sizes || {})[FIELD[metric]] || []);
  const minN = getState().min_n;
  setChart("c-trend", {
    grid: { left: 8, right: 16, top: 10, bottom: 40, containLabel: true },
    legend: leg(),
    tooltip: { ...baseOption().tooltip, trigger: "axis", valueFormatter: (v) => (v == null ? "no data" : fmt(v)) },
    xAxis: cat(years.map(String), { boundaryGap: false }),
    yAxis: val(isPct() ? { max: 100, axisLabel: { color: T.mut, formatter: "{value}%" } } : { axisLabel: { color: T.mut, ...kAxis } }),
    series: list.map((s, i) => {
      const global = s.country_iso === "GLOBAL";
      return {
        type: "line", name: s.country_name, connectNulls: false, symbolSize: 7,
        lineStyle: { width: global ? 2 : 3, type: global ? "dashed" : "solid" },
        itemStyle: { color: global ? T.mut : T.pal[i % T.pal.length] },
        emphasis: { focus: "series" }, data: values[i],
      };
    }),
  });

  const stack = data.stack_label || (getState().lang.length ? getState().lang.join(", ") : "the selected stack");
  $("yoy-q").textContent = metric === "adopt"
    ? `Share of developers using ${stack} · change from the year before · answers behind it`
    : "Value, change from the year before, and answers behind it";
  $("yoy-head").innerHTML = "<tr><th>Year</th>" + list.map((s) => `<th class="n">${esc(s.country_name)}</th>`).join("") + "<th>Notes</th></tr>";
  $("yoy-rows").innerHTML = years.map((year, j) => {
    const cells = list.map((s, i) => {
      const v = values[i][j];
      const n = counts[i][j];
      if (v == null) return `<td class="n">—<small>${n ? `only n=${formatN(n)}` : "no data"}</small></td>`;
      const prev = j ? values[i][j - 1] : null;
      let delta = "";
      if (prev != null && prev !== 0) {
        const d = isPct() ? +(v - prev).toFixed(1) : Math.round((v / prev - 1) * 100);
        const unit = isPct() ? " pts" : "%";
        delta = d === 0 ? ` <span>=0${unit}</span>` : ` <span class="${d > 0 ? "up" : "dn"}">${d > 0 ? "▲" : "▼"}${Math.abs(d)}${unit}</span>`;
      }
      return `<td class="n">${fmt(v)}${delta}<small>n=${formatN(n)}</small></td>`;
    }).join("");
    const empty = values.every((v) => v[j] == null);
    const asked = counts.some((c) => c[j] > 0);
    const missing = metric === "remote" ? "Remote work not asked this year" : "No answers this year";
    const note = !empty ? "" : asked ? `Fewer than ${formatN(minN)} answers` : missing;
    return `<tr><td>${year}</td>${cells}<td><small style="display:inline">${note}</small></td></tr>`;
  }).join("");
}

/** Start the Trends page. */
export async function initTrendsPage() {
  const ok = initGlobalShell(() => load());
  if (!ok) return;
  $("tr-k").addEventListener("click", (e) => {
    const b = e.target.closest("button[data-k]");
    if (!b) return;
    metric = b.dataset.k;
    setPressed("tr-k", "k", metric);
    render();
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
    let pick = DEFAULT_COUNTRIES.filter((iso) => known.has(iso));
    if (!pick.length) pick = countries.slice(0, 3).map((c) => c.iso);
    writeStateToUrl({ country: pick });
  }
  countryPicker("tr-pick", countries, () => getState().country, (v) => writeStateToUrl({ country: v }), 1, 5, "tr-msg", () => load());
  await load();
}

initTrendsPage();
