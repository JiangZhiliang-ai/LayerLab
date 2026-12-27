"""Small view changes with parallax, after a plausible global alignment."""
import numpy as np
from scipy import ndimage as ndi
from scipy.spatial import cKDTree


def _sample(image, coordinates):
    return ndi.map_coordinates(image, coordinates, order=1, prefilter=False)


def _anchors(gray, measured, ref, valid, radius, search):
    """Find distinctive, locally unique patches wholly inside measured material."""
    size = 2*radius+1
    def smooth(t):
        return ndi.uniform_filter(t, size)
    # Smooth only training pixels. Even the corner detector must be
    # independent of the missing region and the comparison blocks.
    mass = ndi.gaussian_filter(measured.astype(np.float32), .85)
    signal = ndi.gaussian_filter(np.where(measured, gray, 0.), .85)
    gy,gx = np.gradient(signal/np.maximum(1e-6,mass))
    a,b,c = smooth(gy*gy),smooth(gy*gx),smooth(gx*gx)
    strength = (a+c-np.hypot(a-c, 2*b))*.5
    good = ndi.minimum_filter(measured, size, mode='constant')
    strength[~good] = 0
    y,x = np.nonzero((strength>9.) & (strength == ndi.maximum_filter(strength, size-4)))
    if len(y) < 35:
        return
    # Keep an upper bound on the correlation volume, independent of resolution.
    select = np.argsort(-strength[y,x])[:820]
    y,x = y[select],x[select]
    mean = smooth(ref)
    dev = np.sqrt(np.maximum(1, smooth(ref*ref) - mean**2))
    reliable = ndi.minimum_filter(valid, size, mode='constant') & (dev>7)
    width = 2*search+1
    d = np.arange(-radius,radius+1)
    padded = np.pad(ref, radius+search)
    windows = np.lib.stride_tricks.sliding_window_view(padded, (size,size))
    candidates = np.lib.stride_tricks.sliding_window_view(np.pad(dev,search,constant_values=1), (width,width))
    support = np.lib.stride_tricks.sliding_window_view(np.pad(reliable,search), (width,width))
    blocks = np.lib.stride_tricks.sliding_window_view(windows,(width,width),axis=(0,1))
    peaks = []
    for i in range(0,len(y),16):
        yy,xx = y[i:i+16],x[i:i+16]
        t = gray[yy[:,None,None]+d[:,None],xx[:,None,None]+d[None,:]]
        t -= t.mean((1,2),keepdims=True)
        norm = t.std((1,2))*size**2
        score = np.einsum('ijk,ijklm->ilm',t,blocks[yy,xx])
        score /= candidates[yy,xx] * np.maximum(norm[:,None,None],1.)
        score[~support[yy,xx]] = -1
        for u,v,m in zip(yy,xx,score):
            k,l = np.unravel_index(m.argmax(),m.shape)
            if m[k,l] < .91 or min(k,l)<1 or max(k,l)>=width-1:
                continue
            # A repeating tile or a blank ridge gives several equal peaks.
            other = m.copy()
            other[max(0,k-2):k+3,max(0,l-2):l+3] = -1
            if m[k,l]-other.max()<.047:
                continue
            def vertex(left,mid,right):
                return .5*(right-left)/max(1e-6, 2*mid-left-right)
            dy = k-search+vertex(*m[k-1:k+2,l])
            dx = l-search+vertex(*m[k,l-1:l+2])
            peaks.append((u,v,dy,dx))
    if len(peaks)>=28:
        return np.array(peaks,dtype=float)


def _field(matches, shape, span):
    """Use neighboring displacements, discounting isolated mismatches."""
    p = matches[:,:2]
    shifts = matches[:,2:]
    _,ix = cKDTree(p).query(p, k=7)
    spread = np.linalg.norm(shifts-np.median(shifts[ix[:,1:]],axis=1),axis=1)
    keep = spread < max(2.7, span*.008)
    p, shifts = p[keep], shifts[keep]
    if len(p)<24 or (np.ptp(p,axis=0)<.4*np.asarray(shape)).any():
        return
    tree = cKDTree(p)
    step = max(3,int(span/110))
    grid = np.mgrid[0:shape[0]+step:step,0:shape[1]+step:step]
    dist,ix = tree.query(grid.transpose(1,2,0),k=12)
    weight = 1/(dist**2+(step*1.45)**2)**1.58
    field = np.sum(shifts[ix]*weight[...,None],axis=2)/weight.sum(2)[...,None]
    field = ndi.gaussian_filter(field,(.8,.8,0))
    def displace(coords):
        grid_coords = np.asarray(coords,dtype=float)/step
        return tuple(axis+_sample(f, grid_coords) for axis,f in zip(coords,field.transpose(2,0,1)))
    return displace, p


def verified_warp(photo, measured, donor, distance, project, params, scale):
    """A second chance only if the remaining measured area confirms the warp."""
    h,w = measured.shape
    span = min(h,w)
    if span<115 or h*w>2400000 or measured.sum()<5500 or not .6<scale<1.7:
        return
    radius = int(np.clip(round(span/95),4,8))
    search = int(np.clip(round(.024*span),5,13))
    coords = project(params,np.indices((h,w),dtype=np.float32))
    gray = photo.mean(2)
    ref = _sample(donor.mean(2),coords)
    valid = _sample(distance,coords)*scale>1
    # Reserve spatial blocks the local matcher never sees. Check alignment on
    # these before trusting displacements across an occluder.
    y,x = np.ogrid[:h,:w]
    tile = radius*5
    reserved = ((y//tile+2*(x//tile))%5==0)
    anchors = _anchors(gray, measured & ~reserved, ref, valid, radius, search)
    if anchors is None:
        return
    field = _field(anchors,(h,w),span)
    if field is None:
        return
    shift, controls = field
    def warp(p, points):
        return project(p,shift(points))
    ys,xs = np.nonzero(reserved & measured)
    if len(xs)<950:
        return
    subset = np.linspace(0,len(xs)-1,min(5200,len(xs)),dtype=int)
    points = ys[subset],xs[subset]
    before,after = project(params,points),warp(params,points)
    paired = (_sample(distance,before)*scale>1.5) & (_sample(distance,after)*scale>1.5)
    if paired.mean()<.83:
        return
    observed = photo[points][paired]
    def compare(coords):
        values = np.stack([_sample(d,coords)[paired] for d in donor.transpose(2,0,1)],1)
        delta = np.median(observed-values,axis=0)
        err = abs(observed-values-delta).mean(1)
        a,b = observed.mean(1),values.mean(1)
        corr = float(np.mean((a-a.mean())*(b-b.mean()))/max(1,a.std()*b.std()))
        return np.median(err), np.minimum(err,40.).mean(), corr, delta
    before_med, before_mean, before_corr,_ = compare(before)
    median, mean, corr, offset = compare(after)
    if (np.max(abs(offset))>22 or corr<.87 or median>7.5 or mean>before_mean*.86
            or median>before_med or corr<before_corr):
        return
    return warp,offset,dict(localMatches=len(controls),localError=round(float(median),2),
                            localCorrelation=round(corr,3))


def trim_extension(visible, hidden, cover, outside, guide):
    """Remove a bulky invented overhang, never an inner hole or a thin join."""
    empty = np.zeros_like(hidden)
    excess = hidden & outside & ndi.maximum_filter(cover,5)
    radius = int(np.clip(.016*min(hidden.shape),4,12))
    core = ndi.distance_transform_edt(excess) > radius
    if not core.any():
        return empty
    full = visible | hidden | guide
    exterior = ~ndi.binary_fill_holes(full & ~excess)
    label, _ = ndi.label(excess & exterior, np.ones((3,3)))
    trim = excess & exterior & np.isin(label,np.unique(label[core & exterior]))
    trim &= ~visible & ~guide
    if trim.sum() > .5*hidden.sum():
        return empty
    before,_ = ndi.label(full,np.ones((3,3)))
    after,_ = ndi.label(full & ~trim,np.ones((3,3)))
    # Reject a cut between two substantial measured areas. A few exposed
    # fringe samples can be isolated but must never be deleted.
    size = np.bincount(after[visible])
    strong = np.flatnonzero(size > max(12, radius**2))
    if len(strong):
        parents = np.zeros(len(size), dtype=before.dtype)
        parents[after[visible]] = before[visible]
        if len(np.unique(parents[strong])) != len(strong):
            return empty
    isolated = hidden & ~trim & ~guide & np.isin(before,np.unique(before[visible])) & ~np.isin(after,np.unique(after[visible]))
    if isolated.sum()>.04*hidden.sum() or np.any(isolated & ~ndi.maximum_filter(cover,7)):
        return empty
    return trim | isolated


def measured_join(near, visible, guide, project, params, distance, scale, photo, donor, offset):
    """Close a narrow missed seam using only exposed source pixels."""
    empty = np.zeros_like(visible)
    y,x = np.nonzero(near)
    if not len(x):
        return empty
    coords = project(params,(y,x))
    inside = _sample(distance,coords)*min(scale,1.)>.9
    y,x = y[inside],x[inside]
    if not len(x):
        return empty
    sy,sx = coords[0][inside],coords[1][inside]
    best = np.full(len(x), 255.)
    for dy,dx in ((0,0),(-1,0),(1,0),(0,-1),(0,1)):
        uv = (sy+dy,sx+dx)
        valid = _sample(distance,uv)>.45
        rgb = np.stack([_sample(c,uv) for c in donor.transpose(2,0,1)],1)
        err = abs(rgb+offset-photo[y,x,:3]).mean(1)
        best[valid] = np.minimum(best[valid],err[valid])
    hit = np.zeros_like(visible)
    hit[y,x] = best<19
    # Both edges must touch the same component. A close colour alone is insufficient.
    labels,_ = ndi.label(hit,np.ones((3,3)))
    anchors = np.intersect1d(labels[ndi.maximum_filter(visible,3)],labels[ndi.maximum_filter(guide,3)])
    filled = hit & np.isin(labels,anchors)
    if filled.sum()>max(32,guide.sum()*.12):
        return empty
    return filled
