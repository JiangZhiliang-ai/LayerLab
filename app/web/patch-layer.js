import { uid } from "./board.js"
import { imageMatrix } from "./layer-geometry.js"

// Only aligned, full-job rasters can use coordinates from the source photo.
// A transformed object stays editable: geometry is handled separately on commit.
function reference(layer,board) {
  if(!layer?.job || !layer.crop || layer.lightBase || layer.shadowOf || layer.pending)return null
  const img=board.images.get(layer.src)?.im
  if(!img?.naturalWidth || (layer.patchSize && layer.patchSize!==img.naturalWidth+"x"+img.naturalHeight))return null
  const src=new URL(layer.src,location.href)
  if(src.pathname==="/view" && src.searchParams.get("subfolder")==="ming/"+layer.job){
    const m=/^layer_(\d+)\.png$/.exec(src.searchParams.get("filename"))
    if(m)return {layer:Number(m[1])}
  }
  if(layer.asset && src.pathname==="/studio/assets/"+layer.asset && (layer.cleaned || layer.patchSize) && !layer.maskBase)
    return {asset:layer.asset}
  return null
}
export const canPatch=(layer,board)=>!!reference(layer,board)

export function geometry(layer,asset,board) {
  const crop=board.images.get(asset.url).box
  const [x,y,w,h]=crop, [left,top,cw,ch]=layer.crop
  const sx=layer.w/cw, sy=layer.h/ch
  const center=imageMatrix(layer).transformPoint({x:(x+w/2-left)*sx,y:(y+h/2-top)*sy})
  return {crop,x:center.x-w*sx/2,y:center.y-h*sy/2,w:w*sx,h:h*sy,
    src:asset.url,asset:asset.id,patchSize:asset.width+"x"+asset.height}
}

export async function patchLayer({board,layer,api,url,persist,checkpoint,changed,status,states,choose}){
  if(document.getElementById("patch-layer"))return
  const doc=board.doc, job=layer.job
  const stack=doc.objects.filter(o=>o.job===job && o.stack===layer.stack && !o.hidden && canPatch(o,board))
  const list=[layer,...stack.filter(o=>o!==layer && !o.copiedFrom)].slice(0,32)
  const refs=list.map(o=>reference(o,board))
  const current=()=>doc===board.doc && list.every((o,i)=>doc.objects.includes(o)&&o.src===sources[i]) && !board.drag
  const sources=list.map(o=>o.src)
  const original=(await board.image("/view?type=input&subfolder=studio&filename="+job+".png")).im
  if(!current()||!refs[0])throw Error("当前图层已变化，请重新选择")
  if(document.getElementById("patch-layer"))return
  const dlg=document.createElement("dialog")
  dlg.id="patch-layer"
  dlg.setAttribute("aria-label","局部修复")
  dlg.innerHTML=`
    <header><strong>局部修复</strong><span id="patch-title"></span><button id="patch-close" aria-label="关闭局部修复">×</button></header>
    <div class="patch-bar">
      <button data-patch="restore">补全物件</button><button data-patch="erase">清除残影</button><button data-patch="split">拆成新层</button>
      <button data-patch="stack">多重遮挡</button>
      <label>外扩 <select id="patch-pad"><option value="0">0 px</option><option value="2">2 px</option><option value="3" selected>3 px</option><option value="6">6 px</option><option value="10">10 px</option></select></label>
    </div>
    <p id="patch-help"></p>
    <div id="patch-front" hidden><button id="patch-joint">预览联合修补</button></div>
    <div class="patch-pair">
      <section><div><span id="patch-source-label">原图 · 点选或拖框</span><button id="patch-next" disabled>换个选区</button></div><div class="patch-stage"><canvas id="patch-input"></canvas></div></section>
      <section><div><span id="patch-caption">当前图层</span><select id="patch-view" aria-label="预览方式"><option value="solo">单层预览</option><option value="all">原位叠放</option><option value="away">移开物件</option><option value="before">修复前</option></select></div><div class="patch-stage checker"><canvas id="patch-output"></canvas></div></section>
    </div>
    <div id="patch-matches"></div>
    <div id="patch-method" hidden>
      <label>遮挡区域<select id="patch-structure">
        <option value="plain">常规补绘</option><option value="patch" selected>结构还原</option>
        <option value="shadow">结构还原＋邻近阴影</option>
        <option value="curve">弧形轮廓</option><option value="texture">纹理衔接</option>
      </select></label>
      <span id="patch-detail"></span>
    </div>
    <footer><span role="status" id="patch-note"></span><button id="patch-cancel">取消</button><button id="patch-save" disabled>应用修复</button></footer>`
  document.body.append(dlg)
  const $=s=>dlg.querySelector("#patch-"+s)
  const input=$("input"), out=$("output"), ctx=input.getContext("2d"), paint=out.getContext("2d")
  const first=board.images.get(layer.src).im
  const w=out.width=first.naturalWidth,h=out.height=first.naturalHeight
  input.width=original.naturalWidth;input.height=original.naturalHeight
  const buttons=[...dlg.querySelectorAll("[data-patch]")]
  $("title").textContent=layer.name
  let mode=layer.base?"erase":"restore", selection, start, result, busy=false, saving=false
  const note=t=>$("note").textContent=t
  const foreground=list.map((o,i)=>i).filter(i=>i>0&&stack.indexOf(list[i])>stack.indexOf(layer)&&!list[i].base)
  const selectedFront=()=>Array.from($("front").querySelectorAll("input:checked"),el=>+el.value)
  for(const i of foreground){
    const label=document.createElement("label"),cb=document.createElement("input"),img=document.createElement("img")
    cb.type="checkbox";cb.value=i;img.src=list[i].src;img.alt=""
    cb.onchange=()=>{selection=null;reset()}
    label.append(cb,img,list[i].name)
    $("front").insertBefore(label,$("joint"))
  }
  $("joint").onclick=()=>{selection={front:selectedFront()};generate()}
  function controls(){
    for(const b of buttons){
      b.disabled=busy || (layer.base && b.dataset.patch==="restore")
      b.setAttribute("aria-pressed",b.dataset.patch===mode)
    }
    $("help").textContent=({
      restore:"在左图选择缺损的物件，从原图补回。勾选下方检测到的重复层，才能同时清除残影。",
      stack:foreground.length?"按原图位置勾选上方的遮挡物，最多 8 层。先预览底层，重叠的中间层可在下方单独勾选。":"请先选择被遮挡的底层或中间层。当前层上方没有可对齐的前景。",
      erase:"在原图选中要从当前层去掉的残影，自动补齐下方的颜色和透明区域。",
      split:"选择粘连在当前层上的物件。应用后，物件成为独立图层，当前层补回被遮挡的部分。"
    })[mode]
    $("front").hidden=mode!=="stack"||!foreground.length
    $("next").hidden=mode==="stack"
    $("source-label").textContent=mode==="stack"?"原图 · 遮挡范围":"原图 · 点选或拖框"
    $("joint").disabled=busy||!selectedFront().length
    for(const el of $("front").querySelectorAll("input"))el.disabled=busy||(!el.checked&&selectedFront().length>=8)
    $("next").disabled=busy||!selection?.point
    $("pad").disabled=busy
    $("structure").disabled=busy
    $("save").disabled=busy||!result
    $("close").disabled=$("cancel").disabled=saving
    $("view").disabled=!result
    for(const el of $("matches").querySelectorAll("input"))el.disabled=busy
    $("view").querySelector('[value="away"]').disabled=mode==="erase"
    input.style.cursor=busy?"progress":mode==="stack"?"default":"crosshair"
  }
  function drawInput(rect){
    ctx.drawImage(original,0,0)
    const W=input.width,H=input.height
    if(result){
      ctx.save();ctx.fillStyle="#14152588";ctx.fillRect(0,0,W,H)
      ctx.drawImage(result.cut,0,0,W,H);ctx.restore()
      if($("structure").value==="shadow"){
        ctx.save();ctx.globalAlpha=.78
        for(const m of active())if(m.highlight)ctx.drawImage(m.highlight,0,0,W,H)
        ctx.restore()
      }
    }
    if(rect){
      ctx.lineWidth=Math.max(2,W/320);ctx.strokeStyle="#9772ff";ctx.fillStyle="#ab9aff40"
      ctx.fillRect(rect[0]*W,rect[1]*H,(rect[2]-rect[0])*W,(rect[3]-rect[1])*H)
      ctx.strokeRect(rect[0]*W,rect[1]*H,(rect[2]-rect[0])*W,(rect[3]-rect[1])*H)
    }
  }
  const active=()=>[result,...result.matches.filter(m=>m.checked)]
  const choice=m=>m[$("structure").value]||m.patch
  const picture=m=>m.versions[choice(m)]
  function updateMethod(reset=false){
    const rows=active()
    const any=rows.some(m=>m.structure||m.curve||m.texture)
    const shadow=rows.some(m=>m.shadow)
    $("method").hidden=!any
    $("structure").querySelector('[value="shadow"]').disabled=!shadow
    for(const k of ["curve","texture"])$("structure").querySelector('[value="'+k+'"]').disabled=!rows.some(m=>m[k])
    const straight=rows.some(m=>m.structure)
    $("structure").querySelector('[value="patch"]').disabled=!straight
    if(reset||!any||$("structure").selectedOptions[0]?.disabled)$("structure").value=straight?"patch":rows.some(m=>m.curve)?"curve":rows.some(m=>m.texture)?"texture":"plain"
    $("detail").textContent=({
      plain:"仅使用模型补绘。",
      curve:"根据两端可见的弧度续接透明轮廓。复杂转折可改用画笔精修里的曲线引导。",
      texture:"用周边相近区域的纹理补细节，检查是否出现重复图案。",
      patch:"按两侧可见直边续接，仅修改选区及外扩范围。",
      shadow:"还会调整左图橙色标记内的邻近像素，请检查后再应用。"
    })[$("structure").value]
    drawInput();preview();message()
  }
  $("structure").onchange=()=>{
    $("view").value=mode==="erase"||mode==="stack"?"solo":"away"
    updateMethod()
  }
  function preview(){
    const view=result?$("view").value:"before"
    paint.clearRect(0,0,w,h)
    $("caption").textContent=({before:"当前图层",solo:mode==="split"?"新图层":"修复后",all:"原图坐标预览",away:"检查原位"})[view]
    if(view==="before")return paint.drawImage(first,0,0)
    if(view.startsWith("layer-")){
      const item=result.matches.find(m=>m.index===+view.slice(6))
      return paint.drawImage(item.checked?picture(item):board.images.get(list[item.index].src).im,0,0)
    }
    if(view==="solo")return paint.drawImage(mode==="split"?result.cut:picture(result),0,0)
    for(const o of stack){
      if(mode==="stack"&&view==="away"&&selection.front.includes(list.indexOf(o)))continue
      const m=result.matches.find(v=>list[v.index]===o && v.checked)
      if(m?.hide)continue
      if(o===layer){
        if(mode!=="restore"||view!=="away")paint.drawImage(picture(result),0,0)
        if(mode==="split"&&view!=="away")paint.drawImage(result.cut,0,0)
      }else paint.drawImage(m?picture(m):board.images.get(o.src).im,0,0)
    }
  }
  function reset(){
    result=null;$("matches").replaceChildren();$("method").hidden=true
    $("view").querySelectorAll('[value^="layer-"]').forEach(el=>el.remove())
    $("view").value="solo";controls();drawInput();preview()
    note("预览不会修改画布，可随时关闭。")
  }
  async function generate(){
    if(!selection||busy)return
    busy=true;reset();note("正在识别物件并局部修补…")
    try{
      const data=await api("repair",{action:"object_patch",mode,selection,front:selection.front,job,layers:refs,margin:+$("pad").value})
      if(!dlg.open)return
      const load=async id=>(await board.image(url(id),true)).im
      const cut=await load(data.selection)
      for(const m of [data,...data.matches])if(!m.hide){
        m.versions={}
        for(const id of [m.patch,m.plain,m.shadow,m.curve,m.texture])if(id)m.versions[id]=await load(id)
        if(m.extra)m.highlight=await load(m.extra)
      }
      if(!dlg.open)return
      result={...data,cut}
      for(const m of data.matches){
        const label=document.createElement("label"),check=document.createElement("input")
        check.type="checkbox"
        if(mode==="stack")$("view").add(new Option(list[m.index].name,"layer-"+m.index))
        check.onchange=()=>{m.checked=check.checked;$("view").value=mode==="stack"?"layer-"+m.index:"away";updateMethod(true)}
        label.append(check,(mode==="stack"?"同时修补中间层":m.hide?"同时隐藏重复层":"同时清除残影")+" · "+list[m.index].name)
        $("matches").append(label)
      }
      if(mode!=="stack"&&(data.matches.length||(mode==="split"&&(data.structure||data.curve||data.texture))))$("view").value="away"
      updateMethod(true)
    }catch(e){note(e.message)}
    finally{busy=false;controls()}
  }
  function message(){
    const n=result.matches.filter(m=>m.checked).length
    if(mode==="stack")return note("联合处理 "+selection.front.length+" 个遮挡物，更新当前层"+(n?"和 "+n+" 个中间层":"")+"，其余图层保留。")
    const fallback=active().some(m=>m.patch&&!m.structure&&(m!==result||mode!=="restore"))
    const info=result.matches.length>n?"还有 "+(result.matches.length-n)+" 层疑似重复，未勾选的层保持原样。":
      mode==="split"?"将修复当前层，并新增 1 层。":"将更新 "+(n+1)+" 层，其他图层不变。"
    note(($("method").hidden&&fallback?"未找到可续接的直边，已用常规补绘。":"")+info)
  }
  const point=e=>{
    const r=input.getBoundingClientRect(),limit=t=>Math.min(1,Math.max(0,t))
    return [limit((e.clientX-r.left)/r.width),limit((e.clientY-r.top)/r.height)]
  }
  const box=([x,y],[u,v])=>[Math.min(x,u),Math.min(y,v),Math.max(x,u),Math.max(y,v)]
  input.onpointerdown=e=>{
    if(busy||e.button||start||mode==="stack")return
    input.setPointerCapture(e.pointerId);start=point(e);reset()
  }
  input.onpointermove=e=>{if(start)drawInput(box(start,point(e)))}
  input.onpointercancel=()=>{start=null;drawInput()}
  input.onpointerup=e=>{
    if(!start)return
    const rect=box(start,point(e))
    selection=(rect[2]-rect[0])*input.clientWidth>5&&(rect[3]-rect[1])*input.clientHeight>5?{box:rect}:{point:start,variant:0}
    start=null;drawInput(selection.box)
    generate()
  }
  $("next").onclick=()=>{selection.variant=(selection.variant+1)%3;generate()}
  $("pad").onchange=generate
  $("view").onchange=preview
  for(const b of buttons)b.onclick=()=>{if(mode!==b.dataset.patch){mode=b.dataset.patch;selection=null;reset()}}
  $("close").onclick=$("cancel").onclick=()=>dlg.close()
  dlg.oncancel=e=>{if(saving)e.preventDefault()}
  dlg.onclose=()=>dlg.remove()
  dlg.onkeydown=e=>e.stopPropagation()
  $("save").onclick=async()=>{
    if(!result||busy)return
    busy=saving=true;controls();note("正在保存选中的图层…")
    try{
      const changes=[{index:0,...result},...result.matches.filter(m=>m.checked)]
      const updates=await Promise.all(changes.map(async m=>m.hide?{hidden:true}:
        geometry(list[m.index],await persist(board,choice(m)),board)))
      let extra
      if(mode==="split"){
        const props=geometry(layer,await persist(board,result.selection),board)
        extra={...props,id:uid(),name:layer.name+" · 分离物件",stack:layer.stack,sourceGroup:layer.sourceGroup,
          sourceName:layer.sourceName,originalSrc:layer.originalSrc,job,base:false,angle:layer.angle,flipX:layer.flipX,flipY:layer.flipY}
      }
      if(!current())throw Error("图组已变化，未应用，请重新选择")
      checkpoint()
      changes.forEach((m,i)=>{
        const o=list[m.index]
        Object.assign(o,updates[i]);states.delete(o)
      })
      if(extra){
        doc.objects.splice(doc.objects.indexOf(layer)+1,0,extra)
        for(const f of doc.frames)if(f.members?.includes(layer.id))f.members.push(extra.id)
        board.select([extra.id])
      }
      choose("move");changed("局部修复");dlg.close();status("局部修复已应用 · ⌘Z 撤销")
    }catch(e){note(e.message)}
    finally{busy=saving=false;controls()}
  }
  dlg.showModal();reset()
}
