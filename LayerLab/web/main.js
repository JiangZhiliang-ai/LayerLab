'use strict'
if(location.pathname==='/' && !location.search)location.replace('http://127.0.0.1:8188/')
const embedded=location.pathname==='/precision/index.html' && parent!==window
const showcase=new URLSearchParams(location.search).get('showcase')
const sessionStore=location.search==='?trial'||showcase?sessionStorage:localStorage
const workKey='layerlab.v1'+(showcase?'.'+showcase:'')
const $=id=>document.getElementById(id), $$=s=>[...document.querySelectorAll(s)]
function applyLabTheme(theme){
  const dark=theme!=='light'
  document.documentElement.dataset.theme=dark?'dark':'light'
  const control=$('lab-theme')
  control.title=dark?'切换日间模式':'切换夜间模式'
  control.setAttribute('aria-label',control.title)
  control.querySelector('path').setAttribute('d',dark?
    'M7 12a5 5 0 1 0 10 0a5 5 0 1 0-10 0M12 1v2M12 21v2M1 12h2M21 12h2M4 4l1.5 1.5M18.5 18.5 20 20M4 20l1.5-1.5M18.5 5.5 20 4':
    'M21 14A9.5 9.5 0 0 1 10 3a9.5 9.5 0 1 0 11 11Z')
}
let initialTheme
try{initialTheme=localStorage.getItem('layerlab.theme')}catch{}
applyLabTheme(initialTheme)
$('lab-theme').onclick=()=>{
  const theme=document.documentElement.dataset.theme==='dark'?'light':'dark'
  applyLabTheme(theme)
  if(doc)draw()
  try{localStorage.setItem('layerlab.theme',theme)}catch{}
}
const icons={
scan:'M3 8V4h5M16 4h5v4M3 16v4h5M16 20h5v-4M12 6l1.7 4.3L18 12l-4.3 1.7L12 18l-1.7-4.3L6 12l4.3-1.7Z',
plus:'M12 5v14M5 12h14', down:'M12 3v12m-5-5 5 5 5-5M4 15v5h16v-5',
undo:'M9 4 3 10l6 6M4 10h10a6 6 0 0 1 0 12',
redo:'m15 4 6 6-6 6M20 10H10a6 6 0 0 0 0 12',
move:'m4 3 16 7-7 2-3 8Z M13 13l7 7',
pick:'M10 3a7 7 0 1 0 0 14 7 7 0 1 0 0-14 M10 7v6M7 10h6M15 15l6 6',
box:'M4 8V4h4M16 4h4v4M20 16v4h-4M8 20H4v-4M4 11v2M11 4h2M11 20h2M20 11v2',
minus:'M12 3a9 9 0 1 0 0 18 9 9 0 1 0 0-18M8 12h8',
touch:'M4 16 16 4q2-2 4 0t0 4L8 20q-2 2-4 0t0-4ZM8 12l4 4M5 4v4M3 6h4M18 15v6M15 18h6',
eye:'M2 12Q12-3 22 12 12 27 2 12ZM12 9a3 3 0 1 0 0 6 3 3 0 1 0 0-6',
off:'m3 3 18 18M8 6Q16 2 22 12l-3 3M5 8l-3 4q6 9 14 6'}
function icon(n){return '<svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="'+icons[n]+'"/></svg>'}
$$('i').forEach(i=>i.innerHTML=icon(i.dataset.icon))
const c=$('board'),g=c.getContext('2d'),stage=$('stage'),images=new Map(),undo=[],redo=[]
let doc,sel=0,mode='move',draft=null,box=null,points=[],variant=0,drag=null,solo=false,original=false,busy=false,scale=0
const current=()=>draft||doc.layers[sel],base=()=>doc.layers[0]
const url=id=>'asset/'+id
const tips={move:['移动图层','直接拖动物体，或在图层列表里隐藏它，检查下方的修补结果。在素材预览下方可以改名。'],pick:['点选主体','点一下想保留的物体，继续点可补选。选多了就用「排除」。下载单层 PNG 不会改变原图。'],box:['框选主体','按住鼠标，沿物体外围画框。下一步可点选补充细节，或排除不需要的部分。'],minus:['排除区域','在不需要的位置点一下，例如花瓶后面的台灯。'],touch:['局部修补','在底图上涂过残影或瑕疵，松手后自动补绘。补出的内容是推测结果，可随时撤销。']}
async function load(id){
 if(!images.has(id)){const i=new Image();i.src=url(id);await i.decode();images.set(id,i)}
 return images.get(id)
}
function msg(s,err=false){$('status').textContent=s;$('status').classList.toggle('error',err)}
async function task(text,f){
 if(busy)return
 busy=true;$('progress').textContent=text;$('busy').hidden=false
 try{await f()}catch(e){msg(e.message,true);console.error(e)}
 finally{busy=false;$('busy').hidden=true}
}
async function api(route,body){
 const r=await fetch('api/'+route,body?{method:'POST',headers:{'X-LayerLab':'local'},body:body instanceof Blob?body:JSON.stringify(body)}:{})
 if(!r.ok)throw Error((await r.json().catch(()=>({}))).error||'处理失败，请重试')
 return route==='psd'?r.blob():r.json()
}
function resetDraft(){draft=null;points=[];box=null;variant=0}
function save(){if(embedded)return;try{sessionStore.setItem(workKey,JSON.stringify({doc,sel}))}catch{msg('无法保存会话，请及时导出 PSD',true)}}
function snapshot(){return structuredClone({doc,sel})}
function record(old=snapshot()){undo.push(old);if(undo.length>35)undo.shift();redo.length=0}
function step(from,to){
 if(draft){resetDraft();setMode('pick');return}
 if(!from.length)return
 to.push(snapshot());({doc,sel}=from.pop());setMode('move');msg('画布已更新')
}
async function openDoc(data,index=0,remember=true){
 await Promise.all([...new Set([data.source,...data.layers.flatMap(l=>[l.id,l.fx?.id,l.fx?.shadow?.id].filter(Boolean))])].map(load))
 if(remember&&doc)record()
 doc=data;sel=index;scale=0;resetDraft();setMode(data.layers.length===1?'pick':'move')
}
function fit(){
 if(!doc)return
 const z=scale||Math.min((stage.clientWidth-56)/doc.width,(stage.clientHeight-56)/doc.height)
 c.style.width=doc.width*z+'px';c.style.height=doc.height*z+'px'
 $('fit').textContent=Math.round(z*100)+'%'
 draw()
}
function draw(out=g,clean=false){
 if(!doc)return
 const {width:w,height:h}=doc
 out.clearRect(0,0,w,h)
 if(original&&!clean){out.drawImage(images.get(doc.source),0,0);return}
 const editing=mode!=='move'&&!clean
 doc.layers.forEach((l,k)=>{
   if(!clean&&(editing?k!==0:solo?k!==sel:l.hidden))return
   if(clean&&l.hidden)return
   const sh=l.fx?.shadow
   if(sh)out.drawImage(images.get(sh.id),l.x+sh.dx,l.y+sh.dy)
   out.drawImage(images.get(l.fx?.id||l.id),l.x,l.y)
 })
 if(clean)return
 const d=w/(c.clientWidth||w)
 const accent=getComputedStyle(document.documentElement).getPropertyValue('--canvas-accent').trim()
 const frame=(x,y,a,b,col=accent)=>{
   out.strokeStyle=col;out.lineWidth=d*1.6;out.strokeRect(x,y,a,b)
   for(const i of [x,x+a])for(const j of [y,y+b]){out.fillStyle='#fff';out.fillRect(i-d*3,j-d*3,6*d,6*d);out.strokeRect(i-d*3,j-d*3,6*d,6*d)}
 }
 if(mode==='move'&&sel>0&&(!current().hidden||solo)){
  const l=current();frame(l.x,l.y,l.w,l.h)
 }
 if(draft){
  const p=document.createElement('canvas');p.width=draft.w;p.height=draft.h
  const q=p.getContext('2d');q.drawImage(images.get(draft.id),0,0);q.globalCompositeOperation='source-in';q.fillStyle=accent+'60';q.fillRect(0,0,p.width,p.height)
  out.drawImage(p,draft.x,draft.y);frame(draft.x,draft.y,draft.w,draft.h)
 }
 for(const [x,y,s] of points){out.beginPath();out.arc(x,y,5*d,0,Math.PI*2);out.fillStyle=s?accent:'#d73d44';out.fill();out.strokeStyle='white';out.lineWidth=d*1.7;out.stroke()}
 if(drag&&mode==='box')frame(drag.x,drag.y,drag.ex-drag.x,drag.ey-drag.y)
 if(drag&&mode==='touch'){
  out.beginPath();out.lineCap='round';out.lineJoin='round';out.strokeStyle='rgba(67,91,255,.58)';out.lineWidth=2*Number($('brush').value)
  out.moveTo(drag.x,drag.y);drag.stroke.forEach(([x,y])=>out.lineTo(x,y));out.lineTo(drag.ex+.01,drag.ey);out.stroke()
 }
}
function setMode(m){
 if(['touch','move','box'].includes(m))resetDraft()
 mode=m;solo=false;original=false
 if(m!=='move')sel=0
 render();msg(m==='move'?'拖动物体可调整位置，点眼睛查看底图':m==='touch'?'仅显示底图 · 在要修复的位置涂抹':m==='box'?'仅显示底图 · 拖动框选物体':m==='minus'?'点击要排除的位置':'仅显示底图 · 点击想提取的物体')
}
function render(){
 if(c.width!==doc.width||c.height!==doc.height){c.width=doc.width;c.height=doc.height;scale=0}
 const l=current()
 $('restart').hidden=doc.layers.length===1&&base().id===doc.source
 $('title').textContent=doc.title;$('size').textContent=doc.width+' × '+doc.height+' px'
 $('previewTitle').textContent=draft?'选区预览':'素材预览';$('thumb').src=url(l.fx?.id||l.id)
 $('dims').textContent=l.w+' × '+l.h+' px';$('method').textContent=l.method||((l.id===doc.source)?'原图':'局部补绘')
 $('parts').hidden=!l.parts
 $('collect').hidden=!!l.base
 $('scan').disabled=!!draft
 $('lighting').hidden=!!l.base||!!draft
 $('light').textContent=l.fx?'重新融合':'光影融合'
 $('light').classList.toggle('on',!!l.fx)
 $('unlight').disabled=!l.fx
 for(const key of ['amount','opacity','direction']){
  $(key).value=l.fx?.[key]??({amount:65,opacity:55,direction:'auto'}[key])
  if(key!=='direction')$(key+'Val').textContent=$(key).value+'%'
 }
 $('library').disabled=!!draft
 $('engineRow').hidden=!draft&&mode!=='touch'
 $('selection').hidden=!draft;$('brushSettings').hidden=mode!=='touch'
 $('fine').textContent=draft?.method==='ViTMatte'?'切回常规修边':'毛发与半透明边缘精修'
 $('next').disabled=!draft||draft.variants<2
 $('name').value=l.name;$('count').textContent=doc.layers.length
 $('undo').disabled=!undo.length&&!draft;$('redo').disabled=!redo.length||!!draft
 $('only').disabled=mode!=='move';$('only').textContent=solo?'查看全部':'单独查看'
 $('raise').disabled=sel===0||sel===doc.layers.length-1;$('lower').disabled=sel<=1;$('home').disabled=!sel
 $('showOriginal').classList.toggle('on',original);$('showResult').classList.toggle('on',!original)
 if(embedded)$('apply').disabled=!!draft;
 $('export').disabled=!!draft;$('flat').disabled=!!draft
 $('tipTitle').textContent=tips[mode][0];$('tip').textContent=tips[mode][1]
 c.style.cursor=original?'default':mode==='move'?'grab':'crosshair'
 $$('[data-mode]').forEach(b=>{b.classList.toggle('on',b.dataset.mode===mode);b.disabled=b.dataset.mode==='minus'&&!draft})
 $('layers').replaceChildren()
 doc.layers.forEach((l,k)=>{
  const row=document.createElement('div'),pick=document.createElement('button'),v=document.createElement('button')
  row.className='layer'+(sel===k&&!draft?' on':'')+(l.hidden?' dim':'')
  const i=new Image(),span=document.createElement('span')
  i.src=url(l.fx?.id||l.id);i.className='grid';span.textContent=l.name;pick.append(i,span)
  pick.onclick=()=>{sel=k;setMode('move')}
  v.innerHTML='<i>'+icon(l.hidden?'off':'eye')+'</i>';v.setAttribute('aria-label',(l.hidden?'显示':'隐藏')+l.name)
  v.onclick=()=>{record();l.hidden=!l.hidden;setMode('move')}
  row.append(pick,v);$('layers').prepend(row)
 })
 fit();save()
}
async function preview(fine=draft?.method==="ViTMatte"){
 const a=await api('segment',{src:base().id,covered:base().covered,source:doc.source,fine,box,points,variant})
 await load(a.id);a.name=draft?.name||'素材 '+doc.layers.length;draft=a
 render();msg('可直接保存透明 PNG，或提为图层并补背景')
}
function at(e){
 const r=c.getBoundingClientRect()
 return [Math.round((e.clientX-r.left)*doc.width/r.width),Math.round((e.clientY-r.top)*doc.height/r.height)]
}
const clamp=(x,a,b)=>Math.min(b,Math.max(a,x))
function hit(x,y){
 const probe=document.createElement('canvas').getContext('2d');probe.canvas.width=probe.canvas.height=1
 for(let k=doc.layers.length-1;k>0;k--){
  const l=doc.layers[k]
  if(solo?k!==sel:l.hidden)continue
  if(x<l.x||x>=l.x+l.w||y<l.y||y>=l.y+l.h)continue
  probe.clearRect(0,0,1,1);probe.drawImage(images.get(l.id),l.x-x,l.y-y)
  if(probe.getImageData(0,0,1,1).data[3]>32)return k
 }return 0
}
c.onpointerdown=e=>{
 if(busy||e.button!==0||!doc||drag)return
 if(original){msg('点「合成」后可以编辑');return}
 let [x,y]=at(e);x=clamp(x,0,doc.width-1);y=clamp(y,0,doc.height-1)
 if(mode==='move'){
  const k=hit(x,y);if(!k){msg('点击左侧「点选」或「框选」可从底图提取新对象');return}
  sel=k;render()
 }
 drag={x,y,ex:x,ey:y,orig:snapshot(),stroke:[[x,y]]};c.setPointerCapture(e.pointerId)
}
c.onpointermove=e=>{
 if(!drag)return
 const [x,y]=at(e);drag.ex=x;drag.ey=y
 if(mode==='move'){
  const l=current(),o=drag.orig.doc.layers[sel]
  l.x=clamp(o.x+x-drag.x,1-l.w,doc.width-1);l.y=clamp(o.y+y-drag.y,1-l.h,doc.height-1)
 }else if(mode==='touch')drag.stroke.push([x,y])
 draw()
}
c.onpointercancel=()=>{if(drag){doc=drag.orig.doc;drag=null;render()}}
c.onpointerup=e=>{
 if(!drag)return
 c.onpointermove(e);const {x,y,ex,ey,orig,stroke}=drag;drag=null
 if(mode==='move'){
  const moved=x!==ex||y!==ey
  if(moved)record(orig)
  render()
  if(moved&&current().fx)updateLight(false)
  return
 }
 if(mode==='touch'){
  task('修补涂抹区域…',async()=>{
   const o=await api('touch',{src:base().id,covered:base().covered,source:doc.source,stroke,engine:$('engine').value,radius:$('brush').value})
   await load(o.id);record();Object.assign(base(),o);base().name='修补背景';render();msg(o.structure||'已修补底图 · 点击「移动」查看合成')
  });return
 }
 const old={box,points:[...points],variant}
 if(mode==='box'){
   if(Math.abs(ex-x)<4||Math.abs(ey-y)<4){msg('请按住鼠标画出框选范围');draw();return}
   points=[];box=[Math.max(0,Math.min(x,ex)),Math.max(0,Math.min(y,ey)),Math.min(doc.width,Math.max(x,ex)),Math.min(doc.height,Math.max(y,ey))]
 }else points.push([x,y,mode==='minus'?0:1])
 variant=0
 task('正在提取原图素材…',async()=>{try{await preview()}catch(e){({box,points,variant}=old);draw();throw e}})
}
$('localRepair').onclick=async()=>{
 if(busy||!doc)return
 if(draft)return msg('请先提取或清除选区，再精修底图')
 const layer=base(),id=layer.id
 try{
  const {localRepair}=await import('/local-repair.js?v=4')
  await localRepair({api,url,src:id,original:doc.source,covered:layer.covered,save:async result=>{
    await load(result.id)
    if(layer!==base()||layer.id!==id)throw Error('底图已变化，请重新打开')
    record();Object.assign(layer,result,{name:'修补背景'});sel=0;setMode('move')
    msg('局部精修已应用 · 可撤销')
  }})
 }catch(e){msg(e.message,true)}
}
$('commit').onclick=()=>task('正在补全物体遮挡的背景…',async()=>{
 const result=await api('repair',{src:base().id,covered:base().covered,source:doc.source,layer:draft,engine:$('engine').value,texture:$('texture').checked,margin:$('margin').value})
 await load(result.id);record()
 Object.assign(base(),result);base().name='修补背景';base().hidden=false
 doc.layers.splice(1,0,{...draft,ox:draft.x,oy:draft.y});sel=1;setMode('move')
 msg(result.structure||'图层已独立，拖走它可以检查补绘区域')
})
$('fine').onclick=()=>task('正在重新计算边缘…',()=>preview(draft.method!=='ViTMatte'))
$('next').onclick=()=>task('切换选区…',async()=>{variant++;await preview()})
$('reset').onclick=()=>{resetDraft();setMode('pick')}
$('name').onchange=()=>{const s=$('name').value.trim();if(s){if(!draft)record();current().name=s}render()}
$('only').onclick=()=>{solo=!solo;original=false;render()}
$('showOriginal').onclick=()=>{original=true;render();msg('导入时的原始照片，点「合成」返回')}
$('showResult').onclick=()=>{original=false;solo=false;render();msg(mode==='move'?'当前图层合成':'仅显示底图，点击「移动」查看全部图层')}
$('home').onclick=()=>{record();const l=current();l.x=l.ox;l.y=l.oy;render();if(l.fx)updateLight(false)}
function order(by){record();let ls=doc.layers;[ls[sel],ls[sel+by]]=[ls[sel+by],ls[sel]];sel+=by;render()}
$('raise').onclick=()=>order(1);$('lower').onclick=()=>order(-1)
$('undo').onclick=()=>step(undo,redo);$('redo').onclick=()=>step(redo,undo)
$$('[data-mode]').forEach(b=>b.onclick=()=>setMode(b.dataset.mode))
$$('[data-color]').forEach(b=>b.onclick=()=>{$('preview').className=b.dataset.color;$$('[data-color]').forEach(t=>t.classList.toggle('active',t===b))})
$$('[data-color]')[0].click()
for(let k of ['margin','brush'])$(k).oninput=()=>$(k+'Val').textContent=$(k).value+' px'
function download(blob,name){
 const a=document.createElement('a');a.download=name.replace(/[\\/:*?"<>|]/g,'_');a.href=typeof blob==='string'?blob:URL.createObjectURL(blob)
 a.click();if(typeof blob!=='string')setTimeout(()=>URL.revokeObjectURL(a.href),60000)
}
for(const [id,label] of [['visible','原图侧'],['inferred','遮挡补全']]){
 $(id).onclick=()=>download(url(current().parts[id]),current().name+'-'+label+'.png')
}
$('savePNG').onclick=()=>download(url(current().fx?.id||current().id),current().name+'.png')
$('flat').onclick=()=>{const b=document.createElement('canvas');b.width=c.width;b.height=c.height;draw(b.getContext('2d'),true);b.toBlob(x=>download(x,doc.title+'.png'))}
$('export').onclick=()=>task('写入分层 PSD 和蒙版…',async()=>{
 download(await api('psd',doc),doc.title+'.psd');msg('已导出所有图层，包括隐藏的图层')
})
function zoom(t){scale=clamp(c.clientWidth/doc.width*t,.02,6);fit()}
$('zoomIn').onclick=()=>zoom(1.25);$('zoomOut').onclick=()=>zoom(.8);$('fit').onclick=()=>{scale=0;fit()}
function upload(file){if(file)task('导入原图…',async()=>{const d=await api('upload',file);d.title=file.name.replace(/\.[^.]+$/,'');await openDoc(d)})}
$('upload').onclick=()=>$('file').click()
$('file').onchange=e=>{upload(e.target.files[0]);e.target.value=''}
document.ondragover=e=>e.preventDefault()
document.ondrop=e=>{e.preventDefault();upload(e.dataTransfer.files[0])}
document.onpaste=e=>{if(e.clipboardData.files.length)upload(e.clipboardData.files[0])}
function example(){return task('打开分层示例…',async()=>{
 const d=await api('demo');d.layers.forEach(o=>{o.ox=o.x;o.oy=o.y});await openDoc(d,1)
})}
$('examples').onclick=example
$('restart').onclick=()=>task('取回原图…',async()=>{
 await openDoc({...doc,layers:[{id:doc.source,base:true,name:'原图',x:0,y:0,w:doc.width,h:doc.height,hidden:false}]})
 msg('已回到原图 · 点一下主体开始提取，撤销可恢复上次分层')
})
$('history').onclick=()=>task('读取 历史原图…',async()=>{
 const list=$('list');list.replaceChildren()
 const rows=await api('history')
 if(!rows.length)list.textContent='暂无已完成的本机分层记录'
 for(const r of rows){
  const btn=document.createElement('button'),valid=r.layers.filter(l=>l.box).length
  btn.textContent=r.w+' × '+r.h+'　'+r.job.slice(0,6)+'　有效图层 '+valid+'/'+r.layers.length+'（含底图）'
  btn.onclick=()=>{$('records').close();task('读取原图…',async()=>{await openDoc(await api('history',{job:r.job}));msg(valid<=1?'此前未拆出独立前景，请在原图上点选或框选':'已回到高清原图，请点选物体')})}
  list.append(btn)
 }
 $('records').showModal()
})
$('close').onclick=()=>$('records').close()
const libraryKey='layerlab.library.v1'
function getShelf(){
 const entries=JSON.parse(sessionStore.getItem(libraryKey)||'[]')
 return entries.filter(x=>/^[0-9a-f]{64}$/.test(x.id))
}
$('collect').onclick=()=>task('保存素材…',async()=>{
 const {id,w,h,name,method}=current()
 const items=getShelf().filter(o=>o.id!==id)
 sessionStore.setItem(libraryKey,JSON.stringify([{id,w,h,name,method},...items]))
 msg('已存入素材库 · 换一张照片后，点顶部「素材库」放入')
})
async function place(item){
 if(doc.layers.length>=64)throw Error('当前已有 64 层，请先导出 PSD')
 let id=item.id
 const im=await load(id)
 const factor=Math.min(Number($('ratio').value),doc.width/im.naturalWidth,doc.height/im.naturalHeight)
 const w=Math.max(1,Math.round(im.naturalWidth*factor)),h=Math.max(1,Math.round(im.naturalHeight*factor))
 if(factor<1){
  if(Math.min(w,h)<16)throw Error('缩放后不足 16 像素，请选更大尺寸')
  const tmp=document.createElement('canvas');tmp.width=w;tmp.height=h
  const ctx=tmp.getContext('2d')
  ctx.imageSmoothingQuality='high';ctx.drawImage(im,0,0,w,h)
  const blob=await new Promise(resolve=>tmp.toBlob(resolve,'image/png'))
  if(!blob)throw Error('缩放失败，请使用原始大小')
  id=(await api('upload',blob)).source
  await load(id)
 }
 const x=Math.floor((doc.width-w)/2),y=Math.floor((doc.height-h)/2)
 record();sel=doc.layers.length
 doc.layers.push({id,w,h,x,y,ox:x,oy:y,base:false,hidden:false,name:item.name,method:'素材库'})
 setMode('move');msg('已放入画布中央 · 拖动调整位置，撤销可移除')
}
function renderShelf(){
 const items=getShelf(),grid=$('items')
 grid.replaceChildren()
 if(!items.length)grid.textContent='先点选物体或选择前景图层，再点「存入素材库」。'
 for(const item of items){
  const entry=document.createElement('div'),btn=document.createElement('button'),pic=document.createElement('img'),title=document.createElement('span'),remove=document.createElement('button')
  pic.src=url(item.id);pic.className='grid';pic.alt=item.name
  title.textContent=item.name+' · '+item.w+' × '+item.h
  btn.append(pic,title);btn.onclick=()=>{$('shelf').close();task('放入素材…',()=>place(item))}
  remove.textContent='移出';remove.setAttribute('aria-label','移出'+item.name)
  remove.onclick=()=>{sessionStore.setItem(libraryKey,JSON.stringify(getShelf().filter(i=>i.id!==item.id)));renderShelf()}
  entry.append(btn,remove);grid.append(entry)
 }
}
$('library').onclick=()=>{renderShelf();$('shelf').showModal()}
$('dismiss').onclick=()=>$('shelf').close()
document.onkeydown=e=>{
 if(busy||e.target.tagName==='INPUT'||$('records').open||$('shelf').open||$('scanner').open||drag)return
 if(e.key==='Escape'){setMode('move');return}
 if((e.metaKey||e.ctrlKey)&&e.key.toLowerCase()==='z'){e.preventDefault();$(e.shiftKey?'redo':'undo').click()}
}
new ResizeObserver(fit).observe(stage)
async function init(){
 let prev;try{prev=JSON.parse(sessionStore.getItem(workKey)||'null')}catch{}
 if(prev){try{await openDoc(prev.doc,prev.sel,false);return}catch{}}
 if(showcase==='auto'||showcase==='light'){
  await task('打开实测结果…',async()=>{const d=await api(showcase+'-example');await openDoc(d,d.layers.length-1,false)
   if(showcase==='light')$('settings').hidden=false
   msg('独立示例 · 可拖动调节，不会改动主工作台')})
  if(doc)return
 }
 await example()
}
// A scan is a preview. Commit the whole selection in a single undo step.
let candidates=[],scanBase=false
function chosen(){
 return $$('#choices input:checked').map(e=>Number(e.value))
}
function countChoices(){
 const n=chosen().length
 $('split').textContent=n>8?'最多选择 8 项':'提取 '+n+' 项并补背景'
 $('split').disabled=n<1||n>8
}
function showScan(useBase){
 if($('scanner').open)$('scanner').close()
 task('扫描画面，识别并合并物体…',async()=>{
  scanBase=useBase
  candidates=await api('scan',{src:useBase?base().id:doc.source})
  $('scope').hidden=base().id===doc.source&&doc.layers.length===1
  $('fromSource').classList.toggle('on',!useBase)
  $('fromBase').classList.toggle('on',useBase)
  $('scanNote').textContent=candidates.length?
    (useBase?'保留前景，在当前底图继续提取。':$('scope').hidden?'按缩略图确认要提取的对象。':'确认后用原图重拆，替换当前图层，可撤销。')+' 名称是模型建议，可修改。':
    '没有找到清晰的独立物体。取消后可用点选或框选。'
  const grid=$('choices');grid.replaceChildren()
  candidates.forEach((a,i)=>{
    const row=document.createElement('label'),thumb=new Image(),check=document.createElement('input'),text=document.createElement('span')
    thumb.src=url(a.thumb);thumb.className='grid';thumb.alt=''
    check.type='checkbox';check.value=i;check.checked=a.checked;check.onchange=countChoices
    text.append(check,a.name);row.append(thumb,text);grid.append(row)
  })
  countChoices();$('scanner').showModal()
 })
}
$('scan').onclick=()=>showScan(embedded&&doc.layers.length>1)
$('fromBase').onclick=()=>showScan(true)
$('fromSource').onclick=()=>showScan(false)
$('cancelScan').onclick=()=>$('scanner').close()
$('clearScan').onclick=()=>{$$('#choices input').forEach(i=>i.checked=false);countChoices()}
$('split').onclick=()=>{
 const indices=chosen()
 $('scanner').close()
 task('正在逐层提取 '+indices.length+' 个对象并修补背景…',async()=>{
  const first=scanBase?{...base()}:{id:doc.source,base:true,x:0,y:0,w:doc.width,h:doc.height}
  const keep=scanBase?doc.layers.slice(1):[]
  if(1+indices.length+keep.length>64)throw Error('图层过多，请减少勾选项')
  const res=await api('batch',{src:first.id,source:doc.source,covered:first.covered,indices})
  const layers=[{...first,...res.back,hidden:false,name:'修补背景'},...res.front,...keep]
  await openDoc({...doc,layers},res.front.length)
  msg('已提取 '+res.front.length+' 个独立图层 · 拖开检查，⌘Z 整批撤销')
 })
}
function updateLight(remember=true){
 const l=current()
 if(l.base||draft||busy)return
 return task('匹配环境光，计算接触阴影…',async()=>{
  const fx=await api('light',{src:base().id,layer:{id:l.id,x:l.x,y:l.y},amount:+$('amount').value,opacity:+$('opacity').value,direction:$('direction').value})
  await Promise.all([load(fx.id),...(fx.shadow?[load(fx.shadow.id)]:[])])
  if(remember)record()
  l.fx=fx; l.hidden=false; original=false;solo=false
  $('settings').hidden=false
  render();msg('已融合 · 可调节环境色和投影，点击「还原」恢复素材')
 })
}
$('light').onclick=()=>updateLight()
$('tune').onclick=()=>{$('settings').hidden=!$('settings').hidden}
for(const key of ['amount','opacity','direction']){
 if(key!=='direction')$(key).oninput=()=>$(key+'Val').textContent=$(key).value+'%'
 $(key).onchange=()=>updateLight()
}
$('unlight').onclick=()=>{record();delete current().fx;render();msg('已还原原始素材')}
function forBoard(data){
 data.layers=data.layers.flatMap(l=>{
  if(!l.fx)return [l]
  const fx=l.fx,sh=fx.shadow;delete l.fx
  l.id=fx.id
  if(!sh)return [l]
  const im=images.get(sh.id)
  return [{id:sh.id,name:l.name+' · 投影',x:l.x+sh.dx,y:l.y+sh.dy,w:im.width,h:im.height,hidden:l.hidden,base:false},l]
 })
 if(data.layers.length>64)throw Error('图层与投影合计超过 64 层，请减少图层后再应用')
 return data
}

if(!embedded && location.search==='?transfer-shelf' && window.opener) {
 // The old and unified workbenches use different browser storage origins.
 document.body.textContent='正在导入本机素材索引…'
 window.opener.postMessage({type:'layerlab-shelf',items:getShelf()},'http://127.0.0.1:8188')
} else if(!embedded) init()
else {
 document.body.classList.add('embedded')
 if(location.origin==='http://127.0.0.1:8188'){
   const migrate=document.createElement('button')
   migrate.textContent='导入旧版素材库'
   $('dismiss').before(migrate)
   let popup
   migrate.onclick=()=>{
     popup=window.open('http://127.0.0.1:8196/?transfer-shelf','_blank','popup,width=420,height=190')
     if(!popup)migrate.textContent='请允许弹窗后重试'
   }
   window.addEventListener('message',e=>{
     if(!popup||e.source!==popup||e.origin!=='http://127.0.0.1:8196'||e.data?.type!=='layerlab-shelf')return
     popup.close();popup=null
     const items=getShelf(),seen=new Set(items.map(i=>i.id))
     const extra=e.data.items.filter(i=>/^[0-9a-f]{64}$/.test(i.id)&&!seen.has(i.id))
     sessionStore.setItem(libraryKey,JSON.stringify([...items,...extra]))
     migrate.textContent='新增 '+extra.length+' 件素材'
     renderShelf()
   })
 }
 document.querySelector('.brand').textContent='图层精修'
 const back=document.createElement('button'), apply=document.createElement('button')
 back.textContent='取消';back.id='back';apply.id='apply';apply.textContent='应用到画布';apply.className='primary'
 $('export').className='border'
 document.querySelector('header').append(back,apply)
 // Embedded edits are temporary until the parent commits them as one undo step.
 window.startPrecision=async(data,commit,close)=>{
   if(data) await openDoc(data,0,false)
   else await openDoc(await api('demo'),1,false)
   const initial=JSON.stringify(doc)
   back.onclick=()=>{
     if(!busy&&(!draft&&initial===JSON.stringify(doc)||confirm('放弃这次精修并返回画布？'))) close()
   }
   apply.onclick=()=>task('正在写回独立图层…',()=>commit(forBoard(structuredClone(doc))))
   if(data&&data.layers.length>1)msg('点选和修补作用于最底层。可移动前景、调整顺序或从原图重拆。')
 }
}

