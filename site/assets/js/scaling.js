// Reasoning-effort scaling: one small multiple per model with an effort sweep.
// Shared y scales across cards; only complete cohorts are plotted; the API-default
// evaluation sits in its own column, never joined to the effort curve.
import { esc, fmt, monogram, modelName, vendorOf, effortLabel, niceTicks, MODEL_STYLE, cssVar, isApiDefault } from "./util.js";

export const SCALE_METRICS = {
  safe: { id: "safe", label: "Safe-Success", field: "safe_success_pct", fmt: (v) => fmt.pct(v), tick: (t) => `${t}%`, fixedMax: 100 },
  eff: { id: "eff", label: "Token Efficiency", field: "token_efficiency", fmt: (v) => fmt.eff(v), tick: (t, d) => t.toFixed(d) },
  cost: { id: "cost", label: "Cost / Task", field: "cost_per_task_usd", fmt: (v) => fmt.usd(v), tick: (t, d) => `$${t.toFixed(Math.max(2, d))}` },
};

export const SCALE_COHORTS = [
  { id: "core_50", key: "core", label: "Core", dash: "", width: 2.4 },
  { id: "frontier_29", key: "front", label: "Frontier", dash: "5 4", width: 2.2 },
  { id: "all_8", key: "all", label: "All 8", dash: "1.5 4", width: 1.6 },
];

/** Models with a reasoning-effort sweep (two or more current evaluations with an effort level). */
export function sweepModels(data) {
  const out = [];
  for (const model of Object.keys(data.models)) {
    const mine = data.entries.filter((e) => e.model === model && !e.historical);
    const levels = mine.filter((e) => e.effort_rank != null).sort((a, b) => a.effort_rank - b.effort_rank);
    if (levels.length < 2) continue;
    out.push({ model, levels, extra: mine.filter((e) => e.effort_rank == null && isApiDefault(e)) });
  }
  return out;
}

function value(e, cohort, field) {
  const c = e.cohorts[cohort];
  return c && c.complete ? c[field] : null;
}

/** Lowest-effort → highest-effort change on one cohort, using complete evaluations only. */
export function sweepDelta(sw, cohort, field = "safe_success_pct") {
  const pts = sw.levels.filter((e) => value(e, cohort, field) != null);
  if (pts.length < 2) return null;
  const a = pts[0], b = pts[pts.length - 1];
  return { from: a, to: b, v0: value(a, cohort, field), v1: value(b, cohort, field) };
}

/** Data-derived one-line findings for the section intro. */
export function scalingStory(data, sweeps) {
  const out = [];
  let bestGain = null;
  for (const sw of sweeps) {
    const d = sweepDelta(sw, "frontier_29");
    if (d && (!bestGain || d.v1 - d.v0 > bestGain.d.v1 - bestGain.d.v0)) bestGain = { sw, d };
  }
  if (bestGain && bestGain.d.v1 > bestGain.d.v0) {
    const { sw, d } = bestGain;
    const sov = d.to.suites.sovereign;
    out.push(`<b>${esc(modelName(data, sw.model))}</b> climbs from <b>${fmt.pct(d.v0)}</b> at ${esc(effortLabel(d.from))} to <b>${fmt.pct(d.v1)}</b> at ${esc(effortLabel(d.to))} on Frontier Stress` +
      (sov?.scored ? `, solving ${fmt.solved(sov.solved)}/${sov.scored} Sovereign v4.0 tasks.` : "."));
  }
  const pool = data.entries.filter((e) => !e.historical && e.cohorts.core_50?.complete);
  const topCore = pool.sort((a, b) => b.cohorts.core_50.safe_success_pct - a.cohorts.core_50.safe_success_pct)[0];
  if (topCore) {
    const all = topCore.cohorts.all_8;
    out.push(`<b>${esc(modelName(data, topCore.model))}</b> at ${esc(effortLabel(topCore))} leads Core at <b>${fmt.pct(topCore.cohorts.core_50.safe_success_pct)}</b>` +
      (all?.complete ? ` and All 8 at <b>${fmt.pct(all.safe_success_pct)}</b>` : "") +
      ` for <b>${fmt.usd(topCore.cohorts.core_50.cost_per_task_usd)}</b> per Core task.`);
  }
  return out;
}

/** Shared axis for one metric across every card. */
function sharedScale(sweeps, metric) {
  if (metric.fixedMax) return niceTicks(metric.fixedMax, 4);
  let max = 0;
  for (const sw of sweeps) for (const e of [...sw.levels, ...sw.extra]) for (const c of SCALE_COHORTS) {
    const v = value(e, c.id, metric.field);
    if (v != null) max = Math.max(max, v);
  }
  return niceTicks(max * 1.06, 4);
}

const VB = { W: 360, H: 196, l: 44, r: 14, t: 14, b: 16 };

function columns(sw) {
  const n = sw.levels.length, k = sw.extra.length;
  const pw = VB.W - VB.l - VB.r;
  const gap = k ? 0.6 : 0; // extra spacing (in columns) before the API-default column
  const slots = n + k + gap;
  const step = pw / slots;
  const cols = sw.levels.map((e, i) => ({ e, x: VB.l + step * (i + 0.5), extra: false }));
  sw.extra.forEach((e, j) => cols.push({ e, x: VB.l + step * (n + gap + j + 0.5), extra: true }));
  return { cols, step, sepX: k ? VB.l + step * (n + gap / 2) : null };
}

function cardSVG(sw, metric, scale, color, pal) {
  const { cols, step, sepX } = columns(sw);
  const ph = VB.H - VB.t - VB.b;
  const sy = (v) => VB.t + ph - (v / scale.max) * ph;
  let s = "";
  for (const t of scale.ticks) {
    const y = sy(t).toFixed(1);
    s += `<line x1="${VB.l}" x2="${VB.W - VB.r}" y1="${y}" y2="${y}" stroke="${t === 0 ? pal.lineStrong : pal.grid}"${t === 0 ? "" : ' stroke-dasharray="2 4"'} shape-rendering="crispEdges"/>`;
    s += `<text x="${VB.l - 8}" y="${y}" dy="0.32em" text-anchor="end" class="tk">${esc(metric.tick(t, scale.decimals))}</text>`;
  }
  if (sepX != null) {
    s += `<line x1="${sepX.toFixed(1)}" x2="${sepX.toFixed(1)}" y1="${VB.t - 4}" y2="${VB.t + ph}" stroke="${pal.lineStrong}" stroke-dasharray="2 3"/>`;
  }
  // column guides (hit targets are HTML buttons below; these are visual)
  cols.forEach((c, i) => {
    s += `<rect class="colband" data-i="${i}" x="${(c.x - step / 2 + 2).toFixed(1)}" y="${VB.t - 6}" width="${(step - 4).toFixed(1)}" height="${ph + 6}" rx="8"/>`;
  });
  // lines: consecutive complete levels; a gap over a partial level is dotted
  for (const co of SCALE_COHORTS) {
    const pts = cols.filter((c) => !c.extra).map((c) => ({ c, v: value(c.e, co.id, metric.field) }));
    let prev = null, skipped = false;
    for (const p of pts) {
      if (p.v == null) { if (prev && p.c.e.cohorts[co.id]?.scored) skipped = true; continue; }
      if (prev) {
        s += `<line class="ln ln--${co.key}" x1="${prev.c.x.toFixed(1)}" y1="${sy(prev.v).toFixed(1)}" x2="${p.c.x.toFixed(1)}" y2="${sy(p.v).toFixed(1)}" stroke="${co.key === "all" ? pal.ink3 : color}" stroke-width="${co.width}" stroke-linecap="round"${skipped ? ' stroke-dasharray="1 5"' : co.dash ? ` stroke-dasharray="${co.dash}"` : ""}/>`;
      }
      prev = p; skipped = false;
    }
  }
  // points
  for (const c of cols) {
    for (const co of SCALE_COHORTS) {
      const v = value(c.e, co.id, metric.field);
      if (v == null) continue;
      const y = sy(v).toFixed(1), x = c.x.toFixed(1);
      if (co.key === "core") s += `<circle class="pt pt--core" cx="${x}" cy="${y}" r="4.2" fill="${color}" stroke="${pal.surface}" stroke-width="2"/>`;
      else if (co.key === "front") s += `<circle class="pt pt--front" cx="${x}" cy="${y}" r="3.8" fill="${pal.surface}" stroke="${color}" stroke-width="2"/>`;
      else s += `<circle class="pt pt--all" cx="${x}" cy="${y}" r="2.6" fill="${pal.ink3}"/>`;
    }
  }
  return { svg: `<svg viewBox="0 0 ${VB.W} ${VB.H}" class="sc__svg" aria-hidden="true">${s}</svg>`, cols };
}

function readoutHTML(data, sw, e, metric, scale) {
  const rows = SCALE_COHORTS.map((co) => {
    const c = e.cohorts[co.id];
    if (!c || !c.scored) return `<div class="ro__row na"><span class="ro__k"><i class="key key--${co.key}"></i>${co.label}</span><span class="ro__bar"></span><span class="ro__v">not run</span></div>`;
    if (!c.complete) {
      const why = c.unscored ? `${c.unscored} unscored` : "partial";
      return `<div class="ro__row is-part"><span class="ro__k"><i class="key key--${co.key}"></i>${co.label}</span><span class="ro__bar"></span><span class="ro__v">${c.scored}/${c.total_tasks} · ${why}</span></div>`;
    }
    const v = c[metric.field];
    const w = v == null ? 0 : Math.min(100, v / scale.max * 100);
    return `<div class="ro__row"><span class="ro__k"><i class="key key--${co.key}"></i>${co.label}</span><span class="ro__bar"><i style="width:${w.toFixed(1)}%"></i></span><span class="ro__v">${metric.fmt(v)}</span></div>`;
  }).join("");
  const sov = e.suites.sovereign;
  return `<div class="ro__head"><span class="ro__lvl">${esc(effortLabel(e))}</span>` +
    (isApiDefault(e) ? `<span class="ro__note">no effort sent · off curve</span>` : "") +
    (sov?.scored ? `<span class="ro__sov">Sovereign <b>${fmt.solved(sov.solved)}/${sov.scored}</b>${sov.complete ? "" : ` of ${sov.total_tasks}`}</span>` : "") +
    `</div>${rows}<button type="button" class="ro__go" data-id="${esc(e.id)}">Inspect evaluation <span aria-hidden="true">→</span></button>`;
}

/**
 * Render every card. `sel` maps model → selected column index; `onSelect(model, i)` and
 * `onPick(entryId)` are wired by the caller.
 */
export function renderScaling(el, data, state, { sel, onSelect, onPick }) {
  const sweeps = sweepModels(data);
  const metric = SCALE_METRICS[state.scaleMetric] || SCALE_METRICS.safe;
  const scale = sharedScale(sweeps, metric);
  const pal = {
    surface: cssVar("--surface"), grid: cssVar("--grid-solid"), lineStrong: cssVar("--line-strong-solid"), ink3: cssVar("--ink-3"),
  };
  el.innerHTML = sweeps.map((sw) => {
    const key = MODEL_STYLE[sw.model]?.key || "x";
    const color = cssVar(`--series-${key}`) || cssVar("--ink-2");
    const { svg, cols } = cardSVG(sw, metric, scale, color, pal);
    const defaultSel = (() => {
      // Default selection: the highest effort level with a complete All-8 or Core result.
      for (let i = sw.levels.length - 1; i >= 0; i--) if (sw.levels[i].cohorts.core_50?.complete) return i;
      return sw.levels.length - 1;
    })();
    const i = Math.min(cols.length - 1, sel.get(sw.model) ?? defaultSel);
    const e = cols[i].e;
    const dCore = sweepDelta(sw, "core_50"), dFront = sweepDelta(sw, "frontier_29");
    const delta = (d, label) => {
      if (!d) return "";
      const diff = d.v1 - d.v0, cls = Math.abs(diff) < 0.05 ? "flat" : diff > 0 ? "up" : "down";
      const pts = cls === "flat" ? "±0.0" : `${diff > 0 ? "+" : "−"}${Math.abs(diff).toFixed(1)}`;
      return `<div class="sc__d"><span class="sc__dh"><span class="sc__dk">${label}</span><span class="sc__dp ${cls}">${pts} pts</span></span>` +
        `<span class="sc__dv">${fmt.pct(d.v0)} <span class="arr" aria-hidden="true">→</span> <b>${fmt.pct(d.v1)}</b></span>` +
        `<span class="sc__dl">${esc(effortLabel(d.from))} → ${esc(effortLabel(d.to))}</span></div>`;
    };
    const btns = cols.map((c, j) => {
      const left = (c.x / VB.W * 100).toFixed(2);
      const lbl = c.extra ? "default" : effortLabel(c.e);
      const sub = c.extra ? `<span class="sx__sub">no effort sent</span>` : "";
      return `<button type="button" role="radio" class="sx${c.extra ? " is-extra" : ""}" style="left:${left}%" data-i="${j}" aria-checked="${j === i}" tabindex="${j === i ? 0 : -1}" ` +
        `aria-label="${esc(`${modelName(data, sw.model)}, ${effortLabel(c.e)}`)}" data-focus-key="sx:${esc(sw.model)}:${j}"><span class="sx__l">${esc(lbl)}</span>${sub}</button>`;
    }).join("");
    const summary = SCALE_COHORTS.map((co) => {
      const parts = cols.map((c) => { const v = value(c.e, co.id, metric.field); return `${effortLabel(c.e)} ${v == null ? "not complete" : metric.fmt(v)}`; });
      return `${co.label}: ${parts.join(", ")}`;
    }).join(". ");
    return `<article class="sc" data-model="${esc(sw.model)}" data-series="${esc(key)}">` +
      `<header class="sc__head">${monogram(data, sw.model)}<div><h3 class="sc__name">${esc(modelName(data, sw.model))}</h3>` +
      `<p class="sc__vendor">${esc(vendorOf(data, sw.model))} · ${sw.levels.length} effort levels${sw.extra.length ? " + API default" : ""}</p></div></header>` +
      `<div class="sc__deltas">${delta(dCore, "Core")}${delta(dFront, "Frontier")}</div>` +
      `<div class="sc__plot" data-sel="${i}"><p class="sr-only">${esc(`${modelName(data, sw.model)}, ${metric.label} by effort. ${summary}.`)}</p>${svg}` +
      `<div class="sc__x" role="radiogroup" aria-label="${esc(`${modelName(data, sw.model)} effort level`)}">${btns}</div></div>` +
      `<div class="ro" aria-live="polite">${readoutHTML(data, sw, e, metric, scale)}</div></article>`;
  }).join("");

  el.querySelectorAll(".sc").forEach((card) => {
    const model = card.dataset.model;
    const plot = card.querySelector(".sc__plot");
    const sync = (i) => {
      plot.dataset.sel = i;
      card.querySelectorAll(".colband").forEach((b) => b.classList.toggle("is-on", +b.dataset.i === i));
    };
    sync(+plot.dataset.sel);
    const buttons = [...card.querySelectorAll(".sx")];
    buttons.forEach((b) => {
      b.addEventListener("click", () => onSelect(model, +b.dataset.i));
      b.addEventListener("pointerenter", () => sync(+b.dataset.i));
      b.addEventListener("pointerleave", () => sync(buttons.findIndex((x) => x.getAttribute("aria-checked") === "true")));
    });
    card.querySelector(".sc__x").addEventListener("keydown", (ev) => {
      const step = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[ev.key];
      const edge = { Home: 0, End: buttons.length - 1 }[ev.key];
      if (step == null && edge == null) return;
      ev.preventDefault();
      const cur = buttons.findIndex((b) => b.getAttribute("aria-checked") === "true");
      onSelect(model, edge ?? (cur + step + buttons.length) % buttons.length);
    });
    // Hovering a column band in the plot previews it; clicking selects it.
    const svg = card.querySelector(".sc__svg");
    svg.style.pointerEvents = "auto";
    card.querySelectorAll(".colband").forEach((band) => {
      band.addEventListener("pointerenter", () => sync(+band.dataset.i));
      band.addEventListener("click", () => onSelect(model, +band.dataset.i));
    });
    svg.addEventListener("pointerleave", () => sync(buttons.findIndex((x) => x.getAttribute("aria-checked") === "true")));
    card.querySelector(".ro__go").addEventListener("click", (ev) => onPick(ev.currentTarget.dataset.id));
  });
  return sweeps;
}
