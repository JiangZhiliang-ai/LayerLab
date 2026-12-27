import numpy as np
from collaboration import separate_neighbors

def region(x,r,name='区域 1'):
    mask=np.zeros((100,100),bool)
    mask[20:70,x:r]=True
    return dict(name=name,mask=mask,area=mask.mean(),box=(x,20,r,70))

parent=region(10,90,'候选主体')
a,b=region(10,50),region(50,90)
assert separate_neighbors([parent],[a,b],2)==[a,b]
assert separate_neighbors([parent],[a,b],1)==[parent]
assert separate_neighbors([parent],[a,region(30,90)],2)==[parent]
assert separate_neighbors([parent],[a,region(70,90)],2)==[parent]
assert separate_neighbors([parent],[a,a],2)==[parent]
