from collaboration import *
from workspace import RESULTS
job=json.loads((RESULTS/'协同拆图/room/job.json').read_text())
key=source_key(job['id']);pic=photo(key);rows=scan(key);depth=depth_map(pic.rgb)
print([(r['name'],r['box'],r['checked']) for r in rows])
for a in select(pic,rows,depth,8):print(a['name'],a['box'],round(a['z'],3),round(a['score'],3),a['checked'])
