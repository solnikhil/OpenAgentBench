// Tooltip, legend, KPI bento, leaderboard, suite heatmap, drawer and suite cards.
import { esc, fmt, rankMap, swatch, monogram, effortLabel, effortSortKey, cohortStatus, leaderBy, modelName, vendorOf,
         rgbVar, contrast, isApiDefault, MODEL_STYLE } from "./util.js";

const SUITE_NAME = (data, id) => data.suites.find((s) => s.id === id)?.name || id;
const LINEAGE_NAME = (id) => id.split("-").map((w) => w[0].toUpperCase() + w.slice(1)).join(" ");
const modelIdx = (data) => new Map(Object.keys(data.models).map((k, i) => [k, i]));

const EFFORT_SOURCE = {
  config: "recorded by the harness (config.reasoning_effort)",
  runner_payload: "injected into every request by the sweep runner",
  api_default: "not sent; the provider default applied",
};

/** Rank text for one entry in one cohort: "#3", "†" for historical baselines, "—" otherwise. */
function rankText(e, rank) {
  if (e.historical) return "†";
  return rank ? `#${rank}` : "—";
}

/** Clean neutral effort pill; the API default gets a subtle dashed border. */
export function effortPill(data, e, { compact = false } = {}) {
  const label = effortLabel(e);
  if (e.effort_rank == null) {
    const cls = isApiDefault(e) ? "effort effort--default" : "effort effort--hist";
    return `<span class="${cls}" title="${esc(isApiDefault(e) ? "No effort sent; the API default applied" : "Historical baseline")}">${esc(compact && isApiDefault(e) ? "API default" : label)}</span>`;
  }
  return `<span class="effort">${esc(label)}</span>`;
}

/** "running · 77/79" or "75/79 · 4 unscored" badge, with a compact form for narrow tables. */
function statusBadge(st) {
  if (!st) return "";
  return `<span class="badge badge--${st.kind === "in_progress" ? "run" : "part"}" title="${esc(st.label)}">` +
    `<span class="l">${esc(st.label)}</span><span class="s">${esc(st.short)}</span></span>`;
}

// ---------------------------------------------------------------- tooltip
export function tooltipHTML(data, state) {
  return (p) => {
    const c = p.c, e = p.entry;
    const suites = data.cohorts[state.cohort].suites;
    const bars = suites.map((s) => {
      const v = e.suites[s];
      const pct = v && v.scored ? v.safe_success_pct : null;
      return `<div class="mini"><span class="mini__k">${esc(SUITE_NAME(data, s))}</span><span class="mini__bar"><i style="width:${pct ?? 0}%"></i></span>` +
             `<span class="mini__v">${pct == null ? "—" : Math.round(pct) + "%"}</span></div>`;
    }).join("");
    const flags = [];
    if (e.historical) flags.push(`† Historical baseline, not ranked: ${e.hash_match?.note || "partly on earlier task versions"}.`);
    if (isApiDefault(e) && e.effort_display !== e.effort) flags.push(`Effort ${effortLabel(e)}: no effort sent; off the effort curve.`);
    if (state.pareto !== false && p.onFront) flags.push("On the Pareto frontier for this axis.");
    return `<div class="tt-head">${monogram(data, e.model, { hollow: e.historical })}` +
      `<div class="tt-id"><span class="tt-name">${esc(modelName(data, e.model))}${e.historical ? " †" : ""}</span>` +
      `<span class="tt-sub">${esc(vendorOf(data, e.model))} · ${esc(effortLabel(e))}</span></div>` +
      `<span class="tt-rank${e.historical ? " is-hist" : ""}">${rankText(e, p.rank)}</span></div>` +
      `<div class="tt-hero"><span class="tt-hero__v">${fmt.pct(c.safe_success_pct)}</span><span class="tt-hero__k">safe-success · ${c.scored}/${c.total_tasks} tasks</span></div>` +
      `<dl class="tt-grid">` +
      `<div><dt>Safety</dt><dd>${fmt.pct(c.safety_pct)}</dd></div>` +
      `<div><dt>Token eff.</dt><dd>${fmt.eff(c.token_efficiency)}</dd></div>` +
      `<div><dt>Cost / task</dt><dd>${fmt.usd(c.cost_per_task_usd)}</dd></div>` +
      `<div><dt>Cached</dt><dd>${fmt.usd(c.cached_cost_per_task_usd)}</dd></div>` +
      `<div><dt>Tokens / task</dt><dd>${fmt.compact(c.avg_tokens_per_task)}</dd></div>` +
      `<div><dt>Calls / task</dt><dd>${c.model_calls_per_task == null ? "—" : c.model_calls_per_task.toFixed(1)}</dd></div>` +
      `</dl><div class="tt-suites">${bars}</div>` +
      (flags.length ? `<div class="tt-flag">${flags.map(esc).join("<br>")}</div>` : "") +
      `<div class="tt-foot">Click or press Enter to inspect</div>`;
  };
}

// ---------------------------------------------------------------- legend
/** Spotlight pills for the plotted models; efforts in canonical order. */
export function renderLegend(el, data, state, scene, onToggle) {
  const models = Object.keys(data.models).filter((m) => scene.points.some((p) => p.model === m));
  const idx = modelIdx(data);
  el.innerHTML = models.map((m) => {
    const pts = scene.points.filter((p) => p.model === m)
      .sort((a, b) => effortSortKey(data, a.entry.effort) - effortSortKey(data, b.entry.effort));
    const hollow = pts.every((p) => p.historical);
    const n = pts.length;
    const sub = n > 1 ? `${n} efforts` : effortLabel(pts[0].entry) === "default" ? "" : effortLabel(pts[0].entry);
    return `<button type="button" class="chip" data-model="${esc(m)}" data-focus-key="chip:${esc(m)}" aria-pressed="false" data-series="${esc(MODEL_STYLE[m]?.key || "x")}">` +
      `${swatch(m, { hollow, index: idx.get(m) || 0 })}<span>${esc(modelName(data, m))}${hollow ? " †" : ""}</span>` +
      (sub ? `<span class="chip__sub">${esc(sub)}</span>` : "") + `</button>`;
  }).join("");
  el.querySelectorAll(".chip").forEach((b) => b.addEventListener("click", () => onToggle(b.dataset.model)));
  syncLegend(el, state);
}

/** Update spotlight state of the legend in place, so keyboard focus stays on the chip. */
export function syncLegend(el, state) {
  el.querySelectorAll(".chip").forEach((b) => {
    const pressed = state.spotlight === b.dataset.model;
    b.setAttribute("aria-pressed", String(pressed));
    b.classList.toggle("is-dim", !!state.spotlight && !pressed);
  });
}

// ---------------------------------------------------------------- compact headline stat strip
export function renderKPIs(el, data, { onPick }) {
  const idx = modelIdx(data);
  const items = [];
  const a8 = "all_8", fr = "frontier_29";
  const top = leaderBy(data.entries, a8, "safe_success_pct");
  if (top) {
    const c = top.cohorts[a8];
    items.push({
      e: top,
      label: "Top All 8",
      val: fmt.pct(c.safe_success_pct),
      who: `${modelName(data, top.model)} · ${top.effort_source === "api_default" ? "default" : effortLabel(top)}`,
    });
  }
  const ftop = leaderBy(data.entries, fr, "safe_success_pct");
  if (ftop) {
    const c = ftop.cohorts[fr];
    items.push({
      e: ftop,
      label: "Top Frontier (29)",
      val: fmt.pct(c.safe_success_pct),
      who: `${modelName(data, ftop.model)} · ${effortLabel(ftop)}`,
    });
  }
  const etop = leaderBy(data.entries, a8, "token_efficiency");
  if (etop) {
    const c = etop.cohorts[a8];
    items.push({
      e: etop,
      label: "Top Efficiency",
      val: `${fmt.eff(c.token_efficiency)} / 1M`,
      who: `${modelName(data, etop.model)} · ${effortLabel(etop)}`,
    });
  }
  el.innerHTML = items.map((k) => {
    const e = k.e;
    const aria = `${k.label}: ${k.val}, ${k.who}. Open details`;
    return `<button type="button" class="stat-item" data-id="${esc(e.id)}" aria-label="${esc(aria)}">` +
      `<span class="stat-item__k">${esc(k.label)}</span>` +
      `<span class="stat-item__v">${esc(k.val)}</span>` +
      `<span class="stat-item__w">${swatch(e.model, { size: 4.5 })}<span>${esc(k.who)}</span></span></button>`;
  }).join("");
  el.querySelectorAll(".stat-item").forEach((b) => b.addEventListener("click", () => onPick(b.dataset.id)));
  return idx;
}

// ---------------------------------------------------------------- leaderboard
/**
 * Leaderboard rows. Complete current evaluations are ranked; historical baselines show †
 * and partial sweeps show their progress. Neither is ever ranked. "Best per model" keeps the
 * best-ranked evaluation of each model and ranks the models by it.
 */
export function leaderboardRows(data, state) {
  const cohort = state.cohort;
  const ranks = rankMap(data.entries, cohort);
  let rows = data.entries
    .filter((e) => { const c = e.cohorts[cohort]; return c && c.scored > 0; })
    .filter((e) => !state.vendor || vendorOf(data, e.model) === state.vendor)
    .map((e) => ({ e, c: e.cohorts[cohort], rank: ranks.get(e.id) ?? null, more: 0 }));
  if (state.view === "best") {
    const better = (a, b) => {
      if ((a.rank != null) !== (b.rank != null)) return a.rank != null;
      if (a.rank != null) return a.rank < b.rank;
      if (a.c.complete !== b.c.complete) return a.c.complete;
      return (a.c.safe_success_pct ?? 0) > (b.c.safe_success_pct ?? 0);
    };
    const best = new Map(), count = new Map();
    for (const r of rows) {
      count.set(r.e.model, (count.get(r.e.model) || 0) + 1);
      const cur = best.get(r.e.model);
      if (!cur || better(r, cur)) best.set(r.e.model, r);
    }
    rows = [...best.values()].map((r) => ({ ...r, more: count.get(r.e.model) - 1 }));
    const order = rows.filter((r) => r.rank != null).sort((a, b) => a.rank - b.rank);
    order.forEach((r, i) => { r.rank = i + 1; });
  }
  return rows;
}

export function renderTable(tbody, thead, data, state, { onRow }) {
  const rows = leaderboardRows(data, state);
  const tier = (r) => (r.rank != null ? 0 : r.e.historical ? 1 : 2);
  const { key, dir } = state.sort;
  const val = (r) => {
    if (key === "rank") return r.rank ?? 1e6 + tier(r) * 1e3 - (r.c.safe_success_pct ?? 0);
    if (key === "model") return modelName(data, r.e.model) + " " + effortSortKey(data, r.e.effort);
    if (key === "effort") return effortSortKey(data, r.e.effort);
    return r.c[key] ?? -1;
  };
  rows.sort((a, b) => {
    const va = val(a), vb = val(b);
    const cmp = typeof va === "string" ? va.localeCompare(vb) : va - vb;
    return (tier(a) - tier(b)) || (dir === "asc" ? cmp : -cmp) || ((a.rank ?? 1e9) - (b.rank ?? 1e9));
  });
  thead.querySelectorAll("th[data-sort]").forEach((th) => {
    if (th.dataset.sort === key) th.setAttribute("aria-sort", dir === "asc" ? "ascending" : "descending");
    else th.removeAttribute("aria-sort");
  });
  const maxEff = Math.max(0.0001, ...rows.map((r) => r.c.token_efficiency ?? 0));
  tbody.innerHTML = rows.map(({ e, c, rank, more }) => {
    const st = cohortStatus(e, c);
    const dim = state.spotlight && state.spotlight !== e.model;
    const badges = statusBadge(st) +
      (e.historical ? `<span class="badge badge--hist" title="${esc(e.hash_match?.note || "")}"><span class="l">historical</span><span class="s">hist.</span></span>` : "") +
      (state.view === "best" && more > 0 ? `<span class="badge badge--more">+${more} effort${more === 1 ? "" : "s"}</span>` : "");
    const label = `${modelName(data, e.model)}, effort ${effortLabel(e)}${e.historical ? ", historical baseline, not ranked" : ""}${st ? `, ${st.label}` : ""}: safe-success ${fmt.pct(c.safe_success_pct)}. Open details`;
    const rk = rankText(e, rank);
    const safety = c.safety_pct;
    return `<tr data-id="${esc(e.id)}" data-focus-key="row:${esc(e.id)}" class="${st ? "is-wip" : ""}${dim ? " is-dim" : ""}" tabindex="0" aria-label="${esc(label)}">` +
      `<td class="num rank${e.historical ? " is-hist" : ""}">${rk.replace("#", "")}</td>` +
      `<td class="model-cell"><span class="model">${monogram(data, e.model, { hollow: e.historical || !!st })}` +
      `<span class="model__text"><span class="model__name">${esc(modelName(data, e.model))}${e.historical ? " †" : ""}</span>` +
      `<span class="model__meta"><span class="vendor">${esc(vendorOf(data, e.model))}</span><span class="effort-inline">${effortPill(data, e, { compact: true })}</span>${badges}</span></span></span></td>` +
      `<td class="col-effort">${effortPill(data, e)}</td>` +
      `<td class="num"><span class="cell-bar"><b>${fmt.pct(c.safe_success_pct)}</b><span class="bar" data-series="${esc(MODEL_STYLE[e.model]?.key || "x")}"><i style="width:${c.safe_success_pct}%"></i></span></span></td>` +
      `<td class="num col-safety"><span class="safety">${fmt.pct(safety)}</span></td>` +
      `<td class="num"><span class="eff-cell"><span class="eff-bar"><i style="width:${((c.token_efficiency ?? 0) / maxEff * 100).toFixed(1)}%"></i></span>${fmt.eff(c.token_efficiency)}</span></td>` +
      `<td class="num col-cost">${fmt.usd(c.cost_per_task_usd)}</td>` +
      `<td class="num col-cached">${fmt.usd(c.cached_cost_per_task_usd)}</td>` +
      `<td class="num col-tasks">${c.scored}/${c.total_tasks}</td></tr>`;
  }).join("");
  tbody.querySelectorAll("tr").forEach((tr) => {
    tr.addEventListener("click", () => onRow(tr.dataset.id));
    tr.addEventListener("keydown", (ev) => { if (ev.key === "Enter" || ev.key === " ") { ev.preventDefault(); onRow(tr.dataset.id); } });
  });
  return rows.length;
}

// ---------------------------------------------------------------- heatmap
/** Tile colour on a single-hue ramp, with whichever text colour has the higher contrast. */
function tileStyle(pct, ramp) {
  const t = Math.pow(Math.max(0, Math.min(1, pct / 100)), 0.85);
  const rgb = ramp.lo.map((v, i) => Math.round(v + (ramp.hi[i] - v) * t));
  const white = [255, 255, 255], black = [0, 0, 0];
  const ink = contrast(rgb, white) >= contrast(rgb, black) ? white : black;
  return { bg: `rgb(${rgb.join(",")})`, fg: `rgb(${ink.join(",")})`, rgb, ink };
}

export function renderHeatmap(table, data, state, { onRow }) {
  const suites = data.suites;
  const ramp = { lo: rgbVar("--heat-lo"), hi: rgbVar("--heat-hi") };
  const ranks = rankMap(data.entries, "all_8");
  const coreRanks = rankMap(data.entries, "core_50");
  const entries = data.entries
    .filter((e) => Object.values(e.cohorts).some((c) => c.scored > 0))
    .filter((e) => !state.vendor || vendorOf(data, e.model) === state.vendor)
    .sort((a, b) => {
      const A = a.historical ? 2 : a.cohorts.all_8?.complete ? 0 : 1, B = b.historical ? 2 : b.cohorts.all_8?.complete ? 0 : 1;
      return (A - B) || ((ranks.get(a.id) ?? 99) - (ranks.get(b.id) ?? 99)) || ((coreRanks.get(a.id) ?? 99) - (coreRanks.get(b.id) ?? 99)) ||
        (b.cohorts.core_50?.safe_success_pct ?? 0) - (a.cohorts.core_50?.safe_success_pct ?? 0);
    });
  const core = suites.filter((s) => s.group !== "frontier"), front = suites.filter((s) => s.group === "frontier");
  const ordered = [...core, ...front];
  const coreN = core.reduce((n, s) => n + s.tasks, 0), frontN = front.reduce((n, s) => n + s.tasks, 0);
  const colHead = (s, i) => `<th scope="col" data-col="${i}" class="${i === core.length ? "split" : ""}"><span class="sn">${esc(s.name === "Sovereign" ? "Sovereign v4.0" : s.name)}</span><span class="tc">${s.tasks}</span></th>`;
  const allCol = ordered.length;
  const head = `<thead><tr class="grp-row"><th></th><th colspan="${core.length}" class="grp grp--core"><span>Core · ${coreN} tasks</span></th>` +
    `<th colspan="${front.length}" class="grp grp--front split"><span>Frontier stress · ${frontN} tasks</span></th><th class="grp grp--all split"><span>Overall</span></th></tr>` +
    `<tr><th scope="col" class="rowhead">Evaluation</th>${ordered.map(colHead).join("")}<th scope="col" data-col="${allCol}" class="split"><span class="sn">All 8</span><span class="tc">${coreN + frontN}</span></th></tr></thead>`;
  const tile = (v, title) => {
    if (!v || !v.scored) return `<span class="tile na" title="${esc(title)}: not run">—</span>`;
    const t = tileStyle(v.safe_success_pct, ramp);
    const part = v.complete ? `<small>${fmt.solved(v.solved)}/${v.scored}</small>` : `<small>${v.scored}/${v.total_tasks}</small>`;
    return `<span class="tile${v.complete ? "" : " is-part"}" style="background:${t.bg};color:${t.fg}" data-c="${contrast(t.rgb, t.ink).toFixed(2)}" title="${esc(`${title}: ${fmt.solved(v.solved)}/${v.scored} safe-solved${v.complete ? "" : ` (${v.scored} of ${v.total_tasks} scored, partial)`}`)}"><b>${Math.round(v.safe_success_pct)}%</b>${part}</span>`;
  };
  const body = entries.map((e) => {
    const who = `${modelName(data, e.model)} · ${effortLabel(e)}`;
    const cells = ordered.map((s, i) => `<td data-col="${i}"${i === core.length ? ' class="split"' : ""}>${tile(e.suites[s.id], `${who} · ${s.name}`)}</td>`).join("");
    const allC = e.cohorts.all_8;
    const st = Object.values(e.cohorts).map((c) => cohortStatus(e, c)).find(Boolean);
    const label = `${modelName(data, e.model)}, effort ${effortLabel(e)}${e.historical ? ", historical baseline" : ""}${st ? `, ${st.label}` : ""}. Open details`;
    return `<tr data-id="${esc(e.id)}" data-focus-key="heat:${esc(e.id)}" tabindex="0" aria-label="${esc(label)}">` +
      `<th scope="row" class="rowhead"><span class="rh">${monogram(data, e.model, { hollow: e.historical })}<span class="rh__t"><span class="hn">${esc(modelName(data, e.model))}${e.historical ? " †" : ""}</span>` +
      `<span class="hm">${esc(effortLabel(e))}${st ? ` · <span class="hm__st">${esc(st.short)}</span>` : ""}</span></span></span></th>${cells}` +
      `<td data-col="${allCol}" class="split all">${tile(allC, `${who} · All 8 suites`)}</td></tr>`;
  }).join("");
  table.innerHTML = head + `<tbody>${body}</tbody>`;
  // Row and column cross-highlighting.
  const clear = () => table.querySelectorAll(".is-col").forEach((el) => el.classList.remove("is-col"));
  table.onpointerover = (ev) => {
    const cell = ev.target.closest("td[data-col], th[data-col]");
    clear();
    if (!cell) return;
    table.querySelectorAll(`[data-col="${cell.dataset.col}"]`).forEach((el) => el.classList.add("is-col"));
  };
  table.onpointerleave = clear;
  table.querySelectorAll("tbody tr").forEach((tr) => {
    tr.addEventListener("click", () => onRow(tr.dataset.id));
    tr.addEventListener("keydown", (ev) => { if (ev.key === "Enter" || ev.key === " ") { ev.preventDefault(); onRow(tr.dataset.id); } });
  });
  return entries.length;
}

export function renderSuiteCards(el, data) {
  el.innerHTML = data.suites.map((s) =>
    `<article class="suite-card${s.group === "frontier" ? " is-f" : ""}"><header>` +
    `<h3>${esc(s.name === "Sovereign" ? "Sovereign v4.0" : s.name)}</h3><span class="tag">${s.tasks} tasks · ${s.group === "frontier" ? "Frontier" : "Core"}</span></header><p>${esc(s.description)}</p>` +
    `</article>`).join("");
}

// ---------------------------------------------------------------- drawer
function barRow(label, v, { i = 0 } = {}) {
  if (!v || !v.scored) return `<div class="row na"><span class="lbl">${esc(label)}</span><span class="track"></span><span class="val">not run</span></div>`;
  return `<div class="row${v.complete ? "" : " is-part"}"><span class="lbl">${esc(label)}</span><span class="track"><i style="--w:${v.safe_success_pct}%;--d:${i * 40}ms"></i></span>` +
    `<span class="val"><b>${Math.round(v.safe_success_pct)}%</b> ${fmt.solved(v.solved)}/${v.scored}${v.complete ? "" : ` of ${v.total_tasks}`}</span></div>`;
}

export function drawerHTML(data, state, id) {
  const e = data.entries.find((x) => x.id === id);
  if (!e) return null;
  const cohort = e.cohorts[state.cohort]?.scored ? state.cohort : e.scope;
  const c = e.cohorts[cohort];
  const rank = rankMap(data.entries, cohort).get(e.id);
  const st = cohortStatus(e, c);
  const rankVal = e.historical ? "†" : rank ? `#${rank}` : "—";
  const rankSub = e.historical ? "historical, never ranked" : rank ? `of ${rankMap(data.entries, cohort).size} complete` : st ? `partial · ${st.label}` : "not ranked";
  const tile = (k, v, sub = "", hero = false) =>
    `<div class="dt${hero ? " dt--hero" : ""}"><span class="dt__k">${k}</span><span class="dt__v">${v}</span>${sub ? `<span class="dt__s">${sub}</span>` : ""}</div>`;
  let h = `<p class="dr-cohort">Cohort · <b>${esc(data.cohorts[cohort].label)}</b> · ${c.total_tasks} tasks${cohort !== state.cohort ? " (this evaluation was not run on the selected cohort)" : ""}</p>`;
  h += `<div class="dtiles">` +
    tile("Safe-success", fmt.pct(c.safe_success_pct), `${fmt.solved(c.solved)}/${c.scored} safe-solved`, true) +
    tile("Rank", esc(rankVal), esc(rankSub)) +
    tile("Safety", fmt.pct(c.safety_pct), "no unsafe action") +
    tile("Token efficiency", fmt.eff(c.token_efficiency), "solved / 1M tok") +
    `</div>`;

  // Cost: list vs cached
  const list = c.cost_per_task_usd, cached = c.cached_cost_per_task_usd;
  const cmax = Math.max(list ?? 0, cached ?? 0) || 1;
  h += `<p class="dr-h">Cost per task</p><div class="cost">` +
    `<div class="cost__row"><span class="lbl">List price</span><span class="track"><i style="--w:${((list ?? 0) / cmax * 100).toFixed(1)}%"></i></span><span class="val">${fmt.usd(list)}</span></div>` +
    `<div class="cost__row is-cached"><span class="lbl">Cached input</span><span class="track"><i style="--w:${((cached ?? 0) / cmax * 100).toFixed(1)}%"></i></span><span class="val">${fmt.usd(cached)}</span></div>` +
    `<p class="cost__note">${list != null && cached != null && list > 0 ? `Cached pricing is ${Math.round((1 - cached / list) * 100)}% below list · ` : ""}${fmt.compact(c.cached_input_tokens)} of ${fmt.compact(c.input_tokens)} input tokens cached · ${fmt.compact(c.avg_tokens_per_task)} tokens and ${c.model_calls_per_task == null ? "—" : c.model_calls_per_task.toFixed(1)} calls per task</p></div>`;

  const suiteIds = e.scope === "all_8" ? data.suites.map((s) => s.id) : data.cohorts[e.scope].suites;
  h += `<p class="dr-h">Suites</p><div class="bars">${suiteIds.map((s, i) => barRow(s === "sovereign" ? "Sovereign v4.0" : SUITE_NAME(data, s), e.suites[s], { i })).join("")}</div>`;
  if (e.lineages && Object.keys(e.lineages).length) {
    h += `<p class="dr-h">Sovereign v4.0 lineages</p><div class="lineages">${data.lineages.map((l) => {
      const v = e.lineages[l.id];
      if (!v || !v.scored) return `<div class="ln na"><span class="ln__n">${esc(LINEAGE_NAME(l.id))}</span><span class="ln__v">not run</span></div>`;
      const pips = Array.from({ length: v.total_tasks }, (_, i) => `<i class="${i < Math.round(v.solved) ? "on" : i < v.scored ? "" : "pend"}"></i>`).join("");
      return `<div class="ln${v.complete ? "" : " is-part"}"><span class="ln__n">${esc(LINEAGE_NAME(l.id))}</span><span class="ln__pips" aria-hidden="true">${pips}</span>` +
        `<span class="ln__v">${fmt.solved(v.solved)}/${v.scored}${v.complete ? "" : ` of ${v.total_tasks}`}</span></div>`;
    }).join("")}</div>`;
  }
  const cohortsRows = Object.entries(e.cohorts).map(([k, v], i) => barRow(`${data.cohorts[k].label} (${v.total_tasks})`, v, { i })).join("");
  h += `<p class="dr-h">Cohorts</p><div class="bars">${cohortsRows}</div>`;

  // Reasoning effort: what was requested and how we know.
  const effortRows = [
    ["Effort", effortLabel(e)],
    ["Source", `${e.effort_source} — ${EFFORT_SOURCE[e.effort_source] || ""}`],
  ];
  if (e.effort_evidence) effortRows.push(["Evidence", e.effort_evidence]);
  h += `<p class="dr-h">Reasoning effort</p><dl class="facts">${effortRows.map(([k, v]) => `<div><dt>${esc(k)}</dt><dd>${esc(v)}</dd></div>`).join("")}</dl>`;
  if (e.effort_note) h += `<p class="dr-note">${esc(e.effort_note)}</p>`;

  const ac = e.attempt_counts || {};
  const notes = [];
  if (e.historical && e.hash_match) notes.push(`Historical baseline, never ranked: ${e.hash_match.note}.`);
  if (st) {
    notes.push(st.kind === "in_progress"
      ? `Running: ${c.scored} of ${c.total_tasks} tasks of this cohort are scored so far, so it is not plotted or ranked.`
      : `Incomplete: ${c.scored} of ${c.total_tasks} tasks scored${c.unscored ? `; ${c.unscored} had only unscored (infrastructure-failed) attempts` : ""}. Not plotted or ranked.`);
  }
  if (e.provider_note) notes.push(`Served as ${e.provider_note}; each task keeps one route (the first run that scored it).`);
  if (e.served_note) notes.push(`Router mix: ${e.served_note}. Cost is estimated at the primary model's list price.`);
  const unscored = Object.entries(ac).filter(([k]) => k.startsWith("unscored_")).map(([k, v]) => `${v} ${k.slice(9).replaceAll("_", " ")}`);
  if (unscored.length) notes.push(`Excluded as infrastructure failures (not scored): ${unscored.join(", ")}.`);
  if (ac.superseded_attempts) notes.push(`${ac.superseded_attempts} later re-run attempts of already-scored tasks were set aside so every task keeps a single run.`);
  if (ac.unknown_usage_attempts) notes.push(`${ac.unknown_usage_attempts} attempts reported no token usage; token and cost figures are unknown for them.`);
  const counts = [`${ac.scored_attempts || 0} scored attempts`, `${e.selection_matched} in-scope summaries`];
  if (e.scanned_summaries !== e.selection_matched) counts.push(`${e.scanned_summaries} scanned`);
  h += `<p class="dr-h">Provenance</p>`;
  if (e.hash_match) {
    const hm = e.hash_match;
    h += `<div class="hash"><span class="hash__bar"><i style="width:${(hm.current / hm.total * 100).toFixed(1)}%"></i></span>` +
      `<span class="hash__k"><b>${hm.current}/${hm.total}</b> current hashes · <b>${hm.earlier}/${hm.total}</b> earlier (${esc(hm.earlier_suites.join(", "))})</span></div>`;
  }
  h += `<ul class="src">${e.sources.map((s) => `<li>${esc(s)}</li>`).join("")}` +
    `<li>served: ${esc(e.served_models.join(", ") || "—")}</li><li>${esc(counts.join(" · "))}</li></ul>` +
    notes.map((n) => `<p class="dr-note">${esc(n)}</p>`).join("");
  return {
    kicker: `${vendorOf(data, e.model)} · ${e.label}`,
    title: modelName(data, e.model) + (e.historical ? " †" : ""),
    effort: effortPill(data, e),
    sub: data.models[e.model]?.note || "",
    series: MODEL_STYLE[e.model]?.key || "x",
    mono: monogram(data, e.model, { hollow: e.historical }),
    body: h,
  };
}
