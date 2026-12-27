from collaboration import *
from discover import classify
from workspace import RESULTS
import ast
def groups(i,key,rows):
 pic=photo(key); depth=depth_map(pic.rgb)
 props=[]
 for row in rows:
  mask,_=pic.predict(box=row['box'])
  l,t,r,b=Image.fromarray(mask).getbbox()
  if l<1 or t<1 or r>510 or b>510:continue
  props.append((row['name'],(l,t,r,b),mask,float(np.median(depth[mask]))))
 items=[];notes=[]
 for j,(name,(l,t,r,b),m,z) in enumerate(props):
  for k,(title,(x,y,u,v),s,d) in enumerate(props):
   if t>=y or abs(z-d)>.22 or b>=v or min(r,u)-max(l,x)<.58*min(r-l,u-x) or y-b>10:continue
   if abs((x+u)-(l+r))>.7*max(r-l,u-x):continue
   if (m&s).sum()>.08*min(m.sum(),s.sum()):continue
   union=m|s
   small=np.array(Image.fromarray(union).resize((256,256)))
   rect=Image.fromarray(small).getbbox()
   items.append((0,0,rect,small,small.sum()))
   notes.append((name,title,rect,round(z,2),round(d,2)))
 for note,result in zip(notes,classify(pic,items)):
  print(i,note,result[:2])
for line in reversed((RESULTS/'协同拆图/probe.log').read_text().splitlines()):
 if not line[0].isdigit():continue
 i,key,*_=line.split()
 rows=[dict(name=n,box=b,checked=c) for n,b,c in ast.literal_eval(line[line.index('['):])]
 groups(i,key,rows)
