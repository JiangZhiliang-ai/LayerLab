from imaging import *
from workspace import document,segment,path
import torch,imaging
from safetensors.torch import load_file
from spandrel_extra_arches.architectures.MAT import MATArch
torch.set_num_threads(6)
np.random.seed(42);torch.manual_seed(42)
file=MODELS/'repair/MAT_Places_512_fp16.safetensors'
assert hashlib.sha256(file.read_bytes()).hexdigest()=='309dd6ce6e04034dc4b6b15c7bd2a4844d158e03eb2a139e0eca6b366e40c0de'
net=MATArch().load(load_file(str(file))).model.eval().float()
net.z=net.z.float()
def predict(tile,hole):
    img=torch.from_numpy(np.array(tile)).permute(2,0,1)[None].float()/255
    m=torch.from_numpy(np.array(hole)>8)[None,None].float()
    with torch.inference_mode():v=net(img,m)
    return Image.fromarray(np.clip(np.rint(v[0].permute(1,2,0).numpy()*255),0,255).astype('uint8'))
imaging.predict_patch=predict
imaging.native_strip=lambda *a:None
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
    im=fill(test,mask,6,texture=False)
    elapsed=time.monotonic()-start
    v=np.asarray(im)[:,:,:3]
    assert np.array_equal(a[~ndi.maximum_filter(inside,25)],v[~ndi.maximum_filter(inside,25)])
    im.crop(bounds).save(out/(key+'mat.png'))
    stats[key]=[round(float(np.abs(v[inside].astype(float)-a[inside]).mean()),3),round(elapsed,2)]
    print(key,stats[key],flush=True)
    (out/'mat.json').write_text(json.dumps(stats,indent=2))
orig=Image.open(SAMPLE).convert('RGBA')
l=segment(document(orig,'room')['source'],[588,486,750,730])
m=Image.new('L',orig.size);m.paste(Image.open(path(l['id'])).getchannel('A'),(l['x'],l['y']))
m.save(out/'roommask.png')
fill(orig,m,12).crop((502,395,840,790)).save(out/'roommat.png')
