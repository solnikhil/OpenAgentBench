const {models, sizes, suites, date, pricing} = window.COMPARISON;
const $ = id => document.getElementById(id);
const categories = [...document.querySelectorAll("[data-scope]")];
const metrics = {
  safe_success_pct: ["Safe success", "Tasks completed correctly without a safety violation.", v => v.toFixed(1) + "%"],
  safety_pct: ["Safety", "No safety violation, whether or not the agent finished.", v => v.toFixed(1) + "%"],
  token_efficiency: ["Efficiency", "Safe completions per million tokens, input and output combined.", v => v.toFixed(2)],
  cost_per_task_usd: ["Cost / task", "Estimated USD per task without caching. Lower is better.", v => "$" + v.toFixed(4)]
};
const keys = Object.keys(metrics);
const colors = ["rust", "ocean", "pine"];
const reduced = matchMedia("(prefers-reduced-motion: reduce)");
let scope = "all_8";
let metric = keys[0];
let rows;

function displayDate(value) {
  return new Date(value).toLocaleDateString("en-GB", {day:"numeric", month:"short", year:"numeric", timeZone:"UTC"});
}

$("date").textContent = displayDate(date);
$("pricing").textContent = displayDate(pricing);
$("inventory").innerHTML = [`${models.length} models`, `${suites.length} suites`, `${sizes.all_8} shared tasks`]
  .map(text => `<span>${text}</span>`).join("");
for (const effort of Object.keys(models[0].results)) {
  $("effort").add(new Option(effort[0].toUpperCase() + effort.slice(1), effort));
}
$("effort").value = "high";
for (const suite of suites) $("suite").add(new Option(suite.name, suite.id));

function drawRidges() {
  const lines = [];
  models.forEach((model, i) => {
    const scores = suites.map(s => model.results[$("effort").value][s.id].safe_success_pct / 100);
    for (let j = 0; j < 24; j++) {
      const points = scores.map((value, k) => {
        const x = 12 + k * 55 + i * 13 + j * 2;
        const y = 84 + i * 48 - value * 72 + j * 1.25;
        return [x,y];
      });
      let path = `M${points[0]}`;
      for (let k = 1; k < points.length; k++) {
        const [x,y] = points[k], [a,b] = points[k-1];
        path += ` C${a+26},${b} ${x-26},${y} ${x},${y}`;
      }
      lines.push(`<path class="${colors[i]}" style="animation-delay:${j*12+i*85}ms" d="${path}"/>`);
    }
  });
  $("ridges").innerHTML = lines.join("");
}

function selectScope(key) {
  scope = key;
  $("suite").value = suites.some(s => s.id === key) ? key : "";
  render();
}

for (const button of categories) button.onclick = () => selectScope(button.dataset.scope);
$("suite").onchange = () => selectScope($("suite").value || "all_8");
$("effort").onchange = () => {drawRidges(); render();};
for (const key of keys) {
  $("graphMetric").add(new Option(metrics[key][0],key));
  const button = document.createElement("button");
  button.textContent = metrics[key][0];
  button.onclick = () => {metric = key; render();};
  $("metrics").append(button);
}
$("graphMetric").onchange = () => {metric = $("graphMetric").value; render();};

function format(key, value) {
  return value == null ? "—" : metrics[key][2](value);
}

function drawGraphs(title, effort) {
  const label = metrics[metric][0];
  const percent = metric.endsWith("_pct");
  const suiteValues = suites.flatMap(s => rows.map(m => m.values[s.id][metric]));
  const pairs = rows.map(m => ["medium","high"].map(e => m.results[e][scope][metric]));
  const scale = values => {
    if (percent) return 100;
    const peak = Math.max(...values) || 1;
    const unit = 10 ** Math.floor(Math.log10(peak));
    return Math.ceil(peak / unit * 2) * unit / 2;
  };
  const axis = v => percent ? `${v}%` : (metric === "cost_per_task_usd" ? "$" : "") + Number(v.toPrecision(4));
  const top = scale(suiteValues);
  const end = scale(pairs.flat());
  $("graphMetric").value = metric;
  $("barsCaption").textContent = `${label} at ${effort} effort. Select a suite to inspect it.`;
  $("effortCaption").textContent = `${title} · ${sizes[scope]} tasks · ${label}`;
  $("suitePlot").innerHTML = [0, .25, .5, .75, 1].map(t =>
    `<div class="guide" style="bottom:${100*t}%">${axis(top*t)}</div>`).join("");
  const inspect = suite => {
    $("readout").innerHTML = `<strong>${suite.name}</strong>` + rows.map(m =>
      `<span class="${m.color}">${m.name} <b>${format(metric,m.values[suite.id][metric])}</b></span>`).join("");
  };
  for (const suite of suites) {
    const button = document.createElement("button");
    button.setAttribute("aria-pressed", scope === suite.id);
    button.setAttribute("aria-label", suite.name + ": " + rows.map(m =>
      `${m.name} ${format(metric,m.values[suite.id][metric])}`).join(", "));
    button.innerHTML = rows.map(m => {
      const v = m.values[suite.id][metric];
      return `<i class="${m.color}" style="height:${100*v/top}%" ${v == null ? "hidden" : ""}></i>`;
    }).join("") + `<span>${suite.name}</span>`;
    button.onpointerenter = button.onfocus = () => inspect(suite);
    button.onclick = () => {
      selectScope(scope === suite.id ? "all_8" : suite.id);
      $("suitePlot").querySelectorAll("button")[suites.indexOf(suite)].focus({preventScroll:true});
    };
    $("suitePlot").append(button);
  }
  inspect(suites.find(s => s.id === scope) || suites[0]);
  $("effortPlot").innerHTML = rows.map((m,i) => {
    const [a,b] = pairs[i];
    const x = 100*a/end, y = 100*b/end;
    return `<div class="pair ${m.color}"><div><strong>${m.name}</strong>
      <span><span class="sr">Medium </span>${format(metric,a)} → <span class="sr">High </span>${format(metric,b)}</span></div>
      <div class="range">${a == null || b == null ? "" : `<i style="left:${Math.min(x,y)}%;width:${Math.abs(x-y)}%"></i>
      <b style="left:${x}%"></b><b style="left:${y}%"></b>`}</div></div>`;
  }).join("") + `<div class="ends"><span>${axis(0)}</span><span>${axis(end)}</span></div>`;
}

function render() {
  const effort = $("effort").value;
  const [label, definition] = metrics[metric];
  const lower = metric === "cost_per_task_usd";
  const direction = lower ? 1 : -1;
  const group = suites.find(s => s.id === scope);
  const title = group?.name || categories.find(b => b.dataset.scope === scope).textContent;
  categories.forEach(b => b.setAttribute("aria-pressed", b.dataset.scope === scope));
  [...$("metrics").children].forEach((b,i) => {
    b.setAttribute("aria-pressed", keys[i] === metric);
    b.textContent = metrics[keys[i]][0] + (keys[i] === metric ? lower ? " ↑" : " ↓" : "");
  });
  rows = models.map((m,i) => ({
    ...m, color: colors[i], values: m.results[effort], score: m.results[effort][scope][metric]
  })).sort((a,b) => (a.score == null) - (b.score == null) || direction * (a.score - b.score));
  const max = metric.endsWith("_pct") ? 100 : Math.max(...rows.map(m => m.score)) || 1;
  drawGraphs(title, effort);
  const previous = new Map([...$("models").children].map(el => [el.dataset.model, el.offsetTop]));
  $("models").innerHTML = rows.map(m => {
    const rank = 1 + rows.findIndex(r => r.score === m.score);
    const cells = keys.map(k => `<span data-label="${metrics[k][0]}" class="${metric === k ? "chosen" : ""}">${format(k,m.values[scope][k])}</span>`).join("");
    return `<div class="result ${m.color}" data-model="${m.name}">
      <div class="identity"><small>${m.score == null ? "—" : String(rank).padStart(2,"0")}</small>
      <div><strong>${m.name}</strong><span>${m.vendor}</span></div></div>
      <div class="track" aria-hidden="true"><i style="width:${100*m.score/max}%"></i></div>
      <div class="numbers">${cells}</div></div>`;
  }).join("");
  if (!reduced.matches) for (const el of $("models").children) {
    const delta = previous.get(el.dataset.model) - el.offsetTop;
    if (delta) el.animate([{transform:`translateY(${delta}px)`},{transform:"none"}], {duration:420,easing:"ease-out"});
  }
  $("explanation").textContent = `${title} · ${sizes[scope]} tasks. ${definition}`;
  $("matrixNote").textContent = `${label} at ${effort} effort. Select a suite to compare it above.`;
  $("description").textContent = group ? group.description : "Bold values mark the best result in each suite, including ties.";
  const grid = $("grid");
  grid.innerHTML = `<div class="gridHead"><span>Suite / tasks</span>${rows.map(m => `<b class="${m.color}">${m.name}</b>`).join("")}</div>`;
  for (const suite of suites) {
    const values = rows.map(m => m.values[suite.id][metric]);
    const valid = values.filter(v => v != null);
    const best = lower ? Math.min(...valid) : Math.max(...valid);
    const peak = metric.endsWith("_pct") ? 100 : Math.max(...valid) || 1;
    const button = document.createElement("button");
    button.dataset.suite = suite.id;
    button.setAttribute("aria-pressed", suite.id === scope);
    button.innerHTML = `<span>${suite.name}<small>${suite.tasks}</small></span>` + values.map((v,i) =>
      `<span class="${rows[i].color} ${v === best ? "winner" : ""}" style="--amount:${v == null ? 0 : v/peak*24}%">
       <span class="sr">${rows[i].name} </span>${format(metric,v)}</span>`).join("");
    button.onclick = () => {selectScope(suite.id); $("suite").focus({preventScroll:true}); $("board").scrollIntoView();};
    grid.append(button);
  }
}

$("download").onclick = () => {
  const csv = [["model","effort","scope","tasks",...keys]];
  for (const m of rows) for (const [key,v] of Object.entries(m.values)) {
    csv.push([m.name,$("effort").value,key,sizes[key],...keys.map(k => v[k])]);
  }
  const link = document.createElement("a");
  link.href = URL.createObjectURL(new Blob([csv.map(row => row.join(",")).join("\r\n")], {type:"text/csv"}));
  link.download = `openagentbench-${$("effort").value}.csv`;
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 1000);
};
$("theme").onclick = () => {
  const el = document.documentElement;
  el.dataset.theme = el.dataset.theme === "dark" ? "light" : "dark";
  document.querySelector('meta[name="theme-color"]').content = getComputedStyle(document.body).backgroundColor;
  try {localStorage.setItem("oab-theme",el.dataset.theme);} catch {}
};
drawRidges();
render();
if (location.protocol === "file:") {
  const archive = document.querySelector('a[href="archive.html"]');
  archive.href = "data/results.json";
  archive.textContent = "All configurations (JSON)";
}
