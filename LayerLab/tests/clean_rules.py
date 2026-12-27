"""No model invocation. Run with PYTHONPATH=. .venv/bin/python tests/clean_rules.py."""
import numpy as np
from clean_layers import conflicts, evidence

rows=[(0,'同类物件',None),(1,'同类物件',None)]
assert conflicts(rows,[[1,0,0],[0,1,0]])[1:]==([],[])
assert conflicts(rows,[[1,0,0],[1,0,0]])[2]==['同类物件']*2
assert conflicts(rows,[[.61,.99,.07],[0,1,0]])[1]==['同类物件']
assert not conflicts(rows,[[0,0,1],[0,0,1]])[0]
ref=np.zeros((20,20,3),dtype=np.uint8)
mask=np.ones((20,20),bool)
layer=np.full((20,20,4),255,dtype=np.uint8)
assert evidence(ref,mask,layer)==0
layer[:,:,:3]=0
assert evidence(ref,mask,layer)==1
layer[:,:,3]=0
assert evidence(ref,mask,layer)==0
print('Clean-layer rules passed')
