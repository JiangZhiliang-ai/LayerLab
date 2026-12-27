"""Verify UI-exported PSDs, then present their corresponding workbench assets offline."""
import json,base64
from pathlib import Path
from psd_tools import PSDImage
from PIL import Image
import numpy as np
root=Path(__file__).resolve().parents[1]
out=root/'results/P0'
data=root.parent/'app/data'
def read(p):return json.loads(p.read_text())
def uri(p):return 'data:image/png;base64,'+base64.b64encode(p.read_bytes()).decode()
def collect(case,earlier,count):
    folder=out/case
    job=read(folder/'job.json')
    before=read(root/'results'/earlier/'job.json')
    assert (data/'input/studio'/(job['id']+'.png')).read_bytes()==(data/'input/studio'/(before['id']+'.png')).read_bytes()
    old=sorted((data/'output/ming'/before['id']).glob('layer_*.png'))
    psd=PSDImage.open(folder/'协同图层.psd')
    canvas=read(folder/'画布.json')['document']['objects']
    print(case,psd.size,[(x.name,x.bbox) for x in psd],canvas[0]['cleanupNote'])
    assert len(psd)==len(canvas)==count and psd.size==(job['width'],job['height'])
    assert [x.name for x in psd]==[x['name'] for x in canvas]
    imgs=[]
    for j,(l,obj) in enumerate(zip(psd,canvas)):
        assert l.width>0 and l.height>0 and obj['job']==job['id']
        f=data/'input/canvas-assets'/(obj['asset']+'.png') if 'asset' in obj else data/'output/ming'/job['id']/f'layer_{count-j:02}.png'
        im=Image.open(f)
        assert im.size==psd.size
        assert np.array_equal(np.asarray(im.crop(l.bbox).getchannel('A')),np.asarray(l.mask.topil() if l.has_mask() else l.topil().getchannel('A')))
        assert im.getchannel('A').getextrema()[1]>96
        imgs.append(uri(f))
    return [[uri(f) for f in old],list(reversed(imgs))]
items=[collect('balloons','识别复测/150760',6),collect('duplicate','新图实测/154651',2)]
(out/'分离与去重.html').write_text(Path(__file__).with_name('p0_demo.html').read_text().replace('DATA_HERE',json.dumps(items)))
