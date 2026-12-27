from imaging import *
p=Photo(Image.open(SAMPLE))
a=Image.new("L",p.rgb.size)
for i,(box,pts) in enumerate([([588,486,750,730],None),([350,492,460,678],None),([242,322,475,646],[[318,390,1],[330,580,1],[410,610,0],[385,521,0]]),([730,546,1113,736],None)]):
 m,_=p.predict(box,pts)
 layer,x,y,mat=p.extract(m)
 layer.save(RESULTS/f'demo{i}.png')
 print(i,x,y,layer.size,mat)
 from PIL import ImageChops
 l=Image.new('L',a.size);l.paste(layer.getchannel('A'),(x,y));a=ImageChops.lighter(a,l)
 preview=Image.new('RGB',layer.size,'#354152');preview.paste(layer,mask=layer.getchannel('A'));preview.save(RESULTS/f'check{i}.png')
 if i==0: fill(p.original,a,17).save(RESULTS/'b17.png')
fill(p.original,a,15).save(RESULTS/'bgall.png')
