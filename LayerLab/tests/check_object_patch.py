from object_patch import *
import time
out=DATA.parent.parent/'LayerLab/results/局部修复'
job=json.loads((out.parent/'拆图去重/fast.json').read_text())['id']
for mode,i,point in [('restore',2,[.56,.69]),('split',1,[.34,.69]),('erase',3,[.56,.69])]:
 t=time.time()
 refs=[{'layer':k} for k in [i]+[a for a in range(1,6) if a!=i]]
 r=repair_object(dict(job=job,layers=refs,mode=mode,selection=dict(point=point)))
 print(mode,r,time.time()-t,flush=True)
 (out/(mode+'.json')).write_text(json.dumps(r))
