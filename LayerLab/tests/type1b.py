"""Controlled holdouts on local scenes. Run with PYTHONPATH=. from LayerLab."""
from imaging import *
import importlib.util
out=RESULTS/'Type1B'
spec=importlib.util.spec_from_file_location('baseline',out/'before/imaging.py')
old=importlib.util.module_from_spec(spec)
spec.loader.exec_module(old)
old.lama=lama
stats={}
for key,prefix,rect in [('sea','793f',(375,367,995,408)),('forest','7118',(830,310,882,1180)),('sky','793f',(230,124,865,160)),('sand','793f',(164,603,928,658))]:
    orig=Image.open(next((BASE.parent/'app/data/input/studio').glob(prefix+'*.png'))).convert('RGBA')
    mask=Image.new('L',orig.size)
    ImageDraw.Draw(mask).rectangle(rect,fill=255)
    test=orig.copy()
    test.paste((30,30,30,255),mask=mask)
    l,t,r,b=rect
    bounds=l-24,t-24,r+25,b+25
    a=np.array(orig,dtype=float)[:,:,:3]
    inside=np.array(mask)>0
    def score(im):
        v=np.array(im,dtype=float)[:,:,:3]
        assert np.array_equal(a[~ndi.maximum_filter(inside,25)],v[~ndi.maximum_filter(inside,25)])
        gray=v.mean(-1)
        return [round(np.mean(np.abs(v[inside]-a[inside])),3),round(np.abs(gray-ndi.gaussian_filter(gray,1))[inside].mean(),3)]
    stats[key]={}
    for name,fn in [('ref',None),('before',old.fill),('after',fill)]:
        im=fn(test,mask,6) if fn else orig
        stats[key][name]=score(im)
        im.crop(bounds).save(out/(key+name+'.png'))
    print(key,stats[key],flush=True)
(out/'metrics.json').write_text(json.dumps(stats,indent=2))
