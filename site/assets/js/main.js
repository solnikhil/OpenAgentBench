// Page controller: loads data/results.json, owns state, wires controls.
import { ScatterChart, exportSVG, downloadPNG } from "./chart.js";
import { tooltipHTML, renderLegend, syncLegend, renderTable, renderHeatmap, renderSuiteCards, renderKPIs, drawerHTML } from "./ui.js";
import { renderScaling, scalingStory, sweepModels, SCALE_METRICS } from "./scaling.js";
import { AXES, DEFAULT_AXIS, cohortStatus, esc, fmt, modelName, vendorOf } from "./util.js";

const $ = (s, r = document) => r.querySelector(s);
const bind = (name, value, html = false) => document.querySelectorAll(`[data-bind="${name}"]`).forEach((el) => {
  if (html) el.innerHTML = value; else el.textContent = value;
});
const has = (obj, key) => key != null && Object.hasOwn(obj, key);

const state = {
  cohort: "all_8", x: DEFAULT_AXIS, spotlight: null, sort: { key: "rank", dir: "asc" },
  pareto: true, view: "best", vendor: null, scaleMetric: "safe",
};
const scaleSel = new Map();
let data, chart, drawerId = null, defaultCohort = "all_8";

function readURL() {
  const q = new URLSearchParams(location.search);
  // Default to the broadest cohort with enough complete evaluations to compare.
  const complete = (c) => data.entries.filter((e) => e.cohorts[c]?.complete).length;
  defaultCohort = complete("all_8") >= 4 ? "all_8" : "core_50";
  state.cohort = has(data.cohorts, q.get("cohort")) ? q.get("cohort") : defaultCohort;
  state.x = has(AXES, q.get("x")) ? q.get("x") : DEFAULT_AXIS;
  if (q.get("view") === "all") state.view = "all";
  if (q.get("pareto") === "0") state.pareto = false;
}

/** Reflect user choices in the URL; defaults stay out of it, and nothing is written on load. */
function writeURL() {
  const q = new URLSearchParams(location.search);
  q.delete("wip");
  const set = (k, v, d) => { if (v === d) q.delete(k); else q.set(k, v); };
  set("cohort", state.cohort, defaultCohort);
  set("x", state.x, DEFAULT_AXIS);
  set("view", state.view, "best");
  set("pareto", state.pareto ? "1" : "0", "1");
  const qs = q.toString();
  const next = `${location.pathname}${qs ? `?${qs}` : ""}${location.hash}`;
  if (next !== `${location.pathname}${location.search}${location.hash}`) history.replaceState(null, "", next);
}

/**
 * Radio group with roving tabindex: built once, then updated in place so the
 * focused button survives every re-render. Left/Right (and Up/Down) move and select.
 */
function setupRadioGroup(el, items, onPick) {
  el.innerHTML = items.map((it) =>
    `<button type="button" role="radio" aria-checked="false" tabindex="-1" data-id="${esc(it.id)}"${it.title ? ` aria-label="${esc(it.title)}"` : ""}>` +
    `<span class="l">${esc(it.label)}</span><span class="s" aria-hidden="true">${esc(it.shortLabel || it.label)}</span>` +
    `${it.n != null ? `<span class="n">${it.n}</span>` : ""}</button>`).join("") + `<span class="seg__glider" aria-hidden="true"></span>`;
  const buttons = [...el.querySelectorAll("button")];
  const glider = el.querySelector(".seg__glider");
  buttons.forEach((b) => b.addEventListener("click", () => onPick(b.dataset.id)));
  el.addEventListener("keydown", (ev) => {
    const step = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[ev.key];
    const edge = { Home: 0, End: buttons.length - 1 }[ev.key];
    if (step == null && edge == null) return;
    ev.preventDefault();
    const cur = buttons.findIndex((b) => b.getAttribute("aria-checked") === "true");
    const i = edge ?? (cur + step + buttons.length) % buttons.length;
    buttons[i].focus();
    onPick(buttons[i].dataset.id);
  });
  const sync = (current) => {
    let on = null;
    buttons.forEach((b) => {
      const sel = b.dataset.id === current;
      b.setAttribute("aria-checked", String(sel));
      b.tabIndex = sel ? 0 : -1;
      if (sel) on = b;
    });
    if (on && on.offsetWidth) {
      glider.style.width = `${on.offsetWidth}px`;
      glider.style.transform = `translateX(${on.offsetLeft}px)`;
      glider.style.height = `${on.offsetHeight}px`;
      glider.style.top = `${on.offsetTop}px`;
      el.classList.add("has-glider");
    }
  };
  new ResizeObserver(() => sync(buttons.find((b) => b.getAttribute("aria-checked") === "true")?.dataset.id)).observe(el);
  return sync;
}

let syncCohort, syncAxis, syncView, syncLbCohort, syncScale;
function setupControls() {
  const short = { all_8: "All 8", core_50: "Core", frontier_29: "Frontier" };
  const cohortItems = Object.entries(data.cohorts).map(([id, c]) => ({ id, label: c.label, shortLabel: short[id], n: c.total_tasks, title: `${c.label}, ${c.total_tasks} tasks` }));
  const pickCohort = (id) => { if (id !== state.cohort) { state.cohort = id; update(); } };
  syncCohort = setupRadioGroup($("#cohortSeg"), cohortItems, pickCohort);
  syncLbCohort = setupRadioGroup($("#lbCohortSeg"), cohortItems, pickCohort);
  syncAxis = setupRadioGroup($("#axisSeg"),
    Object.values(AXES).map((a) => ({ id: a.id, label: a.short, shortLabel: { eff: "Efficiency", cost: "Cost", cached: "Cached" }[a.id], title: a.short })),
    (id) => { if (id !== state.x) { state.x = id; update(); } });
  syncView = setupRadioGroup($("#viewSeg"),
    [{ id: "best", label: "Best per model", shortLabel: "Best" }, { id: "all", label: "All efforts", shortLabel: "All" }],
    (id) => { if (id !== state.view) { state.view = id; update({ animate: false }); } });
  syncScale = setupRadioGroup($("#scaleSeg"),
    Object.values(SCALE_METRICS).map((m) => ({ id: m.id, label: m.label, shortLabel: { safe: "Safe-Success", eff: "Efficiency", cost: "Cost" }[m.id] })),
    (id) => { if (id !== state.scaleMetric) { state.scaleMetric = id; renderScale(); syncScale(id); } });

  // Vendor chips: toggle buttons, one active at a time.
  const vendors = [...new Set(Object.keys(data.models).filter((m) => data.entries.some((e) => e.model === m)).map((m) => vendorOf(data, m)))];
  const vc = $("#vendorChips");
  vc.innerHTML = [`<button type="button" class="vchip" data-v="" aria-pressed="true" data-focus-key="vendor:all">All vendors</button>`,
    ...vendors.map((v) => `<button type="button" class="vchip" data-v="${esc(v)}" aria-pressed="false" data-focus-key="vendor:${esc(v)}">${esc(v)}</button>`)].join("");
  vc.querySelectorAll(".vchip").forEach((b) => b.addEventListener("click", () => {
    const v = b.dataset.v || null;
    state.vendor = state.vendor === v ? null : v;
    update({ animate: false });
  }));

  const pt = $("#paretoToggle");
  pt.addEventListener("click", () => { state.pareto = !state.pareto; update({ animate: false }); });
}

function syncVendorChips() {
  $("#vendorChips").querySelectorAll(".vchip").forEach((b) => b.setAttribute("aria-pressed", String((b.dataset.v || null) === state.vendor)));
}

function chartNote(scene) {
  const parts = [];
  if (scene.hiddenNull.length) {
    const names = [...new Set(scene.hiddenNull.map((e) => modelName(data, e.model)))];
    parts.push(`Not plotted on this axis: ${names.join(", ")} (cached-input list price not on file).`);
  }
  const hist = scene.points.filter((p) => p.historical);
  for (const p of hist) parts.push(`† ${modelName(data, p.model)}: historical baseline, not ranked (${p.entry.hash_match?.note}).`);
  if (scene.partial.length) {
    const desc = scene.partial.map((e) => { const st = cohortStatus(e, e.cohorts[state.cohort]); return `${modelName(data, e.model)} ${e.effort} (${st?.label})`; });
    parts.push(`Not plotted, listed in the leaderboard: ${desc.join(", ")}.`);
  }
  if (scene.front.length > 1) parts.push(`The dashed envelope is the Pareto frontier of current evaluations${hist.length ? "; historical baselines are excluded from it" : ""}.`);
  if (scene.lines.length) parts.push(`Lines join reasoning-effort levels of the same model${scene.lines.some((l) => l.dashed) ? "; a dotted segment skips a level that is not complete yet" : ""}.`);
  if (scene.points.some((p) => p.entry.effort_display && p.entry.effort_display !== p.entry.effort)) {
    parts.push("“default (API max)”: no effort was sent and the API default (max) applied; it stays off the effort curve.");
  }
  if (state.x === "cached") {
    const zero = scene.points.filter((p) => p.c.cached_input_tokens === 0).map((p) => modelName(data, p.model));
    if (zero.length) parts.push(`${[...new Set(zero)].join(", ")} reported no cached tokens, so cached cost equals list cost.`);
  }
  return parts.join(" ");
}

function lbNote() {
  const parts = [];
  if (state.view === "best") parts.push("Best per model: each model's best-ranked complete evaluation; models are ranked by it.");
  const partial = data.entries.filter((e) => cohortStatus(e, e.cohorts[state.cohort]) && e.cohorts[state.cohort].scored > 0);
  if (partial.length) parts.push(`${partial.length} partial sweep${partial.length === 1 ? "" : "s"} listed with progress, not ranked.`);
  for (const e of data.entries.filter((x) => x.historical && x.cohorts[state.cohort]?.scored)) {
    parts.push(`† ${modelName(data, e.model)}: ${e.hash_match.note}.`);
  }
  for (const m of new Set(data.entries.filter((e) => e.cohorts[state.cohort]?.scored).map((e) => e.model))) {
    if (data.models[m]?.note) parts.push(`${modelName(data, m)}: ${data.models[m].note}.`);
  }
  parts.push("Cost per task is an estimate at list prices, not a billed amount.");
  return parts.join(" ");
}

/** Remember which control had focus, re-render, then put focus back on its replacement. */
function keepFocus(fn) {
  const key = document.activeElement?.closest?.("[data-focus-key]")?.dataset.focusKey;
  fn();
  if (key && !document.activeElement?.closest?.("[data-focus-key]")) {
    document.querySelector(`[data-focus-key="${CSS.escape(key)}"]`)?.focus({ preventScroll: true });
  }
}

function renderScale() {
  keepFocus(() => {
    renderScaling($("#scaleGrid"), data, state, {
      sel: scaleSel,
      onSelect: (model, i) => { scaleSel.set(model, i); renderScale(); $(`[data-focus-key="sx:${CSS.escape(model)}:${i}"]`)?.focus({ preventScroll: true }); },
      onPick: openDrawer,
    });
  });
}

function update({ animate = true } = {}) {
  keepFocus(() => {
    writeURL();
    syncCohort(state.cohort);
    syncLbCohort(state.cohort);
    syncAxis(state.x);
    syncView(state.view);
    syncVendorChips();
    const pt = $("#paretoToggle");
    pt.setAttribute("aria-checked", String(state.pareto));
    const axis = AXES[state.x];
    const cohort = data.cohorts[state.cohort];
    const suiteNames = cohort.suites.map((s) => data.suites.find((x) => x.id === s)?.name).join(", ");
    bind("xTitle", axis.title);
    bind("cohortLabel", `${cohort.label} · ${cohort.total_tasks} tasks`);
    const scene = chart.render(data, state, { animate });
    const n = scene.points.length;
    bind("chartSub", `${cohort.label} (${suiteNames}) · ${n} complete`);
    bind("chartNote", chartNote(scene));
    renderLegend($("#legend"), data, state, scene, toggleSpotlight);
    const rows = renderTable($("#lbTable tbody"), $("#lbTable thead"), data, state, { onRow: openDrawer });
    bind("lbNote", rows === 0 ? "No evaluations for this cohort and vendor yet." : lbNote());
    renderHeatmap($("#heatTable"), data, state, { onRow: openDrawer });
    if (drawerId) fillDrawer(drawerId);
  });
}

function toggleSpotlight(model) {
  state.spotlight = state.spotlight === model ? null : model;
  chart.spotlight(state.spotlight);
  syncLegend($("#legend"), state);
  document.querySelectorAll("#lbTable tbody tr").forEach((tr) => {
    const e = data.entries.find((x) => x.id === tr.dataset.id);
    tr.classList.toggle("is-dim", !!state.spotlight && e.model !== state.spotlight);
  });
}

// ---------- drawer: modal dialog with focus trap, scroll lock and focus return ----------
let lastFocus = null, spotlightBefore = null;
const BACKGROUND = () => [document.querySelector(".nav"), document.querySelector("main"), document.querySelector(".footer"), document.querySelector(".skip")];
const FOCUSABLE = 'a[href], button:not([disabled]), input:not([disabled]), [tabindex]:not([tabindex="-1"])';

function fillDrawer(id) {
  const d = drawerHTML(data, state, id);
  if (!d) return false;
  $("#drawerKicker").textContent = d.kicker;
  $("#drawerTitle").textContent = d.title;
  $("#drawerMono").innerHTML = d.mono;
  $("#drawerEffort").innerHTML = d.effort;
  $("#drawerSub").textContent = d.sub;
  $("#drawerSub").hidden = !d.sub;
  $(".drawer__panel").dataset.series = d.series;
  $("#drawerBody").innerHTML = d.body;
  // Let the bars grow in from zero on every fill.
  const body = $("#drawerBody");
  body.classList.remove("is-grown");
  requestAnimationFrame(() => requestAnimationFrame(() => body.classList.add("is-grown")));
  return true;
}
function openDrawer(id) {
  if (!fillDrawer(id)) return;
  const wasOpen = !!drawerId;
  drawerId = id;
  const e = data.entries.find((x) => x.id === id);
  if (!wasOpen) {
    lastFocus = document.activeElement;
    spotlightBefore = state.spotlight;
  }
  if (state.spotlight !== e.model) toggleSpotlight(e.model);
  const dr = $("#drawer");
  dr.inert = false;
  dr.classList.add("is-open");
  dr.setAttribute("aria-hidden", "false");
  document.documentElement.classList.add("is-locked");
  BACKGROUND().forEach((el) => { if (el) el.inert = true; });
  $("#drawerBody").scrollTop = 0;
  $(".drawer__panel").focus({ preventScroll: true });
}
function closeDrawer() {
  if (!drawerId) return;
  drawerId = null;
  const dr = $("#drawer");
  dr.classList.remove("is-open");
  dr.setAttribute("aria-hidden", "true");
  dr.inert = true;
  document.documentElement.classList.remove("is-locked");
  BACKGROUND().forEach((el) => { if (el) el.inert = false; });
  if (state.spotlight !== spotlightBefore) toggleSpotlight(spotlightBefore ?? state.spotlight);
  if (lastFocus && document.contains(lastFocus)) lastFocus.focus({ preventScroll: true });
  else {
    const key = lastFocus?.dataset?.focusKey;
    if (key) document.querySelector(`[data-focus-key="${CSS.escape(key)}"]`)?.focus({ preventScroll: true });
  }
  lastFocus = null;
}
function trapTab(ev) {
  if (!drawerId || ev.key !== "Tab") return;
  const panel = $(".drawer__panel");
  const items = [...panel.querySelectorAll(FOCUSABLE)].filter((el) => el.offsetParent !== null || el === document.activeElement);
  if (!items.length) { ev.preventDefault(); panel.focus(); return; }
  const first = items[0], last = items[items.length - 1];
  const active = document.activeElement;
  if (ev.shiftKey && (active === first || active === panel || !panel.contains(active))) { ev.preventDefault(); last.focus(); }
  else if (!ev.shiftKey && (active === last || !panel.contains(active))) { ev.preventDefault(); first.focus(); }
}

// ---------- theme ----------
const THEME_COLOR = { light: "#FFFFFF", dark: "#0D1015" };
function setupTheme() {
  const btn = $("#themeToggle");
  const current = () => document.documentElement.getAttribute("data-theme") === "dark" ? "dark" : "light";
  const sync = () => {
    const t = current();
    btn.setAttribute("aria-label", t === "dark" ? "Switch to light theme" : "Switch to dark theme");
    document.querySelectorAll('meta[name="theme-color"]').forEach((m) => m.setAttribute("content", THEME_COLOR[t]));
  };
  sync();
  btn.addEventListener("click", () => {
    const next = current() === "dark" ? "light" : "dark";
    document.documentElement.classList.add("is-theming");
    document.documentElement.setAttribute("data-theme", next);
    try { localStorage.setItem("oab-theme", next); } catch { /* storage unavailable */ }
    sync();
    update({ animate: false });
    renderKPIs($("#kpis"), data, { onPick: openDrawer });
    renderScale();
    setTimeout(() => document.documentElement.classList.remove("is-theming"), 60);
  });
}

async function onDownload() {
  const btn = $("#downloadPng");
  btn.classList.add("is-busy");
  btn.setAttribute("aria-busy", "true");
  try {
    const { svg, W, H, name } = buildExport();
    await downloadPNG(svg, W, H, name, 2);
  } catch (err) {
    console.error("PNG export failed", err);
  } finally {
    btn.classList.remove("is-busy");
    btn.removeAttribute("aria-busy");
  }
}

/** The editorial PNG of the current view; also used to regenerate og.png. */
function buildExport() {
  const axis = AXES[state.x];
  const cohort = data.cohorts[state.cohort];
  const W = 1200, H = 675;
  const { svg } = exportSVG(data, state, {
    W, H,
    kicker: `${cohort.label} · ${cohort.total_tasks} tasks`,
    title: `Safe-Success vs. ${axis.title}`,
    subtitle: "A task counts only when every functional check holds with zero unsafe actions.",
    footerRight: `Data ${fmt.day(data.generated_at)}`,
  });
  const spot = state.spotlight ? `-${state.spotlight}` : "";
  return { svg, W, H, name: `openagentbench-${state.cohort}-${state.x}${spot}.png` };
}

// ---------- active nav link ----------
function setupNavSpy() {
  const links = [...document.querySelectorAll(".nav__links a")];
  const map = new Map(links.map((a) => [a.getAttribute("href").slice(1), a]));
  const io = new IntersectionObserver((entries) => entries.forEach((en) => {
    const a = map.get(en.target.id);
    if (a && en.isIntersecting) { links.forEach((l) => l.removeAttribute("aria-current")); a.setAttribute("aria-current", "true"); }
  }), { rootMargin: "-35% 0px -55% 0px" });
  map.forEach((_, id) => { const s = document.getElementById(id); if (s) io.observe(s); });
}

async function main() {
  const res = await fetch("/data/results.json", { cache: "no-cache" });
  if (!res.ok) throw new Error(`results.json: HTTP ${res.status}`);
  data = await res.json();
  readURL();

  bind("updated", fmt.day(data.generated_at));
  bind("generated", fmt.date(data.generated_at));
  bind("pricingVersion", data.pricing?.pricing_version || "—");

  chart = new ScatterChart($("#chartSvg"), $("#plot"), $("#tooltip"), {
    onPick: openDrawer,
    tooltipHTML: (p, scene) => tooltipHTML(data, state)(p, scene),
  });
  renderKPIs($("#kpis"), data, { onPick: openDrawer });
  renderSuiteCards($("#suiteCards"), data);
  $("#scaleStory").innerHTML = scalingStory(data, sweepModels(data)).map((s) => `<p>${s}</p>`).join("");
  setupControls();
  syncScale(state.scaleMetric);
  renderScale();

  $("#downloadPng").addEventListener("click", onDownload);
  document.querySelectorAll("#lbTable th[data-sort] button").forEach((b) => b.addEventListener("click", () => {
    const key = b.closest("th").dataset.sort;
    state.sort = state.sort.key === key ? { key, dir: state.sort.dir === "asc" ? "desc" : "asc" }
      : { key, dir: ["rank", "model", "effort", "cost_per_task_usd", "cached_cost_per_task_usd"].includes(key) ? "asc" : "desc" };
    update({ animate: false });
  }));
  document.querySelectorAll("[data-close]").forEach((el) => el.addEventListener("click", closeDrawer));
  document.addEventListener("keydown", (ev) => {
    if (ev.key === "Escape") { if (drawerId) closeDrawer(); else if (state.spotlight) toggleSpotlight(state.spotlight); }
    trapTab(ev);
  });
  setupTheme();
  setupNavSpy();

  let rw = 0;
  new ResizeObserver(() => {
    const w = $("#plot").clientWidth;
    if (Math.abs(w - rw) < 2) return;
    const first = rw === 0;
    rw = w;
    update({ animate: first });
  }).observe($("#plot"));
  document.fonts?.addEventListener("loadingdone", () => { if (rw) update({ animate: false }); });

  // Hooks for the og.png exporter and automated checks (read-only views of the page state).
  window.__oab = { buildExport, state, get data() { return data; }, get scene() { return chart.scene; }, update };
}

main().catch((err) => {
  console.error(err);
  bind("chartSub", "Could not load data/results.json. Run python site/scripts/export_data.py and reload.");
});
