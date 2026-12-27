import {bounds,uid} from "./board.js"
import {request} from "./projects.js"
import {sameSourceGroup,sourceGroups} from "./source-groups.js"

// A row keeps its own source object and choices. Commit each photo atomically.
const $ = id => document.getElementById(id)
const p = k => $("photos-"+k)
const node=(tag,text)=>{const el=document.createElement(tag);if(text!=null)el.textContent=text;return el}
const thumb=src=>{const el=node("img");el.src=src;el.alt="";return el}
export function bindPhotos({board,state,run,scan,extract,exportGroup,status,checkpoint,changed,changePanel,move}) {
  const dialog=node("dialog")
  dialog.id="photos"
  dialog.setAttribute("aria-labelledby","photos-title")
  dialog.innerHTML=`
    <header class="dialog-head"><h2 id="photos-title">批量拆图</h2><button id="photos-close" aria-label="关闭">×</button></header>
    <div id="photos-method" class="photos-tools" role="group" aria-label="拆图方式">
      <button id="photos-cooperate">智能协同拆图</button><button id="photos-ming">按层数拆图 · Ming</button><button id="photos-objects">按物件提取 · SAM 2</button>
    </div>
    <div class="photos-tools" id="photos-settings">
      <label>每张图层数<select id="photos-layers"></select></label>
      <label>分辨率<select id="photos-resolution"><option value="512">512 px</option><option value="1024">1024 px</option></select></label>
      <label hidden>拆图模式<select id="photos-speed"></select></label>
      <label title="额外运行精修模型，可能改变分组。也可稍后另建去重副本。"><input id="photos-clean" type="checkbox">去重分离</label>
    </div>
    <p id="photos-help"></p>
    <div class="photos-tools"><button id="photos-all">全选</button><button id="photos-none">清空选择</button><span id="photos-count"></span></div>
    <div id="photos-list"></div>
    <footer class="photos-tools"><span id="photos-state" role="status"></span><button id="photos-stop" hidden>处理完当前图后停止</button><button id="photos-scan">先识别</button><button id="photos-run" class="primary">开始拆图</button></footer>`
  document.body.append(dialog)
  for(let n=1;n<=32;n++)p("layers").add(new Option(n+" 层",String(n)))
  let rows=[],busy=false,stop=false,ming=true,cooperate=false,projectId,hasReport=false
  const chip=node("button")
  chip.id="split-tasks";chip.type="button";chip.hidden=true
  chip.setAttribute("aria-controls","photos")
  $("undo").before(chip)
  const hide=node("button","收起，后台运行")
  hide.id="photos-hide";hide.className="primary"
  const view=node("button","查看图层")
  view.id="photos-view";view.hidden=true
  p("stop").after(hide,view)
  let summary="",detail="",currentIndex=0,total=0,passive=false
  const clockText=ms=>{
    const s=Math.max(0,Math.floor(ms/1000))
    return Math.floor(s/60)+":"+String(s%60).padStart(2,"0")
  }
  function renderChip(){
    const pending=board.doc.objects.filter(o=>o.pending)
    const running=busy||(!hasReport&&pending.length>0)
    chip.hidden=!running&&!hasReport
    chip.classList.toggle("running",running)
    if(passive&&!pending.length&&!busy)p("state").textContent="任务已结束，请查看画布"
    if(chip.hidden)return
    if(busy||hasReport){
      chip.textContent=busy?"拆图 "+currentIndex+"/"+total+" · "+summary:summary
      chip.title=detail+" · 查看任务"
    }else{
      const o=pending[0]
      chip.textContent="拆图中 · "+clockText(Date.now()-o.started)
      chip.title=o.name+" · "+(board.progress.get(o.pending)||"本机队列")
      if(passive)p("state").textContent=chip.title
    }
  }
  setInterval(renderChip,1000)
  const minimize=()=>{dialog.close();board.el.focus({preventScroll:true})}
  hide.onclick=minimize
  function details(){
    if(dialog.open)return
    passive=!busy&&!hasReport&&!rows.length
    for(const k of ["method","help","list"])p(k).hidden=passive
    p("all").parentElement.hidden=passive
    p("settings").hidden=passive||!ming
    if(passive){
      p("title").textContent="后台拆图"
      p("close").textContent="×"
      for(const k of ["stop","run","scan"])p(k).hidden=true
      hide.hidden=false;view.hidden=true
    }else{
      p("title").textContent="批量拆图"
      update()
    }
    renderChip()
    dialog.showModal()
  }
  chip.onclick=details
  let savedCount="6"
  function mode(value){
    if(busy)return
    if(!cooperate)savedCount=p("layers").value
    cooperate=value==="cooperate"
    ming=value!=="objects"
    const select=p("layers")
    if(cooperate&&!select.querySelector('[value="auto"]')){
      select.add(new Option("自动层数","auto"),0)
      select.value="auto"
    }else if(!cooperate&&select.querySelector('[value="auto"]')){
      select.remove(0)
      select.value=savedCount
    }
    select.querySelector('[value="1"]').disabled=cooperate
    p("clean").parentElement.hidden=cooperate
    p("settings").hidden=!ming
    for(const k of ["cooperate","ming","objects"]){
      p(k).setAttribute("aria-pressed",String(k===value))
      p(k).classList.toggle("primary",k===value)
    }
    for(const row of rows)if(!row.done&&!row.el.classList.contains("failed"))
      row.note.textContent=ming?"等待拆图":row.s.choices?.length?"已识别 "+row.s.choices.length+" 个候选":"待识别"
    update()
  }
  p("cooperate").onclick=()=>mode("cooperate")
  p("ming").onclick=()=>mode("ming")
  p("objects").onclick=()=>mode("objects")
  p("layers").onchange=()=>update()
  p("resolution").onchange=()=>update()
  p("speed").onchange=()=>update()
  p("clean").onchange=()=>update()
  const selected=()=>rows.filter(row=>row.input.checked&&!row.done)
  const pendingChecks=()=>rows.filter(row=>row.done&&row.cleanupPending).length
  const needsCheck=layer=>!!layer?.cleanupPending||layer?.cleanupNote?.startsWith("图层检查未完成")
  function recordCheck(row,doc,job){
    const layer=doc.objects.find(o=>o.job===job)
    row.cleanupPending=needsCheck(layer)
    if(layer?.cleanupNote&&!row.note.textContent.includes(layer.cleanupNote))
      row.note.textContent+=" · "+layer.cleanupNote
  }
  function update(){
    const auto=cooperate&&p("layers").value==="auto"
    p("help").textContent=cooperate
      ?"自动补找遗漏物件，尝试分开相邻物件。高度重复的前景只保留一份，原版可找回。"+(auto?"自动选择最多 8 个主体和 1 层背景。未找到主体时按 3 层拆。":"指定层数含背景，未定位的图层由 Ming 自动拆分。去重或跳过空层后，实际层数可能减少。")
      :ming
      ?"本机 · "+(board.mingDevice||"Ming")+"。"+(p("speed").value==="fast"?"快速模式适合预览，可能出现碎片或重叠。":"标准模式优先保留细节。")+(p("clean").checked&&+p("layers").value>1?"逐张检查重复与粘连，耗时较长。":"直接保留 Ming 分层，跳过近透明层。")
      :"本机 CPU · SAM 2 分割、CLIP 分类、LaMa 补背景。每张可选 1–8 个物件，另加一层背景。"
    const count=selected().length
    const done=rows.filter(row=>row.done).length
    const review=pendingChecks()
    p("count").textContent=done===rows.length?(review?review+" 张待复核":"全部完成"):"已选 "+count+" / "+rows.length+" 张"
    p("scan").disabled=p("run").disabled=busy||!count
    p("run").hidden=busy||rows.every(row=>row.done)
    p("scan").hidden=ming||p("run").hidden
    p("run").textContent=cooperate?("开始协同拆图 · "+(auto?"自动层数":p("layers").value+" 层")):ming?"开始拆图 · 每张 "+p("layers").value+" 层":"提取物件并补背景"
    for(const k of ["cooperate","ming","objects","layers","resolution","speed"])p(k).disabled=busy||done===rows.length
    p("clean").disabled=busy||done===rows.length||+p("layers").value<2
    p("stop").hidden=!busy
    p("all").disabled=p("none").disabled=busy
    hide.hidden=!busy
    view.hidden=busy||!done||board.projectId()!==projectId
    p("close").setAttribute("aria-label",busy?"收起，后台运行":"关闭")
    p("close").title=busy?"收起，任务继续运行":"关闭"
    if(busy)p("close").textContent="×"
    for(const row of rows){
      row.el.classList.toggle("picked",row.input.checked)
      row.input.disabled=busy||row.done
      row.choices.hidden=ming
      for(const c of row.choices.querySelectorAll("input"))c.disabled=busy||row.done||!row.input.checked
    }
  }
  function show(row){
    row.choices.replaceChildren()
    for(const a of row.s.choices||[]){
      const label=node("label"),c=node("input")
      c.type="checkbox";c.checked=a.checked
      c.onchange=()=>{
        if(c.checked&&row.s.choices.filter(x=>x.checked).length>=8){
          row.note.textContent="每张最多选择 8 个物件";c.checked=false;return
        }
        a.checked=c.checked
        row.note.textContent="已选 "+row.s.choices.filter(x=>x.checked).length+" 个物件"
      }
      label.append(c,thumb("/precision/asset/"+a.thumb),a.name);row.choices.append(label)
    }
  }
  function makeRow(owner,checked,copyId){
    // Never pass a previous inpaint to either engine. Stage a fresh original
    // outside the document until a job is accepted or the extraction succeeds.
    const copy=!!(owner.crop||owner.originalSrc)
    const o=copy?{id:copyId||uid(),name:owner.sourceName||owner.name,src:owner.originalSrc,x:0,y:0}:owner
    const el=node("article"),name=node("label"),input=node("input"),note=node("small"),choices=node("div")
    input.type="checkbox";input.checked=checked;input.onchange=update
    const label=node("span",o.name)
    label.append(node("small",copy?"原图副本 · 另建一组，保留旧图层":"原图"),note)
    name.append(input,thumb(o.src),label)
    el.append(name,choices)
    const row={o,owner,copy,el,input,note,choices,s:state(o)}
    if(row.s.choices?.length)show(row)
    else note.textContent="待识别"
    return row
  }
  board.openBatch=(initial)=>{
    if(dialog.open)return
    if(busy||hasReport)return details()
    projectId=board.projectId()
    const list=board.doc.objects.filter(o=>!o.pending&&!o.hidden&&!o.shadowOf&&(!o.crop||(o.base&&o.originalSrc)))
    if(!list.length)return status("请先添加原图，或用「添加原图副本」恢复原图",true)
    const subset=list.filter(o=>board.items.some(a=>sameSourceGroup(a,o)))
    const settings=board.doc.settings
    mode("ming")
    p("layers").value=String(settings.count||6)
    p("resolution").value=String(settings.resolution||512)
    p("speed").value="exact"
    p("clean").checked=false
    rows=list.map(o=>makeRow(o,subset.length?subset.includes(o):!o.crop))
    p("close").textContent="×"
    p("close").setAttribute("aria-label","关闭")
    p("state").textContent="勾选图片，逐张处理。"
    p("list").replaceChildren(...rows.map(row=>row.el));mode(initial==="cooperate"?"cooperate":"ming");details()
  }
  $("split-cooperate").onclick=()=>board.openBatch("cooperate")
  $("r-multi").onclick=$("split-multi").onclick=board.openBatch
  p("close").onclick=minimize
  view.onclick=()=>{
    if(!busy&&!passive&&rows.some(row=>row.done)&&board.projectId()===projectId){
      changePanel("refine");move()
      const ids=new Set(rows.filter(row=>row.done).map(row=>row.o.id))
      const results=board.doc.objects.filter(o=>ids.has(o.sourceGroup)||ids.has(o.id))
      if(results.length)board.fit(bounds(results))
    }
    minimize()
  }
  dialog.onclose=()=>{
    if(dialog.dataset.autoHide){delete dialog.dataset.autoHide;return}
    if(dialog.open||busy)return
    passive=false;hasReport=false;rows=[];p("list").replaceChildren();renderChip()
  }
  for(const mode of ["all","none"])p(mode).onclick=()=>{
    for(const row of rows)row.input.checked=!row.done&&mode==="all"
    update()
  }
  // Canvas saves hold accepted jobs. Keep remaining work in this tab only.
  // Navigation can reject an in-flight fetch before the new page takes over.
  let leaving=false
  window.addEventListener("pagehide",()=>{leaving=true})
  window.addEventListener("pageshow",()=>{leaving=false})
  const queueKey=id=>"layerlab.batch.v1."+id
  let activeBatch
  function saveBatch(){
    if(!activeBatch||leaving)return
    try{
      sessionStorage.setItem(queueKey(projectId),JSON.stringify(activeBatch))
    }catch{
      status("无法保存待办列表，请在本页完成拆图后再刷新",true)
    }
  }
  board.resumePhotos=id=>{
    if(busy)return
    let saved
    try{
      saved=JSON.parse(sessionStorage.getItem(queueKey(id)))
      if(!saved?.items?.length)return
      projectId=id
      const {settings}=saved
      rows=saved.items.map(t=>{
        const live=board.doc.objects.find(o=>o.id===t.ownerId)
        const owner=live||{id:t.ownerId,src:t.src,name:t.name}
        const row=makeRow(owner,true,t.sourceId)
        if(t.choices){
          row.s.choices=t.choices
          show(row)
        }
        return row
      })
      p("list").replaceChildren(...rows.map(row=>row.el))
      mode(saved.method)
      p("layers").value=settings.cooperate==="auto"?"auto":String(settings.count)
      p("speed").value=settings.speed
      p("resolution").value=String(settings.resolution)
      p("clean").checked=settings.cleanup
    }catch{
      status("未能读取待办列表，请重新选择待处理图片",true)
      return
    }
    process(saved.split,saved)
  }
  p("stop").onclick=()=>{
    stop=true
    if(activeBatch){activeBatch.stopped=true;saveBatch()}
    p("stop").disabled=true;p("state").textContent="当前图片完成后停止"
  }
  async function process(split,saved){
    if(busy)return
    const queue=saved?rows:selected()
    if(!queue.length)return
    const auto=cooperate&&p("layers").value==="auto"
    const settings=saved?.settings||{cooperate:cooperate?(auto?"auto":"guided"):null,count:auto?3:+p("layers").value,resolution:+p("resolution").value,speed:p("speed").value,cleanup:cooperate||(ming&&p("clean").checked&&!p("clean").disabled),prompt:""}
    activeBatch=saved||{settings,split,method:cooperate?"cooperate":ming?"ming":"objects",
      items:queue.map(row=>({key:uid(),ownerId:row.owner.id,sourceId:row.o.id,src:row.o.src,
        name:row.o.name,choices:ming?undefined:row.s.choices}))}
    saveBatch()
    const modeLabel=p("speed").selectedOptions[0]?.textContent||"标准"
    total=queue.length;currentIndex=1;summary="准备中";detail="后台拆图"
    const origin=board.doc
    const here=()=>board.projectId()===projectId
    board.batchBusy=true;hasReport=false
    let success=0,failed=0,paused=""
    busy=true;stop=!!saved?.stopped;p("stop").disabled=stop;update()
    renderChip()
    if(dialog.open){dialog.dataset.autoHide="1";minimize()}
    try{
      // Save newly imported sources before the first request can outlive this page.
      await board.flushBatch()
      for(const [i,row] of queue.entries()){
        const ticket=activeBatch.items[i]
        if(leaving)return
        if(stop&&!ticket.submitting&&!ticket.pending)break
        const {note,el}=row
        let o=row.o
        currentIndex=i+1
        let owner=row.owner
        p("state").textContent=(i+1)+" / "+queue.length+" · "+o.name
        el.classList.remove("failed")
        if(ticket.error){
          failed++;note.textContent=ticket.error;el.classList.add("failed")
          continue
        }
        if(ticket.done||(ticket.pending&&board.doc.objects.some(a=>a.job===ticket.pending))){
          row.done=split;row.input.checked=!split;note.textContent=ticket.done||"已拆图"
          if(ticket.pending)recordCheck(row,board.doc,ticket.pending)
          success++
          continue
        }
        const started=ticket.started||Date.now()
        let stage="读入原图"
        const tick=()=>{
          summary=clockText(Date.now()-started)
          note.textContent=stage+" · 已用 "+summary
          detail=o.name+" · "+note.textContent
          renderChip()
        }
        const progress=msg=>{stage=msg;tick()}
        tick()
        const clock=setInterval(tick,1000)
        if(dialog.open)el.scrollIntoView({block:"nearest"})
        try{
          while(!board.taskReady()||(!ming&&!here())){
            progress(here()?"等待画布可用":"返回原画布后继续提取")
            await new Promise(resolve=>setTimeout(resolve,350))
            if(stop)break
          }
          if(stop&&!ticket.submitting&&!ticket.pending)break
          const doc=here()?board.doc:origin
          const latest=doc.objects.find(item=>item.id===owner.id)
          if(!latest||(latest.pending&&latest.pending!==ticket.pending)||latest.src!==owner.src||
             ticket.src!==o.src||ticket.sourceId!==o.id||state(o)!==row.s)throw Error("图片已变更，请重新打开批量拆图")
          if(latest!==owner){
            owner=row.owner=latest
            if(!row.copy){
              if(state(latest).key!==row.s.key)throw Error("图片已变更，请重新打开批量拆图")
              o=row.o=latest;Object.assign(state(latest),row.s);row.s=state(latest)
            }
          }
          if(row.copy&&!doc.objects.includes(o)){
            const {im}=await board.image(o.src)
            const edge=bounds(doc.objects)
            Object.assign(o,{w:im.naturalWidth,h:im.naturalHeight,x:edge.x+edge.w+64,y:edge.y})
            const choices=row.s.choices
            row.s=state(o)
            if(choices)row.s.choices=choices
          }
          const insert=row.copy&&!doc.objects.includes(o)?()=>{
            board.doc.objects.push(o)
            board.draw()
          }:undefined
          if(ming){
            progress(cooperate?"SAM 2 + CLIP 识别 · 深度排序":"提交 Ming 任务")
            ticket.submitting=true
            ticket.started=started
            saveBatch()
            const total=await board.runMing(o,settings,insert?()=>{checkpoint();insert()}:undefined,progress,projectId,
              ticket,accepted=>{Object.assign(ticket,accepted,{submitting:false});saveBatch()})
            row.done=true;row.input.checked=false
            note.textContent=(cooperate?"协同 · ":"")+modeLabel+" · "+(total===null?"回到原画布载入图层":(auto?"自动拆出 ":"目标 "+settings.count+" 层，实际 ")+total+" 层")+" · "+clockText(Date.now()-started)
            if(ticket.pending)recordCheck(row,doc,ticket.pending)
            success++
            continue
          }
          const resume=async()=>{
            while(!here()||!board.taskReady()){
              progress(here()?"等待画布可用":"返回原画布后载入结果")
              if(stop&&!here())throw Error("画布已切换，本次提取未写入")
              await new Promise(resolve=>setTimeout(resolve,350))
            }
            const live=board.doc.objects.find(a=>a.id===owner.id)
            if(!live||live.pending||live.src!==owner.src||(!row.copy&&state(live).key!==row.s.key))
              throw Error("原图已变更，请重新选择")
            if(!row.copy)o=row.o=live
            return o
          }
          const ok=await run(o,async(s,check)=>{
            if(!s.choices?.length){
              progress("SAM 2 + CLIP · 识别物件")
              await scan(s);await resume();ticket.choices=s.choices;saveBatch();show(row);update()
            }
            if(!split)return
            progress("SAM 2 + LaMa · 分割并补背景")
            const total=await extract(o,s,resume,insert)
            row.done=true;row.input.checked=false
            note.textContent="已拆出 "+total+" 个物件和 1 层背景"
            row.choices.replaceChildren()
          },owner,resume)
          if(!ok)throw Error(row.s.message||"当前图正在处理，请稍后重试")
          if(!split)note.textContent="已识别 "+row.s.choices.length+" 个候选"
          success++
        }catch(e){
          // Let a cancelled navigation request settle before advancing the queue.
          // Keep its submission key intact for replay in the next page.
          if(e instanceof TypeError||e.name==="AbortError"||!ming)
            await new Promise(resolve=>setTimeout(resolve,250))
          if(leaving)return
          failed++;ticket.error=note.textContent=e.message;el.classList.add("failed")
        }
        finally{
          clearInterval(clock);update()
          if(!leaving){
            if(here())await board.flushBatch()
            if(!ticket.error&&(row.done||!split))ticket.done=note.textContent
            saveBatch()
          }
        }
        if(leaving)return
      }
      if(!leaving)sessionStorage.removeItem(queueKey(projectId))
    }catch(e){
      stop=true
      paused="待办已暂停，请先确认画布保存成功。"+e.message
    }finally{
      activeBatch=null
      busy=false;board.batchBusy=false;hasReport=true
      const review=pendingChecks()
      summary=paused?"待办已暂停":failed?failed+" 张待处理":stop?"已停止":review?review+" 张待复核":split?"拆图完成":"识别完成"
      detail=success+(split?" 张已拆分":" 张已识别")+(failed?" · "+failed+" 张未完成":"")+(review?" · "+review+" 张检查未完成":"")
      update();renderChip()
      if(!dialog.open)status(paused||summary+" · "+detail+"，点击任务查看",!!failed||!!paused||!!review)
      p("state").textContent=paused||(stop?"已停止 · ":"")+(split?"累计拆分 "+rows.filter(row=>row.done).length:"已识别 "+success)+" 张"+(failed?" · "+failed+" 张未完成，可单独重试":"")+(review?" · "+review+" 张待复核，查看图层后可重新检查":"")

    }
  }
  p("scan").onclick=()=>process(false)
  p("run").onclick=()=>process(true)
  // Always build the alternate version beside the composition. An existing
  // group can contain manual edits, moved objects or linked material.
  const rebuilding=new Set()
  async function alternate(base,button){
    const doc=board.doc,job=base.job,cleaned=!base.cleaned
    if(rebuilding.has(job))return
    rebuilding.add(job)
    button.disabled=true
    status(cleaned?"正在对照原图检查重复与粘连…":"正在读取原始图层…")
    try{
      const data=cleaned?await board.cleanMing(job,true,!!base.cooperative):await request("/studio/jobs/"+job)
      const retry=cleaned&&needsCheck(base)
      const checked=()=>{
        if(!retry)return
        for(const layer of doc.objects.filter(o=>sameSourceGroup(o,base))){
          delete layer.cleanupPending
          layer.cleanupNote=data.message||"已重新检查"
        }
      }
      if(cleaned&&!data.applied){
        if(retry&&board.doc===doc&&doc.objects.includes(base)&&board.taskReady()){
          checkpoint();checked();changed("重新检查图层")
        }
        return status(data.message||"已重新检查，保留当前图层")
      }
      if(!data.images?.length)throw Error("未找到原始图层")
      const stack=uid(),name=base.sourceName||base.name
      const version=cleaned?"去重版":"原版"
      const layers=await Promise.all(data.images.map(async (layer,i)=>{
        const im=await board.image(layer.url,true)
        if(!im.alpha.some(v=>v>32))return null
        const [x,y,w,h]=im.box
        return {id:uid(),job,stack,sourceGroup:stack,cleaned,cooperative:!!(base.cooperative||data.cooperation),src:layer.url,asset:layer.asset,
          name:layer.name,sourceName:name.replace(/ · (去重版|原版)$/,"")+" · "+version,
          originalSrc:"/view?type=input&subfolder=studio&filename="+job+".png",crop:im.box,
          x,y,w,h,base:i===data.images.length-1}
      }))
      if(board.doc!==doc||!doc.objects.includes(base)||!board.taskReady())throw Error("画布已改变，未插入副本，请重试")
      const edge=bounds(doc.objects),ready=layers.filter(Boolean).reverse()
      if(!ready.length)throw Error("未得到可用图层")
      for(const layer of ready){layer.x+=edge.x+edge.w+64;layer.y+=edge.y}
      checkpoint()
      checked()
      doc.objects.push(...ready)
      changed("添加"+version)
      board.fit(bounds([base,...ready]))
      status("已在右侧添加"+version+"，原图组未改动")
    }catch(e){status(e.message,true)}
    finally{
      rebuilding.delete(job)
      for(const el of $("r-groups").querySelectorAll("[data-alternate]"))
        if(el.dataset.alternate===job)el.disabled=false
    }
  }
  return function renderGroups(){
    const groups=sourceGroups(board.doc.objects), copies=new Map()
    const list=$("r-groups")
    list.replaceChildren()
    $("r-folders").hidden=!groups.size
    for(const layers of groups.values()){
      const base=layers.find(l=>l.base)||layers[0],original=base.sourceName||base.name
      let name=original
      if(base.copiedFrom){
        const n=(copies.get(original)||0)+1
        copies.set(original,n)
        name="副本 "+n+" · "+original
      }
      const row=node("div"),pick=node("button"),save=node("button","PSD")
      pick.append(node("span",name),node("span"," · "+layers.length+" 层"))
      pick.title="选中整组 · "+name+" · "+layers.length+" 层"
      pick.onclick=()=>{move();board.select(layers.map(o=>o.id))}
      save.title="导出 "+name+" · "+layers.length+" 层 PSD"
      save.onclick=async()=>{
        save.disabled=true
        try{await exportGroup(layers,name)}catch(e){status(e.message,true)}finally{save.disabled=false}
      }
      row.append(pick)
      if(base.job && base.base){
        const button=node("button",base.cleaned?"原版":needsCheck(base)?"重新检查":"去重")
        button.title=base.cleaned?"另加一组 Ming 原始图层":needsCheck(base)?"仅重做图层检查，不重复拆图":"根据原图去重并分离粘连，在右侧新建一组，层数可能增加"
        button.dataset.alternate=base.job
        button.disabled=rebuilding.has(base.job)
        button.onclick=()=>alternate(base,button)
        row.append(button)
      }
      row.append(save);list.append(row)
      if(base.cooperative&&base.cleanupNote){
        const note=node("small","协同 · "+base.cleanupNote)
        note.className="cooperate-note";list.append(note)
      }
    }
  }
}
