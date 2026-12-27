import {materialHistory,historyPanel} from "./material-history.js"
import {sameSourceGroup} from "./source-groups.js"
import {layerBounds,imageMatrix} from "./layer-geometry.js"

// Source identity survives drag-out. A destination is a spatial preview, not a saved binding.
import {isMaterial,destination} from "./scenes.js"
function node(tag,text){
  const el=document.createElement(tag)
  if(text!==undefined)el.textContent=text
  return el
}
export function bindRelations(board){
  materialHistory(board,isMaterial,destination)
  const toggle=document.getElementById("relations-toggle")
  const view=node("section")
  view.className="rel-view"
  view.hidden=true
  view.innerHTML=`<div class="rel-bar">
    <select aria-label="连接方向"><option value="0">→ 向右</option><option value="1">↓ 向下</option><option value="2">← 向左</option><option value="3">↑ 向上</option></select>
    <button title="缩小">−</button><button title="适应关系图">适应</button><button title="放大">＋</button></div>
    <div class="rel-body"><div class="rel-row"></div><p></p></div>
    <div class="rel-note"></div><div class="rel-strip"></div>`
  document.getElementById("stage").append(view)
  const [bar,body,note,strip]=view.children,[row,empty]=body.children
  const [direction,less,fit,more]=bar.children
  let current,project,last="",zoom=1,x=0,y=0,drag,baseScale=1,selection
  const original=node("button","查看原图")
  original.className="rel-original"
  bar.prepend(original)
  const historyUI=historyPanel(board,view,bar,close)
  let showOriginal=false
  original.onclick=()=>{showOriginal=!showOriginal;display()}
  const pref=()=> "layerlab.direction."+current
  const draw=()=>{
    if(!row.offsetWidth)return
    baseScale=Math.min((body.clientWidth-48)/row.offsetWidth,(body.clientHeight-54)/row.offsetHeight,1.6)
    row.style.transform="translate("+(body.clientWidth/2+x)+"px,"+((body.clientHeight-20)/2+y)+"px) scale("+Math.max(.01,baseScale*zoom)+") translate(-50%,-50%)"
  }
  const reset=()=>{zoom=1;x=y=0;draw()}
  const scale=k=>{zoom=Math.min(8,Math.max(.35,zoom*k));draw()}
  less.onclick=()=>scale(1/1.25);more.onclick=()=>scale(1.25);fit.onclick=reset
  new ResizeObserver(draw).observe(body)
  body.onwheel=e=>{e.preventDefault();scale(Math.exp(-e.deltaY*.002))}
  body.onpointerdown=e=>{
    if(e.button)return
    drag={a:e.clientX,b:e.clientY,x,y,card:e.target.closest(".rel-card")}
    body.setPointerCapture(e.pointerId)
  }
  body.onpointermove=e=>{if(drag){x=drag.x+e.clientX-drag.a;y=drag.y+e.clientY-drag.b;draw()}}
  body.onpointercancel=()=>drag=null
  body.onpointerup=()=>{
    if(drag?.card&&Math.hypot(x-drag.x,y-drag.y)<4)drag.card.click()
    drag=null
  }
  function card(title,label,items,b,small=false){
    const el=node("button")
    el.className="rel-card"+(small?" material":"")
    const w=small?192:410,h=small?204:306
    el.style.width=w+"px"
    const canvas=node("canvas")
    canvas.width=w*2;canvas.height=h*2
    const ctx=canvas.getContext("2d")
    if(b){
      const z=Math.min(canvas.width/b.w,canvas.height/b.h)
      ctx.translate((canvas.width-b.w*z)/2,(canvas.height-b.h*z)/2)
      for(const o of items)board.paint(ctx,o,(o.x-b.x)*z,(o.y-b.y)*z,z)
    }
    el.append(node("b",title),canvas,node("span",label))
    el.title=label
    el.onclick=()=>{
      if(zoom>1.1)return reset()
      zoom=Math.min(6,.9*Math.min(body.clientWidth/el.offsetWidth,body.clientHeight/el.offsetHeight)/baseScale)
      x=(row.offsetWidth/2-el.offsetLeft-el.offsetWidth/2)*baseScale*zoom
      y=(row.offsetHeight/2-el.offsetTop-el.offsetHeight/2)*baseScale*zoom
      draw()
    }
    return el
  }
  function line(d){
    const el=node("div");el.className="rel-line";el.append(node("i"))
    if(d%2){el.style.width="76px";el.style.margin="36.5px 0"}
    el.style.transform="rotate("+d*90+"deg)"
    return el
  }
  function display(){
    const all=board.doc.objects, materials=all.filter(isMaterial)
    const m=materials.find(o=>o.id===current)||materials.find(o=>destination(all,o)?.originalSrc!==o.originalSrc&&destination(all,o))||materials[0]
    current=m?.id
    historyUI.render(m)
    strip.replaceChildren(node("small",materials.length+" 个素材"))
    row.replaceChildren()
    empty.textContent=m?"":"还没有提取素材。关闭素材关系，先拆分图片或提取物体。"
    original.hidden=true
    direction.disabled=!m
    note.textContent=""
    if(!m)return
    for(const o of materials){
      const button=node("button"),img=node("img")
      img.src=o.src;img.alt=""
      button.append(img,node("span",o.name));button.title=o.name
      button.setAttribute("aria-pressed",String(o===m))
      button.onclick=()=>{current=o.id;display()}
      strip.append(button)
      if(o===m)strip.scrollLeft=button.offsetLeft-strip.clientWidth/2
    }
    const source=all.find(a=>a.base&&sameSourceGroup(a,m))||all.find(a=>!isMaterial(a)&&m.originalSrc&&a.src===m.originalSrc)
    const target=destination(all,m)
    const d=Number(localStorage.getItem(pref())||0)
    direction.value=String(d)
    row.style.flexDirection=["row","column","row-reverse","column-reverse"][d]
    const left=card("来源图片",m.sourceName||source?.name||"来源未记录",source?[source]:[],source&&layerBounds(source))
    original.hidden=!source||!m.originalSrc||source.src===m.originalSrc
    original.textContent=showOriginal?"查看底图":"查看原图"
    if(m.originalSrc&&(!source||showOriginal)){
      const img=node("img");img.src=m.originalSrc;img.alt="来源图片";img.style.height="306px"
      img.onerror=()=>{if(img.isConnected)img.replaceWith(left.fallback)}
      left.fallback=left.children[1];left.fallback.replaceWith(img)
    }
    const composite=target?all.filter(a=>a===target||destination(all,a)===target):[]
    row.append(left,line(d),card("提取素材",m.name,[m],layerBounds(m),true))
    if(target)row.append(line(d),card("合成画面",target.name+" · "+composite.length+" 层",composite,layerBounds(target)))
    note.textContent=m.hidden?"素材已隐藏":target?"按素材中心下方的底图预览合成 · 点击卡片放大":"未放入画面 · 可在无限画布中移动素材"
    reset()
  }
  direction.onchange=()=>{localStorage.setItem(pref(),direction.value);display()}
  function close(){
    const url=new URL(location.href)
    if(url.searchParams.has("relations")){
      url.searchParams.delete("relations")
      url.searchParams.delete("journal")
      history.replaceState(null,"",url)
    }
    historyUI.toggle(false)
    view.hidden=true;toggle.setAttribute("aria-checked","false")
    row.replaceChildren();strip.replaceChildren();last="";drag=null
  }
  let startOpen=new URLSearchParams(location.search).get("relations")==="1"
  board.refreshRelations=()=>{
    if(startOpen&&board.doc.objects.length&&board.images.get(board.doc.objects.at(-1).src)?.im?.naturalWidth){
      startOpen=false
      const doc=board.doc
      Promise.allSettled(doc.objects.map(o=>board.image(o.src))).then(()=>{
        if(board.doc===doc&&view.hidden){
          toggle.click()
          if(new URLSearchParams(location.search).get("journal")==="1")historyUI.toggle(true)
        }
      })
    }
    if(view.hidden)return
    if(project!==board.doc||(!board.doc.objects.length&&!board.doc.materialHistory?.length))return close()
    const key=JSON.stringify(board.doc.objects)+board.doc.materialHistory?.length
    const id=board.selected[0]
    if(selection!==id){
      selection=id
      const o=board.items[0]
      if(o)current=(isMaterial(o)?o:board.doc.objects.find(a=>isMaterial(a)&&sameSourceGroup(a,o)))?.id
      last=""
    }
    if(key!==last){last=key;display()}
  }
  toggle.onclick=()=>{
    if(!view.hidden)return close()
    project=board.doc;selection=board.selected[0]
    if(board.items[0]&&isMaterial(board.items[0]))current=selection
    view.hidden=false;toggle.setAttribute("aria-checked","true")
    board.refreshRelations()
  }
  document.addEventListener("keydown",e=>{
    if(view.hidden||e.target.closest("input,textarea,dialog"))return
    if(e.target===direction&&e.key!=="Escape"){e.stopImmediatePropagation();return}
    if(e.key==="Escape"){if(!historyUI.panel.hidden)historyUI.toggle(false);else{close();toggle.focus()}}
    else if(e.key==="ArrowLeft"||e.key==="ArrowRight"){
      const buttons=[...strip.querySelectorAll("button")]
      const i=buttons.findIndex(b=>b.getAttribute("aria-pressed")==="true")
      buttons[(i+(e.key==="ArrowLeft"?-1:1)+buttons.length)%buttons.length]?.click()
    }else if(["Delete","Backspace","ArrowUp","ArrowDown"].includes(e.key)){e.preventDefault()}
    else if(e.key==="+"||e.key==="=")scale(1.25)
    else if(e.key==="-")scale(.8)
    else return
    e.stopImmediatePropagation();e.preventDefault()
  },true)
  document.addEventListener("pointerdown",e=>{
    if(!view.hidden&&!e.target.closest(".material-version")&&!view.contains(e.target)&&!toggle.contains(e.target)&&!e.target.closest("#layers"))close()
  },true)
}
