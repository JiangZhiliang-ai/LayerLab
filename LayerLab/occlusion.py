"""Continue visible straight boundaries on either side of a masked region.

Work in the original RGBA coordinates. Never infer a line from the generated
pixels. The optional shadow pass is kept separate from the strict mask.
"""
import numpy as np
from scipy import ndimage as ndi
from PIL import Image
from structure import find_edge, continue_edge


def _runs(mask):
    edges=np.flatnonzero(np.diff(np.r_[False,mask,False]))
    return list(zip(edges[::2],edges[1::2]))


def _bridge(src, hole, component):
    """Fit paired subpixel silhouette segments in bottom-facing coordinates."""
    h,w=hole.shape
    x=np.arange(w)
    y=h-1-np.argmax(component[::-1],axis=0)
    alpha=src[:,:,3]
    below=np.minimum(y+1,h-1)
    visible=component.any(axis=0) & (y<h-1) & ~hole[below,x]
    cut=component.any(axis=0) & hole[below,x]
    level=y+(alpha[y,x]-127.5)/np.maximum(1.,alpha[y,x].astype(float)-alpha[below,x])
    for start,stop in _runs(cut):
        span=stop-start
        if span<12 or span>min(520,.78*w):continue
        # Skip the two pixels nearest the cut to avoid foreground fringes.
        ends=[]
        for step,x0 in ((-1,start-3),(1,stop+2)):
            xx=x0+step*np.arange(int(np.clip(span*.48,16,48)))
            xx=xx[(xx>=0)&(xx<w)]
            if not len(xx):break
            xx=xx[np.logical_and.accumulate(visible[xx])]
            if len(xx)<10:break
            # Stop at a corner, where the silhouette changes direction.
            first=np.polyfit(xx[:10],level[xx[:10]],1)
            keep=np.abs(level[xx]-np.polyval(first,xx))<1.45
            xx=xx[np.logical_and.accumulate(keep)]
            if len(xx)<10:break
            slope,offset=np.polyfit(xx,level[xx],1)
            if np.std(level[xx]-slope*xx)>.64 or abs(slope)>.85:break
            ends.append((xx,slope,offset))
        if len(ends)!=2:continue
        (left,m1,b1),(right,m2,b2)=ends
        slope=(m2*(stop-.5)+b2-m1*(start-.5)-b1)/span
        if max(abs(slope-m1),abs(slope-m2))>.105:continue
        intercept=(m1-slope)*(start-.5)+b1
        mid=x[start:stop]
        row=np.rint(mid*slope+intercept).astype(int)
        if not np.all((row>=10)&(row<h-4)):continue
        if hole[row,mid].mean()<.85:continue
        yield start,stop,slope,intercept,left,right,level


def _profile(src,hole,x,level,depth):
    # Sample rows relative to each observed edge, not relative to the canvas.
    d=np.arange(-depth,5)
    coords=[level[x]+d[:,None],np.broadcast_to(x,(len(d),len(x)))]
    data=np.stack([ndi.map_coordinates(channel,coords,order=1,mode='nearest',
                    output=float) for channel in src.transpose(2,0,1)],-1)
    valid=~ndi.map_coordinates(hole,coords,order=0,mode='nearest')
    usable=valid.all(0)&(data[:-6,:,3].min(0)>215)&(data[-1,:,3]<76)
    if usable.sum()<6:return
    p=np.median(data[:,usable],axis=1)
    rgb=p[:depth-1,:3]
    # A visible rim must have an inner boundary, not just fading alpha.
    g=ndi.gaussian_filter1d(rgb.mean(1),.85,order=1)
    i=int(np.argmax(np.abs(g[depth//2:depth-3])))+depth//2
    power=abs(g[i])
    flat=np.std(rgb[:max(3,i-2)],axis=0).max()
    return p,power,flat


def _restore(src,hole,base,extended,model):
    start,stop,slope,intercept,left,right,level=model
    span=stop-start
    depth=int(np.clip(span*.74,14,80))
    profiles=[_profile(src,hole,x,level,depth) for x in (left,right)]
    if any(p is None for p in profiles):return False
    best=int(profiles[1][1]>profiles[0][1])
    template,strength,flat=profiles[best]
    opposite,weak,_=profiles[1-best]
    # The optional side recovery requires a clean flat interior followed by
    # a clear rim on one side and a washed-out rim on the other.
    wash=(strength>6 and flat<6 and weak<.52*strength and
          np.max(abs(template[:5,:3].mean(0)-opposite[:5,:3].mean(0)))<30)
    if not wash:
        if max(p[2] for p in profiles)>14:return False
        if abs(profiles[0][0][:5,:3]-profiles[1][0][:5,:3]).mean()>40:return False
    extension=min(int(span*.33),32,len((left,right)[1-best])-1) if wash else 0
    xs=np.arange(start-(extension if best else 0),stop+(0 if best else extension))
    ys=np.arange(max(0,int((slope*xs+intercept).min())-depth),
                 min(hole.shape[0],int((slope*xs+intercept).max())+6))
    y,x=np.meshgrid(ys,xs,indexing='ij')
    delta=y-(slope*x+intercept)
    idx=np.clip(delta+depth,0,depth+4)
    def sample(p):
        return np.stack([np.interp(idx,np.arange(len(v)),v) for v in p.T],-1)
    p,q=[sample(v[0]) for v in profiles]
    t=np.clip((x-start+.5)/span,0,1)[:,:,None]
    target=p*(1-t)+q*t
    if wash:
        # The transparent side may contain a dark RGB matte. Extend the
        # last wood/trim color instead of dragging that matte into the rim.
        clean=template.copy()
        clean[depth:,:3]=clean[depth-1,:3]
        target[:,:,:3]=sample(clean)[:,:,:3]
    initial=base[y,x].astype(float)
    # Mask a narrow band on flat edges. On a washed-out rim extend inward
    # only on smooth material, fading before the interior artwork.
    width=depth if wash else min(depth,16)
    weight=np.clip((delta+width)/(.38*width),0,1)*np.clip((4-delta)/2,0,1)
    if wash:
        diff=np.max(np.abs(initial[:,:,:3]-target[:,:,:3]),axis=2)
        keep=np.clip((80-diff)/18,0,1)
        keep=ndi.grey_closing(keep,size=(3,5))
        weight*=np.where(delta<-depth*.32,keep,1.)
    strict=hole[y,x] & (weight>0)
    if not strict.any():return False
    def blend(factor):
        return np.rint(initial+(target-initial)*factor[:,:,None]).clip(0,255).astype('uint8')
    taper=np.clip(np.minimum(x-start+1,stop-x)/max(3,span*.07),0,1)
    if wash:
        # Feather into an unmodified shadow in the mask-only version.
        edge=ndi.distance_transform_edt(hole[y,x])
        strict_weight=weight*np.clip(edge/6,0,1)
    else:
        strict_weight=weight*taper
    corrected=blend(strict_weight)
    base[y[strict],x[strict]]=corrected[strict]
    extended[y[strict],x[strict]]=corrected[strict]
    if extension:
        distance=np.maximum(start-x,x-stop+1)
        distance=np.maximum(distance,ndi.distance_transform_edt(~hole[y,x]))
        fade=np.clip((extension-distance+1)/max(3,.25*extension),0,1)
        # Keep the original silhouette outside the mask. Touch only nearby
        # opaque, low-contrast pixels, never a transparent gap or a new object.
        side=(x<start+span*.25) if best else (x>=stop-span*.25)
        extra=(~hole[y,x]) & side & (initial[:,:,3]>205) & (delta<-1)
        mix=weight*fade*extra*np.clip((75-diff)/15,0,1)*np.clip((diff-3)/8,0,1)
        join=np.clip((stop-x if best else x-start+1)/5,0,1)
        extended[y[strict],x[strict]]=blend(weight*join)[strict]
        replacement=blend(mix)
        extended[y[extra],x[extra],:3]=replacement[extra,:3]
    return True


def recover(source,filled,mask):
    """Return (strict, optional extended, kind), or (filled, None, None)."""
    src=np.asarray(source)
    if not mask.any():return filled,None,None
    if np.all(src[:,:,3]>245):
        excluded=Image.fromarray(mask).convert('L')
        guide=find_edge(source,excluded)
        if guide:
            try:
                guided=continue_edge(source,filled,excluded,guide)
                if guided is not filled:
                    return guided,None,'line'
            except ValueError:
                pass
        return filled,None,None
    labels,count=ndi.label((src[:,:,3]>=128)&~mask)
    sizes=np.bincount(labels.ravel())
    touched=np.unique(labels[ndi.maximum_filter(mask,size=3)&~mask])
    for k in sorted(touched[touched>0],key=lambda i:-sizes[i])[:6]:
        if sizes[k]<200:continue
        region=labels==k
        for axis in (0,1):
            for sign in (1,-1):
                def orient(a):
                    return (a.swapaxes(0,1) if axis else a)[::sign]
                img,hole,component=map(orient,(src,mask,region))
                for model in _bridge(img,hole,component):
                    regular=np.array(filled)
                    extended=regular.copy()
                    if _restore(img,hole,orient(regular),orient(extended),model):
                        extra=None if np.array_equal(extended,regular) else Image.fromarray(extended)
                        return Image.fromarray(regular),extra,'rim'
    return filled,None,None
