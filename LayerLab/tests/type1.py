"""Run from LayerLab with PYTHONPATH=. .venv/bin/python tests/type1.py"""
from workspace import *
from importlib.util import spec_from_file_location,module_from_spec
old_path=BASE/'.cache/type1old/imaging.py'
out=RESULTS/'Type1'
out.mkdir(exist_ok=True)
# Known hard-edge target, deliberately coarse selection offset by two pixels.
m=np.zeros((1830,1860),bool)
m[10:-10,10:-10]=True
rgb=np.zeros((*m.shape,3),np.uint8)
rgb[:]=[20,40,65]
rgb[12:-12,12:-12]=[236,192,107]
pic=Photo(Image.fromarray(rgb))
obj,x,y,method=pic.extract(m)
assert method=='分块精修',method
def compare(obj,x,y,label):
    mask=np.zeros_like(m,dtype=np.uint8)
    mask[y:y+obj.height,x:x+obj.width]=np.array(obj)[:,:,3]
    print(label,'edge errors',np.sum((mask>=128)!=(rgb[:,:,0]>100)))
    obj.save(out/(label+'大图.png'))
    return mask
new=compare(obj,x,y,'新版')
assert (new[900,50:-50]==255).all()
orig=Image.open(SAMPLE).convert('RGBA')
mask=Image.new('L',orig.size)
pen=ImageDraw.Draw(mask)
for x in [102,1050]:pen.ellipse((x,182,x+42,224),255)
def holes(module,label):
    result=module.fill(orig,mask,6)
    result.save(out/(label+'修补.png'))
    d=np.abs(np.asarray(result,int)-np.asarray(orig,int))
    assert not d[500:].any()
    print(label,'hole MAE',d[np.array(mask)>0,:3].mean())
holes(__import__('imaging'),'新版')
if old_path.exists():
    spec=spec_from_file_location('old',old_path)
    old=module_from_spec(spec)
    spec.loader.exec_module(old)
    old.lama=lama
    before=compare(*old.Photo(Image.fromarray(rgb)).extract(m)[:3],'旧版')
    assert np.sum((new>=128)!=(rgb[:,:,0]>100))<np.sum((before>=128)!=(rgb[:,:,0]>100))
    holes(old,'旧版')
doc=json.loads((RESULTS/'demo.json').read_text())
lamp=next(i for i in doc['layers'] if i['name']=='台灯')
def rgba(key):
    with Image.open(path(key)) as im:return np.array(im)
full=rgba(lamp['id'])
v,h=[rgba(lamp['parts'][key]) for key in ('visible','inferred')]
inside=full[:,:,3]>0
assert np.array_equal((v+h)[inside],full[inside])
assert not ((v[:,:,3]>0)&(h[:,:,3]>0)).any()
x,y=lamp['x'],lamp['y']
raw=rgba(doc['source'])[y:y+lamp['h'],x:x+lamp['w']]
protected=v[:,:,3]==255
assert protected.any() and np.array_equal(raw[protected],full[protected])
print('protected',protected.sum(),'total changed',((raw!=full).any(-1)&(full[:,:,3]==255)).sum())
