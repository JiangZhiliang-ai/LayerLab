// Shared native-resolution repair dialog. Candidate assets stay detached until apply.
export async function localRepair({api,url,src,original,covered,save}){
  const image=async id=>{const i=new Image();i.src=url(id);await i.decode();return i}
  const start=await image(src), ref=original&&original!==src?await image(original):null
  const w=start.naturalWidth,h=start.naturalHeight
  const aligned=ref&&ref.naturalWidth===w&&ref.naturalHeight===h
  const restoreOK=()=>aligned||(original===src&&staged)
  const dlg=document.createElement('dialog')
  dlg.id='lr';dlg.setAttribute('aria-label','局部精修')
  dlg.innerHTML=`<style>
  #lr{background:#f8fafc;color:#1c293e;width:min(1260px,96vw);height:92vh;max-height:96vh;max-width:98vw;margin:auto;inset:0;border:0;padding:0;border-radius:17px;box-shadow:0 20px 80px #0004;font:14px/1.5 system-ui;overflow:auto}
  #lr[open]{display:flex;flex-direction:column}#lr::backdrop{background:#0e172bb0}
  #lr *{box-sizing:border-box}#lr .lrbar{display:flex;align-items:center;flex-wrap:wrap;gap:8px;padding:12px 16px}
  #lr button{background:white;color:#263449;font:inherit;border:1px solid #d4dbe5;padding:7px 12px;border-radius:8px;cursor:pointer;min-height:34px;width:auto;height:auto}
  #lr button:hover,#lr button.active{background:#edf3ff;border-color:#3466ed;color:#174ac5}
  #lr button:disabled{opacity:.43;cursor:default}#lr button.call{background:#2257d7;color:white;border-color:#2257d7}
  #lr strong{font-size:17px;margin-right:12px}#lr .push{margin-left:auto}
  #lr input{width:93px;vertical-align:middle}#lr [hidden]{display:none!important}
  #lr .lrbar label{display:flex;align-items:center;gap:6px;flex-direction:row;margin:0;width:auto}
  #lr .lrbody{display:grid;grid-template-columns:1fr clamp(176px,19vw,236px);flex:1;min-height:310px;border-block:1px solid #d5deea}
  #lr #lrview{background:#202b38;overflow:auto;display:flex;position:relative;min-width:0}
  #lr #lrpic{flex:none;margin:auto;display:block;cursor:crosshair;touch-action:none;max-width:none;max-height:none}
  #lr #lrside{padding:14px;overflow:auto;background:white}
  #lr #lrside p{color:#607086;font-size:13px;margin:8px 0 14px}
  #lr #lrchoices button{width:100%;display:block;text-align:left;padding:5px;margin:8px 0}
  #lr #lrchoices canvas{display:block;width:100%;height:clamp(68px,13vh,140px);object-fit:contain;background:#e7edf4;border-radius:5px}
  #lr #lrchoices .active{box-shadow:0 0 0 1px #2257d7}#lr #lrnote{flex:1;min-width:140px}
  #lr [data-m]::before{content:'●';margin-right:5px;color:var(--dot,#9aa5b3)}
  </style>
  <div class="lrbar"><strong>局部精修</strong>
  <button data-m="paint" style="--dot:#f05d3a">重补</button><button data-m="lock" style="--dot:#00ad92">保护</button>
  <button data-m="guide" style="--dot:#ab75ff">曲线引导</button>
  <button data-m="restore" style="--dot:#3687f0">恢复原图</button><button data-m="erase">擦除标记</button>
  <label>半径 <input type="range" min="1" max="180" value="18" id="lrsize"><span id="lrpx">18 px</span></label>
  <button id="lrundo" class="push">撤销一笔</button><button id="lrclear">清除标记</button><button id="lrexit">取消</button></div>
  <div class="lrbody"><div id="lrview"><canvas id="lrpic"></canvas></div><div id="lrside"><strong>局部对照</strong>
  <p id="lrhelp"></p><div id="lrchoices"></div><button id="lrkeep" hidden>保留这版，继续修</button></div></div>
  <div class="lrbar"><button id="lrzoom">放大</button><button id="lrcompare">按住看修前</button><span id="lrnote" role="status"></span>
  <button id="lrgen">对比补绘</button><button id="lrdetail">曲线与纹理</button><button id="lrapply" class="call">应用到画布</button></div>`
  document.body.append(dlg)
  const $=k=>dlg.querySelector('#lr'+k), canvas=$('pic'),ctx=canvas.getContext('2d')
  const modes=Array.from(dlg.querySelectorAll('[data-m]'))
  const make=()=>{const c=document.createElement('canvas');c.width=w;c.height=h;return c}
  const mask=make(),locks=make(),mc=mask.getContext('2d',{willReadFrequently:true})
  const colors={paint:'#ff0000',lock:'#00ff00',restore:'#0000ff'}
  canvas.width=w;canvas.height=h
  let strokes=[],mode='paint',last=null,chosen=null,busy=false,zoom=false,compare=false
  let base={id:src,img:start,covered},staged=false,variants=[]
  function note(s){$('note').textContent=s}
  function update(){
    const changed=strokes.some(s=>s.mode==='paint'||s.mode==='restore')
    $('undo').disabled=busy||!strokes.length;$('clear').disabled=busy||!strokes.length
    $('gen').textContent=strokes.some(s=>s.mode==='restore')&&!strokes.some(s=>s.mode==='paint')?'预览恢复':'对比补绘'
    const guided=strokes.some(s=>s.mode==='guide')
    $('gen').disabled=busy||!changed||guided
    $('detail').disabled=busy||!strokes.some(s=>s.mode==='paint')
    $('apply').disabled=busy||(!chosen&&(!staged||changed))
    $('keep').hidden=!chosen;$('keep').disabled=busy
    $('exit').disabled=busy
    for(const b of modes){
      b.disabled=busy||(b.dataset.m==='restore'&&!restoreOK())
      b.classList.toggle('active',mode===b.dataset.m)
    }
    $('help').textContent=chosen?'下方显示同一位置。点选切换，画布同步预览。继续画笔会取消本轮候选。':
      mode==='guide'||guided?'先用重补涂红缺口，再沿轮廓画紫线。两端落在红区外的清晰边缘上。可画多条，撤销一笔可移除整条。点「曲线与纹理」预览。':
      '红色重补，绿色保护。保护区优先，本次窗口内有效。'+(restoreOK()?'蓝色刷回导入时的原图。':'没有可对齐的历史原图。')
  }
  function path(c,s,color){
    c.save();c.strokeStyle=c.fillStyle=color;c.lineWidth=2*s.radius;c.lineCap=c.lineJoin='round'
    c.beginPath()
    for(const [x,y] of s.pts)c.lineTo(x,y)
    c.stroke()
    if(s.pts.length===1){c.beginPath();c.arc(...s.pts[0],s.radius,0,7);c.fill()}
    c.restore()
  }
  function draw(){
    ctx.clearRect(0,0,w,h)
    ctx.drawImage(compare?start:chosen?.img||base.img,0,0)
    if(compare||chosen)return
    mc.clearRect(0,0,w,h)
    // Replay marks in order. A separate lock mask keeps later repairs from
    // overwriting protection and permits repainting anywhere after an eraser.
    for(const s of strokes){
      if(s.mode==='erase'){mc.globalCompositeOperation='destination-out';path(mc,s,'black');mc.globalCompositeOperation='source-over'}
      else if(s.mode!=='lock'&&s.mode!=='guide')path(mc,s,colors[s.mode])
    }
    if(strokes.some(s=>s.mode==='lock')){
      const lc=locks.getContext('2d')
      lc.clearRect(0,0,w,h)
      for(const s of strokes){
        if(s.mode==='erase'){lc.globalCompositeOperation='destination-out';path(lc,s,'black');lc.globalCompositeOperation='source-over'}
        else if(s.mode==='lock')path(lc,s,colors.lock)
      }
      mc.drawImage(locks,0,0)
    }
    ctx.globalAlpha=.48;ctx.drawImage(mask,0,0);ctx.globalAlpha=1
    for(const s of strokes)if(s.mode==='guide')path(ctx,s,'#ac6bff')
  }
  function reset(){chosen=null;variants=[];$('choices').replaceChildren();note('只改标记范围，未应用前不改变画布。');update();draw()}
  function fit(){
    const scale=Math.min(($('view').clientWidth-18)/w,($('view').clientHeight-18)/h)
    canvas.style.width=w*scale*(zoom?2.5:1)+'px';canvas.style.height=h*scale*(zoom?2.5:1)+'px'
    $('zoom').textContent=zoom?'适应窗口':'放大'
  }
  const watch=new ResizeObserver(fit);watch.observe($('view'))
  $('zoom').onclick=()=>{zoom=!zoom;fit()}
  for(const b of modes)b.onclick=()=>{mode=b.dataset.m;update()}
  $('size').oninput=()=>$('px').textContent=$('size').value+' px'
  function point(e){
    const r=canvas.getBoundingClientRect()
    return [Math.max(0,Math.min(w-1,(e.clientX-r.left)*w/r.width)),Math.max(0,Math.min(h-1,(e.clientY-r.top)*h/r.height))]
  }
  canvas.onpointerdown=e=>{
    if(busy||last||e.button||compare)return
    canvas.setPointerCapture(e.pointerId)
    if(mode==='guide'&&strokes.filter(s=>s.mode==='guide').length>=8)return note('一次最多引导 8 条曲线')
    last={mode,radius:mode==='guide'?Math.max(1,w/700):+$('size').value,pts:[point(e)]};strokes.push(last);reset()
  }
  canvas.onpointermove=e=>{
    if(!last||!canvas.hasPointerCapture(e.pointerId))return
    last.pts.push(point(e));draw()
  }
  canvas.onlostpointercapture=()=>last=null
  $('undo').onclick=()=>{strokes.pop();reset()}
  $('clear').onclick=()=>{strokes=[];reset()}
  $('compare').onpointerdown=e=>{e.currentTarget.setPointerCapture(e.pointerId);compare=true;draw()}
  $('compare').onlostpointercapture=()=>{compare=false;draw()}
  function select(i){
    chosen=variants[i]
    Array.from($('choices').children).forEach((b,j)=>b.classList.toggle('active',j===i))
    note('预览 · '+chosen.label+'，尚未写入画布');update();draw()
  }
  async function work(fn){
    if(busy)return
    busy=true;update()
    try{await fn()}catch(err){note(err.message)}
    finally{busy=false;update()}
  }
  const generate=detail=>work(async()=>{
    chosen=null;compare=false;draw();$('choices').replaceChildren()
    note('正在计算局部候选，请稍候…')
    // Rasterize to opaque RGB so antialias coverage survives the PNG round trip.
    mc.globalCompositeOperation='destination-over';mc.fillStyle='black';mc.fillRect(0,0,w,h);mc.globalCompositeOperation='source-over'
    const blob=await new Promise(resolve=>mask.toBlob(resolve))
    const key=(await api('upload',blob)).source
    const guides=strokes.filter(s=>s.mode==='guide').map(s=>s.pts.filter((p,i)=>i===s.pts.length-1||i%Math.ceil(s.pts.length/2048)===0))
    const data=await api('touch',{action:'retouch',src:base.id,mask:key,original,covered:base.covered,detail,guides})
    variants=await Promise.all(data.items.map(async item=>({...item,covered:data.covered,img:await image(item.id)})))
    const [l,t,r,b]=data.bounds,side=Math.max(64,r-l,b-t)*1.45
    variants.forEach((v,i)=>{
      const btn=document.createElement('button'),c=document.createElement('canvas')
      c.width=c.height=300
      c.getContext('2d').drawImage(v.img,(l+r-side)/2,(t+b-side)/2,side,side,0,0,300,300)
      btn.append(c,(i+1)+'　'+v.label);btn.onclick=()=>select(i);$('choices').append(btn)
    })
    select(detail?variants.length-1:0)
    if(detail&&variants.length===1)note('未找到可靠曲线或相近纹理，已保留常规补绘。可用曲线引导再试。')
  })
  $('gen').onclick=()=>generate(false)
  $('detail').onclick=()=>generate(true)
  $('keep').onclick=()=>{
    base=chosen;staged=true;strokes=strokes.filter(s=>s.mode==='lock'||s.mode==='erase');reset()
    note('当前版本已暂存，绿色保护区继续有效。')
  }
  return new Promise(resolve=>{
    dlg.onkeydown=e=>{e.stopPropagation();if((e.metaKey||e.ctrlKey)&&e.key==='z'){e.preventDefault();$('undo').click()}}
    dlg.oncancel=e=>{if(busy)e.preventDefault()}
    dlg.onclose=()=>{watch.disconnect();dlg.remove();locks.width=mask.width=canvas.width=1;resolve()}
    $('exit').onclick=()=>dlg.close()
    $('apply').onclick=()=>work(async()=>{
      const {id,covered}=chosen||base
      await save({id,covered});dlg.close()
    })
    dlg.showModal();fit();reset()
  })
}
