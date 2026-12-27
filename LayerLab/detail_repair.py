"""Alternative local candidates. Only unmasked source pixels are exemplars."""
import numpy as np
from scipy import ndimage as ndi
from scipy.signal import fftconvolve
from scipy.spatial import cKDTree
from PIL import Image


def regions(mask):
    labels,n=ndi.label(mask)
    sizes=np.bincount(labels.ravel())
    boxes=ndi.find_objects(labels)
    for i in np.argsort(-sizes[1:])[:16]+1:
        if sizes[i]<36:continue
        sy,sx=boxes[i-1]
        yield i,labels,sy,sx


def _tracks(alpha,blocked,x0,direction,depth):
    """Trace subpixel opacity crossings outward from the gap."""
    h,w=alpha.shape
    xx=x0+direction*np.arange(depth)
    if min(xx)<0 or max(xx)>=w:return []
    field=alpha[:,xx].astype(float)
    g=ndi.gaussian_filter1d(field,1,order=1,axis=0)
    peaks=np.flatnonzero((abs(g[:,0])==ndi.maximum_filter1d(abs(g[:,0]),7))&(abs(g[:,0])>36))
    tracks=[]
    for k in sorted(peaks,key=lambda y:-abs(g[y,0]))[:10]:
        y=k
        points=[]
        sign=np.sign(g[k,0])
        for j,x in enumerate(xx):
            if not 4<=y<h-4:break
            y+=np.argmax(g[y-3:y+4,j]*sign)-3
            if not 3<=y<h-3 or g[y,j]*sign<30 or blocked[y-3:y+4,x].any():break
            z=field[y-3:y+4,j]
            cuts=np.flatnonzero(((z[1:]>127)!=(z[:-1]>127)) & (np.diff(z)*sign>0))
            if len(cuts)!=1:break
            a=cuts[0]
            points.append(y-3+a+(127.5-z[a])/(z[a+1]-z[a]))
        if len(points)<8:continue
        dx=xx[:len(points)]-x0
        fit=np.polyfit(dx,points,2)
        if np.std(np.polyval(fit,dx)-points)>.50 or abs(fit[1])>2:continue
        tracks.append((sign,fit,xx[:len(points)],np.array(points)))
    return tracks


def _arc(xl,xr,left,right):
    """Use a supported circular arc, otherwise a tangent-matched cubic."""
    sign,p,x1,y1=left
    _,q,x2,y2=right
    xx=np.arange(xl,xr+1)
    length=xr-xl
    u=(xx-xl)/length
    curve=(1-u)**2*((1+2*u)*p[2]+length*u*p[1])+u*u*((3-2*u)*q[2]+length*(u-1)*q[1])
    x,y=np.r_[x1,x2],np.r_[y1,y2]
    cx,cy,c=np.linalg.lstsq(np.c_[2*x,2*y,np.ones_like(x)],x*x+y*y,rcond=None)[0]
    r2=c+cx*cx+cy*cy
    if r2>0 and (y.min()>cy or y.max()<cy) and length*.52<r2**.5<length*12:
        err=np.abs(np.hypot(x-cx,y-cy)-np.sqrt(r2))
        if np.max(err)<.55 and np.max((xx-cx)**2)<r2:
            curve=cy+np.sign(y.mean()-cy)*np.sqrt(r2-(xx-cx)**2)
    if np.max(abs(np.diff(curve)))>2 or np.max(abs(np.diff(curve,2)))>.22:return
    deviation=np.max(abs(curve-np.linspace(curve[0],curve[-1],len(xx))))
    if not 1.1<deviation<length*.56:return
    if abs(p[1]-np.diff(curve)[0])>.4 or abs(q[1]-np.diff(curve)[-1])>.4:return
    return xx,curve


def _silhouette(src,base,gate,blocked,span,vertical):
    start,stop=span.start,span.stop
    if not 10<=stop-start<=360:return 0
    depth=int(np.clip((stop-start)*.36,9,24))
    xl,xr=start-2,stop+1
    a=src[:,:,3]
    left=_tracks(a,blocked,xl,-1,depth)
    right=_tracks(a,blocked,xr,1,depth)
    count=0
    for l in left:
        candidates=[]
        for r in right:
            if l[0]!=r[0]:continue
            path=_arc(xl,xr,l,r)
            if path is None:continue
            xx,curve=path
            rows=np.rint(curve).astype(int)
            if rows.min()<5 or rows.max()>=a.shape[0]-5 or gate[rows,xx].mean()<.52:continue
            candidates.append((r,xx,curve))
        if len(candidates)!=1:continue
        r,xx,curve=candidates[0]
        profiles=[]
        for track in (l,r):
            sign,_,x,y=track
            coords=[y+sign*np.arange(-3,7)[:,None],np.broadcast_to(x,(10,len(x)))]
            values=np.stack([ndi.map_coordinates(channel,coords,order=1,mode='nearest',
                              output=float) for channel in src.transpose(2,0,1)],-1)
            valid=~ndi.map_coordinates(blocked,coords,order=0,mode='nearest').any(0)
            if valid.sum()<5:break
            profiles.append(np.median(values[:,valid],axis=1))
        if len(profiles)!=2:continue
        radius=int(np.clip((stop-start)*.4,6,30))
        y=np.rint(curve).astype(int)+np.arange(-radius,radius+1)[:,None]
        x=np.broadcast_to(xx,y.shape)
        use=(y>=0)&(y<a.shape[0])
        y,x=y[use],x[use]
        inside=gate[y,x]
        y,x=y[inside],x[inside]
        dist=(y-curve[x-xl])*sign
        t=((x-xl)/(xr-xl))[:,None]
        def profile(p):
            # Avoid sampling the matte color outside an antialiased edge.
            rgb=np.maximum(dist+3,5)
            return np.stack([np.interp(dist+3 if j==3 else rgb,np.arange(10),v)
                             for j,v in enumerate(p.T)],axis=1)
        target=profile(profiles[0])*(1-t)+profile(profiles[1])*t
        old=base[y,x].astype(float)
        rgb=np.where((old[:,3:4]>210)&(dist[:,None]>2),old[:,:3],target[:,:3])
        target[:,:3]=rgb
        mix=np.clip(2-2*np.abs(dist)/radius,0,1)[:,None]
        base[y,x]=np.clip(np.rint(old+(target-old)*mix),0,255).astype('uint8')
        count+=1
    return count


def contours(source,filled,mask):
    src=np.asarray(source)
    if np.min(src[:,:,3])>245:return filled,0
    out=np.array(filled)
    count=0
    for i,labels,sy,sx in regions(mask):
        region=labels==i
        for vertical,span in ((False,sx),(True,sy)):
            def orient(a):return a.swapaxes(0,1) if vertical else a
            found=_silhouette(*map(orient,(src,out,region,mask)),span,vertical)
            if found:
                count+=found
                break
    return (Image.fromarray(out),count) if count else (filled,0)


def _exemplar(src,base,blocked,gate,sy,sx):
    # Match an entire collar, including texture phase, using masked SSD.
    # A sample footprint must be fully known and opaque across every hole.
    h,w=gate.shape
    bh,bw=sy.stop-sy.start,sx.stop-sx.start
    if min(bh,bw)<6 or max(bh,bw)>512:return False
    room=max(sx.start-bw,w-sx.stop-bw,sy.start-bh,h-sy.stop-bh)
    pad=int(np.clip(min(bh,bw)*.18,4,min(18,max(4,room*.36))))
    y0,x0=max(0,sy.start-pad),max(0,sx.start-pad)
    y1,x1=min(h,sy.stop+pad),min(w,sx.stop+pad)
    reach=int(np.clip(2*max(bh,bw),80,400))
    top,left=max(0,y0-reach),max(0,x0-reach)
    box=np.s_[top:min(h,y1+reach),left:min(w,x1+reach)]
    roi=np.s_[y0:y1,x0:x1]
    inside=gate[roi]
    invalid=blocked[box]|(src[box][:,:,3]<246)
    if np.mean(base[roi][:,:,3][inside]>242)<.96:return False
    ring=ndi.maximum_filter(inside,2*pad+1)&~blocked[roi]&(src[roi][:,:,3]>=246)
    if ring.sum()<70:return False
    def cost(arr,k):
        return fftconvolve(arr.astype('float32'),k[::-1,::-1].astype('float32'),mode='valid')
    allowed=cost(invalid,inside|ring)<.5
    if not allowed.any():return False
    img=src[box][:,:,:3].astype('float32')
    gray=img.mean(2)
    ref=src[roi][:,:,:3].astype('float32')
    lum=ref.mean(2)
    # High-pass comparison avoids preferring a nearby plain area just because
    # the lighting agrees. Exclude masked values before computing any filter.
    def high(g,valid):
        mean=ndi.gaussian_filter(g*valid,2)/np.maximum(ndi.gaussian_filter(valid.astype('float32'),2),1e-4)
        return g-mean
    hp=high(gray,~invalid)
    fine=high(lum,ring)
    scale=np.sqrt(np.mean(fine[ring]**2))
    if scale<1.6:return False
    def mse(field,ref):
        return (cost(field**2,ring)-2*cost(field,ring*ref))/ring.sum()+np.mean(ref[ring]**2)
    phase=mse(hp,fine)
    score=phase+.22*mse(gray-128,lum-128)
    for c in (0,2):
        score+=.28*mse(img[:,:,c]-gray,ref[:,:,c]-lum)
    score[~allowed]=np.inf
    y,x=np.unravel_index(score.argmin(),score.shape)
    donor=img[y:y+len(lum),x:x+lum.shape[1]]
    if np.mean(abs(donor[ring]-ref[ring]))>32:return False
    offset=np.median(ref[ring]-donor[ring],axis=0)
    if np.max(abs(offset))>26:return False
    result=base[roi][:,:,:3].astype('float32')
    distance=ndi.distance_transform_edt(inside)
    mix=np.clip(distance/3,0,1)
    if phase[y,x]<.34*scale**2 and np.mean(abs(donor[ring]+offset-ref[ring]))<8:
        # A phase-locked repeating pattern is a stronger cue than a blurry fill.
        target=donor+offset
    else:
        # Compare only the interior: seams would inflate the detail estimate.
        detail=donor-ndi.gaussian_filter(donor,(1.55,1.55,0))
        texture=np.sqrt(np.mean(detail[inside].mean(1)**2))
        cur=result-ndi.gaussian_filter(result,(1.55,1.55,0))
        inner=distance>4
        if not inner.any() or texture<scale*.35 or texture>scale*1.85:return False
        have=np.sqrt(np.mean(cur[inner].mean(1)**2))
        # Correct broad color drift only on smoothly lit material. Fit on
        # known pixels around the hole, never on another occluder.
        yy,xx=np.indices(inside.shape,dtype=float)
        design=np.stack((np.ones_like(yy),xx/bw,yy/bh),axis=2)
        coef=np.linalg.lstsq(design[ring],ref[ring],rcond=None)[0]
        trend=design@coef
        residual=np.mean(abs(trend[ring]-ref[ring]))
        drift=abs(np.median(result[inner]-trend[inner],axis=0)).max()
        smooth=residual<max(5,scale*1.24) and max(4,1.7*scale)<drift<42
        if not smooth and have>=scale*.84:return False
        gain=min(1.2,np.sqrt(max(0,scale**2-have**2))/max(texture,.1))
        borrowed=gain*np.clip(detail,-scale*2.8,scale*2.8)
        if smooth:
            mix=inside.astype(float)
            target=trend+np.clip(cur,-2*scale,2*scale)*np.clip((distance[:,:,None]-1)/3,0,1)+borrowed
        else:
            mix*=np.clip((48-np.mean(abs(donor+offset-result),axis=2))/27,0,1)
            target=result+borrowed
    use=inside&(base[roi][:,:,3]>245)
    adjusted=np.rint(result+(target-result)*mix[:,:,None]).clip(0,255).astype('uint8')
    if not np.any(adjusted[use]!=result[use]):return False
    base[roi][:,:,:3][use]=adjusted[use]
    return True


def texture(source,filled,mask,protect=None):
    src=np.asarray(source)
    out=np.array(filled)
    blocked=mask if protect is None else mask|protect
    count=0
    for i,labels,sy,sx in regions(mask):
        count+=_exemplar(src,out,blocked,labels==i,sy,sx)
    return (Image.fromarray(out),count) if count else (filled,0)


def guide_curves(source,filled,mask,paths):
    """Transfer normal profiles along hand-traced paths, including turns."""
    arr=np.asarray(source)
    out=np.array(filled)
    h,w=mask.shape
    if not isinstance(paths,list) or not 1<=len(paths)<=8:
        raise ValueError('一次可引导 1 到 8 条曲线')
    for path in paths:
        p=np.asarray(path,dtype=float)
        if (p.ndim!=2 or p.shape[1]!=2 or not 2<=len(p)<=4096 or
            not np.isfinite(p).all() or (p<0).any() or (p>=[w,h]).any()):
            raise ValueError('曲线应在画面内，起止点放在可见的边缘上')
        dist=np.r_[0,np.cumsum(np.linalg.norm(np.diff(p,axis=0),axis=1))]
        if not 12<=dist[-1]<=10000:raise ValueError('请从缺口一侧的清晰边缘画到另一侧')
        t=np.linspace(0,dist[-1],int(dist[-1]*2)+1)
        line=np.stack([np.interp(t,dist,c) for c in p.T],1)
        line=ndi.gaussian_filter1d(line,3,axis=0,mode='nearest')
        tangent=np.gradient(line,axis=0)
        normal=tangent[:,::-1]*[-1,1]/np.maximum(.001,np.linalg.norm(tangent,axis=1,keepdims=True))
        idx=np.rint(line).astype(int)
        cover=mask[idx[:,1],idx[:,0]]
        if cover[0] or cover[-1] or not cover.any():
            raise ValueError('曲线两端要伸出红色区域，中段要穿过它')
        radius=int(np.clip(dist[-1]*.13,6,28))
        u=np.arange(-radius,radius+1)
        left,right=np.flatnonzero(cover)[[0,-1]]
        profiles=[]
        strips=[]
        for j in (max(0,left-10),min(len(t)-1,right+10)):
            xy=line[j]+u[:,None]*normal[j]
            coords=xy.T[::-1]
            good=~ndi.map_coordinates(mask,coords,order=0,cval=True)
            if not good[radius] or good.sum()<radius:
                raise ValueError('引导线两端附近可见区域不足，请再延长一些')
            data=np.stack([np.interp(u,u[good],ndi.map_coordinates(ch,coords,order=1,output=float)[good])
                           for ch in arr.transpose(2,0,1)],1)
            profiles.append(data)
            # Borrow variations parallel to the edge. Exclude columns touching
            # the hole to avoid repeating the removed object's texture.
            direction=-1 if j<left else 1
            steps=np.arange(22)*direction
            xy=line[j]+u[:,None,None]*normal[j]+steps[None,:,None]*normal[j,::-1]*[1,-1]
            coords=xy.transpose(2,0,1)[::-1]
            known=ndi.map_coordinates(mask.astype(float),coords,order=1,cval=1)==0
            stripe=np.stack([ndi.map_coordinates(ch,coords,order=1,output=float)
                             for ch in arr.transpose(2,0,1)],2)
            stripe=np.where(known[:,:,None],stripe,data[:,None,:])
            strips.append(stripe-ndi.gaussian_filter1d(stripe,2,axis=1))
        x0,y0=np.maximum(0,idx.min(0)-radius)
        x1,y1=np.minimum([w,h],idx.max(0)+radius+1)
        yy,xx=np.nonzero(mask[y0:y1,x0:x1])
        yy+=y0
        xx+=x0
        tree=cKDTree(line)
        for start in range(0,len(yy),65536):
            y,x=yy[start:start+65536],xx[start:start+65536]
            points=np.stack([x,y],1)
            d,nearest=tree.query(points,distance_upper_bound=radius)
            use=np.isfinite(d)
            y,x,d,j=y[use],x[use],d[use],nearest[use]
            delta=((points[use]-line[j])*normal[j]).sum(1)
            f=np.clip((j-left)/max(1,right-left),0,1)[:,None]
            a,b=[np.stack([np.interp(delta,u,v) for v in profile.T],1) for profile in profiles]
            proposal=(1-f)*a+f*b
            noise=[]
            for strip,offset in zip(strips,(left,right)):
                coords=[delta+radius,21-abs(np.mod((j-offset)*.5,42)-21)]
                noise.append(np.stack([ndi.map_coordinates(ch,coords,order=1,mode='nearest')
                                       for ch in strip.transpose(2,0,1)],1))
            proposal[:,:3]+=np.clip(((1-f)*noise[0]+f*noise[1])[:,:3],-18,18)
            mix=.89*np.clip(1-(d/radius)**2,0,1)[:,None]**3
            out[y,x]=np.rint(out[y,x]*(1-mix)+proposal*mix).clip(0,255).astype('uint8')
    return Image.fromarray(out)
