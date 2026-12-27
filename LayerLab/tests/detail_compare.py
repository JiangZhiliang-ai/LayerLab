"""Self-contained comparisons for the local workbench."""
from pathlib import Path
import base64,json
out=Path(__file__).resolve().parents[1]/'results/复杂遮挡'
errors=json.loads((out/'比较.json').read_text())
def image(name):
    return 'data:image/png;base64,'+base64.b64encode((out/(name+'.png')).read_bytes()).decode()
cases=[
 ('wave','浪花转折','沿泡沫边缘手动画了一条引导线。转折接上了，泡沫的细碎起伏仍偏平滑。','曲线引导',[488,288,229,31,218,178]),
 ('lamp','灯罩弧线','利用缺口两端的弧度和透明度自动估计灯罩轮廓。','弧形轮廓',[576,416,103,115,135,110]),
 ('repeat','重复花纹','人工构造的周期图案，可以检查斜线、横线和色块是否对齐。','纹理衔接',[312,208,49,16,190,155]),
 ('sand','自然沙纹','附近纹理不足以进一步改善时，保留常规补绘。本例两张结果相同。','保留常规补绘',[488,288,202,125,190,155])]
rows=[]
for key,name,caption,label,rect in cases:
    rows.append(dict(name=name,caption=caption,label=label,rect=rect,images=[image(key+str(i)) for i in [1,2,3,0]],scores=errors[key]))
rows.append(dict(name='多重遮挡',caption='先勾选台灯、花瓶与花，预览一起移开后的底层。再勾选「同时修补中间层」，单看花瓶后面的台灯。',images=[image('联合修补'),image('中间层')]))
doc="""<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>LayerLab · 遮挡修复对照</title><style>
*{box-sizing:border-box}body{font:16px/1.55 system-ui;background:#f7f7f4;color:#1a302c;margin:4vh auto;width:min(95%,1460px)}
header{font-weight:bold;color:#146253}h1{font-size:clamp(24px,3vw,38px);margin:8px 0 20px}nav{display:flex;flex-wrap:wrap;gap:10px}
button{border:1px solid #ccd4d0;color:inherit;background:white;font:inherit;border-radius:9px;padding:8px 16px;cursor:pointer}
button[aria-pressed=true]{background:#0c6556;color:white;border-color:#0c6556}#zoom{margin-left:auto}
main{display:grid;grid-template-columns:repeat(4,1fr);gap:14px}h2{font-size:17px;margin:0 0 9px}
.view{overflow:hidden;background:white;position:relative;border-radius:12px;aspect-ratio:1.22}img{position:absolute;width:100%;height:auto;inset:0}
footer{color:#46605a;margin-top:15px}#score{font-weight:600;color:#154e43}main.stack{grid-template-columns:1fr 1fr}
.stack img{position:static;display:block}.stack .view{aspect-ratio:auto}
@media(max-width:850px){main{grid-template-columns:1fr 1fr}main.stack{grid-template-columns:1fr}}
</style><header>LayerLab　/　图层精修</header><h1>遮挡区域修复对照</h1>
<nav><button id="zoom">看全图</button></nav><p id="caption"></p><main></main><p id="score"></p><footer></footer>
<script>
const data=DATASET,nav=document.querySelector('nav'),zoom=document.querySelector('#zoom'),grid=document.querySelector('main')
let selected=0,cropped=true
const buttons=data.map((v,i)=>{const b=document.createElement('button');b.textContent=v.name;b.onclick=()=>{selected=i;show()};nav.insertBefore(b,zoom);return b})
function show(){
 const d=data[selected],stack=!d.rect
 buttons.forEach((b,i)=>b.setAttribute('aria-pressed',i===selected))
 grid.className=stack?'stack':'';grid.replaceChildren()
 document.querySelector('#caption').textContent=d.caption;zoom.hidden=stack;zoom.textContent=cropped?'看全图':'放大细节'
 const labels=stack?['移开前景看背景','查看修补后的台灯']:['遮挡输入','常规补绘',d.label,'未遮挡参考']
 d.images.forEach((src,i)=>{
  const section=document.createElement('section'),title=document.createElement('h2'),frame=document.createElement('div'),im=new Image()
  title.textContent=labels[i];im.alt=labels[i];frame.className='view';im.src=src
  if(!stack){
    const [W,H,x,y,w,h]=d.rect
    frame.style.aspectRatio=cropped?w/h:W/H
    if(cropped){im.style.width=W/w*100+'%';im.style.left=-x/w*100+'%';im.style.top=-y/h*100+'%'}
  }
  frame.append(im);section.append(title,frame);grid.append(section)
 })
 document.querySelector('#score').textContent=stack?'':('遮挡区内的平均像素误差　'+d.scores[0]+' → '+d.scores[1])
 document.querySelector('footer').textContent=stack?'预览使用原图坐标，未勾选的图层保持原样。':'对已知图像人为添加遮挡，白底叠放后计算遮挡区 RGB 每通道平均绝对误差，范围 0–255，越低越接近参考。单个样本不能代表所有照片。'
}
zoom.onclick=()=>{cropped=!cropped;show()};show()
</script></html>"""
(out/'遮挡修复对照.html').write_text(doc.replace('DATASET',json.dumps(rows,ensure_ascii=False)))
