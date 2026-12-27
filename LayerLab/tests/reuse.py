"""Export an independent, editable beach composite through the local service."""
from pathlib import Path
import io, json, urllib.request
from psd_tools import PSDImage
from PIL import Image
import numpy as np
root=Path(__file__).resolve().parents[1]
def request(route,obj=None):
    body=json.dumps(obj).encode() if obj else None
    with urllib.request.urlopen(urllib.request.Request('http://127.0.0.1:8196'+route,body,headers={'X-LayerLab':'local'}),timeout=150) as resp:
        return json.load(resp) if 'json' in resp.headers['Content-Type'] else resp.read()
row=next(r for r in request('/api/history') if r['job'].startswith('793f95'))
doc=request('/api/history',{'job':row['job']})
doc['layers'][0]['name']='沙滩原图'
cat=next(k for k in request('/api/demo')['layers'] if k['name']=='猫摆件')
cat.update(x=168,y=409)
doc['layers'].append(cat)
folder=root/'results'/'跨图复用'
folder.mkdir(exist_ok=True)
out=folder/'沙滩与猫.psd'
out.write_bytes(request('/api/psd',doc))
psd=PSDImage.open(out)
assert len(psd)==2 and psd.size==(1100,731)
assert psd[1].name==cat['name'] and psd[1].bbox==(168,409,329,654)
assert np.array_equal(np.asarray(psd[1].mask.topil()),np.asarray(Image.open(root/'results'/'房间静物'/'猫摆件.png').getchannel('A')))
psd.composite(force=True).save(folder/'合成预览.png')
print('PASS',psd.size,[(l.name,l.bbox,l.has_mask()) for l in psd])
