from workspace import *
out=RESULTS/'Type1D'
src=document(Image.open(SAMPLE),'房间')['source']
layer=segment(src,box=[588,486,750,730])
bounds=(502,395,840,790)
for label,engine in [('ref',None),('old','lama'),('multi','multi')]:
    key=repair(src,layer,12,texture=True,engine=engine) if engine else src
    Image.open(path(key)).crop(bounds).save(out/('room'+label+'.png'))
