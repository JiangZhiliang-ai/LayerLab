"""Run on local fixture jobs. No new Ming jobs. Includes constructed failure replays."""
import json
from pathlib import Path
import numpy as np
from PIL import Image
from collaboration import (duplicate_layers,check_stack,inspect_result,separate_neighbors,
                            recover_foreground,photo,path,DATA)
from workspace import RESULTS
def job(name):
    return json.loads((RESULTS/name/'job.json').read_text())
def files(name):
    return sorted((DATA/'output/ming'/job(name)['id']).glob('layer_*.png'))
# Real duplicated basketball, in contrast to distinct but similar-looking copies.
ball=inspect_result(job('新图实测/154651')['id'])
assert ball['applied'] and len(ball['removed'])==1 and len(ball['images'])==2
print('basketball',ball['message'])
a=np.array(Image.open(files('新图实测/154651')[0]))
def dup(b,score=None):
    return duplicate_layers([(0,a[:,:,3]>96,a),(1,b[:,:,3]>96,b)],a[:,:,:3],score or [[],[]])[1]
assert not dup(np.roll(a,130,axis=1))
assert not dup(a,[[1.,0.],[0.,1.]])
b=a.copy();b[:8,:8]=255
assert not dup(b)
assert dup(a)=={1:0}
# Replay the actual merged prediction in slots 2 and 3, using the newer masks.
info=job('相邻分离/150760')
raw=files('识别复测/150760')
old_empty=files('新图实测/150760')[0]
for filler in [old_empty,raw[1]]:
    result=check_stack(info,[raw[0],raw[1],filler,raw[2],raw[3]])
    assert result['split']==[2,3] and len(result['images'])==5,result
    l,r=[np.asarray(Image.open(path(i['id']))) for i in result['images'][1:3]]
    original=np.asarray(Image.open(raw[1]))
    assert not ((l[:,:,3]>0)&(r[:,:,3]>0)).any()
    assert np.array_equal(np.maximum(l,r),original)
    print('joined foreground',result['message'])
# Partial detection: one already selected. Supplement without cloning or exceeding cap.
conf=info['cooperation']
def candidate(o):
    m=np.asarray(Image.open(path(o['mask'])).getchannel('R'))>127
    return dict(name=o['name'],area=m.mean(),mask=m,box=o['box'],z=o['depth'],checked=False)
items=[candidate(o) for o in conf['objects']]
pic=photo(conf['source'])
extra=recover_foreground(pic,items,None,8,items[:1])
more=separate_neighbors(extra,items,8)
assert more[0] is items[0] and len(more)>=4
assert len(recover_foreground(pic,items,None,2,items[:1]))<=2
print('partial detection 1 ->',len(more))
for name in ['协同拆图/room','新图实测/155272','相邻分离/150760']+['协同拆图/'+str(i) for i in range(1,7)]:
    qa=inspect_result(job(name)['id'])
    assert not qa['removed'] and not qa['split'] and not qa['review'],(name,qa)
    if name.endswith('room'):assert qa['recovered']==[3]
    print(name,qa['message'])
