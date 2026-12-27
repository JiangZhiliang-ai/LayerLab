"""Material variation from a measured swatch of the very same cutout.

This mode proposes a plausible continuation, not a recovery of hidden marks.
The visible colour samples, original alpha and position remain unchanged.
"""
import numpy as np
from scipy import ndimage as ndi


def _crop(active, pad):
    y,x=np.nonzero(active)
    return np.s_[max(0,int(y.min())-pad):int(y.max())+pad+1,
                 max(0,int(x.min())-pad):int(x.max())+pad+1]


def suggest(source, target, base=None):
    """Find nearby dense, coloured texture; do not propose isolated edges or marks."""
    if target.sum()<480:
        return
    # An enclosed patch is constrained by original material on all sides.
    # Prefer phase-matched repairs there. Reserve open-ended synthesis for
    # broad missing spans, while still allowing explicit manual samples.
    if base is not None and (target & ~ndi.binary_fill_holes(source[:,:,3]>0)).sum()<160:
        return None
    window=_crop(target,80)
    region=target[window]
    raw=source[window]
    h,w=region.shape
    if h*w>360000 or min(h,w)<26:
        return
    opaque=(raw[:,:,3]>=247)&~region
    solid=ndi.minimum_filter(opaque,5,mode='constant')
    if solid.sum()<440:
        return
    rgb=raw[:,:,:3].astype(np.float32)
    near=ndi.distance_transform_edt(~opaque,return_distances=False,return_indices=True)
    rgb[~opaque]=rgb[near[0][~opaque],near[1][~opaque]]
    smooth=ndi.gaussian_filter(rgb,(1.65,1.65,0))
    texture=rgb-smooth
    color=np.ptp(texture,axis=2)
    detail=np.std(np.stack([texture[:,:,0],texture[:,:,1],texture[:,:,2],-texture.mean(2)]),axis=0)
    dy,dx=np.gradient(ndi.gaussian_filter(rgb.mean(2),.8))
    dist=ndi.distance_transform_edt(~region)
    best=None
    # Prefer a large continuous sample to a handful of outliers.
    for n in [21,29,37,47,61]:
        if n>min(w,h):break
        safe=ndi.minimum_filter(solid,n,mode='constant')
        use=safe & (dist<n*1.32)
        if not use.any():continue
        def total(a):
            return ndi.uniform_filter(a.astype('f'),n)
        aa,bb,ab=total(dx*dx),total(dy*dy),total(dx*dy)
        weak=.5*(aa+bb-np.hypot(aa-bb,2*ab))
        density=total((detail>10)&(color>10))
        variation=total(np.minimum(80,color))
        response=(density*variation*np.minimum(1.,np.sqrt(weak.clip(0))/7.)*
                  ((n/26.)**.75)*np.exp(-.55*dist/n))
        confidence=np.where(use & (density>.235) & (variation>9),response,0)
        y,x=np.unravel_index(confidence.argmax(),confidence.shape)
        score=float(confidence[y,x])
        if score>3.4 and (best is None or score>best[0]):
            l=window[1].start+int(x)-n//2
            t=window[0].start+int(y)-n//2
            best=score,[l,t,l+n,t+n]
    if not best:
        return None
    l,t,r,b=best[1]
    patch=source[t:b,l:r,:3].astype('f').mean(2)
    residual=patch-ndi.gaussian_filter(patch,1.7)
    # Large blocks of colour with hard outlines (a logo or metal component)
    # are not a continuous print. Leave manual sampling available.
    if residual.std()<.58*patch.std():
        return None
    if base is not None:
        # A new print is only a useful option when the old fill has lost
        # both fine and overall contrast. A detailed fill may contain real
        # structure. Do not encourage replacing it with decorative motifs.
        inside=ndi.minimum_filter(region,9,mode='constant')
        if inside.sum()<160:
            return None
        old=base[window][:,:,:3].astype('f').mean(2)
        weight=ndi.gaussian_filter(region.astype('f'),1.7)
        light=ndi.gaussian_filter(old*region,1.7)/np.maximum(.001,weight)
        fine=(old-light)[inside]
        if fine.std()>=.45*residual.std() or old[inside].std()>=.60*patch.std():
            return None
    return best[1]


def _seam(cost):
    """Minimum cost seam through an overlap, with one-pixel diagonal steps."""
    sums=cost.copy()
    path=np.zeros_like(cost,dtype=np.int16)
    for row in range(1,len(sums)):
        p=np.pad(sums[row-1],1,constant_values=np.inf)
        choices=np.stack([p[:-2],p[1:-1],p[2:]])
        path[row]=choices.argmin(0).astype(np.int16)-1
        sums[row]+=choices.min(0)
    seam=np.empty(len(cost),int)
    seam[-1]=sums[-1].argmin()
    for row in range(len(cost)-1,0,-1):
        seam[row-1]=seam[row]+path[row,seam[row]]
    return np.arange(cost.shape[1])[None,:] >= seam[:,None]


def _quilt(swatch, height, width):
    """Match overlaps, then cut a seam instead of averaging printed motifs."""
    n=min(27,max(8,int(.49*min(swatch.shape[:2]))))
    overlap=max(3,n//3)
    step=n-overlap
    rng=np.random.default_rng(417)
    # Subsample large swatches uniformly. Keep enough choices for the seam.
    tiles=np.lib.stride_tricks.sliding_window_view(swatch,(n,n),axis=(0,1)).transpose(0,1,3,4,2)
    py,px=np.indices(tiles.shape[:2])
    py,px=py.ravel(),px.ravel()
    if len(px)>360:
        ii=rng.choice(len(px),360,replace=False)
        py,px=py[ii],px[ii]
    choices=tiles[py,px]
    used=np.zeros(len(choices),'f')
    out=np.zeros((height+n,width+n,3),np.float32)
    for y in range(0,height,step):
        for x in range(0,width,step):
            dst=out[y:y+n,x:x+n]
            score=np.zeros(len(choices),'f')
            if y:
                score+=np.mean((choices[:,:overlap]-dst[:overlap])**2,axis=(1,2,3))
            if x:
                score+=np.mean((choices[:,:,:overlap]-dst[:,:overlap])**2,axis=(1,2,3))
            score+=used*max(1.,score.mean()*.16)
            good=np.flatnonzero(score<=score.min()*1.085+.1)
            j=int(rng.choice(good))
            tile=choices[j]
            used*=.92
            used+=np.exp(-((py-py[j])**2+(px-px[j])**2)/(.072*n*n))
            cost=np.sum((dst-tile)**2,axis=2)
            take=np.ones((n,n),bool)
            if y:take[:overlap]=_seam(cost[:overlap].T).T
            if x:take[:,:overlap]&=_seam(cost[:,:overlap])
            dst[take]=tile[take]
    return out[:height,:width]


def _protection(source, box, region):
    """Ease out at a second surface: a cuff, wall border, or a separate part."""
    l,t,r,b=box
    size=min(r-l,b-t)
    sigma=min(3.4,max(1.4,size*.055))
    solid=source[:,:,3]>=238
    if not solid[region].any():
        return 1.
    # Only compare colour variation on measured neighbours. Hidden RGB in a
    # PNG must not be allowed to affect texture recognition.
    def blur(a):
        return ndi.gaussian_filter(a,sigma)
    lum=source[:,:,:3].astype('f').mean(2)
    scale=np.maximum(blur(solid.astype('f')),.0001)
    avg=blur(lum*solid)/scale
    intensity=np.sqrt(np.clip(blur((lum-avg)**2*solid)/scale,0,None))
    threshold=max(3.,np.percentile(intensity[t:b,l:r],35)*.66)
    # Keep the result near an exposed edge of the fabric. Suppress a motif
    # around other parts of the outline whose detail is much smoother.
    valid=solid[region]
    different=(intensity[region]<threshold) & valid
    if not different.any():return 1.
    d=ndi.distance_transform_edt(~different)
    radius=min(24.,size*.34)
    return np.clip((d-radius*.39)/(radius*.68),0.,1.).astype('f')


def sample(source, base, box, *, strength=1.):
    """Apply RGB only behind the existing matte; completely preserve opaque pixels."""
    if source.shape!=base.shape:
        raise ValueError('取样图层与补全图层未对齐。')
    if type(strength) not in (int,float) or not 0.<=strength<=1.:
        raise ValueError('花纹强度应在 0% 到 100% 之间。')
    h,w=source.shape[:2]
    if not isinstance(box,(list,tuple)) or len(box)!=4 or any(type(v)!=int for v in box):
        raise ValueError('请从可见部分框选一块连续花纹。')
    l,t,r,b=box
    if min(l,t)<0 or r>w or b>h or min(r-l,b-t)<12 or max(r-l,b-t)>240:
        raise ValueError('请框选边长为 12 到 240 像素的可见花纹。')
    swatch=source[t:b,l:r]
    if (swatch[:,:,3]<238).any():
        raise ValueError('选区包含透明区域，请缩小取样框，避开物件边缘。')
    available=(base[:,:,3]>0)&(source[:,:,3]==0)
    if available.sum()<64:
        raise ValueError('可补的区域太小。')
    valid=source[:,:,3]>200
    # Keep the work bounded even for a sparse, full-canvas mask.
    region=_crop(available,18)
    active=available[region]
    target=base[region]
    height,width=active.shape
    step=max(5,min(18,int(.31*min(r-l,b-t))))
    if height*width>260000 or height*width>1500*step*step:
        raise ValueError('花纹取样的修补范围过大，请缩小选区。')
    fabric=swatch[:,:,:3].astype('f')
    if np.std(fabric-ndi.gaussian_filter(fabric,(2,2,0)))<2.2:
        raise ValueError('取样太平滑，请框选有花纹的区域。')
    weave=_quilt(fabric,height,width)
    weight=active.astype('f')
    brightness=target[:,:,:3].mean(2)
    # Retain broad shading but avoid transferring a foreground colour cast.
    blurred=ndi.gaussian_filter(brightness*weight,4.)/np.maximum(.001,ndi.gaussian_filter(weight,4.))
    reference=max(15.,float(np.median(blurred[active])))
    ratio=np.clip((blurred+22.)/(reference+22.),.64,1.29)
    weave*=np.clip(.72+.12*reference/max(15.,fabric.mean()),.69,.89)*ratio[:,:,None]
    soft=np.clip(ndi.distance_transform_edt(~valid[region])/3.,.2,1.)
    soft*=_protection(source,box,region)
    mix=(np.clip(strength,0.,1.)*soft)[active,None]
    final=base.copy()
    old=target[:,:,:3][active].astype('f')
    updated=old+mix*(weave[active]-old)
    final[region][:,:,:3][active]=np.clip(np.rint(updated),0,255).astype('uint8')
    return final
