// The board observes its own bounds. Resizing panels never transforms objects.
const studio = document.getElementById("studio")
const desktop = matchMedia("(min-width:761px)")
const panes = [
  {id:"steps", label:"工具栏", sign:1, min:72, max:208},
  {id:"inspector", label:"图层面板", sign:-1, min:252, max:560}
]
const key="layerlab.panes.v1"
let saved={}
try { saved=JSON.parse(localStorage.getItem(key)) || {} } catch {}
function save(){
  try { localStorage.setItem(key,JSON.stringify(panes.map(p=>p.size))) } catch {}
}
function layout(){
  let room=studio.clientWidth-378
  for(const p of panes){
    const fallback=innerWidth<=1060?(p.sign===1?76:258):(p.sign===1?88:288)
    const limit=Math.min(p.max,room-(p.sign===1?252:0))
    const w=p.size===0?0:Math.max(p.min,Math.min(limit,p.size??fallback))
    room-=w
    p.width=w
    p.handle.setAttribute("aria-valuenow",w)
    p.handle.setAttribute("aria-valuemax",limit)
    p.handle.setAttribute("aria-valuetext",w?w+" 像素":"已收起")
    p.handle.classList.toggle("closed",!w)
    p.handle.textContent=w?"↔":p.sign===1?"›":"‹"
    studio.style.setProperty("--pane-"+p.id,w+"px")
  }
}
for(const [index,p] of panes.entries()){
  if(Number.isFinite(saved[index]))p.size=saved[index]
  const h=p.handle=document.createElement("div")
  h.tabIndex=0
  h.className="pane-handle "+p.id
  h.title=p.label+" · 拖动调宽度，双击还原，回车收放"
  for(const [name,value] of Object.entries({role:"separator","aria-controls":p.id,
    "aria-orientation":"vertical","aria-label":p.label,"aria-valuemin":0}))h.setAttribute(name,value)
  studio.append(h)
  let drag,lastClick=-Infinity
  function set(width){
    p.size=width<p.min*.55?0:Math.max(p.min,Math.min(+h.getAttribute("aria-valuemax"),width))
    layout()
  }
  h.onpointerdown=e=>{
    if(e.button!==0||!e.isPrimary)return
    h.setPointerCapture(e.pointerId)
    drag={x:e.clientX,w:p.width,old:p.size}
    h.classList.add("drag")
  }
  h.onpointermove=e=>{
    if(!drag||!h.hasPointerCapture(e.pointerId))return
    const dx=(e.clientX-drag.x)*p.sign
    if(Math.abs(dx)>2||drag.moved){
      drag.moved=true
      set(!drag.w&&dx>2?Math.max(p.min,dx):drag.w+dx)
    }
  }
  h.onlostpointercapture=()=>{
    if(!drag)return
    h.classList.remove("drag")
    const now=performance.now()
    if(!drag.moved&&(!drag.w||now-lastClick<500))p.size=undefined
    lastClick=drag.moved?-Infinity:now
    drag=null
    layout()
    save()
  }
  h.onpointercancel=()=>{if(drag){p.size=drag.old;drag.moved=true}}
  h.ondblclick=()=>{p.size=undefined;layout();save()}
  h.onkeydown=e=>{
    if(e.key==="Enter")p.size=p.width?0:undefined
    else if(e.key==="Home")p.size=0
    else if(e.key==="End")p.size=undefined
    else if(["ArrowLeft","ArrowRight"].includes(e.key)){
      const delta=(e.key==="ArrowRight"?1:-1)*p.sign*16
      set(!p.width&&delta>0?p.min:p.width===p.min&&delta<0?0:p.width+delta)
    }else return
    e.stopPropagation()
    e.preventDefault()
    layout()
    save()
  }
}
new ResizeObserver(layout).observe(studio)
layout()
// Reveal task controls when opening a different workflow.
const inspector=document.getElementById("inspector")
new MutationObserver(()=>{
  if(desktop.matches&&!panes[1].width&&!inspector.hidden&&inspector.dataset.mode!=="edit"){
    panes[1].size=undefined
    layout()
    save()
  }
}).observe(inspector,{attributes:true,attributeFilter:["data-mode","hidden"]})
