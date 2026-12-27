"""Exercise both new features through the main studio and independent LayerLab."""
from PIL import Image
from psd_tools import PSDImage
import json,io,urllib.request,numpy as np
local='http://127.0.0.1:8196/'
studio='http://127.0.0.1:8188/precision/'
def request(route,data=None,host=studio):
    req=urllib.request.Request(host+route,json.dumps(data).encode() if data is not None else None,headers={'X-LayerLab':'local'})
    with urllib.request.urlopen(req,timeout=180) as r:
        return json.load(r) if r.headers.get_content_type()=='application/json' else r.read()
def asset(key):
    return np.asarray(Image.open(io.BytesIO(request('asset/'+key))))
d=request('api/demo')
src=d['source']
rows=request('api/scan',{'src':src})
picks=[i for i,r in enumerate(rows) if r['checked']]
print([rows[i]['name'] for i in picks],flush=True)
assert 1<=len(picks)<=8
result=request('api/batch',dict(src=src,source=src,indices=picks))
d['layers']= [dict(d['layers'][0],**result['back'])]+result['front']
psd=PSDImage.open(io.BytesIO(request('api/psd',d)))
assert len(psd)==len(picks)+1
for layer,o in zip(list(psd)[1:],d['layers'][1:]):
    assert np.array_equal(np.asarray(layer.mask.topil()),asset(o['id'])[:,:,3])
print('Batch PSD OK',[(l.name,l.bbox) for l in psd],flush=True)
d=request('api/light-example',host=local)
cat=d['layers'][1]
def relight(direction='auto',opacity=55,amount=65):
    return request('api/light',dict(src=d['source'],layer=cat,direction=direction,opacity=opacity,amount=amount))
a=relight()
assert a['id']==cat['fx']['id']
assert np.array_equal(asset(a['id'])[:,:,3],asset(cat['id'])[:,:,3])
assert relight('left')['vector']<0<relight('right')['vector']
assert relight('left',0,0)['id']==cat['id']
cat['x']+=430
cat['fx']=relight()
assert cat['fx']['vector']>a['vector'] and cat['fx']['shadow']['id']!=a['shadow']['id']
psd=PSDImage.open(io.BytesIO(request('api/psd',d)))
assert len(psd)==3 and psd[1].left==cat['x']+cat['fx']['shadow']['dx'] and psd[2].left==cat['x']
cat['hidden']=True
psd=PSDImage.open(io.BytesIO(request('api/psd',d,local)))
assert not psd[1].visible and not psd[2].visible
print('Light PSD, movement, direction, opacity, restore, visibility OK',flush=True)
for row in request('api/history'):
    if row['w']==1200 and row['h']==896:continue
    d=request('api/history',dict(job=row['job']))
    found=request('api/scan',dict(src=d['source']),local)
    print(row['w'],row['h'],[(r['name'],r['checked']) for r in found],flush=True)
print('PASS')
