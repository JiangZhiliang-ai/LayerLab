from imaging import *
p=Photo(Image.open(SAMPLE))
boxes=[[588,486,750,730],[350,492,460,678],[242,322,475,646],[730,546,1113,736]]
for i,box in enumerate(boxes):
 t=time.time()
 m,_=p.predict(box)
 layer,x,y,mat=p.extract(m)
 print(i,time.time()-t,layer.size,x,y,mat,flush=True)
 layer.save(RESULTS/f'test{i}.png')
 if i==0:
    a=Image.new('L',p.rgb.size);a.paste(layer.getchannel('A'),(x,y))
    fill(p.original,a).save(RESULTS/'test_bg.png')
