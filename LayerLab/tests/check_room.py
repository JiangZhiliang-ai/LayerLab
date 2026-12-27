from collaboration import *
from workspace import RESULTS
out=RESULTS/'协同拆图/room';job=json.loads((out/'job.json').read_text());size=(job['width'],job['height'])
result=inspect_result(job['id'])
print(result['message'],result['scores'][-1],result['structure'])
conf=job['cooperation']
if result['applied']:
 for i,row in enumerate(result['images']): (out/('修复'+str(i)+'.png')).write_bytes(path(row['id']).read_bytes())
bg=np.array(Image.open(DATA/'output/ming'/job['id']/'layer_06.png'))
ref=np.array(photo(conf['source']).rgb.resize(size,Image.Resampling.LANCZOS))
for obj in conf['objects']:
 m=np.array(Image.open(path(obj['mask'])).getchannel('R').resize(size,0))>=128
 l,t,r,b=Image.fromarray(m).getbbox()
 print(obj['name'],structure_similarity(ref,bg,m),[(round(evidence(ref,s,bg),2),round(structure_similarity(ref,bg,s),2)) for s in [m & (np.indices(m.shape)[0]>=t+(b-t)*.6),m & (np.indices(m.shape)[0]<=t+(b-t)*.4)]])
