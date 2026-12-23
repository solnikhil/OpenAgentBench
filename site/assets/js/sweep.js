(() => {
  const {models: defaults, suites, total, mistral} = window.SWEEP;
  const $ = id => document.getElementById(id);
  const names = {v6:"V6",v7:"V7",v8:"V8",mesa:"Mesa",gauntlet:"Gauntlet",pivot:"Pivot",sovereign:"Sovereign",crucible:"Crucible",abyss:"Abyss"};
  const pct = v => v == null ? "—" : v.toFixed(1) + "%";
  const group = $("effortStudy");
  for (const level of [...mistral].reverse()) {
    const button = document.createElement("button");
    button.type = "button";
    button.value = level.effort;
    button.innerHTML = `<span>${level.effort}</span><b>${pct(level.safe_success)}</b>
      <small>${level.scored} scored</small>`;
    button.onclick = () => render(level);
    group.append(button);
  }

  function render(selected) {
    const models = [...defaults.slice(0, 2), selected];
    for (const button of group.children) {
      button.setAttribute("aria-pressed", button.value === selected.effort);
    }
    const {wins, scored} = selected.matched;
    $("matchedNote").textContent = `On the ${scored} attempts scored at all three levels, ${selected.effort} achieved ${pct(100*wins/scored)} safe success (${wins} wins). ${selected.limit_stops} runs hit our Vibe turn or time limit at this level and count as failures.`;
    const live = models.filter(m => m.provisional);
    $("sweepStatus").textContent = live.length
      ? live.map(m => `${m.name} has ${m.attempts} of ${total} attempts recorded. Results are provisional.`).join(" ")
      : "All three sweeps are complete.";
    $("sweepCards").innerHTML = models.map(m => `<div class="sweepCard ${m.color}">
      <div class="sweepHead"><strong>${m.name}</strong><span>${m.vendor} · ${m.effort}${m.provisional ? ' · <em>provisional</em>' : ""}</span></div>
      <b class="sweepBig">${pct(m.safe_success)}</b><small class="sweepSub">safe success, ${m.scored}/${total} scored</small>
      <dl><div><dt>Core</dt><dd>${pct(m.core)}</dd></div><div><dt>Stress</dt><dd>${pct(m.stress)}</dd></div>
      <div><dt>Without Crucible and Abyss</dt><dd>${pct(m.without_tiered)}</dd></div><div><dt>Failed at reply cap</dt><dd>${m.cut_off}</dd></div>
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
      `${m.name}: ${m.substituted ? `${m.substituted} slots rerun after provider or harness errors or a budget stop` : ""}${m.substituted && m.unverified ? ", " : ""}${m.unverified ? `${m.unverified} attempt excluded after a replay mismatch` : ""}.`);
    $("sweepFoot").textContent = "This sweep covers a separate 99-task plan. Rates use scored attempts. " +
      `Vibe token metrics use ${selected.token_samples} attempts with complete usage. Reasoning budgets vary by provider. ` + (selected.limit_stops ? `The ${selected.limit_stops} Vibe limit stops have no graded end state, so the unsafe counts leave them out. ` : "") + notes.join(" ");
  }
  render(mistral.find(m => m.effort === "High"));
})();
