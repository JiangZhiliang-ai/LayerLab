import {grain} from "./surface.js"
import {request} from "./projects.js"

const luminance=(p,i)=>(p[i]*.2126+p[i+1]*.7152+p[i+2]*.0722)
const clamp=x=>Math.min(1,Math.max(0,x))

// Compare paired bands above the support point. Require a consistent sign across rows.
export function lightSide(board,base,subject){
  if(!base)return 0
  const c=document.createElement("canvas")
  c.width=96;c.height=64
  const g=c.getContext("2d")
  const im=board.images.get(base.src)?.im
  if(!im?.naturalWidth)return 0
  g.drawImage(im,...(base.crop||[0,0,im.naturalWidth,im.naturalHeight]),0,0,96,64)
  const p=g.getImageData(0,0,96,64).data
  let votes=0
  const end=Math.min(64,Math.round(64*(subject.y+subject.h-base.y)/base.h))
  for(let y=Math.max(0,end-32);y<end;y++){
    let delta=0,n=0
    for(let x=2;x<31;x++){
      const i=4*(96*y+x),j=4*(96*y+95-x)
      if(p[i+3]<240||p[j+3]<240)continue
      delta+=luminance(p,i)-luminance(p,j);n++
    }
    if(n>=16&&Math.abs(delta/n)>15)votes+=Math.sign(delta)
  }
  return Math.abs(votes)>=16?Math.sign(votes):0
}

// Restrict correction to soft dark troughs around original contact points.
// Sample below the footprint and use one shared gain for overlapping patches.
export function lift(board,base,feet,texture=false){
  if(!base||!feet.length)return null
  const im=board.images.get(base.src)?.im
  if(!im?.naturalWidth)return null
  const crop=base.crop||[0,0,im.naturalWidth,im.naturalHeight]
  const [, ,w,h]=crop
  if(w*h>16000000||!Number.isInteger(w)||!Number.isInteger(h))return null
  const canvas=document.createElement("canvas")
  canvas.width=w;canvas.height=h
  const g=canvas.getContext("2d",{willReadFrequently:true})
  g.drawImage(im,...crop,0,0,w,h)
  const changes=new Map()
  for(const foot of feet){
    const sx=w/base.w,sy=h/base.h
    const cx=(foot.x+foot.w/2-base.x)*sx,cy=(foot.y+foot.h*.53-base.y)*sy
    const rx=foot.contactWidth*1.26*sx,ry=foot.h*1.36*sy
    if(rx<6||ry<4||cy+ry>=h||cy<0||cx<0||cx>=w)continue
    const x0=Math.max(0,Math.floor(cx-rx)-3),y0=Math.max(0,Math.floor(cy-ry)-3)
    const width=Math.min(w,Math.ceil(cx+rx)+4)-x0,height=Math.min(h,Math.ceil(cy+ry)+1)-y0
    const p=g.getImageData(x0,y0,width,height).data
    const field=new Float32Array(width*height)
    for(let x=2;x<width-2;x++){
      let ref=0
      for(let j=-8;j<=8;j++)for(let k=2;k<=6;k++)
        ref+=luminance(p,4*((height-k)*width+Math.min(width-1,Math.max(0,x+j))))/85
      for(let y=2;y<height-2;y++){
        const i=4*(y*width+x),l=luminance(p,i)
        const r=Math.hypot((x+x0-cx)/rx,(y+y0-cy)/ry)
        if(p[i+3]<255||r>=1||ref-l<13||l<55)continue
        const edge=Math.max(...[-2,2,-2*width,2*width].map(d=>Math.abs(luminance(p,i+d*4)-l)))
        const gain=Math.round(Math.min(42,(ref-l-13)*.85)*clamp((1-r)*2.6)*clamp((66-edge)/28))
        field[y*width+x]=gain
      }
    }
    for(let y=2;y<height-2;y++){
      for(let x=2;x<width-2;x++){
        let total=0
        for(let j=-2;j<=2;j++)for(let k=-2;k<=2;k++)total+=field[(y+j)*width+x+k]
        const gain=Math.round(total/25)
        if(gain>0&&p[4*(y*width+x)+3]===255){
          const k=(y+y0)*w+x+x0
          if(gain>(changes.get(k)||0))changes.set(k,gain)
        }
      }
    }
  }
  if(!changes.size)return null
  const data=g.getImageData(0,0,w,h)
  const detail=texture?grain(data,w,h,changes,Math.max(12,Math.round(Math.min(...feet.map(f=>f.contactWidth))*h/base.h*.78))):0
  for(const [k,v] of changes)for(let c=0;c<3;c++)data.data[k*4+c]+=v
  g.putImageData(data,0,0)
  return {canvas,base,detail}
}

export async function persistLift(board,{canvas}){
  const form=new FormData()
  form.set("image",await new Promise(resolve=>canvas.toBlob(resolve)),"background.png")
  const asset=await request("/studio/assets",{method:"POST",body:form})
  await board.image(asset.url,true)
  return {src:asset.url,asset:asset.id,crop:[0,0,asset.width,asset.height]}
}

// A large change in the strip under the feet is a warning, not a depth estimate.
export function supportChange(board,base,feet,dx,dy){
  if(!base)return ""
  const c=document.createElement("canvas")
  c.width=32;c.height=4
  const g=c.getContext("2d",{willReadFrequently:true})
  const im=board.images.get(base.src)?.im
  if(!im?.naturalWidth)return ""
  const [x,y,w,h]=base.crop||[0,0,im.naturalWidth,im.naturalHeight]
  for(const p of feet){
    const size=p.contactWidth
    function sample(tx,ty){
      const u=(p.x+p.w/2-size*.35+tx-base.x)/base.w,v=(p.y+p.h*.53+size*.12+ty-base.y)/base.h
      if(u<0||v<0||u+size*.7/base.w>1||v+size*.1/base.h>1)return null
      g.clearRect(0,0,32,4)
      g.drawImage(im,x+u*w,y+v*h,size*.7*w/base.w,size*.1*h/base.h,0,0,32,4)
      const a=g.getImageData(0,0,32,4).data
      return [0,1,2].map(k=>a.reduce((sum,val,i)=>sum+(i%4===k?val:0),0)/128)
    }
    const a=sample(0,0),b=sample(dx,dy)
    if(!b)return "落点超出背景采样范围"
    if(a&&Math.hypot(...a.map((v,i)=>v-b[i]))>64)return "底部材质或亮度变化较大，请核对落点"
  }
  return ""
}
