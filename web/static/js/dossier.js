/**
 * Slide-over Country Career Dossier drawer controller (web/static/js/dossier.js).
 * The Ranker passes a one-sentence explanation of the country's ranking; other pages pass none.
 *
 * Reads GET /api/v1/countries/{iso} -> CountryDossier (domain/models.py):
 *   country_iso, country_name, ppp_price_ratio, ppp_source_year, happiness_score, happiness_source_year,
 *   overall_salary (SalaryStats), remote_breakdown {remote, hybrid, in_person} in %,
 *   by_experience_band [{exp_band, label?, salary: SalaryStats}],
 *   top_roles [RoleBreakdownRow], top_languages [{language, share_pct}], by_education [...]
 */

import { $, esc, apiGet, toParams, getState, handleApiError, EXP_LABELS } from "./state.js";
import { setChart, disposeChart, onThemeChange, salaryOf, formatK, formatN, formatPct, formatIqr, toK, T, cat, val, leg, vbar, kAxis } from "./charts.js";

let lastFocus = null;
let current = null;
let requestId = 0;

function drawer() {
  return $("country-dossier-drawer");
}

function renderChart() {
  if (!current || !drawer().classList.contains("open")) return;
  const bands = current.by_experience_band || [];
  if (!bands.some((b) => salaryOf(b.salary, "ppp").median != null || salaryOf(b.salary, "nominal").median != null)) {
    setChart("c-exp", { title: { text: `No experience stage has ${formatN(getState().min_n)} salaries. Try a lower Min. answers.`, left: "center", top: "middle", textStyle: { color: T.mut, fontSize: 13, fontWeight: 400 } } });
    return;
  }
  const point = (b, mode) => {
    const s = salaryOf(b.salary, mode);
    return { value: toK(s.median), lo: s.p25, hi: s.p75, n: s.n };
  };
  const labels = bands.map((b) => b.label || EXP_LABELS[b.exp_band] || b.exp_band);
  setChart("c-exp", {
    grid: { left: 8, right: 8, top: 10, bottom: 40, containLabel: true },
    legend: leg(),
    tooltip: {
      trigger: "item",
      formatter: (p) => `${esc(labels[p.dataIndex])} · ${esc(p.seriesName)}: ${formatK(p.value * 1000)}<br>${formatIqr(p.data.lo, p.data.hi)} · n=${formatN(p.data.n)}`,
    },
    xAxis: cat(labels, { axisLabel: { color: T.mut, fontSize: 11, interval: 0, width: 90, overflow: "break" } }),
    yAxis: val({ axisLabel: { color: T.mut, ...kAxis } }),
    series: [vbar("Median PPP", bands.map((b) => point(b, "ppp")), T.acc), vbar("Median nominal", bands.map((b) => point(b, "nominal")), T.acc2)],
  });
}

function renderText(d) {
  const mode = getState().pay_mode;
  const overall = salaryOf(d.overall_salary, mode);
  $("d-name").textContent = d.country_name || d.country_iso;
  const parts = [];
  if (d.ppp_price_ratio != null) parts.push(`PPP price level ${Number(d.ppp_price_ratio).toFixed(2)}${d.ppp_source_year ? ` (${d.ppp_source_year})` : ""}`);
  if (d.happiness_score != null) parts.push(`Happiness ${Number(d.happiness_score).toFixed(2)}${d.happiness_source_year ? ` (${d.happiness_source_year})` : ""}`);
  parts.push(`n=${formatN(overall.n)} measured of ${formatN(overall.total)}`);
  $("d-sub").textContent = parts.join(" · ");

  const rb = d.remote_breakdown || {};
  const mix = [rb.remote, rb.hybrid, rb.in_person].map((v) => formatPct(v)).join(" · ");
  $("d-kpis").innerHTML = [
    ["Median pay", `${formatK(overall.median)} ${mode === "ppp" ? "PPP" : "USD"}`],
    ["Salary coverage", formatPct(overall.coverage)],
    ["Remote · hybrid · in-person", mix],
  ].map(([k, v]) => `<div class="card"><span class="note">${k}</span><b>${esc(v)}</b></div>`).join("");

  const roles = (d.top_roles || []).slice(0, 5);
  $("d-roles").innerHTML = roles.length
    ? roles.map((r) => `<tr><td>${esc(r.role)}</td><td class="n">${formatPct(r.share_pct)}</td></tr>`).join("")
    : '<tr><td colspan="2" class="note">No data.</td></tr>';
  const langs = (d.top_languages || []).slice(0, 5);
  $("d-langs").innerHTML = langs.length
    ? langs.map((l) => `<tr><td>${esc(l.language || l.name)}</td><td class="n">${formatPct(l.share_pct ?? l.pct)}</td></tr>`).join("")
    : '<tr><td colspan="2" class="note">No data.</td></tr>';
}

/** Fetch `/api/v1/countries/{countryIso}` and open the slide-over Career Dossier Drawer. */
export async function openCountryDossier(countryIso, why = "") {
  if (!countryIso) return;
  const id = ++requestId;
  let data;
  try {
    data = await apiGet(`/countries/${encodeURIComponent(countryIso)}`, toParams({ weights: false }));
  } catch (err) {
    handleApiError(err);
    return;
  }
  if (id !== requestId || !data) return;
  current = data;
  renderText(data);
  $("d-why").textContent = why;
  $("d-why").hidden = !why;
  if (!drawer().classList.contains("open")) lastFocus = document.activeElement;
  $("scrim").hidden = false;
  drawer().classList.add("open");
  drawer().setAttribute("aria-hidden", "false");
  $("d-close").focus();
  requestAnimationFrame(renderChart);
}

/** Close the Country Career Dossier Drawer and restore focus. */
export function closeCountryDossier() {
  if (!drawer().classList.contains("open")) return;
  $("scrim").hidden = true;
  drawer().classList.remove("open");
  drawer().setAttribute("aria-hidden", "true");
  disposeChart("c-exp");
  current = null;
  if (lastFocus && lastFocus.focus) lastFocus.focus();
}

$("d-close").addEventListener("click", closeCountryDossier);
$("scrim").addEventListener("click", closeCountryDossier);
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape") closeCountryDossier();
});
onThemeChange(renderChart);
