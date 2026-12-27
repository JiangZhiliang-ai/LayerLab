"""Refine the ends of parallel, smooth surfaces hidden by a foreground object.

The model estimates what survived the occlusion. Geometry is used only when
a visible set of edges enters the mask and both outside edges die inside it.
All coordinates and thresholds are local to the native-resolution patch.
"""
from dataclasses import dataclass, replace

import numpy as np
from PIL import Image
from scipy import ndimage as ndi


@dataclass(frozen=True)
class EdgeRun:
    rect: tuple
    turns: int
    mask: np.ndarray
    anchor: int
    lines: np.ndarray
    ends: tuple = ()


def _lines(gray, x, lo, hi):
    """Follow strong gradients in a strip entirely outside the hole."""
    depth = min(36, gray.shape[1] - x)
    if depth < 22:
        return []
    grad = ndi.gaussian_filter1d(gray[:, x:x + depth], 1, axis=0, order=1)
    starts = grad[:, :4].mean(1)
    peak = np.abs(starts)
    seeds = np.flatnonzero((peak == ndi.maximum_filter1d(peak, 9)) & (peak > 12))
    lines = []
    for start in seeds:
        if not lo <= start < hi:
            continue
        k = start
        sign = np.sign(starts[k])
        pos, power = [], []
        for col in grad.T:
            left = max(0, k - 1)
            k = left + np.argmax(col[left:k + 2] * sign)
            if not 1 <= k < len(col) - 1:
                break
            a, b, c = col[k - 1:k + 2]
            curvature = a - 2 * b + c
            frac = .5 * (a - c) / curvature if curvature else 0
            pos.append(k + np.clip(frac, -.5, .5))
            power.append(b * sign)
        if len(pos) != depth or np.median(power) < 21 or np.percentile(power, 15) < 12:
            continue
        u = np.arange(depth)
        slope, intercept = np.polyfit(u, pos, 1)
        if abs(slope) <= .42 and np.std(pos - slope * u) < .55:
            # A perfectly straight step has two equal derivative peaks.
            if lines and abs(intercept - lines[-1][0]) < 1 and sign * lines[-1][2] > 0:
                continue
            lines.append((intercept, slope, np.median(power) * sign))
    return lines


def _terminations(plane, mask, x, lines):
    """Locate sustained losses of contrast along the two outer boundaries."""
    y, slopes, signed = lines.T
    left = np.flatnonzero(mask.any(axis=0))[0]
    cols = np.arange(x, left, -1)
    pos = y[:, None] + slopes[:, None] * (cols - x)
    if pos.min() < 4 or pos.max() > len(plane) - 5:
        return
    grad = ndi.gaussian_filter1d(plane[:, cols], 1, axis=0, order=1)
    rows = np.rint(pos[:, None, :]).astype(int) + np.arange(-3, 4)[None, :, None]
    contrast = grad[rows, np.arange(len(cols))] / signed[:, None, None]
    strength = ndi.gaussian_filter1d(contrast.max(axis=1), 1.6, axis=1)
    ends = []
    for j in (0, 2):
        drops = np.flatnonzero(strength[j] < .50)
        if not len(drops):
            return
        i = drops[0]
        if i < 8 or i > len(cols) - 10 or strength[j, i + 4:].mean() > .40:
            return
        if not mask[round(pos[j, i]), cols[i]]:
            return
        ends.append(x - i + 1)
    size = (y[-1] - y[0]) / 2
    if abs(ends[0] - ends[1]) > size or x - min(ends) > 3 * size:
        return
    # Preserve already resolved corners. In a crisp prediction, both band
    # centres change by most of their local contrast in a two-pixel step.
    for j, end in enumerate(((ends[0]+ends[1])/2, ends[1])):
        region = np.abs(cols - end) <= size * .5
        center = np.rint((pos[j, region] + pos[j+1, region]) / 2).astype(int)
        profile = plane[center, cols[region]]
        spread = np.ptp(profile)
        change = np.abs(profile[2:] - profile[:-2])
        at_end = np.abs(cols[region][1:-1] - end) <= 2
        if spread < 20 or change[at_end].max(initial=0) < .45 * spread:
            return tuple(ends)


def candidates(source, gate, margin):
    """Find pairs of neighbouring bands before choosing the prediction crop."""
    bounds = gate.getbbox()
    if not bounds:
        return
    l, t, r, b = bounds
    pad = margin + 41
    rect = max(0, l-pad), max(0, t-pad), min(source.width, r+pad), min(source.height, b+pad)
    src = source.crop(rect)
    if 'A' in src.getbands() and src.getchannel('A').getextrema()[0] < 248:
        return
    region = ndi.maximum_filter(np.asarray(gate.crop(rect)), size=2*margin+1) > 0
    rgb = np.asarray(src.convert('RGB'), dtype=np.float32)
    gray = rgb.mean(2)
    for turns in range(4):
        mask = np.rot90(region, turns)
        ys, xs = np.nonzero(mask)
        x = xs.max() + 4
        data = np.rot90(gray, turns)
        lines = _lines(data, x, ys.min(), ys.max()+1)
        if not 3 <= len(lines) <= 6:
            continue
        for i in range(len(lines)-2):
            group = np.array(lines[i:i+3])
            y, m, g = group.T
            gaps = np.diff(y)
            if gaps.min() < 10 or gaps.max() > min(74, gaps.min()*1.6):
                continue
            if np.ptp(m) > .073 or not np.all(g[:-1]*g[1:] < 0):
                continue
            # A fourth edge at this pitch suggests a grid, not a terminating band.
            neighbours = lines[max(0,i-1):i] + lines[i+3:i+4]
            if any(abs(s-np.median(m)) < .075 and sign*g[0] < 0 and
                   .75*gaps.mean() <= min(abs(level-y[0]),abs(level-y[2])) <= 1.25*gaps.mean()
                   for level, s, sign in neighbours):
                continue
            # Never propagate lettering, fine detail or an unrelated object
            # from the source strip into a neighbouring plane.
            cols = np.arange(x, x+16)
            centers = ((y[1:]+y[:-1])[:, None] + (m[1:]+m[:-1])[:, None]*(cols-x))/2
            rows = np.rint(centers).astype(int)
            if rows.min() < 0 or rows.max() >= len(data):
                continue
            samples = np.rot90(rgb, turns)[rows, cols]
            if samples.std(axis=1).max() > 12:
                continue
            run = EdgeRun(rect, turns, mask, x, group)
            if _occluded(data, run):
                yield run


def _occluded(gray, run):
    """Both outer edges must enter the hole, without reappearing beyond it."""
    left = np.flatnonzero(run.mask.any(axis=0))[0]
    if left < 12:
        return False
    x = run.anchor
    y, slopes, signed = run.lines[::2].T
    cols = np.arange(x, left - 13, -1)
    rows = np.rint(y[:, None] + slopes[:, None] * (cols - x)).astype(int)
    if rows.min() < 4 or rows.max() > len(run.mask) - 5:
        return False
    # The edge estimator needs at least eight leading and ten trailing pixels.
    if not run.mask[rows[:, 8:-22], cols[8:-22]].any(axis=1).all():
        return False
    strip = gray[:, cols[-10:]]
    grad = ndi.gaussian_filter1d(strip, 1, axis=0, order=1)
    offsets = rows[:, None, -10:] + np.arange(-3, 4)[None, :, None]
    contrast = grad[offsets, np.arange(10)] / signed[:, None, None]
    return np.max(contrast.max(axis=1).mean(axis=1)) < .40


def locate(runs, prediction):
    """Accept a single matching set of model-predicted endpoints."""
    if not runs:
        return
    predicted = np.asarray(prediction.crop(runs[0].rect).convert('RGB'), dtype=np.float32).mean(2)
    candidate = None
    for run in runs:
        ends = _terminations(np.rot90(predicted, run.turns), run.mask, run.anchor, run.lines)
        if ends:
            if candidate is not None:
                return
            candidate = replace(run, ends=ends)
    return candidate


def detect(source, gate, margin, prediction):
    return locate(list(candidates(source, gate, margin)), prediction)


def refine(source, prediction, run):
    """Continue each band towards its inferred end, never sampling the cutout."""
    def oriented(image):
        pixels = np.asarray(image.crop(run.rect).convert('RGB'), dtype=np.float32)
        return np.rot90(pixels, run.turns)

    src = oriented(source)
    pred = oriented(prediction)
    x = run.anchor
    y, slopes, _ = run.lines.T
    height = (y[2] - y[0]) / 2
    slope = np.median(slopes)
    start = np.flatnonzero(run.mask.any(axis=0))[0]
    top, bottom = run.ends

    # Work in local perspective coordinates so the edge follows the surface.
    yy, xx = np.mgrid[:len(pred), start:x]
    a, b, c = y[:, None, None] + slopes[:, None, None] * (xx - x)
    lower = yy >= b
    upper_end = (top + bottom) / 2 - slope * (yy - (a+b)/2)
    lower_end = bottom - slope * (yy - (b+c)/2)
    dist = xx - np.where(lower, lower_end, upper_end) - .04*height
    dy = np.minimum(yy-a, c-yy)
    radius = np.clip(height*.09, 1.25, 4)
    corner = np.clip(radius - np.minimum(dy, np.abs(yy-b)), 0, radius)
    dist -= radius - np.sqrt(np.maximum(0, radius**2 - corner**2))

    def sample(image, col, gradient):
        rows = yy + (col - xx) * gradient
        return np.stack([ndi.map_coordinates(image[:, :, k], [rows, col], order=1,
                                              mode='nearest') for k in range(3)], axis=-1)

    # Extrapolate the background from beyond the soft transition. Reflect a
    # narrow strip of visible texture, matching the slope of each boundary.
    far = sample(pred, np.maximum(start, xx - 1.2*height), slope)
    surface_slope = np.where(
        lower, slopes[1] + (slopes[2]-slopes[1])*(yy-b)/np.maximum(c-b, 1),
        slopes[0] + (slopes[1]-slopes[0])*(yy-a)/np.maximum(b-a, 1))
    near = sample(src, x + np.abs((x-xx+14) % 28-14), surface_slope)
    out = pred[:, start:x]
    near += np.clip(out-near, -14, 14)*.35
    # A thin antialiased seam at the end, with softer shading under the edge.
    alpha = np.clip(dist*.6+.5, 0, 1)
    fade = np.clip((-dy-1)/(.15*height), 0, 1)
    alpha = alpha*(1-fade) + np.clip(.5+dist/(height*.54), 0, 1)*fade
    bg_mix = np.clip((dist+height*1.5)/(height*1.12), 0, 1)
    bg = out + (far-out)*bg_mix[:, :, None]
    patch = bg + (near-bg)*alpha[:, :, None]
    mix = np.clip(1.35-dist/(height*.66), 0, 1)
    mix *= np.clip(1+dy/(height*.39), 0, 1)
    mix *= 1 - .84*np.clip((yy-c-1.5)/(height*.12), 0, 1)
    mix *= np.clip((x-xx-2)/6, 0, 1)
    mix *= run.mask[:, start:x]
    out += mix[:, :, None]*(patch-out)
    pixels = np.rot90(pred, -run.turns).round().clip(0, 255).astype('uint8')
    patch = Image.fromarray(pixels)
    if prediction.mode == 'RGBA':
        patch.putalpha(prediction.crop(run.rect).getchannel('A'))
    prediction.paste(patch, run.rect)
    return prediction
