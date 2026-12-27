"""Estimate missing surface detail from the selected object only."""
import numpy as np
from scipy import ndimage as ndi


def uniform_tone(rgb, visible, hidden, estimate=None):
    """Constrain a flat colour field, such as a silhouette, to its measured tones."""
    known = ndi.minimum_filter(visible,9,mode='constant')
    if known.sum()<500:
        return False
    lo,hi = np.percentile(rgb[known],[5,95],axis=0)
    if np.max(hi-lo)>18:
        return False
    if estimate is not None:
        # Suppress broad out-of-palette smears, without making flat surfaces
        # absolutely constant or changing the matte.
        centre = np.median(rgb[known],axis=0)
        span = np.maximum(hi-lo,6.)
        estimate[hidden] = centre + .7*span*np.tanh((estimate[hidden]-centre)/(.7*span))
    return True


def _side(rgb, visible, hidden, estimate):
    """Continue a straight frame in coordinates relative to its outside edge."""
    h,w = visible.shape
    y = np.arange(h)
    full = visible|hidden
    start = full.argmax(1)
    good = visible[y,start] & (start<.22*w) & (full.sum(1)>.62*w)
    rows = np.nonzero(good)[0]
    if len(rows)<max(24,.20*h):
        return 0
    # A few protruding mask pixels must not bend a long straight side.
    for tolerance in (3.,1.8,1.25):
        slope,offset = np.polyfit(rows,start[rows],1)
        line = y*slope+offset
        rows = rows[np.abs(start[rows]-line[rows])<tolerance]
        if len(rows)<max(22,.18*h) or np.ptp(rows)<.29*h:
            return 0
    if abs(slope)>.21 or np.std(start[rows]-line[rows])>.72:
        return 0
    width = min(46,int(.16*w))
    # Use only supported profiles, *never* the foreground through missing RGB.
    j = np.arange(width)
    cols = start[rows,None]+j
    ok = visible[rows[:,None],cols].all(1)
    rows = rows[ok]
    if len(rows)<max(12,.12*h):
        return 0
    profiles = rgb[rows[:,None],cols[ok]]
    profile = np.median(profiles,0)
    variation = np.median(abs(profiles-profile),0).mean(1)
    if np.ptp(profile[:width//2].mean(1))<20 or np.median(variation)>13:
        return 0
    yy,xx = np.where(hidden)
    depth = xx-line[yy]
    use = ((depth>=-1.5)&(depth<width-1)&(abs(start[yy]-line[yy])<4)
           &(yy>h*.045)&(yy<h*.955))
    if not use.any():
        return 0
    yy,xx,d = yy[use],xx[use],depth[use]
    color = np.stack([np.interp(d,j,c) for c in profile.T],1)
    confidence = np.clip((width-d)/(.38*width),0.,1.)
    confidence *= np.clip((18-np.interp(d,j,variation))/10,.1,1.)
    estimate[yy,xx] += confidence[:,None]*(color-estimate[yy,xx])
    return len(yy)


def frame(rgb, visible, hidden, estimate):
    """Only strong, long, straight profiles support a border repair."""
    h,w = visible.shape
    if min(h,w)<84 or (visible|hidden).mean()<.76:
        return 0
    count = 0
    for transpose in (False,True):
        for step in (1,-1):
            def orient(a):
                return (a.swapaxes(0,1) if transpose else a)[:,::step]
            count += _side(*map(orient,(rgb,visible,hidden,estimate)))
    return count


def reconcile(visible, hidden, cover, prior):
    """Compare two predictions only inside a genuine occlusion.

    A large foreground-shaped extension can survive re-segmentation of the
    inpainted scene. Use the independent object completion to check it, not
    as a replacement for a completely different silhouette.
    """
    current = hidden & cover
    prediction = prior & cover
    unchanged = np.zeros_like(hidden)
    union = current | prediction
    if (union.sum() < 1000 or (current & prediction).sum() < .72*union.sum()
            or not visible.any()):
        return unchanged, unchanged

    full = visible | hidden
    # Do not create a through-hole, remove a thin contour, or shave detail
    # touching the visible silhouette. A thick unsupported exterior is suspect.
    unsupported = current & ~prediction
    outside = ~ndi.binary_fill_holes(full & ~unsupported)
    scale = max(5, round(min(full.shape)*.05))
    core = ndi.distance_transform_edt(unsupported) > scale
    labels, _ = ndi.label(unsupported, np.ones((3,3)))
    trim = unsupported & np.isin(labels, np.unique(labels[core & outside]))
    trim &= outside & ~ndi.maximum_filter(visible, 5)
    if trim.any():
        # An apparent overhang can also be a bridge to an exposed fragment.
        # Never sever a connection between two measured regions.
        before, _ = ndi.label(full, np.ones((3,3)))
        after, _ = ndi.label(full & ~trim, np.ones((3,3)))
        # A previous seam pass may have drawn a thin, entirely inferred
        # halo up to three pixels beyond the hard foreground. Remove only
        # newly isolated pieces of that halo, never measured pixels.
        lost = (hidden & ~trim & np.isin(before, np.unique(before[visible]))
                & ~np.isin(after, np.unique(after[visible])))
        trim |= lost
        if (len(np.unique(after[visible])) > len(np.unique(before[visible]))
                or np.any(lost & ~ndi.maximum_filter(current, 7))
                or lost.sum() > .025*current.sum()
                or trim.sum() > .2*current.sum()):
            trim[:] = False

    # Allow a missed notch only where the existing layer brackets it on
    # opposite sides. A spurious limb extending beyond the object fails this.
    stable = full & ~trim
    between = np.zeros_like(full)
    for axis in (0, 1):
        left = np.maximum.accumulate(stable, axis)
        right = np.flip(np.maximum.accumulate(np.flip(stable, axis), axis), axis)
        between |= left & right
    candidate = prediction & ~full
    labels, count = ndi.label(candidate, np.ones((3,3)))
    sizes = np.bincount(labels.ravel(), minlength=count+1)
    paired = np.bincount(labels[between], minlength=count+1)
    good = (sizes >= 32) & (paired >= .85*sizes)
    good[0] = False
    extra = candidate & good[labels] & between
    labels, _ = ndi.label(stable | extra, np.ones((3,3)))
    extra &= np.isin(labels, np.unique(labels[stable]))
    if extra.sum() > .10*current.sum():
        extra[:] = False
    return trim, extra


def _grain(rgb, visible, hidden, base):
    """Quilt softly overlapping residual patches by local tone and position.

    Source patches must be wholly inside the observed surface. Only bandpass
    residuals, not full RGB patches or recognizable features, are transferred.
    """
    from scipy.spatial import cKDTree
    h,w = visible.shape
    radius = int(np.clip(.035*min(h,w),5,12))
    n = radius*2+1
    known = ndi.minimum_filter(visible,n+6,mode='constant')
    if known.sum()<120:
        return 0
    sy,sx = np.where(known)
    if len(sy)>20000:
        i = np.linspace(0,len(sy)-1,20000,dtype=int)
        sy,sx = sy[i],sx[i]
    # Regularly spaced patches and nearest-neighbour reuse can emboss a
    # checker pattern on an otherwise irregular surface. Jitter both axes
    # independently. A fixed seed keeps previews reproducible.
    rng = np.random.default_rng(317)
    yy,xx = np.mgrid[radius:h-radius:radius, radius:w-radius:radius]
    jitter = max(1, radius//3)
    yy = np.clip(yy+rng.integers(-jitter,jitter+1,yy.shape),radius,h-radius-1)
    xx = np.clip(xx+rng.integers(-jitter,jitter+1,xx.shape),radius,w-radius-1)
    active = ndi.maximum_filter(hidden,2*radius+1)[yy,xx]
    yy,xx = yy[active],xx[active]
    if not len(yy):
        return 0
    # Compute the guide in the observed+predicted domain, excluding transparent RGB.
    support = (visible|hidden).astype('f')
    tone = ndi.uniform_filter(base*support[:,:,None],(n,n,1))
    tone /= np.maximum(.001,ndi.uniform_filter(support,n))[:,:,None]
    def feature(y,x):
        return np.c_[tone[y,x],y*35/h,x*35/w]
    tree = cKDTree(feature(sy,sx))
    distances,indices = tree.query(feature(yy,xx),k=[1, 3, 6, 11, 18, 30, 48, 76])
    # Keep high-contrast contours, text and strong specular highlights out of
    # the patch library. A finer seam at the edge belongs to the harmonic pass.
    tex = rgb-ndi.gaussian_filter(rgb,(2.,2.,0))
    cap = float(np.clip(np.percentile(abs(tex[known]),90),3,13))
    tex = np.clip(tex,-cap,cap)
    fine = base-ndi.gaussian_filter(base,(2.,2.,0))
    weight = np.outer(np.hanning(n),np.hanning(n)).astype('f')
    total = np.zeros((h,w),np.float32)
    grain = np.zeros_like(rgb)
    reuse = np.zeros((h,w), np.float32)
    for y,x,ids,metric in zip(yy,xx,indices,distances):
        if metric[0]>68:
            continue
        y0,x0 = y-radius,x-radius
        target = np.s_[y0:y0+n,x0:x0+n]
        prev = total[target]
        locked = visible[target]
        blend = (prev>0.12)|locked
        guide = np.where(locked[:,:,None],fine[target],
                         grain[target]/np.maximum(.01,prev[:,:,None]))
        best = np.inf
        choice = None
        for k,score in zip(ids,metric):
            a,b = sy[k]-radius,sx[k]-radius
            patch = tex[a:a+n,b:b+n]
            cost = score*.08 + reuse[sy[k],sx[k]]
            if blend.any():
                cost += np.mean(abs(guide[blend]-patch[blend]))
            if cost<best:
                best,choice,origin = cost,patch,(a,b)
        a,b = origin
        reuse[a:a+n,b:b+n] += 1.5*weight
        grain[target] += choice*weight[:,:,None]
        total[target] += weight
    used = hidden & (total>.05)
    base[used] += .9*grain[used]/total[used,None]
    return int(used.sum())


def _aligned_structure(rgb, visible, hidden, estimate):
    """Protect straight lines supported by both the object and its reconstruction.

    An extrusion from the occluder has a strong direction too. Require angular
    evidence in *both* regions before suppressing irregular texture synthesis.
    """
    def axes(image, mask):
        inside = ndi.minimum_filter(mask, 7, mode='constant')
        dy, dx = np.gradient(ndi.gaussian_filter(image.mean(2), 1.))
        strength = np.hypot(dx, dy)
        use = inside & (strength > 8.)
        if use.sum() < max(100, .015*inside.sum()):
            return ()
        direction = np.arctan2(dy[use], dx[use]) % np.pi
        hist, _ = np.histogram(direction, 72, (0., np.pi), weights=strength[use])
        density = ndi.uniform_filter1d(hist, 5, mode='wrap')*5/hist.sum()
        main = np.argmax(density)
        d = abs(np.arange(72) - main)
        other = np.argmax(density*((d>12) & (d<60)))
        # One third of edge energy near a single direction, or at least
        # one sixth near each of two distinct axes (e.g. a foreshortened grid).
        if density[other] > 1/6:
            return main, other
        return (main,) if density[main] > 1/3 else ()

    known = axes(rgb, visible)
    if not known:
        return False
    inferred = axes(estimate, hidden)
    return any(min(abs(i-j), 72-abs(i-j)) <= 5 for i in known for j in inferred)


def natural(rgb, visible, hidden, estimate, one_sided, prior=None, *, report=None):
    """Continue continuous-toned, irregular materials without stretching a rim."""
    h,w = visible.shape
    full = visible|hidden
    if (min(h,w)<70 or max(h,w)>1500 or full.mean()>.765
            or hidden.sum()<max(1250,.2*full.sum()) or visible.sum()<1600):
        return 0
    known = ndi.minimum_filter(visible,7,mode='constant')
    if known.sum()<max(650,.18*full.sum()):
        return 0
    tone = rgb.mean(2)
    fine = abs(ndi.gaussian_filter(tone,.76)-ndi.gaussian_filter(tone,2.6))
    if np.percentile(fine[known],60)<1.25:
        return 0
    dy,dx = np.gradient(ndi.gaussian_filter(tone,1.2))
    power = np.linalg.eigvalsh(np.cov([dy[known],dx[known]]))
    if power[0]<.26*power[1]:
        return 0
    if _aligned_structure(rgb, visible, hidden, estimate):
        if report is not None:
            report['linear'] = True
        return 0
    y,x = np.where(hidden)
    # Interpolate *between* visible fragments. Looking up just the single
    # closest pixel creates a discontinuity across the middle of a wide gap.
    labels,count = ndi.label(known,np.ones((3,3)))
    counts = np.bincount(labels.ravel())
    colors = np.zeros((len(y),3),np.float32)
    total = np.zeros(len(y),np.float32)
    for k in (np.argsort(-counts[1:])[:4]+1):
        if counts[k]<max(64,.025*known.sum()):
            continue
        m = labels==k
        dist,near = ndi.distance_transform_edt(~m,return_indices=True)
        d = dist[y,x]
        iy,ix = near[0,y,x],near[1,y,x]
        # Support over a wider neighbourhood as distance grows, to avoid
        # streaks. Box filters have constant cost as the window grows.
        radius = np.clip(d*.66,3,min(h,w)*.23)
        value = rgb[iy,ix].copy()
        for r in (3,7,14,28,56,112):
            keep = radius>r*.5
            if not keep.any():
                break
            n = 2*r+1
            density = ndi.uniform_filter(m.astype('f'),n,mode='constant')
            blur = ndi.uniform_filter(rgb*m[:,:,None],(n,n,1),mode='constant')
            target = blur[iy,ix]/np.maximum(1e-6,density[iy,ix,None])
            value += (target-value)*np.clip((radius-r*.5)/(.5*r),0,1)[:,None]
        weight = 1./(d+4.)**1.55
        colors += weight[:,None]*value
        total += weight
    if not np.all(total>0):
        return 0
    colors /= total[:,None]
    guide = estimate.copy()
    guide[y,x] = colors
    support = full.astype('f')
    low = ndi.gaussian_filter(guide*support[:,:,None],(3.5,3.5,0))
    colors = low[y,x]/np.maximum(1e-5,ndi.gaussian_filter(support,3.5)[y,x,None])
    # Only strongly replace a one-sided extrusion or a colour unsupported by
    # the visible material. Preserve the shading in an existing reconstruction.
    distance = abs(colors-estimate[y,x]).mean(1)
    mix = np.full(len(y),.94) if one_sided else np.clip((distance-7)/40,.06,.76)
    estimate[y,x] += mix[:,None]*(colors-estimate[y,x])
    if prior is not None:
        # PCNet-C sees the whole object. Recover low frequencies lost when
        # a straight-edge pass replicated one cross-section over a large gap.
        valid = (prior[:,:,3]>0) & hidden
        depth = ndi.distance_transform_edt(valid)
        support = np.clip(depth/6,0.,1.)
        trust = .92 if one_sided else .48
        estimate[valid] += (trust*support[valid,None])*(prior[:,:,:3][valid]-estimate[valid])
    return _grain(rgb,visible,hidden,estimate)
