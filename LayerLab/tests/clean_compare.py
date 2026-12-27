"""Package unmodified full-frame PNGs from the workbench's completed test."""
from pathlib import Path
import json,base64
from urllib.request import urlopen
from zipfile import ZipFile
from io import BytesIO
from PIL import Image
from psd_tools import PSDImage

out=Path(__file__).resolve().parents[1]/'results/拆图去重'
project=json.loads((out/'fast-canvas.json').read_text())
objects=project['document']['objects']
job=objects[0]['job']
url='http://127.0.0.1:8188'
raw=json.load(urlopen(url+'/studio/jobs/'+job))
assert raw['state']=='done'
html="""<!DOCTYPE html><html lang="zh"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>LayerLab 去重与物件分离</title>
<style>
*{box-sizing:border-box}body{max-width:1280px;margin:auto;background:#15151e;color:#f3f3fa;padding:3% 4%;font:16px/1.6 system-ui}b{color:#c3aaff}h1{font-size:clamp(22px,3vw,36px);margin:4px 0}p{color:#cdcbd8;margin:6px 0}main{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:18px}article{border-radius:14px;background:#262636;overflow:hidden}h2{font-size:19px;margin:12px 18px}section{position:relative;aspect-ratio:576/416;overflow:hidden;background:repeating-conic-gradient(#eee 0 25%,#dadada 0 50%) 0/24px 24px}img{position:absolute;inset:0;width:100%}nav{display:flex;gap:6px;flex-wrap:wrap;margin:18px 0}button{padding:7px 13px;border-radius:9px;border:1px solid #484858;font:inherit;color:inherit;background:#32323f;cursor:pointer}button[aria-pressed=true]{background:#7043dc;border-color:#beaeff}footer{margin:14px 0;color:#c8c8d5;font-size:14px}@media(max-width:720px){main{grid-template-columns:1fr}button{padding:4px 9px}nav{margin:8px 0}}
</style><b>LayerLab　/　快速模式 · 5 层</b><h1>移走摆件，检查原来的位置</h1><p>两边使用同一次拆图的结果。点击下方按钮，对比哪些物体能单独移动。</p><nav></nav><main>"""
with ZipFile(out/'修复后透明图层.zip','w') as z:
 for title,rows in [('Ming 原版',raw['images'][::-1]),('去重分离后',objects)]:
    html+='<article><h2>'+title+'</h2><section>'
    for i,row in enumerate(rows):
        data=urlopen(url+row.get('url',row.get('src'))).read()
        im=Image.open(BytesIO(data))
        assert im.mode=='RGBA' and im.size==(576,416)
        im.verify()
        if rows is objects:
            z.writestr(f"{i+1:02}-{row['name']}.png",data)
        html+='<img alt="'+row['name']+'" src="data:image/png;base64,'+base64.b64encode(data).decode()+'">'
    html+='</section></article>'
html+="""</main><footer>左边的花瓶和台灯在同一层，书和木柜在同一层。右边从原图重新分离出猫、书、花瓶与花、台灯，画框随背景保留。背景补绘部分为模型推测。</footer>
<script>
const nav=document.querySelector('nav')
const choices=[['全部叠放'],['移走猫摆件',3,4,25,-16],['只看猫摆件',3,4],['移走花瓶',4,2,-16,-9],['移走书',1,3,-24,-23],['只看背景',0,0]]
for(const [title,a,b,x,y] of choices){
 const btn=document.createElement('button');btn.textContent=title
 btn.onclick=()=>{
  for(const item of nav.children)item.setAttribute('aria-pressed',item===btn)
  document.querySelectorAll('section').forEach((s,k)=>[...s.children].forEach((img,i)=>{
    const target=i===(k?b:a)
    img.hidden=a!=null && x==null && !target
    img.style.transform=target && x!=null?'translate('+x+'%,'+y+'%)':''
  }))
 }
 nav.append(btn)
}
nav.children[1].click()
</script></html>"""
(out/'去重前后对照.html').write_text(html)
with ZipFile(out/'修复后透明图层.zip') as z:
 assert z.testzip() is None
 print(z.namelist())
if (out/'修复后分层.psd').exists():
 p=PSDImage.open(out/'修复后分层.psd')
 print('PSD',p.size,[l.name for l in p])
 assert len(p)==5 and p.size==(576,416)
