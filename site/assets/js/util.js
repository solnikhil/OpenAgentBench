// Shared helpers: formatting, model styling, marker shapes, ranking, entry status.

export const MODEL_STYLE = {
  "muse-ember-1.1": { key: "muse", shape: "circle" },
  "gpt-6-luna": { key: "luna", shape: "square" },
  "claude-haiku-5.5": { key: "haiku", shape: "diamond" },
  "gpt-6.1-terra": { key: "terra", shape: "triangle" },
  "fireworks-nexus-auto": { key: "fireworks", shape: "pentagon" },
};
const FALLBACK_SHAPES = ["circle", "square", "diamond", "triangle", "pentagon"];

// Order matters: it is the order of the X-axis switch. Cost per task is the default view.
export const AXES = {
  cost: { id: "cost", short: "Cost / Task", label: "Cost Per Task (USD)", field: "cost_per_task_usd",
          title: "Cost per Task", axis: "Estimated cost per task at list prices (USD)", better: "left" },
  eff: { id: "eff", short: "Token Efficiency", label: "Token Efficiency (Solved / 1M tok)", field: "token_efficiency",
         title: "Token Efficiency", axis: "Safe-solved tasks per 1M total tokens", better: "right" },
  cached: { id: "cached", short: "Cached Cost", label: "Cached Cost / Task", field: "cached_cost_per_task_usd",
            title: "Cached Cost per Task", axis: "Estimated cost per task with cached input at the cached price (USD)", better: "left" },
};
export const DEFAULT_AXIS = "cost";

// On screen the chart uses Inter; the PNG export is rasterised from an <img>, which cannot
// load web fonts, so it uses a system stack and measures with that same stack.
export const SCREEN_FONT = `Inter, ui-sans-serif, system-ui, -apple-system, "Segoe UI", Roboto, Arial, sans-serif`;
export const MONO_FONT = `"JetBrains Mono", ui-monospace, "SF Mono", "Cascadia Mono", Consolas, monospace`;
export const EXPORT_FONT = `"Segoe UI", system-ui, -apple-system, Roboto, "Helvetica Neue", Arial, sans-serif`;
export const EXPORT_MONO = `Consolas, "SF Mono", Menlo, "Courier New", monospace`;

export function cssVar(name, el = document.documentElement) {
  return getComputedStyle(el).getPropertyValue(name).trim();
}

export function modelStyle(modelId, index = 0) {
  const s = MODEL_STYLE[modelId];
  if (s) return { ...s, color: cssVar(`--series-${s.key}`) || cssVar("--ink-2") };
  return { key: modelId, shape: FALLBACK_SHAPES[index % FALLBACK_SHAPES.length], color: cssVar("--ink-2") };
}

export function palette() {
  return {
    surface: cssVar("--surface"), surface2: cssVar("--surface-2"), bg: cssVar("--bg"),
    ink: cssVar("--ink"), ink2: cssVar("--ink-2"), ink3: cssVar("--ink-3"),
    line: cssVar("--line-solid"), lineStrong: cssVar("--line-strong-solid"), grid: cssVar("--grid-solid"),
    accent: cssVar("--accent"), glow: cssVar("--chart-glow"), frontier: cssVar("--frontier"),
    pill: cssVar("--pill-bg"), pillInk: cssVar("--pill-ink"),
  };
}

/** SVG markup for a marker centred on (0,0). */
export function shapeMarkup(shape, s, attrs = "") {
  const k = (v) => (v * s).toFixed(2);
  switch (shape) {
    case "square":
      return `<rect x="${k(-0.88)}" y="${k(-0.88)}" width="${k(1.76)}" height="${k(1.76)}" rx="${k(0.32)}" ${attrs}/>`;
    case "diamond":
      return `<path d="M0 ${k(-1.22)}L${k(1.22)} 0L0 ${k(1.22)}L${k(-1.22)} 0Z" ${attrs}/>`;
    case "triangle":
      return `<path d="M0 ${k(-1.2)}L${k(1.12)} ${k(0.82)}L${k(-1.12)} ${k(0.82)}Z" stroke-linejoin="round" ${attrs}/>`;
    case "pentagon": {
      const pts = [];
      for (let i = 0; i < 5; i++) {
        const a = -Math.PI / 2 + (i * 2 * Math.PI) / 5;
        pts.push(`${(Math.cos(a) * s * 1.1).toFixed(2)} ${(Math.sin(a) * s * 1.1).toFixed(2)}`);
      }
      return `<path d="M${pts.join("L")}Z" stroke-linejoin="round" ${attrs}/>`;
    }
    default:
      return `<circle r="${k(1)}" ${attrs}/>`;
  }
}

/** Small inline swatch for legends and tables. */
export function swatch(modelId, { hollow = false, index = 0, size = 5 } = {}) {
  const st = modelStyle(modelId, index);
  const attrs = hollow
    ? `fill="none" stroke="${st.color}" stroke-width="1.8"`
    : `fill="${st.color}"`;
  return `<svg viewBox="-7 -7 14 14" aria-hidden="true">${shapeMarkup(st.shape, size, attrs)}</svg>`;
}

/** Monogram tile: the model's chart marker in a tinted, series-coloured tile. */
export function monogram(data, modelId, { hollow = false } = {}) {
  const idx = Object.keys(data.models).indexOf(modelId);
  const key = MODEL_STYLE[modelId]?.key || "x";
  return `<span class="mono-tile" data-series="${esc(key)}" aria-hidden="true">${swatch(modelId, { hollow, index: Math.max(0, idx) })}</span>`;
}

export const fmt = {
  pct: (v, d = 1) => (v == null ? "—" : `${v.toFixed(d)}%`),
  eff: (v) => (v == null ? "—" : v.toFixed(2)),
  usd: (v) => {
    if (v == null) return "—";
    if (v === 0) return "$0";
    if (v < 0.001) return `$${v.toFixed(5)}`;
    if (v < 0.1) return `$${v.toFixed(4)}`;
    return `$${v.toFixed(3)}`;
  },
  solved: (v) => (v == null ? "—" : Number.isInteger(v) ? String(v) : v.toFixed(2)),
  int: (v) => (v == null ? "—" : Math.round(v).toLocaleString("en-US")),
  compact: (v) => {
    if (v == null) return "—";
    if (v >= 1e6) return `${(v / 1e6).toFixed(v >= 1e7 ? 1 : 2)}M`;
    if (v >= 1e3) return `${(v / 1e3).toFixed(v >= 1e5 ? 0 : 1)}K`;
    return String(Math.round(v));
  },
  date: (iso) => {
    try {
      const d = new Date(iso);
      return d.toLocaleString("en-US", { month: "short", day: "numeric", year: "numeric", hour: "2-digit", minute: "2-digit", timeZone: "UTC", timeZoneName: "short" });
    } catch { return iso; }
  },
  day: (iso) => {
    try {
      return new Date(iso).toLocaleDateString("en-US", { month: "short", day: "numeric", year: "numeric", timeZone: "UTC" });
    } catch { return iso; }
  },
};

export function esc(s) {
  return String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

export const modelName = (data, id) => data.models[id]?.name || id;
export const vendorOf = (data, id) => data.models[id]?.vendor || "";

/** Display text of an entry's effort, e.g. "low" or "default (API max)". */
export function effortLabel(entry) {
  return entry.effort_display || entry.effort;
}

/** True for an entry whose effort was not sent (API default), kept off every effort curve. */
export function isApiDefault(entry) {
  return entry.effort_source === "api_default" && !entry.historical;
}

/** Canonical effort order for sorting: minimal → … → max, then default. */
export function effortSortKey(data, effort) {
  const order = [...(data.effort_order || []), "default"];
  const i = order.indexOf(effort);
  return i < 0 ? order.length : i;
}

/**
 * Current, complete entries of a cohort ranked by safe-success, ties on token
 * efficiency. Historical baselines and partial sweeps are never ranked.
 */
export function rankedEntries(entries, cohort) {
  return entries
    .filter((e) => !e.historical && e.cohorts[cohort]?.complete)
    .sort((a, b) => {
      const A = a.cohorts[cohort], B = b.cohorts[cohort];
      return (B.safe_success_pct - A.safe_success_pct) || ((B.token_efficiency ?? 0) - (A.token_efficiency ?? 0));
    });
}

export function rankMap(entries, cohort) {
  const map = new Map();
  rankedEntries(entries, cohort).forEach((e, i) => map.set(e.id, i + 1));
  return map;
}

/** Best current complete entry of a cohort by any field (ties on safe-success, then efficiency). */
export function leaderBy(entries, cohort, field, dir = "desc") {
  const pool = entries.filter((e) => !e.historical && e.cohorts[cohort]?.complete && e.cohorts[cohort][field] != null);
  pool.sort((a, b) => {
    const A = a.cohorts[cohort], B = b.cohorts[cohort];
    const d = dir === "desc" ? B[field] - A[field] : A[field] - B[field];
    return d || (B.safe_success_pct - A.safe_success_pct) || ((B.token_efficiency ?? 0) - (A.token_efficiency ?? 0));
  });
  return pool[0] || null;
}

/**
 * Status of an entry within one cohort: null when complete, otherwise the kind
 * and a short label ("running · 32/79", "75/79 · 4 unscored").
 */
export function cohortStatus(entry, c) {
  if (!c || c.complete) return null;
  const count = `${c.scored}/${c.total_tasks}`;
  if (entry.run_state === "in_progress") return { kind: "in_progress", label: `running · ${count}`, short: count };
  const why = c.unscored ? `${c.unscored} unscored` : "stopped";
  return { kind: "incomplete", label: `${count} · ${why}`, short: count };
}

/** Nice tick values from 0 to >= max, on 1-2-5 steps, with exact decimals. */
export function niceTicks(max, target = 5) {
  if (!(max > 0)) return { max: 1, ticks: [0, 0.2, 0.4, 0.6, 0.8, 1], step: 0.2, decimals: 1 };
  const raw = max / target;
  const pow = Math.pow(10, Math.floor(Math.log10(raw)));
  let step = pow * 10;
  for (const s of [1, 2, 5, 10]) { if (raw <= s * pow * (1 + 1e-9)) { step = s * pow; break; } }
  const decimals = Math.max(0, Math.ceil(-Math.log10(step) - 1e-9));
  const top = Math.ceil(max / step - 1e-9) * step;
  const ticks = [];
  for (let i = 0; i * step <= top + step / 2; i++) ticks.push(+(i * step).toFixed(decimals + 2));
  return { max: +top.toFixed(decimals + 2), ticks, step, decimals };
}

let _ctx;
export function textWidth(text, size, weight = 500, family = SCREEN_FONT) {
  _ctx = _ctx || document.createElement("canvas").getContext("2d");
  _ctx.font = `${weight} ${size}px ${family}`;
  return _ctx.measureText(text).width;
}

/** "r, g, b" triplet from a CSS custom property holding one. */
export function rgbVar(name) {
  return cssVar(name).split(",").map((v) => parseFloat(v));
}

/** WCAG relative luminance and contrast ratio for [r, g, b] in 0..255. */
export function luminance([r, g, b]) {
  const f = (v) => { v /= 255; return v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4); };
  return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b);
}
export function contrast(a, b) {
  const [x, y] = [luminance(a), luminance(b)].sort((p, q) => q - p);
  return (x + 0.05) / (y + 0.05);
}

export function prefersReducedMotion() {
  return matchMedia("(prefers-reduced-motion: reduce)").matches;
}
