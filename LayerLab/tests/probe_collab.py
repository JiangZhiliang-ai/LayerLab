from workspace import *
from discover import scan
import time
for i in range(1,7):
 t=time.monotonic()
 key=store(Image.open(RESULTS/'同图模型横测'/str(i)/'input.png').convert('RGBA'))
 rows=scan(key)
 print(i,key,round(time.monotonic()-t,1),[(r['name'],r['box'],r['checked']) for r in rows],flush=True)
