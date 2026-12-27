"""Check grounding on previously processed photos without changing any sessions."""
import io,json,urllib.request
from pathlib import Path
from PIL import Image
root=Path(__file__).resolve().parents[1]
folder=root/'results'/'过程对照'
folder.mkdir(exist_ok=True)
def req(route,data=None):
    r=urllib.request.urlopen(urllib.request.Request('http://127.0.0.1:8196'+route,json.dumps(data).encode() if data else None,headers={'X-LayerLab':'local'}),timeout=150)
    return json.load(r) if 'json' in r.headers['Content-Type'] else r.read()
for row in req('/api/history'):
    job=row['job'][:6]
    if job not in ('793f95','46b4b2','711867'): continue
    doc=req('/api/history',{'job':row['job']})
    prompts={'793f95':{'points':[[854,155,1],[852,382,0],[104,300,0]]},'46b4b2':{'box':row['layers'][1]['box']},'711867':{'box':row['layers'][-2]['box']}}
    obj=req('/api/segment',dict(src=doc['source'],**prompts[job]))
    buf=req('/asset/'+obj['id'])
    out=Image.open(io.BytesIO(buf))
    assert out.size==(obj['w'],obj['h']) and out.getchannel('A').getextrema()==(0,255)
    (folder/(job+'-cutout.png')).write_bytes(buf)
    print(job,obj,flush=True)
