from imaging import *
from structure import find_edge
out=RESULTS/'Type1E'
orig=Image.open(SAMPLE).convert('RGBA')
for name,rect in [('desk',(552,728,755,782)),('shelf',(150,538,249,657))]:
 l,t,r,b=rect
 box=l-48,t-38,r+49,b+39
 orig.crop(box).save(out/(name+'ref.png'))
 mask=Image.new('L',orig.size)
 ImageDraw.Draw(mask).rectangle(rect,255)
 test=orig.copy();test.paste((30,30,30,255),mask=mask)
 hole=mask.filter(ImageFilter.MaxFilter(13))
 g=find_edge(test,hole)
 print(name,g,flush=True)
 if g:
  vt=Image.Transpose.TRANSPOSE
  assert np.allclose(np.array(g)[:,::-1],find_edge(test.transpose(vt),hole.transpose(vt)))
 for mode in ['multi','structure']:
  d={}
  im=fill(test,mask,6,engine=mode,texture=True,report=d)
  im.crop(box).save(out/(name+mode+'.png'))
  a=np.array(orig.convert('L'),float);v=np.array(im.convert('L'),float)
  print(name,mode,d,np.abs(a-v)[np.array(mask)>0].mean(),flush=True)
  if mode=='multi':before=np.array(im)
  else:
   assert np.array_equal(before[np.array(hole)==0],np.array(im)[np.array(hole)==0])
   if not g:assert np.array_equal(before,np.array(im))
