from collaboration import *
from discover import shortlist,classify,combine
from workspace import RESULTS
import sys
for i in sys.argv[1:]:
 key=store(Image.open(RESULTS/'同图模型横测'/i/'input.png'))
 pic=photo(key)
 items=sorted(shortlist(pic),key=lambda v:v[0]-.055*v[1])[:36]
 labels=classify(pic,items)
 for (score,border,xy,mask,area),pred in zip(items,labels):
  if not border:print(i,round(score,3),area,tuple(x*2 for x in xy),pred[:2])
