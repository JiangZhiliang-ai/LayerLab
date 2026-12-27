"""Local, phase-checked texture transport for gaps in a repeated surface.

Only the observed part of the source is sampled. The old estimate remains
available when a surface has no reliable repeat or the local evidence disagrees.
"""
import numpy as np
from scipy import ndimage as ndi
from scipy.signal import fftconvolve


def _window(region, radius):
    y,x = np.nonzero(region)
    if not len(x):
        return None
    return np.s_[max(0,y.min()-radius):y.max()+radius+1, max(0,x.min()-radius):x.max()+radius+1]


def _peaks(gray, measured, hole):
    """Symmetric normalized autocorrelation, conditioning on actual support."""
    h,w = gray.shape
    # Use the band with most of the chromatic and illumination drift removed.
    support = ndi.minimum_filter(measured,5,mode='constant')
    gray = gray.astype('f')
    if support.sum()<420:
        return []
    local = ndi.gaussian_filter(gray*measured,3.6)/np.maximum(ndi.gaussian_filter(measured.astype('f'),3.6),.01)
    fine = ndi.gaussian_filter(gray,.58)-local
    if np.percentile(abs(fine[support]),80)<3:
        return []
    # Prefer nearby texture to similar but unrelated material in another object.
    dist=ndi.distance_transform_edt(~hole)
    taper = np.clip(1.-dist/(max(65,min(w,h)*.52)),.04,1.).astype('f')
    supported = support.astype('f') * taper
    band = np.clip(fine,-46,46)
    def corr(a,b):
        return fftconvolve(a,b[::-1,::-1],mode='full')
    overlap = corr(supported,supported)
    energy = corr(band**2*supported,supported)
    both = corr(band*supported,band*supported)
    score = both / np.sqrt(np.maximum(1,energy*energy[::-1,::-1]))
    yy,xx = np.ogrid[1-h:h,1-w:w]
    mag2 = yy*yy+xx*xx
    possible = ((overlap>max(.073*np.sum(supported**2),120)) &
                (score>.34) & (score==ndi.maximum_filter(score,5)) &
                (mag2>=20) & (mag2<(.76*max(h,w))**2) &
                ((yy>0)|((yy==0)&(xx>0))))
    py,px = np.where(possible)
    if not len(py):
        return []
    if len(py)>160:
        # Cap regular plateaus while preserving deterministic tie breaking.
        keep=np.argsort(-score[py,px],kind="stable")[:160]
        py,px=py[keep],px[keep]
    # Fit the correlation peak to a subpixel lag using its adjacent samples.
    def delta(l,c,r):
        return np.clip((l-r)/np.minimum(-.00001,2*(l+r-2*c)),-.5,.5)
    peaks = []
    for y,x in zip(py,px):
        center = score[y,x]
        dy = y-h+1+delta(score[y-1,x],center,score[y+1,x])
        dx = x-w+1+delta(score[y,x-1],center,score[y,x+1])
        q = float(center*np.clip(overlap[y,x]/650.,.65,1.))
        peaks.append((q,float(dy),float(dx)))
    return sorted(peaks,reverse=True)[:20]


def _get(rgb, y, x, order=1):
    return np.stack([ndi.map_coordinates(rgb[:,:,i],(y,x),order=order,
                                         mode='constant',prefilter=False) for i in range(3)],axis=1)


def _predict(rgb, measured, hole, current):
    # All fields, including the autocorrelation window and the evaluation
    # strip, exclude protected pixels and the complete unknown interior.
    h,w=hole.shape
    valid=ndi.minimum_filter(measured,3,mode='constant')
    gray=rgb.mean(axis=2)
    vectors=_peaks(gray,measured,hole)
    if not vectors:
        return None
    y,x=np.nonzero(hole)
    ring=ndi.maximum_filter(hole,41)&valid
    vy,vx=np.nonzero(ring)
    if len(vy)<90:
        return None
    if len(vy)>12000:
        take=np.linspace(0,len(vy)-1,12000,dtype=int)
        vy,vx=vy[take],vx[take]
    high=gray-ndi.gaussian_filter(gray,2.1)
    anchors=rgb[vy,vx]
    candidates=[]
    for score,dy,dx in vectors:
        for sign in (1,-1):
            ay,ax=sign*dy,sign*dx
            iy,ix=vy+ay,vx+ax
            ok=ndi.map_coordinates(valid,(iy,ix),order=0,mode='constant')
            if ok.sum()<max(75,len(vy)*.06):
                continue
            # Use only offsets that actually cross the loss, not tangential
            # shifts along a long edge of an object or stroke.
            iy2,ix2=y+ay,x+ax
            possible=ndi.map_coordinates(valid,(iy2,ix2),order=0,mode='constant')
            if possible.sum()<max(20,len(y)*.035):
                continue
            predicted=_get(rgb,iy[ok],ix[ok])
            target=anchors[ok]
            f=high[vy[ok],vx[ok]]
            g=ndi.map_coordinates(high,(iy[ok],ix[ok]),order=1,mode='constant')
            norm=np.sqrt(np.mean(f*f)*np.mean(g*g))
            agreement=float(np.mean(f*g)/max(1.,norm))
            if norm<5 or agreement<.36:
                continue
            delta=target-predicted
            bias=np.median(delta,axis=0)
            error=np.abs(delta-bias).mean(axis=1)
            typical=float(np.percentile(error,70))
            contrast=float(np.mean(np.std(target,axis=0)))
            if np.max(abs(bias))>28 or typical>max(8.,min(39.,.91*contrast)):
                continue
            strength=(score**2*agreement**2)*min(1.,len(predicted)/550.)/(1.+typical/18.)
            candidates.append((strength,ay,ax,possible,bias,agreement))
    if len(candidates)<2:
        return None
    candidates.sort(key=lambda a:-a[0])
    best=candidates[0]
    if best[5]<.6 or best[0]<.04:
        return None
    candidates=[c for c in candidates[:24] if c[0]>=best[0]*.09]
    if len(candidates)<2:
        return None
    # Multiple lags along one line do not support reconstruction across it.
    def independent(a,b):
        return abs(a[1]*b[2]-a[2]*b[1])>.08*np.hypot(*a[1:3])*np.hypot(*b[1:3])
    if best[5]<.81 and sum(independent(v,best) for v in candidates)<2:
        return None
    coeff=np.stack([ndi.spline_filter(rgb[:,:,i],order=3,output=np.float32) for i in range(3)],2)
    denom=np.zeros(len(x),'f')
    value=np.zeros((len(x),3),'f')
    squares=np.zeros_like(value)
    votes=np.zeros(len(x),'f')
    primary=np.zeros_like(value)
    second=np.zeros_like(value)
    for quality,dy,dx,possible,bias,agree in candidates:
        # When several repeats agree, retain a single, sharply sampled
        # phase instead of averaging registration errors into grey seams.
        if abs(dy-round(dy))<.08:dy=round(dy)
        if abs(dx-round(dx))<.08:dx=round(dx)
        c=_get(coeff,y[possible]+dy,x[possible]+dx,order=3)+.68*bias
        init=votes[possible]
        primary[possible]=np.where((init==0)[:,None],c,primary[possible])
        second[possible]=np.where((init==1)[:,None],c,second[possible])
        value[possible]+=quality*c
        squares[possible]+=quality*c*c
        denom[possible]+=quality
        votes[possible]+=1
    mean=value/np.maximum(.00001,denom[:,None])
    var=np.maximum(0,squares/np.maximum(.00001,denom[:,None])-mean*mean)
    disagreement=np.sqrt(var.mean(axis=1))
    detail=np.std(anchors,axis=0).mean()
    tolerance=np.clip(detail*.69,9.,32.)
    consistency=np.clip(1.65-disagreement/tolerance,0,1)
    consistency*=np.clip(1.6-abs(primary-second).mean(1)/(2*tolerance),0,1)
    confidence=np.clip((best[5]-.35)*2.4,.1,1.)
    weight=np.clip(denom/best[0],0,1)*consistency*confidence*(votes>=2)
    # Make trust spatially coherent. Leave every other pixel untouched.
    field=np.zeros_like(gray)
    field[hole]=weight
    density=ndi.gaussian_filter(hole.astype('f'),1.6)
    weight=(ndi.gaussian_filter(field,1.6)/np.maximum(.01,density))[hole]
    weight*=votes>=2
    if np.mean(weight>.33)<.08 or np.max(weight)<.46:
        return None
    prediction=.24*mean+.76*primary
    mixed=current[hole]+weight[:,None]*(prediction-current[hole])
    # Reject transfers dominated by a lighting drift instead of details.
    diff=np.zeros_like(rgb)
    diff[hole]=mixed-current[hole]
    slow=ndi.gaussian_filter(diff,(9,9,0))[hole]
    amount=np.mean(abs(diff[hole]))
    if amount<.3 or np.mean(abs(slow))>.66*amount:
        return None
    before=current.mean(2)
    after=before.copy()
    after[hole]=mixed.mean(1)
    # Compensate for contrast loss caused by interpolation and blending.
    def band(a):
        return a-ndi.gaussian_filter(a,1.7)
    old,new=band(before),band(after)
    ref=old[hole].std()
    selected=new[hole].std()
    if selected<.71*ref and best[5]<.9:
        return None
    if selected<ref and ref>3:
        signal=np.zeros_like(before)
        signal[hole]=new[hole]*np.minimum(1.,weight*2)
        response=band(signal)[hole]
        gain=(ref-selected)/max(.001,np.mean(response*new[hole])/max(.01,selected))
        if gain>.78 and best[5]<.89:
            return None
        mixed+=np.minimum(.68,gain)*signal[hole,None]
    # Detect a new seam before feathering it. Equal colours at the very
    # edge alone do not establish a good match: also check the surrounding
    # registration and reject lags with a large change in level.
    predicted=before.copy()
    predicted[hole]=mixed.mean(1)
    def seam_jump(img):
        total,count=0.,0
        for axis in (0,1):
            edge=np.diff(hole,axis=axis)&~np.diff(measured|hole,axis=axis)
            total+=np.abs(np.diff(img,axis=axis)[edge]).sum()
            count+=edge.sum()
        return total/max(1,count)
    old_jump=seam_jump(before)
    new_jump=seam_jump(predicted)
    # Coarse gaps in strongly textured areas can have a natural jump.
    # In that case compare the new boundary residual with the local band
    # rather than penalising an actual edge for being more prominent.
    hard_join = new_jump>max(1.17*old_jump,old_jump+.065*ref)
    if best[5]<.9 and hard_join:
        inner = hole & ~ndi.minimum_filter(hole,3)
        before_band = np.abs(band(before)[inner]).mean()
        new_band = np.abs(band(predicted)[inner]).mean()
        if (new_jump>1.5*old_jump or new_jump>1.1*ref or
                new_band>before_band*1.05 or new_band<before_band*.8):
            return None
    elif new_jump>1.5*old_jump+1.:
        return None
    # Retain the old contour at low-confidence joins, increasing the
    # influence of the repeating motifs into the interior.
    if new_jump>old_jump or best[5]<.9:
        distance=ndi.distance_transform_edt(hole)[hole]
        border=np.clip(distance/(2.+5.*(1.-best[5])+2.*hard_join),0.,1.)
        fade=border*border*(3.-2.*border)
        mixed=current[hole]+fade[:,None]*(mixed-current[hole])
    meta=dict(offsets=len(candidates),agreement=round(float(best[5]),3),
              reviewOnly=bool(best[5]<.9 and hard_join),
              shift=[round(float(best[1]),2),round(float(best[2]),2)])
    return mixed,meta


def apply(source, base, target, protected=None):
    """Return a local candidate; preserve all alpha, mask borders and user locks."""
    if source.shape!=base.shape or target.shape!=base.shape[:2]:
        raise ValueError("纹理修补区域与图层尺寸不符。")
    target=np.asarray(target,dtype=bool)
    active=target & (base[:,:,3]>0)
    measured=(source[:,:,3]>=248) & ~target
    if protected is not None:
        protected=np.asarray(protected,dtype=bool)
        active&=~protected
        measured&=~protected
    if active.sum()<48 or active.sum()>210000:
        return base,{}
    roi=_window(active,103)
    mask=active[roi]
    if mask.size>440000 or min(mask.shape)<23:
        return base,{}
    visible=measured[roi]
    if visible.sum()<780:
        return base,{}
    rgb=source[roi][:,:,:3].astype('f')
    nearest=ndi.distance_transform_edt(~visible,return_distances=False,return_indices=True)
    rgb[~visible]=rgb[nearest[0][~visible],nearest[1][~visible]]
    estimate=rgb.copy()
    estimate[mask]=base[roi][:,:,:3][mask]
    result=_predict(rgb,visible,mask,estimate)
    if result is None:
        return base,{}
    pixels,meta=result
    final=base.copy()
    final[roi][:,:,:3][mask]=np.clip(np.rint(pixels),0,255).astype('uint8')
    count=int(np.any(base[roi]!=final[roi],2).sum())
    if count<25:
        return base,{}
    return final,dict(changed=count,**meta)
