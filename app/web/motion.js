import {defringe} from "./surface.js"
import {imageMatrix} from "./layer-geometry.js"
import {supportChange,lightSide,lift,persistLift} from "./scene-light.js"
import {clearance,contact,saveContact} from "./placement.js"
import {bounds} from "./board.js"

// Compare textured, opaque points only where the move actually exposes the old footprint.
export function scan(before, after, moving, w, h) {
  let tested=0, hits=0
  const cells=new Map()
  for(let y=1;y<h-1;y++) for(let x=1;x<w-1;x++){
    const i=4*(y*w+x)
    if(before[i+3]<245 || moving[i+3]>10 || after[i+3]<245) continue
    let texture=0, error=0
    for(const j of [i-4,i+4,i-w*4,i+w*4]){
      if(before[j+3]<245 || moving[j+3]>10 || after[j+3]<245) continue
      for(let c=i;c<i+3;c++){
        const d=j+c-i
        texture=Math.max(texture,Math.abs(before[c]-before[d]))
        error=Math.max(error,Math.abs(before[c]-after[c]),Math.abs(before[d]-after[d]))
      }
    }
    if(texture<16) continue
    tested++
    if(error>12) continue
    hits++
    const key=Math.floor(y/24)*w+Math.floor(x/24)
    cells.set(key,(cells.get(key)||0)+1)
  }
  return {tested,hits,regions:[...cells].filter(([,n])=>n>=16).map(([k])=>[k%w*24,Math.floor(k/w)*24])}
}

export function bindMotion(board){
  const button=document.createElement("button")
  button.id="motion-check"
  button.textContent="移动检查"
  button.style.cssText="pointer-events:auto;font-size:13px;color:inherit;cursor:pointer;white-space:nowrap"
  document.querySelector("#stage-info").append(button)
  const box=document.createElement("dialog")
  box.id="motion"
  box.innerHTML=`<style>
  #motion{width:min(940px,95vw);max-height:94vh;padding:20px;border:0;border-radius:16px;background:#14232e;color:#edf6fa;font:14px/1.5 system-ui;overflow:auto}
  #motion::backdrop{background:#071319aa}
  #motion section{display:flex;align-items:center;gap:10px;flex-wrap:wrap;margin:9px 0}
  #motion :is(button,select){background:#2a414f;color:white;cursor:pointer;padding:7px 12px;border-radius:7px;font:inherit;border:0;max-width:280px}
  #motion button:last-child{background:#147c70}
  #motion canvas{display:block;width:100%;height:auto;max-height:51vh;object-fit:contain;background:#09151e;border-radius:9px}
  #motion .peers label{display:flex;flex-direction:row;align-items:center;gap:5px}
  #motion input{appearance:auto;accent-color:#24bcab;width:16px;height:16px}
  #motion .peers{max-height:90px;overflow:auto}
  #motion output{color:#ffd39b}
  </style>
  <section><strong style="font-size:19px;margin-right:auto">移动检查</strong> 主体<select aria-label="主体"></select><button>关闭</button></section>
  <section class="peers"></section>
  <canvas></canvas>
  <section><select aria-label="方向"><option>向右</option><option>向左</option><option>向上</option><option>向下</option></select>
  <select aria-label="距离"><option>原位</option><option>¼ 宽</option><option>½ 宽</option><option selected>整宽</option></select>
  <output></output></section>
  <section><label style="flex-direction:row"><input id="contact" type="checkbox">补接触阴影（跳过已有投影）</label>
  <select aria-label="光向" id="lightSide"><option>自动估光</option><option>左侧来光</option><option>右侧来光</option><option>居中</option></select>
  <label style="flex-direction:row"><input id="lift" type="checkbox">减淡原位暗痕</label>
  <label style="flex-direction:row"><input id="grain" type="checkbox">补纹理</label>
  <label style="flex-direction:row"><input id="fringe" type="checkbox">边缘去色</label><label style="flex-direction:row"><input id="reviewRims" type="checkbox">标出复杂边缘</label></section>
  <section><button id="avoid" hidden>避让</button><span id="placement"></span></section>
  <section><span style="flex:1">按主体宽度预览。保存后拖动任一成员即可联动，背景固定。</span><button>解除联动</button><button>保存联动</button><button>应用位移并保存</button></section>`
  document.body.append(box)
  const [main,dir,dist]=box.querySelectorAll("select")
  const [close,avoid,unlink,save,apply]=box.querySelectorAll("button")
  const peers=box.querySelector(".peers"), canvas=box.querySelector("canvas"), note=box.querySelector("output")
  let doc, available, ids, dx, dy
  const shade=box.querySelector("#contact"),hint=box.querySelector("#placement")
  const light=box.querySelector("#lightSide"),clean=box.querySelector("#lift")
  const texture=box.querySelector("#grain"),edge=box.querySelector("#fringe")
  const review=box.querySelector("#reviewRims")
  let rims=[],repair=null
  review.onchange=texture.onchange=edge.onchange=()=>preview(true)
  light.onchange=clean.onchange=()=>preview(true)
  let patches=[],suggestion=0,chosen=null
  shade.onchange=()=>preview(true)
  avoid.onclick=()=>{chosen=suggestion;preview(true)}
  const group=id=>doc.motionGroups?.find(g=>g.includes(id))||[]
  close.onclick=()=>box.close()
  button.onclick=()=>{
    if(!board.events.enabled()||board.drag)return
    review.checked=texture.checked=edge.checked=clean.checked=false
    doc=board.doc
    available=doc.objects.filter(o=>!o.base&&!o.pending&&!o.hidden&&!o.shadowOf)
    if(!available.length)return board.events.status("请先拆出或添加可移动的素材",true)
    main.replaceChildren(...available.map((o,i)=>new Option(o.name||"素材 "+(i+1),o.id)))
    main.value=available.find(o=>board.selected.includes(o.id))?.id||available[0].id
    box.showModal()
    rebuild()
  }
  function rebuild(){
    ids=new Set([main.value,...group(main.value)])
    const hidden=doc.objects.filter(o=>o.hidden&&ids.has(o.id)).length
    peers.replaceChildren("一起移动"+(hidden?"（另含 "+hidden+" 个隐藏成员）":""))
    available.forEach((o,i)=>{
      if(o.id===main.value)return
      const label=document.createElement("label"), check=document.createElement("input")
      check.type="checkbox"
      check.checked=ids.has(o.id)
      check.disabled=!!group(o.id).length&&!check.checked
      check.onchange=()=>{check.checked?ids.add(o.id):ids.delete(o.id);preview()}
      label.append(check,(o.name||"素材 "+(i+1))+(check.disabled?"（已联动）":""))
      peers.append(label)
    })
    unlink.disabled=!group(main.value).length
    preview()
  }
  function preview(keep){
    if(keep!==true)chosen=null
    avoid.hidden=true
    hint.textContent=""
    const target=available.find(o=>o.id===main.value)
    const requested=bounds([target]).w*[0,.25,.5,1][dist.selectedIndex]
    const step=chosen??requested
    dx=step*[1,-1,0,0][dir.selectedIndex]
    dy=step*[0,0,-1,1][dir.selectedIndex]
    const follows=o=>ids.has(o.shadowOf||o.id)
    const visible=doc.objects.filter(o=>!o.hidden&&!o.pending)
    const subjects=visible.filter(o=>ids.has(o.id))
    const base=visible.slice(0,visible.indexOf(target)).findLast(o=>o.base&&!o.angle&&!o.flipX&&!o.flipY&&
      subjects.every(a=>a.x+a.w/2>=o.x&&a.x+a.w/2<o.x+o.w&&a.y+a.h>=o.y&&a.y+a.h<o.y+o.h))
    const side=[lightSide(board,base,target),1,-1,0][light.selectedIndex]
    light.disabled=!shade.checked
    const feet=subjects.filter(o=>!doc.objects.some(a=>a.shadowOf===o.id)).map(o=>contact(board,o,side)).filter(Boolean)
    patches=shade.checked?feet:[]
    texture.disabled=!clean.checked
    repair=clean.checked&&step?lift(board,base,feet,texture.checked):null
    const checks=(edge.checked||review.checked)&&step?subjects.map(o=>defringe(board,o)).filter(Boolean):[]
    rims=edge.checked?checks.filter(a=>a.count):[]
    // Keep the same framing when switching to the shorter move.
    const ratio=step?requested/step:1
    const area=bounds([...subjects,...subjects.map(o=>({...o,x:o.x+dx*ratio,y:o.y+dy*ratio}))])
    const margin=Math.min(area.w,area.h)*.22
    area.x-=margin;area.y-=margin;area.w+=2*margin;area.h+=2*margin
    const s=Math.min(2,1160/area.w,640/area.h)
    const w=canvas.width=Math.ceil(area.w*s)+80,h=canvas.height=Math.ceil(area.h*s)+80
    const ctx=canvas.getContext("2d",{willReadFrequently:true})
    function render(list,shift){
      ctx.clearRect(0,0,w,h)
      for(const o of list){
        const move=shift&&follows(o)
        if(move&&list===visible){
          const patch=patches.find(a=>a.owner===o)
          if(patch)ctx.drawImage(patch.canvas,40+(patch.x-area.x+dx)*s,40+(patch.y-area.y+dy)*s,patch.w*s,patch.h*s)
        }
        const rim=shift&&list===visible&&rims.find(a=>a.owner===o)
        if(rim){
          const matrix=imageMatrix(o,40+(o.x-area.x+dx)*s,40+(o.y-area.y+dy)*s,s)
          ctx.save()
          ctx.setTransform(matrix)
          ctx.drawImage(rim.canvas,0,0,o.w,o.h)
          ctx.restore()
          continue
        }
        if(shift&&repair?.base===o){
          ctx.drawImage(repair.canvas,40+(o.x-area.x)*s,40+(o.y-area.y)*s,o.w*s,o.h*s)
          continue
        }
        board.paint(ctx,o,40+(o.x-area.x+(move?dx:0))*s,40+(o.y-area.y+(move?dy:0))*s,s)
      }
      return ctx.getImageData(0,0,w,h).data
    }
    const before=render(subjects,false),moving=render(subjects,true)
    const obstacles=visible.filter(o=>!follows(o)&&!o.base&&!o.shadowOf&&o.crop)
    const stationary=render(obstacles,false)
    let overlap=0
    for(let i=3;i<stationary.length;i+=4){
      if(stationary[i]>128 && moving[i]>128 && before[i]<128) overlap++
    }
    if(overlap>25){
      suggestion=Math.min(Math.floor(step)-1,clearance(before,stationary,w,h,dir.selectedIndex,s))
      if(suggestion>0){
        avoid.hidden=false
        avoid.textContent="预览避让 · "+suggestion+" px"
      }else hint.textContent="同方向空间不足，建议换方向"
    }else if(chosen!==null)hint.textContent="已缩短位移，未检测到新增遮挡"
    if(overlap>25){
      const first=visible.indexOf(subjects[0]),last=visible.indexOf(subjects.at(-1))
      const order=obstacles.every(o=>visible.indexOf(o)<first)?"移动素材在前":obstacles.every(o=>visible.indexOf(o)>last)?"移动素材在后":"前后层级交错"
      hint.textContent+=" · "+order
    }
    const risk=step&&supportChange(board,base,feet,dx,dy)
    if(risk)hint.textContent+=" · "+risk
    if(shade.checked)hint.textContent+="  ·  应用时新增 "+patches.length+" 层阴影"
    if(patches.length)hint.textContent+=" · "+(side>0?"左亮，影向右":side<0?"右亮，影向左":"居中柔影")
    if(clean.checked)hint.textContent+=repair?" · 已预览暗痕减淡":" · 未找到适合减淡的区域"
    if(clean.checked&&texture.checked)hint.textContent+=repair?.detail?" · 已补局部纹理":" · 未匹配到纹理"
    if(edge.checked)hint.textContent+=" · 去色 "+rims.reduce((n,a)=>n+a.count,0)+" 像素"
    if(checks.length){
      const tones=new Set(checks.map(a=>a.model?(a.model.tint?"白底":"黑底"):"局部检查"))
      hint.textContent+=" · "+[...tones].join(" / ")
    }
    const after=render(visible,true)
    if(review.checked){
      let marked=0
      for(const {owner:o,review:tiles,canvas:src} of checks){
        ctx.save()
        ctx.setTransform(imageMatrix(o,40+(o.x-area.x+dx)*s,40+(o.y-area.y+dy)*s,s))
        ctx.strokeStyle="#00dae9";ctx.lineWidth=2/s
        for(const [x,y] of tiles){
          ctx.strokeRect(x*o.w/src.width,y*o.h/src.height,Math.min(32,src.width-x)*o.w/src.width,Math.min(32,src.height-y)*o.h/src.height)
          marked++
        }
        ctx.restore()
      }
      hint.textContent+=marked?" · 青框为复杂边缘，仅供复核":" · 无待复核框"
    }
    save.disabled=ids.size<2
    apply.disabled=!step
    if(!step){note.textContent="原位预览，未修改画布";return}
    if(visible.some(o=>!board.images.get(o.src)?.im?.naturalWidth)){
      note.textContent="图片未就绪，请载入后重试";apply.disabled=true;return
    }
    const {tested,regions}=scan(before,after,moving,w,h)
    ctx.strokeStyle="#ff852b";ctx.lineWidth=2
    for(const [x,y] of regions)ctx.strokeRect(x+1,y+1,22,22)
    note.textContent=Math.round(step)+" px · "+(overlap>25?"与其他素材新增重叠 · ":"")+(regions.length?"橙框标出疑似重复纹理，请核对":tested<30?"可检查纹理不足，请目视核对":"未发现明显重复纹理，仍需检查阴影和补图")
  }
  async function commit(move,remove){
    if(board.doc!==doc||board.drag||!board.events.enabled())return box.close()
    let shadows=[]
    let updated=null,bitmaps=[]
    if(move&&(patches.length||repair||rims.length)){
      const signature=JSON.stringify(doc.objects)
      box.inert=true
      box.oncancel=e=>e.preventDefault()
      try{
        for(const rim of rims)bitmaps.push(await persistLift(board,rim))
        if(repair)updated=await persistLift(board,repair)
        shadows=await Promise.all(patches.map(p=>saveContact(board,p)))
        if(board.doc!==doc||signature!==JSON.stringify(doc.objects)||!box.open)throw Error("画布已变化，请重新预览")
      }catch(e){note.textContent=e.message;return}
      finally{box.inert=false;box.oncancel=null}
    }
    board.events.checkpoint()
    bitmaps.forEach((a,i)=>Object.assign(rims[i].owner,a,{edgeCleanSrc:a.src}))
    if(updated)Object.assign(repair.base,updated)
    for(const sh of shadows)doc.objects.splice(doc.objects.findIndex(o=>o.id===sh.shadowOf),0,sh)
    const groups=(doc.motionGroups||[]).filter(g=>!g.includes(main.value))
    if(!remove&&ids.size>1)groups.push([...ids])
    doc.motionGroups=groups
    if(move){
      const items=doc.objects.filter(o=>ids.has(o.id)&&!o.base&&!o.pending)
      for(const o of items){o.x+=dx;o.y+=dy;o.stack=null}
      board.syncShadows?.()
      board.settle([...items,...doc.objects.filter(o=>ids.has(o.shadowOf))])
    }
    box.close()
    board.events.changed(remove?"解除联动":move?"组合移动":"保存联动")
  }
  main.onchange=rebuild
  dir.onchange=dist.onchange=preview
  unlink.onclick=()=>commit(false,true)
  save.onclick=()=>commit(false,false)
  apply.onclick=()=>commit(true,false)
}
