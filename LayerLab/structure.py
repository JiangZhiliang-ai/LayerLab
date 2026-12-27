"""Automatic continuation of a narrow edge across an occlusion."""
import numpy as np
from scipy import ndimage as ndi
from PIL import Image

def continue_edge(source,filled,excluded,guide):
    pts=np.asarray(guide,dtype=float)
    if pts.ndim!=2 or pts.shape[1]!=2 or not 2<=len(pts)<=4096 or not np.isfinite(pts).all():
        raise ValueError('请在断线两侧之间画一笔')
    if (pts<0).any() or (pts>=source.size).any():raise ValueError('引导线超出画布')
    vertical=abs(pts[-1,1]-pts[0,1])>abs(pts[-1,0]-pts[0,0])
    if vertical:pts=pts[:,::-1]
    if pts[-1,0]<pts[0,0]:pts=pts[::-1]
    a,b=int(pts[0,0]),int(pts[-1,0])
    if b-a<15:raise ValueError('引导线过短，请连接两侧清晰的边缘')
    if np.max(np.maximum.accumulate(pts[:,0])-pts[:,0])>8:
        raise ValueError('请沿一个方向画线，不要折返')
    xx=np.arange(a,b+1)
    axis,indices=np.unique(pts[:,0],return_index=True)
    yy=np.interp(xx,axis,pts[indices,1])
    yy=ndi.gaussian_filter1d(yy,2,mode='nearest')
    src=np.asarray(source)
    hole=np.asarray(excluded)>0
    out=np.array(filled)
    if vertical:src,hole,out=src.swapaxes(0,1),hole.T,out.swapaxes(0,1)
    radius=int(np.clip((b-a)*.08,12,32))
    offsets=np.arange(-radius,radius+1)[:,None]
    rows=np.rint(yy).astype(int)+offsets
    valid=(rows>=0)&(rows<src.shape[0])
    rows=np.clip(rows,0,src.shape[0]-1)
    inside=hole[rows,xx]
    if inside[radius,0] or inside[radius,-1]:
        raise ValueError('起点和终点要在修补外扩范围以外，请向两侧延长')
    if not inside[radius].any():raise ValueError('引导线需要穿过修补区域')
    profiles=[]
    for j in (0,-1):
        u=xx[j]
        known=~inside[:,j]&valid[:,j]&(src[rows[:,j],u,3]==255)
        if not known[radius] or known.sum()<radius:
            raise ValueError('端点附近可用像素不足，请向外延长')
        idx=np.flatnonzero(known)
        profiles.append(np.stack([np.interp(offsets[:,0]+radius,idx,src[rows[idx,j],u,c]) for c in range(3)],axis=1))
    t=(xx-a)/(b-a)
    profile=profiles[0][:,None,:]*(1-t[:,None])+profiles[1][:,None,:]*t[:,None]
    # Preserve existing texture and transfer the edge, fading away from the stroke.
    base=out[rows,xx,:3].astype(float)
    frac=rows-yy-offsets
    for c in range(3):
        profile[:,:,c]=ndi.map_coordinates(profile[:,:,c],[offsets+radius+frac,np.broadcast_to(np.arange(len(xx)),rows.shape)],order=1,mode='nearest')
    mix=np.exp(-3.5*(offsets/radius)**2)[:,:,None]
    # Protect a line already reconstructed by the generator. Compare local
    # signed contrast against the two visible ends, not against ground truth.
    def contrast(rgb):
        grad=ndi.gaussian_filter1d(rgb.mean(-1),1,axis=0,order=1)
        return grad[radius-2:radius+3]
    sign=np.sign(contrast(profile)[2].mean())
    expected=(sign*contrast(profile)).max(axis=0)
    actual=(sign*contrast(base)).max(axis=0)
    ratio=ndi.gaussian_filter1d(actual/np.maximum(expected,1),4)
    amount=np.clip((.94-ratio)/.5,0,1)
    if amount.max()<.12:return filled
    mix=mix*amount[None,:,None]
    residual=base-ndi.gaussian_filter(base,(1,1,0))
    target=profile+.5*residual
    rgb=base+mix*(target-base)
    select=valid&inside
    out[rows[select],np.broadcast_to(xx,rows.shape)[select],:3]=np.clip(np.rint(rgb[select]),0,255).astype('uint8')
    return Image.fromarray(out.swapaxes(0,1) if vertical else out)

def find_edge(source,excluded):
    """Require two independent runs of parallel, same-polarity gradients."""
    gray=np.asarray(source.convert('L'))
    mask=np.asarray(excluded)>0
    best=None
    for vertical in (False,True):
        plane=gray.T if vertical else gray
        holes=mask.T if vertical else mask
        bounds=excluded.getbbox()
        if not bounds:continue
        l,t,r,b=bounds
        if vertical:l,t,r,b=t,l,b,r
        if l<18 or r+18>plane.shape[1] or r-l<32:continue
        def peaks(x,sign):
            # Follow gradients away from the hole over up to 36 known pixels.
            depth=min(36,x+1 if sign<0 else plane.shape[1]-x)
            cols=x+sign*np.arange(depth)
            pixels=plane[:,cols].astype('float32')
            g=ndi.gaussian_filter1d(pixels,1,axis=0,order=1)
            v=g[:,:5].mean(1)
            ii=np.flatnonzero((abs(v)==ndi.maximum_filter1d(abs(v),9))&(abs(v)>16))
            lines=[]
            for y in sorted(ii,key=lambda i:-abs(v[i]))[:24]:
                if not t<=y<b:continue
                track=y
                pos=[]
                power=[]
                for j in range(depth):
                    a=max(0,track-1)
                    vals=g[a:track+2,j]*np.sign(v[y])
                    track=a+int(vals.argmax())
                    pos.append(track);power.append(vals.max())
                slope,offset=np.polyfit(cols-x,pos,1)
                if np.std(pos-(slope*(cols-x)+offset))>.66 or np.percentile(power,15)<12:continue
                lines.append((offset,slope,np.median(power)*np.sign(v[y])))
            return lines
        x1,x2=l-3,r+2
        left,right=peaks(x1,-1),peaks(x2,1)
        for y1,m1,g1 in left:
            for y2,m2,g2 in right:
                slope=(y2-y1)/(x2-x1)
                if g1*g2<=0 or abs(slope)>.65:continue
                err=max(abs(m1-slope),abs(m2-slope))
                if err>.065:continue
                cols=np.arange(x1,x2+1)
                rows=np.rint(y1+slope*(cols-x1)).astype(int)
                if holes[rows,cols].mean()<.25:continue
                score=min(abs(g1),abs(g2))/(1+12*err)
                if score<15 or (best and best[0]>=score):continue
                pts=np.array([[x1,y1],[x2,y2]])
                best=score,(pts[:,::-1] if vertical else pts).tolist()
    return best[1] if best else None
