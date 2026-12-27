import {canPatch,patchLayer,geometry as patchGeometry} from "./patch-layer.js?v=4"
import {maskEditor} from "./mask-editor.js"
import {bindLighting} from "./lighting-controls.js"
import {bindPhotos} from "./multiphoto.js?v=ming-direct1"
import {bounds, uid} from "./board.js"
import {selectedScene} from "./scenes.js"
import {request} from "./projects.js"
import {bindSavedRear} from "./saved-rear.js?v=4-note1"

const $ = id => document.getElementById(id)
async function api(route, body) {
  const r = await fetch("/precision/api/" + route, body ? {
    method: "POST", headers: {"X-LayerLab":"local"},
    body: body instanceof Blob ? body : JSON.stringify(body)
  } : {})
  if (!r.ok) throw Error((await r.json().catch(()=>null))?.error || "精修服务不可用，请用「打开分层工作台.command」启动。")
  return route === "psd" ? r.blob() : r.json()
}

function region(items) {
  const b = bounds(items)
  const w = Math.max(16, Math.ceil(b.w-1e-7)), h = Math.max(16, Math.ceil(b.h-1e-7))
  if (w*h>24000000 || Math.max(w,h)>12000)
    throw Error("范围超过精修上限，请选取较小的图组或画框。")
  return {x:b.x,y:b.y,w,h}
}

// Rasterize transforms in document pixels, independent of viewport zoom.
// The base spans the full document so brush coordinates and PSD dimensions agree.
async function raster(board, item, rect) {
  await board.image(item.src)
  const c = document.createElement("canvas")
  c.width=rect.w; c.height=rect.h
  board.paint(c.getContext("2d"),item,item.x-rect.x,item.y-rect.y,1)
  const blob=await new Promise(resolve=>c.toBlob(resolve))
  if (!blob) throw Error("无法读取图层像素")
  return (await api("upload",blob)).source
}

async function nativeSource(board,o,s){
  const {im}=await board.image(o.src)
  const b=bounds([o])
  const w=o.crop?.[2]||im.naturalWidth,h=o.crop?.[3]||im.naturalHeight
  const native=!o.angle && Math.min(w,h)>=16
  const item=native?{...o,x:0,y:0,w,h}:o
  const rect=region([item])
  s.sx=rect.w/b.w;s.sy=rect.h/b.h
  return raster(board,item,rect)
}

async function prepare(board, items, area, title) {
  if (!items.length || items.length>64) throw Error("请选择 1 至 64 个图层")
  if (items.some(o=>o.pending)) throw Error("请等待拆分完成")
  const layers=[]
  for(const o of items) {
    const base = !layers.length
    const r = base ? area : region([o])
    const x = Math.round(r.x-area.x), y = Math.round(r.y-area.y)
    const id = await raster(board,o,r)
    layers.push({id,ref:o.id,x,y,ox:x,oy:y,w:r.w,h:r.h,base,name:o.name,hidden:!!o.hidden})
  }
  const bottom=items[0]
  let source=layers[0].id
  if(bottom.originalSrc && bottom.base && !bottom.angle && !bottom.flipX && !bottom.flipY) {
    source=await raster(board,{...bottom,src:bottom.originalSrc,crop:null},area)
  }
  if(bottom.labCoverage && bottom.labRaster===layers[0].id) layers[0].covered=bottom.labCoverage
  return {width:area.w,height:area.h,title,layers,source,session:uid()}
}

async function persist(board, id) {
  const response=await fetch("/precision/asset/"+id)
  if(!response.ok) throw Error("素材读取失败，原画布未更改")
  const form=new FormData()
  form.set("image",await response.blob(),"layer.png")
  const asset=await request("/studio/assets",{method:"POST",body:form})
  await board.image(asset.url,true)
  return asset
}

export function bindPrecision({board,store,status,checkpoint,changed,attempt,download,filename,dismiss,changePanel,enabled}) {
  // Copy verified PNGs into normal persistent canvas storage before committing.
  board.cleanMing=async (job,separateCopy=false,cooperation=false)=>{
    const report=await api("clean",{job,separateCopy,cooperation})
    if(!report.applied)return report
    const images=await Promise.all(report.images.map(async layer=>{
      const asset=await persist(board,layer.id)
      return {name:layer.name,url:asset.url,asset:asset.id}
    }))
    return {...report,images}
  }
  async function savePSD(items,area,title){
    if(!items.length) throw Error("没有可导出的图层")
    status("正在生成分层 PSD…")
    const data=await prepare(board,items,area,title)
    const url=URL.createObjectURL(await api("psd",data))
    download(url,title+".psd")
    setTimeout(()=>URL.revokeObjectURL(url),60000)
    status("已导出 "+items.length+" 层 PSD，包含隐藏图层")
  }
  $("save-psd").onclick=attempt(async()=>{
    const items=board.currentFrame ? board.members(board.currentFrame) : board.doc.objects
    if(!items.length) throw Error("没有可导出的图层")
    await savePSD(items,region(items),board.currentFrame?.name || store.project.name)
  })
  $("scene-psd").onclick=attempt(async()=>{
    const scene=selectedScene(board)
    if(!scene) throw Error("请先选中同一画面内的图层。")
    await savePSD(scene.layers,region([scene.base]),scene.name)
  })

  const r=k=>$("r-"+k), url=id=>"/precision/asset/"+id
  const states=new WeakMap()
  let tool="pick", drag, targets="", renderedDoc, displayed, swatch=0
  const renderGroups=bindPhotos({board,state,run,scan,extract,status,checkpoint,changed,changePanel,move:()=>choose("move"),
    async exportGroup(items,name){
      const base=items.find(o=>o.base)
      const sx=base?.crop&&!base.angle?base.crop[2]/base.w:1
      const sy=base?.crop&&!base.angle?base.crop[3]/base.h:1
      const scaled=items.map(o=>({...o,x:o.x*sx,y:o.y*sy,w:o.w*sx,h:o.h*sy}))
      const data=await prepare(board,scaled,region(scaled),name)
      const href=URL.createObjectURL(await api("psd",data))
      download(href,name.replace(/\.[^.]+$/,"")+".psd")
      setTimeout(()=>URL.revokeObjectURL(href),60000)
      status("已导出 "+name+" · "+items.length+" 层")
    }
  })
  const active=()=>!$("refine").hidden
  const selected=()=>board.items.length===1?board.items[0]:null
  const showSavedRear=bindSavedRear({board,api,persist,url,checkpoint,changed,status,states,selected,choose})
  r("img").addEventListener("load",()=>{if(active())board.draw()})
  const grid=document.createElement("canvas")
  grid.width=grid.height=20
  const tile=grid.getContext("2d")
  tile.fillStyle="#edf0f4";tile.fillRect(0,0,20,20)
  tile.fillStyle="#d7dce3";tile.fillRect(0,0,10,10);tile.fillRect(10,10,10,10)
  function state(o){
    const key=[o.src,o.w,o.h,o.angle,o.flipX,o.flipY,o.crop].join()
    if(states.get(o)?.key!==key) states.set(o,{key,points:[],variant:0})
    return states.get(o)
  }
  const btn=(label,fn,image)=>{
    const b=document.createElement("button")
    b.textContent=label;b.onclick=fn
    if(image){const im=new Image();im.src=image;b.prepend(im)}
    return b
  }
  function choose(t){tool=t;board.draw()}
  $("precision-step").onclick=()=>{changePanel("refine");choose("pick")}
  for(const b of r("tools").children)b.onclick=()=>choose(b.dataset.tool)
  function showChoices(s){
    const validate=()=>{
      const n=s.choices?.filter(a=>a.checked).length||0
      r("batch").disabled=!n||n>8||s.running||!!s.pair
      r("batch").textContent=n&&n<=8?"提取 "+n+" 项并补背景":"请勾选 1–8 个物件"
    }
    validate()
    r("choices").replaceChildren()
    for(const [i,a] of (s.choices||[]).entries()){
      const label=document.createElement("label"), c=document.createElement("input"), im=new Image()
      c.type="checkbox";c.checked=a.checked;c.onchange=()=>{a.checked=c.checked;validate()}
      im.src=url(a.thumb);label.append(c,im,a.name);r("choices").append(label)
    }
    r("batch").hidden=!s.choices?.length
  }
  let alternative=false,segReady=false,pcReady=false,modelsChecked=false,checking=false,retryAfter=0
  // The main studio can open before the optional precision service is ready.
  async function checkModels(){
    if(modelsChecked||checking||Date.now()<retryAfter)return
    checking=true
    try{
      const data=await api("health")
      alternative=data.detailMatte===true
      segReady=data.segRefiner===true;pcReady=data.pcNet===true;modelsChecked=true
      for(const option of r("pair-mode").options){
        if(["both","seg","hybrid","restore","parts"].includes(option.value))option.disabled=!segReady
      }
      board.draw()
    }catch{
      retryAfter=Date.now()+3000
    }finally{checking=false}
  }
  board.refineRender=()=>{
    checkModels()
    const o=selected(), all=board.doc.objects.filter(a=>!a.hidden)
    const key=board.doc.objects.map(a=>[a.id,a.src,a.name,a.sourceGroup||a.stack,a.hidden,a.cleanupPending,a.cleanupNote].join()).join("|")+o?.id
    if(key!==targets||renderedDoc!==board.doc){
      renderedDoc=board.doc
      targets=key
      const refs=all.filter(a=>a!==o&&a.src&&!a.pending&&!a.shadowOf)
      const menu=r("canvas-ref")
      menu.hidden=!refs.length
      menu.replaceChildren(new Option("从画布选择同物件参考层…",""),
        ...refs.map(a=>new Option(a.name,a.id)))
      renderGroups()
      r("targets").replaceChildren(...all.map(a=>{
        const b=btn("",()=>board.select([a.id]),a.src)
        b.title=a.name;b.setAttribute("aria-label",a.name);b.classList.toggle("active",a===o);return b
      }))
    }
    const pairing=!!(o&&state(o).pair)
    if(pairing&&tool!=="move")tool="box"
    for(const b of r("tools").children){
      b.disabled=pairing&&!["box","move"].includes(b.dataset.tool)
      b.classList.toggle("active",tool===b.dataset.tool)
    }
    r("focus").hidden=!o
    if(!o){r("hint").textContent="直接在任意图片上操作，或点缩略图切换。";return}
    const s=state(o)
    r("hint").textContent=o.name+" · "+(s.message||({move:"拖动图层到其他图片",pick:"点击物体，继续点击可补选",box:"在图片上拖框",minus:"点击需要排除的位置",touch:"涂抹要修补的区域"})[tool])
    if(displayed!==s){
      displayed=s;showChoices(s);r("name").value=s.draft?.name||o.name
      if(o.lighting&&!s.running){
        r("color").value=o.lighting.amount;r("alpha").value=o.lighting.opacity;r("direction").value=o.lighting.direction
      }
    }
    const map=s.pair?.showSource&&!s.pair.pickPart&&s.draft?.detail?.mapId
    const src=s.draft?url(map||s.draft.id):o.src
    if(r("img").getAttribute("src")!==src)r("img").src=src
    r("engineRow").hidden=!s.draft&&tool!=="touch"
    r("selection").hidden=!s.draft
    const glass=s.matte?.startsWith("glass")||false
    const fine=s.matte==="fine"||s.matte==="detail"
    r("fine").textContent=fine?"切回常规修边":"毛发与细边"
    r("glass").textContent=glass?"切回常规修边":"玻璃透光"
    r("fine").setAttribute("aria-pressed",String(fine))
    r("glass").setAttribute("aria-pressed",String(glass))
    r("matte-note").hidden=!glass
    r("alt-wrap").hidden=!alternative||!(glass||fine)
    if(!s.running)r("alt").checked=s.matte==="detail"||s.matte==="glass-detail"
    for(const el of ["glass","fine","commit","alt"])r(el).disabled=!!s.running
    r("variant").disabled=s.running||!(s.draft?.variants>1)
    r("radius").hidden=tool!=="touch"
    r("clear").disabled=!!s.running||(!s.draft&&!s.choices)
    r("patch").hidden=!canPatch(o,board)
    r("patch").disabled=!!s.running
    r("local").disabled=!!(o.shadowOf||o.lightBase||s.running)
    showSavedRear(o,s)
    const rearButton=r("saved-rear")
    if(!rearButton.hidden){
      const missing=[!segReady&&"SegRefiner",!pcReady&&"PCNet"].filter(Boolean)
      const unavailable=modelsChecked&&missing.length>0
      rearButton.disabled=rearButton.disabled||unavailable
      rearButton.textContent=unavailable?"补全需安装 "+missing.join(" 和 "):"补全被挡部分"
      rearButton.title=unavailable?"请按精修服务文档的「可选权重」配置模型，完成后刷新页面。":""
    }
    r("source").hidden=!o.originalSrc
    r("unlight").hidden=!o.lightBase
    r("light").disabled=!!o.shadowOf||!!s.running
    r("mask").hidden=!!o.shadowOf||!!o.lightBase||(!s.draft&&(!o.crop||o.base||o.angle||o.flipX||o.flipY))
    const pair=s.pair, result=s.draft
    r("seg-wrap").hidden=!segReady||!!pair
    r("seg").disabled=!!s.running||!!result?.maskOriginal
    if(!s.running)r("seg").checked=!!result?.segRefiner
    r("pair").hidden=!pcReady
    r("pair").disabled=!!s.running
    r("part-start").hidden=!pcReady||!segReady||!!pair
    r("part-start").disabled=!!s.running
    r("pair").textContent=pair?"返回前景选区":"框选后方物体 · 遮挡补全"
    r("pair-options").hidden=!pair
    const parts=pair?.mode==="parts", part=parts&&result?.accessory
    r("parts").hidden=!parts
    r("part-preview").hidden=!part
    if(part){
      if(r("part-img").getAttribute("src")!==url(part.id))r("part-img").src=url(part.id)
      if(document.activeElement!==r("part-name"))r("part-name").value=part.name
    }
    r("part-box").disabled=r("part-auto").disabled=r("part-name").disabled=!!s.running
    r("part-box").textContent=pair?.pickPart?"取消框选配件":"框选配件"
    r("part-box").setAttribute("aria-pressed",String(!!pair?.pickPart))
    r("contact-wrap").hidden=!parts&&pair?.mode!=="restore"
    r("bridge-wrap").hidden=r("contact-wrap").hidden
    r("bridge").disabled=!!s.running||!!pair?.pickPart
    r("bridge").checked=!!pair?.bridge
    renderDetail(pair,result,s)
    r("contact").checked=pair?.contact!==false
    r("contact").disabled=!!s.running
    r("pair-mode").disabled=!!s.running
    if(pair&&!s.running)r("pair-mode").value=pair.mode
    r("material").hidden=!!pair
    r("commit").disabled=!!s.running||!!(pair&&(!pair.box||pair.pickPart||pair.mode!==result?.pairMode||(parts&&!part)))
    r("commit").textContent=parts?"拆出前景、配件、后层和背景":pair?"拆出前景、后层和背景":"提为独立图层并补背景"
    r("scan").disabled=!!s.running||!!pair
    r("classic").hidden=!!pair||!s.choices||!!(s.choices.length&&!s.choices[0].expanded)
    r("classic").disabled=!!s.running
    r("choices").hidden=!!pair
    r("batch").hidden=!!pair||!s.choices?.length
    if(pair){r("variant").disabled=true;r("batch").disabled=true}
    r("mask").disabled=!!s.running||!!pair
    let label=""
    if(pair){
      if(!s.message)r("hint").textContent=tool==="move"?"点击「框选」继续选择后方物体。":"在原图上拖框选后方物体。重画框可更换目标。"
      label=pair.box?"当前预览后层。":"已锁定前景，请框选后方物体。"
      if(pair.box&&result?.pcNet){
        const pc=result.pcNet
        if(["restore","parts"].includes(result.pairMode)){
          if(result.combined===0){
            label="未找到可补全的缺口。请核对前后顺序，重新框住后方物体露出的部分。"
          }else if(result.detail){
            label=""
          }else if(result.bridge){
            label+=result.bridge.changed?"已续接遮挡区域，取消勾选可对比。隐藏部分为推测。":"未找到足够的结构依据，保留原结果。"
          }else label+=result.restoration.fallback?"选区较大，已沿用协同结果。":"纹理续接 "+result.restoration.repainted+" 像素。"
          if(pair.contact!==false)label+="拆分时尝试清理接触阴影，物体下方有深色物件时建议关闭。"
        }else label+=result.pairMode==="hybrid"?"协同推测补全 "+result.combined+" 像素，请检查边界。":pc.content?"推测补全 "+pc.hidden+" 像素，请检查轮廓。":"没有可信的补全区域，保留可见部分。"
        if(pc.order==="reverse")label+="模型推断顺序相反，请核对前后层。"
        if(pc.order==="unclear")label+="遮挡顺序不确定，按你的选择分层。"
      }
      if(pair.box&&result?.pairMode==="sequential")label+="先补绘前景原位，再提取后层。"
      if(parts){
        if(pair.pickPart)label="请在原图上框住一个配件。"
        else if(!pair.box)label=pair.accessoryBox?"配件框已记录，请框选后方物体。":"框选后方物体后自动找一个配件，也可以先点「框选配件」。"
        else if(!part)label="请点「框选配件」，或切换其他模式。"
        else label=(part.score==null?"已框选配件。":"已自动选择「"+part.name+"」，可重新框选。")+label
        if(!s.message)r("hint").textContent=label.split("。")[0]
      }
    }
    if(result?.segRefiner&&!pair)label="SegRefiner 已运行。取消勾选可还原。"
    if(result?.maskOriginal&&!pair)label="已编辑蒙版。重新选取后可再精修轮廓。"
    r("model-note").textContent=label
    r("model-note").hidden=!label
  }
  board.refineOverlay=ctx=>{
    if(!active())return
    const o=selected()
    if(!o)return
    const s=state(o), p=board.screen(bounds([o])), z=board.camera.z
    ctx.save();ctx.translate(p.x,p.y);ctx.scale(z,z);ctx.lineWidth=2/z;ctx.strokeStyle=board.theme.accent
    if(s.draft){
      const l=s.draft
      const solo=s.pair?.solo&&!s.pair.pickPart&&l.pairMode===s.pair.mode
      if(solo){
        ctx.save();ctx.scale(1/z,1/z)
        ctx.fillStyle=swatch%4?r("preview").style.backgroundColor:ctx.createPattern(grid,"repeat")
        const b=bounds([o])
        ctx.fillRect(0,0,b.w*z,b.h*z)
        ctx.restore()
      }
      const img=r("img")
      if(img.complete&&img.naturalWidth){
        ctx.globalAlpha=solo||s.pair?.showSource?1:.62
        ctx.drawImage(img,l.x/s.sx,l.y/s.sy,l.w/s.sx,l.h/s.sy)
        ctx.globalAlpha=1
      }
      ctx.strokeRect(l.x/s.sx,l.y/s.sy,l.w/s.sx,l.h/s.sy)
    }
    for(const [x,y,add] of s.pair?.solo?[]:s.points){
      ctx.beginPath();ctx.arc(x,y,5/z,0,7);ctx.fillStyle=add?board.theme.accent:"#ec583d";ctx.fill()
    }
    if(drag?.o===o){
      const [x,y]=drag.path[0], [u,v]=drag.path.at(-1)
      if(tool==="box"||s.pair)ctx.strokeRect(x,y,u-x,v-y)
      if(tool==="touch"){
        ctx.lineWidth=+r("radius").querySelector("input").value*2;ctx.lineCap="round";ctx.globalAlpha=.45
        ctx.beginPath();ctx.moveTo(x,y);for(const a of drag.path)ctx.lineTo(...a);ctx.stroke()
      }
    }
    ctx.restore()
  }
  async function run(o,fn,owner=o,resume){
    if(!o)return status("请先选中一张图片",true)
    const s=state(o)
    if(s.running)return
    s.running=true;s.message="处理中，可切换到其他图片";board.draw()
    const check=()=>{if(!board.doc.objects.includes(owner)||state(o)!==s)throw Error("图片已改变，请重试")}
    try{
      s.src ||= await nativeSource(board,o,s)
      if(resume)await resume();else check()
      await fn(s,check)
      s.message=""
      return true
    }catch(e){s.message=e.message;status(e.message,true);return false}
    finally{s.running=false;displayed=null;board.draw()}
  }
  function segment(o,config){
    return run(o,async(s,check)=>{
      const matte=config.matte??(s.draft?s.matte:"standard")??"standard"
      const segRefiner=config.segRefiner??!!(s.draft&&s.segRefiner)
      const draft=await api("segment",{src:s.src,...config,matte,segRefiner,
        points:config.points.map(([x,y,v])=>[Math.round(x*s.sx),Math.round(y*s.sy),v]),
        box:config.box?.map((v,i)=>Math.round(v*(i%2?s.sy:s.sx)))})
      check()
      draft.name=s.draft?.name||o.name.replace(/\.[^.]+$/,"")+" · 素材"
      Object.assign(s,config,{draft,matte,segRefiner})
    })
  }
  const local=(e,o)=>{
    const b=bounds([o]),p=board.world(board.local(e))
    return [Math.max(0,Math.min(Math.ceil(b.w)-1,Math.floor(p.x-b.x))),Math.max(0,Math.min(Math.ceil(b.h)-1,Math.floor(p.y-b.y)))]
  }
  board.el.addEventListener("pointerdown",e=>{
    if(!active()||!enabled()||tool==="move"||board.space||e.button||e.shiftKey||e.metaKey||e.ctrlKey)return
    const o=board.hit(board.world(board.local(e)))
    if(!o||o.pending||state(o).running)return
    if(selected()&&selected()!==o&&state(selected()).pair){
      board.select([o.id]);return
    }
    e.preventDefault();e.stopImmediatePropagation();board.el.setPointerCapture(e.pointerId)
    board.select([o.id]);drag={o,path:[local(e,o)],id:e.pointerId}
  },true)
  for(const ev of ["pointermove","pointerup","pointercancel"])board.el.addEventListener(ev,e=>{
    if(!drag||drag.id!==e.pointerId)return
    e.stopImmediatePropagation()
    const {o,path}=drag
    path.push(local(e,o))
    if(ev==="pointermove")return board.draw()
    drag=null;board.draw()
    if(ev==="pointercancel")return
    const s=state(o),[x,y]=path[0],[u,v]=path.at(-1)
    if(s.pair){
      if(Math.abs(x-u)<4||Math.abs(y-v)<4)return status(s.pair.pickPart?"请拖框选中配件":"请拖框选中后方物体",true)
      const box=[Math.min(x,u),Math.min(y,v),Math.max(x,u),Math.max(y,v)]
      if(s.pair.pickPart)return selectPart(o,box)
      return pairPreview(o,box,s.pair.mode)
    }
    if(tool==="touch")return run(o,async(s,check)=>{
      const back=await api("touch",{src:s.src,stroke:path.map(([x,y])=>[x*s.sx,y*s.sy]),engine:r("engine").value,radius:Math.round(+r("radius").querySelector("input").value*s.sx)})
      await replace(o,back,[],check)
    })
    if(tool==="minus"&&!s.draft)return status("请先点选或框选",true)
    if(tool==="box"&&(Math.abs(x-u)<4||Math.abs(y-v)<4))return status("拖动鼠标框选目标",true)
    segment(o,tool==="box"?{box:[Math.min(x,u),Math.min(y,v),Math.max(x,u),Math.max(y,v)],points:[],variant:0}:
      {box:s.box,points:[...s.points,[x,y,tool==="minus"?0:1]],variant:0})
  },true)
  async function object(l){
    const a=await persist(board,l.id)
    return {id:uid(),name:l.name,maskOriginal:l.maskOriginal,asset:a.id,src:a.url,w:a.width,h:a.height,crop:[0,0,a.width,a.height]}
  }
  async function replace(o,back,front,check,insert){
    const base=await object({...back,name:front[0]?.pairMode==="parts"?"背景":o.name})
    const layers=await Promise.all(front.map(object))
    const resolved=await check()
    if(resolved){
      o=resolved
      await Promise.all([base,...layers].map(l=>board.image(l.src,true)))
      o=await check()
    }
    const b=bounds([o]), stack=o.stack||uid(), originalSrc=o.originalSrc||o.src
    const family={stack,originalSrc,sourceName:o.sourceName||o.name,sourceGroup:o.sourceGroup||o.stack||o.id}
    const dx=b.w/base.w,dy=b.h/base.h
    Object.assign(base,family,{id:o.id,x:b.x,y:b.y,w:b.w,h:b.h,base:o.base??!o.crop})
    layers.forEach((l,i)=>Object.assign(l,family,{base:false,x:b.x+front[i].x*dx,y:b.y+front[i].y*dy,w:l.w*dx,h:l.h*dy}))
    checkpoint()
    insert?.()
    const focused=selected()===o
    board.doc.objects.splice(board.doc.objects.indexOf(o),1,base)
    // Clear adjacent source photos without covering foreground already placed on them.
    let at=board.doc.objects.indexOf(base)+1
    while(at<board.doc.objects.length){
      const other=board.doc.objects[at], a=bounds([other])
      if((other.crop&&!other.base)||(a.x<b.x+b.w&&a.x+a.w>b.x&&a.y<b.y+b.h&&a.y+a.h>b.y))break
      at++
    }
    board.doc.objects.splice(at,0,...layers)
    for(const f of board.doc.frames)if(f.members?.includes(o.id))f.members.push(...layers.map(l=>l.id))
    if(focused&&!board.batchBusy){tool="move";board.select([layers.at(-1)?.id||base.id])}
    changed();status(back.structure||"已更新当前图片，可直接拖动图层 · ⌘Z 撤销")
  }
  r("patch").onclick=async()=>{
    const layer=selected()
    if(!canPatch(layer,board))return
    if(state(layer).draft)return status("请先提取或清除当前选区",true)
    try{await patchLayer({board,layer,api,url,persist,checkpoint,changed,status,states,choose})}
    catch(e){status(e.message,true)}
  }
  r("local").onclick=()=>{
    const o=selected()
    if(!o)return
    if(state(o).draft)return status("请先提取或清除选区，再精修底图",true)
    if(o.angle||o.flipX||o.flipY||o.shadowOf||o.lightBase){
      return status("请先还原旋转、翻转或光影效果",true)
    }
    run(o,async(s,check)=>{
      const {localRepair}=await import("./local-repair.js?v=4")
      // Keep the full PNG, including its transparent margins and original
      // alpha values, so a brushed foreground can still occlude other layers.
      const aligned=canPatch(o,board)
      let src=s.src
      if(aligned){
        const raw=await fetch(o.src)
        if(!raw.ok)throw Error("无法读取图层原始像素")
        src=(await api("upload",await raw.blob())).source
      }
      let original=src
      if((o.base||!o.crop)&&o.originalSrc&&o.originalSrc!==o.src){
        const {im}=await board.image(o.originalSrc)
        const reference=board.images.get(o.src)?.im
        if(!o.crop||(im.naturalWidth===(aligned?reference.naturalWidth:o.crop[2])&&im.naturalHeight===(aligned?reference.naturalHeight:o.crop[3]))){
          original=await nativeSource(board,{...o,src:o.originalSrc,crop:null},{})
        }
      }
      check()
      await localRepair({api,url,src,original,save:async result=>{
        const asset=await persist(board,result.id)
        if(aligned&&!board.images.get(asset.url)?.box)throw Error("这会清空图层，请缩小修补区")
        const change=aligned?patchGeometry(o,asset,board):
          {src:asset.url,asset:asset.id,crop:[0,0,asset.width,asset.height],base:o.base??!o.crop}
        check();checkpoint()
        o.originalSrc ||= o.src
        Object.assign(o,change)
        states.delete(o);changed();choose("move");status("局部精修已应用 · ⌘Z 撤销")
      }})
    })
  }
  r("clear").onclick=()=>{states.delete(selected());board.draw()}
  function changeMatte(kind){
    const o=selected()
    if(!o)return
    const s=state(o)
    if(!s.draft||s.running)return
    const glass=s.matte?.startsWith("glass")
    const fine=s.matte==="fine"||s.matte==="detail"
    let matte="standard"
    if(kind==="alt")matte=glass?(r("alt").checked?"glass-detail":"glass"):(r("alt").checked?"detail":"fine")
    else if(kind==="glass"?!glass:!fine)matte=kind
    segment(o,{box:s.box,points:s.points,variant:s.variant,matte})
  }
  r("fine").onclick=()=>changeMatte("fine")
  r("glass").onclick=()=>changeMatte("glass")
  r("alt").onchange=()=>changeMatte("alt")
  r("variant").onclick=()=>{const o=selected(),s=state(o);segment(o,{box:s.box,points:s.points,variant:s.variant+1})}
  r("seg").onchange=()=>{
    const o=selected()
    if(!o)return
    const s=state(o)
    if(s.draft&&!s.running&&!s.pair)
      segment(o,{box:s.box,points:s.points,variant:s.variant,segRefiner:r("seg").checked})
  }
  r("pair").onclick=()=>togglePair("sequential")
  r("part-start").onclick=()=>togglePair("parts")
  function togglePair(mode){
    const o=selected()
    if(!o)return
    const s=state(o)
    if(!s.draft||s.running)return
    if(s.pair){
      s.draft=s.pair.front
      delete s.pair
    }else{
      s.pair={front:s.draft,mode,choices:new Map()}
    }
    s.message="";displayed=null;choose("box")
  }
  function selectPart(o,box){
    const s=state(o),pair=s.pair
    if(s.running||pair?.mode!=="parts")return
    pair.pickPart=false;pair.accessoryBox=box;s.message=""
    if(pair.box)return pairPreview(o,pair.box,"parts")
    choose("box")
  }
  r("part-box").onclick=()=>{
    const o=selected(),s=o&&state(o)
    if(!s?.pair||s.running)return
    s.pair.pickPart=!s.pair.pickPart;s.message="";choose("box")
  }
  r("part-auto").onclick=()=>{const o=selected();if(o)selectPart(o,undefined)}
  r("part-name").oninput=()=>{
    const o=selected(),part=o&&state(o).draft?.accessory
    if(part)part.name=r("part-name").value.trim()||"配件"
  }
  function pairPreview(o,box,mode){
    return run(o,async(s,check)=>{
      const pair=s.pair
      const native=b=>b?.map((v,i)=>Math.round(v*(i%2?s.sy:s.sx)))
      const accessoryBox=mode==="parts"?native(pair.accessoryBox):undefined
      const bridge=pair.bridge&&["restore","parts"].includes(mode)?true:undefined
      const key=JSON.stringify([box,mode,accessoryBox,bridge])
      const partName=pair.box===box&&s.draft.accessory?.name
      const same=pair.box===box, title=same?pair.title||(s.draft.pairMode?s.draft.name:null):null
      if(mode==="parts"){
        // Never allow committing a previous preview after a failed part selection.
        pair.mode=mode;pair.box=box;pair.title=title;s.draft=pair.front
        board.draw()
      }
      const result=pair.choices.get(key)||await api("segment",{
        src:s.src,action:"behind",pairMode:mode,front:pair.front,
        box:native(box),accessoryBox,bridge})
      check()
      if(pair!==s.pair)return
      if(!same)pair.choices.clear()
      if(title)result.name=title
      if(partName&&result.accessory&&pair.lastPart===result.accessory.id)result.accessory.name=partName
      pair.lastPart=result.accessory?.id
      pair.title=null
      pair.choices.set(key,result);pair.box=box;pair.mode=mode
      pair.versions={base:result}
      pair.showSource=false
      pair.solo=undefined
      pair.refName=null
      s.draft=result
    })
  }
  function renderDetail(pair,result,s){
    const available=pair?.box&&["restore","parts"].includes(pair.mode)&&
      pair.mode===result?.pairMode&&result.visibleRef&&result.combined>0&&!pair.pickPart
    r("detail").hidden=!available
    if(!available)return
    const info=result.detail
    for(const [key,id] of [["base","base-detail"],["single","single-detail"],["deep","deep-detail"],["reference","ref-detail"]]){
      r(id).disabled=!!s.running
      r(id).setAttribute("aria-pressed",String((info?.kind||"base")===key))
    }
    r("evidence").hidden=!info
    r("solo").setAttribute("aria-pressed",String(!!pair.solo))
    r("solo").textContent=pair.solo?"叠回原图":"只看后层"
    r("canvas-ref").disabled=r("solo").disabled=!!s.running
    r("evidence").disabled=r("change-ref").disabled=!!s.running
    r("evidence").setAttribute("aria-pressed",String(!!pair.showSource))
    r("evidence").textContent=pair.showSource?"看实际效果":"查看来源"
    r("change-ref").hidden=!pair.versions?.reference
    let note="单图修复处理接缝，单图深修会对照场景和材质。要核对遮住的文字和图案，请用同一物件的透明参考图。"
    if(info){
      if(info.kind==="reference"){
        const mode=info.localMatches?"局部对齐 · ":""
        note=mode+"参考图 "+pair.refName+" · 借用 "+info.used+" 像素，另有 "+info.predicted+" 像素为推测。"
        note+=info.localMatches?"请放大核对细杆、反光和文字。":"请核对文字和图案。"
      }else if(info.kind==="deep"){
        note=info.views===2?"已对照场景和物体材质。":info.protected==="smooth"?"保留平滑表面的原有明暗。":"可见细节不足，沿用单图修复。"
        if(info.dual)note+="已按两侧颜色区分材质，请核对交界处。"
        if(info.cornerClipped)note+="已按两条可见直边校正拐角，点「只看后层」核对轮廓。"
        else if(info.removed)note+="已收紧推测轮廓，请核对边缘。"
        else if(info.cropProtected)note+="已保留靠近裁切边的轮廓，点「只看后层」核对拐角。"
        if(info.planeAdded)note+="已沿可见直边补缺口，请核对拐角。"
        if(info.surfaceTone)note+="已按缺口周围的原色校正偏色。"
        else if(info.toneLimited)note+="已限制窄区域的明暗变化。"
        note+=info.disputed?"点「查看来源」检查推测分歧。":"遮挡部分仍为推测。"
      }else if(!info.changed){
        note="可见依据不足，保留原结果。"
      }else if(info.linear){
        note="检测到规则线条，已保留原有结构并修整接缝。隐藏的字样和图案仍需参考图。"
      }else if(info.trimmed||info.added){
        note="已调整材质与推测轮廓。请核对边缘和缺口。"
      }else{
        note="已调整材质和接缝，隐藏细节为推测。"
      }
      if(pair.showSource){
        note="原色为可见区域，橙色为推测"+(info.disputed?"，玫红为两次推测分歧较大的区域":"")+(info.used?"，青色来自参考图":"")+"。"
        if(info.kind==="deep"&&info.views===2)note+="两次推测一致也可能出错。"
        note+="标色不写入图层。"
      }
    }
    if(info?.measured&&!pair.showSource)note+=" 补回漏选的原图像素 "+info.measured+" 个。"
    r("detail-info").textContent=s.message&&!s.running?s.message:note
  }
  function changeDetail(kind,file,item){
    const o=selected(),pair=o&&state(o).pair
    if(!pair?.versions||!pair.box||pair.pickPart||state(o).running)return
    return run(o,async(s,check)=>{
      const versions=pair.versions,base=versions.base,prev=s.draft
      let result=file||item?null:versions[kind]
      if(!result){
        if(kind==="reference"&&!file&&!item)throw Error("请选择同一物件的参考图。")
        if(file&&file.size>50000000)throw Error("参考图需小于 50 MB。")
        const reference=item?await nativeSource(board,item,{}):file?(await api("upload",file)).source:undefined
        check()
        if(s.pair!==pair||pair.versions!==versions)return
        const deep=kind==="deep"
        if(deep)r("detail-info").textContent="正在对照场景和物体材质，可切换到其他图片。"
        result=await api("segment",{src:s.src,action:"material_detail",layer:base,front:pair.front,reference,...(deep?{deep:true}:{})})
        check()
        if(s.pair!==pair||pair.versions!==versions)return
        if(deep&&result.detail?.kind!=="deep")throw Error("服务尚未加载单图深修，当前预览已保留。")
        versions[kind]=result
        if(file||item)pair.refName=(file||item).name
      }
      result.name=prev.name
      if(result.accessory&&prev.accessory)result.accessory.name=prev.accessory.name
      pair.showSource=false
      pair.solo??=true
      s.draft=result
    })
  }
  function pickReference(){
    const o=selected(),pair=o&&state(o).pair, input=r("reference")
    if(!pair?.versions||state(o).running||pair.pickPart)return
    const versions=pair.versions
    input.value=""
    input.onchange=()=>{
      const file=input.files[0]
      if(file&&selected()===o&&state(o).pair===pair&&pair.versions===versions)changeDetail("reference",file)
    }
    input.click()
  }
  r("single-detail").onclick=()=>changeDetail("single")
  r("deep-detail").onclick=()=>changeDetail("deep")
  r("base-detail").onclick=()=>changeDetail("base")
  r("ref-detail").onclick=()=>{
    const o=selected()
    if(o&&state(o).pair?.versions?.reference)return changeDetail("reference")
    pickReference()
  }
  r("change-ref").onclick=pickReference
  r("canvas-ref").onchange=e=>{
    const item=board.doc.objects.find(a=>a.id===e.target.value)
    e.target.value=""
    if(item&&item!==selected()&&!item.pending)changeDetail("reference",null,item)
  }
  r("solo").onclick=()=>{
    const o=selected(),s=o&&state(o)
    if(!s?.pair?.versions||s.running||s.pair.pickPart)return
    s.pair.solo=!s.pair.solo;s.pair.showSource=false
    board.draw()
  }
  r("evidence").onclick=()=>{
    const o=selected(),s=o&&state(o)
    if(!s?.pair||!s.draft?.detail||s.running)return
    s.pair.showSource=!s.pair.showSource
    if(s.pair.showSource)s.pair.solo=true
    board.draw()
  }
  r("bridge").onchange=async()=>{
    const o=selected(), pair=o&&state(o).pair
    if(!pair||state(o).running||pair.pickPart)return
    const previous=pair.bridge
    pair.bridge=r("bridge").checked
    if(pair.box&&!await pairPreview(o,pair.box,pair.mode)){
      pair.bridge=previous
      board.draw()
    }
  }
  r("contact").onchange=()=>{
    const o=selected(), pair=o&&state(o).pair
    if(pair){pair.contact=r("contact").checked;board.draw()}
  }
  r("pair-mode").onchange=()=>{
    const o=selected()
    if(!o)return
    const pair=state(o).pair
    if(!pair)return
    pair.pickPart=false
    if(!pair.box){pair.mode=r("pair-mode").value;board.draw();return}
    pairPreview(o,pair.box,r("pair-mode").value)
  }
  r("commit").onclick=()=>{
    const o=selected()
    run(o,async(s,check)=>{
      const parts=s.pair?.mode==="parts"
      const front=parts?s.draft.combinedFront:s.pair?.front
      if(s.pair&&(!s.pair.box||s.pair.pickPart||s.pair.mode!==s.draft.pairMode||!front))throw Error("请先完成框选")
      const layers=parts?[s.draft,s.draft.accessory,s.draft.person]:front?[s.draft,front]:[s.draft]
      const back=await api("repair",{src:s.src,layer:s.draft,action:front?"pair":undefined,front,
        contact:parts||s.pair?.mode==="restore"?s.pair.contact!==false:undefined,
        engine:r("engine").value,texture:r("texture").checked,margin:+r("margin").value})
      await replace(o,back,layers,check)
    })
  }
  async function scan(s,expanded=true){
    s.choices=await api("scan",{src:s.src,expanded:expanded===true})
    if(!s.choices.length)throw Error("没有识别到独立物体，请改用框选")
  }
  async function extract(o,s,check,insert){
    const indices=s.choices.flatMap((a,i)=>a.checked?[i]:[])
    if(!indices.length||indices.length>8)throw Error("请勾选 1–8 个物件")
    const expanded=s.choices[0]?.expanded===true
    const expected=indices.map(i=>s.choices[i].thumb)
    const result=await api("batch",{src:s.src,source:s.src,indices,expanded,expected})
    await replace(o,result.back,result.front,check,insert)
    return result.front.length
  }
  r("scan").onclick=()=>run(selected(),s=>scan(s))
  r("classic").onclick=()=>run(selected(),s=>scan(s,false))
  r("batch").onclick=()=>{
    const o=selected()
    return run(o,(s,check)=>extract(o,s,check))
  }
  r("name").onchange=()=>{
    const o=selected(),s=state(o),name=r("name").value.trim()
    if(!name)return
    if(s.draft)s.draft.name=name
    else{checkpoint();o.name=name;changed()}
  }
  r("bg").onclick=()=>{
    r("preview").style.background=["","#222","white","#63e590"][++swatch%4]
    board.draw()
  }
  const key="layerlab.library.v1",shelf=()=>JSON.parse(localStorage.getItem(key)||"[]")
  const material=(o,s)=>s.draft||{id:s.src,name:o.name}
  r("png").onclick=()=>{const o=selected();run(o,async s=>{const a=material(o,s);download(url(a.id),filename(a.name))})}
  r("save").onclick=()=>{
    const o=selected()
    run(o,async s=>{
      const {id,name}=material(o,s)
      localStorage.setItem(key,JSON.stringify([{id,name,historySeed:[...board.historyFor(o.id),{name,action:"存入素材库",detail:o.name,time:Date.now()}],originalSrc:o.originalSrc||o.src,sourceName:o.sourceName||o.name},...shelf().filter(a=>a.id!==id)]))
      if(!s.draft){board.historyMark(o,"存入素材库");changed()}
      status("已存入素材库");showShelf()
    })
  }
  function add(obj,over=false){
    const b=bounds(board.doc.objects), ref=selected()
    obj.x=over&&ref?ref.x+(ref.w-obj.w)/2:b.x+b.w+52
    obj.y=over&&ref?ref.y+(ref.h-obj.h)/2:b.y
    checkpoint();board.doc.objects.push(obj);board.settle([obj])
    tool="move";board.select([obj.id])
    if(!over)board.fit(bounds(board.doc.objects))
    changed()
  }
  r("source").onclick=attempt(async()=>{
    const o=selected(),src=o.originalSrc,{im}=await board.image(src)
    add({id:uid(),src,name:"原图副本",w:im.naturalWidth,h:im.naturalHeight})
  })
  let popup
  function showShelf(){
    const grid=r("library")
    const migrate=btn("导入旧版素材库",()=>{popup=window.open("http://127.0.0.1:8196/?transfer-shelf","_blank","popup,width=390,height=200")})
    grid.replaceChildren(migrate)
    for(const a of shelf()){
      const row=document.createElement("div");row.className="r-row"
      row.append(btn(a.name,attempt(async()=>add({...await object(a),originalSrc:a.originalSrc,sourceName:a.sourceName,historySeed:a.historySeed,fromShelf:true},true)),url(a.id)),btn("移出",()=>{
        localStorage.setItem(key,JSON.stringify(shelf().filter(i=>i.id!==a.id)));showShelf()
      }))
      grid.append(row)
    }
  }
  window.addEventListener("message",e=>{
    if(!popup||e.source!==popup||e.origin!=="http://127.0.0.1:8196"||e.data?.type!=="layerlab-shelf")return
    popup.close();popup=null
    const items=shelf()
    for(const a of e.data.items)if(/^[0-9a-f]{64}$/.test(a.id)&&!items.some(i=>i.id===a.id))items.push(a)
    localStorage.setItem(key,JSON.stringify(items));showShelf()
  })
  r("shelf").onclick=showShelf
  r("history").onclick=attempt(async()=>{
    const rows=await api("history")
    r("library").replaceChildren(...rows.map(a=>btn(a.w+" × "+a.h+" · 有效层 "+a.layers.filter(l=>l.box).length+"/"+a.layers.length,attempt(async()=>{
      const d=await api("history",{job:a.job});add(await object({id:d.source,name:d.title}))
    }))))
  })
  bindLighting({board,selected,run,api,raster,region,object,checkpoint,changed,status})
  const editMask=maskEditor()
  r("mask").onclick=()=>{
    const o=selected()
    if(!o||o.lightBase)return
    return run(o,async(s,check)=>{
      const draft=s.draft
      const current=draft?.id||s.src
      const original=draft?.maskOriginal||(!draft&&o.maskOriginal)||current
      const load=async id=>(await board.image(url(id))).im
      const [im,base]=await Promise.all([load(current),load(original)])
      check()
      editMask(im,base,async (blob,restored)=>{
        const id=restored?original:(await api("upload",blob)).source
        check()
        if(draft){
          if(s.draft!==draft)throw Error("选区已变更，请重新打开")
          Object.assign(draft,{id,maskOriginal:original})
          board.draw()
        }else{
          const raw=o.maskBase||{src:o.src,asset:o.asset,crop:o.crop}
          const l=restored?raw:await object({id,name:o.name})
          await board.image(l.src,true)
          check();checkpoint()
          Object.assign(o,{src:l.src,asset:l.asset,crop:l.crop,maskOriginal:original,maskBase:raw})
          changed()
        }
        status("已应用蒙版")
      })
    })
  }
}
