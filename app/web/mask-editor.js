// A brush changes only the alpha of the current cutout. The immutable original
// remains available when a saved mask is reopened.
export function maskEditor(){
  const dialog=document.createElement("dialog")
  dialog.id="mask-editor"
  dialog.setAttribute("aria-label","编辑蒙版")
  dialog.innerHTML=`
    <header class="dialog-head"><h2>编辑蒙版</h2><button id="mask-close" aria-label="取消">×</button></header>
    <div class="photos-tools"><button id="mask-erase">擦除</button><button id="mask-restore">恢复</button><label>半径<input type="range" min="1" max="100" value="12" id="mask-size"></label><button id="mask-undo">撤销</button><button id="mask-reset">重置</button></div>
    <canvas id="mask-canvas"></canvas>
    <footer class="photos-tools"><span id="mask-state" role="status"></span><button id="mask-apply" class="primary">应用蒙版</button></footer>`
  document.body.append(dialog)
  const m=k=>dialog.querySelector("#mask-"+k)
  const canvas=m("canvas"),ctx=canvas.getContext("2d",{willReadFrequently:true})
  let undo=[],original,save,last,restoring=false,saving=false
  function mode(restore){
    restoring=restore
    m("erase").classList.toggle("primary",!restore)
    m("restore").classList.toggle("primary",restore)
    m("state").textContent=restore?"刷回原蒙版内的像素":"在素材上涂抹，擦除多余部分"
  }
  function remember(){
    const {width:w,height:h}=canvas
    undo.push(ctx.getImageData(0,0,w,h))
    if(undo.length>Math.max(1,Math.min(15,Math.floor(16000000/(w*h)))))undo.shift()
    m("undo").disabled=false
  }
  m("erase").onclick=()=>mode(false)
  m("restore").onclick=()=>mode(true)
  m("undo").onclick=()=>{if(undo.length)ctx.putImageData(undo.pop(),0,0);m("undo").disabled=!undo.length}
  m("reset").onclick=()=>{remember();ctx.clearRect(0,0,canvas.width,canvas.height);ctx.drawImage(original,0,0)}
  function brush(e){
    const rect=canvas.getBoundingClientRect()
    const x=(e.clientX-rect.left)*canvas.width/rect.width,y=(e.clientY-rect.top)*canvas.height/rect.height
    const radius=+m("size").value
    const n=last?Math.ceil(Math.hypot(last.x-x,last.y-y)/(.5*radius)):0
    ctx.save();ctx.beginPath()
    for(let i=0;i<=n;i++){
      const u=n?last.x+(x-last.x)*i/n:x,v=n?last.y+(y-last.y)*i/n:y
      // Integer spans let a restore stroke exactly undo an erase at the same point.
      const cx=Math.floor(u),cy=Math.floor(v)
      for(let dy=-radius;dy<=radius;dy++){
        const dx=Math.floor(Math.sqrt(radius*radius-dy*dy))
        ctx.rect(cx-dx,cy+dy,2*dx+1,1)
      }
    }
    ctx.clip()
    ctx.clearRect(0,0,canvas.width,canvas.height)
    if(restoring)ctx.drawImage(original,0,0)
    ctx.restore();last={x,y}
  }
  canvas.onpointerdown=e=>{
    if(e.button||saving)return
    canvas.setPointerCapture(e.pointerId);remember();last=null;brush(e)
  }
  canvas.onpointermove=e=>{if(last&&canvas.hasPointerCapture(e.pointerId))brush(e)}
  canvas.onlostpointercapture=()=>{last=null}
  m("close").onclick=()=>dialog.close()
  dialog.oncancel=e=>{if(saving)e.preventDefault()}
  dialog.onclose=()=>{undo=[];original=save=last=null;canvas.width=1;canvas.height=1}
  m("apply").onclick=async()=>{
    saving=true
    for(const b of dialog.querySelectorAll("button"))b.disabled=true
    try{
      if(!ctx.getImageData(0,0,canvas.width,canvas.height).data.some((v,i)=>i%4===3&&v))throw Error("蒙版已全部擦除，请先恢复部分内容")
      const blob=await new Promise(resolve=>canvas.toBlob(resolve))
      if(!blob)throw Error("无法读取蒙版")
      const ref=document.createElement("canvas")
      ref.width=canvas.width;ref.height=canvas.height
      const source=ref.getContext("2d")
      source.drawImage(original,0,0)
      const before=source.getImageData(0,0,ref.width,ref.height).data
      const after=ctx.getImageData(0,0,ref.width,ref.height).data
      let restored=true
      for(let i=3;i<after.length;i+=4)if(after[i]!==before[i]){restored=false;break}
      await save(blob,restored);dialog.close()
    }catch(e){m("state").textContent=e.message}
    finally{
      saving=false
      for(const b of dialog.querySelectorAll("button"))b.disabled=false
      m("undo").disabled=!undo.length
    }
  }
  return (image,base,commit)=>{
    canvas.width=image.naturalWidth;canvas.height=image.naturalHeight
    original=base;save=commit;undo=[];m("undo").disabled=true;mode(false)
    ctx.drawImage(image,0,0);dialog.showModal()
  }
}
