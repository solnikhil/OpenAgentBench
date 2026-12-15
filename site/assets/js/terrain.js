/* A stack of contour lines. Each ridge follows the six measured success rates.
   Depth and perspective are decorative, the chart below carries the exact values. */
(() => {
  const canvas = document.getElementById("wave");
  const ctx = canvas.getContext("2d");
  if (!ctx || !window.EMBER) return;
  const button = document.getElementById("motion");
  const reduce = matchMedia("(prefers-reduced-motion: reduce)");
  const scores = effs("all").map(d => d.success);
  const low = Math.min(...scores), range = Math.max(...scores) - low;
  const heights = scores.map(v => (v - low) / (range || 1));
  const samples = 160;
  const profile = Array.from({length:samples+1}, (_,i) => {
    const u = i/samples;
    const pos = u*5, k = Math.min(4, Math.floor(pos));
    const blend = (1-Math.cos(Math.PI*(pos-k)))/2;
    return {u, amp:heights[k]*(1-blend)+heights[k+1]*blend,
      edge: Math.sin(Math.PI*u)**0.68};
  });
  let phase=0, last=0, frame=0, visible=false, pointer=0, target=0;
  let paused = reduce.matches;
  try {paused ||= localStorage.getItem("oab-motion")==="off";} catch {}
  function draw(){
    const w=canvas.width, h=canvas.height;
    ctx.setTransform(w/660,0,0,h/300,0,0);
    ctx.clearRect(0,0,660,300);
    const dark = document.documentElement.dataset.theme==="dark";
    const layers=canvas.clientWidth<440?55:78;
    for(let j=0;j<=layers;j++){
      const v=j/layers;
      const angle=phase+v*4.9;
      const xOffset=30+v*103+pointer*10*(v-.5);
      const crest=.35+.14*Math.sin(angle);
      const shoulder=.71+.09*Math.cos(angle*.8+pointer*.5);
      const ridgeHeight=46+30*Math.cos(v*5+phase);
      const depth=.72+.23*Math.sin(Math.PI*v);
      ctx.beginPath();
      for(const {u,amp,edge} of profile){
        const x=xOffset+495*u;
        const peak1=Math.exp(-(((u-crest)/.18)**2));
        const peak2=Math.exp(-(((u-shoulder)/.16)**2));
        const folds=24*Math.sin(9*u+angle+pointer*.36)+12*Math.cos(19*u-5*v+phase);
        const height=edge*(43+79*amp+folds+peak1*ridgeHeight+peak2*62);
        const y=151+v*134+u*34-height*depth - 43*u;
        if(!u)ctx.moveTo(x,y);else ctx.lineTo(x,y);
      }
      ctx.strokeStyle=dark?'rgb(255,'+Math.round(75+v*50)+',52)':'rgb('+Math.round(225+27*v)+','+Math.round(45+38*v)+',14)';
      ctx.lineWidth=1.15;
      ctx.stroke();
    }
  }
  function tick(now){
    if(now-last>=1000/30){
      phase+=Math.min(50,now-last)*.00036;
      pointer+=(target-pointer)*.09;
      last=now;
      draw();
    }
    frame=requestAnimationFrame(tick);
  }
  function sync(){
    cancelAnimationFrame(frame);
    const label=paused?"Play animation":"Pause animation";
    button.setAttribute("aria-label",label);
    button.title=label;
    button.classList.toggle("paused",paused);
    draw();
    if(visible && !paused && !document.hidden)frame=requestAnimationFrame(tick);
  }
  button.onclick=()=>{
    paused=!paused;
    try{localStorage.setItem("oab-motion",paused?"off":"on");}catch{}
    sync();
  };
  canvas.onpointermove=event=>{target=2*(event.clientX-canvas.getBoundingClientRect().left)/canvas.clientWidth-1;};
  canvas.onpointerleave=()=>{target=0;};
  new ResizeObserver(()=>{
    const scale=Math.min(devicePixelRatio,2);
    canvas.width=Math.round(canvas.clientWidth*scale);
    canvas.height=Math.round(canvas.clientHeight*scale);
    draw();
  }).observe(canvas);
  new IntersectionObserver(([entry])=>{visible=entry.isIntersecting;sync();}).observe(canvas);
  new MutationObserver(draw).observe(document.documentElement,{attributes:true,attributeFilter:["data-theme"]});
  reduce.onchange=()=>{paused=reduce.matches;sync();};
  document.addEventListener("visibilitychange",sync);
  sync();
})();
