import {bounds,uid} from "./board.js"
import {request} from "./projects.js"

// First obstacle along each occupied scanline. Preserve clearance when shortening a move.
export function clearance(source,stationary,w,h,direction,scale){
  const vertical=direction>=2, reverse=direction===1||direction===2
  const length=vertical?h:w
  let nearest=Infinity
  for(let row=0;row<(vertical?w:h);row++){
    let last=-Infinity
    for(let t=0;t<length;t++){
      const p=reverse?length-1-t:t
      const i=4*(vertical?p*w+row:row*w+p)+3
      if(stationary[i]>96 && source[i]<96)nearest=Math.min(nearest,t-last)
      if(source[i]>96)last=t
    }
  }
  return Math.max(0,Math.floor((nearest-2)/scale)-10)
}

// Infer a contact patch from the bottom opaque band, ignoring transparent crop margins.
export function contact(board,o,side=0){
  const b=bounds([o]), s=Math.min(3,640/Math.max(b.w,b.h))
  const c=document.createElement("canvas")
  const w=c.width=Math.ceil(b.w*s),h=c.height=Math.ceil(b.h*s)
  const ctx=c.getContext("2d")
  board.paint(ctx,o,(o.x-b.x)*s,(o.y-b.y)*s,s)
  const pixels=ctx.getImageData(0,0,w,h).data
  let bottom=-1,left=w,right=-1
  for(let y=h-1;y>=0;y--){
    if(bottom>=0&&bottom-y>Math.max(2,h*.038))break
    for(let x=0;x<w;x++)if(pixels[(y*w+x)*4+3]>150){
      if(bottom<0)bottom=y
      left=Math.min(x,left);right=Math.max(x,right)
    }
  }
  if(right<=left)return null
  const width=(right-left+1)/s, height=Math.min(width*.32,b.h*.2)
  const canvas=document.createElement("canvas")
  const spread=side?1.6:1
  canvas.width=400;canvas.height=80
  const g=canvas.getContext("2d")
  if(side<0){g.translate(400,0);g.scale(-1,1)}
  const layers=side?[[265,35,133,32,.27],[209,39,83,20,.52]]:[[200,39,177,39,.32],[200,38,118,19,.54]]
  for(const [x,y,rx,ry,a] of layers){
    g.save();g.translate(x,y);g.scale(rx,ry)
    const fill=g.createRadialGradient(0,0,0,0,0,1)
    fill.addColorStop(0,`rgba(45,26,12,${a})`)
    fill.addColorStop(.55,`rgba(45,26,12,${a*.72})`)
    fill.addColorStop(1,"rgba(45,26,12,0)")
    g.fillStyle=fill;g.fillRect(-1,-1,2,2);g.restore()
  }
  return {canvas,contactWidth:width,owner:o,x:b.x+(left+right+1)/(2*s)-width*spread,y:b.y+(bottom+1)/s-height*.53,w:width*2*spread,h:height}
}

export async function saveContact(board,{canvas,owner,x,y,w,h}){
  const b=bounds([owner]),form=new FormData()
  form.set("image",await new Promise(resolve=>canvas.toBlob(resolve)),"contact.png")
  const asset=await request("/studio/assets",{method:"POST",body:form})
  await board.image(asset.url,true)
  return {id:uid(),src:asset.url,name:(owner.name||"素材")+" · 接触阴影",shadowOf:owner.id,
    crop:[0,0,canvas.width,canvas.height],x,y,w,h,base:false,
    anchor:{x:(x-b.x)/b.w,y:(y-b.y)/b.h,w:w/b.w,h:h/b.h}}
}
