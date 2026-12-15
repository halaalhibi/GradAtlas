/**
 * Shared client state, URL synchronization, theme toggle and API client (web/static/js/state.js).
 * Every filter lives in the page URL (real query string), so a copied link opens the same view.
 */

import { syncChartsTheme } from "./charts.js";

export const $ = (id) => document.getElementById(id);

export const esc = (value) =>
  String(value ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);

export const PAGE_URL = { ranker: "/", compare: "/compare", trends: "/trends", analytics: "/analytics", audit: "/audit" };
export const PAGES = Object.keys(PAGE_URL);

export const EXP_LABELS = { "0-2": "New Grad (0–2 yrs)", "3-5": "Junior (3–5 yrs)", "6-10": "Mid-Level (6–10 yrs)", "10+": "Senior+ (10+ yrs)" };

const OPTIONS = {
  exp_band: ["0-2", "3-5", "6-10", "10+"],
  ed_level: ["bachelors", "masters", "doctoral", "non_degree", "professional"],
  work_mode: ["remote", "hybrid", "in_person"],
  pay_mode: ["ppp", "nominal"],
  cautious: ["0", "1"],
  role_match: ["any", "all"],
  lang_match: ["any", "all"],
};
// Filters where "any" (no filter) is a real choice; the UI starts experience at New Grad, so "any" must survive in URLs.
const FILTER_KEYS_WITH_ANY = { exp_band: true, ed_level: true, work_mode: true };
const WEIGHT_KEYS = ["pay_weight", "qol_weight", "demand_weight", "remote_weight"];
const YEAR_MIN = 2019;
const YEAR_MAX = 2026;

export const DEFAULTS = Object.freeze({
  role: [], role_match: "any", lang: [], lang_match: "any",
  exp_band: "0-2", ed_level: "", work_mode: "",
  year_start: 2024, year_end: 2026, min_n: 30,
  pay_weight: 45, qol_weight: 25, demand_weight: 15, remote_weight: 15, pay_mode: "ppp", cautious: "0", home: "",
  country: [],
});

const COUNTRY_LIMITS = { compare: [2, 4], trends: [1, 5] };

const fresh = () => ({ ...DEFAULTS, role: [], lang: [], country: [] });
let state = fresh();

/** Name of the page that is open now ("ranker", "compare", ...). */
export function currentPage() {
  const path = location.pathname.replace(/\/+$/, "") || "/";
  return PAGES.find((p) => PAGE_URL[p] === path) || "ranker";
}

export function getState() {
  return state;
}

/** Read active Career Profile and Priority Weights from browser URL query parameters. */
export function readStateFromUrl() {
  const q = new URLSearchParams(location.search);
  const next = fresh();
  const errors = [];
  const short = (v) => String(v).slice(0, 24);

  const int = (key, lo, hi) => {
    if (!q.has(key)) return;
    const v = q.get(key).trim();
    if (!/^\d+$/.test(v) || +v < lo || +v > hi) {
      errors.push(`${key} = "${short(v)}" · must be a whole number from ${lo} to ${hi.toLocaleString("en-US")}`);
      return;
    }
    next[key] = +v;
  };
  int("min_n", 1, 10000);
  int("year_start", YEAR_MIN, YEAR_MAX);
  int("year_end", YEAR_MIN, YEAR_MAX);
  if (next.year_start > next.year_end) errors.push(`year_start (${next.year_start}) must not be after year_end (${next.year_end})`);

  for (const [key, allowed] of Object.entries(OPTIONS)) {
    if (!q.has(key)) continue;
    const v = q.get(key).trim();
    const blankable = key in FILTER_KEYS_WITH_ANY;
    if (blankable && v === "any") next[key] = "";
    else if (!allowed.includes(v)) errors.push(`${key} = "${short(v)}" · must be one of: ${(blankable ? ["any", ...allowed] : allowed).join(", ")}`);
    else next[key] = v;
  }

  for (const key of WEIGHT_KEYS) {
    if (!q.has(key)) continue;
    const v = q.get(key).trim();
    if (!/^\d+(\.\d+)?$/.test(v) || +v > 100) errors.push(`${key} = "${short(v)}" · must be a number from 0 to 100`);
    else next[key] = +v;
  }
  if (WEIGHT_KEYS.every((k) => next[k] === 0)) errors.push("weights · at least one priority must be above 0");

  if (q.has("home")) {
    const home = q.get("home").trim().toUpperCase();
    if (home && !/^[A-Z]{3}$/.test(home)) errors.push(`home = "${short(home)}" · must be a 3-letter country code`);
    else next.home = home;
  }

  next.role = [...new Set(q.getAll("role").map((r) => r.trim()).filter(Boolean))];
  next.lang = [...new Set(q.getAll("lang").map((l) => l.trim()).filter(Boolean))];

  const countries = [...new Set(q.getAll("country").map((c) => c.trim().toUpperCase()).filter(Boolean))];
  const bad = countries.find((c) => !/^[A-Z]{3}$/.test(c));
  if (bad !== undefined) errors.push(`country = "${short(bad)}" · must be a 3-letter country code`);
  const limits = COUNTRY_LIMITS[currentPage()];
  if (limits && countries.length && bad === undefined && (countries.length < limits[0] || countries.length > limits[1])) {
    errors.push(`country · pick ${limits[0]} to ${limits[1]} countries (got ${countries.length})`);
  }
  next.country = countries;

  if (!errors.length) state = next;
  return errors;
}

/** Build URLSearchParams for the API or the page URL. Defaults are left out to keep links short. */
export function toParams(options = {}) {
  const { country = false, weights = true } = options;
  const q = new URLSearchParams();
  state.role.forEach((r) => q.append("role", r));
  if (state.role.length && state.role_match !== "any") q.set("role_match", state.role_match);
  state.lang.forEach((l) => q.append("lang", l));
  if (state.lang.length && state.lang_match !== "any") q.set("lang_match", state.lang_match);
  // Always explicit: the server's default is "any", so leaving out the New Grad default would show everyone.
  for (const key of Object.keys(FILTER_KEYS_WITH_ANY)) if (state[key] || DEFAULTS[key]) q.set(key, state[key] || "any");
  for (const key of ["year_start", "year_end", "min_n"]) if (state[key] !== DEFAULTS[key]) q.set(key, state[key]);
  if (weights) {
    for (const key of WEIGHT_KEYS) if (state[key] !== DEFAULTS[key]) q.set(key, state[key]);
    if (state.pay_mode !== DEFAULTS.pay_mode) q.set("pay_mode", state.pay_mode);
    if (state.cautious !== DEFAULTS.cautious) q.set("cautious", state.cautious);
    if (state.home) q.set("home", state.home);
  }
  if (country) state.country.forEach((c) => q.append("country", c));
  return q;
}

/** Sync updated Career Profile or Priority Weights back to browser URL without reloading the page. */
export function writeStateToUrl(partialState = {}) {
  state = { ...state, ...partialState };
  const qs = toParams({ country: true }).toString();
  history.replaceState(null, "", location.pathname + (qs ? "?" + qs : ""));
  updateNavLinks();
}

function updateNavLinks() {
  const qs = toParams().toString();
  document.querySelectorAll(".nav nav a[data-page]").forEach((a) => {
    a.href = PAGE_URL[a.dataset.page] + (qs ? "?" + qs : "");
  });
}

export class ApiError extends Error {
  constructor(status, code, message, fields = []) {
    super(message);
    this.status = status;
    this.code = code;
    this.fields = fields;
  }
}

/** Fetch typed JSON from `/api/v1/*` endpoints with structured error handling. */
export async function apiGet(path, params = {}, signal) {
  const q = params instanceof URLSearchParams ? params : new URLSearchParams();
  if (!(params instanceof URLSearchParams)) {
    for (const [key, value] of Object.entries(params)) {
      if (value == null || value === "") continue;
      if (Array.isArray(value)) value.forEach((v) => q.append(key, v));
      else q.set(key, value);
    }
  }
  const url = "/api/v1" + path + (q.toString() ? "?" + q.toString() : "");
  let response;
  try {
    response = await fetch(url, { headers: { Accept: "application/json" }, signal });
  } catch (err) {
    if (err.name === "AbortError") throw err;
    throw new ApiError(0, "network_error", "The server could not be reached.");
  }
  let body = null;
  try {
    body = await response.json();
  } catch (e) {
    // A request cancelled while its body is being read must stay cancelled, not look like an empty success.
    if (e.name === "AbortError") throw e;
    body = null;
  }
  if (!response.ok) {
    const error = (body && body.error) || {};
    const fields = (error.details && error.details.fields) || [];
    throw new ApiError(response.status, error.code || "http_error", error.message || `Request failed (${response.status}).`, fields);
  }
  return body;
}

/** URL of an API endpoint with the current filters (used for the CSV download). */
export function apiUrl(path, params) {
  const qs = (params || toParams()).toString();
  return "/api/v1" + path + (qs ? "?" + qs : "");
}

/* ---------- Messages, error states and small helpers ---------- */

const DIPLOMA = '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="3" y="4" width="18" height="12" rx="1.5"/><path d="M7 8h10M7 11h6"/><circle cx="16" cy="16" r="3"/><path d="M14.5 18.5L14 22l2-1 2 1-.5-3.5"/></svg>';
let flashT;
let flashU;

/** Short grey message under the profile bar that fades out. */
export function flash(message, icon = true) {
  const el = $("f-err");
  if (!el) return;
  clearTimeout(flashT);
  clearTimeout(flashU);
  el.classList.remove("fade");
  el.classList.add("info");
  el.textContent = message;
  if (icon) el.insertAdjacentHTML("afterbegin", DIPLOMA);
  flashT = setTimeout(() => {
    if (el.textContent === message) el.classList.add("fade");
    flashU = setTimeout(() => {
      if (el.textContent === message) {
        el.textContent = "";
        el.classList.remove("info");
      }
      el.classList.remove("fade");
    }, 900);
  }, 2500);
}

function filterError(message) {
  const el = $("f-err");
  if (!el) return;
  clearTimeout(flashT);
  clearTimeout(flashU);
  el.classList.remove("info", "fade");
  el.textContent = message;
}

export function shake(el) {
  if (!el) return;
  el.classList.remove("shake");
  void el.offsetWidth;
  el.classList.add("shake");
}

export function setPressed(groupId, attr, value) {
  document.querySelectorAll(`#${groupId} button`).forEach((b) => b.setAttribute("aria-pressed", String(b.dataset[attr] === value)));
}

const STATES = {
  link: ["That link lost its way", "Some filters in this link aren't valid, so we didn't run them.", [["Reset filters", "reset", 1], ["Back to Ranker", "home", 0]]],
  notready: ["Preparing the atlas", "The cleaned dataset is not ready yet. Reload to open the setup screen.", [["Reload", "reload", 1]]],
  offline: ["We lost the connection", "The GradAtlas server did not answer. Check that it is running, then try again.", [["Try again", "reload", 1]]],
  server: ["Something went wrong on our side", "It's not you. Try again in a moment.", [["Try again", "reload", 1], ["Back to Ranker", "home", 0]]],
};

/** Replace the page content with a friendly full-page message. */
export function showState(kind, codes = []) {
  const box = $("client-state");
  if (!box) return;
  const [title, sub, buttons] = STATES[kind] || STATES.server;
  $("e-ttl").textContent = title;
  $("e-sub").textContent = sub;
  $("e-codes").innerHTML = codes.slice(0, 4).map((c) => `<code>${esc(c)}</code>`).join("");
  $("e-btns").innerHTML = buttons.map(([t, a, primary]) => `<button type="button"${primary ? ' class="btn-p"' : ""} data-act="${a}">${t}</button>`).join("");
  document.querySelectorAll(".view").forEach((v) => (v.hidden = true));
  const bar = $("profile");
  if (bar) bar.hidden = true;
  box.hidden = false;
  box.classList.remove("enter-l");
  void box.offsetWidth;
  box.classList.add("enter-l");
  window.scrollTo(0, 0);
}

function bindStateButtons() {
  const btns = $("e-btns");
  if (!btns) return;
  btns.addEventListener("click", (e) => {
    const b = e.target.closest("[data-act]");
    if (!b) return;
    const act = b.dataset.act;
    if (act === "reset") location.href = location.pathname;
    else if (act === "home") location.href = "/";
    else location.reload();
  });
}

/** Turn any API failure into the right message. Returns nothing; never throws. */
export function handleApiError(err) {
  if (!err || err.name === "AbortError") return;
  console.error(err);
  if (!(err instanceof ApiError)) return showState("server");
  if (err.status === 0) return showState("offline");
  if (err.status === 503) return showState("notready");
  if (err.status === 422) {
    const codes = err.fields.length ? err.fields.map((f) => `${f.field} · ${f.message}`) : [err.message];
    return showState("link", codes);
  }
  if (err.status === 404) return flash(err.message || "Not found.", false);
  return showState("server");
}

/** Show the data vintages behind the current numbers. */
export function setProvenance(prov) {
  const el = $("prov");
  if (!el) return;
  if (!prov) {
    el.textContent = "";
    return;
  }
  const range = (a, b) => (a == null ? null : a === b || b == null ? `${a}` : `${a}–${b}`);
  const survey = range(prov.survey_year_min ?? state.year_start, prov.survey_year_max ?? state.year_end);
  const ppp = range(prov.ppp_year_min, prov.ppp_year_max);
  const happy = range(prov.happiness_year_min, prov.happiness_year_max);
  el.textContent = [`Survey ${survey}`, ppp && `World Bank PPP ${ppp}`, happy && `World Happiness ${happy}`].filter(Boolean).join(" · ");
}

/* ---------- Global shell ---------- */

let catalogPromise = null;

/** Catalog of roles, languages, countries and years (loaded once). */
export function loadCatalog() {
  if (!catalogPromise) {
    catalogPromise = apiGet("/catalog")
      .then((raw) => normalizeCatalog(raw))
      .catch((err) => {
        catalogPromise = null;
        throw err;
      });
  }
  return catalogPromise;
}

function normalizeCatalog(raw) {
  const r = raw || {};
  const countries = (r.countries || []).map((c) =>
    typeof c === "string" ? { iso: c.toUpperCase(), name: c } : { iso: String(c.country_iso || c.iso || c.code || "").toUpperCase(), name: c.country_name || c.name || c.country_iso || "" },
  ).filter((c) => c.iso);
  countries.sort((a, b) => a.name.localeCompare(b.name));
  return {
    roles: (r.roles || r.job_roles || []).map(String),
    languages: (r.languages || []).map(String),
    countries,
    years: (r.years || r.survey_years || []).map(Number),
  };
}

function multiSelect(id, items, key, matchKey, label, onChange) {
  const box = $(id);
  if (!box) return;
  const pop = box.querySelector(".pop");
  pop.innerHTML =
    `<div class="row" role="group" aria-label="${label} match"><button type="button" data-a="any">ANY</button><button type="button" data-a="all">ALL</button></div>` +
    (items.length ? items.map((x) => `<label><input type="checkbox" value="${esc(x)}">${esc(x)}</label>`).join("") : '<span class="note">No options yet.</span>');
  const sync = () => {
    pop.querySelectorAll("input").forEach((i) => (i.checked = state[key].includes(i.value)));
    pop.querySelectorAll("button").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.a === state[matchKey])));
    const n = state[key].length;
    box.querySelector("summary").innerHTML = `<span class="k">${label}</span><span class="v">${n ? `${n} · ${state[matchKey]}` : "Any"}</span>`;
  };
  pop.addEventListener("change", () => {
    writeStateToUrl({ [key]: [...pop.querySelectorAll("input:checked")].map((i) => i.value) });
    sync();
    onChange();
  });
  pop.addEventListener("click", (e) => {
    const b = e.target.closest("button[data-a]");
    if (!b) return;
    writeStateToUrl({ [matchKey]: b.dataset.a });
    sync();
    onChange();
  });
  sync();
}

function bindProfileBar(onFilterChange) {
  const exp = $("f-exp"), ed = $("f-ed"), wm = $("f-wm"), ys = $("f-ys"), ye = $("f-ye"), minn = $("f-minn");
  if (!exp) return;
  exp.value = state.exp_band;
  ed.value = state.ed_level;
  wm.value = state.work_mode;
  ys.value = String(state.year_start);
  ye.value = String(state.year_end);
  minn.value = String(state.min_n);

  const apply = () => {
    const start = +ys.value, end = +ye.value, mn = minn.value.trim();
    if (start > end) {
      filterError('"From" year must be before or equal to "To" year.');
      shake(ys);
      shake(ye);
      return;
    }
    if (!/^\d+$/.test(mn) || +mn < 1 || +mn > 10000) {
      filterError("Min. answers must be a whole number from 1 to 10,000.");
      shake(minn);
      return;
    }
    filterError("");
    writeStateToUrl({ exp_band: exp.value, ed_level: ed.value, work_mode: wm.value, year_start: start, year_end: end, min_n: +mn });
    onFilterChange();
  };
  [exp, ed, wm, ys, ye, minn].forEach((el) => el.addEventListener("change", apply));
  minn.addEventListener("keydown", (e) => {
    if (e.key === "Enter") apply();
  });

  loadCatalog()
    .then((cat) => {
      multiSelect("ms-role", cat.roles, "role", "role_match", "Roles", onFilterChange);
      multiSelect("ms-lang", cat.languages, "lang", "lang_match", "Languages", onFilterChange);
    })
    .catch(() => {
      multiSelect("ms-role", [], "role", "role_match", "Roles", onFilterChange);
      multiSelect("ms-lang", [], "lang", "lang_match", "Languages", onFilterChange);
    });
}

function moveIndicator(animate) {
  const a = document.querySelector('.nav nav a[aria-current="page"]');
  const ind = document.querySelector(".nav .ind");
  if (!a || !ind) return;
  ind.classList.toggle("still", !animate);
  ind.style.left = a.offsetLeft + "px";
  ind.style.top = a.offsetTop + "px";
  ind.style.width = a.offsetWidth + "px";
  ind.style.height = a.offsetHeight + "px";
}

function bindNav() {
  const links = [...document.querySelectorAll(".nav nav a")];
  links.forEach((a) => {
    const page = PAGES.find((p) => PAGE_URL[p] === new URL(a.href, location.origin).pathname);
    if (page) a.dataset.page = page;
  });
  updateNavLinks();

  // Slide in from the side we came from, and slide the nav pill from the old tab.
  const page = currentPage();
  let from = null;
  try {
    from = sessionStorage.getItem("gradatlas-from");
    sessionStorage.removeItem("gradatlas-from");
  } catch (e) {}
  const view = document.querySelector(".view");
  if (from && from !== page && PAGES.includes(from) && view) {
    view.classList.add(PAGES.indexOf(page) > PAGES.indexOf(from) ? "enter-l" : "enter-r");
    const old = document.querySelector(`.nav nav a[data-page="${from}"]`);
    const ind = document.querySelector(".nav .ind");
    if (old && ind) {
      ind.classList.add("still");
      Object.assign(ind.style, { left: old.offsetLeft + "px", top: old.offsetTop + "px", width: old.offsetWidth + "px", height: old.offsetHeight + "px" });
      requestAnimationFrame(() => requestAnimationFrame(() => moveIndicator(true)));
    } else moveIndicator(false);
  } else moveIndicator(false);

  links.forEach((a) =>
    a.addEventListener("click", () => {
      try {
        sessionStorage.setItem("gradatlas-from", page);
      } catch (e) {}
    }),
  );
  window.addEventListener("resize", () => moveIndicator(false));
  if (document.fonts) document.fonts.ready.then(() => moveIndicator(false));
}

function bindTheme() {
  const btn = $("theme");
  if (!btn) return;
  btn.addEventListener("click", () => {
    const root = document.documentElement;
    const next = root.dataset.theme === "dark" ? "light" : "dark";
    root.dataset.theme = next;
    try {
      localStorage.setItem("gradatlas-theme", next);
    } catch (e) {}
    root.classList.remove("swap");
    void root.offsetWidth;
    root.classList.add("swap");
    syncChartsTheme();
  });
}

function bindShare() {
  const btn = $("share");
  if (!btn) return;
  let okT;
  btn.addEventListener("click", () => {
    const done = () => {
      btn.classList.add("ok");
      clearTimeout(okT);
      okT = setTimeout(() => btn.classList.remove("ok"), 1600);
      flash("Link copied.");
    };
    try {
      navigator.clipboard.writeText(location.href).then(done, () => flash("Copying is blocked here.", false));
    } catch (e) {
      flash("Copying is blocked here.", false);
    }
  });
}

function bindKeys() {
  document.addEventListener("click", (e) => {
    document.querySelectorAll("details.ms[open], details.addc[open]").forEach((d) => {
      if (!d.contains(e.target)) d.open = false;
    });
  });
  document.addEventListener("keydown", (e) => {
    if (e.ctrlKey || e.metaKey || e.altKey) return;
    const t = e.target;
    if (t && t.closest && t.closest("input, select, textarea, [contenteditable=true]")) return;
    const drawer = $("country-dossier-drawer");
    if (drawer && drawer.classList.contains("open")) return;
    if (/^[1-5]$/.test(e.key)) {
      const target = PAGES[+e.key - 1];
      try {
        sessionStorage.setItem("gradatlas-from", currentPage());
      } catch (err) {}
      const qs = toParams().toString();
      location.href = PAGE_URL[target] + (qs ? "?" + qs : "");
    } else if (e.key === "/") {
      const d = document.querySelector(".view details.addc");
      if (d) {
        e.preventDefault();
        d.open = true;
        const i = d.querySelector("input");
        if (i) i.focus();
      }
    }
  });
}

let chromeReady = false;

/** Bind the header (navigation, theme, share, shortcuts). Error and setup pages need only this part. */
export function initChrome() {
  if (chromeReady) return;
  chromeReady = true;
  bindTheme();
  bindShare();
  bindKeys();
  bindNav();
}

let shellReady = false;

/**
 * Initialize Dark/Light theme switcher and bind Persistent Career Profile Bar controls.
 * Returns false when the link has invalid filters (the error view is shown instead).
 */
export function initGlobalShell(onFilterChange = () => {}) {
  if (shellReady) return true;
  shellReady = true;
  bindStateButtons();
  if (!window.echarts) {
    document.body.classList.add("nolib");
    const s = $("status");
    if (s) s.textContent = "The chart library could not load, so the charts are empty.";
  }
  const errors = readStateFromUrl();
  initChrome();
  if (errors.length) {
    showState("link", errors);
    return false;
  }
  bindProfileBar(onFilterChange);
  return true;
}

/* ---------- Country chips picker (Compare and Trends) ---------- */

const CHIP_COLOURS = ["var(--acc)", "var(--acc2)", "var(--c3)", "var(--c4)", "var(--c5)"];

/**
 * Draw country chips with "+ Add country" inside `boxId`.
 * `countries` is the catalog list [{iso, name}]; `get`/`set` read and change the selected ISO codes.
 */
export function countryPicker(boxId, countries, get, set, min, max, msgId, onChange) {
  const box = $(boxId);
  const msg = $(msgId);
  const nameOf = (iso) => (countries.find((c) => c.iso === iso) || { name: iso }).name;
  const draw = () => {
    const sel = get();
    const rest = countries.filter((c) => !sel.includes(c.iso));
    box.innerHTML =
      sel.map((iso, i) => `<span class="chip" style="--c:${CHIP_COLOURS[i % CHIP_COLOURS.length]}"><i aria-hidden="true"></i>${esc(nameOf(iso))}<button type="button" data-rm="${esc(iso)}" aria-label="Remove ${esc(nameOf(iso))}">✕</button></span>`).join("") +
      (sel.length >= max
        ? '<button type="button" class="addfull" data-full="1">+ Add country</button>'
        : `<details class="addc"><summary>+ Add country</summary><div class="pop"><input type="search" placeholder="Search countries" aria-label="Search countries"><div class="list">${rest.map((c) => `<button type="button" data-add="${esc(c.iso)}">${esc(c.name)}</button>`).join("") || '<span class="note">No more countries.</span>'}</div></div></details>`) +
      `<span class="note">${sel.length} / ${max}</span>`;
    const input = box.querySelector("input");
    if (input) {
      input.addEventListener("input", () => {
        const q = input.value.trim().toLowerCase();
        box.querySelectorAll("[data-add]").forEach((b) => (b.hidden = !b.textContent.toLowerCase().includes(q)));
      });
    }
    const details = box.querySelector("details");
    if (details) details.addEventListener("toggle", () => details.open && input && input.focus());
  };
  box.addEventListener("click", (e) => {
    if (e.target.closest("[data-full]")) {
      msg.textContent = `You can pick up to ${max} countries. Remove one first.`;
      box.querySelectorAll(".chip").forEach(shake);
      return;
    }
    const rm = e.target.closest("[data-rm]");
    const add = e.target.closest("[data-add]");
    if (!rm && !add) return;
    const sel = get();
    if (rm) {
      if (sel.length <= min) {
        msg.textContent = `Keep at least ${min} ${min === 1 ? "country" : "countries"}.`;
        return;
      }
      set(sel.filter((x) => x !== rm.dataset.rm));
    } else {
      if (sel.length >= max) {
        msg.textContent = `You can pick up to ${max} countries.`;
        return;
      }
      set([...sel, add.dataset.add]);
    }
    msg.textContent = "";
    draw();
    onChange();
  });
  draw();
  return { draw, nameOf };
}
