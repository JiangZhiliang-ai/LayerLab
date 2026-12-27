"""Present the layers persisted by the workbench's real auto-mode room run."""
from pathlib import Path
from psd_tools import PSDImage
import base64,json
base=Path(__file__).resolve().parents[1]
root=base/'results/协同拆图/room'
job=json.loads((root/'job.json').read_text())
canvas=json.loads((root/'画布.json').read_text())['document']['objects']
psd=PSDImage.open(root/'协同图层.psd')
assert len(canvas)==len(psd)==6 and psd.size==(576,416)
assert all(x['cleaned'] and x['job']==job['id'] for x in canvas)
assert '补回空层' in canvas[0]['cleanupNote']
assert [x.name for x in psd]==[x['name'] for x in canvas]
for l in psd:
 assert l.width>0 and l.height>0 and l.topil().getchannel('A').getextrema()[1]>32
def image(path):
 return 'data:image/png;base64,'+base64.b64encode(path.read_bytes()).decode()
imgs=[image(base.parent/'app/data/input/canvas-assets'/(x['asset']+'.png')) for x in reversed(canvas)]
src=base.parent/'app/data'
raw=image(src/'output/ming'/job['id']/'layer_06.png')
original=image(src/'input/studio'/(job['id']+'.png'))
template=Path(__file__).with_name('room_demo.html').read_text()
(root/'房间拆图对照.html').write_text(template.replace('IMAGESHERE',json.dumps(imgs)).replace('RAWHERE',raw).replace('SOURCEHERE',original))
print(canvas[0]['cleanupNote'])
