// Work on the original pixels, independent of board zoom and subsequent drags.
function usable(o) {
  return o.src && !o.pending && !o.angle && !o.flipX && !o.flipY &&
    !o.shadowOf && !o.lightBase && !o.maskOriginal && !o.maskBase &&
    o.w>0 && o.h>0 && o.crop?.[0]===0 && o.crop[1]===0
}

function family(board,o) {
  if(!o?.stack || !o.originalSrc || !usable(o))return null
  const group=board.doc.objects.filter(a=>a.stack===o.stack && a.originalSrc===o.originalSrc && usable(a))
  const base=group.find(a=>a.base), layers=group.filter(a=>!a.base)
  return base && layers.length>=2 ? {base,layers} : null
}

function options({base,layers},o) {
  const choices=[]
  for(const [i,rear] of layers.entries()){
    for(const front of layers.slice(i+1)){
      if(o!==base && front!==o && rear!==o)continue
      const dx=Math.min(front.x+front.w,rear.x+rear.w)-Math.max(front.x,rear.x)
      const dy=Math.min(front.y+front.h,rear.y+rear.h)-Math.max(front.y,rear.y)
      const area=Math.min(front.w*front.h,rear.w*rear.h)
      choices.push({rear,front,score:Math.max(dx,0)*Math.max(dy,0)/area})
    }
  }
  return choices.sort((a,b)=>b.score-a.score)
}

// A completed object can be dragged or scaled. Reuse the original pixels,
// never a previous prediction as a measured part of a second completion.
function sourceOf(doc,o){
  const link=o.rearCompletion
  if(link)return link.result===o.src?link:null
  const saved=doc.materialHistory?.find(e=>e.id===o.id && !e.inherited && e.version?.[0]?.data)?.version[0].data
  if(!saved || !usable(saved) || saved.src===o.src || saved.originalSrc!==o.originalSrc || saved.stack!==o.stack)return null
  return {src:saved.src,crop:saved.crop}
}

const names={base:"基础补全",deep:"单图深修",pattern:"规律纹理",swatch:"同图花纹",reference:"同物件参考"}

function frameBox(context,box){
  const [l,t,r,b]=box
  context.save()
  context.lineWidth=Math.max(1,context.canvas.height/320)
  context.strokeStyle="#181f31"
  context.strokeRect(l,t,r-l,b-t)
  context.strokeStyle="#82fff0"
  context.setLineDash([context.lineWidth*3,context.lineWidth*2])
  context.strokeRect(l,t,r-l,b-t)
  context.restore()
}

// Positions are in the intrinsic pixels of the image, not the checkerboard.
function position(canvas,e,clamp){
  const r=canvas.getBoundingClientRect()
  const w=canvas.width,h=canvas.height,k=Math.min(r.width/w,r.height/h)
  const x=Math.round((e.clientX-r.left-r.width/2)/k+w/2)
  const y=Math.round((e.clientY-r.top-r.height/2)/k+h/2)
  if(!clamp && (x<0 || y<0 || x>w || y>h))return null
  return [Math.min(w,Math.max(0,x)),Math.min(h,Math.max(0,y))]
}

export function bindSavedRear({board,api,persist,url,checkpoint,changed,status,states,selected,choose}){
  const open=document.getElementById("r-saved-rear")
  const dlg=document.createElement("dialog")
  dlg.id="saved-rear"
  dlg.setAttribute("aria-labelledby","rear-title")
  dlg.innerHTML=`
    <header><strong id="rear-title">补全被挡部分</strong><select aria-label="后层与遮挡物"></select></header>
    <div class="rear-tools" role="group" aria-label="补全方式">
      <button id="rear-base" data-mode="base">基础补全</button>
      <button id="rear-deep" data-mode="deep">单图深修</button>
      <button id="rear-pattern" data-mode="pattern" hidden>规律纹理</button>
      <button id="rear-swatch" data-mode="swatch" hidden>同图花纹</button>
      <button id="rear-reference" data-mode="reference" hidden>同物件参考</button>
      <span class="rear-spacer"></span>
      <button id="rear-pick" title="在左图上拖框选取可见的花纹">框取花纹</button>
      <button id="rear-browse" aria-controls="rear-library" aria-expanded="false" hidden>画布参考层</button>
      <button id="rear-import" title="请使用同一物件另一角度的透明 PNG">导入参考 PNG</button>
      <input type="file" id="rear-file" accept="image/png,.png" hidden>
    </div>
    <div id="rear-library" aria-label="从画布选择同物件参考层" hidden></div>
    <div class="rear-compare">
      <figure><figcaption>当前图层</figcaption><div class="rear-window"><canvas></canvas></div></figure>
      <figure><figcaption>补全预览</figcaption><div class="rear-window"><canvas></canvas></div></figure>
    </div>
    <div class="rear-info"><p role="status"></p><button id="rear-zoom" aria-pressed="false">放大对照</button></div>
    <footer>
      <label><input type="checkbox" id="rear-join">衔接半透明边缘</label>
      <label><input type="checkbox" id="rear-mark">查看来源</label>
      <label class="rear-strength" hidden>花纹强度<input type="range" min="20" max="100" step="5" value="100"><output>100%</output></label>
      <button id="rear-cancel">取消</button><button id="rear-apply">应用到后层</button>
    </footer>`
  document.body.append(dlg)
  const el=s=>dlg.querySelector(s)
  const [before,after]=dlg.querySelectorAll("canvas")
  const [leftTitle,rightTitle]=dlg.querySelectorAll("figcaption")
  const menu=el("select"),note=el("p"),apply=el("#rear-apply"),join=el("#rear-join"),mark=el("#rear-mark")
  const pick=el("#rear-pick"),zoom=el("#rear-zoom"),file=el("#rear-file"),strength=el(".rear-strength input")
  const browse=el("#rear-browse"),library=el("#rear-library")
  const modes=Array.from(dlg.querySelectorAll("[data-mode]"))
  const controls=busy=>{
    for(const a of dlg.querySelectorAll("button:not(#rear-cancel),input"))a.disabled=busy
    menu.disabled=busy || pairs.length===1
    if(!busy && draft){
      join.disabled=!draft.versions[draft.mode].result.seam || draft.picking
      apply.disabled=mark.disabled=zoom.disabled=strength.disabled=draft.picking
      browse.disabled=el("#rear-import").disabled=draft.picking
    }
  }
  let ticket=0,pairs,origin,doc,draft,cache,drag
  const current=t=>t===ticket && dlg.open && doc===board.doc
  function fingerprint({rear,front}){
    return JSON.stringify([origin,rear,front].map(o=>[board.doc.objects.indexOf(o),o]))
  }
  function valid(t,pair,key){
    if(!current(t))return false
    if(key!==fingerprint(pair)||board.batchBusy||[origin,pair.front,pair.rear].some(o=>states.get(o)?.running)){
      throw Error("图层已变化，请关闭后重试。")
    }
    return true
  }
  async function upload(src,crop){
    if(!cache.has(src)){
      const job=fetch(src).then(r=>{
        if(!r.ok)throw Error("找不到原始素材，当前图层未改动。")
        return r.blob()
      }).then(blob=>api("upload",blob))
      cache.set(src,job)
    }
    const a=await cache.get(src)
    if(a.width!==crop[2]||a.height!==crop[3])throw Error("素材尺寸与原始图层不一致，请改用原图框选。")
    return a.source
  }
  async function part(o){
    const base=origin,prior=sourceOf(doc,o)
    const x=Math.round((o.x-base.x)*base.crop[2]/base.w)
    const y=Math.round((o.y-base.y)*base.crop[3]/base.h)
    const a={id:await upload(o.src,o.crop),x,y}
    if(prior)a.seed={id:await upload(prior.src,prior.crop),x:x-(prior.dx||0),y:y-(prior.dy||0)}
    return a
  }
  async function load(id){
    const im=new Image()
    im.src=url(id)
    await im.decode()
    return im
  }
  async function version(result){
    const key=(result.reference||result.dispute)?.mask
    const [strict,joined,mask]=await Promise.all([load(result.id),load(result.joined),key?load(key):null])
    return {result,strict,joined,mask}
  }
  function magnify(on){
    zoom.setAttribute("aria-pressed",String(on))
    zoom.textContent=on?"缩回对照":"放大对照"
    for(const canvas of [before,after]){
      canvas.style.transformOrigin="50% 50%"
      canvas.style.transform=on?"scale(2.5)":"none"
    }
  }
  for(const pane of dlg.querySelectorAll(".rear-window")){
    pane.addEventListener("pointermove",e=>{
      if(zoom.getAttribute("aria-pressed")!=="true")return
      const r=pane.getBoundingClientRect()
      const anchor=(e.clientX-r.left)/r.width*100+"% "+(e.clientY-r.top)/r.height*100+"%"
      before.style.transformOrigin=after.style.transformOrigin=anchor
    })
  }
  zoom.onclick=()=>magnify(zoom.getAttribute("aria-pressed")!=="true")
  function render(box){
    const {mode,versions,picking,observed,old}=draft
    const active=versions[mode],base=versions.base,{result}=active
    const {w,h,dx,dy,added,seam,resume}=result
    const joined=join.checked && !!seam
    const image=v=>join.checked?v.joined:v.strict
    const left=before.getContext("2d"),right=after.getContext("2d")
    const [ox,oy]=resume||[0,0]
    const leftImage=picking?observed:mode==="base"?old:image(base)
    const lx=picking?0:mode==="base"?-ox:base.result.dx
    const ly=picking?0:mode==="base"?-oy:base.result.dy
    const x=Math.min(dx,lx),y=Math.min(dy,ly)
    before.width=after.width=Math.max(dx+w,lx+leftImage.naturalWidth)-x
    before.height=after.height=Math.max(dy+h,ly+leftImage.naturalHeight)-y
    left.drawImage(leftImage,lx-x,ly-y)
    right.drawImage(image(active),dx-x,dy-y)
    if(box && picking)frameBox(left,box)
    if(!picking && mode==="swatch")frameBox(left,result.box)
    leftTitle.textContent=picking?"框取一块看得清的花纹":mode==="base"?"当前图层":"基础补全"
    rightTitle.textContent=names[mode]+(mark.checked?" · 来源":" · 预览")
    let text=added.toLocaleString()+" 个新增像素"+(joined?"，另衔接 "+seam.toLocaleString()+" 个边缘像素。":"，保留原边缘。")
    if(mode==="base")text=(resume?"从最初拆分的图层重新计算。":"")+text
    if(mode==="swatch")text="虚线框是取样位置。花纹按可见部分推测，无法确定原来的图案。"
    if(mode==="pattern")text="根据可见图案的间距续接。请核对边缘和走向。"
    if(mode==="deep")text="分别参考周围场景和物件自身推测细节。请检查轮廓与颜色。"
    if(mode==="reference")text="已对齐同物件参考图。无法匹配的地方仍由单图推测。"
    if(mark.checked && !picking){
      // The overlay is built on a view-only canvas. The saved asset is
      // always one of the original PNGs, never the displayed pixel buffer.
      const buffer=document.createElement("canvas")
      buffer.width=w;buffer.height=h
      const ctx=buffer.getContext("2d",{willReadFrequently:true})
      ctx.drawImage(observed,-dx,-dy)
      const initial=ctx.getImageData(0,0,w,h).data
      let flags
      if(active.mask){
        ctx.clearRect(0,0,w,h);ctx.drawImage(active.mask,0,0)
        flags=ctx.getImageData(0,0,w,h).data
      }
      const b=right.getImageData(dx-x,dy-y,w,h),data=b.data
      for(let i=0;i<data.length;i+=4){
        if(data[i+3]<=initial[i+3])continue
        const hot=flags?.[i]>127
        data[i]=hot?(result.reference?20:231):242
        data[i+1]=hot?(result.reference?193:55):151
        data[i+2]=hot?(result.reference?165:99):59
      }
      right.putImageData(b,dx-x,dy-y)
      text="原色为可见部分，橙色为推测补全。"
      if(result.reference)text+="青绿为参考图参与的区域。"
      if(result.dispute){
        if(join.checked?result.dispute.used:result.dispute.strictUsed)text+="玫红为两次推测分歧较大的区域。"
        text+="两次推测一致也可能出错。"
      }
    }
    if(picking)text="在左侧可见图案上拖出矩形，每边 12 到 240 像素。松开即可预览。"
    note.textContent=text
  }
  function showLibrary(on){
    library.hidden=!on
    browse.setAttribute("aria-expanded",String(on))
  }
  browse.onclick=()=>showLibrary(library.hidden)
  function referenceChoices(pair){
    library.replaceChildren()
    const seen=new Set([pair.rear.src,pair.front.src,origin.src,origin.originalSrc])
    for(const o of doc.objects){
      if(!o.src || o.pending || o.base || o.shadowOf || o.hidden || seen.has(o.src) ||
         o.stack===origin.stack || o.originalSrc===origin.originalSrc)continue
      seen.add(o.src)
      const button=document.createElement("button"),thumb=new Image()
      thumb.src=o.src;thumb.alt="";thumb.loading="lazy"
      button.title=o.name
      button.append(thumb,document.createTextNode(o.name))
      button.onclick=()=>{
        const src=o.src
        showLibrary(false)
        compute("reference","正在核对画布里的同物件参考层…",async d=>{
          const im=(await board.image(src)).im
          const reference=await upload(src,[0,0,im.naturalWidth,im.naturalHeight])
          if(draft!==d || !dlg.open || src!==o.src || !doc.objects.includes(o))throw Error("参考图层已变化，请重新选择。")
          return api("segment",{...d.request,reference})
        })
      }
      library.append(button)
    }
    browse.hidden=!library.children.length
  }
  function select(mode){
    showLibrary(false)
    drag=null
    draft.mode=mode
    draft.picking=false
    before.classList.remove("sampling")
    pick.textContent="框取花纹"
    const {versions}=draft
    for(const button of modes){
      const name=button.dataset.mode
      button.hidden=name!=="deep" && !versions[name]
      button.setAttribute("aria-pressed",String(name===mode))
    }
    el(".rear-strength").hidden=mode!=="swatch"
    if(mode==="swatch"){
      strength.value=Math.round(versions.swatch.result.strength*100)
      el("output").textContent=strength.value+"%"
    }
    controls(false)
    render()
  }
  async function compute(mode,message,generate){
    if(!draft || pick.disabled)return
    showLibrary(false)
    const t=++ticket,{pair,key}=draft
    controls(true)
    note.textContent=message
    try{
      if(!valid(t,pair,key))return
      let result=await generate(draft)
      if(!valid(t,pair,key))return
      if(mode==="swatch"){
        result={...draft.versions.base.result,...result}
      }
      const candidate=await version(result)
      if(!valid(t,pair,key))return
      draft.versions[mode]=candidate
      select(mode)
    }catch(e){
      if(current(t)){
        if(draft.picking){drag=null;controls(false);render()}
        else select(draft.mode)
        note.textContent=e.message
      }
    }
  }
  for(const button of modes)button.onclick=()=>{
    if(!draft)return
    const mode=button.dataset.mode
    if(draft.versions[mode])return select(mode)
    if(mode==="deep"){
      compute(mode,"正在分别检查周围场景和物件纹理…",
        d=>api("segment",{...d.request,deep:true}))
    }
  }
  el("#rear-import").onclick=()=>file.click()
  file.onchange=()=>{
    const png=file.files?.[0]
    file.value=""
    if(!png || !draft || !dlg.open)return
    compute("reference","正在核对参考图里的物件、角度和可见部分…",async d=>{
      const uploaded=await api("upload",png)
      if(draft!==d || !dlg.open)throw Error("请重新选择参考图。")
      return api("segment",{...d.request,reference:uploaded.source})
    })
  }
  const sample=(box,amount)=>compute("swatch","正在按取样区域的图案和明暗续接…",d=>{
    const rear=d.request.rear
    const {id,joined,dx,dy,w,h}=d.versions.base.result
    return api("segment",{action:"saved_swatch",layer:{id,joined,dx,dy,w,h},
      rear:rear.seed?.id||rear.id,box,strength:amount})
  })
  strength.oninput=()=>{el("output").textContent=strength.value+"%"}
  strength.onchange=()=>sample(draft.versions.swatch.result.box,+strength.value/100)
  pick.onclick=()=>{
    if(draft.picking)return select(draft.previous)
    draft.previous=draft.mode
    select("base")
    draft.picking=true
    magnify(false)
    mark.checked=false
    controls(false)
    before.classList.add("sampling")
    pick.textContent="取消取样"
    render()
  }
  before.onpointerdown=e=>{
    if(!draft?.picking || pick.disabled || e.button!==0 || drag)return
    const a=position(before,e,false)
    if(!a)return
    before.setPointerCapture(e.pointerId)
    drag={a,pointer:e.pointerId}
  }
  const rectangle=e=>{
    const [x,y]=position(before,e,true),[u,v]=drag.a
    return [Math.min(x,u),Math.min(y,v),Math.max(x,u),Math.max(y,v)]
  }
  before.onpointermove=e=>{
    if(drag?.pointer===e.pointerId)render(rectangle(e))
  }
  before.onpointercancel=()=>{drag=null;if(draft?.picking)render()}
  before.onpointerup=e=>{
    if(drag?.pointer!==e.pointerId)return
    const box=rectangle(e)
    drag=null
    render(box)
    sample(box,1)
  }
  async function preview(){
    const t=++ticket,pair=pairs[menu.selectedIndex],key=fingerprint(pair)
    const {rear,front}=pair
    draft=drag=null
    showLibrary(false)
    browse.hidden=true
    controls(true)
    magnify(false)
    pick.textContent="框取花纹"
    before.classList.remove("sampling")
    for(const b of modes){
      b.hidden=!["base","deep"].includes(b.dataset.mode)
      b.setAttribute("aria-pressed","false")
    }
    el(".rear-strength").hidden=true
    mark.checked=false
    leftTitle.textContent="当前图层"
    rightTitle.textContent="补全预览"
    note.textContent="正在对照原图，推测被挡住的部分…"
    before.width=after.width=1
    try{
      const old=(await board.image(rear.src)).im
      if(!valid(t,pair,key))return
      before.width=old.naturalWidth;before.height=old.naturalHeight
      before.getContext("2d").drawImage(old,0,0)
      const [src,f,r]=await Promise.all([upload(origin.originalSrc,origin.crop),part(front),part(rear)])
      if(!valid(t,pair,key))return
      const request={action:"saved_rear",src,front:f,rear:r}
      const result=await api("segment",{...request,materials:true})
      if(!valid(t,pair,key))return
      request.reuse=result.reuse
      const [base,observed]=await Promise.all([version(result),r.seed?load(r.seed.id):old])
      const versions={base}
      for(const [name,choice] of Object.entries(result.materials||{})){
        if(name==="pattern" || name==="swatch")versions[name]=await version({...result,...choice})
      }
      if(!valid(t,pair,key))return
      draft={pair,key,old,observed,versions,request}
      referenceChoices(pair)
      join.checked=!!result.seam
      select("base")
    }catch(e){
      if(current(t)){note.textContent=e.message;menu.disabled=pairs.length===1}
    }
  }
  open.onclick=async()=>{
    const o=selected(),group=family(board,o)
    if(!group || board.batchBusy)return
    origin=group.base;doc=board.doc;pairs=options(group,o)
    if(!pairs.length)return
    cache=new Map()
    menu.replaceChildren(new Option("正在核对原图位置…"))
    controls(true);menu.disabled=true;mark.checked=false;join.checked=false
    note.textContent="正在核对原图里的遮挡关系…"
    dlg.showModal()
    const t=++ticket
    if(pairs.length>1 && group.layers.length<=8){
      // The front may now sit over an entirely different object on the board.
      // Rank in the original image; keep manual selection on older services.
      try{
        const [src,...layers]=await Promise.all([upload(origin.originalSrc,origin.crop),
          ...group.layers.map(o=>part(o).catch(()=>null))])
        if(!current(t))return
        const rank=await api("segment",{action:"saved_pairs",src,layers})
        if(!current(t))return
        for(const p of pairs){
          const row=rank.find(a=>group.layers[a.rear]===p.rear && group.layers[a.front]===p.front)
          p.contact=row?.contact||0
          p.priority=row?.priority||0
        }
        pairs.sort((a,b)=>b.priority-a.priority||b.contact-a.contact)
      }catch{if(!current(t))return}
    }
    menu.replaceChildren(...pairs.map(({rear,front,contact},i)=>new Option(
      "补全 "+rear.name+"  ·  被 "+front.name+" 遮挡"+(contact?"  ·  原图相接":""),String(i))))
    preview()
  }
  menu.onchange=preview
  join.onchange=mark.onchange=()=>render()
  el("#rear-cancel").onclick=()=>dlg.close()
  dlg.onclose=()=>{
    ticket++
    draft=cache=origin=doc=pairs=drag=null
    library.replaceChildren()
    file.value=""
    before.width=after.width=1
  }
  apply.onclick=async()=>{
    if(!draft || apply.disabled)return
    const t=ticket,{mode,versions,pair,key}=draft,{rear}=pair
    const {result}=versions[mode]
    controls(true)
    try{
      if(!valid(t,pair,key))return
      const a=await persist(board,join.checked?result.joined:result.id)
      if(!valid(t,pair,key))return
      if(a.width!==result.w||a.height!==result.h)throw Error("保存后的尺寸不一致，已保留原图层。")
      const sx=rear.w/rear.crop[2],sy=rear.h/rear.crop[3]
      const [ox,oy]=result.resume||[0,0]
      const original=sourceOf(doc,rear)||rear
      const rearCompletion={src:original.src,crop:original.crop.slice(),result:a.url,mode,dx:result.dx,dy:result.dy}
      checkpoint()
      Object.assign(rear,{x:rear.x+(ox+result.dx)*sx,y:rear.y+(oy+result.dy)*sy,
        w:a.width*sx,h:a.height*sy,asset:a.id,src:a.url,crop:[0,0,a.width,a.height],rearCompletion})
      states.delete(rear)
      dlg.close()
      board.select([rear.id]);choose("move");changed()
      status("已应用"+names[mode]+" · "+rear.name+" · ⌘Z 撤销")
    }catch(e){
      if(current(t)){note.textContent=e.message;controls(false)}
    }
  }
  return (o,s)=>{
    open.hidden=!!(s.pair||s.draft)||!family(board,o)
    open.disabled=!!(s.running||board.batchBusy)
  }
}
