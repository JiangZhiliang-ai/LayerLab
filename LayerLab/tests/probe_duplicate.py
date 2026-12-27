from workspace import *
from clean_layers import evidence
for i in ['1','2','3','4','5','6','6-初版']:
 folder=RESULTS/'协同拆图'/i
 if not (folder/'job.json').exists():continue
 item=json.loads((folder/'job.json').read_text())
 p=RESULTS/'同图模型横测'/i[0]
 ref=np.asarray(Image.open(p/'input.png')).astype('float32')
 for k in ['fast2','boxed2','current']:
  back=folder/'layer2.png' if k=='current' else p/(k+'.png')
  if not back.exists():continue
  a=np.array(Image.open(back))
  for j,o in enumerate(item['cooperation']['objects']):
   m=np.array(Image.open(path(o['mask'])))[:,:,0]>0
   q=evidence(ref,m,a)
   def grad(x):
    smooth=ndi.gaussian_filter(x.astype('float32'),(1.2,1.2,0))
    return np.stack(np.gradient(smooth,axis=(0,1)),axis=3)
   f,b=grad(ref)[m],grad(a[:,:,:3])[m]
   sim=(f*b).sum()/max(1,np.sqrt((f*f).sum()*(b*b).sum()))
   print(i,k,j,round(q,3),round(float(sim),3))
