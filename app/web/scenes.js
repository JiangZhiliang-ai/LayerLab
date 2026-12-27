import {imageMatrix} from "./layer-geometry.js"

export const isMaterial=o=>!o.base && !o.shadowOf && (o.originalSrc || o.fromShelf || o.job || o.stack)
export function destination(items,o,includeHidden=false){
  if(o.hidden&&!includeHidden)return null
  const center={x:o.x+o.w/2,y:o.y+o.h/2}
  for(let i=items.indexOf(o)-1;i>=0;i--){
    const b=items[i]
    if((b.hidden&&!includeHidden)||b.shadowOf||isMaterial(b))continue
    const p=imageMatrix(b).inverse().transformPoint(center)
    if(p.x>=0&&p.x<b.w&&p.y>=0&&p.y<b.h)return b
  }
  return null
}

// Grouping is derived, never a change to paint order or original provenance.
export function scenes(items){
  const bases=new Map(), owner=new Map(), groups=new Map()
  const byId=new Map()
  for(const o of items){
    byId.set(o.id,o)
    if(o.stack&&o.base)bases.set(o.stack,o)
  }
  for(const o of items){
    // A cast shadow sits below its subject. Resolve the subject first, even
    // when the copied material has left its original stack for another scene.
    const subject=byId.get(o.shadowOf)||o
    const base=bases.get(subject.stack) || (isMaterial(subject)&&destination(items,subject,true)) || subject
    owner.set(o,base)
    if(!groups.has(base))groups.set(base,[])
    groups.get(base).push(o)
  }
  const labels=new Map(), counts=new Map()
  for(const base of [...groups.keys()].sort((a,b)=>a.x-b.x)){
    const name=sceneName(base), n=(counts.get(name)||0)+1
    counts.set(name,n)
    labels.set(base,n===1?name:name+" ("+n+")")
  }
  return {owner,groups,labels}
}
export function sceneName(base){
  const name=base.sourceName||base.name||"未命名"
  return ({"room-study.png":"午后家居","shoreline.jpg":"日落海岸"})[name]||name.replace(/\.(png|jpe?g|webp)$/i,"")
}

// The export follows the same visual grouping as the layer list. Original
// source groups can still include a copy now sitting over a different photo.
export function selectedScene(board){
  if(board.currentFrame || !board.items.length)return null
  const {owner,groups,labels}=scenes(board.doc.objects)
  const base=owner.get(board.items[0])
  if(!base || base.angle || isMaterial(base) || base.shadowOf ||
    board.items.some(o=>owner.get(o)!==base))return null
  const layers=groups.get(base)
  if(layers.length<2 || base!==layers[0] || layers.some(o=>o.pending))return null
  return {base,layers,name:labels.get(base)}
}
