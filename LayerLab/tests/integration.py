import json,io,urllib.request,time,sys
from pathlib import Path
import numpy as np
from PIL import Image
from psd_tools import PSDImage
root=Path(__file__).resolve().parents[1]
host='http://127.0.0.1:8196'
def req(route,data=None):
    body=data if isinstance(data,bytes) else json.dumps(data).encode() if data is not None else None
    r=urllib.request.urlopen(urllib.request.Request(host+route,body,headers={'X-LayerLab':'local'}),timeout=150)
    return json.load(r) if 'json' in r.headers['Content-Type'] else r.read()
def read(key):
    return np.asarray(Image.open(io.BytesIO(req('/asset/'+key))))
d=req('/api/demo')
q=req('/api/upload',(root.parent/'app/web/room-study.png').read_bytes())
assert q['source']==d['source']
orig=read(q['source'])
for points,box in [([[677,620,1]],None),([[402,600,1],[325,545,0]],[348,486,466,681]),(None,[588,486,750,730])]:
    t=time.time()
    layer=req('/api/segment',dict(src=q['source'],box=box,points=points))
    asset=read(layer['id'])
    x,y=layer['x'],layer['y']
    a=asset[:,:,3]==255
    assert a.any()
    patch=orig[y:y+layer['h'],x:x+layer['w']]
    assert np.array_equal(patch[a],asset[a])
    print('selected',layer['method'],layer['w'],layer['h'],int(a.sum()),round(time.time()-t,2))
bg=req('/api/repair',{'src':q['source'],'layer':layer,'margin':12})['id']
new=read(bg)
assert (new!=orig).any() and np.array_equal(new[:400],orig[:400])
q['layers'][0]['id']=bg
layer.update(x=layer['x']-100,name='移动后的猫')
q['layers'].append(layer)
psd=PSDImage.open(io.BytesIO(req('/api/psd',q)))
assert len(psd)==2 and psd[1].name=='移动后的猫' and psd[1].left==x-100 and psd[1].has_mask()
assert np.array_equal(np.asarray(psd[1].mask.topil()),asset[:,:,3])
print('PSD positions and mask OK')
for hist in req('/api/history')[:3]:
    row=req('/api/history',{'job':hist['job']})
    print(hist['w'],sum(bool(k['box']) for k in hist['layers']),row['width'])
    assert row['width']==hist['w']
print('PASS')
