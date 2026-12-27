"""Second pass on an existing rear preview. It never decodes a hidden original."""
import numpy as np
from PIL import Image
from scipy import ndimage as ndi


def _layer_bounds(layer, size):
    x, y, w, h = (layer[k] for k in ('x', 'y', 'w', 'h'))
    if (not all(type(v) is int for v in (x, y, w, h)) or x < 0 or y < 0
            or w <= 0 or h <= 0 or x+w > size[0] or y+h > size[1]):
        raise ValueError("图层尺寸不匹配，请重新框选。")
    if w*h > 2400000 or max(w, h) > 3072:
        raise ValueError("请缩小后层选区，在局部使用材质修复。")
    return (x, y, x+w, y+h)


def _smooth_samples(rgb, valid, sigma):
    m = valid.astype(np.float32)
    density = ndi.gaussian_filter(m, sigma)
    sums = ndi.gaussian_filter(rgb*m[...,None], (sigma,sigma,0))
    return sums/np.maximum(.00001,density[...,None]), density


def _diffuse(estimate, anchors, region, image, width):
    """Harmonic transition on the unknown side only, preserving internal edges."""
    if not anchors.any() or not region.any():
        return estimate
    values = estimate.copy()
    domain = anchors|region
    dist = ndi.distance_transform_edt(~anchors)
    band = region & (dist<=width)
    y,x = np.nonzero(band)
    if not len(x):
        return values
    values[anchors] = image[anchors]
    neighbours = []
    for dy,dx in ((-1,0),(1,0),(0,1),(0,-1)):
        iy=(y+dy).clip(0,len(domain)-1)
        ix=(x+dx).clip(0,domain.shape[1]-1)
        ok = domain[iy,ix]
        neighbours.append((np.where(ok,iy,y),np.where(ok,ix,x)))
    # Avoid smearing an existing line crossing the seam into the rest of the layer.
    guide = values[y,x]
    base = sum(values[pt] for pt in neighbours)*.25
    strength = .015+.16*np.clip(abs(guide-base).mean(1,keepdims=True)/20,0,1)
    for _ in range(min(42, 4*width)):
        values[y,x] = ((1-strength)*.25)*sum(values[pt] for pt in neighbours)+strength*guide
    values[~region] = estimate[~region]
    return values


def _repeat(rgb, visible, hidden, previous):
    """Transport periodic texture only when separate visible patches corroborate it."""
    from scipy.signal import fftconvolve
    h,w = visible.shape
    out = previous.copy()
    supported = np.zeros_like(hidden)
    known = ndi.minimum_filter(visible, 7, mode='constant')
    if min(w,h)<42 or known.sum()<900 or w*h>900000:
        return out, supported
    gray = rgb.mean(2)
    high = ndi.gaussian_filter(gray,.6)-ndi.gaussian_filter(gray,2.7)
    if np.percentile(abs(high[known]),75)<1.1:
        return out, supported
    # A lone border is strongly correlated along its length, but is not a
    # repeating pattern. Require detail in two independent directions.
    dy,dx = np.gradient(ndi.gaussian_filter(gray,.95))
    energies = np.linalg.eigvalsh(np.cov([dy[known],dx[known]]))
    if energies[0] < .11*energies[1]:
        return out, supported
    field = np.clip(high,-26,26)*known
    def corr(a,b):
        return fftconvolve(a,b[::-1,::-1],mode='full')
    overlap = corr(known.astype('f'),known.astype('f'))
    energy = corr(field**2,known.astype('f'))
    scores = corr(field, field)/np.sqrt(np.maximum(1,energy*energy[::-1,::-1]))
    dy,dx = np.ogrid[1-h:h,1-w:w]
    radius = np.hypot(dy,dx)
    eligible = ((overlap>max(350,.10*known.sum())) & (radius>=8)
                & (scores==ndi.maximum_filter(scores,7)) & (scores>.48))
    shifts = np.argwhere(eligible)
    if not len(shifts):
        return out, supported
    quality = np.zeros_like(gray)
    for row,col in sorted(shifts, key=lambda pos: -scores[tuple(pos)])[:14]:
        dy,dx = int(row-h+1), int(col-w+1)
        # Shift without wrap, and check local colour agreement as well as phase.
        def move(a):
            result = np.zeros_like(a)
            result[max(0,dy):h+min(0,dy),max(0,dx):w+min(0,dx)] = a[
                max(0,-dy):h-max(0,dy), max(0,-dx):w-max(0,dx)]
            return result
        source = move(known)
        check = source & known
        error = abs(move(high)-high)
        agreement = abs(move(gray)-gray)
        if (check.sum()<350 or np.median(agreement[check])>12 or
                np.mean((agreement[check]<20)&(error[check]<6))<.74):
            continue
        eligible = hidden & source
        if not eligible.any():
            continue
        local = ndi.uniform_filter(np.where(check,1.,0.).astype('f'),29)
        residual = ndi.uniform_filter(np.where(check,error,0.),29)/np.maximum(local,.01)
        contrast = ndi.uniform_filter(np.where(check,abs(high),0.),29)/np.maximum(local,.01)
        # Continue the texture where the local material agrees. Never copy a distant label.
        match = (local>.07)&(contrast>1.25)&(residual<.8*contrast)
        q = scores[row,col]*(1-np.minimum(1,residual/np.maximum(1.,contrast)))
        chosen = eligible & match & (q>quality)
        if chosen.any():
            grain = move(rgb-_smooth_samples(rgb,visible,2.7)[0])
            out[chosen]=previous[chosen]+grain[chosen]*.85
            quality[chosen]=q[chosen]
            supported |= chosen
    return out, supported


def single(rgb, visible, hidden, estimate, mixed=None):
    """Blend illumination and repeatable detail separately, with measured RGB locked."""
    h,w = visible.shape
    interior = ndi.minimum_filter(visible,5,mode='constant')
    if hidden.sum()<32 or interior.sum()<128:
        return estimate, 0
    width = int(np.clip(min(h,w)*.06,5,15))
    dist = ndi.distance_transform_edt(~visible)
    nearby = hidden & (dist<width*2)
    # Colour bias at the join is often a remnant of the front layer. Sample
    # beyond antialiasing rather than treating that rim as clean texture.
    out = estimate.copy()
    near, mass = _smooth_samples(rgb,interior, max(2,width*.62))
    spread, _ = _smooth_samples(rgb*rgb,interior, max(2,width*.62))
    variation = np.sqrt(np.maximum(0,spread-near**2)).mean(2)
    mix = np.clip((mass-.007)*9.,0.,1.) * np.clip((26-variation)/20,.03,1.)
    mix *= np.clip(1-dist/(2*width),0.,1.)
    mix *= np.clip((abs(near-estimate).mean(2)-1.)/10.,0.,1.)
    q = mix[nearby,None]
    out[nearby] += q*(near[nearby]-estimate[nearby])
    # Avoid bending high contrast edges such as printed rules and book spines.
    # The lower-confidence, semi-transparent fringe is still interpolated.
    out = _diffuse(out,visible,hidden,rgb,width)
    gradients = np.hypot(*np.gradient(ndi.gaussian_filter(estimate.mean(2),1.15)))
    weight = np.clip((ndi.maximum_filter(gradients,5)-4)/9,0.,1.)
    if mixed is not None:
        weight[ndi.maximum_filter(mixed,3)] = 0
    out[nearby] += weight[nearby,None]*(estimate[nearby]-out[nearby])
    out, repeated = _repeat(rgb,visible,hidden,out)
    return out, int(repeated.sum())


def refine(data):
    """Refine the locked original preview. Results are separate cached assets."""
    from workspace import path, store
    from precision_models import alpha_of
    from reference_match import recover
    from material_context import frame, natural, uniform_tone, reconcile
    deep = data.get('deep', False)
    if type(deep) is not bool or (deep and data.get('reference') is not None):
        raise ValueError('单图深修只使用当前图片，请取消参考图。')
    source, front, layer = data['src'], data['front'], data['layer']
    if (not isinstance(layer,dict) or layer.get('fromId')!=source
            or layer.get('pairMode') not in ('restore','parts') or 'detail' in layer
            or not layer.get('visibleRef') or not isinstance(front,dict)):
        raise ValueError('请先在纹理续接模式中框选后层。')
    with Image.open(path(source)) as im:
        size = im.size
        rect = _layer_bounds(layer,size)
        original = im.crop(rect).convert('RGBA')
    # Use the same white matte as imaging.Photo for translucent source files.
    matte = Image.new('RGB',original.size,'white')
    matte.paste(original,mask=original.getchannel('A'))
    raw = np.array(original)
    raw[:,:,:3] = np.asarray(matte)
    with Image.open(path(layer['id'])) as im:
        if im.size != (layer['w'],layer['h']):
            raise ValueError('预览尺寸已变化。')
        rear = np.array(im)
    with Image.open(path(layer['visibleRef'])) as im:
        if im.size!=size:
            raise ValueError('后层轮廓与底图尺寸不符。')
        visible = np.asarray(im.crop(rect))[:,:,0] > 127
    foreground = layer['combinedFront'] if layer['pairMode']=='parts' else front
    fingerprint = [foreground.get(k) for k in ('id','x','y','footprint','maskOriginal')]
    if layer.get('detailFront',fingerprint)!=fingerprint:
        raise ValueError('前景已更换，请重新框选。')
    front_alpha = np.asarray(alpha_of(source, foreground, size).crop(rect))
    cover = front_alpha >= 128
    visible &= rear[:,:,3]>0
    if (visible & cover).any() or not np.array_equal(rear[visible],raw[visible]):
        raise ValueError('原图或前景已更换，请重新框选。')
    hidden = (rear[:,:,3]>0) & ~visible
    if not hidden.any() or not visible.any():
        raise ValueError('没有可以续接的遮挡区域。')
    # An antialiased front edge contains both objects. Only allow the new
    # pass to touch blended pixels within two pixels of the inferred region.
    mixed = visible & (front_alpha>0) & ndi.maximum_filter(hidden,5)
    visible = visible & ~mixed
    hidden = hidden | mixed
    if not visible.any():
        raise ValueError('未找到可靠的可见区域，请调整前景选区。')
    # Filters can extend beyond an eroded mask. Extend measured samples first,
    # so no colour from the foreground or a transparent pixel enters the fit.
    nearest = ndi.distance_transform_edt(~visible,return_distances=False,return_indices=True)
    rgb = raw[nearest[0],nearest[1],:3].astype(np.float32)
    guess = rear[:,:,:3].astype(np.float32)
    guess[~(visible|hidden)] = rgb[~(visible|hidden)]
    if mixed.any():
        inner = hidden & ~mixed
        nearest = ndi.distance_transform_edt(~inner,return_distances=False,return_indices=True)
        guess[mixed] = guess[nearest[0][mixed],nearest[1][mixed]]
    donor = data.get('reference')
    flat = uniform_tone(rgb,visible,hidden,guess)
    borders = 0 if flat else frame(rgb,visible,hidden,guess)
    patches = trimmed = added = rim_trimmed = 0
    material = {}
    prior = None
    if donor is None and layer['pairMode']=='restore':
        if layer.get('shapePrior'):
            with Image.open(path(layer['shapePrior'])) as im:
                if im.size!=(layer['w'],layer['h']):
                    raise ValueError('后层预测与预览尺寸不一致，请重新框选。')
                prior = np.asarray(im.convert('RGBA'))
        bridge = layer.get('bridge',{})
        # Two well-matched ends give better support than unrelated texture.
        if not flat and (bridge.get('single') or bridge.get('profile',100)>22):
            patches = natural(rgb,visible,hidden,guess,bridge.get('single'),prior,report=material)
        if prior is not None and (patches or flat):
            trim, extra = reconcile(visible, hidden, cover, (prior[:,:,3]>0)&(raw[:,:,3]>0))
            hidden = (hidden & ~trim) | extra
            trimmed, added = int(trim.sum()), int(extra.sum())
            rim_trimmed = int((trim & ~cover).sum())
            if added:
                guess[extra] = prior[:,:,:3][extra]
                if flat:
                    uniform_tone(rgb,visible,extra,guess)
                guess = _diffuse(guess,(hidden & ~extra)|visible,extra,guess,5)
    estimate, repeated = single(rgb,visible,hidden,guess,mixed)
    info = dict(kind='single',repeated=repeated,fringe=int(mixed.sum()),
                profiles=borders,texture=int(patches),flat=flat,trimmed=trimmed,added=added,
                trimmedRim=rim_trimmed,**material)
    used = np.zeros_like(hidden)
    measured = np.zeros_like(hidden)
    conflicts = None
    if deep:
        from single_reconstruction import refine as reconstruct
        # Start both flavours from the same preview, including rounding.
        # A previous reference preview is never used as input.
        estimate, hidden, extra_info, conflicts = reconstruct(
            raw[:, :, :3], visible, hidden, front_alpha,
            np.rint(estimate).clip(0, 255), prior, info)
        info.update(extra_info)
    if donor is not None:
        if donor in (source,layer['id'],front.get('id')):
            raise ValueError('请使用另一份同物件参考图。')
        with Image.open(path(donor)) as ref:
            exposed = (front_alpha==0)&(raw[:,:,3]>0)
            estimate,hidden,used,measured,fit = recover(
                rgb,visible,hidden,cover,estimate,ref,raw,exposed)
        visible |= measured
        rgb[measured] = raw[measured,:3]
        # Only blend the gap on the inferred side of a partial donor.
        estimate = _diffuse(estimate,visible|used,hidden&~used,
                            np.where(visible[:,:,None],rgb,estimate),5)
        info.update(kind='reference', **fit)
    out = rear.copy()
    out[measured] = raw[measured]
    out[~(visible|hidden)] = 0
    out[:,:,:3][hidden] = np.rint(estimate[hidden]).clip(0,255).astype(np.uint8)
    out[:,:,3][hidden] = raw[:,:,3][hidden]
    result = store(Image.fromarray(out))
    # A separate visualization, never used as a colour source or exported as the layer.
    provenance = out.copy()
    provenance[:,:,:3][hidden] = (242,151,59)
    provenance[:,:,:3][used] = (20,193,165)
    if conflicts is not None:
        provenance[:, :, :3][conflicts] = (231, 55, 99)
    if data.get('includeMask') is True:
        # Reproject the classification itself. A measured pixel can have
        # precisely the same colour as a provenance overlay.
        mask = conflicts if deep and conflicts is not None else used
        info['maskId'] = store(Image.fromarray(mask.astype('uint8') * 255))
    info.update(predicted=int((hidden&~used).sum()),observed=int(visible.sum()),
                changed=int((np.any(out!=rear,2)&((rear[:,:,3]>0)|(out[:,:,3]>0))).sum()),
                mapId=store(Image.fromarray(provenance)))
    suffix = '同物件参考' if donor else '单图深修' if deep else '单图细节'
    return dict(layer, id=result, detail=info, combined=int(hidden.sum()),
                method=layer['method']+' → '+suffix)
