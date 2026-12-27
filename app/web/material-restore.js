import {layerBounds} from "./layer-geometry.js"

// Retain image references, not image bytes. Snapshot linked shadows and frame memberships.
export function captureVersion(doc,o){
  const layers=doc.objects
  return [o,...layers.filter(a=>a.shadowOf===o.id)].map(a=>{
    const index=layers.indexOf(a)
    const {historySeed,pending,started,...data}=a
    return {data:structuredClone(data),index,below:layers[index-1]?.id,above:layers[index+1]?.id,
      frames:doc.frames.filter(f=>f.members?.includes(a.id)).map(f=>f.id)}
  })
}

export function previewVersion(board,event,closeView){
  const doc=board.doc
  const versions=structuredClone(event.version)
  const item=versions[0].data
  const removed=event.action.endsWith("移除素材")
  const dialog=document.createElement("dialog")
  dialog.className="material-version"
  dialog.innerHTML=`<form method="dialog"><header><strong></strong><button aria-label="关闭预览">×</button></header>
    <p></p><canvas width="720" height="390"></canvas><div></div>
    <p>仅恢复这件素材和关联投影，保留其他图层及后续记录。可用 ⌘Z 撤销。</p>
    <footer><button>取消</button><button type="button" disabled>恢复此版本</button></footer></form>`
  const confirm=dialog.querySelector("button[type=button]")
  const info=dialog.querySelector("div")
  dialog.querySelector("strong").textContent=removed?"恢复删除前的素材":"预览历史版本"
  dialog.querySelector("p").textContent=item.name+" · "+(event.time?new Date(event.time).toLocaleString("zh-CN"):"起始状态")
  info.textContent="读取素材中…"
  dialog.onclose=()=>dialog.remove()
  document.body.append(dialog)
  dialog.showModal()
  const state=JSON.stringify(doc.objects)
  Promise.all(versions.map(({data})=>board.image(data.src,!!data.crop))).then(()=>{
    if(!dialog.open)return
    const canvas=dialog.querySelector("canvas"),ctx=canvas.getContext("2d")
    const b=layerBounds(item),z=Math.min(680/b.w,350/b.h)
    ctx.translate((720-b.w*z)/2,(390-b.h*z)/2)
    for(const {data} of [...versions].reverse())if(!data.hidden||data===item)
      board.paint(ctx,data,(data.x-b.x)*z,(data.y-b.y)*z,z)
    info.textContent=Math.round(item.w)+" × "+Math.round(item.h)+" px　位置 ("+Math.round(item.x)+", "+Math.round(item.y)+")　"+Math.round(item.angle||0)+"°"+(item.hidden?"　已隐藏":"")
    confirm.disabled=false
  }).catch(()=>{info.textContent="找不到这个版本对应的本机图片，画布未改动。"})
  confirm.onclick=()=>{
    if(board.doc!==doc||JSON.stringify(doc.objects)!==state||board.drag||doc.objects.some(a=>a.pending)){
      info.textContent="画布正在变化，请等待操作结束后重新预览。";return
    }
    const old=doc.objects.filter(a=>a.id===item.id||a.shadowOf===item.id)
    // A legacy snapshot can predate the separation of the two PSD groups.
    // Restore pixels and geometry without reattaching to the original group.
    const owner=old.find(a=>a.id===item.id)||doc.objects.find(a=>a.base&&a.stack&&a.stack===item.stack)
    if(owner?.sourceGroup)for(const v of versions)v.data.sourceGroup=owner.sourceGroup
    const result=doc.objects.filter(a=>!old.includes(a))
    for(const v of versions.sort((a,b)=>a.index-b.index)){
      const below=result.findIndex(a=>a.id===v.below),above=result.findIndex(a=>a.id===v.above)
      result.splice(below>=0?below+1:above>=0?above:v.index,0,v.data)
    }
    board.events.checkpoint()
    dialog.close()
    closeView()
    doc.objects=result
    for(const f of doc.frames)if(f.members){
      f.members=f.members.filter(id=>!old.some(a=>a.id===id))
      for(const v of versions)if(v.frames.includes(f.id)&&!f.members.includes(v.data.id))f.members.push(v.data.id)
    }
    board.events.layout(doc)
    board.select([item.id])
    board.historyRestore(item.id,event)
    board.events.changed()
    board.events.status("已恢复「"+item.name+"」"+(item.hidden?"（隐藏）":"")+" · 可撤销")
  }
}
