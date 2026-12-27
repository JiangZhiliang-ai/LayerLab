from discover import *
from imaging import SAMPLE,RESULTS,time
from workspace import document,export
from psd_tools import PSDImage
out=RESULTS/'自动识别'
out.mkdir(exist_ok=True)
doc=document(Image.open(SAMPLE),'自动识别')
src=doc['source']
s=time.time()
rows=scan(src)
print('scan',round(time.time()-s,2),[(r['name'],r['checked'],r['box']) for r in rows],flush=True)
res=batch(src,src,None,[i for i,a in enumerate(rows) if a['checked']])
doc['layers'][0].update(res['back'],name='修补背景')
doc['layers'].extend(res['front'])
(RESULTS/'auto-example.json').write_text(json.dumps(doc,ensure_ascii=False,indent=2))
for i,l in enumerate(doc['layers']):
    Image.open(path(l['id'])).save(out/(str(i)+l['name']+'.png'))
    print(l['name'],l['w'],l['h'])
(out/'自动识别.psd').write_bytes(export(doc))
psd=PSDImage.open(out/'自动识别.psd')
psd.composite(force=True).save(out/'合成预览.png')
print('total seconds',time.time()-s,flush=True)
