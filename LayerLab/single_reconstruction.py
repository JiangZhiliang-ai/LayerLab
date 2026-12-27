"""Optional second pass for a single, already segmented photo.

The scene and the isolated material are two conditioning views of the same
pixels. Neither view is evidence of what was actually behind the occluder.
"""
import numpy as np
from PIL import Image
from scipy import ndimage as ndi


def _bracketed(visible, trim):
    # Never cut into a bridge held between two substantial measured pieces.
    labels, count = ndi.label(visible, np.ones((3, 3)))
    if count < 2:
        return False
    large = np.bincount(labels.ravel()) >= max(30, .025 * visible.sum())
    large[0] = False
    if large.sum() < 2:
        return False
    regions = np.where(large[labels], labels, 0)
    between = np.zeros_like(visible)
    for axis in (0, 1):
        start = np.maximum.accumulate(regions, axis)
        end = np.flip(np.maximum.accumulate(np.flip(regions, axis), axis), axis)
        between |= (start != 0) & (end != 0) & (start != end)
    return np.mean(between[trim]) > .25


def _separate(photo, known, hidden, estimate, updated):
    # Use colour evidence from opposing sides of the occluder. A smooth
    # blend is unsuitable when two coherent, distinct materials terminate
    # at the hole and intermediate colours are absent in the visible bands.
    if hidden.sum() < 380:
        return updated, {}
    interior = ndi.minimum_filter(known, 5, mode='constant')
    for axis in (0, 1):
        good = np.swapaxes(interior, 0, axis)
        hole = np.swapaxes(hidden, 0, axis)
        between = (hole & np.maximum.accumulate(good, 0) &
                   np.maximum.accumulate(good[::-1], 0)[::-1])
        if between.sum() < .60 * hole.sum():
            continue
        rows = np.arange(hole.shape[0])[:, None]
        low = np.argmax(between, 0)
        high = hole.shape[0] - 1 - np.argmax(between[::-1], 0)
        upper = np.max(np.where(good & (rows < low), rows, -1), 0)
        lower = np.min(np.where(good & (rows > high), rows, hole.shape[0]), 0)
        cols = np.flatnonzero(np.any(between, 0))
        if len(cols) < 18 or np.median((lower - upper)[cols]) < 18:
            continue
        rgb = np.swapaxes(photo, 0, axis)
        x = rgb[upper[cols], cols].astype('f')
        y = rgb[lower[cols], cols].astype('f')
        a, b = np.median(x, 0), np.median(y, 0)
        delta = b - a
        contrast = np.linalg.norm(delta)
        dev = np.median(np.linalg.norm(x-a, axis=1)) + np.median(np.linalg.norm(y-b, axis=1))
        # A pure light-to-dark variation can be shading on a single surface.
        chroma = np.linalg.norm(delta - delta.mean())
        if contrast < max(80, 2.6 * dev) or chroma < max(40, .36 * contrast):
            continue
        def project(samples):
            return np.sum((samples-a) * delta, axis=1) / (contrast * contrast)
        end0, end1 = project(x), project(y)
        if np.mean((end0 < .32) & (end1 > .68)) < .60:
            continue
        # Guide with the previous structure, without replacing high-frequency
        # detail. Use continuous weights to avoid a cutout or a posterised edge.
        def smooth(field):
            return ndi.gaussian_filter(field, (2.4, 2.4, 0))[hidden]
        base = smooth(estimate)
        new = smooth(updated)
        guide = .74 * base + .26 * new
        val = np.clip(project(guide), 0., 1.)
        p = 1. / (1. + np.exp((.5 - val) * 26.))
        correction = (p - np.clip(project(new), 0., 1.))[:, None] * delta
        alpha = np.clip(ndi.distance_transform_edt(~known)[hidden]/10.,0.,1.)[:,None]
        result = updated.copy()
        result[hidden] += alpha * (.90 * correction + .30 * (base - new))
        return result, dict(dual=True)
    return updated, {}


def _corner_exterior(visible, hidden, cover, candidate):
    """Only discard pixels outside two measured, intersecting straight edges.

    A crop edge cannot count as a supporting line. Each measured edge must
    be continuous, bound the visible object, and point towards the same
    missing corner. Limit extrapolation to a few times the observed length.
    """
    empty = np.zeros_like(visible)
    full = visible | hidden
    trusted = visible & ~ndi.maximum_filter(cover, 5)
    points = np.argwhere(visible & ~ndi.minimum_filter(visible, 3, mode="constant"))
    region = np.argwhere(candidate)
    if not len(region) or len(points) < 80:
        return empty
    lines = [[], []]
    for dim in (0, 1):
        mask = np.swapaxes(full, 0, dim)
        known = np.swapaxes(trusted, 0, dim)
        samples = np.arange(mask.shape[1])
        threshold = max(14, .10 * len(samples))
        for sign in (1, -1):
            edge = (mask.argmax(0) if sign > 0 else
                    len(mask) - 1 - mask[::-1].argmax(0))
            support = samples[known[edge, samples] & (edge >= 2) & (edge < len(mask) - 2)]
            if len(support) < threshold:
                continue
            for span in np.split(support, np.flatnonzero(np.diff(support) > 3) + 1):
                if len(span) < threshold:
                    continue
                a, b = np.polyfit(span, edge[span], 1)
                error = np.abs(a * span + b - edge[span])
                if abs(a) > 1 or np.percentile(error, 90) > 1.5:
                    continue
                normal = sign * np.array([1., -a] if dim == 0 else [-a, 1.])
                offset = sign * b
                # A valid support line cannot cut through the measured body.
                if np.count_nonzero(points @ normal < offset - 2) > .02 * len(points):
                    continue
                outside = region @ normal < offset - .5
                if outside.sum() < 8:
                    continue
                lines[dim].append((normal, offset, span, outside))
    choices = []
    for ny, by, xs, top in lines[0]:
        for nx, bx, ys, side in lines[1]:
            basis = np.stack([ny, nx])
            if abs(np.linalg.det(basis)) < .65:
                continue
            corner = np.linalg.solve(basis, [by, bx])
            if np.min(np.linalg.norm(region - corner, axis=1)) > 4.:
                continue
            if any(np.min(np.abs(span - position)) > 3 * len(span)
                   for span, position in zip((ys, xs), corner)):
                continue
            choices.append(top | side)
    # Competing corners indicate ambiguous geometry.
    if len(choices) != 1:
        return empty
    cut = empty.copy()
    cut[candidate] = choices[0]
    if not (.05 * len(region) <= cut.sum() <= .95 * len(region)):
        return empty
    # New fragments must remain attached to the retained silhouette.
    labels, _ = ndi.label(full & ~cut, np.ones((3, 3)))
    if not np.all(np.isin(labels[candidate & ~cut], np.unique(labels[visible]))):
        return empty
    return cut


def _overhang(visible, hidden, cover, prior, report=None):
    """Remove a broad exterior lobe only when most of both silhouettes agree."""
    empty = np.zeros_like(visible)
    if prior is None:
        return empty
    current = hidden & cover
    shape = cover & (prior[:, :, 3] > 0)
    area = int(current.sum())
    agreement = int((current & shape).sum()) / max(1, int((current | shape).sum()))
    if area < 900 or agreement < .68 or agreement > .94:
        return empty
    # Only proposals that protrude into the outside, never through-holes,
    # fine appendages, the measured edge or a bridge between measured pieces.
    full = visible | hidden
    excess = current & ~shape & ~ndi.maximum_filter(visible, 5)
    outside = ~ndi.binary_fill_holes(full & ~excess)
    suspect = excess & outside
    if not suspect.any():
        return empty
    core = ndi.distance_transform_edt(suspect) > max(5, .06 * min(full.shape))
    if not core.any():
        return empty
    adjacency = np.ones((3, 3), bool)
    labels, _ = ndi.label(suspect, adjacency)
    trim = np.isin(labels, np.unique(labels[core]))
    if trim.sum() < .07 * area or _bracketed(visible, trim):
        return empty
    before, _ = ndi.label(full, adjacency)
    after, _ = ndi.label(full & ~trim, adjacency)
    old_ids = np.unique(before[visible])
    new_ids = np.unique(after[visible])
    if len(new_ids) > len(old_ids):
        return empty
    lost = (hidden & ~trim & np.isin(before, old_ids) & ~np.isin(after, new_ids))
    if lost.sum() > .03 * area or (lost & ~cover).any():
        return empty
    trim |= lost
    if trim.sum() > .30 * area:
        return empty
    # binary_fill_holes treats the crop boundary as exterior. Where a
    # proposed deletion reaches it, the pixels beyond it are unobserved,
    # so an apparent protrusion may be the corner of a clipped surface.
    if trim[0].any() or trim[-1].any() or trim[:, 0].any() or trim[:, -1].any():
        cut = _corner_exterior(visible, hidden, cover, trim)
        if report is not None:
            report['cropProtected'] = True
            if cut.any():
                report['cornerClipped'] = int(cut.sum())
        return cut
    return trim


def _activity(photo, known):
    # Reject low-detail extrusions (e.g. a smooth lamp stem). Both inpaints
    # can agree on a featureless patch which destroys an existing gradient.
    inside = ndi.minimum_filter(known, 7, mode='constant')
    if inside.sum() < 96:
        return None
    gray = photo.mean(2, dtype=np.float32)
    low = ndi.gaussian_filter(gray, .65)
    strength = np.hypot(*np.gradient(low))[inside]
    high = abs(gray - ndi.gaussian_filter(gray, 1.2))[inside]
    return float(high.mean()), float(np.percentile(strength, 95))


def _planar_gap(visible, hidden, front):
    """Bridge an exterior bite in a solid panel, never an enclosed opening.

    Use a convex envelope only as an upper bound. Reject disjoint, perforated
    or rounded silhouettes and require independent straight sides that are
    supported by measured pixels, away from the foreground matte.
    """
    empty = np.zeros_like(visible)
    full = visible | hidden
    eligible = (front == 255) & ~full
    if eligible.sum() < 80 or visible.sum() < 600:
        return empty
    known = visible & (front == 0)
    labels, count = ndi.label(ndi.minimum_filter(known, 3, mode='constant'), np.ones((3, 3)))
    if not count:
        return empty
    sizes = np.bincount(labels.ravel())
    sizes[0] = 0
    body = ndi.maximum_filter(labels == sizes.argmax(), 3) & known
    if body.sum() < .85 * visible.sum():
        return empty
    from scipy.spatial import ConvexHull, QhullError
    from PIL import ImageDraw

    boundary = np.argwhere(body & ~ndi.minimum_filter(body, 3, mode='constant'))
    try:
        points = boundary[ConvexHull(boundary).vertices]
    except QhullError:
        return empty
    canvas = Image.new('L', visible.shape[::-1])
    ImageDraw.Draw(canvas).polygon([tuple(map(int, p[::-1])) for p in points], fill=1)
    envelope = np.asarray(canvas) > 0
    area = int(envelope.sum())
    gap = envelope & eligible & ~ndi.binary_fill_holes(full)
    projected = envelope & (front >= 128)
    # The existing occlusion prediction must support an appreciable part
    # of the proposed surface. Its visible region must already be solid.
    supported_area = (hidden & projected).sum()
    if (area < .4 * full.size or (envelope & ~full & ~projected).sum() > .12 * area
            or gap.sum() < max(80, .02 * area) or gap.sum() > .22 * area
            or not .30 * projected.sum() <= supported_area <= .80 * projected.sum()):
        return empty
    scale = np.sqrt(area)
    # A notch opening into visible background (e.g. the angle between a
    # seat and its back) is negative evidence, even under a rectangular hull.
    ring = ndi.maximum_filter(gap, 2 * int(np.clip(round(.03 * scale), 3, 8)) + 1) & ~gap
    if (ring & ~full & (front < 128)).sum() > .12 * ring.sum():
        return empty
    supported = ndi.maximum_filter(body, 5) & ~ndi.maximum_filter(front > 0, 7)
    edges = []
    for start, end in zip(points, np.roll(points, -1, axis=0)):
        length = np.linalg.norm(end - start)
        if length < max(9, .16 * scale):
            continue
        y, x = np.rint(np.linspace(start, end, int(length) + 1)).astype(int).T
        if supported[y, x].mean() > .83:
            edges.append((length / scale, (end - start) / length))
    if not any(length >= .4 for length, _ in edges):
        return empty
    if not any(abs(u[0]*v[1] - u[1]*v[0]) > .46 for _, u in edges for _, v in edges):
        return empty
    cc, _ = ndi.label(gap, np.ones((3, 3)))
    touch = ndi.maximum_filter(full, 3)
    ids = np.bincount(cc[touch], minlength=int(cc.max()) + 1)
    return gap & (ids[cc] >= 8)


def _small_shift(base, proposal, hidden):
    """Limit a near-uniform relighting of a narrow missing strip.

    On these patches, the two crops can both copy the same cast shadow.
    Measure the net change in native pixels, before any upscaling.
    """
    y, x = np.nonzero(hidden)
    if len(x) == 0 or len(x) > 4096:
        return proposal, False
    delta = proposal[hidden] - base[hidden]
    shift = np.mean(np.abs(delta.mean(0)))
    if shift <= 8:
        return proposal, False
    patch = hidden[y.min():y.max()+1, x.min():x.max()+1]
    radius = ndi.distance_transform_edt(np.pad(patch, 1)).max()
    if radius >= 20:
        return proposal, False
    # Fade the correction near the two thresholds. Large differences on
    # either side of a true material boundary are handled separately.
    strength = np.clip((20 - radius) / 5., 0., 1.) * np.clip((shift - 8.) / 5., 0., 1.)
    weight = 1. - strength * (1. - 4. / shift)
    out = proposal.copy()
    out[hidden] = base[hidden] + delta * weight
    return out, True


def _surface_tone(photo, known, hidden, proposal):
    """Anchor a local solid surface even if the rest of the object is printed.

    Both conditioning views can reproduce the same coloured cast. Only
    consider a single gap with several directions of low-variation measured
    colour. Correct the overall bias, leaving highlight and texture contrast
    intact away from the seam.
    """
    if hidden.sum() < 128:
        return proposal, False
    body = ndi.maximum_filter(hidden, 5)
    labels, _ = ndi.label(body, np.ones((3, 3)))
    ids = labels[hidden]
    if np.bincount(ids).max() < .95 * len(ids):
        return proposal, False
    hole = hidden & (labels == np.bincount(ids).argmax())
    band = known & ndi.maximum_filter(hole, 17)
    if band.sum() < max(96, .10 * hole.sum()):
        return proposal, False
    samples = photo[band].astype(np.float32)
    centre = np.median(samples, axis=0)
    deviation = np.abs(samples - centre).mean(axis=1)
    mid, upper, tail = np.percentile(deviation, (50, 75, 90))
    if mid > 12 or upper > 18 or tail > 32:
        return proposal, False
    # Reject one-sided strips, even if many adjacent pixels agree.
    points = np.argwhere(hole)
    extent = np.maximum(points.std(axis=0), 3.)
    y, x = ((np.argwhere(band)[deviation <= 24] - points.mean(axis=0)) / extent).T
    direction = np.floor(np.arctan2(y, x) * (4 / np.pi)).astype(int) % 8
    sectors = np.bincount(direction, minlength=8)
    if (sectors >= max(8, .04 * len(direction))).sum() < 4:
        return proposal, False
    delta = centre - np.median(proposal[hole], axis=0)
    shift = float(np.abs(delta).mean())
    if shift <= max(8., mid) or shift > 48.:
        return proposal, False
    # Do not extrapolate the surrounding colour across a material boundary.
    spread = np.abs(proposal[hole] - centre + delta).mean(axis=1)
    if np.percentile(spread, 75) > max(20., 1.5 * upper):
        return proposal, False
    strength = .68 * min(1., (shift - max(8., mid)) / 8.)
    ramp = np.minimum(1., ndi.distance_transform_edt(~known)[hole] / 6.)
    out = proposal.copy()
    out[hole] += (strength * ramp)[:, None] * delta
    return out, True


def _window(hole):
    y, x = np.where(hole)
    h, w = hole.shape
    extent = max(np.ptp(x), np.ptp(y)) + 1
    side = int(max(100, min(2.45 * extent, 1.2 * max(w, h))))
    def corner(indices, limit):
        start = (indices.min() + indices.max() - side) // 2
        return int(np.clip(start, min(limit - side, -8), max(limit - side, 8)))
    return corner(x, w), corner(y, h), side


def _predict(photo, mask, neutral, window):
    """Mask before resampling so interpolation cannot leak the front object."""
    from imaging import predict_patch
    x, y, side = window
    h, w = mask.shape
    work = Image.new('RGB', (side, side), tuple(map(int, neutral)))
    missing = Image.new('L', (side, side))
    sub = np.s_[max(0, y):y+side, max(0, x):x+side]
    hole = mask[sub]
    if not hole.any() or hole.all():
        return None
    nearest = ndi.distance_transform_edt(hole, return_indices=True, return_distances=False)
    a = photo[sub].astype(np.uint8)
    a[hole] = a[nearest[0][hole], nearest[1][hole]]
    offset = (max(0, -x), max(0, -y))
    work.paste(Image.fromarray(a), offset)
    missing.paste(Image.fromarray(hole).convert('L'), offset)
    tile = work.resize((512, 512), Image.Resampling.BILINEAR)
    mask512 = missing.resize(tile.size, Image.Resampling.BILINEAR)
    if mask512.getextrema()[1] <= 8:
        return None
    patch = predict_patch(tile, mask512)
    full = Image.new('RGB', (w, h))
    full.paste(patch.resize((side, side), Image.Resampling.LANCZOS), (x, y))
    return np.asarray(full)


def _contexts(photo, visible, hidden, front, known):
    window = _window(hidden)
    neutral = np.median(photo[known], axis=0).astype(np.uint8)
    # The same gap is modelled once with the surrounding scene and once
    # on a neutral field, to expose texture borrowed from the background.
    missing = hidden | ndi.maximum_filter(front > 0, 5)
    scene = _predict(photo, missing, neutral, window)
    if scene is None:
        return None
    material = np.empty(photo.shape, np.uint8)
    material[:] = neutral
    material[known] = photo[known]
    isolated = _predict(material, missing & (visible | hidden), neutral, window)
    if isolated is None:
        return None
    return scene, isolated


def _fuse(estimate, visible, hidden, scene, isolated, activity):
    """Fuse lighting at low frequency and use coherent detail at native scale."""
    def distance(a, b):
        return np.abs(a - b).mean(1)

    def soft(field):
        w = np.zeros(visible.shape, np.float32)
        w[hidden] = field
        return ndi.gaussian_filter(w, 2.)[hidden]

    # Use one common extension outside the silhouette, including at an
    # oblique edge. Otherwise the transparent RGB starts a dark inner rim.
    full = hidden | visible
    ext = estimate.copy()
    if not full.all():
        yy, xx = ndi.distance_transform_edt(~full, return_indices=True, return_distances=False)
        ext[~full] = estimate[yy[~full], xx[~full]]

    def split(view):
        field = ext.copy()
        field[hidden] = view[hidden]
        lo = ndi.gaussian_filter(field, (2., 2., 0))[hidden]
        return lo, field[hidden] - lo

    low, detail = split(estimate)
    a, da = split(scene)
    b, db = split(isolated)
    disagreement = distance(a, b)
    confidence = np.clip(1. - (disagreement - 9.) / 42., 0., 1.)
    # A median is robust to a single implausible colour. Move further only
    # when the two differently conditioned views support a common shift.
    center = np.median([low, a, b], axis=0)
    tone = low + (.20 + .70 * confidence[:, None]) * (center - low)
    tone += confidence[:, None] * .45 * (.52 * a + .48 * b - center)
    # Attenuate changes to already plausible, weakly textured surfaces when
    # the contexts disagree. Smooth the spatial weights, not the detail.
    scene_ok = np.clip(1 - (distance(a, tone) - 7.) / 32., 0., 1.)
    material_ok = np.clip(1 - (distance(b, tone) - 7.) / 32., 0., 1.)
    wa = soft(.78 * scene_ok)
    wb = soft(.86 * material_ok * (1 - wa))
    band = (detail * (1 - .68 * (wa + wb))[:, None] +
            da * wa[:, None] + db * wb[:, None])
    amplitude, _ = activity
    strength = float(np.clip((amplitude - 1.35) / 3., 0., 1.))
    support = np.clip(1. - (np.mean(disagreement) - 17.) / 20., 0., 1.)
    trust = .18 + .82 * (strength + (1 - strength) * support)
    seam = np.clip(ndi.distance_transform_edt(~visible)[hidden] / 6., 0., 1.)
    weight = (trust * seam).astype(np.float32)
    out = estimate.copy()
    out[hidden] += weight[:, None] * (tone + band - out[hidden])
    conflicts = np.zeros_like(hidden)
    conflicts[hidden] = disagreement > 35
    return out, dict(disputed=int(conflicts.sum()), blend=round(float(trust), 3)), conflicts


def refine(photo, visible, hidden, front, estimate, prior, info):
    """Return a new prediction. The caller copies all measured pixels verbatim."""
    report = dict(kind='deep', views=0, disputed=0)
    trim = (np.zeros_like(hidden) if info.get('linear') else
            _overhang(visible, hidden, front >= 128, prior, report))
    use = hidden & ~trim
    report['removed'] = int(trim.sum())
    known = visible & ~ndi.maximum_filter(front > 0, 5)
    activity = _activity(photo, known)
    if use.sum() < 128 or activity is None:
        return estimate, use, dict(report, protected='insufficient'), None
    high, gradient = activity
    if info.get('flat') or (high < 1.9 and gradient < 16.):
        return estimate, use, dict(report, protected='smooth'), None
    expansion = np.zeros_like(hidden)
    if prior is not None and not trim.any():
        expansion = _planar_gap(visible, hidden, front)
    views = _contexts(photo, visible, hidden | expansion, front, known)
    if views is None:
        return estimate, use, dict(report, protected='insufficient'), None
    if expansion.any():
        # Transparent RGB has no evidential value. Start new pixels from
        # the isolated material and the scene, never from the old matte.
        estimate = estimate.copy()
        estimate[expansion] = .65 * views[1][expansion] + .35 * views[0][expansion]
        use |= expansion
        report['planeAdded'] = int(expansion.sum())
    out, meta, conflicts = _fuse(estimate, visible, use, *views, activity)
    out, limited = _small_shift(estimate, out, use)
    if limited:
        report['toneLimited'] = True
    out, transition = _separate(photo, known, use, estimate, out)
    if not (transition or info.get('linear') or expansion.any()):
        interior = known & ndi.minimum_filter(visible, 3, mode='constant')
        out, anchored = _surface_tone(photo, interior, use, out)
        if anchored:
            report['surfaceTone'] = True
    report.update(meta, **transition, views=2)
    return out, use, report, conflicts
