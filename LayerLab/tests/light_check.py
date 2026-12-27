from lighting import lighting,flatten_effects
from workspace import *
from psd_tools import PSDImage
out=RESULTS/'光影融合'
out.mkdir(exist_ok=True)
scene=next(r for r in history() if r['job'].startswith('793f95'))
doc=document(Image.open(BASE.parent/'app/data/input/studio'/(scene['job']+'.png')),'沙滩')
cat=next(l for l in json.loads((RESULTS/'demo.json').read_text())['layers'] if l['name']=='猫摆件')
cat.update(x=168,y=409,ox=168,oy=409)
doc['layers'][0]['name']='沙滩原图'
doc['layers'].append(cat)
cat['fx']=lighting(doc['source'],cat)
(RESULTS/'light-example.json').write_text(json.dumps(doc,ensure_ascii=False,indent=2))
print(cat['fx'])
psd=out/'沙滩与猫-光影.psd'
psd.write_bytes(export(flatten_effects(doc)))
p=PSDImage.open(psd)
assert len(p)==3 and p[1].name=='猫摆件 · 投影' and p[1].has_mask()
p.composite(force=True).save(out/'融合后.png')
assert np.array_equal(np.array(p[2].mask.topil()),np.asarray(Image.open(path(cat['id'])))[:,:,3])
assert lighting(doc['source'],cat,0,0)['id']==cat['id']
assert 'shadow' not in lighting(doc['source'],cat,65,0)
print('PASS',[(l.name,l.bbox) for l in p])
