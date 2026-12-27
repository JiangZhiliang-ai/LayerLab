from collaboration import *
from workspace import RESULTS
from PIL import ImageDraw
base=RESULTS/'同图模型横测/5';out=RESULTS/'协同拆图'
job=json.loads((base/'fast.json').read_text())['id']
conf=plan(job,3,False)
a,b=[np.array(Image.open(path(s['mask'])))[:,:,0]>0 for s in conf['objects']]
bg=Image.open(base/'fast2.png')
truth=np.array(Image.open(base/'base.png'))[:,:,:3].astype('float32')
mask=np.array(Image.open(base/'rear.png'))[:,:,3]>=128
l,t,r,d=Image.fromarray(b).getbbox()
rect=np.zeros_like(b);rect[t:d,l:r]=True
for n,hole,margin in [('box',rect,7),('joint',a|b,8),('overlap',b|(rect&a),10),('dilated',rect,14)]:
 result=fill(bg,Image.fromarray(hole).convert('L'),margin)
 result.save(out/(n+'.png'))
 print(n,abs(truth-np.array(result)[:,:,:3])[mask].mean())
