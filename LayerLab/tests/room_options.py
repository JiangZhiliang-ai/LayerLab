from collaboration import *
from workspace import RESULTS
out=RESULTS/'协同拆图/room';job=json.loads((out/'job.json').read_text());size=(job['width'],job['height'])
conf=job['cooperation']
bg=Image.open(DATA/'output/ming'/job['id']/'layer_06.png')
masks=[np.array(Image.open(path(o['mask'])).getchannel('R').resize(size,0))>=128 for o in conf['objects']]
print('areas',[m.mean() for m in masks],bg.getchannel('A').getextrema())
for n,area in [('all',np.logical_or.reduce(masks)),('small',np.logical_or.reduce([m for m in masks if m.mean()<.10])),('only',masks[2])]:
 patch=fill(bg,Image.fromarray(area).convert('L'),margin=8)
 patch.save(out/(n+'.png'))
 print(n,area.mean())
