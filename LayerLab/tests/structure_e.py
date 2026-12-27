from imaging import *
from structure import continue_edge
old=RESULTS/'Type1D'
out=RESULTS/'Type1E'
for key,points in [('sand',[(16,38),(145,58),(250,95),(360,139),(476,171)]),('shore',[(7,136),(80,150),(163,185),(268,228),(326,240)]),('room',[(52,245),(298,269)])]:
    ref=Image.open(old/(key+'ref.png')).convert('RGBA')
    before=Image.open(old/(key+'multi.png')).convert('RGBA')
    if key=='room':
        mask=Image.open(out/'roommask.png').crop((502,395,840,790)).point(lambda a:255 if a>16 else 0).filter(ImageFilter.MaxFilter(25))
    else:
        mask=Image.new('L',ref.size)
        ImageDraw.Draw(mask).rectangle((18,18,ref.width-19,ref.height-19),255)
    test=ref.copy();test.paste((30,30,30,255),mask=mask)
    result=continue_edge(test,before,mask,points)
    assert np.array_equal(np.array(result)[np.array(mask)==0],np.array(before)[np.array(mask)==0])
    assert np.array_equal(np.array(result),np.array(continue_edge(ref,before,mask,points[::-1])))
    result.save(out/(key+'guided.png'))
    if key!='room':
        for im in [before,result]:
            delta=np.abs(np.array(im,float)[:,:,:3]-np.array(ref,float)[:,:,:3])
            print(key,delta[24:-24,24:-24].mean())
