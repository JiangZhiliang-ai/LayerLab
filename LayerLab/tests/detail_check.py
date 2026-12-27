"""Hide known pixels, run production code and compare without supplying the reference."""
from pathlib import Path
from PIL import Image,ImageDraw
import json
import numpy as np
from scipy import ndimage as ndi
from object_patch import layer_image,remove
from detail_repair import contours,texture,guide_curves

out=Path(__file__).resolve().parents[1]/'results/复杂遮挡'
out.mkdir(exist_ok=True)
job=json.loads((out.parent/'拆图去重/fast.json').read_text())['id']
lamp=layer_image(job,{'layer':1},(576,416))
sand=Image.open(out.parent/'Type1D/sandref.png').convert('RGBA')
# A periodic swatch with a known phase, for testing the donor selection.
y,x=np.indices((208,312))
q=(((x+2*y)%29)<6)*40+((y%23)<5)*38+((x%29)<4)*18
swatch=Image.fromarray(np.stack([68+q,104+q,116+q],2).astype('uint8')).convert('RGBA')
guide=[(250,81),(295,88),(307,98),(312,117),(325,124),(361,129),(377,136),(387,155),(420,161)]
def rgb(im):
    return np.array(Image.alpha_composite(Image.new('RGBA',im.size,'white'),im).convert('RGB'),float)
metrics={}
for case,ref,box in [('lamp',lamp,(149,137,191,173)),('sand',sand,(263,170,335,236)),('wave',sand,None),('repeat',swatch,(104,66,161,127))]:
    m=Image.new('L',ref.size)
    pen=ImageDraw.Draw(m)
    if box:pen.rectangle(box,fill=255)
    else:
        pen.line([(292,86),(313,116),(367,129),(384,151)],255,width=36,joint='curve')
        for x,y in [(292,86),(384,151)]:pen.ellipse((x-18,y-18,x+18,y+18),fill=255)
    hole=np.array(m)>0
    sample=ref.copy();sample.paste((45,30,95,255),mask=m)
    plain=remove(sample,hole)
    if case=='wave':
        other=ref.copy();other.paste((255,86,12,255),mask=m)
        assert np.array_equal(np.asarray(plain),np.asarray(remove(other,hole)))
        print('PASS occluder color invariance')
        best=guide_curves(sample,plain,hole,[guide])
    elif case=='lamp':
        best,n=contours(sample,plain,hole)
        assert n
    else:
        best,n=texture(sample,plain,hole)
        if case=='repeat':assert n
    for i,pic in enumerate((ref,sample,plain,best)):
        assert np.array_equal(np.asarray(pic)[~hole],np.asarray(ref)[~hole])
        pic.save(out/f'{case}{i}.png')
    err=[round(float(abs(rgb(pic)-rgb(ref))[hole].mean()),3) for pic in (plain,best)]
    print(case,err,flush=True)
    metrics[case]=err
    if case!='sand':assert err[1]<err[0]
    assert err[1]<=err[0]
(out/'比较.json').write_text(json.dumps(metrics,indent=2))
