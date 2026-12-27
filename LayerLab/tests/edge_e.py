from imaging import *
from structure import continue_edge,find_edge
old=RESULTS/'Type1D'
out=RESULTS/'Type1E'
for key,prefix,rect in [('sea','793f',(530,310,989,549)),('forest','7118',(650,400,1049,849)),('sand','793f',(219,454,658,693)),('shore','793f',(403,386,688,600)),('tree','7118',(377,1130,838,1470)),('room',None,None)]:
 ref=Image.open(next((BASE.parent/'app/data/input/studio').glob(prefix+'*.png')) if prefix else SAMPLE).convert('RGBA')
 if key=='room':
    mask=Image.open(out/'roommask.png').point(lambda a:255 if a>16 else 0).filter(ImageFilter.MaxFilter(25))
    bounds=(502,395,840,790)
 else:
    l,t,r,b=rect
    mask=Image.new('L',ref.size)
    ImageDraw.Draw(mask).rectangle((l-6,t-6,r+6,b+6),255)
    bounds=(l-24,t-24,r+25,b+25)
 src=ref.copy();src.paste((30,30,30,255),mask=mask)
 before=ref.copy();before.paste(Image.open(old/(key+'multi.png')),bounds)
 g=find_edge(src,mask)
 print(key,g)
 after=continue_edge(src,before,mask,g) if g else before
 assert np.array_equal(np.array(before)[np.array(mask)==0],np.array(after)[np.array(mask)==0])
 after.crop(bounds).save(out/(key+'auto.png'))
