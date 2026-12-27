from discover import *
from imaging import SAMPLE,time
s=time.time()
p=photo(store(Image.open(SAMPLE)))
items=shortlist(p)
labels=classify(p,items)
print(time.time()-s,len(items))
for (q,b,rect,m,n),c in zip(items,labels):
 print(round(q,3),b,[int(a*k/256) for a,k in zip(rect,p.rgb.size*2)],n,c)
