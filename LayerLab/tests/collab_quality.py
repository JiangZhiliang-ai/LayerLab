"""Replay the earlier model's known duplicate and a visually similar clean plate."""
from collaboration import *
from workspace import RESULTS
base=RESULTS/'同图模型横测'
out=RESULTS/'协同拆图'
for n in ('3','5'):
 f=base/n
 previous=json.loads((f/'fast.json').read_text())
 job=previous['id']
 previous['cooperation']=plan(job,3,False)
 raw=[f/f'fast{i}.png' for i in range(3)]
 result=check_stack(previous,raw)
 print(n,result)
 (out/f'背景复核{n}.json').write_text(json.dumps(result,indent=2,ensure_ascii=False))
 if n=='3':
  assert not result['applied'] and not result['review']
 else:
  assert result['applied']
  images=result['images']
  for file,item in zip(raw[:2],images[:2]):
   assert np.array_equal(np.array(Image.open(file)),np.array(Image.open(path(item['id']))))
  (out/'旧版画框修复.png').write_bytes(path(images[-1]['id']).read_bytes())
  mask=np.array(Image.open(f/'rear.png'))[:,:,3]>=128
  truth=np.array(Image.open(f/'base.png'))[:,:,:3].astype('float32')
  for file in [raw[-1],out/'旧版画框修复.png']:
   print(file.name,abs(truth-np.array(Image.open(file))[:,:,:3])[mask].mean())
