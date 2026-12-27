import {bounds} from "./board.js"

const r=k=>document.getElementById("r-"+k)
const geometry=o=>[o.src,o.x,o.y,o.w,o.h,o.angle,o.flipX,o.flipY,o.hidden,o.crop].join()
const bitmap=o=>({src:o.src,asset:o.asset,crop:o.crop})
export function bindLighting({board,selected,run,api,raster,region,object,checkpoint,changed,status}){
  function drop(sh){
    const doc=board.doc
    doc.objects.splice(doc.objects.indexOf(sh),1)
    for(const f of doc.frames)if(f.members)f.members=f.members.filter(id=>id!==sh.id)
    if(board.selected.includes(sh.id))board.selected=board.selected.filter(id=>id!==sh.id)
  }
  const remove=o=>board.doc.objects.filter(sh=>sh.shadowOf===o.id).forEach(drop)
  board.syncShadows=()=>{
    const list=board.doc.objects
    for(const sh of list.filter(a=>a.shadowOf)){
      const owner=list.find(o=>o.id===sh.shadowOf)
      if(!owner){drop(sh);continue}
      if(owner.hidden&&!sh.hidden){sh.hidden=true;sh.hiddenByOwner=true}
      if(!owner.hidden&&sh.hiddenByOwner){delete sh.hidden;delete sh.hiddenByOwner}
      const b=bounds([owner]),a=sh.anchor
      sh.stack=owner.stack
      if(!a)continue
      sh.x=b.x+b.w*a.x;sh.y=b.y+b.h*a.y
      sh.w=b.w*a.w;sh.h=b.h*a.h
    }
  }
  r("unlight").onclick=async()=>{
    const o=selected(),base=o?.lightBase
    if(!base)return
    try{
      await board.image(base.src,!!base.crop)
      if(!board.doc.objects.includes(o)||o.lightBase!==base)return
      checkpoint();remove(o)
      Object.assign(o,base)
      delete o.lightBase;delete o.lighting
      changed();status("已还原调色前的素材")
    }catch(e){status(e.message,true)}
  }
  r("light").onclick=()=>{
    const o=selected()
    if(!o||o.shadowOf)return
    const b=bounds([o])
    const bg=board.doc.objects.slice(0,board.doc.objects.indexOf(o)).findLast(a=>{
      if(a.hidden||a.shadowOf||a.pending||(a.crop&&!a.base))return false
      const box=bounds([a]),cx=b.x+b.w/2,cy=b.y+b.h/2
      return cx>=box.x&&cy>=box.y&&cx<=box.x+box.w&&cy<=box.y+box.h
    })
    if(!bg)return status("先把物体拖到另一张图片上方",true)
    const before=geometry(o),scene=geometry(bg)
    const options={amount:+r("color").value,opacity:+r("alpha").value,direction:r("direction").value}
    return run(o,async(s,check)=>{
      const clean=o.lightBase||bitmap(o)
      const transformed=o.angle||o.flipX||o.flipY
      const source={...o,...clean}
      const id=!o.lightBase?s.src:await raster(board,transformed&&o.angle?source:
        {...source,x:0,y:0,w:b.w*s.sx,h:b.h*s.sy},o.angle?region([o]):
        {x:0,y:0,w:Math.round(b.w*s.sx),h:Math.round(b.h*s.sy)})
      const base=transformed?bitmap(await object({id,name:o.name})):clean
      const rect=region([bg]),scaled={...bg,x:(bg.x-rect.x)*s.sx,y:(bg.y-rect.y)*s.sy,w:bg.w*s.sx,h:bg.h*s.sy}
      const src=await raster(board,scaled,region([scaled]))
      const fx=await api("light",{src,layer:{id,x:Math.round((b.x-rect.x)*s.sx),y:Math.round((b.y-rect.y)*s.sy)},...options})
      const lit=await object({id:fx.id,name:o.name})
      const sh=fx.shadow&&await object({id:fx.shadow.id,name:o.name+" · 投影"})
      check()
      if(!board.doc.objects.includes(bg)||geometry(o)!==before||geometry(bg)!==scene)throw Error("位置或背景已变更，请重新融合")
      checkpoint();remove(o)
      // Keep a clean raster in the same coordinate system when baking transforms.
      Object.assign(o,bitmap(lit),b,{angle:0,flipX:false,flipY:false,lightBase:base,lighting:options})
      if(sh){
        Object.assign(sh,{shadowOf:o.id,base:false,sourceGroup:o.sourceGroup,sourceName:o.sourceName,
          anchor:{x:fx.shadow.dx/lit.w,y:fx.shadow.dy/lit.h,w:sh.w/lit.w,h:sh.h/lit.h}})
        board.doc.objects.splice(board.doc.objects.indexOf(o),0,sh)
      }
      board.syncShadows()
      board.settle(sh?[sh,o]:[o]);changed()
      status(sh?"光影已更新，投影跟随素材移动":"光影已更新，无投影")
    })
  }
}
