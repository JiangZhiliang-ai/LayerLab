// Borrow only local luminance variation from a parallel strip below the contact.
// Reject high contrast contours, transparent donors and mismatched material colours.
export function grain(data,w,h,changes,offset){
  const p=data.data
  const l=i=>(p[i]+2*p[i+1]+p[i+2])/4
  // Choose one strip per repair to avoid seams between neighbouring samples.
  const edits=[]
  let best=-Infinity
  const initial=offset
  for(const ratio of [1,1.25,.8]){
    const d=Math.round(initial*ratio)
    let score=0
    for(const [k,gain] of changes){
      if(gain<6||Math.floor(k/w)+d>=h-5)continue
      const j=(k+d)*4
      const contrast=Math.abs(l(j)-l(j+4*w))+Math.abs(l(j)-l(j+12*w))
      const colour=Math.abs(l(j)-l(k*4)-gain)
      score+=p[j+3]!==255||contrast>32||colour>32?-2:Math.min(1,contrast/6)-colour/64
    }
    if(score>best){best=score;offset=d}
  }
  if(best<=0)offset=initial
  for(const [k,gain] of changes){
    const x=k%w,y=Math.floor(k/w)
    if(gain<3||x<4||x>=w-5||y<4||y+offset>=h-4)continue
    const i=k*4,j=i+offset*w*4
    if(p[j+3]!==255||Math.abs(l(j)-l(i)-gain)>32||
       Math.abs(p[i]-p[i+2]-p[j]+p[j+2])>32)continue
    let avg=0,lo=255,hi=0,contrast=0
    for(let dy=-4;dy<=4;dy++)for(let dx=-4;dx<=4;dx+=2){
      const d=4*(dy*w+dx),v=l(j+d)
      lo=Math.min(lo,v);hi=Math.max(hi,v)
      avg+=v
      contrast+=Math.abs(l(i+d)-l(i+d+4))
    }
    if(hi-lo>32||hi-lo<3||contrast>135)continue
    const residual=Math.max(-6,Math.min(6,l(j)-avg/45))
    const amount=Math.round(residual*Math.min(1,gain/16)*Math.min(1,(135-contrast)/72))
    if(amount)edits.push([i,amount])
  }
  for(const [i,a] of edits)for(let c=0;c<3;c++)p[i+c]+=a
  return edits.length
}

// Estimate a neutral matte only if independent alpha bands agree. A naturally
// dark subject has little brightness slope, even if all low-alpha pixels are dark.
export function matte(p){
  const bands=Array.from({length:3},()=>({a:0,n:0,rgb:[0,0,0]}))
  let solid=0
  for(let i=0;i<p.length;i+=4){
    const a=p[i+3]
    if(a>=250)solid++
    if(a<20||a>236)continue
    const b=bands[a<76?0:a<164?1:2]
    b.a+=a/255;b.n++
    for(let k=0;k<3;k++)b.rgb[k]+=p[i+k]
  }
  if(solid<48||bands.some(b=>b.n<24))return null
  for(const b of bands){b.a/=b.n;b.rgb=b.rgb.map(v=>v/b.n)}
  const [lo,mid,hi]=bands
  for(const tint of [0,255]){
    const distance=b=>b.rgb.reduce((s,v)=>s+Math.abs(v-tint),0)/3
    const delta=distance(hi)-distance(lo)
    if(delta<14||distance(mid)<distance(lo)+delta*.17||distance(mid)>distance(hi)-delta*.17)continue
    const strength=delta/(distance(hi)*(1-lo.a)-distance(lo)*(1-hi.a))
    if(strength<.35||strength>1.13)continue
    const limits=[]
    for(let i=0;i<p.length;i+=4){
      const a=p[i+3]
      if(a<20||a>=76)continue
      const far=tint?255-Math.min(p[i],p[i+1],p[i+2]):Math.max(p[i],p[i+1],p[i+2])
      limits.push((255-far+9)/(255-a))
    }
    // Limit the strength by the lower tail of the physically possible range.
    limits.sort((a,b)=>a-b)
    const mix=Math.min(1,strength,limits[Math.floor(.06*limits.length)])
    if(mix>=.35&&mix>=strength*.72)return {tint,mix}
  }
  return null
}

export function defringe(board,o){
  const im=board.images.get(o.src)?.im
  if(!im?.naturalWidth||!o.crop||o.base||o.lightBase||o.edgeCleanSrc===o.src)return null
  const [x,y,w,h]=o.crop
  if(![x,y,w,h].every(Number.isInteger)||w*h>12000000)return null
  const canvas=document.createElement("canvas")
  canvas.width=w;canvas.height=h
  const g=canvas.getContext("2d")
  g.drawImage(im,x,y,w,h,0,0,w,h)
  const data=g.getImageData(0,0,w,h),p=data.data
  const model=matte(p),stats={hard:0,complex:0,soft:0},tiles=new Map()
  let count=0
  for(let row=0;row<h;row++)for(let col=0;col<w;col++){
    const i=4*(row*w+col),alpha=p[i+3]
    if(alpha<12||alpha>249)continue
    let sum=0,n=0,min=255,max=0,r=0,b=0,green=0,outer=false
    for(let v=Math.max(0,row-3);v<=Math.min(h-1,row+3);v++)
      for(let u=Math.max(0,col-3);u<=Math.min(w-1,col+3);u++){
        const j=4*(v*w+u),d=(u-col)**2+(v-row)**2
        if(d>10)continue
        if(p[j+3]<20)outer=true
        if(p[j+3]<252)continue
        const weight=1/d,t=(p[j]+2*p[j+1]+p[j+2])/4
        min=Math.min(min,t);max=Math.max(max,t)
        r+=weight*p[j];green+=weight*p[j+1];b+=weight*p[j+2]
        sum+=weight;n++
      }
    const kind=!outer?"soft":n<3||max-min>48?"complex":"hard"
    stats[kind]++
    if(model){
      const spill=model.mix*(1-alpha/255)
      // Fade correction in very translucent and unsupported areas. Never alter alpha.
      const trust=Math.min(1,alpha/48)*(kind==="soft" ? .72 : kind==="complex" ? .93 : 1)
      let changed=false
      for(let c=0;c<3;c++){
        const v=p[i+c],estimate=(v-model.tint*spill)/(1-spill)
        p[i+c]=v+trust*(Math.max(0,Math.min(255,estimate))-v)
        if(p[i+c]!==v)changed=true
      }
      if(changed)count++
      continue
    }
    if(kind!=="hard"){
      if(kind==="complex"&&alpha>48&&alpha<210){
        const k=Math.floor(row/32)*w+Math.floor(col/32)
        tiles.set(k,(tiles.get(k)||0)+1)
      }
      continue
    }
    // Without consistent global evidence, only correct a local neutral fringe
    // when its colour and transparency fit the same compositing equation.
    const fg=[r/sum,green/sum,b/sum]
    const spill=1-alpha/255
    if(spill<.16||max-min>28)continue
    const bg=fg.map((v,k)=>(p[i+k]-v*(1-spill))/spill)
    if(![0,255].some(t=>bg.every(v=>Math.abs(v-t)<24)))continue
    if(Math.max(...fg.map((v,k)=>Math.abs(v-p[i+k])))<18)continue
    for(let c=0;c<3;c++)p[i+c]+=(fg[c]-p[i+c])*.65
    count++
  }
  const review=[...tiles].filter(([,n])=>n>=12).sort((a,b)=>b[1]-a[1]).slice(0,4)
    .map(([k])=>[k%w*32,Math.floor(k/w)*32])
  if(count)g.putImageData(data,0,0)
  return {canvas,owner:o,count,model,stats,review}
}
