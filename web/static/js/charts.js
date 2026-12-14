/**
 * Shared Apache ECharts registry, theme palette adapter and honest number formatters (web/static/js/charts.js).
 */

const registry = new Map();
const renderers = new Set();
let swapping = false;

/** Theme colours read from the CSS custom properties, refreshed on every theme switch. */
export let T = {};

function cssColor(name) {
  const probe = document.createElement("span");
  probe.style.color = `var(${name})`;
  document.body.appendChild(probe);
  const value = getComputedStyle(probe).color;
  probe.remove();
  return value;
}

export function readTheme() {
  T = {
    ink: cssColor("--ink"), mut: cssColor("--mut"), line: cssColor("--line"), bg: cssColor("--bg"),
    acc: cssColor("--acc"), acc2: cssColor("--acc2"), onacc: cssColor("--onacc"), grid: cssColor("--grid"),
    pal: [cssColor("--acc"), cssColor("--acc2"), cssColor("--c3"), cssColor("--c4"), cssColor("--c5")],
    lo: cssColor("--lo"), hi: cssColor("--hi"), good: cssColor("--good"), bad: cssColor("--bad"), warn: cssColor("--warn"),
  };
  return T;
}

readTheme();

/** Create or retrieve a responsive Apache ECharts instance bound to a DOM container ID. */
export function getOrCreateChart(containerId) {
  const echarts = window.echarts;
  const el = document.getElementById(containerId);
  if (!echarts || !el) return null;
  if (!T.ink) readTheme();
  const known = registry.get(containerId);
  if (known && !known.chart.isDisposed()) return known.chart;
  const chart = echarts.init(el, null, { renderer: "canvas" });
  const ro = new ResizeObserver(() => chart.resize());
  ro.observe(el);
  registry.set(containerId, { chart, ro });
  return chart;
}

/** Base options shared by every chart (fonts, colours, tooltip look). */
export function baseOption() {
  return {
    textStyle: { fontFamily: "IBM Plex Sans, system-ui, sans-serif", color: T.ink },
    animation: !swapping,
    animationDuration: 700,
    animationDurationUpdate: 800,
    tooltip: {
      backgroundColor: T.bg,
      borderColor: T.line,
      textStyle: { color: T.ink, fontSize: 13 },
      extraCssText: "border-radius:10px;font-variant-numeric:tabular-nums",
    },
  };
}

/** Draw a chart from scratch (replaces the previous option). */
export function setChart(containerId, option) {
  const chart = getOrCreateChart(containerId);
  if (!chart) return null;
  setEmpty(containerId, false);
  chart.setOption({ ...baseOption(), ...option }, true);
  return chart;
}

export function disposeChart(containerId) {
  const known = registry.get(containerId);
  if (!known) return;
  known.ro.disconnect();
  if (!known.chart.isDisposed()) known.chart.dispose();
  registry.delete(containerId);
}

/** Register a page drawing function so it runs again after a theme switch. */
export function onThemeChange(render) {
  renderers.add(render);
}

/** Update all registered ECharts instances when user toggles Dark / Light mode. */
export function syncChartsTheme() {
  [...registry.keys()].forEach(disposeChart);
  readTheme();
  swapping = true;
  renderers.forEach((render) => {
    try {
      render();
    } catch (err) {
      console.error(err);
    }
  });
  setTimeout(() => (swapping = false), 600);
}

/** Show a calm message over a chart box when there is nothing to draw. */
export function setEmpty(containerId, on, title = "No countries match these filters", hint = "Try a lower Min. answers, or fewer roles and languages.") {
  const el = document.getElementById(containerId);
  if (!el) return;
  const fig = el.parentElement;
  let box = fig.querySelector(".empty");
  if (on) {
    disposeChart(containerId);
    if (!box) {
      box = document.createElement("div");
      box.className = "empty";
      box.setAttribute("role", "status");
      fig.appendChild(box);
    }
    box.innerHTML = `<div class="eic" aria-hidden="true">?</div><p></p><span></span>`;
    box.querySelector("p").textContent = title;
    box.querySelector("span").textContent = hint;
  } else if (box) {
    box.remove();
  }
}

/* ---------- Formatters ---------- */

const isNum = (v) => v != null && v !== "" && Number.isFinite(Number(v));

/** Format currency values (`$84,500`), sample counts (`n = 1,240`), and IQR ranges consistently. */
export function formatCurrency(value) {
  if (!isNum(value)) return "—";
  return "$" + Math.round(Number(value)).toLocaleString("en-US");
}

/** Short money for axes and labels: 84500 -> "$85k". */
export function formatK(value) {
  if (!isNum(value)) return "—";
  return "$" + Math.round(Number(value) / 1000).toLocaleString("en-US") + "k";
}

export function formatN(value) {
  if (!isNum(value)) return "—";
  return Math.round(Number(value)).toLocaleString("en-US");
}

export function formatPct(value, digits = 0) {
  if (!isNum(value)) return "—";
  return Number(value).toFixed(digits) + "%";
}

export function formatIqr(low, high) {
  if (!isNum(low) || !isNum(high)) return "IQR —";
  return `IQR ${formatK(low)}–${formatK(high)}`;
}

export const toK = (value) => (isNum(value) ? Math.round(Number(value) / 100) / 10 : null);

/** Pick the median, p25 and p75 of a SalaryStats object for the chosen pay mode. */
export function salaryOf(salary, payMode = "ppp") {
  const s = salary || {};
  return payMode === "nominal"
    ? { median: s.median_usd, p25: s.p25_usd, p75: s.p75_usd, mean: s.pooled_mean_usd, n: s.n_measured, total: s.n_total, coverage: s.coverage_pct }
    : { median: s.median_ppp_usd, p25: s.p25_ppp_usd, p75: s.p75_ppp_usd, mean: s.pooled_mean_ppp_usd, n: s.n_measured_ppp, total: s.n_total, coverage: s.coverage_pct };
}

export const unitOf = (payMode) => (payMode === "nominal" ? "nominal USD" : "PPP USD");

/* ---------- Option builders ---------- */

export const ax = (o) => ({ axisLine: { lineStyle: { color: T.line } }, axisTick: { show: false }, axisLabel: { color: T.mut, fontSize: 12 }, splitLine: { lineStyle: { color: T.grid } }, ...o });
export const cat = (data, o) => ax({ type: "category", data, splitLine: { show: false }, ...o });
export const val = (o) => ax({ type: "value", ...o });
export const leg = (o) => ({ bottom: 0, icon: "roundRect", itemWidth: 14, itemHeight: 10, textStyle: { color: T.ink, fontSize: 13 }, ...o });
export const hbar = (name, data, color, o) => ({ type: "bar", name, data, itemStyle: { color, borderRadius: [0, 6, 6, 0] }, barMaxWidth: 22, emphasis: { focus: "series" }, ...o });
export const vbar = (name, data, color, o) => ({ type: "bar", name, data, itemStyle: { color, borderRadius: [6, 6, 0, 0] }, barMaxWidth: 36, emphasis: { focus: "series" }, ...o });
export const kAxis = { formatter: (v) => "$" + v + "k" };

/* ---------- World map names ---------- */

const MAP_ALIAS = {
  "United States of America": "United States", USA: "United States",
  "United Kingdom of Great Britain and Northern Ireland": "United Kingdom",
  "Russian Federation": "Russia", "Korea, Rep.": "Korea", "South Korea": "Korea", "Republic of Korea": "Korea", "North Korea": "Dem. Rep. Korea",
  "Iran, Islamic Rep.": "Iran", "Iran, Islamic Republic of...": "Iran", "Egypt, Arab Rep.": "Egypt",
  Turkiye: "Turkey", "Türkiye": "Turkey", Czechia: "Czech Rep.", "Czech Republic": "Czech Rep.",
  "Viet Nam": "Vietnam", "Slovak Republic": "Slovakia", "Bosnia and Herzegovina": "Bosnia and Herz.",
  "North Macedonia": "Macedonia", "The former Yugoslav Republic of Macedonia": "Macedonia",
  "Venezuela, RB": "Venezuela", "Venezuela, Bolivarian Republic of...": "Venezuela",
  "Syrian Arab Republic": "Syria", "Dominican Republic": "Dominican Rep.", "Cote d'Ivoire": "Côte d'Ivoire",
  "Kyrgyz Republic": "Kyrgyzstan", "Yemen, Rep.": "Yemen", "Lao People's Democratic Republic": "Lao PDR",
  "Republic of Moldova": "Moldova", "Moldova, Republic of": "Moldova",
  "United Republic of Tanzania": "Tanzania", "Congo, Dem. Rep.": "Dem. Rep. Congo",
  "Democratic Republic of the Congo": "Dem. Rep. Congo", "Congo, Rep.": "Congo", "Republic of the Congo": "Congo",
  "Bolivia (Plurinational State of)": "Bolivia", "Gambia, The": "Gambia", "Bahamas, The": "Bahamas",
  "Eswatini": "Swaziland", "Cabo Verde": "Cape Verde", "Brunei Darussalam": "Brunei",
  "Palestine, State of": "Palestine", "West Bank and Gaza": "Palestine", "South Sudan": "S. Sudan",
  "Central African Republic": "Central African Rep.", "Equatorial Guinea": "Eq. Guinea",
  "Micronesia, Fed. Sts.": "Micronesia", "Solomon Islands": "Solomon Is.", "Antigua and Barbuda": "Antigua and Barb.",
  "Saint Vincent and the Grenadines": "St. Vin. and Gren.", "St. Lucia": "Saint Lucia",
  Curacao: "Curaçao", "Cayman Islands": "Cayman Is.", "Faroe Islands": "Faeroe Is.", "French Polynesia": "Fr. Polynesia",
  "Northern Mariana Islands": "N. Mariana Is.", "Sao Tome and Principe": "São Tomé and Principe",
  "Turks and Caicos Islands": "Turks and Caicos Is.", "Virgin Islands (U.S.)": "U.S. Virgin Is.",
};

export function mapName(name) {
  return MAP_ALIAS[name] || name;
}
