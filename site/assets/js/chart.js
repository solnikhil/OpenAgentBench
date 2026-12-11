// Custom SVG scatter + reasoning-effort curves + Pareto envelope. No chart library.
import { AXES, EXPORT_FONT, EXPORT_MONO, MONO_FONT, SCREEN_FONT, esc, fmt, modelStyle, niceTicks, palette,
         rankMap, shapeMarkup, textWidth, effortLabel, effortSortKey, prefersReducedMotion } from "./util.js";

const EASE = (t) => 1 - Math.pow(1 - t, 3);
let uid = 0;

/** Does segment s = [x1, y1, x2, y2] cross the box b (Liang–Barsky clip)? */
function segHitsBox(s, b) {
  const [x1, y1, x2, y2] = s;
  const dx = x2 - x1, dy = y2 - y1;
  let t0 = 0, t1 = 1;
  const clip = (p, q) => {
    if (p === 0) return q >= 0;
    const t = q / p;
    if (p < 0) { if (t > t1) return false; if (t > t0) t0 = t; }
    else { if (t < t0) return false; if (t < t1) t1 = t; }
    return true;
  };
  return clip(-dx, x1 - b.x0) && clip(dx, b.x1 - x1) && clip(-dy, y1 - b.y0) && clip(dy, b.y1 - y1) && t0 <= t1;
}

function segsCross(a, b) {
  const o = (px, py, qx, qy, rx, ry) => (qx - px) * (ry - py) - (qy - py) * (rx - px);
  return o(a[0], a[1], a[2], a[3], b[0], b[1]) * o(a[0], a[1], a[2], a[3], b[2], b[3]) < 0 &&
    o(b[0], b[1], b[2], b[3], a[0], a[1]) * o(b[0], b[1], b[2], b[3], a[2], a[3]) < 0;
}

function overlapArea(a, b) {
  return Math.max(0, Math.min(a.x1, b.x1) - Math.max(a.x0, b.x0)) * Math.max(0, Math.min(a.y1, b.y1) - Math.max(a.y0, b.y0));
}

/** Fewest decimals that print a tick step exactly (0.25 -> 2, 0.5 -> 1, 5 -> 0). */
function stepDecimals(step) {
  for (let d = 0; d < 8; d++) {
    const v = step * 10 ** d;
    if (Math.abs(v - Math.round(v)) < 1e-6) return d;
  }
  return 8;
}

/**
 * X ticks on 1-2-5 steps around the data. The axis starts at 0 unless every value sits
 * well clear of it, in which case it starts at the nearest step below the data, so a tight
 * cluster is not squeezed into one corner. Tick labels always state the true range.
 */
export function xScale(vals, target = 6) {
  const hi = Math.max(0, ...vals);
  if (!(hi > 0)) return { min: 0, max: 1, ticks: [0, 0.2, 0.4, 0.6, 0.8, 1], step: 0.2, decimals: 1 };
  const lo = Math.min(...vals);
  const pad = Math.max((hi - lo) * 0.09, hi * 0.03);
  const b = hi + pad;
  let a = lo - pad;
  if (a < 0.25 * b) a = 0;
  const raw = (b - a) / target;
  const pow = 10 ** Math.floor(Math.log10(raw));
  const mult = [1, 2, 5, 10].find((s) => raw <= s * pow * (1 + 1e-9)) ?? 10;
  const step = +(mult * pow).toPrecision(6);
  const decimals = stepDecimals(step);
  const i0 = Math.floor(a / step + 1e-9), i1 = Math.ceil(b / step - 1e-9);
  const ticks = [];
  for (let i = i0; i <= i1; i++) ticks.push(+(i * step).toFixed(decimals));
  return { min: ticks[0], max: ticks[ticks.length - 1], ticks, step, decimals };
}

/** X-axis value as text, with decimals that match the tick step exactly. */
export function xTickLabel(axis, t, decimals) {
  return axis.id === "eff" ? t.toFixed(decimals) : `$${t.toFixed(Math.max(2, decimals))}`;
}

function xValueText(axis, v) {
  return axis.id === "eff" ? `token efficiency ${fmt.eff(v)} per 1M tokens` : `${axis.short.toLowerCase()} ${fmt.usd(v)}`;
}

function xValueShort(axis, v) {
  return axis.id === "eff" ? fmt.eff(v) : fmt.usd(v);
}

/**
 * Non-dominated current evaluations: no other point is both at least as good on the x axis
 * (cheaper, or more token-efficient) and at least as safe-successful. Historical baselines are
 * never part of the frontier.
 */
export function paretoFront(points, axis) {
  const cand = points.filter((p) => !p.historical);
  const atLeast = (b, a) => (axis.better === "left" ? b.vx <= a.vx : b.vx >= a.vx) && b.vy >= a.vy;
  const front = cand.filter((a) => !cand.some((b) => b !== a && atLeast(b, a) && (b.vx !== a.vx || b.vy !== a.vy)));
  return front.sort((a, b) => a.vx - b.vx);
}

/** Everything needed to draw one frame, in pixel space. */
export function computeScene(data, state, dims) {
  const { W, H, exportMode, extraBottom = 0 } = dims;
  const font = dims.font || SCREEN_FONT;
  const compact = W < 560;
  const primaryOnly = !exportMode && W <= 520;
  const m = exportMode
    ? { t: 222, r: 76, b: 148 + extraBottom, l: 94 }
    : { t: 30, r: compact ? 14 : 24, b: compact ? 50 : 54, l: compact ? 42 : 56 };
  const pw = W - m.l - m.r, ph = H - m.t - m.b;
  const axis = AXES[state.x];
  const cohort = state.cohort;
  const ranks = rankMap(data.entries, cohort);
  const modelIndex = new Map(Object.keys(data.models).map((k, i) => [k, i]));

  // Only cohorts with every task scored are comparable points. Partial sweeps stay in the table.
  const partial = [];
  const hiddenNull = [];
  const rows = [];
  for (const e of data.entries) {
    const c = e.cohorts[cohort];
    if (!c || !c.scored) continue;
    if (!c.complete) { partial.push(e); continue; }
    const vx = c[axis.field];
    if (vx == null) { hiddenNull.push(e); continue; }
    rows.push({ e, c, vx, vy: c.safe_success_pct });
  }

  const yMaxRaw = Math.max(0, ...rows.map((r) => r.vy));
  const xt = xScale(rows.map((r) => r.vx), compact ? 4 : 7);
  const yTop = Math.min(100, Math.max(20, Math.ceil((yMaxRaw + 7) / 10) * 10));
  const yt = niceTicks(yTop, compact ? 4 : 5);
  const yMax = Math.min(yt.max, 100) || 100;
  const sx = (v) => m.l + ((v - xt.min) / (xt.max - xt.min)) * pw;
  const sy = (v) => m.t + ph - (v / yMax) * ph;

  const R = exportMode ? 7.5 : compact ? 5.5 : 6.5;
  const points = rows.map(({ e, c, vx, vy }, idx) => ({
    id: e.id, idx, entry: e, c, model: e.model, vx, vy,
    x: sx(vx), y: sy(vy),
    historical: e.historical,
    rank: ranks.get(e.id) || null,
    style: modelStyle(e.model, modelIndex.get(e.model) || 0),
    r: R,
    aria: `${data.models[e.model]?.name || e.model}${e.historical ? " (historical baseline, not ranked)" : ""}, effort ${effortLabel(e)}: ` +
          `safe-success ${fmt.pct(vy)}, ${xValueText(axis, vx)}. Press Enter for details.`,
  }));

  // Effort curves join consecutive plotted levels of one model. A segment that skips a level
  // still running (or incomplete) in this cohort is dotted. Entries without an effort rank
  // (API default, historical) stay off every curve.
  const byModel = new Map();
  for (const p of points) {
    if (!byModel.has(p.model)) byModel.set(p.model, []);
    byModel.get(p.model).push(p);
  }
  const lines = [];
  for (const [model, ps] of byModel) {
    const ordered = ps.filter((p) => p.entry.effort_rank != null).sort((a, b) => a.entry.effort_rank - b.entry.effort_rank);
    for (let i = 1; i < ordered.length; i++) {
      const a = ordered[i - 1], b = ordered[i];
      const skips = partial.some((e) => e.model === model && e.effort_rank != null &&
        e.effort_rank > a.entry.effort_rank && e.effort_rank < b.entry.effort_rank);
      lines.push({ model, a: a.id, b: b.id, dashed: skips, color: b.style.color, seg: [a.x, a.y, b.x, b.y] });
    }
  }

  // Pareto envelope over current points.
  const front = state.pareto === false ? [] : paretoFront(points, axis);
  const frontIds = new Set(front.map((p) => p.id));
  for (const p of points) p.onFront = frontIds.has(p.id);
  const frontSegs = [];
  for (let i = 1; i < front.length; i++) frontSegs.push([front[i - 1].x, front[i - 1].y, front[i].x, front[i].y]);

  // Direct labels. Markers, curve segments, the frontier and earlier labels are obstacles; a
  // secondary label that cannot find a clear spot is dropped rather than drawn over something.
  const nameSize = exportMode ? 15 : compact ? 11 : 12.5;
  const subSize = exportMode ? 12.5 : compact ? 10 : 11;
  const pad = 4;
  const markers = points.map((p) => ({ x0: p.x - p.r - pad, y0: p.y - p.r - pad, x1: p.x + p.r + pad, y1: p.y + p.r + pad }));
  const segs = [...lines.map((l) => l.seg), ...frontSegs];
  const labels = [];
  const bounds = { x0: m.l + 2, x1: W - 4, y0: m.t - 2, y1: m.t + ph - 4 };
  const score = (b) => {
    if (b.x0 < bounds.x0 || b.x1 > bounds.x1 || b.y0 < bounds.y0 || b.y1 > bounds.y1) return 1e6;
    let s = 0;
    for (const o of markers) s += overlapArea(b, o) * 4;
    for (const l of labels) s += overlapArea(b, l.box) * 4;
    for (const g of segs) if (segHitsBox(g, b)) s += 400;
    for (const l of labels) if (l.lead && segHitsBox(l.lead, b)) s += 400;
    return s;
  };

  const RINGS = compact ? [0, 8, 18, 30, 44, 60, 80, 100, 124] : [0, 8, 18, 30, 44, 60, 80];
  // A label whose nearest edge sits more than a hair from its marker gets a leader line, so it
  // can never be read as belonging to a neighbouring point.
  const nearest = (p, b) => [Math.max(b.x0, Math.min(p.x, b.x1)), Math.max(b.y0, Math.min(p.y, b.y1))];
  const isFar = (p, b) => { const [bx, by] = nearest(p, b); return Math.hypot(bx - p.x, by - p.y) > p.r + 13; };
  const place = (p, text, size, weight) => {
    const w = textWidth(text, size, weight, font) + 4, h = size + 4, g = p.r + 6;
    let best = null;
    RINGS.forEach((add, ring) => {
      if (best && best.score === 0) return;
      const d = g + add, dd = d * 0.72;
      const opts = [
        { x: p.x + d, y: p.y, anchor: "start" },
        { x: p.x - d, y: p.y, anchor: "end" },
        { x: p.x, y: p.y - d - h / 2 + 2, anchor: "middle" },
        { x: p.x, y: p.y + d + h / 2 - 2, anchor: "middle" },
        { x: p.x + dd, y: p.y - dd - h / 2 + 3, anchor: "start" },
        { x: p.x + dd, y: p.y + dd + h / 2 - 3, anchor: "start" },
        { x: p.x - dd, y: p.y - dd - h / 2 + 3, anchor: "end" },
        { x: p.x - dd, y: p.y + dd + h / 2 - 3, anchor: "end" },
        { x: p.x + d, y: p.y - h, anchor: "start" },
        { x: p.x + d, y: p.y + h, anchor: "start" },
        { x: p.x - d, y: p.y - h, anchor: "end" },
        { x: p.x - d, y: p.y + h, anchor: "end" },
        { x: p.x + w / 3, y: p.y - d - h / 2 + 2, anchor: "middle" },
        { x: p.x - w / 3, y: p.y - d - h / 2 + 2, anchor: "middle" },
        { x: p.x + w / 3, y: p.y + d + h / 2 - 2, anchor: "middle" },
        { x: p.x - w / 3, y: p.y + d + h / 2 - 2, anchor: "middle" },
      ];
      for (const c of opts) {
        const x0 = c.anchor === "start" ? c.x : c.anchor === "end" ? c.x - w : c.x - w / 2;
        const box = { x0, y0: c.y - h / 2, x1: x0 + w, y1: c.y + h / 2 };
        // The leader line of a far label must not cross a marker or curve either.
        let s = score(box);
        const far = isFar(p, box);
        if (far && s < 1e6) {
          const [bx, by] = nearest(p, box);
          const lead = [p.x, p.y, bx, by];
          for (const [i, o] of markers.entries()) if (i !== p.idx && segHitsBox(lead, o)) s += 200;
          for (const l of labels) if (segHitsBox(lead, l.box)) s += 200;
          for (const g of segs) if (segsCross(lead, g)) s += 200;
        }
        if (!best || s < best.score) best = { ...c, box, score: s, ring, far };
        if (s === 0) break;
      }
    });
    return best;
  };
  const labelFor = (p, isPrimary) => {
    const multi = byModel.get(p.model).length > 1;
    const eff = effortLabel(p.entry);
    const nameText = (data.models[p.model]?.name || p.model) + (p.historical ? " †" : "");
    const showEffort = !primaryOnly && (multi || p.entry.effort !== "default");
    // Primary labels fall back to the bare name; nothing is drawn over a marker, a curve or
    // another label.
    // On a narrow chart a long name may also fall back to its shortest distinctive form
    // ("Claude Haiku 5.5" -> "Haiku 5.5"), so every model can still be named in place.
    const words = nameText.split(" ");
    const shortName = compact && words.length >= 3 ? words.slice(1).join(" ") : null;
    const variants = isPrimary
      ? [showEffort ? `${nameText} · ${eff}` : nameText, ...(showEffort ? [nameText] : []), ...(shortName ? [shortName] : [])]
      : [eff];
    const size = isPrimary ? nameSize : subSize, weight = isPrimary ? 600 : 500;
    for (const v of variants) {
      const b = place(p, v, size, weight);
      if (b && b.score === 0) return { p, best: b, text: v, size, weight, isPrimary };
    }
    return null;
  };
  const commit = ({ p, best, text, size, weight, isPrimary }) => {
    let leader = null;
    if (best.far) {
      const [bx, by] = nearest(p, best.box);
      const len = Math.hypot(bx - p.x, by - p.y) || 1;
      leader = { x1: p.x + ((bx - p.x) / len) * (p.r + 2.5), y1: p.y + ((by - p.y) / len) * (p.r + 2.5), x2: bx, y2: by };
    }
    // A primary label reads "<name> · <effort>": the name carries the weight, the effort recedes.
    const cut = isPrimary ? text.indexOf(" · ") : -1;
    labels.push({ id: p.id, model: p.model, text, size, weight, x: best.x, y: best.y, anchor: best.anchor,
                  name: cut > 0 ? text.slice(0, cut) : text, rest: cut > 0 ? text.slice(cut) : "",
                  box: best.box, primary: isPrimary, color: isPrimary ? "ink" : "ink2", leader,
                  lead: leader ? [leader.x1, leader.y1, leader.x2, leader.y2] : null, clear: true });
  };
  // Each model is named once, at whichever of its points has the closest clear spot (ties go to
  // the higher point); models are named in order of their best score. Every other point then
  // gets its effort level.
  const byTop = (ps) => [...ps].sort((a, b) => b.vy - a.vy);
  const named = new Set();
  const models = [...byModel.entries()].sort((a, b) => byTop(b[1])[0].vy - byTop(a[1])[0].vy);
  for (const [, ps] of models) {
    let pick = null;
    for (const p of byTop(ps)) {
      const c = labelFor(p, true);
      if (c && (!pick || c.best.ring < pick.best.ring || (c.best.far === false && pick.best.far))) pick = c;
      if (pick && pick.best.ring === 0 && !pick.best.far) break;
    }
    if (pick) { commit(pick); named.add(pick.p.id); }
  }
  if (!primaryOnly) {
    for (const p of byTop(points)) {
      if (named.has(p.id)) continue;
      const c = labelFor(p, false);
      if (c) commit(c);
    }
  }

  return { W, H, m, pw, ph, axis, cohort, xt, yt: { ...yt, max: yMax, ticks: yt.ticks.filter((t) => t <= yMax) },
           sx, sy, points, lines, labels, hiddenNull, partial, compact, exportMode, ranks, font,
           front, frontIds, frontSegs, markers };
}

function staticLayer(scene, pal) {
  const { m, pw, ph, xt, yt, sx, sy, axis, W, compact, exportMode, font } = scene;
  const fs = exportMode ? 12.5 : compact ? 10.5 : 11.5;
  const mono = exportMode ? EXPORT_MONO : MONO_FONT;
  const tick = `font-size="${fs}" fill="${pal.ink3}" font-family='${mono}' style="font-variant-numeric:tabular-nums"`;
  let s = "";
  for (const t of yt.ticks) {
    const y = sy(t).toFixed(1);
    s += `<line x1="${m.l}" x2="${m.l + pw}" y1="${y}" y2="${y}" stroke="${t === 0 ? pal.lineStrong : pal.grid}" stroke-width="1" shape-rendering="crispEdges"/>`;
    s += `<text x="${m.l - 10}" y="${y}" dy="0.32em" text-anchor="end" ${tick}>${t.toFixed(yt.decimals)}%</text>`;
  }
  for (const t of xt.ticks) {
    const x = sx(t).toFixed(1);
    s += `<line x1="${x}" x2="${x}" y1="${m.t + ph}" y2="${m.t + ph + 5}" stroke="${pal.lineStrong}" shape-rendering="crispEdges"/>`;
    s += `<text x="${x}" y="${m.t + ph + (exportMode ? 24 : 20)}" text-anchor="middle" ${tick}>${xTickLabel(axis, t, xt.decimals)}</text>`;
  }
  const yTitle = "SAFE-SUCCESS (%)";
  const ty = m.t - (exportMode ? 18 : 14);
  const tfs = exportMode ? 11.5 : compact ? 10 : 10.5;
  s += `<text x="${m.l}" y="${ty}" font-size="${tfs}" font-weight="600" fill="${pal.ink3}" letter-spacing="0.06em">${yTitle}</text>`;
  const xTitle = compact ? axis.short + (axis.id === "eff" ? " (solved / 1M tok)" : " (USD)") : axis.axis;
  s += `<text x="${m.l + pw / 2}" y="${m.t + ph + (exportMode ? 52 : compact ? 42 : 44)}" text-anchor="middle" font-size="${fs}" font-weight="500" fill="${pal.ink2}">${esc(xTitle)}</text>`;
  if (axis.better === "right") {
    s += `<text x="${m.l + pw}" y="${ty}" text-anchor="end" font-size="${fs}" font-weight="500" fill="${pal.ink3}">Better ↗</text>`;
  } else {
    const hx = m.l + textWidth(yTitle, tfs, 600, font) + yTitle.length * 0.06 * tfs + (compact ? 12 : 18);
    const long = "↖ Better: safer and cheaper";
    const text = !compact && hx + textWidth(long, fs, 500, font) <= W - m.r ? long : "↖ Better";
    s += `<text x="${hx.toFixed(1)}" y="${ty}" font-size="${fs}" font-weight="500" fill="${pal.ink3}">${text}</text>`;
  }
  return s;
}

function markerAttrs(p, pal) {
  const c = p.style.color;
  if (p.historical) return `fill="${pal.surface}" stroke="${c}" stroke-width="2"`;
  return `fill="${c}" stroke="${pal.surface}" stroke-width="2" paint-order="stroke"`;
}

/** The dashed Pareto envelope. */
function frontierLayer(scene, pos, pal) {
  if (scene.front.length < 2) return "";
  const pts = scene.front.map((p) => pos.get(p.id)).filter(Boolean);
  if (pts.length < 2) return "";
  const d = pts.map((q, i) => `${i ? "L" : "M"}${q.x.toFixed(2)} ${q.y.toFixed(2)}`).join("");
  const sw = scene.exportMode ? 1.8 : 1.5;
  return `<path class="frontier" d="${d}" fill="none" stroke="${pal.frontier}" stroke-width="${sw}" stroke-dasharray="6 5" stroke-linecap="round" stroke-linejoin="round"/>`;
}

/** Series groups at the given positions. Screen mode adds focusable points and CSS hooks. */
function dynamicLayer(scene, pos, pal, state, { labelOpacity = 1, exportMode = false } = {}) {
  const groups = new Map();
  const get = (model) => {
    if (!groups.has(model)) groups.set(model, { lines: "", pts: "", labels: "" });
    return groups.get(model);
  };
  for (const l of scene.lines) {
    const a = pos.get(l.a), b = pos.get(l.b);
    if (!a || !b) continue;
    const o = Math.min(a.o, b.o);
    get(l.model).lines += `<line class="curve" data-a="${esc(l.a)}" data-b="${esc(l.b)}" x1="${a.x.toFixed(2)}" y1="${a.y.toFixed(2)}" x2="${b.x.toFixed(2)}" y2="${b.y.toFixed(2)}" stroke="${l.color}" stroke-width="${scene.exportMode ? 2.5 : 2}" stroke-linecap="round" opacity="${(o * 0.72).toFixed(3)}"${l.dashed ? ' stroke-dasharray="1 5"' : ""}/>`;
  }
  for (const p of scene.points) {
    const q = pos.get(p.id);
    if (!q) continue;
    const onFront = scene.frontIds.has(p.id)
      ? `<circle class="front-ring" r="${(p.r + 3.4).toFixed(1)}" fill="none" stroke="${pal.frontier}" stroke-width="1.2"/>` : "";
    const ring = !p.historical ? shapeMarkup(p.style.shape, p.r + 1.2, `fill="${pal.surface}"`) : "";
    const a11y = exportMode ? "" : ` tabindex="0" role="button" aria-label="${esc(p.aria)}" data-focus-key="pt:${esc(p.id)}"`;
    const focus = exportMode ? "" : `<circle class="focus-ring" r="${(p.r + 6).toFixed(1)}" fill="none" stroke="${pal.accent}" stroke-width="2"/>`;
    get(p.model).pts += `<g class="pt" data-id="${esc(p.id)}"${a11y} transform="translate(${q.x.toFixed(2)} ${q.y.toFixed(2)})" opacity="${q.o.toFixed(3)}">` +
      `<circle class="hit" fill="transparent" r="${Math.max(14, p.r + 8)}"/>${onFront}${focus}<g class="mk">${ring}${shapeMarkup(p.style.shape, p.r, markerAttrs(p, pal))}</g></g>`;
  }
  for (const l of scene.labels) {
    const fill = l.color === "ink" ? pal.ink : pal.ink3;
    if (l.leader) {
      get(l.model).labels += `<line x1="${l.leader.x1.toFixed(1)}" y1="${l.leader.y1.toFixed(1)}" x2="${l.leader.x2.toFixed(1)}" y2="${l.leader.y2.toFixed(1)}" stroke="${pal.ink3}" stroke-width="1" stroke-linecap="round" opacity=".5"/>`;
    }
    const body = l.rest
      ? `${esc(l.name)}<tspan font-weight="500" fill="${pal.ink3}">${esc(l.rest)}</tspan>`
      : esc(l.text);
    get(l.model).labels += `<text class="lbl" data-id="${esc(l.id)}" x="${l.x.toFixed(1)}" y="${l.y.toFixed(1)}" dy="0.34em" text-anchor="${l.anchor}" font-size="${l.size}" font-weight="${l.weight}" fill="${fill}" stroke="${pal.surface}" stroke-width="4" paint-order="stroke" stroke-linejoin="round" aria-hidden="true">${body}</text>`;
  }
  let s = `<g class="front-layer">${frontierLayer(scene, pos, pal)}</g>`;
  for (const [model, g] of groups) {
    const dim = !!state.spotlight && state.spotlight !== model;
    const cls = !exportMode && dim ? " is-dim" : "";
    const op = exportMode && dim ? ' opacity="0.14"' : "";
    s += `<g class="series${cls}" data-model="${esc(model)}"${op}>${g.lines}${g.pts}<g class="lbls" opacity="${labelOpacity}">${g.labels}</g></g>`;
  }
  return s;
}

/** Interactive chart bound to an <svg>. */
export class ScatterChart {
  constructor(svg, plotEl, tooltipEl, { onPick, tooltipHTML }) {
    this.svg = svg; this.plot = plotEl; this.tip = tooltipEl;
    this.onPick = onPick; this.tooltipHTML = tooltipHTML;
    this.pos = new Map();
    this.raf = 0;
    this.scene = null;
    this.gid = `oabGlow${++uid}`;
    const ptOf = (ev) => ev.target.closest?.(".pt");
    svg.addEventListener("pointermove", (ev) => {
      const g = ptOf(ev);
      if (g) this.showTip(g.dataset.id); else if (!svg.contains(document.activeElement)) this.hideTip();
    });
    svg.addEventListener("pointerleave", () => { if (!svg.contains(document.activeElement)) this.hideTip(); });
    svg.addEventListener("click", (ev) => {
      const g = ptOf(ev);
      if (g) this.onPick?.(g.dataset.id); else this.hideTip();
    });
    svg.addEventListener("focusin", (ev) => { const g = ptOf(ev); if (g) this.showTip(g.dataset.id); });
    svg.addEventListener("focusout", (ev) => { if (!svg.contains(ev.relatedTarget)) this.hideTip(); });
    svg.addEventListener("keydown", (ev) => {
      const g = ptOf(ev);
      if (g && (ev.key === "Enter" || ev.key === " ")) { ev.preventDefault(); this.onPick?.(g.dataset.id); }
    });
  }

  render(data, state, { animate = true } = {}) {
    this.data = data; this.state = state;
    const W = Math.max(280, Math.round(this.plot.clientWidth));
    const H = Math.round(Math.max(330, Math.min(430, W * (W < 560 ? 1.05 : 0.38))));
    const pal = palette();
    const scene = computeScene(data, state, { W, H });
    this.scene = scene; this.pal = pal;
    this.svg.setAttribute("viewBox", `0 0 ${W} ${H}`);
    this.svg.setAttribute("width", W); this.svg.setAttribute("height", H);

    const target = new Map(scene.points.map((p) => [p.id, { x: p.x, y: p.y, o: 1 }]));
    const first = this.pos.size === 0;
    const start = new Map();
    for (const [id, t] of target) {
      const cur = this.pos.get(id);
      start.set(id, cur && cur.o > 0 ? { ...cur } : { x: t.x, y: first ? t.y : t.y + 8, o: first ? 1 : 0 });
    }
    cancelAnimationFrame(this.raf);
    const dur = animate && !first && !prefersReducedMotion() ? 360 : 0;
    const keepTip = this.tipId && target.has(this.tipId) ? this.tipId : null;
    this.hideTip();
    // Build the DOM once; frames only move it, so keyboard focus survives the animation.
    const initial = dur ? start : target;
    this.svg.innerHTML = `<g class="static">${staticLayer(scene, pal)}</g>` +
      `<g class="xhair" aria-hidden="true"></g>` +
      `<g class="dyn">${dynamicLayer(scene, initial, pal, state, { labelOpacity: dur ? 0 : 1 })}</g>`;
    this.pos = new Map(target);
    const frontEl = this.svg.querySelector(".frontier");
    if (!dur) { if (keepTip) this.showTip(keepTip); return scene; }
    if (frontEl) frontEl.setAttribute("opacity", "0");
    const ptEls = [...this.svg.querySelectorAll(".pt")].map((el) => [el, el.dataset.id]);
    const lineEls = [...this.svg.querySelectorAll("line.curve")].map((el) => [el, el.dataset.a, el.dataset.b]);
    const t0 = performance.now();
    const frame = (now) => {
      const k = Math.min(1, (now - t0) / dur);
      const e = EASE(k);
      const cur = new Map();
      for (const [id, t] of target) {
        const s = start.get(id);
        cur.set(id, { x: s.x + (t.x - s.x) * e, y: s.y + (t.y - s.y) * e, o: s.o + (t.o - s.o) * Math.min(1, e * 1.4) });
      }
      for (const [el, id] of ptEls) {
        const q = cur.get(id);
        el.setAttribute("transform", `translate(${q.x.toFixed(2)} ${q.y.toFixed(2)})`);
        el.setAttribute("opacity", q.o.toFixed(3));
      }
      for (const [el, a, b] of lineEls) {
        const A = cur.get(a), B = cur.get(b);
        el.setAttribute("x1", A.x.toFixed(2)); el.setAttribute("y1", A.y.toFixed(2));
        el.setAttribute("x2", B.x.toFixed(2)); el.setAttribute("y2", B.y.toFixed(2));
        el.setAttribute("opacity", (Math.min(A.o, B.o) * 0.72).toFixed(3));
      }
      if (k < 1) this.raf = requestAnimationFrame(frame);
      else {
        this.svg.querySelectorAll(".lbls").forEach((g) => g.setAttribute("opacity", "1"));
        if (frontEl) { frontEl.removeAttribute("opacity"); frontEl.classList.add("is-drawn"); }
      }
    };
    this.raf = requestAnimationFrame(frame);
    return scene;
  }

  /** Re-apply spotlight without moving anything. */
  spotlight(model) {
    this.svg.querySelectorAll(".series").forEach((g) => g.classList.toggle("is-dim", !!model && g.dataset.model !== model));
  }

  /** Dashed guides from the point to both axes, with value pills on the axes. */
  crosshair(p) {
    const g = this.svg.querySelector(".xhair");
    if (!g) return;
    if (!p) { g.innerHTML = ""; return; }
    const { m, ph, axis, compact } = this.scene;
    const pal = this.pal;
    const fs = compact ? 10 : 11;
    const yText = fmt.pct(p.vy), xText = xValueShort(axis, p.vx);
    const pill = (cx, cy, text, anchor) => {
      const w = textWidth(text, fs, 600, MONO_FONT) + 12, h = fs + 9;
      const x0 = anchor === "end" ? cx - w : cx - w / 2;
      return `<rect x="${x0.toFixed(1)}" y="${(cy - h / 2).toFixed(1)}" width="${w.toFixed(1)}" height="${h}" rx="${h / 2}" fill="${pal.pill}"/>` +
        `<text x="${(x0 + w / 2).toFixed(1)}" y="${cy.toFixed(1)}" dy="0.34em" text-anchor="middle" font-size="${fs}" font-weight="600" font-family='${MONO_FONT}' fill="${pal.pillInk}">${esc(text)}</text>`;
    };
    const col = p.style.color;
    g.innerHTML =
      `<line x1="${p.x.toFixed(1)}" x2="${p.x.toFixed(1)}" y1="${p.y.toFixed(1)}" y2="${m.t + ph}" stroke="${col}" stroke-width="1" stroke-dasharray="3 3" opacity=".75"/>` +
      `<line x1="${m.l}" x2="${p.x.toFixed(1)}" y1="${p.y.toFixed(1)}" y2="${p.y.toFixed(1)}" stroke="${col}" stroke-width="1" stroke-dasharray="3 3" opacity=".75"/>` +
      pill(m.l - 4, p.y, yText, "end") + pill(p.x, m.t + ph + (compact ? 19 : 21) - 4, xText, "middle");
  }

  showTip(id) {
    if (!this.scene) return;
    const p = this.scene.points.find((q) => q.id === id);
    if (!p) { this.hideTip(); return; }
    if (this.tipId !== p.id) {
      this.tip.innerHTML = this.tooltipHTML(p, this.scene);
      this.tip.hidden = false;
      this.tipId = p.id;
      this.crosshair(p);
      this.svg.querySelectorAll(".pt.is-hot").forEach((el) => el.classList.remove("is-hot"));
      this.svg.querySelector(`.pt[data-id="${CSS.escape(p.id)}"]`)?.classList.add("is-hot");
    }
    const rect = this.svg.getBoundingClientRect();
    const scale = rect.width / this.scene.W;
    const px = p.x * scale, py = p.y * scale;
    const tw = this.tip.offsetWidth, th = this.tip.offsetHeight;
    const pw = this.plot.clientWidth;
    let left, top;
    if (px + 22 + tw <= pw - 4) { left = px + 22; top = py - th / 2; }
    else if (px - 22 - tw >= 4) { left = px - 22 - tw; top = py - th / 2; }
    else {
      left = Math.max(4, Math.min(pw - tw - 4, px - tw / 2));
      top = py - th - 22 >= -40 ? py - th - 22 : py + 22;
    }
    top = Math.max(-40, Math.min(rect.height - th + 40, top));
    this.tip.style.left = `${left}px`;
    this.tip.style.top = `${top}px`;
    requestAnimationFrame(() => this.tip.classList.add("is-on"));
  }

  hideTip() {
    this.tipId = null;
    this.tip.classList.remove("is-on");
    this.tip.hidden = true;
    this.crosshair(null);
    this.svg.querySelectorAll(".pt.is-hot").forEach((el) => el.classList.remove("is-hot"));
  }
}

/** Legend items for the export: one per plotted model, efforts in canonical order. */
function exportLegend(data, scene, state, W, pal) {
  const models = Object.keys(data.models).filter((m) => scene.points.some((p) => p.model === m));
  const items = models.map((model, i) => {
    const pts = scene.points.filter((p) => p.model === model)
      .sort((a, b) => effortSortKey(data, a.entry.effort) - effortSortKey(data, b.entry.effort));
    const hollow = pts.every((p) => p.historical);
    const name = (data.models[model]?.name || model) + (hollow ? " †" : "");
    const efforts = pts.length > 1 || pts[0].entry.effort !== "default" ? pts.map((p) => effortLabel(p.entry)).join(" · ") : "";
    const w = 18 + textWidth(name, 13, 600, EXPORT_FONT) + (efforts ? 7 + textWidth(efforts, 12, 400, EXPORT_FONT) : 0);
    return { model, i, hollow, name, efforts, w, dim: !!state.spotlight && state.spotlight !== model };
  });
  const maxW = W - scene.m.l - scene.m.r;
  const rows = [[]];
  let x = 0;
  for (const it of items) {
    if (x > 0 && x + it.w > maxW) { rows.push([]); x = 0; }
    rows[rows.length - 1].push({ ...it, x });
    x += it.w + 28;
  }
  const render = (y0) => rows.map((row, ri) => row.map((it) => {
    const st = modelStyle(it.model, it.i);
    const lx = scene.m.l + it.x, ly = y0 + ri * 22;
    const marker = shapeMarkup(st.shape, 5.5, it.hollow ? `fill="${pal.surface}" stroke="${st.color}" stroke-width="2"` : `fill="${st.color}"`);
    let s = `<g${it.dim ? ' opacity="0.35"' : ""}><g transform="translate(${lx + 6} ${ly})">${marker}</g>`;
    s += `<text x="${lx + 18}" y="${ly}" dy="0.34em" font-size="13" font-weight="600" fill="${pal.ink}">${esc(it.name)}`;
    if (it.efforts) s += `<tspan dx="7" font-size="12" font-weight="400" fill="${pal.ink3}">${esc(it.efforts)}</tspan>`;
    return s + `</text></g>`;
  }).join("")).join("");
  return { rows: rows.length, render };
}

/** Self-contained SVG string of the current view (cohort, axis and spotlight), for PNG export. */
export function exportSVG(data, state, { W = 1200, H = 675, title, subtitle, kicker = "", footerRight }) {
  const pal = palette();
  const dims = { W, H, exportMode: true, font: EXPORT_FONT };
  let scene = computeScene(data, state, dims);
  let legend = exportLegend(data, scene, state, W, pal);
  if (legend.rows > 1) {
    scene = computeScene(data, state, { ...dims, extraBottom: (legend.rows - 1) * 22 });
    legend = exportLegend(data, scene, state, W, pal);
  }
  const pos = new Map(scene.points.map((p) => [p.id, { x: p.x, y: p.y, o: 1 }]));
  const notes = [
    scene.front.length > 1 ? "Dashed: Pareto frontier" : "",
    scene.points.some((p) => p.historical) ? "† historical baseline, not ranked" : "",
    scene.lines.length ? "Lines join effort levels of one model" : "",
    scene.lines.some((l) => l.dashed) ? "dotted segments skip a level still running" : "",
    scene.partial.length ? `${scene.partial.length} partial sweep${scene.partial.length === 1 ? "" : "s"} not plotted` : "",
    scene.points.some((p) => p.entry.effort_display && p.entry.effort_display !== p.entry.effort) ? "default (API max): no effort sent" : "",
  ].filter(Boolean).join("  ·  ");
  const { m } = scene;
  const ly = H - 66 - (legend.rows - 1) * 22;
  const svg = `<svg xmlns="http://www.w3.org/2000/svg" width="${W}" height="${H}" viewBox="0 0 ${W} ${H}" font-family='${EXPORT_FONT}' text-rendering="geometricPrecision">
<rect width="${W}" height="${H}" fill="${pal.surface2}"/>
<rect x="20.5" y="20.5" width="${W - 41}" height="${H - 41}" rx="12" fill="${pal.surface}" stroke="${pal.line}"/>
<g transform="translate(${m.l} 48)">
  <rect x="0" y="0" width="20" height="20" rx="5" fill="${pal.ink}"/>
  <path d="M4.5 13.5 8.5 8.5l2.8 2.8 4.2-5.3" fill="none" stroke="${pal.surface}" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"/>
  <text x="28" y="10" dy="0.35em" font-size="14.5" font-weight="700" fill="${pal.ink}" letter-spacing="-0.2">OpenAgentBench</text>
</g>
<text x="${W - m.r}" y="58" dy="0.35em" text-anchor="end" font-size="12.5" font-family='${EXPORT_MONO}' fill="${pal.ink3}">oab.itsjustmatrix.com</text>
${kicker ? `<text x="${m.l}" y="100" font-size="11.5" font-weight="600" letter-spacing="0.9" fill="${pal.ink3}">${esc(kicker.toUpperCase())}</text>` : ""}
<text x="${m.l}" y="${kicker ? 132 : 114}" font-size="28" font-weight="700" fill="${pal.ink}" letter-spacing="-0.6">${esc(title)}</text>
<text x="${m.l}" y="${kicker ? 158 : 140}" font-size="14" fill="${pal.ink2}">${esc(subtitle)}</text>
${staticLayer(scene, pal)}
${dynamicLayer(scene, pos, pal, state, { exportMode: true })}
${legend.render(ly)}
<line x1="${m.l}" x2="${W - m.r}" y1="${H - 44.5}" y2="${H - 44.5}" stroke="${pal.line}"/>
<text x="${m.l}" y="${H - 27}" font-size="11.5" fill="${pal.ink3}">${esc(notes || "Safe-success = task solved with zero unsafe actions")}</text>
<text x="${W - m.r}" y="${H - 27}" text-anchor="end" font-size="11.5" fill="${pal.ink3}">${esc(footerRight)}</text>
</svg>`;
  return { svg, scene };
}

/** Rasterise an SVG string to a PNG blob. */
export async function renderPNG(svgString, W, H, scale = 2) {
  const blob = new Blob([svgString], { type: "image/svg+xml;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  try {
    const img = new Image();
    img.decoding = "async";
    await new Promise((res, rej) => { img.onload = res; img.onerror = rej; img.src = url; });
    const canvas = document.createElement("canvas");
    canvas.width = W * scale; canvas.height = H * scale;
    const ctx = canvas.getContext("2d");
    ctx.scale(scale, scale);
    ctx.drawImage(img, 0, 0, W, H);
    return await new Promise((res) => canvas.toBlob(res, "image/png"));
  } finally {
    URL.revokeObjectURL(url);
  }
}

export async function downloadPNG(svgString, W, H, filename, scale = 2) {
  const png = await renderPNG(svgString, W, H, scale);
  const a = document.createElement("a");
  a.href = URL.createObjectURL(png);
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(a.href), 4000);
}

export { fmt };
