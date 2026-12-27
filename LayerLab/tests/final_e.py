from imaging import *
import random
out=RESULTS/'Type1E'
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
    start=time.monotonic()
    im=fill(test,mask,6,texture=True,engine="structure")
    elapsed=time.monotonic()-start
    v=np.asarray(im)[:,:,:3]
    assert np.array_equal(a[~ndi.maximum_filter(inside,25)],v[~ndi.maximum_filter(inside,25)])
    im.crop(bounds).save(out/(key+'final.png'))
    assert np.array_equal(np.array(im.crop(bounds)),np.array(Image.open(out/(key+'auto.png'))))
    stats[key]=[round(float(np.abs(v[inside].astype(float)-a[inside]).mean()),3),round(elapsed,2)]
    print(key,stats[key],flush=True)
    (out/'final.json').write_text(json.dumps(stats,indent=2))
