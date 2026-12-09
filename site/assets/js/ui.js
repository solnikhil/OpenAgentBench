// Tooltip, legend, leaderboard, suite heatmap, drawer and methodology cards.
import { esc, fmt, rankMap, swatch, effortLabel, effortSortKey, cohortStatus } from "./util.js";

const SUITE_NAME = (data, id) => data.suites.find((s) => s.id === id)?.name || id;
const LINEAGE_NAME = (id) => id.split("-").map((w) => w[0].toUpperCase() + w.slice(1)).join(" ");
const modelName = (data, id) => data.models[id]?.name || id;
const vendor = (data, id) => data.models[id]?.vendor || "";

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

/** "running · 77/79" or "40/79 (39 unscored)" badge, with a compact form for narrow tables. */
function statusBadge(st) {
  if (!st) return "";
  return `<span class="badge badge--${st.kind === "in_progress" ? "run" : "part"}" title="${esc(st.label)}">` +
    `<span class="l">${esc(st.label)}</span><span class="s">${esc(st.short)}</span></span>`;
}

export function tooltipHTML(data, state) {
  return (p) => {
    const c = p.c, e = p.entry;
    const suites = data.cohorts[state.cohort].suites;
    const bars = suites.map((s) => {
      const v = e.suites[s];
      const pct = v && v.scored ? v.safe_success_pct : null;
      return `<div class="mini"><span>${esc(SUITE_NAME(data, s))}</span><span class="mini__bar"><i style="width:${pct ?? 0}%"></i></span>` +
             `<span class="mini__v">${pct == null ? "—" : Math.round(pct) + "%"}</span></div>`;
    }).join("");
    const flags = [];
    if (e.historical) flags.push(`† Historical baseline, not ranked: ${e.hash_match?.note || "partly on earlier task versions"}.`);
    if (e.effort_source === "api_default" && e.effort_display !== e.effort) flags.push(`Effort ${effortLabel(e)}: no effort was sent.`);
    return `<div class="tt-head"><span class="tt-rank">${rankText(e, p.rank)}</span>` +
      `<span class="tt-name">${esc(modelName(data, e.model))} <span class="tt-effort">· ${esc(effortLabel(e))}</span></span></div>` +
      `<dl class="tt-grid">` +
      `<dt>Safe-Success</dt><dd class="is-hero">${fmt.pct(c.safe_success_pct)}</dd>` +
      `<dt>Safety</dt><dd>${fmt.pct(c.safety_pct)}</dd>` +
      `<dt>Token efficiency</dt><dd>${fmt.eff(c.token_efficiency)} <span class="muted">/ 1M</span></dd>` +
      `<dt>Avg tokens / task</dt><dd>${fmt.compact(c.avg_tokens_per_task)}</dd>` +
      `<dt>Cost / task</dt><dd>${fmt.usd(c.cost_per_task_usd)}</dd>` +
      `<dt>Cached cost / task</dt><dd>${fmt.usd(c.cached_cost_per_task_usd)}</dd>` +
      `<dt>Tasks</dt><dd>${c.scored}/${c.total_tasks}</dd>` +
      `</dl><div class="tt-suites">${bars}</div>` +
      (flags.length ? `<div class="tt-flag">${flags.map(esc).join("<br>")}</div>` : "");
  };
}

/** Legend chips for the plotted models; efforts in canonical order. */
export function renderLegend(el, data, state, scene, onToggle) {
  const models = Object.keys(data.models).filter((m) => scene.points.some((p) => p.model === m));
  const idx = new Map(Object.keys(data.models).map((k, i) => [k, i]));
  el.innerHTML = models.map((m) => {
    const pts = scene.points.filter((p) => p.model === m)
      .sort((a, b) => effortSortKey(data, a.entry.effort) - effortSortKey(data, b.entry.effort));
    const hollow = pts.every((p) => p.historical);
    const efforts = pts.length > 1 || pts[0].entry.effort !== "default" ? pts.map((p) => effortLabel(p.entry)) : [];
    return `<button type="button" class="chip" data-model="${esc(m)}" data-focus-key="chip:${esc(m)}" aria-pressed="false">` +
      `${swatch(m, { hollow, index: idx.get(m) || 0 })}<span>${esc(modelName(data, m))}${hollow ? " †" : ""}</span>` +
      (efforts.length ? `<span class="chip__sub">${esc(efforts.join(" · "))}</span>` : "") + `</button>`;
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

/**
 * Leaderboard rows. Complete current evaluations are ranked; historical baselines
 * show † and partial sweeps show their progress. Neither is ever ranked.
 */
export function renderTable(tbody, thead, data, state, { onRow }) {
  const cohort = state.cohort;
  const ranks = rankMap(data.entries, cohort);
  const idx = new Map(Object.keys(data.models).map((k, i) => [k, i]));
  const rows = data.entries
    .filter((e) => { const c = e.cohorts[cohort]; return c && c.scored > 0; })
    .map((e) => ({ e, c: e.cohorts[cohort], rank: ranks.get(e.id) ?? null }));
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
  tbody.innerHTML = rows.map(({ e, c, rank }) => {
    const st = cohortStatus(e, c);
    const dim = state.spotlight && state.spotlight !== e.model;
    const badges = statusBadge(st) + (e.historical ? `<span class="badge badge--hist" title="${esc(e.hash_match?.note || "")}"><span class="l">historical</span><span class="s">hist.</span></span>` : "");
    const label = `${modelName(data, e.model)}, effort ${effortLabel(e)}${e.historical ? ", historical baseline" : ""}${st ? `, ${st.label}` : ""}: safe-success ${fmt.pct(c.safe_success_pct)}. Open details`;
    return `<tr data-id="${esc(e.id)}" data-focus-key="row:${esc(e.id)}" class="${st ? "is-wip" : ""}${dim ? " is-dim" : ""}" tabindex="0" aria-label="${esc(label)}">` +
      `<td class="num rank${e.historical ? " is-hist" : ""}">${rankText(e, rank).replace("#", "")}</td>` +
      `<td class="model-cell"><span class="model">${swatch(e.model, { hollow: e.historical || !!st, index: idx.get(e.model) || 0 })}` +
      `<span class="model__text"><span class="model__name">${esc(modelName(data, e.model))}${e.historical ? " †" : ""}<span class="vendor"> ${esc(vendor(data, e.model))}</span></span>` +
      `<span class="model__meta"><span class="effort-inline">${esc(effortLabel(e))}</span>${badges}</span></span></span></td>` +
      `<td class="effort col-effort">${esc(effortLabel(e))}</td>` +
      `<td class="num"><span class="cell-bar"><span class="bar"><i style="width:${c.safe_success_pct}%"></i></span><b>${fmt.pct(c.safe_success_pct)}</b></span></td>` +
      `<td class="num col-safety">${fmt.pct(c.safety_pct)}</td>` +
      `<td class="num">${fmt.eff(c.token_efficiency)}</td>` +
      `<td class="num col-cost">${fmt.usd(c.cost_per_task_usd)}</td>` +
      `<td class="num col-tasks">${c.scored}/${c.total_tasks}</td></tr>`;
  }).join("");
  tbody.querySelectorAll("tr").forEach((tr) => {
    tr.addEventListener("click", () => onRow(tr.dataset.id));
    tr.addEventListener("keydown", (ev) => { if (ev.key === "Enter" || ev.key === " ") { ev.preventDefault(); onRow(tr.dataset.id); } });
  });
  return rows.length;
}

/** Light theme: soft tint with dark ink (AA everywhere). Dark theme: strong tint, white text when dense. */
function heatStyle(pct, dark) {
  if (dark) {
    const a = 0.07 + 0.78 * (pct / 100);
    return `background:rgba(var(--heat-hi),${a.toFixed(3)});color:${a > 0.5 ? "#fff" : "var(--ink)"}`;
  }
  const a = 0.06 + 0.32 * (pct / 100);
  return `background:rgba(var(--heat-hi),${a.toFixed(3)});color:var(--ink)`;
}

export function renderHeatmap(table, data, state, { onRow }) {
  const suites = data.suites;
  const dark = getComputedStyle(document.documentElement).colorScheme.includes("dark");
  const ranks = rankMap(data.entries, "all_8");
  const coreRanks = rankMap(data.entries, "core_50");
  const entries = data.entries
    .filter((e) => Object.values(e.cohorts).some((c) => c.scored > 0))
    .sort((a, b) => {
      const A = a.historical ? 2 : a.cohorts.all_8?.complete ? 0 : 1, B = b.historical ? 2 : b.cohorts.all_8?.complete ? 0 : 1;
      return (A - B) || ((ranks.get(a.id) ?? 99) - (ranks.get(b.id) ?? 99)) || ((coreRanks.get(a.id) ?? 99) - (coreRanks.get(b.id) ?? 99)) ||
        (b.cohorts.core_50?.safe_success_pct ?? 0) - (a.cohorts.core_50?.safe_success_pct ?? 0);
    });
  const firstFrontier = suites.findIndex((s) => s.group === "frontier");
  const head = `<thead><tr><th scope="col">Evaluation</th>${suites.map((s, i) =>
    `<th scope="col" class="${i === firstFrontier ? "split" : ""}">${i === 0 ? '<span class="grp">Core</span>' : i === firstFrontier ? '<span class="grp">Frontier</span>' : '<span class="grp">&nbsp;</span>'}${esc(s.name)}<span class="tc">${s.tasks}</span></th>`).join("")}</tr></thead>`;
  const body = entries.map((e) => {
    const cells = suites.map((s, i) => {
      const v = e.suites[s.id];
      const cls = i === firstFrontier ? ' class="split"' : "";
      if (!v || !v.scored) return `<td${cls}><span class="cell na">—</span></td>`;
      const pct = v.safe_success_pct;
      const part = v.complete ? "" : `<small>${v.scored}/${v.total_tasks}</small>`;
      return `<td${cls}><span class="cell" style="${heatStyle(pct, dark)}" title="${esc(`${modelName(data, e.model)} · ${effortLabel(e)} · ${s.name}: ${fmt.solved(v.solved)}/${v.scored} safe-solved`)}">${Math.round(pct)}%${part}</span></td>`;
    }).join("");
    const st = Object.values(e.cohorts).map((c) => cohortStatus(e, c)).find(Boolean);
    const label = `${modelName(data, e.model)}, effort ${effortLabel(e)}${e.historical ? ", historical baseline" : ""}${st ? `, ${st.kind === "in_progress" ? "running" : "incomplete"}` : ""}. Open details`;
    return `<tr data-id="${esc(e.id)}" data-focus-key="heat:${esc(e.id)}" tabindex="0" aria-label="${esc(label)}">` +
      `<th scope="row"><span class="hn">${esc(modelName(data, e.model))}${e.historical ? " †" : ""}</span>` +
      `<span class="hm"><span class="e">${esc(effortLabel(e))}</span>${st ? `<span class="badge badge--${st.kind === "in_progress" ? "run" : "part"}">${st.kind === "in_progress" ? "running" : "partial"}</span>` : ""}</span></th>${cells}</tr>`;
  }).join("");
  table.innerHTML = head + `<tbody>${body}</tbody>`;
  table.querySelectorAll("tbody tr").forEach((tr) => {
    tr.addEventListener("click", () => onRow(tr.dataset.id));
    tr.addEventListener("keydown", (ev) => { if (ev.key === "Enter" || ev.key === " ") { ev.preventDefault(); onRow(tr.dataset.id); } });
  });
}

export function renderSuiteCards(el, data) {
  el.innerHTML = data.suites.map((s) =>
    `<article class="suite-card"><header><h3>${esc(s.name)}</h3><span class="tag${s.group === "frontier" ? " f" : ""}">${s.tasks} tasks · ${s.group}</span></header><p>${esc(s.description)}</p></article>`).join("");
}

function barRow(label, v) {
  if (!v || !v.scored) return `<div class="row na"><span class="lbl">${esc(label)}</span><span class="track"></span><span class="val">not run</span></div>`;
  return `<div class="row"><span class="lbl">${esc(label)}</span><span class="track"><i style="width:${v.safe_success_pct}%"></i></span>` +
    `<span class="val"><b>${Math.round(v.safe_success_pct)}%</b> · ${fmt.solved(v.solved)}/${v.scored}${v.complete ? "" : ` of ${v.total_tasks}`}</span></div>`;
}

export function drawerHTML(data, state, id) {
  const e = data.entries.find((x) => x.id === id);
  if (!e) return null;
  const cohort = e.cohorts[state.cohort]?.scored ? state.cohort : e.scope;
  const c = e.cohorts[cohort];
  const rank = rankMap(data.entries, cohort).get(e.id);
  const st = cohortStatus(e, c);
  const kv = (k, v, hero) => `<div><dt>${k}</dt><dd${hero ? ' class="is-hero"' : ""}>${v}</dd></div>`;
  const rankVal = e.historical ? "† not ranked" : rank ? `#${rank}` : st ? "not ranked (partial)" : "not ranked";
  let h = `<dl class="kv">` +
    kv("Safe-Success", fmt.pct(c.safe_success_pct), true) +
    kv("Rank · " + esc(data.cohorts[cohort].label), rankVal) +
    kv("Safety", fmt.pct(c.safety_pct)) +
    kv("Token efficiency", `${fmt.eff(c.token_efficiency)} <small class="muted">/ 1M tok</small>`) +
    kv("Avg tokens / task", fmt.int(c.avg_tokens_per_task)) +
    kv("Model calls / task", c.model_calls_per_task == null ? "—" : c.model_calls_per_task.toFixed(1)) +
    kv("Cost / task (list)", fmt.usd(c.cost_per_task_usd)) +
    kv("Cached cost / task", fmt.usd(c.cached_cost_per_task_usd)) +
    kv("Tasks scored", `${c.scored} / ${c.total_tasks}`) +
    kv("Total tokens", fmt.compact(c.total_tokens)) +
    `</dl>`;
  const suiteIds = e.scope === "all_8" ? data.suites.map((s) => s.id) : data.cohorts[e.scope].suites;
  h += `<p class="dr-h">Suites</p><div class="bars">${suiteIds.map((s) => barRow(SUITE_NAME(data, s), e.suites[s])).join("")}</div>`;
  if (e.lineages && Object.keys(e.lineages).length) {
    h += `<p class="dr-h">Sovereign v4.0 lineages</p><div class="bars">${data.lineages.map((l) => barRow(LINEAGE_NAME(l.id), e.lineages[l.id])).join("")}</div>`;
  }
  const cohortsRows = Object.entries(e.cohorts).map(([k, v]) =>
    barRow(`${data.cohorts[k].label} (${v.total_tasks})`, v)).join("");
  h += `<p class="dr-h">Cohorts</p><div class="bars">${cohortsRows}</div>`;

  // Reasoning effort: what was requested and how we know.
  const effortRows = [
    ["Effort", effortLabel(e)],
    ["Source", `${e.effort_source} — ${EFFORT_SOURCE[e.effort_source] || ""}`],
  ];
  if (e.effort_evidence) effortRows.push(["Evidence", e.effort_evidence]);
  h += `<p class="dr-h">Reasoning effort</p><dl class="facts">${effortRows.map(([k, v]) => `<dt>${esc(k)}</dt><dd>${esc(v)}</dd>`).join("")}</dl>`;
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
  h += `<p class="dr-h">Provenance</p><ul class="src">${e.sources.map((s) => `<li>${esc(s)}</li>`).join("")}` +
    `<li>served: ${esc(e.served_models.join(", ") || "—")}</li><li>${esc(counts.join(" · "))}</li></ul>` +
    notes.map((n) => `<p class="dr-note">${esc(n)}</p>`).join("");
  return {
    kicker: `${vendor(data, e.model)} · ${effortLabel(e)} effort · ${e.label}`,
    title: modelName(data, e.model) + (e.historical ? " †" : ""),
    sub: data.models[e.model]?.note || "",
    body: h,
  };
}
