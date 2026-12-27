from collaboration import *
from workspace import RESULTS
out=RESULTS/'协同拆图'
for n in ['1','2','3','4','5','6','room']:
 job=json.loads((out/n/'job.json').read_text())
 auto=n=='room'
 checked=plan(job['id'],3,auto)
 print(n,'same plan',checked['plan']==job['cooperation']['plan'],'auto count',plan(job['id'],3,True)['layers'],flush=True)
 assert checked['plan']==job['cooperation']['plan']
