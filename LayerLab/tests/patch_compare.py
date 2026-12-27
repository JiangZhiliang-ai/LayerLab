"""Package the verified before/after layers for offline inspection."""
import base64, json
from pathlib import Path
from urllib.request import urlopen

out=Path(__file__).resolve().parents[1]/'results/局部修复'
job=json.loads((out.parent/'拆图去重/fast.json').read_text())
after=json.loads((out/'拆出花瓶后.json').read_text())
def stack(urls):
    tags=[]
    for src in urls:
        data=urlopen('http://127.0.0.1:8188'+src,timeout=10).read()
        assert data.startswith(b'\x89PNG')
        tags.append('<img alt="" src="data:image/png;base64,'+base64.b64encode(data).decode()+'">')
    return '<div class="layers">'+''.join(tags)+'</div>'

doc="""<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>LayerLab · 局部修复前后</title>
<style>
*{box-sizing:border-box}body{margin:5vh auto;background:#f6f5f1;color:#192d2b;font:16px/1.6 system-ui;width:min(94%,1200px)}
header{font-weight:700;color:#146254}h1{font-size:clamp(24px,3vw,42px);line-height:1.3;margin:15px 0 20px}
nav,main{display:flex;gap:10px;flex-wrap:wrap}button{background:#fff;border:1px solid #c4cfca;font:inherit;padding:8px 16px;color:inherit;border-radius:9px;cursor:pointer}
button[aria-pressed=true]{color:white;background:#105e51;border-color:#105e51}
main{gap:24px}section{flex:1 1 340px}h2{font-size:18px;margin:8px 0}p{margin:15px 0}
.layers{aspect-ratio:576/416;position:relative;overflow:hidden;border-radius:12px;background:repeating-conic-gradient(#e3e7e5 0 25%,#f6f7f7 0 50%) 0/22px 22px}
img{width:100%;position:absolute;inset:0}footer{margin-top:20px;color:#53655e}
</style><header>LayerLab　/　局部修复</header><h1>移开物件，看看原位还剩什么</h1>
<nav><button>移开猫</button><button>单看猫</button><button>移开花瓶</button><button>单看花瓶所在层</button><button>全部叠放</button></nav>
<p aria-live="polite"></p><main><section><h2>修复前 · 5 层</h2>BEFORE</section><section><h2>修复后 · 6 层</h2>AFTER</section></main>
<footer>灰白格表示透明区域。留意画框右下角，遮挡处由模型推测补绘，仍可见局部色差。</footer>
<script>
const notes=['左边画框里还留着猫，右边可检查清除后的画框。','比较猫的耳朵、脸和身体轮廓。','左边台灯和花瓶一起动，右边只移开花瓶和花。','左边台灯和花瓶在同一层，右边花瓶和花独立成层。','对照所有图层叠放后的效果。']
const buttons=[...document.querySelectorAll('button')]
function setView(n){
 buttons.forEach((b,i)=>b.setAttribute('aria-pressed',i===n))
 document.querySelector('p').textContent=notes[n]
 document.querySelectorAll('.layers').forEach((panel,side)=>{
   const which=n<2?3:4+side
   Array.from(panel.children).forEach((im,i)=>{
     im.hidden=(n===1||n===3)&&i!==which
     im.style.transform=i===which?(n===0?'translate(26%,-12%)':n===2?'translate(-16%,-9%)':''):''
   })
 })
}
buttons.forEach((b,i)=>b.onclick=()=>setView(i));setView(0)
</script></html>"""
(out/'局部修复前后.html').write_text(doc.replace('BEFORE',stack([l['url'] for l in reversed(job['images'])])).replace('AFTER',stack([l['src'] for l in after])))
