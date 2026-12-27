"""Non-destructive local light adaptation and ground-plane projection for cutouts."""
from workspace import path, store
from imaging import Image, ImageFilter, np, math, ndi

def lighting(src,layer,amount=65,opacity=55,direction='auto'):
    mix=np.clip(float(amount),0,100)/100
    strength=np.clip(float(opacity),0,100)/100
    if not (np.isfinite(mix) and np.isfinite(strength)):raise ValueError('参数无效')
    im=Image.open(path(layer['id'])).convert('RGBA')
    bg=Image.open(path(src)).convert('RGB')
    w,h=im.size
    x,y=int(layer['x']),int(layer['y'])
    W,H=bg.size
    if x>=W or y>=H or x+w<=0 or y+h<=0: raise ValueError('请把素材移回画布')
    # Estimate the dominant source from the centroid of bright areas in the scene.
    small=np.asarray(bg.resize((120,96)),dtype=np.float32)/255
    lum=small@np.array([.213,.715,.072])
    weights=np.maximum(lum-np.quantile(lum,.88),0)**2
    sy,sx=np.indices(lum.shape)
    if weights.sum()>1e-6:
        sunx=float(((sx+.5)*weights).sum()/weights.sum()/120)
        suny=float(((sy+.5)*weights).sum()/weights.sum()/96)
    else:sunx,suny=.25,.2
    dx=((x+w*.5)/W-sunx)
    dy=(y+h)/H-suny
    horizontal=float(np.clip(dx*2.5,-1,1))
    if direction in ('left','right'):horizontal=-.85 if direction=='left' else .85
    elif direction!='auto':raise ValueError('请选择投影方向')
    # Sample near the landing point, preserving the subject's intrinsic colours.
    cx,cy=np.clip(x+w//2,0,W-1),np.clip(y+h-1,0,H-1)
    patch=bg.crop((max(0,cx-w),max(0,cy-h//3),min(W,cx+w+1),min(H,cy+h//4+1)))
    env=np.asarray(patch.resize((48,24)),np.float32).mean((0,1))/255
    sky=small[weights>0].mean(axis=0) if np.any(weights>0) else small.mean((0,1))
    ambient=.65*env+.35*sky
    chroma=np.clip((ambient+.08)/(ambient.mean()+.08),.78,1.22)
    pixels=np.array(im)
    a=pixels[:,:,3]
    if not np.any(a>32):raise ValueError('素材内容为空')
    if mix:
        fg=pixels[:,:,:3].astype('float32')/255
        u=np.linspace(-1,1,w,dtype='float32')[None,:,None]
        v=np.linspace(0,1,h,dtype='float32')[:,None,None]
        # Broad exposure shift, directional rolloff and subtle ambient bounce.
        gain=1+mix*(np.clip((env.mean()-.5)*.51,-.23,.21)-.19*horizontal*u-.05*v)
        value=fg*gain*(1+mix*(chroma-1))
        value+=mix*(.05+.055*v)*env*(1-fg)
        # Soft knee protects highlights on glossy objects.
        over=np.maximum(value-.85,0)
        value=np.minimum(value,.85)+.15*(1-np.exp(-over/.15)) * mix + over*(1-mix)
        pixels[:,:,:3]=np.rint(np.clip(value,0,1)*255).astype('uint8')
    result={'id':store(Image.fromarray(pixels)),'direction':direction,'amount':int(amount),'opacity':int(opacity),
            'vector':round(horizontal,3)}
    if strength<=0:return result
    # Scale intermediate shadow work independently of original foreground resolution.
    ratio=min(1.,1400/max(w,h))
    iw,ih=max(1,round(w*ratio)),max(1,round(h*ratio))
    alpha=np.array(im.getchannel('A').resize((iw,ih)))
    use=alpha>64
    if not use.any():use=alpha>32
    if not use.any():raise ValueError('素材过细，无法推断落点')
    bottom=ih-1-np.argmax(use[::-1],axis=0)
    end=int(np.quantile(bottom[use.any(axis=0)],.99))
    contact=use.any(axis=0)&(bottom>=end-max(2,ih*.085))
    foot=np.flatnonzero(contact)
    center=float(np.median(foot))
    span=max(float(np.ptp(foot)),iw*.18)
    spread=max(2.,min(iw,ih)*.055)
    # Cast in the direction away from the estimated source. The alpha shape
    # is compressed in depth, then blurred more as distance increases.
    run=float(horizontal*ih*.93)
    drop=ih*float(np.clip(.14+dy*.44,.08,.50))
    pad=math.ceil(spread*4)
    ox=math.floor(min(0,run)-pad); oy=end-pad
    sw=math.ceil(iw+abs(run)+2*pad+2); sh=math.ceil(drop+pad*2+2)
    shear=run/max(.1,drop)
    scale=ih/max(.1,drop)
    origin=end-oy
    matrix=(1,-shear,ox+origin*shear,0,-scale,end+origin*scale)
    silhouette=Image.fromarray(alpha).transform((sw,sh),Image.Transform.AFFINE,matrix,Image.Resampling.BILINEAR)
    near=np.asarray(silhouette.filter(ImageFilter.GaussianBlur(max(1,spread*.28))),dtype='float32')/255
    far=np.asarray(silhouette.filter(ImageFilter.GaussianBlur(spread*1.65)),dtype='float32')/255
    yy,xx=np.ogrid[:sh,:sw]
    z=np.clip((yy-origin)/drop,0,1)
    cast=(near*(1-z)+far*z)*(.78-.44*z)
    # Contact patch follows the actual lower contour, avoiding a flat black oval.
    base=np.zeros((sh,sw),'float32')
    base[bottom[foot]-oy,foot-ox]=1
    soft=max(1,round(min(iw,ih)*.025))
    base=ndi.maximum_filter(base,size=(soft*2+1,soft*2+1))
    close=ndi.gaussian_filter(base,sigma=(soft*.72,soft*1.4))
    halo=np.exp(-.5*(((xx+ox-center)/(span*.43))**2+((yy-origin)/(soft*2.2))**2))
    density=(1-(1-cast)*(1-close*.89)*(1-halo*.54))*strength
    buf=np.empty((sh,sw,4),dtype='uint8')
    buf[:,:,:3]=np.rint(np.clip([16,20,32]+(1-chroma)*53,0,70))
    buf[:,:,3]=np.rint(255*density).astype('uint8')
    shadow=Image.fromarray(buf)
    crop=shadow.getbbox()
    if crop:
        if shadow.width*shadow.height/ratio**2>24000000:raise ValueError("投影过大，请缩小素材或降低投影浓度至零")
        shadow=shadow.crop(crop)
        if ratio!=1:shadow=shadow.resize((round(shadow.width/ratio),round(shadow.height/ratio)),Image.Resampling.BICUBIC)
        result['shadow']=dict(id=store(shadow),dx=round((ox+crop[0])/ratio),dy=round((oy+crop[1])/ratio))
    return result

def flatten_effects(doc):
    layers=[]
    for index,layer in enumerate(doc['layers']):
        fx=layer.get('fx') if index else None
        if fx:
            s=fx.get('shadow')
            if s:
                layers.append(dict(id=s['id'],x=layer['x']+s['dx'],y=layer['y']+s['dy'],
                                   name=str(layer['name'])[:75]+' · 投影',hidden=layer.get('hidden',False)))
            layer=dict(layer,id=fx['id'])
        layers.append(layer)
    return dict(doc,layers=layers)
