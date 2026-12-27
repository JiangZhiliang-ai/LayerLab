"""Run from LayerLab with PYTHONPATH=. .venv/bin/python tests/retouch_check.py"""
from workspace import *
from retouch import retouch
base=Image.open(SAMPLE).convert('RGBA')
src=store(base)
mask=Image.new('RGBA',base.size,(0,0,0,255))
brush=ImageDraw.Draw(mask)
brush.line([(665,700),(732,700),(768,718),(699,716)],(255,0,0,255),44)
brush.rectangle((727,664,770,702),(0,255,0,255))
result=retouch(dict(src=src,mask=store(mask)))
assert len({v['id'] for v in result['items']})==3
write=np.asarray(mask)[:,:,0]>0
for v in result['items']:
    current=np.array(Image.open(path(v['id'])))
    assert np.array_equal(current[~write],np.asarray(base)[~write])
    assert np.any(current[write]!=np.asarray(base)[write])
recover=Image.new('RGBA',base.size,(0,0,0,255))
a=np.array(recover);a[write,2]=255
restored=retouch(dict(src=v['id'],mask=store(Image.fromarray(a)),original=src,covered=result['covered']))
assert restored['items'][0]['id']==src
try:
    retouch(dict(src=src,mask=store(recover)))
    raise AssertionError('Empty mask accepted')
except ValueError:pass
print('PASS: three unique versions, exact protection and restore, empty mask rejected')
