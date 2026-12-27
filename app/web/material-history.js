import {captureVersion,previewVersion} from "./material-restore.js"
import {sameSourceGroup} from "./source-groups.js"
// Store transitions separately from the undo stack. A restored document keeps the journal.
export function materialHistory(board, isMaterial, destination) {
  let before=new Map(), journal=[], project
  let restoring=null
  function snapshot(){
    const all=board.doc.objects
    const result=new Map()
    for(const o of all.filter(isMaterial)){
      const bg=destination(all,o)
      const source=all.find(a=>a.base&&sameSourceGroup(a,o))
      result.set(o.id,{version:captureVersion(board.doc,o),id:o.id,name:o.name,src:o.src,source:o.sourceName||source?.name,
        hidden:!!o.hidden,at:bg?.id,place:o.hidden?"已隐藏":bg?.name||"画布空白处",
        x:Math.round(o.x),y:Math.round(o.y),shape:[o.w,o.h,o.angle||0,!!o.flipX,!!o.flipY].join(),
        light:JSON.stringify(o.lighting),mask:o.maskOriginal,copy:o.copiedFrom,shelf:o.fromShelf})
    }
    return result
  }
  function append(o,action,detail,baseline=false){
    journal.push({version:o.version,id:o.id,name:o.name,action,detail,time:baseline?null:Date.now(),canvas:project.name})
  }
  function start(p){
    project=p
    before=snapshot()
    journal=board.doc.materialHistory||[]
    const known=new Set(journal.filter(e=>e.version&&!e.inherited).map(e=>e.id))
    for(const o of before.values())if(!known.has(o.id)){
      append(o,"已有素材 · 起始状态",(o.source?"来源 "+o.source+" · ":"")+"当前在 "+o.place,true)
    }
    board.doc.materialHistory=journal
  }
  function update(reason=""){
    if(!project||board.drag)return
    const after=snapshot()
    const log=(o,action,detail)=>append(o,reason?reason+" · "+action:action,detail)
    for(const [id,o] of after){
      const prev=before.get(id)
      if(restoring?.id===id){
        const e=restoring.event
        log(o,"恢复历史版本",(e.time?new Date(e.time).toLocaleString("zh-CN"):"起始状态")+" · "+o.place)
        continue
      }
      if(!prev){
        const obj=board.doc.objects.find(a=>a.id===id)
        const restored=journal.some(e=>e.id===id)
        if(!restored&&Array.isArray(obj.historySeed)){
          for(const e of obj.historySeed)journal.push({...e,id,inherited:true})
        }
        delete obj.historySeed
        const parent=o.copy&&before.get(o.copy)
        if(!restored&&parent&&!journal.some(e=>e.id===id)){
          for(const e of board.historyFor(parent.id))journal.push({...e,id,inherited:true})
        }
        const action=restored?"恢复素材":o.copy?"复制素材":o.shelf?"从素材库放入":"提取素材"
        log(o,action,(parent?.name||o.source||"来源未记录")+" → "+o.place)
        continue
      }
      if(o.name!==prev.name)log(o,"重命名",prev.name+" → "+o.name)
      if(o.hidden!==prev.hidden)log(o,o.hidden?"隐藏素材":"显示素材",prev.place+" → "+o.place)
      else if(o.at!==prev.at)log(o,o.at?"移入画面":"移出画面",prev.place+" → "+o.place)
      else if(o.x!==prev.x||o.y!==prev.y)log(o,"调整位置",o.place+" · ("+prev.x+", "+prev.y+") → ("+o.x+", "+o.y+")")
      if(o.shape!==prev.shape)log(o,"调整尺寸或方向",o.place)
      if(o.src!==prev.src)log(o,o.light!==prev.light||o.light?"调整光影":o.mask||prev.mask?"修改蒙版":"更新素材",o.place)
    }
    for(const [id,o] of before)if(!after.has(id))log(o,"移除素材","原位置 · "+o.place)
    restoring=null
    before=after
    board.doc.materialHistory=journal
  }
  board.historyRestore=(id,event)=>{restoring={id,event}}
  board.historyStart=start
  board.historyUpdate=update
  board.historyFor=id=>journal.filter(e=>e.id===id).map(({version,...e})=>e)
  board.historyMark=(o,action)=>{const item=before.get(o.id);if(item)append(item,action,item.place)}
}

export function historyPanel(board,view,bar,closeView){
  const button=document.createElement("button")
  button.className="rel-history"
  button.textContent="流转记录"
  button.setAttribute("aria-expanded","false")
  bar.prepend(button)
  const panel=document.createElement("aside")
  panel.className="rel-journal"
  panel.hidden=true
  panel.innerHTML=`<header><strong>流转记录</strong><button aria-label="关闭流转记录">×</button></header>
    <nav><button>当前素材</button><button>全部记录</button></nav>
    <p></p><ol></ol><small>按时间倒序 · 所在画面按素材中心下方的底图判断</small>`
  view.append(panel)
  const [one,all]=panel.querySelectorAll("nav button")
  const list=panel.querySelector("ol")
  let current,global=false
  function render(m){
    current=m
    if(panel.hidden)return
    const records=board.doc.materialHistory||[]
    const full=global||!m
    const events=full?records.filter(e=>!e.inherited):records.filter(e=>e.id===m.id)
    one.disabled=!m
    one.setAttribute("aria-pressed",String(!full))
    all.setAttribute("aria-pressed",String(full))
    panel.querySelector("p").textContent=(full?"本画布":m.name)+" · "+events.length+" 条"
    list.replaceChildren()
    for(const e of events.slice().reverse()){
      const li=document.createElement("li")
      const title=document.createElement("b"),detail=document.createElement("div"),time=document.createElement("time")
      title.textContent=(e.inherited?"来源 · ":"")+e.action
      detail.textContent=(full?e.name+" · ":"")+e.detail
      time.textContent=(e.time?new Date(e.time).toLocaleString("zh-CN",{hour12:false}):"更早的操作未记录")+(e.canvas?" · "+e.canvas:"")
      const available=e.version?.[0]?.data?.id===e.id&&!e.inherited
      const hint=document.createElement("span")
      hint.textContent=available?"预览恢复 ›":"仅记录"
      if(available){
        li.className="recoverable"
        li.tabIndex=0
        li.setAttribute("role","button")
        li.onclick=()=>previewVersion(board,e,closeView)
        li.onkeydown=ev=>{
          if(ev.key==="Enter"||ev.key===" "){ev.preventDefault();li.click()}
        }
      }else hint.title="此条目没有可独立恢复的素材版本"
      li.append(hint,title,detail,time);list.append(li)
    }
    if(!events.length)list.textContent="暂无流转记录"
    list.scrollTop=0
  }
  function toggle(show){
    panel.hidden=!show;button.setAttribute("aria-expanded",String(show));render(current)
  }
  button.onclick=()=>toggle(panel.hidden)
  one.onclick=()=>{global=false;render(current)}
  all.onclick=()=>{global=true;render(current)}
  panel.querySelector("header button").onclick=()=>toggle(false)
  return {render,toggle,panel}
}
