/**
 * Career Role, Tech Stack, Degree Payoff & Market Analytics Lab controller (web/static/js/page_analytics.js).
 * - Global vs. single-country scope (charts 8–11); chart 12 always compares countries.
 *
 * Reads (each endpoint gets the profile filters, plus country_iso when one country is chosen):
 *   GET /api/v1/analytics/roles             -> { roles: [RoleBreakdownRow] }
 *   GET /api/v1/analytics/languages         -> { languages: [{language, entry_level_n, median_ppp_usd, median_usd, n,
 *                                                           n_measured, n_measured_ppp}] }
 *   GET /api/v1/analytics/experience-density-> { currency_basis: "ppp" | "nominal", x_labels: [...], y_edges: [USD...], cells: [{x, y, count}],
 *                                                percentiles: {p25: [USD...], p50: [...], p75: [...]} }
 *   GET /api/v1/analytics/education         -> { degrees: [{ed_level, label, salary: SalaryStats,
 *                                                by_role: [{role, median_ppp_usd, n}]}] }
 *   GET /api/v1/analytics/remote-arbitrage  -> { countries: [{country_iso, country_name, in_person_median_ppp_usd,
 *                                                remote_median_ppp_usd, n_in_person, n_remote, remote_premium_pct}] }
 */

import { $, esc, apiGet, toParams, getState, initGlobalShell, handleApiError, setPressed, loadCatalog } from "./state.js";
import { setChart, setEmpty, baseOption, onThemeChange, salaryOf, unitOf, formatK, formatN, formatPct, formatIqr, toK, T, cat, val, leg, hbar, vbar, kAxis } from "./charts.js";

const DEGREE_LABELS = { bachelors: "Bachelor's", masters: "Master's", doctoral: "Doctoral", non_degree: "Self-Taught", professional: "Associate" };
const ROLE_SHORT = {
  "Full-Stack Developer": "Full-Stack",
  "Backend Developer": "Backend",
  "Frontend Developer": "Frontend",
  "Mobile Developer": "Mobile",
  "AI / ML & Data Scientist": "AI / ML",
  "Data Engineer": "Data Eng.",
  "Data / Business Analyst": "Data Analyst",
  "DevOps / Cloud / SRE": "DevOps / Cloud",
  "Desktop / Enterprise Developer": "Desktop",
  "Embedded / Systems Developer": "Embedded",
  "QA / Test Engineer": "QA / Test",
  "Security Professional": "Security",
  "Game / Graphics Developer": "Game / Graphics",
  "Engineering Manager / Architect": "Eng. Manager",
};
const shortRole = (r) => ROLE_SHORT[r] || r;
let scope = "global";
let countryIso = "";
let eduView = "all";
let results = {};
let controller = null;

const errorOf = (r) => r.status === "rejected" && r.reason;

async function load() {
  if (controller) controller.abort();
  controller = new AbortController();
  const signal = controller.signal;
  const params = () => {
    const q = toParams({ weights: false });
    if (scope === "country" && countryIso) q.set("country_iso", countryIso);
    return q;
  };
  const calls = {
    roles: apiGet("/analytics/roles", params(), signal),
    langs: apiGet("/analytics/languages", params(), signal),
    heat: apiGet("/analytics/experience-density", params(), signal),
    edu: apiGet("/analytics/education", params(), signal),
    arb: apiGet("/analytics/remote-arbitrage", toParams({ weights: false }), signal),
  };
  const keys = Object.keys(calls);
  const settled = await Promise.allSettled(Object.values(calls));
  if (signal.aborted) return;
  const firstError = settled.map(errorOf).find((e) => e && e.name !== "AbortError" && [0, 422, 503].includes(e.status));
  if (firstError) {
    handleApiError(firstError);
    return;
  }
  results = {};
  settled.forEach((r, i) => {
    results[keys[i]] = r.status === "fulfilled" ? r.value : null;
    if (r.status === "rejected") console.error(r.reason);
  });
  render();
}

function render() {
  const sc = scope === "country" && countryIso ? $("an-country").selectedOptions[0]?.textContent || countryIso : null;
  $("an-scope-note").textContent = sc ? `Charts 8–11 use only developers in ${sc}.` : "Charts 8–11 use every country in the survey.";
  const unit = unitOf(getState().pay_mode);
  $("roles-q").textContent = `X = share of new grads · Y = median pay (${unit}) · bubble = answers`;
  $("langs-q").textContent = `Y = median pay (${unit}) · dashed medians split languages into four quadrants`;
  $("heat-q").textContent = `Pay in ${unitOf(results.heat && results.heat.currency_basis)} · stronger colour = more developers · lines are p25, p50, p75`;
  drawRoles();
  drawLangs();
  drawHeat();
  drawEdu();
  drawArb();
}

const failed = (id) => setEmpty(id, true, "This chart could not load", "Try again in a moment, or change the filters.");

/* ---------- 8 Job role decision matrix ---------- */

function drawRoles() {
  const r = results.roles;
  if (!r) return failed("c-roles");
  const roles = (r.roles || []).filter((x) => x.entry_level_share_pct != null && x.salary);
  if (!roles.length) return setEmpty("c-roles", true, (r.roles || []).length ? "No new grads answered in this selection" : "No job roles match these filters");
  const mode = getState().pay_mode;
  const points = roles.map((x) => {
    const s = salaryOf(x.salary, mode);
    return { name: x.role, value: [+Number(x.entry_level_share_pct).toFixed(1), toK(s.median), x.n_total], lo: s.p25, hi: s.p75, rm: x.remote_flexible_pct, tl: (x.top_languages || []).join(", ") };
  }).filter((p) => p.value[1] != null);
  if (!points.length) return setEmpty("c-roles", true, `No role has ${formatN(getState().min_n)} salaries here`);
  const maxN = Math.max(...points.map((p) => p.value[2] || 0), 1);
  setChart("c-roles", {
    grid: { left: 12, right: 34, top: 34, bottom: 34, containLabel: true },
    tooltip: { ...baseOption().tooltip, trigger: "item", formatter: (p) => `<b>${esc(p.name)}</b><br>${formatK(p.value[1] * 1000)} median (${formatIqr(p.data.lo, p.data.hi)})<br>${formatPct(p.value[0], 1)} new grads · n=${formatN(p.value[2])}<br>Remote flexible ${formatPct(p.data.rm)}${p.data.tl ? " · " + esc(p.data.tl) : ""}` },
    xAxis: val({ name: "Share of new grads in this role (%)", nameLocation: "middle", nameGap: 26, nameTextStyle: { color: T.mut } }),
    yAxis: val({ scale: true, axisLabel: { color: T.mut, ...kAxis } }),
    series: [{ type: "scatter", data: points, symbolSize: (d) => 10 + 34 * Math.sqrt((d[2] || 0) / maxN),
      itemStyle: { color: T.acc, opacity: 0.72, borderColor: T.bg, borderWidth: 1.5 },
      label: { show: true, position: "top", fontSize: 10, color: T.ink, formatter: (p) => shortRole(p.name) }, labelLayout: { hideOverlap: true }, emphasis: { scale: 1.15 } }],
  });
}

/* ---------- 9 Language quadrant ---------- */

function drawLangs() {
  const r = results.langs;
  if (!r) return failed("c-langs");
  const mode = getState().pay_mode;
  const pts = (r.languages || []).map((l) => ({ name: l.language || l.name, value: [l.entry_level_n, toK(mode === "nominal" ? l.median_usd : l.median_ppp_usd)] }))
    .filter((p) => p.value[0] > 0 && p.value[1] != null);
  if (!pts.length) return setEmpty("c-langs", true, "No language used by new grads has enough salaries here");
  const median = (a) => {
    const s = [...a].sort((x, y) => x - y);
    return s[Math.floor(s.length / 2)];
  };
  const mx = median(pts.map((p) => p.value[0]));
  const my = median(pts.map((p) => p.value[1]));
  setChart("c-langs", {
    grid: { left: 12, right: 84, top: 24, bottom: 34, containLabel: true },
    tooltip: { ...baseOption().tooltip, trigger: "item", formatter: (p) => `<b>${esc(p.name)}</b>: ${formatK(p.value[1] * 1000)} · ${formatN(p.value[0])} new grads` },
    xAxis: val({ type: "log", name: "New-grad answers using it (log scale)", nameLocation: "middle", nameGap: 26, nameTextStyle: { color: T.mut } }),
    yAxis: val({ scale: true, axisLabel: { color: T.mut, ...kAxis } }),
    graphic: [["High pay · many new grads", "right", "top"], ["Niche · high pay", "left", "top"], ["Common · lower pay", "right", "bottom"], ["Niche · lower pay", "left", "bottom"]]
      .map(([t, h, v]) => ({ type: "text", [h]: h === "left" ? 90 : 84, [v]: v === "top" ? 6 : 62, style: { text: t, fill: T.mut, fontSize: 11 } })),
    series: [{ type: "scatter", data: pts, symbolSize: 13,
      itemStyle: { color: (p) => (p.value[0] >= mx && p.value[1] >= my ? T.acc : T.mut) },
      label: { show: true, position: "right", fontSize: 11, color: T.ink, formatter: "{b}" }, labelLayout: { hideOverlap: true },
      markLine: { silent: true, symbol: "none", lineStyle: { type: "dashed", color: T.ink, opacity: 0.45 }, label: { show: false }, data: [{ xAxis: mx }, { yAxis: my }] } }],
  });
}

/* ---------- 10 Experience x salary density ---------- */

function drawHeat() {
  const r = results.heat;
  if (!r) return failed("c-heat");
  const xLabels = r.x_labels || [];
  const edges = (r.y_edges || []).map(toK);
  const cells = (r.cells || []).map((c) => (Array.isArray(c) ? { x: c[0], y: c[1], count: c[2] } : c)).filter((c) => c.count > 0 && edges[c.y + 1] != null);
  if (!xLabels.length || !cells.length) {
    $("pct").textContent = "";
    return setEmpty("c-heat", true, "Not enough salaries for a density map");
  }
  const data = cells.map((c) => [c.x, edges[c.y], edges[c.y + 1], c.count]);
  const maxCount = Math.max(...data.map((d) => d[3]));
  const pc = r.percentiles || {};
  const line = (key, name, colour, type) => ({ type: "line", name, data: (pc[key] || []).map(toK), symbol: "none", lineStyle: { width: 2.5, color: colour, type }, itemStyle: { color: colour } });
  setChart("c-heat", {
    grid: { left: 12, right: 16, top: 10, bottom: 70, containLabel: true },
    tooltip: { ...baseOption().tooltip, trigger: "item", formatter: (p) => (p.seriesType === "custom"
      ? `${esc(xLabels[p.value[0]])} yrs · ${formatK(p.value[1] * 1000)}–${formatK(p.value[2] * 1000)}: ${formatN(p.value[3])} developers`
      : `${esc(p.seriesName)} at ${esc(xLabels[p.dataIndex])} yrs: ${formatK(p.value * 1000)}`) },
    visualMap: { type: "continuous", min: 0, max: maxCount, dimension: 3, seriesIndex: 0, orient: "horizontal", left: "center", bottom: 0, itemWidth: 12, itemHeight: 220,
      text: ["Many", "Few"], textStyle: { color: T.ink }, inRange: { color: [T.lo, T.hi] }, hoverLink: true },
    xAxis: cat(xLabels, { name: "Years of experience", nameLocation: "middle", nameGap: 26, nameTextStyle: { color: T.mut } }),
    yAxis: val({ min: edges[0] ?? 0, max: edges[edges.length - 1], axisLabel: { color: T.mut, ...kAxis } }),
    series: [
      { type: "custom", data, encode: { x: 0, y: [1, 2], tooltip: [3] }, renderItem: (params, api) => {
        const x = api.value(0);
        const top = api.coord([x, api.value(2)]);
        const bottom = api.coord([x, api.value(1)]);
        const w = api.size([1, 0])[0];
        return { type: "rect", shape: { x: top[0] - w / 2 + 1, y: top[1] + 1, width: w - 2, height: Math.max(0, bottom[1] - top[1] - 2), r: 3 }, style: { fill: api.visual("color") } };
      } },
      line("p25", "p25", T.acc2, "dashed"),
      line("p50", "p50 (median)", T.ink, "solid"),
      line("p75", "p75", T.acc2, "dashed"),
    ],
  });
  const first = (k) => (pc[k] || [])[0];
  $("pct").textContent = first("p50") != null
    ? `Percentile summary: newest grads (${xLabels[0]} yrs) p25 ${formatK(first("p25"))} · median ${formatK(first("p50"))} · p75 ${formatK(first("p75"))}.`
    : "";
}

/* ---------- 11 Degree payoff ---------- */

function drawEdu() {
  const r = results.edu;
  if (!r) return failed("c-edu");
  const degrees = (r.degrees || []).filter((d) => d.salary);
  if (!degrees.length) return setEmpty("c-edu", true, "No degree data for these filters");
  const hasPay = (d) => salaryOf(d.salary, "ppp").median != null || salaryOf(d.salary, "nominal").median != null;
  if (!degrees.some(hasPay)) return setEmpty("c-edu", true, `No degree has ${formatN(getState().min_n)} salaries here`);
  const label = (d) => d.label || DEGREE_LABELS[d.ed_level] || d.ed_level;
  if (eduView === "all") {
    $("edu-q").textContent = "Median PPP and nominal by highest degree · n and IQR in the tooltip";
    const bar = (mode) => degrees.map((d) => {
      const s = salaryOf(d.salary, mode);
      return { value: toK(s.median), lo: s.p25, hi: s.p75, n: s.n };
    });
    setChart("c-edu", {
      grid: { left: 8, right: 8, top: 10, bottom: 40, containLabel: true },
      legend: leg(),
      tooltip: { ...baseOption().tooltip, trigger: "item", formatter: (p) => `${esc(label(degrees[p.dataIndex]))} · ${esc(p.seriesName)}: ${formatK(p.value * 1000)}<br>${formatIqr(p.data.lo, p.data.hi)} · n=${formatN(p.data.n)}` },
      xAxis: cat(degrees.map(label), { axisLabel: { color: T.ink, fontSize: 12, interval: 0, width: 96, overflow: "break" } }),
      yAxis: val({ min: 0, axisLabel: { color: T.mut, ...kAxis } }),
      series: [vbar("Median PPP", bar("ppp"), T.acc), vbar("Median nominal", bar("nominal"), T.acc2)],
    });
    return;
  }
  $("edu-q").textContent = "Median PPP by degree inside the five largest job roles";
  const size = {};
  degrees.forEach((d) => (d.by_role || []).forEach((x) => (size[x.role] = (size[x.role] || 0) + (x.n || 0))));
  const roles = Object.keys(size).sort((a, b) => size[b] - size[a]).slice(0, 5);
  if (!roles.length) return setEmpty("c-edu", true, "No role breakdown for these filters");
  setChart("c-edu", {
    grid: { left: 8, right: 8, top: 10, bottom: 72, containLabel: true },
    legend: leg(),
    tooltip: { ...baseOption().tooltip, trigger: "axis", axisPointer: { type: "shadow" }, valueFormatter: (v) => (v == null ? "—" : formatK(v * 1000)) },
    xAxis: cat(roles.map(shortRole), { axisLabel: { color: T.ink, fontSize: 12, interval: 0 } }),
    yAxis: val({ min: 0, axisLabel: { color: T.mut, ...kAxis } }),
    series: degrees.map((d, i) => {
      const map = Object.fromEntries((d.by_role || []).map((x) => [x.role, x.median_ppp_usd]));
      return vbar(label(d), roles.map((role) => toK(map[role])), T.pal[i % T.pal.length], { barMaxWidth: 16 });
    }),
  });
}

/* ---------- 12 Remote arbitrage ---------- */

function drawArb() {
  const r = results.arb;
  if (!r) return failed("c-arb");
  const rows = (r.countries || []).filter((x) => x.in_person_median_ppp_usd != null && x.remote_median_ppp_usd != null)
    .map((x) => ({ ...x, premium: x.remote_premium_pct ?? (100 * (x.remote_median_ppp_usd / x.in_person_median_ppp_usd - 1)) }))
    .sort((a, b) => b.premium - a.premium);
  if (!rows.length) return setEmpty("c-arb", true, "Not enough remote and in-person salaries to compare");
  setChart("c-arb", {
    grid: { left: 8, right: 48, top: 6, bottom: 40, containLabel: true },
    legend: leg(),
    tooltip: { ...baseOption().tooltip, trigger: "axis", axisPointer: { type: "shadow" }, formatter: (ps) => {
      const x = rows[ps[0].dataIndex];
      return `<b>${esc(x.country_name)}</b><br>In-person ${formatK(x.in_person_median_ppp_usd)} · n=${formatN(x.n_in_person)}<br>Fully remote ${formatK(x.remote_median_ppp_usd)} · n=${formatN(x.n_remote)}<br>Remote premium ${x.premium >= 0 ? "+" : ""}${Math.round(x.premium)}%`;
    } },
    xAxis: val({ min: 0, axisLabel: { color: T.mut, ...kAxis } }),
    yAxis: cat(rows.map((x) => x.country_name), { inverse: true, axisLabel: { color: T.ink, fontSize: 12 } }),
    series: [
      hbar("In-person", rows.map((x) => toK(x.in_person_median_ppp_usd)), T.mut, { barMaxWidth: 12 }),
      hbar("Fully remote", rows.map((x) => toK(x.remote_median_ppp_usd)), T.acc, { barMaxWidth: 12,
        label: { show: true, position: "right", fontSize: 11, fontWeight: 700, color: T.ink, formatter: (p) => `${rows[p.dataIndex].premium >= 0 ? "+" : ""}${Math.round(rows[p.dataIndex].premium)}%` } }),
    ],
  });
  const fig = $("c-arb").parentElement;
  fig.style.height = Math.max(300, rows.length * 34 + 70) + "px";
}

/* ---------- Start ---------- */

/** Start the Analytics Lab page. */
export async function initAnalyticsPage() {
  const ok = initGlobalShell(() => load());
  if (!ok) return;
  $("an-scope").addEventListener("click", (e) => {
    const b = e.target.closest("button[data-k]");
    if (!b) return;
    scope = b.dataset.k;
    setPressed("an-scope", "k", scope);
    $("an-cwrap").hidden = scope !== "country";
    countryIso = scope === "country" ? $("an-country").value : "";
    load();
  });
  $("an-country").addEventListener("change", () => {
    countryIso = $("an-country").value;
    load();
  });
  $("edu-k").addEventListener("click", (e) => {
    const b = e.target.closest("button[data-k]");
    if (!b) return;
    eduView = b.dataset.k;
    setPressed("edu-k", "k", eduView);
    drawEdu();
  });
  onThemeChange(render);

  loadCatalog()
    .then((cat) => {
      $("an-country").innerHTML = cat.countries.map((c) => `<option value="${esc(c.iso)}">${esc(c.name)}</option>`).join("");
      if (cat.countries.some((c) => c.iso === "DEU")) $("an-country").value = "DEU";
    })
    .catch(() => {
      $("an-scope").querySelector('[data-k="country"]').disabled = true;
    });
  await load();
}

initAnalyticsPage();
