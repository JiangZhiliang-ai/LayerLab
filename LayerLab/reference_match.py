"""Register a deliberately selected same-object cutout against measured pixels.

Only the known part of the target participates in the photometric fit. Interior
holes in a partial reference never erase the inferred image.
"""
import math
import numpy as np
from PIL import Image
from scipy import ndimage as ndi
from scipy.optimize import least_squares

MISMATCH = '参考图和可见部分对不上。请换用同一物件、相近角度的透明图层。'


def _signed(mask):
    # Pixel centres are half a pixel inside or outside the contour.
    area = np.pad(mask, 2)
    return (ndi.distance_transform_edt(area) - ndi.distance_transform_edt(~area)
            + np.where(area, -.5, .5))[2:-2, 2:-2].astype(np.float32)


def _sample(mask, count):
    y, x = np.nonzero(mask)
    if len(x) > count:
        at = np.linspace(0, len(x)-1, count, dtype=int)
        y, x = y[at], x[at]
    return y, x


def _box(mask):
    bounds = Image.fromarray(mask).getbbox()
    if not bounds:
        raise ValueError(MISMATCH)
    x, y, r, b = bounds
    return np.array([(y+b-1)*.5, (x+r-1)*.5]), np.array([b-y, r-x], float)


def _project(params, points, center, dims, dest, extent):
    """Inverse map from target pixel centres to the reference, in (row,col)."""
    ty, tx, angle, logy, logx = params
    c, s = np.cos(angle), np.sin(angle)
    y = (points[0] - center[0]) / dims[0]
    x = (points[1] - center[1]) / dims[1]
    return (dest[0]+extent[0]*(ty+np.exp(logy)*(c*y-s*x*dims[1]/dims[0])),
            dest[1]+extent[1]*(tx+np.exp(logx)*(c*x+s*y*dims[0]/dims[1])))


def _at(arr, coords, outside=0.):
    return ndi.map_coordinates(arr, coords, order=1, mode='constant',
                               cval=outside, prefilter=False)


def _gaussian(arr, sigma, mask):
    m = mask.astype(np.float32)
    return ndi.gaussian_filter(arr*m, sigma)/np.maximum(.001, ndi.gaussian_filter(m, sigma))


def _rail(mask):
    """Fit a dominant side despite an occluded corner or stray mask whisker."""
    h,w = mask.shape
    y = np.flatnonzero(mask.any(1))
    x = mask.argmax(1)[y]
    candidate = x <= x.min()+.20*w
    if candidate.sum()<24:
        return
    u,v = y[candidate],x[candidate]
    sample = np.linspace(0,len(u)-1,min(36,len(u))).astype(int)
    a,b = np.triu_indices(len(sample),1)
    a,b = sample[a],sample[b]
    distance = u[b]-u[a]
    slopes = (v[b]-v[a])/distance
    ok = (distance>.13*len(y)) & (abs(slopes)<.23)
    if not ok.any():
        return
    slope = slopes[ok]
    bias = v[a[ok]]-u[a[ok]]*slope
    threshold = max(1.4,min(4.,w*.005))
    errors = abs(slope[:,None]*u+bias[:,None]-v)
    k = np.argmax(np.sum(np.maximum(0.,1-(errors/threshold)**2),axis=1))
    keep = errors[k]<threshold
    if keep.sum()<max(18,.21*len(y)):
        return
    line = np.polyfit(u[keep],v[keep],1)
    return line,keep.sum()/len(y)


def _corners(mask):
    center,dims = _box(mask)
    if min(dims)<85 or mask.sum()<.63*np.prod(dims):
        return
    sides = []
    for m in (mask,mask[:,::-1],mask.T,mask.T[:,::-1]):
        result = _rail(m)
        if not result:
            return
        sides.append(result)
    if sum(s[1]>.54 for s in sides)<3:
        return
    (a,b),(c,d),(e,f),(g,h) = [s[0] for s in sides]
    corners = []
    for p,q in ((a,b),(-c,mask.shape[1]-1-d)):
        for r,s in ((e,f),(-g,mask.shape[0]-1-h)):
            y = (r*q+s)/(1-r*p)
            corners.append((y,p*y+q))
    corners = np.asarray(corners)
    span = np.ptp(corners,axis=0)/dims
    if (span<.81).any() or (span>1.20).any() or (abs(corners-center)/dims<.18).any():
        return
    return corners


def _flat_map(full,valid):
    """Homography from independently supported rails, not from missing corners."""
    a,b = _corners(full),_corners(valid)
    if a is None or b is None:
        return
    rows = []
    for (y,x),(v,u) in zip(a,b):
        rows.extend(((y,x,1,0,0,0,-y*v,-x*v),(0,0,0,y,x,1,-y*u,-x*u)))
    try:
        m = np.linalg.solve(rows,b.ravel())
    except np.linalg.LinAlgError:
        return
    def at(_p,coords):
        y,x = coords
        bottom = m[6]*y+m[7]*x+1.
        return ((m[0]*y+m[1]*x+m[2])/bottom,(m[3]*y+m[4]*x+m[5])/bottom)
    return at


def _fit(photo, visible, full, cover, donor, valid):
    """Fit translation, rotation and two scales with robust losses at two scales."""
    center, dims = _box(full)
    dest, extent = _box(valid)
    if min(*dims, *extent) < 28 or max(dims/extent) > 6:
        raise ValueError(MISMATCH)
    if abs(math.log((dims[0]/dims[1])/(extent[0]/extent[1]))) > .58:
        raise ValueError(MISMATCH)
    # The occluder boundary is not part of the rear object's silhouette.
    exposed = ~ndi.maximum_filter(cover, 7)
    edges = full & ~ndi.minimum_filter(full, 3, mode='constant') & visible & exposed
    inset = ndi.minimum_filter(visible & exposed, 5, mode='constant')
    if edges.sum() < 28 or inset.sum() < max(220, full.sum()*.064):
        raise ValueError('可匹配的轮廓太少，请扩大后层选区或换一张参考图。')
    boundary = _sample(edges, 530)
    interior = _sample(inset, 1150)
    distance = _signed(valid).astype(np.float64)
    scale = np.mean(dims/extent)
    photo_gray = photo.mean(2)
    donor_gray = donor.mean(2)
    radius = np.clip(min(dims)/170, .7, 4.0)
    limit = np.array([.23,.23,.38,.32,.32])
    params = np.zeros(5, dtype=float)

    def at(p, coords):
        return _project(p, coords, center, dims, dest, extent)

    # Initial contour match is independent of texture. Dense grey values are
    # introduced after the outline is close to reduce local minima.
    def shape(p):
        yy, xx = at(p, boundary)
        # Remain differentiable when moving a point back from outside the raster.
        cy, cx = yy.clip(0, distance.shape[0]-1), xx.clip(0, distance.shape[1]-1)
        d = _at(distance, (cy, cx)) - np.hypot(yy-cy, xx-cx)
        return np.r_[d*scale-.55, p*12]
    def optimize(fn, p, tol):
        return least_squares(fn, p, bounds=(-limit,limit), loss='soft_l1',
                             f_scale=tol, max_nfev=28, ftol=1e-5, xtol=1e-5).x
    params = optimize(shape, params, 2*radius)
    for blur in (2.5*radius, .8*radius):
        target = _gaussian(photo_gray, blur, visible)[interior].astype(float)
        ref = _gaussian(donor_gray, max(.65,blur/scale), valid).astype(float)

        def residual(p):
            coords = at(p, interior)
            conf = np.clip((_at(distance, coords)*scale-1)/3, 0, 1)
            error = _at(ref, coords) - target
            # A bounded exposure offset avoids attracting the fit to a bright rim.
            shift = np.clip(np.median(error), -10, 10)
            return np.r_[shape(p), (error-shift)*conf*radius*.27]

        params = optimize(residual, params, 1.65*radius)
    # Align the printed pattern too. A silhouette alone can fit a frame very
    # well while being several pixels off at the centre of the artwork.
    detail = (_gaussian(photo_gray, .8*radius, visible)
              - _gaussian(photo_gray, 3.*radius, visible))
    marks = _sample(ndi.minimum_filter(inset,5) & (abs(detail)>2.5), 1400)
    if len(marks[0]) >= 110:
        high = (_gaussian(donor_gray, max(.65,.8*radius/scale), valid)
                - _gaussian(donor_gray, max(1.5,3.*radius/scale), valid)).astype(float)
        target_detail = detail[marks].astype(float)
        def align(p):
            coords = at(p, marks)
            conf = np.clip((_at(distance, coords)*scale-2)/3,0,1)
            shift = _at(high, coords)-target_detail
            return np.r_[residual(p), shift*conf*radius*.5]
        params = optimize(align, params, 2*radius)
    # An incomplete cutout's inner edge can be mistaken for the entire outside
    # border. Compare the two maps on visible pixels, never in the covered area.
    plane = _flat_map(full,valid)
    projective = False
    if plane:
        on_surface = _sample(inset,3600)
        def cost(project):
            coords = project(params,on_surface)
            paired = _at(distance,coords)*scale>1
            err = abs(_at(donor_gray,coords)-photo_gray[on_surface])
            # Downweight holes in the reference. Do not prefer a zoom that
            # merely increases coverage by stretching an incomplete print.
            return np.mean(np.where(paired, np.minimum(err,35),12.))
        if cost(plane)<cost(at)*1.04:
            at = plane
            projective = True
    border_err = np.abs(shape(params)[:-5])
    median = float(np.median(border_err))
    coords = at(params, interior)
    paired = _at(distance, coords)*scale > 1.5
    if paired.mean() < .56 or median > max(3.8, .025*min(dims)):
        raise ValueError(MISMATCH)
    target = photo[interior][paired]
    ref = np.stack([_at(ch, coords)[paired] for ch in donor.transpose(2,0,1)], 1)
    delta = np.median(target-ref, axis=0)
    error = abs(target-ref-delta).mean(1)
    g = np.stack([target.mean(1),ref.mean(1)])
    g -= g.mean(1, keepdims=True)
    corr = float(np.mean(g[0]*g[1])/max(.1, g[0].std()*g[1].std()))
    # The local pass cannot rescue a different object or a featureless
    # surface. It needs a plausible global fit and independently checked
    # textured patches when relief makes a single transform inaccurate.
    verified = {}
    if (np.max(abs(delta))>32 or np.median(error)>17 or (error<25).mean()<.65
            or (min(g.std(1))>9 and corr<.65)
            or (min(g.std(1))>24 and corr<.9 and
                (median>1.15 or np.median(error)>6))
            or (min(g.std(1))<=9 and (median>1.6 or np.median(error)>7))):
        if (paired.mean()<.84 or corr<.69 or min(g.std(1))<=24 or
                np.max(abs(delta))>24 or np.median(error)>14):
            raise ValueError(MISMATCH)
        from reference_parallax import verified_warp
        adjustment = verified_warp(photo, inset, donor, distance, at, params, scale)
        if adjustment is None:
            raise ValueError(MISMATCH)
        at, delta, verified = adjustment
    return at, params, delta.clip(-16,16), distance, scale, dict(
        matches=int(paired.sum()), overlap=round(float(paired.mean()),4), edgeError=round(median,2),
        colorError=round(float(np.median(error)),2), correlation=round(corr,3),
        **verified, projective=projective, rotation=None if projective else round(float(np.rad2deg(params[2])),2))


def _measured_misses(photo, exposed, full, donor, project, params, distance, scale, offset):
    """Only recover original pixels independently confirmed by the aligned cutout."""
    # The segmenter may have skipped an exposed bright reflection. Do not use
    # the reference as a source of colour outside the actual occlusion.
    y,x = np.where(exposed & ~full)
    added = np.zeros_like(full)
    if len(y)<4:
        return added
    coords = project(params,(y,x))
    inside = _at(distance,coords)*min(scale,1.)>1.3
    if not inside.any():
        return added
    y,x = y[inside],x[inside]
    coords = (coords[0][inside],coords[1][inside])
    predicted = np.stack([_at(channel,coords) for channel in donor.transpose(2,0,1)],1)
    delta = abs(predicted+offset-photo[y,x,:3])
    close = (delta.mean(1)<9)&(delta.max(1)<20)
    added[y[close],x[close]] = True
    # Require coherent support, and connectivity to the existing target.
    clean = ndi.binary_opening(added,np.ones((3,3)))
    labels,_ = ndi.label(full | added,np.ones((3,3)))
    added &= np.isin(labels,np.intersect1d(labels[full],labels[clean]))
    if added.sum()>.2*full.sum():
        added[:] = False
    return added


def recover(rgb, visible, hidden, cover, estimate, reference, photo, exposed):
    """Only take donor pixels inside the occlusion, never across a transparent gap."""
    alpha = reference.getchannel('A')
    if alpha.getextrema()[0] >= 128:
        raise ValueError('请选择已抠出背景的透明 PNG，可先在工作台框选物件并保存单层。')
    rect = alpha.point(lambda a: 255 if a >= 128 else 0).getbbox()
    if not rect:
        raise ValueError('参考图没有可用的物件。')
    reference = reference.crop(rect)
    reference.thumbnail((1600,1600), Image.Resampling.LANCZOS)
    raw = np.array(reference)
    valid = raw[:,:,3]>=196
    if valid.sum()<600:
        raise ValueError('参考层太小或过于透明，请换用更完整的物件。')
    donor = raw[:,:,:3].astype(np.float32)
    full = visible | hidden
    at, params, offset, distance, scale, info = _fit(rgb,visible,full,cover,donor,valid)

    # Match optical softness at the same coordinates on the *visible* side.
    # Compare more than one blur radius so sharp legible details are not
    # softened just because a different part of the layer is smooth.
    compare = _sample(ndi.minimum_filter(visible,9,mode='constant'), 3800)
    pos = at(params, compare)
    common = (_at(distance,pos)*scale>4)
    base_sigma = min(6, .46/scale) if scale<.9 else 0.
    sigma = base_sigma
    if common.sum() >= 180:
        source = rgb[compare][common].mean(1)
        gray = donor.mean(2)
        losses = []
        for k in (0., .65, 1.05, 1.55):
            blur = min(7, math.hypot(k/scale,base_sigma))
            plane = _gaussian(gray,blur,valid) if blur else gray
            error = _at(plane,pos)[common]-source+offset.mean()
            losses.append((np.mean(np.minimum(np.abs(error),35.))+.19*k,blur))
        sigma = min(losses)[1]
    if sigma:
        donor = np.stack([_gaussian(c,sigma,valid) for c in donor.transpose(2,0,1)], 2)
    info['blur'] = round(sigma*scale,2)
    # Keep incomplete references as colour guides. Local parallax matches have
    # a separate overhang test because the alignment varies across the image.
    from material_context import uniform_tone
    silhouette = (info['overlap']>.92 and info['colorError']<2 and
                  info['edgeError']<1.5 and uniform_tone(rgb,visible,hidden) and
                  uniform_tone(donor,valid,None))
    exact = silhouette or (info['overlap']>.97 and info['correlation']>.96
                           and info['colorError']<3.2 and info['edgeError']<.95)
    reach = int(np.clip(.10*min(full.shape), 3, 36))
    # Include a narrow *blended* rim in the same way as the main pass when
    # filling a missed area. Exposed clean pixels never enter the donor mask.
    localized = bool(info.get('localMatches'))
    rim = ~exposed & (photo[:,:,3]>0) & ndi.maximum_filter(cover,5) if exact or localized else False
    candidate = hidden | (~visible & (cover|rim) & ndi.maximum_filter(hidden, reach*2+1))
    y, x = np.where(candidate)
    coords = at(params, (y,x))
    # An incomplete reference is allowed. Do not copy its edge halo.
    yy,xx = coords
    cy,cx = yy.clip(0,distance.shape[0]-1),xx.clip(0,distance.shape[1]-1)
    clearance = (_at(distance,(cy,cx))-np.hypot(yy-cy,xx-cx))*min(scale,1.)
    safe = clearance > (.08 if exact else (.42 if localized else 1.15))
    trim = np.zeros_like(hidden)
    if exact:
        outside = np.zeros_like(visible)
        outside[y,x] = clearance < -.6
        # Never carve holes inside a solid region, or remove visible material.
        trim = outside & cover & hidden & ~ndi.binary_fill_holes(full & ~outside)
        if trim.sum() > (.4 if silhouette else .25)*hidden.sum():
            trim[:] = False
    elif localized:
        outside = np.zeros_like(hidden)
        outside[y,x] = clearance < -max(.85, min(2., .5*info['edgeError']))

    y, x = y[safe], x[safe]
    if len(y)<max(64, .035*hidden.sum()):
        raise ValueError('参考层也缺少这部分，未套用。请换用露出更多细节的图层。')
    values = np.stack([_at(c,(coords[0][safe],coords[1][safe]))
                       for c in donor.transpose(2,0,1)],1)
    guide = np.zeros_like(visible)
    guide[y,x] = True
    # Do not join an isolated reference island in an unrelated area.
    labels, _ = ndi.label(full|guide, np.ones((3,3)))
    keep = np.isin(labels[y,x],np.unique(labels[hidden]))
    y, x, values = y[keep], x[keep], values[keep]
    if not len(y):
        raise ValueError(MISMATCH)
    guide[:] = False
    guide[y,x] = True
    if localized:
        from reference_parallax import trim_extension
        trim = trim_extension(visible, hidden, cover, outside, guide)
    proposal = estimate.copy()
    # Blend *illumination* and mask boundaries for partial matches, not the
    # interior of the recovered texture. A near-identical cutout should never
    # be blended with the stretch artefacts that it is meant to replace.
    inserted = np.clip(values+offset,0,255)
    if not exact:
        depth = ndi.distance_transform_edt(guide)[y,x]
        strength = np.clip(depth/(2.5 if localized else 6),0,1)
        strength = strength*strength*(3.-2.*strength)
        strength[~hidden[y,x]] = 1
        inserted = estimate[y,x]+strength[:,None]*(inserted-estimate[y,x])
    proposal[y,x] = inserted
    measured = np.zeros_like(full)
    if exact:
        measured = _measured_misses(photo, exposed, full|guide, donor, at, params, distance, scale, offset)
    elif localized:
        from reference_parallax import measured_join
        near = exposed & ~full & ~guide & ndi.maximum_filter(guide,11) & ndi.maximum_filter(visible,11)
        measured = measured_join(near, visible, guide, at, params, distance, scale, photo, donor, offset)
    info.update(used=int(guide.sum()), added=int((guide&~hidden).sum()), trimmed=int(trim.sum()),
                measured=int(measured.sum()))
    return proposal, (hidden|guide)&~trim, guide, measured, info
