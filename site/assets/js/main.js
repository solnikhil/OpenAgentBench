// Page controller: loads data/results.json, owns state, wires controls.
import { ScatterChart, exportSVG, downloadPNG } from "./chart.js";
import { tooltipHTML, renderLegend, syncLegend, renderTable, renderHeatmap, renderSuiteCards, drawerHTML } from "./ui.js";
import { AXES, cohortStatus, esc, fmt } from "./util.js";

const $ = (s, r = document) => r.querySelector(s);
const bind = (name, value, html = false) => document.querySelectorAll(`[data-bind="${name}"]`).forEach((el) => {
  if (html) el.innerHTML = value; else el.textContent = value;
});
const has = (obj, key) => key != null && Object.hasOwn(obj, key);

const state = { cohort: "all_8", x: "eff", spotlight: null, sort: { key: "rank", dir: "asc" } };
let data, chart, drawerId = null, defaultCohort = "all_8";

function readURL() {
  const q = new URLSearchParams(location.search);
  // Default to the broadest cohort with enough complete evaluations to compare.
  const complete = (c) => data.entries.filter((e) => e.cohorts[c]?.complete).length;
  defaultCohort = complete("all_8") >= 4 ? "all_8" : "core_50";
  state.cohort = has(data.cohorts, q.get("cohort")) ? q.get("cohort") : defaultCohort;
  state.x = has(AXES, q.get("x")) ? q.get("x") : "eff";
}

/** Reflect user choices in the URL; defaults stay out of it, and nothing is written on load. */
function writeURL() {
  const q = new URLSearchParams(location.search);
  q.delete("wip");
  if (state.cohort === defaultCohort) q.delete("cohort"); else q.set("cohort", state.cohort);
  if (state.x === "eff") q.delete("x"); else q.set("x", state.x);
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
    `${it.n != null ? `<span class="n">${it.n}</span>` : ""}</button>`).join("");
  const buttons = [...el.querySelectorAll("button")];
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
  return (current) => buttons.forEach((b) => {
    const on = b.dataset.id === current;
    b.setAttribute("aria-checked", String(on));
    b.tabIndex = on ? 0 : -1;
  });
}

let syncCohort, syncAxis;
function setupControls() {
  const short = { all_8: "All 8", core_50: "Core", frontier_29: "Frontier" };
  syncCohort = setupRadioGroup($("#cohortSeg"),
    Object.entries(data.cohorts).map(([id, c]) => ({ id, label: c.label, shortLabel: short[id], n: c.total_tasks, title: `${c.label}, ${c.total_tasks} tasks` })),
    (id) => { if (id !== state.cohort) { state.cohort = id; update(); } });
  syncAxis = setupRadioGroup($("#axisSeg"),
    Object.values(AXES).map((a) => ({ id: a.id, label: a.short, shortLabel: { eff: "Efficiency", cost: "Cost", cached: "Cached cost" }[a.id], title: a.short })),
    (id) => { if (id !== state.x) { state.x = id; update(); } });
}

function chartNote(scene) {
  const parts = [];
  if (scene.hiddenNull.length) {
    const names = [...new Set(scene.hiddenNull.map((e) => data.models[e.model]?.name || e.model))];
    parts.push(`Not plotted on this axis: ${names.join(", ")} (cached-input list price not on file).`);
  }
  const hist = scene.points.filter((p) => p.historical);
  for (const p of hist) parts.push(`† ${data.models[p.model]?.name}: historical baseline, not ranked (${p.entry.hash_match?.note}).`);
  if (scene.partial.length) {
    const n = scene.partial.length;
    parts.push(`${n} partial sweep${n === 1 ? " is" : "s are"} not plotted; ${n === 1 ? "it is" : "they are"} listed in the leaderboard with progress.`);
  }
  if (scene.lines.length) parts.push(`Lines join reasoning-effort levels of the same model${scene.lines.some((l) => l.dashed) ? "; a dotted segment skips a level that is not complete yet" : ""}.`);
  if (scene.points.some((p) => p.entry.effort_display && p.entry.effort_display !== p.entry.effort)) {
    parts.push("“default (API max)”: no effort was sent and the API default (max) applied; it stays off the sweep curve.");
  }
  if (state.x === "cached") {
    const zero = scene.points.filter((p) => p.c.cached_input_tokens === 0).map((p) => data.models[p.model]?.name);
    if (zero.length) parts.push(`${[...new Set(zero)].join(", ")} reported no cached tokens, so cached cost equals list cost.`);
  }
  return parts.join(" ");
}

function lbNote() {
  const parts = [];
  const partial = data.entries.filter((e) => cohortStatus(e, e.cohorts[state.cohort]) && e.cohorts[state.cohort].scored > 0);
  if (partial.length) parts.push(`${partial.length} partial sweep${partial.length === 1 ? "" : "s"} listed with progress, not ranked.`);
  for (const e of data.entries.filter((x) => x.historical && x.cohorts[state.cohort]?.scored)) {
    parts.push(`† ${data.models[e.model]?.name}: ${e.hash_match.note}.`);
  }
  for (const m of new Set(data.entries.filter((e) => e.cohorts[state.cohort]?.scored).map((e) => e.model))) {
    if (data.models[m]?.note) parts.push(`${data.models[m].name}: ${data.models[m].note}.`);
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

function update({ animate = true } = {}) {
  keepFocus(() => {
    writeURL();
    syncCohort(state.cohort);
    syncAxis(state.x);
    const axis = AXES[state.x];
    const cohort = data.cohorts[state.cohort];
    const suiteNames = cohort.suites.map((s) => data.suites.find((x) => x.id === s)?.name).join(", ");
    bind("xTitle", axis.title);
    bind("cohortLabel", `${cohort.label} (${cohort.total_tasks} tasks)`);
    const scene = chart.render(data, state, { animate });
    const n = scene.points.length;
    bind("chartSub", `${cohort.label} · ${cohort.total_tasks} tasks (${suiteNames}). ${n} complete evaluation${n === 1 ? "" : "s"} plotted.`);
    bind("chartNote", chartNote(scene));
    renderLegend($("#legend"), data, state, scene, toggleSpotlight);
    const rows = renderTable($("#lbTable tbody"), $("#lbTable thead"), data, state, { onRow: openDrawer });
    bind("lbNote", rows === 0 ? "No evaluations for this cohort yet." : lbNote());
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
const BACKGROUND = () => [document.querySelector(".topbar"), document.querySelector("main"), document.querySelector(".footer"), document.querySelector(".skip")];
const FOCUSABLE = 'a[href], button:not([disabled]), input:not([disabled]), [tabindex]:not([tabindex="-1"])';

function fillDrawer(id) {
  const d = drawerHTML(data, state, id);
  if (!d) return false;
  $("#drawerKicker").textContent = d.kicker;
  $("#drawerTitle").textContent = d.title;
  $("#drawerSub").textContent = d.sub;
  $("#drawerSub").hidden = !d.sub;
  $("#drawerBody").innerHTML = d.body;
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
const THEME_COLOR = { light: "#FAFAFB", dark: "#0E1218" };
function setupTheme() {
  const btn = $("#themeToggle");
  const current = () => document.documentElement.getAttribute("data-theme") ||
    (matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light");
  const sync = () => {
    const t = current();
    btn.setAttribute("aria-label", t === "dark" ? "Switch to light theme" : "Switch to dark theme");
    // An explicit choice overrides the media-matched theme-color tags.
    if (document.documentElement.getAttribute("data-theme")) {
      document.querySelectorAll('meta[name="theme-color"]').forEach((m) => m.setAttribute("content", THEME_COLOR[t]));
    }
  };
  sync();
  btn.addEventListener("click", () => {
    const next = current() === "dark" ? "light" : "dark";
    document.documentElement.setAttribute("data-theme", next);
    try { localStorage.setItem("oab-theme", next); } catch { /* storage unavailable */ }
    sync();
    setTimeout(() => update({ animate: false }), 0);
  });
  matchMedia("(prefers-color-scheme: dark)").addEventListener("change", () => {
    if (!document.documentElement.getAttribute("data-theme")) { sync(); update({ animate: false }); }
  });
}

async function onDownload() {
  const btn = $("#downloadPng");
  btn.classList.add("is-busy");
  btn.setAttribute("aria-busy", "true");
  try {
    const axis = AXES[state.x];
    const cohort = data.cohorts[state.cohort];
    const { svg } = exportSVG(data, state, {
      W: 1200, H: 675,
      title: `Safe-Success vs. ${axis.title}`,
      subtitle: `${cohort.label} · ${cohort.total_tasks} tasks`,
      footerRight: `oab.itsjustmatrix.com · data ${data.generated_at.slice(0, 10)}`,
    });
    const spot = state.spotlight ? `-${state.spotlight}` : "";
    await downloadPNG(svg, 1200, 675, `openagentbench-${state.cohort}-${state.x}${spot}.png`, 2);
  } catch (err) {
    console.error("PNG export failed", err);
  } finally {
    btn.classList.remove("is-busy");
    btn.removeAttribute("aria-busy");
  }
}

async function main() {
  const res = await fetch("/data/results.json", { cache: "no-cache" });
  if (!res.ok) throw new Error(`results.json: HTTP ${res.status}`);
  data = await res.json();
  readURL();

  const attempts = data.entries.reduce((n, e) => n + (e.attempt_counts?.scored_attempts || 0), 0);
  bind("updated", fmt.day(data.generated_at));
  bind("generated", fmt.date(data.generated_at));
  bind("tasks", String(data.cohorts.all_8.total_tasks));
  bind("suites", String(data.suites.length));
  bind("evals", String(data.entries.length));
  bind("attempts", fmt.int(attempts));

  chart = new ScatterChart($("#chartSvg"), $("#plot"), $("#tooltip"), {
    onPick: openDrawer,
    tooltipHTML: (p, scene) => tooltipHTML(data, state)(p, scene),
  });
  renderSuiteCards($("#suiteCards"), data);
  setupControls();

  $("#downloadPng").addEventListener("click", onDownload);
  document.querySelectorAll("#lbTable th[data-sort] button").forEach((b) => b.addEventListener("click", () => {
    const key = b.closest("th").dataset.sort;
    state.sort = state.sort.key === key ? { key, dir: state.sort.dir === "asc" ? "desc" : "asc" }
      : { key, dir: key === "rank" || key === "model" || key === "effort" || key === "cost_per_task_usd" ? "asc" : "desc" };
    update({ animate: false });
  }));
  document.querySelectorAll("[data-close]").forEach((el) => el.addEventListener("click", closeDrawer));
  document.addEventListener("keydown", (ev) => {
    if (ev.key === "Escape") { if (drawerId) closeDrawer(); else if (state.spotlight) toggleSpotlight(state.spotlight); }
    trapTab(ev);
  });
  setupTheme();

  let rw = 0;
  new ResizeObserver(() => {
    const w = $("#plot").clientWidth;
    if (Math.abs(w - rw) < 2) return;
    const first = rw === 0;
    rw = w;
    update({ animate: first });
  }).observe($("#plot"));
  document.fonts?.addEventListener("loadingdone", () => { if (rw) update({ animate: false }); });
}

main().catch((err) => {
  console.error(err);
  bind("chartSub", "Could not load data/results.json. Run python site/scripts/export_data.py and reload.");
});
