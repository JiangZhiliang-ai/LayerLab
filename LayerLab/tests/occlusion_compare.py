"""Offline, aligned comparison of the three results returned by object_patch."""
from pathlib import Path
import base64,json
from urllib.request import urlopen
out=Path(__file__).resolve().parents[1]/'results/结构还原'
doc="""<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>LayerLab · 遮挡区域结构还原</title>
<style>
*{box-sizing:border-box}body{font:16px/1.6 system-ui;color:#1d2b29;background:#f7f6f2;margin:4vh auto;width:min(94%,1280px)}
header{color:#086352;font-weight:bold}h1{font-size:clamp(24px,3vw,38px);margin:10px 0 20px}h2{font-size:19px;margin:0 0 10px}
nav,main{display:flex;gap:12px;flex-wrap:wrap}button{font:inherit;color:inherit;background:white;cursor:pointer;border:1px solid #ccc;padding:8px 16px;border-radius:9px}button[aria-pressed=true]{background:#165d4f;color:white;border-color:#165d4f}
main{gap:20px;margin:24px 0}section{flex:1 1 285px}p{margin:10px 0}.image{aspect-ratio:576/416;position:relative;overflow:hidden;border-radius:12px;background:repeating-conic-gradient(#dadbd7 0 25%,#f9f9f9 0 50%) 0/20px 20px}
img{width:100%;position:absolute;inset:0}body[data-view="0"] .image{aspect-ratio:161/142}body[data-view="0"] img{width:357.764%;left:-149.068%;top:-138.732%}
body[data-view="2"] img:not(.rim){display:none}footer{color:#50645f;margin-top:24px;border-top:1px solid #ccd1cb;padding-top:12px}
</style><body data-view="0"><header>LayerLab　/　局部修复</header><h1>移开猫以后，画框下沿接上了吗？</h1>
<nav><button aria-pressed="true">放大画框</button><button>查看全图</button><button>单看画框层</button></nav>
<main>SECTIONS</main>
<footer>三个版本使用同一张照片、同一选区。原来被遮挡的部分由模型和可见边缘推测。灰白格代表透明区域。</footer>
<script>
const buttons=[...document.querySelectorAll('button')];
buttons.forEach((b,i)=>b.onclick=()=>{document.body.dataset.view=i;buttons.forEach((x,j)=>x.setAttribute('aria-pressed',i===j))})
const layers=LAYERS
for(const col of document.querySelectorAll('.image')){
 for(const name of ['bg','books',col.dataset.key,'light','vase']){
  const im=document.createElement('img');im.alt='';im.src=layers[name];if(name===col.dataset.key)im.className='rim';col.append(im)
 }
}
</script></body></html>"""
def png(buf):
    assert buf.startswith(b'\x89PNG')
    return 'data:image/png;base64,'+base64.b64encode(buf).decode()
items=json.loads((out/'拆出花瓶后.json').read_text())
layers={key:png(urlopen('http://127.0.0.1:8188'+items[i]['src'],timeout=10).read()) for i,key in [(0,'bg'),(1,'books'),(4,'light'),(5,'vase')]}
sections=''
for key,title,detail in [('plain','常规补绘','画框右下有暗斑，木边渐渐变淡。'),('patch','结构还原','沿两侧的边缘补齐木边，保留选区外的阴影。'),('shadow','结构还原＋邻近阴影','同时减轻右侧暗斑，留意靠近书本的接缝。')]:
    layers[key]=png((out/(key+'.png')).read_bytes())
    sections+=f'<section><h2>{title}</h2><div class="image" data-key="{key}"></div><p>{detail}</p></section>'
(out/'画框修复对照.html').write_text(doc.replace('SECTIONS',sections).replace('LAYERS',json.dumps(layers)))
