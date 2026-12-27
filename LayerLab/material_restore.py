"""Reconstruct the selected material and its contact region separately."""
import numpy as np
from PIL import Image
from scipy import ndimage as ndi


def _bounds(mask, pad):
    rect = Image.fromarray(mask).getbbox()
    if not rect:
        raise ValueError("没有可修复的轮廓")
    x, y, r, b = rect
    h, w = mask.shape
    return np.s_[max(0, y-pad):min(h, b+pad), max(0, x-pad):min(w, r+pad)]


def _tone_lock(estimate, source, anchors, fill):
    # Interpolate low-frequency colour drift from the inner boundary. Retain
    # local texture gradients from the prediction. Never blend across cutouts.
    area = anchors | fill
    edge = anchors & ndi.maximum_filter(fill, 9)
    if not edge.any():
        return estimate
    delta = (source-estimate)*edge[:, :, None]
    result = estimate.copy()
    for sigma in (11, 3, 1.1):
        den = ndi.gaussian_filter(edge.astype(np.float32), sigma)
        active = fill & (den > .004) & area
        smoothed = ndi.gaussian_filter(delta, (sigma, sigma, 0))
        shift = smoothed[active]/den[active, None]
        fac = np.minimum(1, den[active, None]*4)
        result[active] += (estimate[active] + shift - result[active])*fac
    return result


def _surface(rgb, anchors, fill):
    """Continue surface colour from reliable interior pixels at several scales."""
    margin = ndi.minimum_filter(anchors, 5)
    if not margin.any():
        margin = anchors
    y, x = np.where(fill)
    dist, nearest = ndi.distance_transform_edt(~margin,return_indices=True)
    colors = rgb[nearest[0,y,x],nearest[1,y,x]].astype(np.float32)
    # Approximate a spatially varying radius with a small image pyramid.
    edge = margin & ~ndi.minimum_filter(margin, 9)
    for s in (2, 5, 12, 24):
        active = dist[y,x] > s*.6
        if not active.any():
            break
        yy, xx = y[active], x[active]
        weight = ndi.gaussian_filter(edge.astype(np.float32),s)[yy,xx]
        tone = ndi.gaussian_filter(rgb*edge[:,:,None],(s,s,0))[yy,xx]
        strength = np.minimum(weight*400.,.87)[:,None]
        colors[active] += (tone / np.maximum(weight[:,None],1e-6) - colors[active])*strength
    return colors


def _bands(rgb, anchors, missing):
    """Follow long sloping horizontal bands using the structure tensor."""
    h,w = missing.shape
    if w < 1.26*h or anchors.sum() < .44*h*w:
        return None
    inner = ndi.minimum_filter(anchors,7)
    dy,dx = np.gradient(ndi.gaussian_filter(rgb.mean(2),1.2))
    hits = inner & (np.abs(dy)>5) & (np.abs(dx)<.3*np.abs(dy))
    if hits.sum() < .018*inner.sum() or hits.sum()<64:
        return None
    slopes = -dx[hits]/dy[hits]
    slope = float(np.median(slopes))
    if np.mean(abs(slopes-slope)<.075)<.54:
        return None
    # Trace the same stripe in rectified coordinates. Only extrapolate when
    # a continuous adjacent donor patch exists on the same scanline.
    y,x = np.where(missing)
    values=np.zeros((len(y),3),np.float32)
    valid=np.zeros(len(y),bool)
    for shift in range(3,min(180,w//2),2):
        for sign in (-1,1):
            xx=x+sign*shift
            yy=y+int(round(slope*sign*shift))
            k=np.where(~valid & (xx>=2) & (xx<w-2) & (yy>=2) & (yy<h-2))[0]
            k=k[inner[yy[k],xx[k]]]
            if len(k):
                offset = sign * (shift + np.minimum(shift//3, 10))
                qx = x[k]+offset
                qy = y[k]+slope*offset
                good = ((qx>=0)&(qx<w)&(qy>=0)&(qy<h))
                k=k[good];qx=qx[good];qy=qy[good]
                good = inner[np.rint(qy).astype(int).clip(0,h-1), qx]
                k=k[good]
                for c in range(3):
                    values[k,c] = ndi.map_coordinates(rgb[:,:,c],(qy[good],qx[good]),order=1,mode='nearest')
                valid[k]=True
        if valid.all():
            break
    return valid,values


def _straight_edges(rgb, visible, missing, cover):
    """Continue the edge profile of an upright rectangular surface."""
    h,w=visible.shape
    out=np.zeros_like(rgb)
    apply=np.zeros_like(visible)
    if h<w or w<72 or (visible|missing).sum()<.68*(h-20)*(w-20):
        return out,apply
    for flip in (False, True):
        cols=slice(None,None,-1 if flip else 1)
        mask=visible[:,cols]
        occ=ndi.maximum_filter(cover[:,cols], 7)
        y=np.arange(h)
        right=w-1-np.argmax(mask[:,::-1],axis=1)
        reliable = (mask.sum(1)>w*.55) & ~occ[y,right] & (right>.72*w)
        rows=np.flatnonzero(reliable)
        if len(rows)<h*.30:
            continue
        for _ in range(3):
            slope, offset=np.polyfit(rows,right[rows],1)
            line=y*slope+offset
            rows=rows[np.abs(right[rows]-line[rows])<2]
            if len(rows)<h*.27:
                break
        if len(rows)<h*.27 or abs(slope)>.25 or np.std(line[rows]-right[rows])>.95:
            continue
        # The donor band has to belong to the same material for most rows.
        width=min(20,round(w*.085))
        sample=np.arange(width)
        coords=right[rows,None]-sample
        valid=mask[rows[:,None],coords].all(1)
        if valid.sum()<h*.22:
            continue
        profile=np.median(rgb[:,cols][rows[valid,None],coords[valid]],axis=0)
        if np.ptp(profile.mean(1))<18:
            continue
        cols_x=np.arange(w)[None,:]
        depth=np.rint(line[:,None]-cols_x).astype(int)
        add=missing[:,cols]
        add[depth < -1]=False
        full=add|mask
        gap=(depth>=0)&(depth<width)&~mask&cover[:,cols]&ndi.maximum_filter(full, (3,15))
        gap &= (np.sum(full,axis=1)>.38*w)[:,None]
        add |= gap
        ok=add & (depth>=-1)&(depth<width)
        out[:,cols][ok]=profile[np.maximum(depth[ok],0)]
        apply[:,cols][ok]=True
    return out,apply


def reject_slivers(visible, cover, reference, source, plate):
    """Reject thin background gaps between occluding parts, only with two cues."""
    labels, count = ndi.label(visible, structure=np.ones((3,3)))
    if count<2:
        return visible
    size = int(visible.sum())
    counts = np.bincount(labels.ravel())
    valid = visible.copy()
    for i, sl in enumerate(ndi.find_objects(labels),1):
        y,x = sl
        w,h=x.stop-x.start,y.stop-y.start
        if not (16<=counts[i]<.012*size and h>3*w and w>=3):
            continue
        part=labels[sl]==i
        left=cover[y,max(x.start-w,0):x.start]
        right=cover[y,x.stop:x.stop+w]
        if min(left.any(1).mean(),right.any(1).mean())<.65:
            continue
        # An exposed strip much brighter than the rest of the island, not
        # supported by the re-segmented plate, can be seen through the gap.
        rgb=np.asarray(source)[sl].astype(np.float32)
        tone=rgb.mean(2)
        center=np.median(tone[part])
        same=np.mean(abs(rgb-np.asarray(plate)[sl]),axis=2)<35
        suspect=part & ~reference[sl] & (tone>center+65) & same
        if suspect.sum()>.08*counts[i]:
            valid[sl][suspect]=False
    return valid


def restore_rear(source, visible, hidden, plate_support, estimate, cover, plate):
    """Preserve measured RGB and repair only the proposed occluded area."""
    details = dict(repainted=0, trimmed=0, bridged=0, bands=0)
    if not hidden.any():
        return estimate, hidden, details
    region = _bounds(visible | hidden,10)
    fg, unknown = visible[region], hidden[region].copy()
    support = plate_support[region]
    h, w = fg.shape
    if max(h,w)>3072 or h*w>2400000:
        return estimate,hidden,dict(details,fallback='oversize')
    if (support & unknown).sum() > .70 * unknown.sum():
        near = ndi.maximum_filter(fg | support, 2*max(3,round(min(h,w)*.018))+1)
        unknown &= near
    if w>h*1.35 and fg.sum()>.48*w*h:
        # Limit extrapolation beyond the end of a broad, mostly visible plane.
        l,t,r,b = Image.fromarray(fg).getbbox()
        x=np.arange(w)[None,:]
        unknown &= support | ((x>=l-w*.035)&(x<=r+w*.035))
    original = np.asarray(source)[region].astype(np.float32)
    border, replace = _straight_edges(original,fg,unknown,cover[region])
    details['edge'] = int(replace.sum())
    details['trimmed'] = int((hidden[region] & ~unknown).sum())
    full = fg | unknown
    close = ndi.minimum_filter(ndi.maximum_filter(full,5),5)
    join = (close & ~full & ndi.maximum_filter(unknown,5) &
            ndi.maximum_filter(cover[region],5) & ndi.maximum_filter(fg,7))
    unknown |= join
    details['bridged'] = int((unknown & ~hidden[region]).sum())
    restored = hidden.copy()
    restored[region] = unknown
    if not unknown.any():
        return estimate, restored, details
    prev = np.asarray(estimate)[region].astype(np.float32)
    base = np.asarray(plate)[region].astype(np.float32)
    donor = _surface(original,fg,unknown)
    bands = _bands(original,fg,unknown)
    weights = np.where(support[unknown],.14,.74).astype(np.float32)
    if bands is not None:
        good,rows=bands
        donor[good] = rows[good]
        weights[good] = np.where(support[unknown][good],.38,.95)
        details['bands']=int(good.sum())
    # Estimate the plate-to-source offset just inside the visible boundary.
    # Restrict correction to unknown pixels, leaving source texture unchanged.
    prev[fg] = base[fg]
    mix = _tone_lock(prev, original, fg, unknown)
    mix[unknown] += weights[:,None]*(donor-mix[unknown])
    mix[replace] = border[replace]
    result = np.array(estimate)
    result[region][unknown] = np.clip(np.rint(mix[unknown]),0,255).astype('uint8')
    result[visible] = np.asarray(source)[visible]
    details['repainted'] = int(unknown.sum())
    return Image.fromarray(result), restored, details


def contact_mask(image, selection):
    """Propose connected cast-shadow fragments on a lighter support surface."""
    mask = np.asarray(selection)>16
    if not mask.any():
        return selection, 0
    x,y,r,b = Image.fromarray(mask).getbbox()
    h,w = mask.shape
    width, height = r-x, b-y
    if min(width,height)<48:
        return selection, 0
    radius = min(160, round(min(width,height)*.25))
    roi = np.s_[max(0, b-radius*2):min(h,b+radius),max(0,x-radius):min(w,r+radius)]
    cut = mask[roi]
    rgb = np.asarray(image)[roi][:,:,:3].astype(np.float32)
    tone = np.mean(rgb, axis=2)
    outside = ~ndi.maximum_filter(cut, 7)
    candidates = np.zeros_like(cut)
    for row in range(len(cut)):
        values = tone[row,outside[row]]
        if values.size<20:
            continue
        high = np.percentile(values, 88)
        if high<86:
            continue
        candidates[row] = (tone[row] < high*.59) & (np.ptp(rgb[row],axis=1)<high*.34)
    # Search below each occupied column, not on the sides of vertical objects.
    yy = np.arange(len(cut))[:, None]
    floor = np.max(yy*cut, axis=0)
    bottom = ndi.maximum_filter1d(floor, max(3,radius//3))
    zone = (bottom>0) & (yy>=bottom-6) & (yy<=bottom+radius)
    candidates &= ~cut & ndi.maximum_filter(zone, (3, radius+1))
    # A textured dark surface is unreliable shadow evidence.
    edge = np.hypot(*np.gradient(ndi.gaussian_filter(tone, 1.1)))
    if not candidates.any() or np.median(edge[candidates]) > 4:
        return selection, 0
    labels, count = ndi.label(candidates, structure=np.ones((3,3)))
    if not count:
        return selection, 0
    near = ndi.maximum_filter(cut, 13)
    accepted = np.zeros_like(cut)
    for k, sl in enumerate(ndi.find_objects(labels),1):
        sy,sx = sl
        if sy.stop-sy.start < 6 or sx.stop-sx.start < max(8,width*.028):
            continue
        bit = labels[sl]==k
        if bit.sum()<max(36,width*.22) or (bit & near[sl]).sum()<8:
            continue
        if (bit & zone[sl]).sum()<.28*bit.sum():
            continue
        accepted[sl] |= bit
    if not accepted.any() or accepted.sum() > .32*mask.sum():
        return selection, 0
    # Close pinholes inside shadows and repair a small contact boundary.
    accepted = ndi.minimum_filter(ndi.maximum_filter(accepted, 13), 9) & ~cut
    # A thin highlighted gap between two contact shadows can be mirrored
    # back as a vertical ghost. Fill small enclosed gaps below the object.
    enclosed = ndi.binary_fill_holes(cut | accepted) & ~cut & ~accepted
    if enclosed.any():
        ids, _ = ndi.label(enclosed)
        sizes = np.bincount(ids.ravel())
        small = enclosed & (sizes[ids] < mask.sum()*.035)
        touched = np.unique(ids[small & ndi.maximum_filter(accepted, 9)])
        accepted |= small & np.isin(ids,touched[touched!=0])
    out = np.array(selection)
    out[roi][accepted] = 255
    return Image.fromarray(out), int(accepted.sum())


def _ground_outliers(rgb, selection, contact):
    """Suppress isolated colour spikes in the repair of a uniform support."""
    if not contact.any():
        return 0
    repaired = np.zeros_like(selection)
    for y in np.flatnonzero(contact.any(1)):
        clear = ~ndi.maximum_filter1d(selection[y], 41)
        if clear.sum()<48:
            continue
        donor = rgb[y,clear]
        tone = np.median(donor,axis=0)
        if np.percentile(abs(donor-tone).mean(1),80)>19:
            continue
        area = selection[y] & ndi.maximum_filter1d(contact[y], 91)
        if area.sum()<64:
            continue
        delta = abs(rgb[y]-tone).mean(1)
        if np.median(delta[area])>15:
            continue
        repaired[y] = area & ((delta>19)|(np.ptp(rgb[y]-tone,axis=1)>24))
    if not repaired.any():
        return 0
    # A confident patch has intact support on both sides. Preserve its grain.
    for y in np.flatnonzero(repaired.any(1)):
        targets=np.flatnonzero(ndi.maximum_filter1d(repaired[y], 21) & selection[y])
        candidates=np.flatnonzero(~ndi.maximum_filter1d(repaired[y], 49))
        candidates=candidates[selection[y,candidates]]
        if not len(candidates):
            continue
        left=np.searchsorted(candidates,targets[0])
        if left>len(targets):
            rgb[y,targets]=rgb[y,candidates[left-len(targets):left]]
        elif len(candidates)-left>len(targets):
            rgb[y,targets]=rgb[y,candidates[left:left+len(targets)]]
        else:
            rgb[y,targets]=rgb[y,np.resize(candidates,len(targets))]
    return int(repaired.sum())


def finish_background(source, filled, mask, original_mask, margin):
    """Transfer local detail only, from fully opaque patches outside the edit."""
    from scipy.spatial import cKDTree
    gate = np.asarray(mask)>16
    roi = _bounds(gate, 144)
    gate = gate[roi]
    h,w=gate.shape
    if h*w>2400000 or min(h,w)<64:
        return filled, {}
    contact=gate & (np.asarray(original_mask)[roi]<=16)
    rgb=np.asarray(filled)[roi][:,:,:3].astype(np.float32)
    spikes=_ground_outliers(rgb,gate,contact)
    src=np.asarray(source)[roi]
    # Compare patches by colour, luminance gradients and proximity. Overlap
    # complementary windows to avoid abrupt seams across donor patches.
    width=10
    size=2*width+1
    forbidden=ndi.maximum_filter(gate,2*min(40,max(0,int(margin)))+15)|(src[:,:,3]<250)
    donor=~ndi.maximum_filter(forbidden,size)
    donor[:width]=donor[-width:]=False
    donor[:,:width]=donor[:,-width:]=False
    sy,sx=np.where(donor[::4,::4])
    sy*=4
    sx*=4
    inside=ndi.maximum_filter(gate,size)
    inside[:width]=inside[-width:]=False
    inside[:,:width]=inside[:,-width:]=False
    dy,dx=np.where(inside[::width,::width])
    dy*=width
    dx*=width
    count=0
    # For very large holes the same few donors recur at the window stride,
    # leaving a grid. Keep the model texture and the separate contact repair.
    if gate.mean() < .5 and len(sy)>=48 and 0<len(dy)<6500:
        luma=rgb.mean(2)
        detail=luma-ndi.gaussian_filter(luma,1.3)
        energy=ndi.uniform_filter(abs(detail),size)
        mean=ndi.uniform_filter(rgb,(size,size,1))
        gy,gx=np.gradient(ndi.gaussian_filter(luma,4))
        def features(y,x):
            return np.column_stack((mean[y,x], y*.11,x*.07,gy[y,x]*2,gx[y,x]*2))
        tree=cKDTree(features(sy,sx))
        dist,idx=tree.query(features(dy,dx))
        window=np.outer(np.hanning(size),np.hanning(size)).astype(np.float32)
        correction=np.zeros_like(luma)
        for y,x,cost,j in zip(dy,dx,dist,idx):
            if cost>50:
                continue
            u,v=sy[j],sx[j]
            want, have=energy[u,v],energy[y,x]
            if want<2 or have>=.90*want:
                continue
            block=np.s_[u-width:u+width+1,v-width:v+width+1]
            texture=detail[block]
            # Do not copy a strong isolated contour, e.g. a nearby object.
            if (np.max(abs(texture))>7.5*want or
                    abs(mean[u,v]-mean[y,x]).mean()>18):
                continue
            gain=min(.88,np.sqrt(max(0.,1-(have/want)**2)))
            correction[y-width:y+width+1,x-width:x+width+1]+=window*gain*texture
            count+=1
        rgb += correction[:,:,None]
    result=np.array(filled)
    result[roi][:,:,:3][gate]=np.rint(rgb[gate]).clip(0,255).astype('uint8')
    return Image.fromarray(result),dict(texturePatches=count, outliers=spikes)
