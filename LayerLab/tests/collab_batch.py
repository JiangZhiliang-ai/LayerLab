from pathlib import Path
import json,hashlib,subprocess,time,sys
from urllib.request import urlopen,Request
root=Path(__file__).resolve().parents[1]
originals=root/'results/同图模型横测'
out=root/'results/协同拆图'
url='http://127.0.0.1:8188'
def main():
 for row in json.loads((originals/'batch.json').read_text()):
  n=str(row['id'])
  if sys.argv[1:] and n not in sys.argv[1:]:continue
  folder=out/n;folder.mkdir(exist_ok=True)
  manifest=folder/'result.json';meta=folder/'job.json'
  if manifest.exists():continue
  im=originals/n/'input.png'
  assert hashlib.sha256(im.read_bytes()).hexdigest()==row['sha256']
  start=time.monotonic()
  if meta.exists():job=json.loads(meta.read_text())
  else:
   ret=subprocess.check_output(['curl','-sS','--fail-with-body','-F','cooperate=guided','-F','layers=3','-F','speed=fast','-F','resolution=512','-F','seed=42','-F','image=@'+str(im),url+'/studio/jobs'])
   job=json.loads(ret)
   assert 'cooperation' in job
   job['start']=start
   meta.write_text(json.dumps(job,indent=2,ensure_ascii=False))
  print('submitted',n,job['id'],[(r['name'],r['box']) for r in job['cooperation']['objects']],flush=True)
  while True:
   time.sleep(1)
   record=json.load(urlopen(url+'/studio/jobs/'+job['id'],timeout=12))
   if record['state'] in ('done','interrupted','error'):break
  assert record['state']=='done',record.get('error','no result')
  req=Request(url+'/precision/api/clean',data=json.dumps(dict(job=job['id'],cooperation=True)).encode(),headers={'X-LayerLab':'local'})
  quality=json.load(urlopen(req,timeout=160))
  elapsed=round(time.monotonic()-job['start'],2)
  for i,layer in enumerate(record['images']):
   src='/precision/asset/'+quality['images'][i]['id'] if quality['applied'] else layer['url']
   (folder/f'layer{i}.png').write_bytes(urlopen(url+src).read())
  record.update(seconds=elapsed,quality=quality)
  manifest.write_text(json.dumps(record,ensure_ascii=False,indent=2))
  print('finished',n,elapsed,quality['message'],flush=True)
if __name__=='__main__':main()
