"""Whole-object proposals shared by guided splits and existing canvas repairs."""
from functools import lru_cache
import logging

import numpy as np
from PIL import Image
from scipy import ndimage as ndi

from workspace import photo, store, fill


def overlap(a, b):
    return np.count_nonzero(a & b) / max(1, min(a.sum(), b.sum()))


def contextual_mask(pic, mask, others):
    """Ask SAM for more context around clipped appendages, never absorb a neighbour."""
    x, y, r, b = Image.fromarray(mask).getbbox()
    w, h = pic.rgb.size
    pad = max(3, round(.065 * max(r-x, b-y)))
    box = [max(0,x-pad), max(0,y-pad), min(w,r+pad), min(h,b+pad)]
    try:
        wide, _ = pic.predict(box=box)
    except ValueError:
        return mask
    if (mask & wide).sum() < .88 * (mask | wide).sum():
        return mask
    gained = wide & ~mask
    if (gained & others).sum() > .2 * gained.sum():
        return mask
    # Avoid bringing back disconnected specks from the tighter box.
    parts, _ = ndi.label(wide)
    counts = np.bincount(parts.ravel())
    fine = wide & (counts[parts] >= max(4, mask.sum()*.0003))
    return fine if (fine & mask).sum() >= .95 * mask.sum() else mask


def foreground_blockers(pic, depth, items, spare):
    """A close occluder can be cropped at the frame edge and have no COCO label."""
    from discover import shortlist
    if depth is None or spare < 1:
        return []
    w, h = pic.rgb.size
    near = np.maximum.reduce([a['mask'] for a in items])
    width = 2 * max(3, round(min(w, h)*.012)) + 1
    rim = ndi.maximum_filter(near, size=width)
    extra = []
    for q, edges, rect, small, n in shortlist(pic):
        if q < .91 or edges > 1 or not .009 <= n/small.size < .22:
            continue
        x, y, r, b = rect
        if n < .46 * (r-x) * (b-y):
            continue
        coarse = np.asarray(Image.fromarray(small).resize((w, h), Image.Resampling.NEAREST))
        touch = coarse & rim
        if not touch.any() or overlap(near, coarse) > .12:
            continue
        adjacent = near & ndi.maximum_filter(coarse, size=width)
        if not adjacent.any() or np.median(depth[coarse]) < np.median(depth[adjacent])+.065:
            continue
        box = Image.fromarray(coarse).getbbox()
        try:
            mask, _ = pic.predict(box=box)
        except ValueError:
            continue
        if (mask & coarse).sum() < .80 * (mask | coarse).sum():
            continue
        if overlap(near, mask) > .12 or any(overlap(a['mask'], mask) > .12 for a in extra):
            continue
        extra.append(dict(name='前景遮挡物', box=Image.fromarray(mask).getbbox(),
                          mask=mask, z=float(np.median(depth[mask])), blocker=True))
        if len(extra) == spare:
            break
    return extra


def _reserve_front(pic, depth, items, overflow):
    """Surface one well-supported occluder without deleting a previous choice."""
    if not overflow or depth is None:
        return items
    # Don't reorder a set that already needs conflict resolution.
    masks = [a['mask'] for a in items]
    if not visible_masks(masks):
        return items
    union = np.logical_or.reduce(masks)
    for candidate in sorted(foreground_blockers(pic, depth, items, 3),
                            key=lambda a: -a['z']):
        # The candidate has to be in front of the whole set. Existing pixels
        # stay with their owners, even if a replacement will not be checked.
        if candidate['z'] < items[0]['z'] + .065:
            continue
        mask = candidate['mask'] & ~union
        if mask.sum() < .88 * candidate['mask'].sum():
            continue
        box = Image.fromarray(mask).getbbox()
        x,y,r,b = box
        for name,(l,t,u,v) in overflow:
            common = max(0,min(u,r)-max(l,x)) * max(0,min(v,b)-max(t,y))
            if common < .70*((r-x)*(b-y)+(u-l)*(v-t)-common):
                continue
            # Trade only a distant, smaller example of this same category.
            # The standby mask remains selectable and protects the background.
            for i in range(len(items)-1, -1, -1):
                old = items[i]
                if old['name']==name and old['mask'].sum() < mask.sum():
                    front = dict(candidate, name=name, mask=mask, box=box)
                    return [front, *items[:i], dict(old, standby=True), *items[i+1:]]
    return items


@lru_cache(4)
def locate(key, budget, *, editor=False):
    """Use independent instance evidence only when multiple silhouettes are reliable."""
    from collaboration import depth_map
    pic = photo(key)
    try:
        depth = depth_map(pic.rgb)
    except FileNotFoundError:
        logging.info('Optional depth weights not installed, using visible overlap')
        depth = None
    except Exception:
        logging.exception('Depth unavailable, using visible overlap')
        depth = None
    items = []
    try:
        from detector import subjects
        # Keep the full set to tell an unrequested object from a missing part.
        overflow = []
        items = subjects(pic, depth, 8, editor=editor, overflow=overflow)
        if items:
            total = np.sum([a['mask'] for a in items], axis=0, dtype=np.uint8)
            for a in items:
                a['mask'] = contextual_mask(pic, a['mask'], total > a['mask'])
                a['box'] = Image.fromarray(a['mask']).getbbox()
        if items and len(items) < budget:
            extra = foreground_blockers(pic, depth, items, budget-len(items))
            items = sorted(extra, key=lambda a: -a['z']) + items
        elif editor and len(items)==budget==8:
            items = _reserve_front(pic, depth, items, overflow)
    except FileNotFoundError:
        logging.info('Optional detector weights not installed, using proposal masks')
    except Exception:
        logging.exception('Optional whole-object pass unavailable')
    return depth, items


def visible_masks(masks):
    """Resolve uncertain seam pixels front to back. Reject gross overlaps."""
    used = np.zeros_like(masks[0])
    parts = []
    for mask in masks:
        part = mask & ~used
        if part.sum() < max(64, .84 * mask.sum()):
            return []
        parts.append(part)
        used |= mask
    return parts


def residual(reference, rgb, mask):
    """Check surviving contours in local windows, including small parts of a large object."""
    from collaboration import structure_similarity
    if not mask.any():
        return np.zeros_like(mask)
    delta = np.abs(rgb[:, :, :3].astype(np.int16)-reference).mean(2)
    similar = (delta < 27) & (rgb[:, :, 3] >= 96)
    if similar[mask].mean() > .57 and structure_similarity(reference, rgb, mask) > .48:
        return mask.copy()
    x,y,r,b = Image.fromarray(mask).getbbox()
    side = max(16, round(max(r-x,b-y)/6))
    result = np.zeros_like(mask)
    for top in range(y,b,side):
        for left in range(x,r,side):
            roi = np.s_[top:top+side,left:left+side]
            m = mask[roi]
            if m.sum() < max(45,.18*side**2) or similar[roi][m].mean() < .65:
                continue
            if reference[roi][m].std(axis=0).mean() < 10:
                continue
            if structure_similarity(reference[roi], rgb[roi], m) > .66:
                result[roi] |= m
    return result


def evaluate(masks, foreground, ref, bg):
    """Keep extra artwork and healthy stacks intact. Match by pixels, not layer index."""
    union = np.logical_or.reduce(masks)
    near = ndi.maximum_filter(union, size=max(7, 2*round(min(union.shape)*.015)+1))
    if union.mean() > .63 or not foreground:
        return None
    for _, visible, _ in foreground:
        outside = visible & ~near
        if outside.sum() > max(50, .12*visible.sum()) or outside.mean() > .009:
            return None
        # Do not discard an unrelated small island (e.g. separate lettering).
        if ndi.binary_erosion(outside,iterations=3).sum() > max(30,.0006*union.size):
            return None
    owners, damaged, repeats, stains = [], [], [], []
    for number, mask in enumerate(masks,1):
        coverage = [(v & mask).sum()/mask.sum() for _,v,_ in foreground]
        best = int(np.argmax(coverage))
        if coverage[best] < .93 or best in owners:
            damaged.append(number)
        owners.append(best)
        for k, (_,v,rgba) in enumerate(foreground):
            if k == best or coverage[k] < .025:
                continue
            common = mask & v
            if np.abs(rgba[common,:3].astype(np.int16)-ref[common]).mean() < 30:
                repeats.append(number)
                break
        stains.append(residual(ref,bg,mask))
    ghosts = [i+1 for i,s in enumerate(stains) if s.sum() >= max(45,.006*masks[i].sum())]
    if not (damaged or repeats or ghosts):
        return None
    return dict(fragmented=damaged, repeated=repeats, backgroundCopies=ghosts)


def reconstruct(pic, items, foreground, reference, background, job=None):
    """Repair a confidently matched instance stack, without rewriting Ming's raw files."""
    size = reference.shape[1], reference.shape[0]
    # Ming can emit isolated values just below 240 on an opaque plate.
    alpha = background[:,:,3]
    if (len(items) < 2 or alpha.min() < 192 or np.mean(alpha < 240) > .001
            or pic.original.getchannel('A').getextrema()[0] != 255):
        return None
    full = visible_masks([a['mask'] for a in items])
    if not full:
        return None
    masks = [np.asarray(Image.fromarray(m).resize(size,Image.Resampling.NEAREST)) for m in full]
    if min(m.sum() for m in masks) < 64:
        return None
    problems = evaluate(masks,foreground,reference,background)
    if not problems:
        return None
    # A single removal mask prevents one foreground from being used as the
    # texture source to fill its neighbour. Limit changes to the cutout seams.
    # Score the model at its own resolution, but use the original input for
    # texture, alpha and fill. Never enlarge a smaller input to claim detail.
    if job and max(pic.original.size) == 1280:
        from object_patch import source
        pic = source(job)
    if pic.original.getchannel('A').getextrema()[0] != 255:
        return None
    if pic.original.width >= size[0] and pic.original.height >= size[1]:
        size = pic.original.size
    full = [np.asarray(Image.fromarray(m).resize(pic.original.size, Image.Resampling.NEAREST))
            if m.shape != pic.original.size[::-1] else m for m in full]
    masks = [np.asarray(Image.fromarray(m).resize(size, Image.Resampling.NEAREST))
             if m.shape != size[::-1] else m for m in full]
    reference = np.asarray(pic.rgb.resize(size, Image.Resampling.LANCZOS))
    union = np.logical_or.reduce(masks)
    margin = max(3, round(min(size)*.019))
    original = pic.original.resize(size,Image.Resampling.LANCZOS)
    hole = Image.fromarray(union).convert('L')
    # Never paste a second model's differently lit plate inside silhouette
    # boundaries. It leaves an outline even if the object itself is absent.
    plate = fill(original, hole, margin=margin)
    still = [residual(reference,np.asarray(plate),m) for m in masks]
    if any(v.sum() > max(48,.04*m.sum()) for v,m in zip(still,masks)):
        return None
    images = []
    for i,(obj, mask) in enumerate(zip(items,full),1):
        crop,x,y,_ = pic.extract(mask,refine=True)
        cut = Image.new('RGBA',pic.original.size)
        cut.paste(crop,(x,y))
        cut = cut.resize(size,Image.Resampling.LANCZOS)
        if np.mean(np.asarray(cut)[:,:,3][masks[i-1]] > 96) < .91:
            return None
        images.append(dict(name=f"{obj['name']} {i}",id=store(cut)))
    images.append(dict(name='背景 · 移除残影',id=store(plate)))
    return dict(applied=True,images=images,instanceRepair=problems,review=[],removed=[],
                recovered=[],split=[],empty=[],duplicates=[],
                message=f'按原图重建 {len(items)} 个独立主体 · {size[0]}×{size[1]} · 已检查背景残影 · 原版保留')
