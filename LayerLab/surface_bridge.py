"""Conservative two-sided surface continuation in the selected rear layer."""
import numpy as np
from PIL import Image
from scipy import ndimage as ndi


def _direction(visible):
    """Find the two main visible fragments and the axis separating them."""
    labels,n=ndi.label(visible,np.ones((3,3)))
    if n<2:
        return
    sizes=np.bincount(labels.ravel())
    i,j=np.argsort(sizes[1:])[-2:]+1
    if sizes[i]<max(128,visible.sum()*.095):
        return
    a,b=labels==i,labels==j
    p,q=np.array(ndi.center_of_mass(a)),np.array(ndi.center_of_mass(b))
    axis=int(np.argmax(abs(p-q)))
    if p[axis]>q[axis]:
        a,b=b,a
    return axis==0,a,b


def _rails(visible,fill,cover,a,b):
    """Follow supported contours. Across a gap, constrain excursions by the
    observed tangents, and leave unreliable width changes to the base model."""
    whole=visible|fill
    h,w=whole.shape
    left=np.flatnonzero(a.sum(0)>max(4,h*.03))
    right=np.flatnonzero(b.sum(0)>max(4,h*.03))
    if not left.size or not right.size:
        return
    start,end=left[-1],right[0]
    if end-start<max(10,w*.035) or end-start>w*.72:
        return
    x=np.arange(w)
    lo=whole.argmax(0)
    hi=h-1-whole[::-1].argmax(0)
    widths=hi-lo+1
    middle=slice(start+2,end-1)
    typical=np.median(widths[middle])
    if typical<20 or np.mean(whole[:,middle].sum(0))<typical*.6:
        return
    # Select ends with intact cross sections, away from silhouettes that curl
    # into the hole and tiny detached marks.
    def anchors(island,side,near):
        good=(island.sum(0)>.72*typical)&(widths>.70*typical)&(widths<1.34*typical)
        xx=np.flatnonzero(good & (side*(x-near)>=0) & (abs(x-near)<.36*w))
        xx=xx[::side][:18]
        # Do not reach across a change of material or a missing span.
        gaps=np.flatnonzero(abs(np.diff(xx))>2)
        return xx[:gaps[0]+1] if len(gaps) else xx
    u=anchors(a,-1,start)
    v=anchors(b,1,end)
    if max(len(u),len(v))<6:
        return
    solid=(len(u)>=6 and len(v)>=6)
    # A taper can have a narrower, yet fully visible section on one side.
    # Reuse its material in normalized coordinates, without widening its outline.
    if not solid:
        def taper(island,at,step):
            idx=np.arange(at,at+step*20,step)
            idx=idx[(idx>=0)&(idx<w)]
            good=(widths[idx]>=typical*.46)&(widths[idx]<typical*.74)&(island[:,idx].sum(0)>.92*widths[idx])
            idx=idx[good]
            if len(idx)>=10 and np.ptp(widths[idx])<typical*.13 and np.ptp(idx)<len(idx)+4:
                return idx
            return np.array([],int)
        if len(u)<6: u=taper(a,start,-1)
        if len(v)<6: v=taper(b,end,1)
    first=int(u[0]) if len(u)>=6 else int(start)
    last=int(v[0]) if len(v)>=6 else int(end)
    if last-first>.8*w or first>=last:
        return
    rails=[]
    for lower in (False,True):
        edge=hi if lower else lo
        sign=1 if lower else -1
        pts=[]
        for side,island,at in [(-1,a,start),(1,b,end)]:
            bound=h-1-island[::-1].argmax(0) if lower else island.argmax(0)
            y=bound.clip(0,h-1)
            usable=(island.sum(0)>=6)&(abs(edge-y)<=4)&~cover[(y+sign*2).clip(0,h-1),x]
            xx=np.flatnonzero(usable & (side*(x-at)>=-3)&(abs(x-at)<.34*w))[::side][:16]
            if len(xx)<7:
                break
            slope,offset=np.polyfit(xx,y[xx],1)
            err=np.std(y[xx]-slope*xx)
            if err>4.0:
                break
            pts.append((xx[0],slope*xx[0]+offset,slope))
        curve=ndi.median_filter(edge,5).astype(float)
        if len(pts)==2:
            (l,y0,m),(r,y1,n)=pts
            width=r-l
            if 10<=width<=w*.72 and abs(y0-y1)<typical*.57:
                ratio=(x[l:r+1]-l)/width
                sec=(y1-y0)/width
                # Limited Hermite continuation avoids a kink at curved shoulders.
                f,g=np.clip([m-sec,n-sec],-.78,.78)
                if abs(sec)<.18:
                    f,g=np.clip([f,g],-.3,.3)
                if lower and g>0 and f>0: g=-min(g,f)
                if not lower and g<0 and f<0: g=min(-g,-f)
                bend=(f*(1-ratio)-g*ratio)*ratio*(1-ratio)*width
                if abs(m-n)<.16 or abs(sec)<.09 and max(abs(m),abs(n))<.22:
                    bend*=.12
                target=y0+(y1-y0)*ratio+bend.clip(-.17*typical,.17*typical)
                if abs(m)>1 and abs(sec)<.18:
                    target=y0+(y1-y0)*ratio
                offset=sign*(target-curve[l:r+1])
                ok=(offset>0)&(offset<max(8,.23*typical))
                curve[l:r+1][ok]=target[ok]
        rails.append(curve)
    return first,last,u,v,solid,typical,*rails


def _profile(rgb,mask,cols,lo,hi,depth):
    if len(cols)<8:
        return None
    xx=cols[2:][None,:]
    y=lo[xx]+np.linspace(0,1,depth)[:,None]*(hi[xx]-lo[xx])
    yy=np.rint(y).astype(int).clip(0,len(mask)-1)
    use=mask[yy,xx]
    rows=use.sum(1)>=max(3,xx.size*.4)
    if rows.mean()<.64:
        return None
    values=np.where(use[:,:,None],rgb[yy,xx],np.nan)
    signal=np.zeros((depth,3),np.float32)
    signal[rows]=np.nanmedian(values[rows],axis=1)
    for channel in signal.T:
        channel[~rows]=np.interp(np.flatnonzero(~rows),np.flatnonzero(rows),channel[rows])
    return signal


def _span(rgb,vis,hidden,cover,base,first,second):
    plan=_rails(vis,hidden,cover,first,second)
    if plan is None:
        return base,hidden,{}
    l,r,u,v,solid,typ,lo,hi=plan
    # For a narrow neck widening into the body, stretching the end profile
    # over the entire gap can paint a false stripe. Require one nearly straight
    # rail and a measured monotone flare before extending either shoulder.
    taper=False
    if not solid and min(len(u),len(v))>=10:
        a0,a1=np.median(lo[u[:8]]),np.median(lo[v[:8]])
        b0,b1=np.median(hi[u[:8]]),np.median(hi[v[:8]])
        shift=max(abs(a1-a0),abs(b1-b0))
        aligned=min(abs(a1-a0),abs(b1-b0))
        if .3*typ<shift<.76*typ and aligned<typ*.12 and r-l>=22:
            ix=np.arange(l,r+1)
            t=(ix-l)/(r-l)
            if b0-a0>b1-a1:
                t=1-t
                a0,a1,b0,b1=a1,a0,b1,b0
            # Stop when the original estimate does not support this change.
            widths=hi[ix]-lo[ix]
            if np.ptp(widths)>0 and np.corrcoef(t,widths)[0,1]>.8:
                taper=True
                for edge,edge0,edge1,sign in ((lo,a0,a1,-1),(hi,b0,b1,1)):
                    if abs(edge0-edge1)<.12*typ:
                        target=edge0+(edge1-edge0)*t+.065*typ*sign*4*t*(1-t)
                    else:
                        target=edge1+(edge0-edge1)*(1-t)**2.5
                    distance=(target-edge[ix])*sign
                    edge[ix]+=sign*np.clip(distance,0,.22*typ)
    if not solid and not taper and min(len(u),len(v))>=6:
        return base,hidden,{}
    yy,xx=np.ogrid[:len(vis),:vis.shape[1]]
    corridor=(xx>l)&(xx<r)
    region=cover & corridor & ~vis
    shape=(yy>=np.rint(lo)) & (yy<=np.rint(hi))
    band=max(4,min(64,round(typ*.23)))
    # Only extend beside an existing completion. Internal cutouts remain open.
    near=ndi.maximum_filter(hidden,2*band+1)
    outline=(abs(yy-lo)<=band)|(abs(yy-hi)<=band)
    add=region & shape & near & outline & ~hidden
    if (not solid and not taper) or add.sum()>.21*hidden.sum():
        add[:]=False
    inferred=hidden|add
    # Retain flat material gradients if both sides already agree on their
    # estimated width. If the object flares at one end, sample the stable
    # end alone instead of copying a cap or flange down a narrow column.
    if np.std((hi-lo)[l+4:r-3])<typ*.045:
        sides=[]
        for cols in (u,v):
            usable=cols[np.abs((hi-lo)[cols]-typ)<.13*typ]
            sides.append(usable)
        u,v=sides
        if min(len(u),len(v))<6:
            add[:]=False
            inferred=hidden.copy()
    depth=round(typ)
    a=_profile(rgb,first,u,lo,hi,depth)
    b=_profile(rgb,second,v,lo,hi,depth)
    if a is None and b is None:
        return base,hidden,{}
    single=a is None or b is None
    if single:
        # A straight, uniform shaft can have a much wider cap at one end.
        if np.std((hi-lo)[l+4:r-3])>typ*.06:
            return base,hidden,{}
        a=b=a if a is not None else b
    y,x=np.where(inferred & corridor & shape)
    if not len(y):
        return base,hidden,{}
    t=(x-l)/(r-l)
    phase=np.clip((y-lo[x])/np.maximum(1,hi[x]-lo[x]),0,1)*(depth-1)
    def at(profile):
        return np.stack([np.interp(phase,np.arange(depth),line) for line in profile.T],1)
    left,right=at(a),at(b)
    similar=np.mean(abs(a-b))
    # Keep a short transition for unlike adjoining materials, instead of
    # averaging their colours over the entire width of the occluder.
    mix=np.clip((t-.38)/.24,0,1) if similar>31 else t
    mix=(mix*mix*(3-2*mix))[:,None]
    donor=(1-mix)*left+mix*right
    out=base.copy()
    strength=.84 if similar<22 else .70
    if typ>r-l and similar>22:
        strength=.81
    if single:
        strength=.9
    # Retain small variations of the actual material. Transport only the
    # high frequency residual from the near end. Do not clone its lighting.
    inner=ndi.minimum_filter(vis,size=5)
    texture=rgb-ndi.gaussian_filter(rgb,(1.5,1.5,0))
    def grain(cols,side):
        if len(cols)<8:
            return np.zeros_like(donor)
        # Reflect a period inside the measured fragment without hard tile edges.
        width=len(cols)-3
        j=2+abs((x-side+width)%(2*width)-width)
        tx=cols[j]
        ty=np.rint(lo[tx]+phase*(hi[tx]-lo[tx])/(depth-1)).astype(int).clip(0,len(vis)-1)
        values=texture[ty,tx]
        valid=inner[ty,tx] & (abs(values).mean(1)<12)
        return np.where(valid[:,None],values,0)
    ga=grain(u,l)
    gb=grain(v,r)
    donor+=np.where(t[:,None]<.5,ga,gb)*.78
    if not single:
        # Near each end, carry over differences in illumination smoothly.
        strength=strength*np.clip(1-abs(t-.5)**3*3,.5,1)
        strength*=np.clip((r-x)/max(6,.17*(r-l)),0,1)
        if typ>r-l:
            strength*=np.where(phase<depth*.24,.48,1.)

    # Guard printed details and irregular internal textures.
    if np.mean(abs(np.diff(a,axis=0)))>6 and np.mean(abs(np.diff(b,axis=0)))>6:
        strength*=.65
    if taper:
        # Preserve the recovered illumination in the interior of the flare.
        strength*=.10
    fade=np.minimum(1,np.minimum(x-l,r-x)/max(5,(r-l)*.08))
    weight=strength*fade
    if add.any():
        # Ease into a newly extended contour. Never mix the missing area's
        # original occluder colour into the surface.
        distance=ndi.distance_transform_edt(~add)[y,x]
        weight=np.maximum(weight,np.clip(1-distance/9,0,1))
    weight=weight[:,None]
    out[y,x]=base[y,x]*(1-weight)+donor*weight
    return out,inferred,dict(start=l,end=r,added=int(add.sum()),
                               profile=round(float(similar),2),single=single,taper=taper)


def _stem(rgb,vis,hidden,cover,base):
    """A straight section and two surviving tips can bound a broken shaft.
    Never extrapolate beyond the last visible end or across an open cutout.
    """
    h,w=vis.shape
    full=vis|hidden
    counts=vis.sum(0)
    candidates=np.flatnonzero(counts>=max(14,h*.12))
    if len(candidates)<14:
        return
    l=candidates[-1]
    if w-l<22 or w-l>.64*w:
        return
    cols=np.arange(l-3,l-15,-1)
    if cols[-1]<0:
        return
    left=vis.argmax(0)
    right=h-1-vis[::-1].argmax(0)
    lo,hi=int(np.median(left[cols])),int(np.median(right[cols]))
    depth=hi-lo+1
    if depth<20 or depth>.68*h or np.min(counts[cols])<.94*depth:
        return
    if max(np.ptp(left[cols]),np.ptp(right[cols]))>max(3,.04*depth):
        return
    # Both corners must survive and agree with the exposed cross-section.
    span=np.arange(w)
    slack=max(3,round(.07*depth))
    tips=[]
    for y in (lo,hi):
        ys,xs=np.where(vis[max(y-slack,0):y+slack+1,:])
        keep=xs>l+16
        if keep.sum()<3:
            return
        tips.append((int(np.median(ys[keep]))+max(y-slack,0),int(xs[keep].max())))
    if abs(tips[0][1]-tips[1][1])>slack:
        return
    end=min(tips[0][1],tips[1][1])
    if end-l>2.6*depth:
        return
    near=slice(l+3,l+max(10,(end-l)//3))
    if full[lo:hi+1,near].mean()<.91:
        return
    t=np.clip((span-l)/(end-l),0,1)
    a=lo+t*(tips[0][0]-lo)
    b=hi+t*(tips[1][0]-hi)
    y=np.arange(h)[:,None]
    strip=(span>l)&(span<=end)&(y>=np.rint(a))&(y<=np.rint(b))
    edits=strip & cover & ~vis
    add=edits & ~hidden
    if edits.sum()<.85*strip.sum() or add.sum()>.4*edits.sum():
        return
    # Preserve side lighting by normalizing the lateral position, then
    # sampling a robust colour profile from the visible straight section.
    profile=np.median(rgb[lo:hi+1,cols],axis=1)
    if np.abs(np.diff(profile,axis=0)).mean()>5:
        return
    yy,xx=np.where(edits)
    u=((yy-a[xx])/(b[xx]-a[xx])*(depth-1)).clip(0,depth-1)
    material=np.stack([np.interp(u,np.arange(depth),line) for line in profile.T],1)
    out=base.copy()
    mix=np.where(add[yy,xx],1.,.9)[:,None]
    out[yy,xx]=(1-mix)*base[yy,xx]+mix*material
    return out,hidden|add,dict(start=int(l),end=int(end),added=int(add.sum()),tips=True)


def _close_leaks(vis,hidden,cover,ref):
    full=vis|hidden
    holes=ndi.binary_fill_holes(ndi.binary_closing(full,iterations=2))&~full
    ids,n=ndi.label(holes)
    if not n:
        return np.zeros_like(full)
    counts=np.bincount(ids.ravel())
    supported=np.bincount(ids[ref],minlength=n+1)
    adjacent=np.bincount(ids[ndi.maximum_filter(cover,37)],minlength=n+1)
    ok=(counts<=.032*full.sum())&(supported>.65*counts)&(adjacent>0)
    ok[0]=False
    return ok[ids]


def reconstruct(source,visible,hidden,cover,colors,ref,plate):
    """Use only the input photo and the masks and predictions from this request."""
    plain=(colors,hidden,dict(changed=0))
    if hidden.sum()<max(400,.10*visible.sum()) or visible.sum()<300:
        return plain
    l,t,r,b=Image.fromarray(visible|hidden).getbbox()
    if (r-l)*(b-t)>2400000:
        return plain
    roi=np.s_[max(0,t-6):b+6,max(0,l-6):r+6]
    vis,old,fg=visible[roi],hidden[roi],cover[roi]
    if (old&vis).any():
        return plain
    rgb=np.asarray(source)[roi].astype(np.float32)
    base=np.asarray(colors)[roi].astype(np.float32)
    holes=_close_leaks(vis,old,fg,ref[roi])
    area=old | holes
    base[holes]=np.asarray(plate)[roi][holes]
    direction=_direction(vis)
    result,info=base,{}
    density=(vis|area).sum()/((r-l)*(b-t))
    if direction and density<.74:
        vertical,a,b=direction
        orient=lambda x:x.swapaxes(0,1) if vertical else x
        result,area,info=_span(*map(orient,(rgb,vis,area,fg,base,a,b)))
        result,area=map(orient,(result,area))
        info['vertical']=vertical
    elif not direction and density<.74:
        for vertical in (True,False):
            def orient(x):
                return x.swapaxes(0,1) if vertical else x
            for step in (1,-1):
                proposal=_stem(*(orient(a)[:,::step] for a in (rgb,vis,area,fg,base)))
                if proposal is not None:
                    result,area,info=proposal
                    result,area=orient(result[:,::step]),orient(area[:,::step])
                    info['vertical']=vertical
                    break
            if info:
                break
    if not holes.any() and 'start' not in info:
        return plain
    # Remove a thin seam left by mask antialiasing, using a harmonic
    # transition with visible pixels and the inner reconstruction fixed.
    dist=ndi.distance_transform_edt(~vis)
    width=max(4,min(12,round(min(vis.shape)*.04)))
    band=area & (dist<=width)
    if density>=.74:
        # Flat printed material already has coherent long lines in the
        # base result. Close perforations, keep the existing surface.
        band=holes & (dist<=width)
        clear=holes & ~fg & (np.abs(rgb-np.asarray(plate)[roi]).mean(2)<25)
        result[clear]=rgb[clear]
        band &= ~clear
    y,x=np.where(band)
    field=np.where(vis[:,:,None],rgb,result)
    active=vis | area
    if len(y):
        neighbours=[]
        for dy,dx in ((-1,0),(1,0),(0,1),(0,-1)):
            iy=(y+dy).clip(0,len(vis)-1)
            ix=(x+dx).clip(0,vis.shape[1]-1)
            ok=active[iy,ix]
            neighbours.append((np.where(ok,iy,y),np.where(ok,ix,x)))
        for _ in range(2*width+12):
            field[y,x]=.25*sum(field[i,j] for i,j in neighbours)
        # For two-sided joins and supported tips, follow the smooth transition
        # right up to the observed edge. Keep a softer mix for single donors.
        weight=np.minimum(1,dist[y,x]/3)[:,None]
        if 'start' in info and not info.get('single'):
            weight=np.ones_like(weight)
        if density<.74:
            measured=old[y,x,None]
            field[y,x]=np.where(measured,field[y,x]*weight+np.asarray(colors)[roi][y,x]*(1-weight),field[y,x])
        result[y,x]=field[y,x]
    pix=np.array(colors)
    pix[roi][area]=np.rint(result[area]).clip(0,255).astype(np.uint8)
    mask=hidden.copy()
    mask[roi]=area & ~vis
    changed=(area^old)|(area & (pix[roi]!=np.asarray(colors)[roi]).any(2))
    info.update(changed=int(changed.sum()),gaps=int(holes.sum()))
    return Image.fromarray(pix),mask,info
