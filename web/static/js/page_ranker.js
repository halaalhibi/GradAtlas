/**
 * Personal Country Ranker view controller (web/static/js/page_ranker.js).
 * - Priority list (drag, arrows, sliders), PPP <-> Nominal toggle and student presets.
 * - Fetches /api/v1/rankings and draws the leaderboard bar race, world map and PPP reality check.
 * - Sortable country table, CSV export and the "Countries not ranked" panels.
 *
 * Reads GET /api/v1/rankings ->
 *   { ranked: [CountryRankRow], suppressed: [SuppressedCountryRow], provenance: ProvenanceSummary,
 *     global_salary: SalaryStats (optional, for the KPI strip) }
 */

import { $, esc, loadCatalog, apiGet, apiUrl, toParams, getState, writeStateToUrl, initGlobalShell, handleApiError, setProvenance, setPressed, flash } from "./state.js";
import { setChart, getOrCreateChart, baseOption, setEmpty, onThemeChange, salaryOf, formatK, formatN, formatPct, formatIqr, toK, mapName, T, cat, val, leg, hbar, kAxis } from "./charts.js";
import { openCountryDossier } from "./dossier.js";

const LABEL = { pay: "Salary", qol: "Quality of life", demand: "Job demand", remote: "Remote work" };
const SHORT = { pay: "Pay", qol: "QoL", demand: "Demand", remote: "Remote" };
const PRESETS = [
  [["pay", 45], ["qol", 25], ["demand", 15], ["remote", 15], "ppp"],
  [["pay", 65], ["qol", 20], ["demand", 10], ["remote", 5], "ppp"],
  [["pay", 70], ["qol", 15], ["demand", 10], ["remote", 5], "nominal"],
  [["remote", 35], ["pay", 30], ["qol", 25], ["demand", 10], "ppp"],
];

let prio = [];
let data = null;
let mapMetric = "score";
let sortKey = "score";
let sortDir = -1;
let controller = null;
let timer = null;
let raceOrder = [];
let prevRank = {};
let moves = {};
let moveTimer = null;

/* ---------- Priorities ---------- */

function prioFromState() {
  const s = getState();
  const order = ["pay", "qol", "demand", "remote"];
  prio = order.map((k) => [k, s[k + "_weight"]]).sort((a, b) => b[1] - a[1] || order.indexOf(a[0]) - order.indexOf(b[0]));
}

function savePrio() {
  writeStateToUrl(Object.fromEntries(prio.map(([k, w]) => [k + "_weight", w])));
}

function drawPrio() {
  $("prio").innerHTML = prio
    .map(
      ([k, w], i) => `<li draggable="true" data-i="${i}"><span aria-hidden="true" style="color:var(--mut)">⋮⋮</span><span${k === "demand" ? ' title="How many matching developers answered from that country (log scale)"' : ""}>${LABEL[k]}</span><span class="w">${w}%</span><span class="row" style="gap:4px"><button type="button" data-u="${i}" aria-label="Move ${LABEL[k]} up">↑</button><button type="button" data-d="${i}" aria-label="Move ${LABEL[k]} down">↓</button></span><input type="range" min="0" max="100" step="5" value="${w}" data-s="${i}" draggable="false" aria-label="${LABEL[k]} weight"></li>`,
    )
    .join("");
}

function move(from, to) {
  if (to < 0 || to > 3 || from === to) return;
  const weights = prio.map((p) => p[1]);
  const [item] = prio.splice(from, 1);
  prio.splice(to, 0, item);
  prio.forEach((p, i) => (p[1] = weights[i]));
  drawPrio();
  savePrio();
  refresh();
}

function bindPriorities() {
  const ol = $("prio");
  let dragIndex = null;
  ol.addEventListener("input", (e) => {
    const r = e.target.closest("input[data-s]");
    if (!r) return;
    const i = +r.dataset.s;
    if (prio.every((p, j) => (j === i ? +r.value === 0 : p[1] === 0))) {
      r.value = 5;
      flash("At least one priority must be above 0.", false);
    }
    prio[i][1] = +r.value;
    r.closest("li").querySelector(".w").textContent = r.value + "%";
    savePrio();
    refresh(250);
  });
  ol.addEventListener("pointerdown", (e) => {
    const r = e.target.closest("input[data-s]");
    if (!r) return;
    const li = r.closest("li");
    li.draggable = false;
    const back = () => {
      li.draggable = true;
      window.removeEventListener("pointerup", back);
    };
    window.addEventListener("pointerup", back);
  }, true);
  ol.addEventListener("click", (e) => {
    const b = e.target.closest("button");
    if (!b) return;
    if (b.dataset.u != null) move(+b.dataset.u, +b.dataset.u - 1);
    if (b.dataset.d != null) move(+b.dataset.d, +b.dataset.d + 1);
  });
  ol.addEventListener("pointerdown", (e) => {
    const li = e.target.closest("li");
    if (li && !e.target.closest("button, input")) li.classList.add("lift");
  });
  ["pointerup", "pointercancel", "pointerleave"].forEach((ev) => ol.addEventListener(ev, () => ol.querySelectorAll("li.lift").forEach((l) => l.classList.remove("lift"))));
  ol.addEventListener("dragstart", (e) => {
    const li = e.target.closest("li");
    if (!li) return;
    dragIndex = +li.dataset.i;
    li.classList.add("drag");
  });
  ol.addEventListener("dragend", (e) => {
    const li = e.target.closest("li");
    if (li) li.classList.remove("drag", "lift");
  });
  ol.addEventListener("dragover", (e) => e.preventDefault());
  ol.addEventListener("drop", (e) => {
    e.preventDefault();
    const li = e.target.closest("li");
    if (li && dragIndex != null) move(dragIndex, +li.dataset.i);
    dragIndex = null;
  });

  $("presets").addEventListener("click", (e) => {
    const b = e.target.closest("button[data-p]");
    if (!b) return;
    const p = PRESETS[+b.dataset.p];
    prio = p.slice(0, 4).map((x) => x.slice());
    writeStateToUrl({ pay_mode: p[4] });
    setPressed("paymode", "m", p[4]);
    drawPrio();
    savePrio();
    refresh();
  });
  $("paymode").addEventListener("click", (e) => {
    const b = e.target.closest("button[data-m]");
    if (!b) return;
    writeStateToUrl({ pay_mode: b.dataset.m });
    setPressed("paymode", "m", b.dataset.m);
    refresh();
  });
  $("caution").addEventListener("click", (e) => {
    const b = e.target.closest("button[data-c]");
    if (!b) return;
    writeStateToUrl({ cautious: b.dataset.c });
    setPressed("caution", "c", b.dataset.c);
    refresh();
  });
  $("metric").addEventListener("click", (e) => {
    const b = e.target.closest("button[data-k]");
    if (!b) return;
    mapMetric = b.dataset.k;
    setPressed("metric", "k", mapMetric);
    drawMap();
  });
  $("csv").addEventListener("click", () => {
    location.href = apiUrl("/rankings/export.csv");
  });
}

/* ---------- Data ---------- */

function openDossier(iso) {
  const row = ranked().find((r) => r.country_iso === iso);
  openCountryDossier(iso, row ? [whyText(row), homeText(row)].filter(Boolean).join(" ") : "");
}

const ranked = () => (data && (data.ranked || data.rankings || data.countries)) || [];
const suppressed = () => (data && data.suppressed) || [];
const payOf = (row) => salaryOf(row.salary, getState().pay_mode);

function refresh(delay = 0) {
  clearTimeout(timer);
  timer = setTimeout(load, delay);
}

async function load() {
  if (controller) controller.abort();
  controller = new AbortController();
  try {
    data = await apiGet("/rankings", toParams(), controller.signal);
  } catch (err) {
    handleApiError(err);
    return;
  }
  setProvenance(data.provenance);
  render();
  if (announceHome && home()) {
    announceHome = false;
    if (home().median_pay) flash(`Comparing with staying in ${homeName()}: see the map, the pay chart and the last table column.`);
    else flash(`Can't compare with ${homeName()} yet: ${homeShortfall().found}. Try to ${homeShortfall().fix}.`, false);
  }
}

function render() {
  if (!data) return;
  $("metric-home").hidden = !homeReady();
  if (!homeReady() && mapMetric === "home") mapMetric = "score";
  setPressed("metric", "k", mapMetric);
  drawKpi();
  drawRace();
  drawMap();
  drawPpp();
  drawTable();
  drawSuppressed();
}

/* ---------- KPI strip ---------- */

function drawKpi() {
  const rows = ranked();
  const prov = data.provenance || {};
  const unit = getState().pay_mode === "ppp" ? "PPP" : "nominal USD";
  const global = salaryOf(data.global_salary, getState().pay_mode);
  const total = prov.total_filtered_responses;
  const measured = prov.total_measured_salaries;
  const cards = [
    ["Eligible countries", formatN(rows.length), `of ${formatN(rows.length + suppressed().length)} with answers`],
    ["Matching developers", formatN(total), "after your filters"],
    ["Measured salaries", formatN(measured), total ? `${formatPct((100 * measured) / total)} gave pay` : ""],
    ["Global median", formatK(global.median), unit],
    home()
      ? [`Staying in ${homeName()}`, formatK(home().median_pay), home().median_pay ? `${unit} median · n=${formatN(home().n_measured)}` : `${homeShortfall().found} · ${homeShortfall().fix}`]
      : ["Global pooled mean", formatK(global.mean), unit + " · weighted by n"],
  ];
  $("kpi").innerHTML = cards.map(([k, v, h]) => `<div class="kc"><span>${k}</span><b>${esc(v)}</b><i>${esc(h)}</i></div>`).join("");
}

/* ---------- 1 Leaderboard (bar race) ---------- */

const WHY = { pay: "pay", qol: "quality of life", demand: "job demand", remote: "remote work" };
const listOf = (items) => (items.length < 2 ? items.join("") : `${items.slice(0, -1).join(", ")} and ${items.at(-1)}`);

/** One plain sentence explaining a country's place, from its pillar scores (0-100, relative to this ranking). */
function whyText(row) {
  const b = row.score_breakdown || {};
  const keys = Object.keys(WHY).filter((k) => b[k] != null);
  const strong = keys.filter((k) => b[k] >= 70).sort((x, y) => b[y] - b[x]).map((k) => WHY[k]);
  const weak = keys.filter((k) => b[k] <= 35).sort((x, y) => b[x] - b[y]).map((k) => WHY[k]);
  const parts = [];
  if (strong.length) parts.push(`Strong on ${listOf(strong)}`);
  if (weak.length) parts.push(`${strong.length ? "weaker" : "Weaker"} on ${listOf(weak)}`);
  if (!parts.length) parts.push("Close to the middle on every priority");
  if (b.remote == null) parts.push("no remote-work answers in these years");
  const n = payOf(row).n;
  if (n < 100) parts.push(`based on only ${formatN(n)} salaries, so treat it with caution`);
  return parts.join("; ") + ".";
}

function rangeOf(row) {
  const r = row.pay_median_range;
  return r && r[0] != null && r[0] !== r[1] ? ` · likely ${formatK(r[0])}–${formatK(r[1])}` : "";
}

/* ---------- Stay or go ---------- */

let homeNames = {};
let announceHome = false;
const home = () => (data && data.home && data.home.country_iso === getState().home ? data.home : null);
// The map view and table column need a home median; without one only the explanation is shown.
const homeReady = () => Boolean(home() && home().median_pay);
const homeName = () => (home() && (home().country_name || homeNames[home().country_iso])) || getState().home;

/** Why the home baseline is missing, with the filter change most likely to fix it. */
function homeShortfall() {
  const h = home();
  const n = h.n_measured;
  const fix = getState().exp_band ? "set Experience to Any" : "widen the Years range";
  const found = n ? `only ${formatN(n)} ${n === 1 ? "salary" : "salaries"}, ${formatN(getState().min_n)} needed` : "no salaries";
  return { found, fix };
}

/** Percent change in pay versus staying home, or null when either side has too few answers. */
function vsHome(row) {
  const h = home();
  const pay = payOf(row).median;
  return h && h.median_pay && pay != null ? Math.round((100 * pay) / h.median_pay - 100) : null;
}

const signed = (v, unit = "%") => `${v > 0 ? "+" : ""}${v}${unit}`;

/** Plain sentence comparing a country with staying home, for the tooltip and the profile. */
function homeText(row) {
  const h = home();
  if (!h) return "";
  if (!h.median_pay) {
    const { found, fix } = homeShortfall();
    return `Can't compare with staying in ${homeName()}: ${found} with these filters. Try to ${fix}.`;
  }
  if (row.country_iso === h.country_iso) return "This is your home country.";
  const parts = [`Compared with staying in ${homeName()}: pay ${signed(vsHome(row))}`];
  if (row.happiness_score != null && h.happiness_score != null) {
    const diff = row.happiness_score - h.happiness_score;
    parts.push(`happiness ${diff >= 0 ? "+" : "−"}${Math.abs(diff).toFixed(1)} points`);
  }
  let text = parts.join(", ") + ".";
  if (h.remote_median_pay) text += ` Working fully remote from ${homeName()} pays a median ${formatK(h.remote_median_pay)} (n=${formatN(h.n_remote)}).`;
  return text;
}

function bindHome() {
  const select = $("home");
  select.addEventListener("change", () => {
    writeStateToUrl({ home: select.value });
    // Show the comparison where people are looking: the map switches to "vs. home" while a home is chosen.
    mapMetric = select.value ? "home" : "score";
    announceHome = Boolean(select.value);
    refresh();
  });
  loadCatalog()
    .then((cat) => {
      homeNames = Object.fromEntries(cat.countries.map((c) => [c.iso, c.name]));
      select.insertAdjacentHTML("beforeend", cat.countries.map((c) => `<option value="${esc(c.iso)}">${esc(c.name)}</option>`).join(""));
      select.value = getState().home;
      // A code from a hand-edited link that is not in the data would leave the dropdown and the page disagreeing.
      if (getState().home && !homeNames[getState().home]) {
        select.value = "";
        writeStateToUrl({ home: "" });
        refresh();
      }
    })
    .catch(() => (select.disabled = true));
}

function cautionNote(row) {
  if (getState().cautious !== "1" || !row.pay_median_range || row.pay_scored_usd === payOf(row).median) return "";
  return `<br><i>Pay scored at ${formatK(row.pay_scored_usd)}, the low end of its likely range.</i>`;
}

function tooltipFor(row) {
  const s = payOf(row);
  const b = row.score_breakdown || {};
  const pillars = ["pay", "qol", "demand", "remote"].map((k) => `${SHORT[k]} ${b[k] != null ? Number(b[k]).toFixed(1) : "—"}`).join(" · ");
  return `<b>${esc(row.country_name)}</b> ${Number(row.composite_score).toFixed(1)}/100<br>${pillars}<br>Median ${formatK(s.median)}${rangeOf(row)} · ${formatIqr(s.p25, s.p75)}${cautionNote(row)}<br>${esc(whyText(row))}${home() ? "<br>" + esc(homeText(row)) : ""}<br>Coverage ${formatPct(s.coverage)} · n=${formatN(s.n)} · PPP ${row.ppp_source_year ?? "—"} · Happiness ${row.happiness_source_year ?? "—"}<br><i>Click to open profile</i>`;
}

function drawRace() {
  const rows = ranked();
  $("race-box").style.height = Math.max(260, rows.length * 32 + 50) + "px";
  if (!rows.length) {
    raceOrder = [];
    setEmpty("c-race", true);
    return;
  }
  const byIso = Object.fromEntries(rows.map((r) => [r.country_iso, r]));
  const rankNow = Object.fromEntries([...rows].sort((a, b) => b.composite_score - a.composite_score).map((r, i) => [r.country_iso, i]));
  moves = {};
  for (const iso of Object.keys(rankNow)) if (prevRank[iso] != null) moves[iso] = prevRank[iso] - rankNow[iso];
  prevRank = rankNow;

  const sameSet = raceOrder.length === rows.length && raceOrder.every((iso) => byIso[iso]);
  const chart = getOrCreateChart("c-race");
  if (!chart) return;
  const label = (p) => {
    const row = byIso[raceOrder[p.dataIndex]];
    const d = moves[row.country_iso] || 0;
    return `${Number(p.value).toFixed(1)}  {n|n=${formatN(payOf(row).n)}}` + (d > 0 ? `  {up|▲${d}}` : d < 0 ? `  {dn|▼${-d}}` : "");
  };

  if (!sameSet) {
    raceOrder = rows.map((r) => r.country_iso);
    setEmpty("c-race", false);
    chart.setOption({
      ...baseOption(),
      grid: { left: 8, right: 110, top: 6, bottom: 24, containLabel: true },
      xAxis: val({ min: 0, max: 100 }),
      yAxis: cat(raceOrder.map((iso) => byIso[iso].country_name), {
        inverse: true, animationDuration: 300, animationDurationUpdate: 300, axisLine: { show: false },
        axisLabel: { color: T.ink, fontSize: 12, formatter: (name) => {
          const row = rows.find((r) => r.country_name === name);
          return row ? `${name}  {b|${row.country_iso}}` : name;
        }, rich: { b: { backgroundColor: T.acc, color: T.onacc, borderRadius: 10, padding: [4, 5], fontSize: 10, fontWeight: 800 } } },
      }),
      tooltip: { ...baseOption().tooltip, trigger: "item", formatter: (p) => tooltipFor(byIso[raceOrder[p.dataIndex]]) },
      animationDurationUpdate: 800,
      animationEasingUpdate: "cubicOut",
      series: [{
        type: "bar", realtimeSort: true, barWidth: "62%", cursor: "pointer",
        data: raceOrder.map((iso) => byIso[iso].composite_score),
        itemStyle: { color: T.acc, borderRadius: [0, 8, 8, 0] },
        label: { show: true, position: "right", valueAnimation: true, color: T.ink, fontWeight: 700, fontSize: 13, formatter: label,
          rich: { n: { color: T.mut, fontSize: 11, fontWeight: 400 }, up: { color: T.good, fontSize: 11, fontWeight: 700 }, dn: { color: T.bad, fontSize: 11, fontWeight: 700 } } },
      }],
    }, true);
    chart.off("click");
    chart.on("click", (p) => openDossier(raceOrder[p.dataIndex]));
  } else {
    chart.setOption({
      tooltip: { formatter: (p) => tooltipFor(byIso[raceOrder[p.dataIndex]]) },
      series: [{ data: raceOrder.map((iso) => byIso[iso].composite_score), label: { formatter: label } }],
    });
  }
  clearTimeout(moveTimer);
  if (Object.values(moves).some(Boolean)) {
    moveTimer = setTimeout(() => {
      moves = {};
      if (!chart.isDisposed()) chart.setOption({ series: [{ label: { formatter: label } }] });
    }, 2200);
  }
}

/* ---------- World map ---------- */

function drawMap() {
  const rows = ranked();
  if (!window.echarts || !window.echarts.getMap || !window.echarts.getMap("world")) {
    setEmpty("c-map", true, "The world map could not load", "The ranking table below still works.");
    return;
  }
  const valueOf = { score: (r) => r.composite_score, pay: (r) => toK(payOf(r).median), happy: (r) => r.happiness_score, home: vsHome }[mapMetric];
  let points = rows.map((r) => ({ name: mapName(r.country_name), value: valueOf(r), iso: r.country_iso })).filter((p) => p.value != null);
  const homeRegion = mapMetric === "home" ? mapName(homeName()) : null;
  $("map-q").textContent = homeRegion
    ? `Median pay compared with staying in ${homeName()}, which is highlighted in its own colour`
    : "Hover a country and the scale points to its value";
  if (homeRegion) points = points.filter((p) => p.iso !== home().country_iso);
  const values = points.map((p) => p.value);
  const sorted = [...rows].sort((a, b) => b.composite_score - a.composite_score).map((r) => r.country_iso);
  const fmt = { score: (v) => `${Number(v).toFixed(1)} / 100`, pay: (v) => `${formatK(v * 1000)} median`, happy: (v) => `${Number(v).toFixed(2)} / 10`,
    home: (v) => `${signed(v)} pay vs. staying in ${esc(homeName())}` }[mapMetric];
  const chart = setChart("c-map", {
    geo: { map: "world", roam: false, boundingCoords: [[-170, 84], [190, -58]], itemStyle: { areaColor: T.line, borderColor: T.bg, borderWidth: 0.6 },
      regions: homeRegion ? [{ name: homeRegion, itemStyle: { areaColor: T.pal[2], borderColor: T.ink, borderWidth: 1.2 } }] : [],
      emphasis: { label: { show: false }, itemStyle: { areaColor: T.acc2 } }, select: { disabled: true } },
    tooltip: { ...baseOption().tooltip, trigger: "item", formatter: (p) => {
      if (homeRegion && p.name === homeRegion) return `${esc(p.name)}: your home country`;
      if (!p.data || p.value == null || Number.isNaN(p.value)) return `${esc(p.name)}: not ranked`;
      const k = sorted.indexOf(p.data.iso);
      return `${esc(p.name)}: ${fmt(p.value)}` + (k >= 0 ? `<br><span style="opacity:.75">#${k + 1} of ${sorted.length} in your ranking</span>` : "");
    } },
    visualMap: homeRegion
      ? { type: "piecewise", orient: "horizontal", left: "center", bottom: 0, itemWidth: 14, itemHeight: 12, textStyle: { color: T.ink },
          inRange: { color: [T.lo, T.hi] },
          pieces: [
            { lt: 0, label: "Less than home", color: T.bad },
            { gte: 0, lt: 50, label: "Up to +50%" },
            { gte: 50, lt: 100, label: "+50% to +100%" },
            { gte: 100, label: "More than double" },
          ] }
      : { type: "continuous", min: values.length ? Math.floor(Math.min(...values)) : 0, max: values.length ? Math.ceil(Math.max(...values)) : 100,
      orient: "horizontal", left: "center", bottom: 0, itemWidth: 12, itemHeight: 260, text: ["Higher", "Lower"], textStyle: { color: T.ink },
      inRange: { color: [T.lo, T.hi] }, calculable: false, hoverLink: true },
    series: [{ type: "map", geoIndex: 0, data: points }],
  });
  if (chart) {
    chart.off("click");
    chart.on("click", (p) => {
      if (p.data && p.data.iso) openDossier(p.data.iso);
    });
  }
}

/* ---------- 2 Nominal vs PPP ---------- */

function drawPpp() {
  const rows = [...ranked()].sort((a, b) => b.composite_score - a.composite_score).slice(0, 15);
  if (!rows.length) {
    setEmpty("c-ppp", true);
    return;
  }
  const h = home();
  const line = h && h.median_pay ? { silent: true, symbol: "none", lineStyle: { type: "dashed", color: T.bad, width: 2 },
    label: { formatter: `Staying in ${homeName()}: ${formatK(h.median_pay)}`, position: "start", distance: 6, color: T.ink, fontWeight: 700, backgroundColor: T.bg, padding: [2, 6], borderRadius: 4 },
    data: [{ xAxis: toK(h.median_pay) }] } : undefined;
  const homeSeries = getState().pay_mode === "ppp" ? 1 : 0;
  $("ppp-q").textContent = "The same median salary before and after cost of living · top 15 eligible countries" +
    (line ? ` · dashed line = staying in ${homeName()} (${getState().pay_mode === "ppp" ? "PPP" : "nominal"})` : "");
  setChart("c-ppp", {
    grid: { left: 8, right: 24, top: line ? 30 : 6, bottom: 40, containLabel: true },
    legend: leg(),
    tooltip: { ...baseOption().tooltip, trigger: "axis", axisPointer: { type: "shadow" }, valueFormatter: (v) => (v == null ? "—" : formatK(v * 1000)) },
    xAxis: val({ axisLabel: { color: T.mut, ...kAxis } }),
    yAxis: cat(rows.map((r) => r.country_name), { inverse: true, axisLabel: { color: T.ink, fontSize: 12 } }),
    series: [
      hbar("Median nominal USD", rows.map((r) => toK(r.salary && r.salary.median_usd)), T.acc2, homeSeries === 0 && line ? { markLine: line } : {}),
      hbar("Median PPP USD", rows.map((r) => toK(r.salary && r.salary.median_ppp_usd)), T.acc, homeSeries === 1 && line ? { markLine: line } : {}),
    ],
  });
}

/* ---------- Table ---------- */

function drawTable() {
  if (sortKey === "vs" && !homeReady()) {
    sortKey = "score";
    sortDir = -1;
  }
  const rows = ranked().map((r) => ({
    iso: r.country_iso, name: r.country_name, score: r.composite_score,
    ppp: r.salary && r.salary.median_ppp_usd, usd: r.salary && r.salary.median_usd,
    happy: r.happiness_score, remote: r.remote_flexible_pct, n: payOf(r).n, why: [whyText(r), homeText(r)].filter(Boolean).join(" "), vs: vsHome(r),
  }));
  const rankOf = Object.fromEntries([...rows].sort((a, b) => b.score - a.score).map((r, i) => [r.iso, i + 1]));
  rows.sort((a, b) => {
    if (sortKey === "name") return sortDir * a.name.localeCompare(b.name);
    const x = a[sortKey] ?? -Infinity, y = b[sortKey] ?? -Infinity;
    return sortDir * (x - y);
  });
  $("rrows").innerHTML = rows.length
    ? rows.map((r) => `<tr class="click" data-iso="${esc(r.iso)}" tabindex="0" title="${esc(r.why)}"><td class="n">${rankOf[r.iso]}</td><td><span class="iso">${esc(r.iso)}</span>${esc(r.name)}</td><td class="n"><b>${Number(r.score).toFixed(1)}</b></td><td class="n">${formatK(r.ppp)}</td><td class="n">${formatK(r.usd)}</td><td class="n">${r.happy != null ? Number(r.happy).toFixed(1) : "—"}</td><td class="n">${formatPct(r.remote)}</td><td class="n">${formatN(r.n)}</td>${homeReady() ? `<td class="n">${r.vs == null ? "—" : `<span class="${r.vs >= 0 ? "up" : "dn"}">${signed(r.vs)}</span>`}</td>` : ""}</tr>`).join("")
    : `<tr><td colspan="${homeReady() ? 9 : 8}">No countries match these filters.</td></tr>`;
  $("th-home").hidden = !homeReady();
  document.querySelectorAll("#rtab th.sortable").forEach((th) => {
    const on = th.dataset.k === sortKey;
    th.setAttribute("aria-sort", on ? (sortDir < 0 ? "descending" : "ascending") : "none");
    const old = th.querySelector(".ar");
    if (old) old.remove();
    if (on) th.insertAdjacentHTML("beforeend", `<span class="ar" aria-hidden="true">${sortDir < 0 ? "▼" : "▲"}</span>`);
  });
}

function bindTable() {
  $("rtab").querySelector("thead").addEventListener("click", (e) => {
    const th = e.target.closest("th.sortable");
    if (!th) return;
    const k = th.dataset.k;
    if (k === sortKey) sortDir = -sortDir;
    else {
      sortKey = k;
      sortDir = k === "name" ? 1 : -1;
    }
    drawTable();
  });
  $("rrows").addEventListener("click", (e) => {
    const tr = e.target.closest("tr[data-iso]");
    if (tr) openDossier(tr.dataset.iso);
  });
  $("rrows").addEventListener("keydown", (e) => {
    const tr = e.target.closest("tr[data-iso]");
    if (tr && (e.key === "Enter" || e.key === " ")) {
      e.preventDefault();
      openDossier(tr.dataset.iso);
    }
  });
}

/* ---------- Countries not ranked ---------- */

function drawSuppressed() {
  const all = suppressed();
  const few = all.filter((x) => x.exclusion_bucket === "insufficient_sample");
  const macro = all.filter((x) => x.exclusion_bucket === "incomplete_macro");
  $("sp-ins-n").textContent = few.length;
  $("sp-ins-h").textContent = `fewer than ${formatN(getState().min_n)} measured salaries`;
  $("sp-mac-n").textContent = macro.length;
  $("sp-ins-rows").innerHTML = few.length
    ? few.map((x) => `<tr><td>${esc(x.country_name)}</td><td class="n">${formatN(x.n_measured)}</td><td class="n">${formatN(x.n_total)}</td></tr>`).join("")
    : '<tr><td colspan="3">None at this threshold.</td></tr>';
  $("sp-mac-rows").innerHTML = macro.length
    ? macro.map((x) => `<tr><td>${esc(x.country_name)}</td><td>${esc(x.reason)}</td><td class="n">${formatN(x.n_total)}</td></tr>`).join("")
    : '<tr><td colspan="3">None.</td></tr>';
}

/* ---------- Start ---------- */

/** Start the Ranker page. */
export async function initRankerPage() {
  const ok = initGlobalShell(() => refresh());
  if (!ok) return;
  prioFromState();
  drawPrio();
  setPressed("paymode", "m", getState().pay_mode);
  setPressed("caution", "c", getState().cautious);
  if (getState().home) mapMetric = "home";
  bindPriorities();
  bindHome();
  bindTable();
  onThemeChange(() => {
    raceOrder = [];
    render();
  });
  await load();
}

initRankerPage();
