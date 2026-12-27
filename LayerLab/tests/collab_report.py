"""Score already completed local requests. Reference layers are read only here."""
from pathlib import Path
from PIL import Image
import numpy as np,hashlib,json,base64,csv,sys
from urllib.request import Request,urlopen
from psd_tools import PSDImage
root=Path(__file__).resolve().parents[1]
base=root/'results/同图模型横测'
out=root/'results/协同拆图'
url='http://127.0.0.1:8188'
def read(p):return json.loads(p.read_text())
def pic(f):return Image.open(f).convert('RGBA')
def m(p):return np.array(p)[:,:,3]>=128
def rgb(p):return np.array(p.convert('RGB')).astype(float)
def mae(a,b,sel):return round(float(abs(rgb(a)-rgb(b))[sel].mean()),4)
def iou(a,b):return round(float((a&b).sum()/max(1,(a|b).sum())*100),4)
def inspect(job):
 req=Request(url+'/precision/api/clean',data=json.dumps(dict(job=job,cooperation=True)).encode(),headers={'X-LayerLab':'local'})
 return json.load(urlopen(req,timeout=180))
def evaluate(n):
 folder=out/n;src=base/n[0]
 record=read(folder/'result.json')
 assert record['seed']==42 and record['steps']==8 and record['layers']==3 and record['speed']=='fast'
 assert np.array_equal(rgb(pic(src/'input.png')),rgb(pic(root.parent/'app/data/input/studio'/(record['id']+'.png'))))
 quality=inspect(record['id'])
 (folder/'最终检查.json').write_text(json.dumps(quality,indent=2,ensure_ascii=False))
 if quality['applied']:
  for i,layer in enumerate(quality['images']):
   (folder/f'layer{i}.png').write_bytes(urlopen(url+'/precision/asset/'+layer['id']).read())
 a,b=m(pic(src/'top.png')),m(pic(src/'rear.png'))
 t,r,bg=[pic(folder/f'layer{i}.png') for i in range(3)]
 order=iou(m(t),a)+iou(m(r),b)>=iou(m(r),a)+iou(m(t),b)
 if not order:t,r=r,t
 clean=Image.alpha_composite(bg,r)
 clean.save(folder/'移开前景.png');r.save(folder/'后物.png')
 return dict(job=record['id'],order=bool(order),top=iou(m(t),a),rear=iou(m(r),b),hidden=iou(m(r)&a,b&a),
    move=mae(clean,pic(src/'clean.png'),a),base=mae(bg,pic(src/'base.png'),a|b),
    other=mae(clean,pic(src/'clean.png'),~a),qa=quality['message'])
def encode(file):return 'data:image/png;base64,'+base64.b64encode(file.read_bytes()).decode()
rows={};old=read(base/'stats.json');manifest=read(base/'batch.json')
metrics={'top':'前景IoU','rear':'后物IoU','hidden':'遮挡IoU','move':'移走前景MAE','base':'空背景MAE','other':'移走后其余区域MAE','order':'顺序正确'}
for item in manifest:
 n=str(item['id']);src=base/n
 assert hashlib.sha256((src/'input.png').read_bytes()).hexdigest()==item['sha256']
 if not (out/n/'result.json').exists():continue
 rows[n]=evaluate(n)
 print(n,rows[n])
if len(rows)<6:sys.exit(0)
initial=evaluate('6-初版')
(out/'协同数据.json').write_text(json.dumps({**rows,'6-初版':initial},indent=2,ensure_ascii=False))
with (out/'同图对比.csv').open('w',encoding='utf-8-sig',newline='') as f:
 w=csv.writer(f);w.writerow(['图','方案','任务编号',*metrics.values(),'检查'])
 for n,r in rows.items():
  for route,label in [('fast','Ming 自动'),('boxed','Ming 已知框和顺序')]:
   w.writerow([manifest[int(n)-1]['name'],label,read(base/n/(route+'.json'))['id'],*[old[t][route][int(n)-1] for t in metrics.values()],''])
  for result,label in [(r,'协同')]+([(initial,'初版')] if n=='6' else []):
   w.writerow([manifest[int(n)-1]['name'],label,result['job'],*[float(result[k]) for k in metrics],result['qa']])
means={k:[np.mean(old[t]['fast']),np.mean([r[k] for r in rows.values()]),np.mean(old[t]['boxed'])]for k,t in metrics.items()}
print('mean',means)
data=[]
for item in manifest:
 n=str(item['id']);src=base/n
 variants=[]
 for baseline,ref,now in [('fastclean','clean','移开前景'),('fastrear','rear','后物'),('fast2','base','layer2')]:
  variants.append([encode(p) for p in [src/(ref+'.png'),src/(baseline+'.png'),out/n/(now+'.png')]])
 data.append([item['name'],variants,rows[n],old['遮挡IoU']['fast'][int(n)-1],encode(src/'input.png')])
table=''.join('<tr><th>'+metrics[k]+'</th>'+''.join('<td>'+('%.2f'%val)+'</td>' for val in means[k])+'</tr>' for k in ('hidden','rear','top','move','base','other'))
html=Path(__file__).with_name('collab.html').read_text()
target=out/'协同拆图实测.html'
target.write_text(html.replace('TABLEHERE',table).replace('DATAHERE',json.dumps(data,ensure_ascii=False)).replace('FIRSTHERE',encode(out/'6-初版/后物.png')).replace('FIXHERE',encode(out/'旧版画框修复.png')))
for n in ['room','6']:
 if not (out/n/"协同图层.psd").exists():continue
 psd=PSDImage.open(out/n/'协同图层.psd')
 print(n,psd.size,[(x.name,x.bbox) for x in psd])
 assert len(psd)==len(read(out/n/'画布.json')['document']['objects']) and psd.size==(read(out/n/'job.json')['width'],read(out/n/'job.json')['height'])
