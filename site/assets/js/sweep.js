(() => {
  const {models, suites, total} = window.SWEEP;
  const $ = id => document.getElementById(id);
  const names = {v6:"V6",v7:"V7",v8:"V8",mesa:"Mesa",gauntlet:"Gauntlet",pivot:"Pivot",sovereign:"Sovereign",crucible:"Crucible",abyss:"Abyss"};
  const pct = v => v == null ? "—" : v.toFixed(1) + "%";
  const live = models.filter(m => m.provisional);
  $("sweepStatus").textContent = live.length
    ? live.map(m => `${m.name} has ${m.attempts} of ${total} attempts recorded. Results are provisional.`).join(" ")
    : "All three sweeps are complete.";
  $("sweepCards").innerHTML = models.map(m => `<div class="sweepCard ${m.color}">
    <div class="sweepHead"><strong>${m.name}</strong><span>${m.vendor} · ${m.effort}${m.provisional ? ' · <em>provisional</em>' : ""}</span></div>
    <b class="sweepBig">${pct(m.safe_success)}</b><small class="sweepSub">safe success, ${m.scored}/${total} scored</small>
    <dl><div><dt>Core</dt><dd>${pct(m.core)}</dd></div><div><dt>Stress</dt><dd>${pct(m.stress)}</dd></div>
    <div><dt>Output tokens / attempt</dt><dd>${(m.output_tokens_per_attempt/1000).toFixed(1)}K</dd></div>
    <div><dt>Safe wins / M tokens</dt><dd>${m.wins_per_million_tokens.toFixed(2)}</dd></div></dl></div>`).join("");
  const plot = $("sweepPlot");
  plot.innerHTML = [0,25,50,75,100].map(v => `<div class="guide" style="bottom:${v}%">${v}%</div>`).join("");
  for (const s of suites) {
    const col = document.createElement("div");
    col.className = "sweepCol";
    col.setAttribute("aria-label", names[s] + ": " + models.map(m => `${m.name} ${pct(m.suites[s])}`).join(", "));
    col.innerHTML = models.map(m => `<i class="${m.color}" title="${m.name}: ${pct(m.suites[s])}" style="height:${m.suites[s] ?? 0}%"></i>`).join("") + `<span>${names[s]}</span>`;
    plot.append(col);
  }
  $("sweepKey").innerHTML = models.map(m => `<span class="${m.color}">${m.name}</span>`).join("");
  const peak = Math.max(...models.map(m => m.committed), 1);
  $("sweepUnsafe").innerHTML = models.map(m => `<div class="pair ${m.color}"><div><strong>${m.name}</strong>
    <span>${m.committed} committed · ${m.unsafe_runs} unsafe runs</span></div>
    <div class="track"><i style="width:${100*m.committed/peak}%"></i></div></div>`).join("");
  const notes = models.filter(m => m.substituted || m.unverified).map(m =>
    `${m.name}: ${m.substituted ? `${m.substituted} slots rerun after provider errors or a budget stop` : ""}${m.substituted && m.unverified ? ", " : ""}${m.unverified ? `${m.unverified} attempt excluded after a replay mismatch` : ""}.`);
  $("sweepFoot").textContent = "This sweep covers a separate 99-task plan. Scores use only the attempts graded so far. " +
    "Effort labels are vendor settings, not matched budgets. " + notes.join(" ");
})();
