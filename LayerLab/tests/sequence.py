from imaging import *
photo=Photo(Image.open(SAMPLE))
for i,(box,pts,dilation) in enumerate([([588,486,750,730],None,9),([350,492,460,678],None,7),([242,322,475,646],None,13),([716,546,1113,736],None,14)]):
 m,_=photo.predict(box,pts)
 layer,x,y,mat=photo.extract(m)
 print(x,y,layer.size,mat)
 preview=Image.new('RGB',layer.size,'#354152');preview.paste(layer,mask=layer.getchannel('A'));preview.save(RESULTS/f'seq{i}.png')
 a=Image.new('L',photo.rgb.size);a.paste(layer.getchannel('A'),(x,y))
 photo=Photo(fill(photo.original,a,dilation))
 photo.original.save(RESULTS/f'seqbg{i}.png')
