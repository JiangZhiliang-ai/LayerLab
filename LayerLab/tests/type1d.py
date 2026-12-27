from imaging import *
import random
import imaging
from alternatives import predict
from unittest.mock import patch
def candidate(test,mask,engine):
    if engine=="lama":return fill(test,mask,6,texture=True)
    # Compare the primary 512 prediction only for other engines.
    with patch.object(imaging,"predict_patch",lambda tile,hole: predict(engine,tile,hole)), patch.object(imaging,"native_strip",return_value=None):
        return fill(test,mask,6)
out=RESULTS/'Type1D-retest'
out.mkdir(exist_ok=True)
cases=[('sea','793f',(530,310,989,549)),('forest','7118',(650,400,1049,849)),('sand','793f',(219,454,658,693)),('shore','793f',(403,386,688,600)),('tree','7118',(377,1130,838,1470))]
stats={}
for key,prefix,rect in cases:
    orig=Image.open(next((BASE.parent/'app/data/input/studio').glob(prefix+'*.png'))).convert('RGBA')
    mask=Image.new('L',orig.size)
    ImageDraw.Draw(mask).rectangle(rect,fill=255)
    test=orig.copy()
    test.paste((30,30,30,255),mask=mask)
    l,t,r,b=rect
    bounds=l-24,t-24,r+25,b+25
    a=np.asarray(orig)[:,:,:3]
    inside=np.array(mask)>0
    stats[key]={}
    orig.crop(bounds).save(out/(key+'ref.png'))
    order=['lama','migan','aotgan']
    random.SystemRandom().shuffle(order)
    for tag,engine in zip('ABC',order):
        start=time.monotonic()
        im=candidate(test,mask,engine)
        elapsed=time.monotonic()-start
        v=np.asarray(im)[:,:,:3]
        assert np.array_equal(a[~ndi.maximum_filter(inside,25)],v[~ndi.maximum_filter(inside,25)])
        im.crop(bounds).save(out/(key+tag+'.png'))
        if engine=='lama' and key in ('sea','forest','sand'):
            assert np.array_equal(np.asarray(im.crop(bounds)),np.asarray(Image.open(RESULTS/'Type1C'/(key+'after.png'))))
        stats[key][tag]=[engine,round(float(np.abs(v[inside].astype(float)-a[inside]).mean()),3),round(elapsed,2)]
    print(key,'ok',flush=True)
    (out/'answers.json').write_text(json.dumps(stats,indent=2))
