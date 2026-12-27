"""Compare Ming RGBA layers with independent source masks, then rebuild a clean stack."""
from collections import Counter
from functools import lru_cache
from uuid import UUID
import json

from PIL import Image
import numpy as np

from discover import scan, batch
from workspace import BASE, photo, store, path, fill

DATA = BASE.parent / 'app/data'


def candidates(src, size):
    # Restrict comparisons to distinct foreground instances. Same class at two
    # different positions must never count as a duplicate.
    pic = photo(src)
    masks = []
    for index, row in enumerate(scan(src)):
        if not row['checked']:
            continue
        try:
            mask, _ = pic.predict(row['box'])
        except ValueError:
            continue
        mask = np.asarray(Image.fromarray(mask).resize(size, Image.Resampling.NEAREST))
        area = int(mask.sum())
        if area < 64 or area > mask.size * .42:
            continue
        if any(np.count_nonzero(mask & old) > .65 * min(area, old.sum()) for _, _, old in masks):
            continue
        masks.append((index, row['name'], mask))
    return masks


def evidence(reference, mask, layer):
    # Alpha overlap alone would flag every occlusion, including the backdrop.
    rgba = layer[mask]
    source = reference[mask].astype(np.int16)
    visible = rgba[:, 3] >= 64
    if visible.mean() < .30:
        return 0.
    delta = np.abs(rgba[:, :3] - source).mean(axis=1)
    return float((visible & (delta < 26)).mean())


def conflicts(rows, scores):
    owners, duplicates = [], []
    for (idx, name, mask), weights in zip(rows, scores):
        # The last image is the background. Never promote background-only matches.
        best = int(np.argmax(weights[:-1]))
        if weights[best] < .46:
            continue
        owners.append((idx, name, best))
        if sum(v >= .54 for v in weights) > 1:
            duplicates.append(name)
    count = Counter(k for _, _, k in owners)
    merged = [name for _, name, k in owners if count[k] > 1]
    return owners, duplicates, merged


def inspect_stack(src, files, size):
    rows = candidates(src, size)
    reference = np.asarray(photo(src).rgb.resize(size, Image.Resampling.BILINEAR))
    scores = [[] for _ in rows]
    effective = wide = 0
    for f in files:
        with Image.open(f) as im:
            if im.mode != 'RGBA' or im.size != size:
                raise ValueError('图层尺寸与任务记录不符')
            layer = np.asarray(im)
        effective += int(layer[:, :, 3].max() > 32)
        if f != files[-1] and np.mean(layer[:, :, 3]>32) > .40:
            wide += 1
        for (_, _, mask), weights in zip(rows, scores):
            weights.append(evidence(reference, mask, layer))
    return conflicts(rows, scores), effective, rows, wide


def unchanged(reason):
    return dict(applied=False, message=reason)


@lru_cache(maxsize=4)
def rebuild(src, indices, size):
    result=batch(src,src,None,list(indices))
    canvas=photo(src).original
    union=np.zeros(size[::-1],dtype=np.uint8)
    layers=[]
    for obj in reversed(result['front']):
        full=Image.new('RGBA',canvas.size)
        with Image.open(path(obj['id'])) as cut:
            full.paste(cut,(obj['x'],obj['y']))
        full=full.resize(size,Image.Resampling.LANCZOS)
        np.maximum(union,np.asarray(full.getchannel('A')),out=union)
        layers.append(dict(name=obj['name'],id=store(full)))
    # Successive fills preserve occluded parts for extraction, but can smear
    # cast shadows across adjacent holes. Rebuild the final plate in one pass.
    if len(indices)>1 and np.mean(union>32)<.65:
        mask=Image.fromarray(union).resize(canvas.size).point(lambda a:255 if a>32 else 0)
        margin=max(4,min(32,round(min(canvas.size)*.025)))
        background=fill(canvas,mask,margin)
    else:
        background=photo(result['back']['id']).original
    layers.append(dict(name='修补背景',id=store(background.resize(size,Image.Resampling.LANCZOS))))
    return layers


def loses_hidden_detail(originals, replacements):
    """Protect a matched object's existing pixels behind another foreground.

    Both stacks are front to back, background last. Use the original occluders
    for both comparisons, so reordering the new stack cannot hide lost detail.
    """
    def support(file):
        with Image.open(file) as im:
            return np.asarray(im.getchannel('A')) > 96

    targets = [support(file) for file in replacements[:-1]]
    if not targets:
        return True
    covered = np.zeros_like(targets[0])
    for file in originals[:-1]:
        mask = support(file)
        if mask.shape != covered.shape:
            return True
        visible, hidden = mask & ~covered, mask & covered
        count = np.count_nonzero(hidden)
        area = np.count_nonzero(visible)
        if count >= 32 and area >= 64:
            # Compare the exposed silhouette only. A duplicate or a cut-up
            # layer is not a reliable reference for a single whole object.
            matches = []
            for other in targets:
                if other.shape != covered.shape:
                    return True
                intersection = np.count_nonzero(visible & other)
                if intersection < .8 * area:
                    continue
                union = area + np.count_nonzero(other & ~covered) - intersection
                if intersection >= .8 * union:
                    matches.append(other)
            if len(matches) == 1:
                lost = np.count_nonzero(hidden & ~matches[0])
                if lost >= 32 and lost > .15 * count:
                    return True
        covered |= mask
    return False


@lru_cache(maxsize=12)
def clean(job, separate_copy=False):
    report = _clean(job, separate_copy)
    # Manual comparisons create a separate group. Never suppress that option.
    if report.get('applied') and not separate_copy:
        originals = sorted((DATA/'output/ming'/job).glob('layer_*.png'))
        replacements = [path(layer['id']) for layer in report['images']]
        if loses_hidden_detail(originals, replacements):
            return unchanged('去重会损失被遮挡的细节，已保留 Ming 原版。可在图层精修中另建去重副本')
    return report


def _clean(job, separate_copy):
    if not isinstance(job,str) or len(job)!=36 or str(UUID(job))!=job:
        raise ValueError('任务编号无效')
    meta=DATA/'user/studio-jobs'/(job+'.json')
    if not meta.is_file():
        raise ValueError('找不到对应的原图和任务')
    info=json.loads(meta.read_text())
    # Reopened and restored stacks may have lost their UI cooperation flag.
    # Even a plan with zero detected objects can contain duplicate foregrounds.
    if isinstance(info.get('cooperation'),dict):
        from collaboration import inspect_result
        return inspect_result(job)
    original=DATA/'input/studio'/(job+'.png')
    files=sorted((DATA/'output/ming'/job).glob('layer_*.png'))
    if not original.is_file():
        raise ValueError('找不到对应的原图和任务')
    if len(files)!=info['layers']:
        raise ValueError('原始图层尚未生成完整')
    if len(files)<2:
        return unchanged('只有一层，无需跨层去重')
    size=info['width'],info['height']
    with Image.open(original) as im:
        if im.getchannel('A').getextrema()[0]!=255:
            return unchanged('透明原图保留原始分层')
        im.thumbnail((2048,2048),Image.Resampling.LANCZOS)
        src=store(im)
    # The usual duplicate check cannot assign an owner if Ming only emitted
    # fragments. Test the same verified whole-object stack as guided mode.
    if 3 <= len(files) <= 9 and (separate_copy or info.get('cleanup')):
        from collaboration import source_key
        from instances import locate, reconstruct
        key=source_key(job)
        _,items=locate(key,len(files)-1)
        if len(items)==len(files)-1:
            foreground=[]
            pic=photo(key)
            for i,file in enumerate(files):
                with Image.open(file) as image:
                    if image.mode!='RGBA' or image.size!=size:
                        raise ValueError('图层尺寸与任务记录不符')
                    layer=np.asarray(image)
                if i<len(files)-1:
                    foreground.append((i,layer[:,:,3]>96,layer))
            restored=reconstruct(pic,items,foreground,np.asarray(pic.rgb.resize(size,Image.Resampling.LANCZOS)),layer,job)
            if restored:
                return restored
    (owners,duplicates,merged),effective,rows,wide=inspect_stack(src,files,size)
    if not duplicates and not merged:
        return unchanged('未发现明确的物体重复或粘连')
    if wide>=2:
        return unchanged('检测到多个大面积场景层，保留原版。可用「按物件提取」自选')
    if len(owners)+1<effective:
        return unchanged('独立物件不足以保留当前层数，已保留原版')
    if not separate_copy and len(owners)+1>len(files):
        return unchanged('拆开需要更多层，可在「图层精修」点「去重」另建副本')
    # Reuse the sequential foreground-removal path. Each next object is cut
    # from the repaired image, never from the still-occluded original.
    layers=rebuild(src,tuple(i for i,_,_ in owners),size)
    if len(layers)!=len(owners)+1:
        return unchanged('未能重建全部主体，保留原版')
    # Reject a repeated foreground or an object which survived in the fill.
    original_rgb=np.asarray(photo(src).rgb.resize(size,Image.Resampling.BILINEAR))
    checks=[[] for _ in rows]
    for obj in layers:
        with Image.open(path(obj['id'])) as full:
            array=np.asarray(full)
        if array[:,:,3].max()<=32:
            return unchanged('检测到空层，保留原版')
        for (_,_,mask),weights in zip(rows,checks):
            weights.append(evidence(original_rgb,mask,array))
    after,again,stuck=conflicts(rows,checks)
    if again or stuck or {i for i,_,_ in after}!={i for i,_,_ in owners}:
        return unchanged('修复后仍有疑似残留或缺失，保留原版')
    return dict(applied=True,duplicates=duplicates,merged=merged,images=layers,
                message='已重建 '+str(len(owners))+' 个独立物件和背景')
