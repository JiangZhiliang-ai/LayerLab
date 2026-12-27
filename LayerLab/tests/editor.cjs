// Component tests in an in-memory document. No browser or user storage.
const fs=require('node:fs'),assert=require('node:assert/strict'),vm=require('node:vm')
const {parseHTML}=require('linkedom')
const {createCanvas,loadImage}=require('@napi-rs/canvas')
const root='http://127.0.0.1:8196/'
const wait=ms=>new Promise(r=>setTimeout(r,ms))
async function test(mode) {
 const embedded=mode==='studio'
 const base=embedded?'http://127.0.0.1:8188/precision/':root
 const {document}=parseHTML(fs.readFileSync('web/index.html','utf8'))
 const get=k=>document.getElementById(k)
 const board=createCanvas(1200,896)
 const model=new Map()
 const store={getItem:k=>model.get(k),setItem:(k,v)=>model.set(k,v)}
 const failures=[]
 const context={
   document,location:new URL(embedded?base+'index.html':root+'?showcase='+mode),window:{addEventListener(){}},parent:{},
   localStorage:store,sessionStorage:store,console:{log:console.log,error:e=>failures.push(e)},
   URL,URLSearchParams,Blob,structuredClone,setTimeout,fetch:(p,o)=>fetch(new URL(p,base),o),
   ResizeObserver:class{observe(){}},Image:class{constructor(){
     const img=document.createElement('img')
     img.decode=async()=>{img.pixels=await loadImage(Buffer.from(await (await fetch(new URL(img.src,base))).arrayBuffer()))}
     return img
   }}
 }
 const canvas=get('board')
 canvas.getContext=()=>new Proxy(board.getContext('2d'),{get(c,k){
   if(k==='drawImage')return (im,...a)=>c.drawImage(im.pixels||im,...a)
   return typeof c[k]==='function'?c[k].bind(c):c[k]
 },set(c,k,v){c[k]=v;return true}})
 for(let k of ['stage','board'])Object.assign(get(k),{clientHeight:600,clientWidth:850})
 for(let d of document.querySelectorAll('dialog')){d.showModal=()=>d.open=true;d.close=()=>d.open=false}
 Object.defineProperty(get('direction'),'value',{writable:true,value:'auto'})
 vm.createContext(context)
 const read=s=>vm.runInContext(s,context)
 read(fs.readFileSync('web/main.js','utf8'))
 async function settle(){
   for(let i=0;i<2400&&read('busy');i++)await wait(50)
   if(failures.length)throw failures[0]
   assert(!read('busy'))
 }
 await settle()
 if(embedded){
  let received
  await context.window.startPrecision(await (await fetch(base+'api/demo')).json(),d=>received=d,()=>{})
  read('sel=1;setMode("move")')
  get('light').onclick();await settle()
  get('apply').onclick();await settle()
  assert.equal(received.layers.length,5)
  assert(received.layers[1].name.includes('投影'))
  assert(!received.layers[2].fx)
 } else if(mode==='light'){
  assert.equal(read('current().fx.opacity'),55)
  get('unlight').onclick();assert(!read('current().fx'))
  get('undo').onclick();assert.equal(read('current().fx.opacity'),55)
  get('opacity').value=26;get('opacity').onchange();await settle()
  assert.equal(read('current().fx.opacity'),26)
  get('direction').value='right';get('direction').onchange();await settle()
  assert(read('current().fx.vector')>0)
 } else {
  const before=read('doc.layers.length')
  assert.equal(before,5)
  get('scan').onclick();await settle()
  assert(get('scanner').open)
  assert(read('candidates.length')>0)
  // linkedom does not reflect the checked property into :checked.
  for(let el of document.querySelectorAll('#choices input'))if(el.checked)el.setAttribute('checked','')
  read('countChoices()');assert(!get('split').disabled)
  get('split').onclick();await settle()
  assert.equal(read('doc.layers.length'),5)
  get('undo').onclick();assert.equal(read('doc.layers.length'),before)
 }
 console.log(mode,'PASS')
}
(async()=>{for(let mode of ['light','studio','auto'])await test(mode)})().catch(e=>{console.error(e);process.exitCode=1})
