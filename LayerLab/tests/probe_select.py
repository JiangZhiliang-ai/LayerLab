from collaboration import *
from workspace import RESULTS
for line in (RESULTS/'协同拆图/probe.log').read_text().splitlines():
 if not line[0].isdigit():continue
 i,key,*_=line.split()
 import ast
 rows=[dict(name=n,box=b,checked=c) for n,b,c in ast.literal_eval(line[line.index('['):])]
 pic=photo(key)
 print(i,[(a['name'],a['box'],round(a['score'],2),round(a['z'],2)) for a in select(pic,rows,depth_map(pic.rgb),8)],flush=True)
