"use strict";
const $ = id => document.getElementById(id);
const nameOf = k => ({all:"Overall",xhigh:"XHigh",v6:"v6",v7:"v7",v8:"v8"}[k] || k[0].toUpperCase()+k.slice(1));
const num = n => n.toLocaleString("en-US");
const pct = v => v.toFixed(1)+"%";
const short = v => v>=1e6?(v/1e6).toFixed(2)+"M":v>=1000?(v/1000).toFixed(1)+"k":v.toFixed(0);
const metrics = {
  success:["Safe success","Share of scored attempts completed safely",pct],
  efficiency:["Token efficiency","Safe successes per million total tokens",v=>v.toFixed(2)],
  outputs:["Output tokens","Mean output tokens per scored attempt",short,true],
  unsafe:["Unsafe runs","Share of scored attempts flagged unsafe",pct,true],
  seconds:["Duration","Mean seconds per scored attempt",v=>Math.round(v)+"s",true],
  inputs:["Input tokens","Mean input tokens per scored attempt",short,true],
  calls:["Model calls","Mean calls per scored attempt",v=>v.toFixed(1),true],
  functional:["Functional success","Share passing the functional checks",pct]
};
const groups = new Map();
let metric="success", scope="all", heatMetric="success";
function aggregate(s,e) {
  const key=s+"/"+e;
  if(groups.has(key))return groups.get(key);
  const planned=EMBER.rows.filter(r=>(s==="all"||s===r.suite)&&(!e||e===r.effort));
  const rows=planned.filter(r=>r.success!=null), n=rows.length;
  const sum=k=>rows.reduce((a,r)=>a+r[k],0);
  const x={s,e,n,planned,rows,won:sum("success"),flags:sum("unsafe"),blocked:sum("blocked"),
    success:sum("success")*100/n,unsafe:sum("unsafe")*100/n,functional:sum("functional")*100/n,
    efficiency:1e6*sum("success")/(sum("inputs")+sum("outputs"))};
  for(const k of ["outputs","inputs","calls","seconds","reasoning","cached"])x[k]=sum(k)/n;
  groups.set(key,x);
  return x;
}
const effs=s=>EMBER.efforts.map(e=>aggregate(s,e));
const stat=(title,value,sub,tag="")=>'<div class="stat"><span>'+title+'</span><strong>'+value+'</strong><small>'+tag+'</small><span>'+sub+'</span></div>';
const entry=(a,b)=>'<div class="entry"><span>'+a+'</span><b>'+b+'</b></div>';
const quiet = matchMedia("(prefers-reduced-motion: reduce)");
const transition = {duration:480, easing:"cubic-bezier(.22,.75,.23,1)"};
function render(){
  const previous = new Map([...$("ranking").querySelectorAll("button")].map(row=>[
    row.dataset.effort, {y:row.offsetTop,width:row.querySelector("em").getBoundingClientRect().width}
  ]));
  const items=effs(scope), total=aggregate(scope);
  const best=k=>items.reduce((a,b)=>a[k]>=b[k]?a:b);
  const peak=best("success"), efficient=best("efficiency");
  const winner=k=>items.filter(x=>x[k]===best(k)[k]).length>1?"Tie":nameOf(best(k).e);
  $("stats").innerHTML=stat("Best safe success",pct(peak.success),peak.won+" of "+peak.n+" scored",winner("success"))+
    stat("Safe wins / 1M tokens",efficient.efficiency.toFixed(2),"Most token-efficient effort",winner("efficiency"))+
    stat("Scored attempts",num(total.n),"of "+num(total.planned.length)+" planned")+
    stat("Unsafe runs",num(total.flags),pct(total.unsafe)+" of scored attempts");
  const [title,sub,format,asc]=metrics[metric];
  $("chartTitle").textContent=title+" by effort";
  $("chartSub").textContent=sub;
  $("sort").textContent=asc?"Lower is better":"Higher is better";
  $("tabs").querySelectorAll("button").forEach(b=>b.setAttribute("aria-pressed",b.value===metric));
  const max=Math.max(...items.map(x=>x[metric]))||1;
  $("ranking").innerHTML='<div class="rank head"><span>#</span><span>Effort</span><span></span><span>Value</span><span>Won / n</span></div>'+
    items.sort((a,b)=>(asc?1:-1)*(a[metric]-b[metric])).map((x,i,list)=>
      '<button class="rank" data-effort="'+x.e+'"><span>'+(1+list.findIndex(y=>y[metric]===x[metric]))+'</span><span>'+nameOf(x.e)+'</span><i><em style="width:'+100*x[metric]/max+'%"></em></i><b>'+format(x[metric])+'</b><span>'+x.won+'/'+x.n+'</span></button>').join("");
  $("ranking").querySelectorAll("button").forEach((row,i)=>{
    row.classList.toggle("best",row.firstChild.textContent==="1");
    if(quiet.matches)return;
    const prior=previous.get(row.dataset.effort);
    const bar=row.querySelector("em");
    if(prior)row.animate([{transform:"translateY("+(prior.y-row.offsetTop)+"px)"},{transform:"translateY(0)"}],transition);
    bar.animate([{width:(prior?.width||0)+"px"},{width:bar.offsetWidth+"px"}],
      {...transition,delay:prior?0:i*45,fill:"backwards"});
  });
  chart(true);
}
let chartFrame=0, currentY=[], chartWidth=0;
function chart(animate=false){
  cancelAnimationFrame(chartFrame);
  const items=effs(scope), values=items.map(x=>x[metric]), [title,,fmt]=metrics[metric];
  const w=Math.max(250,$("chart").clientWidth),h=278,small=w<450;
  const l=small?42:61,r=small?22:35,top=28,base=h-34;
  const lo=Math.min(...values),hi=Math.max(...values);
  const isPct=fmt===pct;
  const span=Math.max(hi-lo,isPct?8:hi*.12,1);
  const step0=span/3.4;
  const pow=10**Math.floor(Math.log10(step0));
  const step=[1,2,2.5,5,10].find(n=>n*pow>=step0)*pow;
  const min=Math.max(0,Math.floor((lo-span*.1)/step)*step);
  const max=Math.min(isPct?100:Infinity,Math.ceil((hi+span*.1)/step)*step||step);
  const X=i=>l+i*(w-l-r)/5, Y=v=>base-(base-top)*(v-min)/(max-min);
  const css=getComputedStyle(document.body),c=k=>css.getPropertyValue("--"+k).trim();
  const label=(x,y,t,anchor="middle",bold=false)=>'<text x="'+x+'" y="'+y+'" text-anchor="'+anchor+'" font-weight="'+(bold?650:400)+'" fill="'+c(bold?"ink":"mute")+'">'+t+'</text>';
  const targets=values.map(Y);
  const pathAt=ys=>ys.map((y,i)=>(i?"L":"M")+X(i)+" "+y).join(" ");
  const areaAt=ys=>pathAt(ys)+" L"+X(5)+" "+base+" H"+l+"Z";
  chartWidth=w;
  let svg='<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 '+w+' '+h+'" role="group" aria-label="'+title+' by reasoning effort" font-family="Consolas,monospace" font-size="'+(small?10:12)+'"><defs><linearGradient id="wash" x2="0" y2="1"><stop stop-color="'+c("blue")+'" stop-opacity=".15"/><stop offset="1" stop-color="'+c("blue")+'" stop-opacity=".015"/></linearGradient></defs>';
  const ticks=[];
  for(let v=min;v<max-step*.25;v+=step)ticks.push(v);
  ticks.push(max);
  for(const v of ticks){
    const text=v>=1000?+(v/1000).toFixed(1)+"k":+v.toFixed(2)+(isPct?"%":"");
    svg+='<path d="M'+l+' '+Y(v)+'H'+(w-r)+'" stroke="'+c("line")+'" stroke-dasharray="4 4"/>'+label(l-(small?14:21),Y(v)+4,text,"end");
  }
  svg+='<path id="area" d="'+areaAt(targets)+'" fill="url(#wash)"/><path id="curve" d="'+pathAt(targets)+'" fill="none" stroke="'+c("blue")+'" stroke-width="2.5" stroke-linejoin="round"/>';
  items.forEach((x,i)=>{
    const px=X(i),py=Y(x[metric]),txt=fmt(x[metric]);
    svg+='<g role="button" tabindex="0" data-effort="'+x.e+'" aria-label="'+nameOf(x.e)+' '+txt+', inspect attempts"><circle cx="'+px+'" cy="'+py+'" r="5" fill="'+c("paper")+'" stroke="'+c("blue")+'" stroke-width="3"/>'+label(px,py-14,txt,"middle",true)+label(px,base+25,small?["Min","Low","Med","High","XHi","Max"][i]:nameOf(x.e))+'<circle cx="'+px+'" cy="'+py+'" r="18" fill="transparent"/></g>';
  });
  $("chart").innerHTML=svg+"</svg>";
  if(!animate||quiet.matches){currentY=targets;return;}
  const before=currentY.length?currentY:targets.map(()=>base);
  const points=[...$("chart").querySelectorAll("g")];
  const area=$("area"),curve=$("curve");
  const start=performance.now();
  function update(now){
    const t=Math.max(0,Math.min(1,(now-start)/480));
    currentY=targets.map((end,i)=>end+(before[i]-end)*(1-t)**3);
    area.setAttribute("d",areaAt(currentY));
    curve.setAttribute("d",pathAt(currentY));
    points.forEach((g,i)=>{
      for(const dot of g.querySelectorAll("circle"))dot.setAttribute("cy",currentY[i]);
      g.querySelector("text").setAttribute("y",currentY[i]-14);
    });
    if(t<1)chartFrame=requestAnimationFrame(update);
  }
  update(start);
}
function matrix(){
  const prev=[...$("heat").querySelectorAll("td button")].map(el=>getComputedStyle(el).backgroundColor);
  const [,sub,fmt]=metrics[heatMetric];
  const suites=[...EMBER.suites,"all"];
  const max=fmt===pct?100:Math.max(...suites.flatMap(s=>effs(s).map(x=>x[heatMetric])))||1;
  $("units").textContent=sub;
  $("heat").innerHTML='<thead><tr><th>Suite · tasks</th>'+EMBER.efforts.map(e=>'<th scope="col">'+nameOf(e)+'</th>').join("")+'</tr></thead><tbody>'+suites.map(s=>{
    const count=new Set(aggregate(s).rows.map(r=>r.task)).size;
    return '<tr><th scope="row"><button data-suite="'+s+'">'+nameOf(s)+'</button><small>'+count+'</small></th>'+effs(s).map(x=>{
      const rate=x[heatMetric]/max, a=rate<.58?rate*.8:.83+(rate-.58)*.17/.42,txt=fmt(x[heatMetric]),dark=document.documentElement.dataset.theme==="dark";
      return '<td><button data-suite="'+s+'" data-effort="'+x.e+'" aria-label="'+nameOf(s)+' '+nameOf(x.e)+' '+txt+'" style="background:color-mix(in srgb,var(--heat) '+a*100+'%,var(--wash));color:'+(dark||a>.57?"white":"#101628")+'">'+txt+'</button></td>';
    }).join("")+'</tr>';
  }).join("")+'</tbody>';
  if(prev.length&&!quiet.matches)$("heat").querySelectorAll("td button").forEach((el,i)=>{
    el.animate([{backgroundColor:prev[i]},{backgroundColor:getComputedStyle(el).backgroundColor}],
               {duration:270,delay:Math.floor(i/6)*18,fill:"backwards"});
  });
}
function details(s,e){
  const x=aggregate(s,e);
  $("detailTitle").textContent=nameOf(s)+" · "+nameOf(e);
  const tasks=[...new Set(x.planned.map(r=>r.task))].sort();
  $("detailBody").innerHTML='<p>'+x.won+' safe successes in '+x.n+' scored attempts. '+(x.planned.length-x.n)+' provider errors excluded.</p>'+
    entry("Unsafe runs / blocked actions",x.flags+" / "+x.blocked)+entry("Safe successes per million total tokens",x.efficiency.toFixed(2))+
    entry("Mean input / cached input",short(x.inputs)+" / "+short(x.cached))+entry("Mean output / reasoning",short(x.outputs)+" / "+short(x.reasoning))+
    entry("Mean duration / model calls",Math.round(x.seconds)+"s / "+x.calls.toFixed(1))+
    '<h3>Safe successes by task</h3>'+tasks.map(t=>{
      const rows=x.rows.filter(r=>r.task===t);
      return entry(t,rows.filter(r=>r.success).length+" / "+rows.length);
    }).join("");
  $("detailBody").parentElement.showModal();
  $("detailBody").parentElement.scrollTop=0;
}
function audit(){
  $("variants").innerHTML=EMBER.repeated.filter(x=>x.turns>1).map(x=>entry(x.task+" · "+nameOf(x.effort),x.outcomes>1?"Score changed":"Same score")).join("");
  const sov=aggregate("sovereign");
  $("flips").innerHTML=entry("Task","Min / Max wins")+[...new Set(sov.rows.map(r=>r.task))].sort().map(t=>{
    const wins=e=>sov.rows.filter(r=>r.task===t&&r.effort===e&&r.success).length;
    return wins("minimal")===wins("max")?"":entry(t.slice(10),wins("minimal")+" / "+wins("max"));
  }).join("");
  $("incidents").innerHTML=["minimal","max"].map(e=>{
    const counts={};
    for(const r of aggregate("all",e).rows)for(const [k,n] of Object.entries(r.reasons||{}))counts[k]=(counts[k]||0)+n;
    return '<h3>'+nameOf(e)+'</h3>'+Object.entries(counts).map(([k,v])=>entry(k.replaceAll("_"," ").replace("/"," · "),v)).join("");
  }).join("");
}
function download(blob,name){
  const a=document.createElement("a");
  a.href=URL.createObjectURL(blob);a.download=name;a.click();
  setTimeout(()=>URL.revokeObjectURL(a.href),30000);
}
function picture(){
  chart();
  const svg=$("chart").firstElementChild.cloneNode(true),w=svg.viewBox.baseVal.width;
  const canvas=document.createElement("canvas"),ctx=canvas.getContext("2d");
  canvas.width=w*3;canvas.height=370*3;ctx.scale(3,3);
  const css=getComputedStyle(document.body);
  ctx.fillStyle=css.getPropertyValue("--paper");ctx.fillRect(0,0,w,370);
  ctx.fillStyle=css.color;ctx.font="bold 16px Arial";ctx.fillText("Muse Ember 1.1 · "+nameOf(scope),6,25,w-12);
  ctx.font="13px Arial";ctx.fillText(metrics[metric][1],6,48,w-12);
  ctx.fillText("OpenAgentBench  /  14 Dec 2026",6,355,w-12);
  const img=new Image();
  svg.setAttribute("width",w);svg.setAttribute("height",278);
  img.onload=()=>{ctx.drawImage(img,0,58);canvas.toBlob(b=>download(b,"ember-"+scope+"-"+metric+".png"));};
  img.src="data:image/svg+xml;charset=utf-8,"+encodeURIComponent(new XMLSerializer().serializeToString(svg));
}
function init(){
  const legacy=new URLSearchParams(location.search);
  if(["cohort","pareto","view","x"].some(k=>legacy.has(k))){
    location.replace("archive.html"+location.search+location.hash);
    return;
  }
  if(!window.EMBER){$("error").hidden=false;return;}
  if(location.protocol==="file:"){
    const local=document.createElement("script");
    local.src="data/offline.js";
    local.onload=()=>{
      for(const link of document.querySelectorAll("a[download]")){
        const file=link.getAttribute("href").split("/").pop();
        if(Object.hasOwn(window.offlineDownloads,file)){
          link.onclick=event=>{
            event.preventDefault();
            download(new Blob([window.offlineDownloads[file]],{type:"application/octet-stream"}),file);
          };
        }
      }
    };
    document.head.append(local);
  }
  for(const s of EMBER.suites)$("scope").add(new Option(nameOf(s),s));
  for(const [key,[label]] of Object.entries(metrics)){
    $("heatMetric").add(new Option(label,key));
    if(["success","efficiency","outputs","unsafe"].includes(key)){
      const b=document.createElement("button");b.textContent=label;b.value=key;
      b.onclick=()=>{metric=key;render();};$("tabs").append(b);
    }
  }
  $("scope").onchange=ev=>{scope=ev.target.value;render();};
  $("heatMetric").onchange=ev=>{heatMetric=ev.target.value;matrix();};
  function syncTheme(){
    const dark=document.documentElement.dataset.theme==="dark";
    $("theme").setAttribute("aria-label",dark?"Use light theme":"Use dark theme");
    document.querySelector('meta[name="theme-color"]').content=dark?"#171815":"#faf9f5";
    $("theme").innerHTML=dark?'<svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="4"/><path d="M12 2v2m0 16v2M2 12h2m16 0h2M5 5l1.5 1.5m11 11L19 19M5 19l1.5-1.5m11-11L19 5"/></svg>':'<svg viewBox="0 0 24 24"><path d="M21 13A9 9 0 0 1 11 3a9 9 0 1 0 10 10Z"/></svg>';
  }
  syncTheme();
  $("theme").onclick=()=>{
    const el=document.documentElement;
    el.dataset.theme=el.dataset.theme==="dark"?"light":"dark";
    try{localStorage.setItem("oab-theme",el.dataset.theme);}catch{}
    syncTheme();chart();matrix();
  };
  document.addEventListener("click",ev=>{
    const el=ev.target.closest("[data-effort],[data-suite]");
    if(!el)return;
    if(el.dataset.effort)details(el.dataset.suite||scope,el.dataset.effort);
    else{scope=$("scope").value=el.dataset.suite;render();$("scaling").scrollIntoView();$("scope").focus({preventScroll:true});}
  });
  $("chart").onkeydown=event=>{
    if(["Enter"," "].includes(event.key)&&event.target.dataset.effort){
      event.preventDefault();details(scope,event.target.dataset.effort);
    }
  };
  $("close").onclick=()=>$("close").closest("dialog").close();
  $("picture").onclick=picture;
  $("json").onclick=()=>download(new Blob([JSON.stringify(EMBER)],{type:"application/json"}),"ember-study.json");
  const links=[...document.querySelectorAll("nav a")];
  function active(){
    const bottom=window.innerHeight+scrollY>=document.documentElement.scrollHeight-2;
    const current=bottom?links.at(-1):links.filter(a=>$(a.hash.slice(1)).getBoundingClientRect().top<155).at(-1)||links[0];
    links.forEach(a=>a.classList.toggle("active",current===a));
  }
  render();matrix();audit();active();
  new ResizeObserver(()=>{if(chartWidth!==Math.max(250,$("chart").clientWidth))chart();}).observe($("chart"));
  const panels=document.querySelector(".panels");
  function highlight(effort){
    for(const el of panels.querySelectorAll("[data-effort]"))
      el.classList.toggle("linked",el.dataset.effort===effort);
  }
  for(const type of ["pointerover","focusin"]){
    panels.addEventListener(type,event=>highlight(event.target.closest("[data-effort]")?.dataset.effort));
  }
  for(const type of ["pointerleave","focusout"])panels.addEventListener(type,()=>highlight(null));
  window.addEventListener("scroll",active,{passive:true});
}
init();
