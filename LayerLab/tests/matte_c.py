from imaging import *
out=RESULTS/'Type1C'
pic=Photo(Image.open(out/'lemur.png'))
m,_=pic.predict([145,48,545,439])
ref=np.array(Image.open(out/'lemur_alpha.png'),float)
zone=(np.array(Image.open(out/'lemur_trimap.png').convert('L'))>0)&(np.array(Image.open(out/'lemur_trimap.png').convert('L'))<255)
for mode,label in [(True,'before'),('fine','after')]:
 obj,x,y,method=pic.extract(m,mode)
 im=Image.new('RGBA',pic.original.size)
 im.paste(obj,(x,y))
 im.save(out/('fur'+label+'.png'))
 a=np.array(im)[:,:,3]
 assert np.array_equal(np.array(im)[a==255],np.array(pic.original)[a==255])
 print(method,np.abs(a-ref)[zone].mean(),np.abs(a-ref).mean(),flush=True)
# Synthetic translucent rim with a known continuous alpha ramp.
y,x=np.indices((448,448))
d=np.hypot(y-224,x-224)
truth=np.clip((162-d)/32,0,1)
colors=np.array([218,143,61])*truth[:,:,None]+np.array([24,65,119])*(1-truth[:,:,None])
p=Photo(Image.fromarray(np.rint(colors).astype('uint8')))
for mode,tag in ((True,'before'),('fine','after')):
 obj,x,y,method=p.extract(d<146,mode)
 full=Image.new('RGBA',p.original.size)
 full.paste(obj,(x,y))
 full.save(out/('rim'+tag+'.png'))
 err=np.abs(np.asarray(full)[:,:,3]-255*truth)
 print('rim',tag,err[(truth>0)&(truth<1)].mean())
