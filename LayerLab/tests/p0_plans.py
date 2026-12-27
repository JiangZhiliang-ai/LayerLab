from collaboration import *
from workspace import RESULTS
for sub in ['相邻分离/150760','新图实测/155272','识别复测/154651']+['协同拆图/'+s for s in ['room','1','2','3','4','5','6']]:
    job=json.loads((RESULTS/sub/'job.json').read_text())
    auto='协同拆图' not in sub or 'room' in sub
    a=plan(job['id'],3,auto)
    print(sub,a['plan']==job['cooperation']['plan'],a['separated'],a['supplemented'],[i['box'] for i in a['objects']],flush=True)
    if not auto:print('auto',plan(job['id'],3,True)['layers'],flush=True)
