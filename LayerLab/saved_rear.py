"""Complete a detached, previously extracted layer in its source coordinates."""
from collections import Counter, OrderedDict
from uuid import uuid4

import numpy as np
from PIL import Image
from scipy import ndimage as ndi

from workspace import path, store


# Requests run under the local service's inference lock. Retain just the
# segmentation metadata for a few open comparisons, never decoded photos.
_previews = OrderedDict()


def _segmentation(data, blocker, box):
    import precision_models
    source = data['src']
    key = (source,blocker['id'],blocker['x'],blocker['y'],tuple(box),
           data['rear']['id'],(data['rear'].get('seed') or {}).get('id'))
    token = data.get('reuse')
    cached = _previews.get(token) if isinstance(token,str) else None
    if cached and cached[0]==key:
        try:
            for name in ('id','visibleRef','shapePrior'):
                if cached[1].get(name):
                    path(cached[1][name])
        except ValueError:
            _previews.pop(token,None)
        else:
            _previews.move_to_end(token)
            return cached[1], token
    layer = precision_models.behind(source,blocker,box,'restore',bridge=True)
    if data.get('materials') is not True:
        return layer, None
    token = uuid4().hex
    _previews[token] = key, layer
    while len(_previews)>8:
        _previews.popitem(last=False)
    return layer, token


def _locate(raw, tile, hint):
    """Find a translated cutout by its opaque pixels, never by canvas position alone."""
    h, w = raw.shape[:2]
    th, tw = tile.shape[:2]
    y, x = np.nonzero(tile[:, :, 3] == 255)
    if len(y) < 48 or th > h or tw > w:
        raise ValueError('图层缺少可核对的原图像素，建议用原图框选。')
    # A copied layer can have moved or the whole group can have been resized.
    # Verify the proposed alignment, then seek a unique exact match if needed.
    take = np.linspace(0, len(y)-1, min(len(y), 4096), dtype=int)
    y, x = y[take], x[take]
    rgb = tile[y, x, :3]
    def matches(left, top):
        if not (0 <= left <= w-tw and 0 <= top <= h-th):
            return False
        return (raw[top+y, left+x, :3] == rgb).all(axis=1).mean() >= .94
    if matches(*hint):
        return hint
    if h*w > 4000000:
        raise ValueError('大图的原位置无法确认，请将图层移回原位后再试。')
    def packed(px):
        return (px[...,0].astype(np.uint32)<<16) | (px[...,1].astype(np.uint32)<<8) | px[...,2]
    colors = packed(rgb)
    picture = packed(raw)
    votes = Counter()
    # Ignore flat colours with many competing offsets.
    for i in np.linspace(0, len(x)-1, min(len(x), 24), dtype=int):
        rows, cols = np.nonzero(picture == colors[i])
        if 0 < len(rows) <= 64:
            votes.update(zip((cols-x[i]).tolist(), (rows-y[i]).tolist()))
    offsets = [p for p, n in votes.most_common(32) if n >= 4 and matches(*p)]
    if len(offsets) != 1:
        raise ValueError('找不到唯一对应的原图位置，请核对图层是否已改色或裁切。')
    return offsets[0]


def _read(raw, info):
    if not isinstance(info, dict) or not all(type(info.get(k)) is int for k in ('x','y')):
        raise ValueError('图层位置无效。')
    with Image.open(path(info['id'])) as im:
        if im.width*im.height > 2400000 or max(im.size) > 3072:
            raise ValueError('暂时只支持 240 万像素以内、长边不超过 3072 的物件。')
        cut = np.array(im.convert('RGBA'))
    x, y = _locate(raw, cut, (info['x'],info['y']))
    return cut, x, y


def _paste(size, tile, x, y):
    data = np.zeros(size, np.uint8)
    h,w = tile.shape[:2]
    data[y:y+h,x:x+w] = tile[:,:,3]
    return data


def _resume(info, original, x, y, cover):
    """Allow a historical cutout only when all its old edits are accounted for."""
    current = _original(info.get('id'))
    ox,oy = _locate(current,original,(0,0))
    h,w = current.shape[:2]
    top,left = y-oy,x-ox
    if top<0 or left<0 or top+h>cover.shape[0] or left+w>cover.shape[1]:
        raise ValueError('先前版本的位置无法核对，已保留当前图层。')
    before = np.zeros_like(current)
    before[oy:oy+len(original),ox:ox+original.shape[1]] = original
    solid = before[:,:,3]==255
    alpha = current[:,:,3]
    changed = (alpha>0) & np.any(current!=before,axis=2)
    # Use the same evidence as the original join, including closed pinholes
    # where the matte spans more than a few pixels. A fixed distance cutoff
    # rejects valid prior seams and admits arbitrary changes beside the edge.
    # Do this in source coordinates. Cropping first changes closing at the
    # cutout boundary, particularly at the last four rows or columns.
    old_alpha = _paste(cover.shape,original,x,y)
    predicted = _paste(cover.shape,current,left,top)
    visible = old_alpha>=128
    added = _join(visible,cover,predicted,old_alpha)
    seam = _seam(visible,cover,predicted,old_alpha,added)
    allowed = (added|seam)[top:top+h,left:left+w]
    if (not changed.any() or np.any(alpha<before[:,:,3]) or
            (solid & changed).any() or
            (changed & ~allowed).any()):
        raise ValueError('图层还有其他修改。为保留这些细节，请先在素材历史中查看拆分版本。')
    return [int(ox),int(oy)]


def _original(source):
    with Image.open(path(source)) as im:
        if im.width*im.height>4000000 or max(im.size)>4096:
            raise ValueError('请在 400 万像素以内、长边不超过 4096 的原图上使用。')
        return np.array(im.convert('RGBA'))


def rank_pairs(data):
    """Prioritize touching cutouts using their source positions and current z-order."""
    items = data['layers']
    if not isinstance(items,list) or not 2 <= len(items) <= 8:
        raise ValueError('请选择同一图组的 2 至 8 个物件。')
    raw = _original(data['src'])
    masks = {}
    for index,info in enumerate(items):
        if not isinstance(info,dict):
            continue
        try:
            tile,x,y = _read(raw,info.get('seed') or info)
        except (ValueError,KeyError):
            continue
        masks[index] = _paste(raw.shape[:2],tile,x,y)
    pairs = []
    for i,a in masks.items():
        visible = a>=128
        l,t,r,b = Image.fromarray(visible).getbbox()
        near = ndi.maximum_filter(visible, 11)
        for j,c in masks.items():
            if j<=i:
                continue
            opaque = c==255
            contact = int((near & opaque).sum())
            if contact >= 12 and (visible & opaque).sum() <= .08 * visible.sum():
                # A small nick can have a longer edge than a complete break.
                # Rank by contact length and the area potentially obscured.
                area = int(opaque[t:b,l:r].sum())
                pairs.append(dict(rear=i,front=j,contact=contact,priority=contact*area))
    return sorted(pairs,key=lambda p:-p['priority'])


def _join(visible, cover, candidate, old_alpha):
    # Old strokes, fringes and semitransparent pixels must not be repainted.
    # Only extend under a fully opaque front pixel. This also preserves the
    # flattened stack exactly while the front is at its original position.
    eligible = (candidate>0) & (old_alpha==0) & (cover==255)
    labels, count = ndi.label(eligible, structure=np.ones((3,3)))
    if not count:
        return eligible
    touch = ndi.maximum_filter(visible, size=9)
    support = np.bincount(labels[touch], minlength=count+1)
    sizes = np.bincount(labels.ravel(), minlength=count+1)
    keep = (support>=3) & (sizes>=12)
    keep[0] = False
    return keep[labels]


def _seam(visible, cover, candidate, old_alpha, extra):
    # Matting may leave a narrow transparent channel between the two
    # cutouts. Only bridge it where the independent prediction agrees.
    near = ndi.maximum_filter(extra, 13) & ndi.maximum_filter(visible, 13)
    partial = (old_alpha > 0) | (cover > 0)
    closed = ndi.binary_closing(visible | extra, np.ones((9,9)))
    seam = near & (partial | closed) & (candidate > 0) & (old_alpha < 255) & ~extra
    # Avoid introducing a pinhole where the two matte fringes meet. A real
    # opening in the object must remain open unless the second segmentation
    # also fills it and the front edge runs through the opening.
    solid = visible | extra | seam
    holes, count = ndi.label(ndi.binary_fill_holes(solid) & ~solid)
    if count:
        size = np.bincount(holes.ravel())
        def support(mask):
            return np.bincount(holes[mask], minlength=count+1)
        keep = (size <= min(800, .025*solid.sum())) & (support(candidate>0) >= .9*size)
        keep &= (support(cover>0) >= .2*size) & (support(near)>0)
        keep[0] = False
        seam |= keep[holes] & (candidate>0)
    return seam


def _alternative(source, strict, joined, proposal, **info):
    # No candidate may edit a previously visible or partially visible pixel.
    allowed = (source[:,:,3]==0) & (joined[:,:,3]>0)
    change = allowed & np.any(proposal[:,:,:3]!=joined[:,:,:3],axis=2)
    if not change.any():
        return None
    def version(base):
        out = base.copy()
        used = change & (out[:,:,3]>0)
        out[used,:3] = proposal[used,:3]
        return store(Image.fromarray(out))
    return dict(id=version(strict),joined=version(joined),changed=int(change.sum()),**info)


def _swatch(source, strict, joined, box, strength):
    from surface_swatch import sample
    proposed = sample(source,joined,box,strength=strength)
    result = _alternative(source,strict,joined,proposed,box=box,strength=strength)
    if not result:
        raise ValueError('没有适合延续这块花纹的区域，请换一个选区。')
    return result


def resample(data):
    """Change a material sample on a prior preview without rerunning segmentation."""
    layer = data.get('layer')
    if not isinstance(layer,dict) or any(type(layer.get(k))!=int for k in ('dx','dy','w','h')):
        raise ValueError('补全预览已过期，请重新打开。')
    w,h = layer['w'],layer['h']
    if min(w,h)<1 or max(w,h)>3072 or w*h>2400000:
        raise ValueError('补全预览的尺寸无效。')
    strict,joined,rear = (_original(k) for k in (layer.get('id'),layer.get('joined'),data.get('rear')))
    x,y = -layer['dx'],-layer['dy']
    rh,rw = rear.shape[:2]
    if (strict.shape != (h,w,4) or joined.shape != strict.shape or
            min(x,y)<0 or x+rw>w or y+rh>h):
        raise ValueError('补全预览与图层未对齐。')
    source = np.zeros_like(joined)
    source[y:y+rh,x:x+rw] = rear
    if (np.any(strict[source[:,:,3]>0]!=source[source[:,:,3]>0]) or
            np.any(joined[strict[:,:,3]==255]!=strict[strict[:,:,3]==255]) or
            np.any(joined[:,:,3]<strict[:,:,3])):
        raise ValueError('请先选回相同物件的基础补全。')
    return _swatch(source,strict,joined,data.get('box'),data.get('strength',1.))


def _materials(source, strict, joined):
    from surface_pattern import apply
    from surface_swatch import suggest
    choices = {}
    region = (joined[:,:,3]>0)&(source[:,:,3]==0)
    proposed, info = apply(source,joined,region)
    if info:
        variation = _alternative(source,strict,joined,proposed,agreement=info['agreement'])
        if variation:
            choices['pattern'] = variation
    box = suggest(source,region,joined)
    if box:
        try:
            choices['swatch'] = _swatch(source,strict,joined,box,1.)
        except ValueError:
            # A suggested sample may be too small for a very large gap.
            # Keep both the old estimate and the manual selection available.
            pass
    return choices


def preview(data):
    import texture_detail
    source = data['src']
    raw = _original(source)
    shape = raw.shape[:2]
    if not isinstance(data.get('rear'),dict):
        raise ValueError('请选择要补全的后层。')
    seed = data['rear'].get('seed')
    rear,x,y = _read(raw,seed or data['rear'])
    front,l,t = _read(raw,data['front'])
    a = _paste(shape,rear,x,y)
    c = _paste(shape,front,l,t)
    resume = _resume(data['rear'],rear,x,y,c) if seed else None
    deep = data.get('deep',False)
    donor = data.get('reference')
    if type(deep) is not bool or (deep and donor):
        raise ValueError('请分别预览单图深修和参考图。')
    if donor and donor in (data['rear']['id'],(seed or {}).get('id'),source,data['front']['id']):
        raise ValueError('请选另一张能看清被挡细节的同物件透明图层。')
    visible = a>=128
    opaque = c==255
    if (visible & opaque).sum() > .08 * visible.sum():
        raise ValueError('后层已有较大范围位于前景下方，请确认是否已经补过。')
    if (ndi.maximum_filter(visible, 11) & opaque).sum()<12:
        raise ValueError('这两个物件没有明显接触，请改选挡在前面的物件。')
    box = list(Image.fromarray(visible).getbbox())
    blocker = dict(id=data['front']['id'],x=l,y=t,w=front.shape[1],h=front.shape[0],fromId=source)
    result,token = _segmentation(data,blocker,box)
    if result['pcNet']['order']=='reverse':
        raise ValueError('模型判断前后关系可能相反，已保留原层。请检查图层顺序。')
    if not result['combined']:
        raise ValueError('没有可靠的补全区域，保留当前图层。')
    with Image.open(path(result['visibleRef'])) as ref:
        mask = np.asarray(ref)[:,:,0] > 127
    agree = int((visible & mask).sum()) / max(1,int((visible | mask).sum()))
    if agree < .65:
        raise ValueError('重新识别的轮廓与所选物件不符，已保留原层。')
    request = dict(src=source,front=blocker,layer=result)
    if donor or deep:
        request['includeMask'] = True
    if donor:
        request['reference'] = donor
    if deep:
        request['deep'] = True
    result = texture_detail.refine(request)
    with Image.open(path(result['id'])) as im:
        inferred = np.array(im.convert('RGBA'))
    px,py = result['x'],result['y']
    new_alpha = _paste(shape,inferred,px,py)
    extra = _join(visible,c,new_alpha,a)
    n = int(extra.sum())
    if n < max(24, visible.sum()*.002):
        raise ValueError('没有足够的连续轮廓，已保留原层。')
    seam = _seam(visible,c,new_alpha,a,extra)
    x0,y0,x1,y1 = Image.fromarray((a>0)|extra|seam).getbbox()
    h,w = rear.shape[:2]
    x0,y0 = min(x,x0),min(y,y0)
    x1,y1 = max(x+w,x1),max(y+h,y1)
    if (x1-x0)*(y1-y0)>2400000 or max(x1-x0,y1-y0)>3072:
        raise ValueError('补全后图层过大，已保留原层。')
    out = np.zeros((y1-y0,x1-x0,4), np.uint8)
    out[y-y0:y-y0+h,x-x0:x-x0+w] = rear
    materials = data.get('materials') is True and not donor and not deep
    if materials:
        measured = out.copy()
    yy,xx = np.nonzero(extra)
    out[yy-y0,xx-x0] = inferred[yy-py,xx-px]
    strict = store(Image.fromarray(out))
    if materials:
        hard = out.copy()
    if seam.any():
        yy,xx = np.nonzero(seam)
        # Put the prediction underneath existing edge pixels, never in front.
        edge = Image.fromarray(out[yy-y0,xx-x0][None])
        under = Image.fromarray(inferred[yy-py,xx-px][None])
        out[yy-y0,xx-x0] = np.array(Image.alpha_composite(under,edge))[0]
    reply = dict(id=strict,joined=store(Image.fromarray(out)),dx=x0-x,dy=y0-y,
                w=x1-x0,h=y1-y0,added=n,seam=int(seam.sum()),
                observed=int(visible.sum()),agreement=round(agree,4))
    if materials:
        reply['materials'] = _materials(measured,hard,out)
        reply['reuse'] = token
    if resume is not None:
        reply['resume'] = resume
    if donor or deep:
        info = result['detail']
        if donor and (info.get('kind')!='reference' or not info.get('used')):
            raise ValueError('参考图没有可用的对应区域，已保留单图结果。')
        if deep and not (info.get('views') or info.get('removed')):
            raise ValueError('细节不足或材质平滑，已保留基础补全。')
        # Map the separate inspection mask to the final cutout. Do not count
        # pixels discarded by the original matte or the connectivity test.
        with Image.open(path(info['maskId'])) as im:
            flags = np.asarray(im.getchannel('R'))
        yy,xx = np.nonzero(extra|seam)
        guide = flags[yy-py,xx-px]>0
        if donor and not guide.any():
            raise ValueError('参考图未覆盖本次补全区域，已保留单图结果。')
        mask = np.zeros(out.shape[:2],np.uint8)
        mask[yy[guide]-y0,xx[guide]-x0] = 255
        reply['reference' if donor else 'dispute'] = dict(
            mask=store(Image.fromarray(mask)),used=int(guide.sum()),
            strictUsed=int(extra[yy[guide],xx[guide]].sum()))
    return reply
