"""Withhold known trim pixels and test actual local removal. Run with PYTHONPATH=."""
from pathlib import Path
import json
import numpy as np
from PIL import Image
from scipy import ndimage as ndi
from object_patch import layer_image,remove
from occlusion import recover

out=Path(__file__).resolve().parents[1]/'results'
job=json.loads((out/'拆图去重/fast.json').read_text())
frame=layer_image(job['id'],{'layer':3},(job['width'],job['height']))
def rgb(im):
    return np.array(Image.alpha_composite(Image.new('RGBA',im.size,'white'),im).convert('RGB'),float)
for edge,box in [('top',(287,50,350,95)),('left',(210,132,265,193)),('right',(374,125,422,183))]:
    l,t,r,b=box
    mask=np.zeros((frame.height,frame.width),bool)
    mask[t:b,l:r]=True
    occluded=frame.copy()
    occluded.paste((47,84,129,255),box)
    plain=remove(occluded,mask)
    restored,extra,kind=recover(occluded,plain,mask)
    assert np.array_equal(np.asarray(restored)[~mask],np.asarray(frame)[~mask])
    errors=[np.abs(rgb(im)-rgb(frame))[mask].mean() for im in (plain,restored)]
    print(edge,kind,'RGB MAE on white',errors,flush=True)
    if kind:
        for n in (1,2,3):
            other,_,orient=recover(*[Image.fromarray(np.rot90(np.array(im),n)) for im in (occluded,plain)],np.rot90(mask,n))
            assert orient==kind
            assert np.abs(np.array(other,float)-np.rot90(np.array(restored),n)).max()<=1
# A flat plate with no geometric cues should preserve ordinary inpainting.
back=Image.new('RGBA',(220,160),'gray')
mask=np.zeros((160,220),bool)
mask[55:105,78:142]=True
assert recover(back,back,mask)==(back,None,None)
# Test a known internal step hidden behind an object. The neutral fill here
# isolates the line continuation algorithm independently of the model.
plate=np.full((160,220,4),255,np.uint8)
plate[80:,:,:3]=65
bad=plate.copy()
bad[mask,:3]=140
test=Image.fromarray(bad)
guided,_,kind=recover(test,test,mask)
assert kind=='line'
assert np.array_equal(np.asarray(guided)[~mask],plate[~mask])
assert np.abs(np.array(guided,float)-plate).sum()<np.abs(bad.astype(float)-plate).sum()
print('PASS line, flat region, rotation, outside pixel checks')
