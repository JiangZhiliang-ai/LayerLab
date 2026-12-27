"""Reopen both exported projects and package the original PNG bytes from the isolated canvas."""
import base64
import io
import json
from pathlib import Path
from zipfile import ZipFile
from PIL import Image
from psd_tools import PSDImage

root=Path(__file__).resolve().parents[1]
out=root/'results/多图拆解'
fixture=json.loads((root/'.cache/multiphoto-fixture.json').read_text())
objects=fixture['project']['document']['objects']
assert len({o['sourceGroup'] for o in objects})==2
packed={}
for title,size,count in [('room-study',(1200,896),5),('shoreline',(1100,731),3)]:
    f=out/(title+'.psd')
    psd=PSDImage.open(f)
    group=[o for o in objects if o['sourceName'].startswith(title+'.')]
    assert len(group)==len(psd)==count
    assert psd.size==tuple(group[0]['crop'][2:])==size
    assert len({o['sourceGroup'] for o in group})==1
    psd.composite(force=True).save(f.with_suffix('.png'))
    for i,(o,layer) in enumerate(zip(group,psd)):
        data=base64.b64decode(fixture['assets'][o['asset']])
        im=Image.open(io.BytesIO(data))
        assert im.size==tuple(o['crop'][2:]) and layer.name==o['name']
        if i:
            assert im.getchannel('A').getextrema()==(0,255) and layer.has_mask()
            assert (layer.left,layer.top)==(round(o['x']-group[0]['x']),round(o['y']-group[0]['y']))
        name=o['name'] if i else '背景'
        packed[f'{title}/{i:02d}-{name}.png']=data
    print(f.name,psd.size,len(psd))
archive=out/'分层素材.zip'
with ZipFile(archive,'w') as z:
    for name,data in packed.items():
        z.writestr(name,data)
with ZipFile(archive) as z:
    assert z.testzip() is None and len(z.namelist())==8
    print(z.namelist())
